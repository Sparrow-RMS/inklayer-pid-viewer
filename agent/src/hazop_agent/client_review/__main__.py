import argparse
import json
import pickle
import shutil
import sys
from pathlib import Path

from . import checks, extract, inventory, judge, marks, report, sheet, worksheet
from .core import Run, Stop


def prepare(a):
    d = Path(a.run)
    if d.exists():   # answers are kept; everything computed is made again
        for f in ('log.json', 'findings.json', 'code_findings.json', 'judged.json', 'score.json', 'report.html', 'state.pkl', 'extraction.json', 'extraction.xlsx', 'coverage.json'):
            (d / f).unlink(missing_ok=True)
        if not a.xlsx:   # nothing of an earlier run with a worksheet may be left beside a drawing-only result
            (d / 'worksheet.xlsx').unlink(missing_ok=True)
            for f in ('judge', 'look'):
                shutil.rmtree(d / f, ignore_errors=True)
    for src in (a.pdf, a.xlsx):
        if src is not None and not Path(src).is_file():   # a mistyped path must not turn into a drawing-only run
            sys.exit(f'STOPPED: there is no file "{src}".')
    run = Run(d)
    for src, name in ((a.pdf, 'marked.pdf'), (a.xlsx, 'worksheet.xlsx'))[:2 if a.xlsx else 1]:
        if Path(src).resolve() != (d / name).resolve():
            shutil.copy(src, d / name)
    pdf, xlsx = d / 'marked.pdf', d / 'worksheet.xlsx'
    try:
        with run.step('read') as s:
            pages = sheet.read(run, pdf, s)
        with run.step('markings') as s:
            nodes, unclear, _ = marks.find(run, pages, s, needed=bool(a.xlsx))
        with run.step('inventory') as s:
            items = inventory.build(run, pages, nodes, s)
        ws = None
        if a.xlsx:
            with run.step('worksheet') as s:
                ws = worksheet.read(run, xlsx, s)
        with run.step('checks') as s:
            gaps = None if all(p['picture'] for p in pages) else inventory.paint_gaps(pages, nodes)
            refs = inventory.drawing_refs(pages)
            found, done, skipped = checks.run_checks(run, pages, nodes, unclear, items, ws, refs, gaps, s)
        if ws is None:
            with run.step('extract') as s:
                data = extract.build(pages, nodes, items, refs, s)
    except Stop as err:
        report.write_failed(run, a.title or Path(a.pdf).stem)
        sys.exit(f'STOPPED: {err}')
    if ws is None:
        run.save('extraction', data)
        extract.write_xlsx(data, d / 'extraction.xlsx')
        report.write_extraction(run, pdf, a.title or Path(a.pdf).stem, pages, nodes, items, data, found, done, skipped)
    else:
        judge.write_task(run, pdf, pages, nodes, items, ws, found)
    (d / 'state.pkl').write_bytes(pickle.dumps(dict(pages=pages, nodes=nodes, items=items, ws=ws, found=found, done=done, skipped=skipped)))
    run.save('code_findings', found)
    run.save('coverage', {'checked': done, 'notChecked': skipped})
    for s in run.log['steps']:
        print(f"{s['name']:10} {s['status']:7} {s['seconds']:>6}s  {s['result']}")


def _state(run):
    if run.has('extraction'):
        sys.exit('This run had no worksheet, so there is nothing to judge. Its report is finished: report.html and extraction.xlsx.')
    return pickle.loads((run.dir / 'state.pkl').read_bytes())   # written by `prepare` in this same folder


def crop(a):
    run = Run(a.run)
    p = _state(run)['pages'][a.page - 1]
    x0, y0, x1, y1 = a.at
    judge.crop(run.dir / 'marked.pdf', p['no'], [x0 / 100 * p['width'], y0 / 100 * p['height'], x1 / 100 * p['width'], y1 / 100 * p['height']], run.dir / 'judge/crop.png')


def verify(a):
    run = Run(a.run)
    st = _state(run)
    reply = json.loads((run.dir / 'judge/reply.json').read_text(encoding='utf-8'))
    with run.step('judge') as s:
        kept = judge.check_reply(run, reply, st['items'], st['pages'], st['nodes'], worksheet.cell_texts(run.dir / 'worksheet.xlsx'), s)
    run.save('judged', kept)
    ids = judge.write_look(run, run.dir / 'marked.pdf', st['pages'], kept)
    print(run.log['steps'][-1]['result'], '| to look at again:', ', '.join(ids) or 'none')


def finish(a):
    run = Run(a.run)
    st, kept = _state(run), []
    if run.has('judged'):
        with run.step('look') as s:
            kept = judge.apply_look(run, run.load('judged'), json.loads((run.dir / 'look/reply.json').read_text(encoding='utf-8')) if (run.dir / 'look/reply.json').exists() else {}, s)
    else:
        run.issue('judge', 'The judgement step was not answered.', 'The report holds the code checks only.', 'none')
    findings = st['found'] + kept
    result = report.score(findings, report.load_key(a.key)) if a.key else None
    if result:
        run.save('score', result)
    report.write(run, run.dir / 'marked.pdf', a.title or run.dir.name, st['pages'], st['ws'], st['nodes'], findings, st['done'], st['skipped'], result)
    print(f"{len(findings)} findings" + (f"; key: {sum(x['found'] is not None for x in result['items'])}/{len(result['items'])}, extra {len(result['extra'])}" if result else ''))


p = argparse.ArgumentParser(prog='python -m hazop_agent.client_review')
sub = p.add_subparsers(required=True)
c = sub.add_parser('prepare'); c.add_argument('pdf'); c.add_argument('xlsx', nargs='?'); c.set_defaults(go=prepare)
v = sub.add_parser('verify'); v.set_defaults(go=verify)
r = sub.add_parser('report'); r.add_argument('--key'); r.set_defaults(go=finish)
k = sub.add_parser('crop'); k.add_argument('--at', nargs=4, type=float, required=True); k.add_argument('--page', type=int, default=1); k.set_defaults(go=crop)
for x in (c, v, r, k):
    x.add_argument('--run', required=True)
    x.add_argument('--title', default='')
args = p.parse_args()
args.go(args)
