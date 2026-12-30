"""Runs the pipeline on cases with a known answer key and shows the result beside earlier ones.

    python -m hazop_agent.client_review.measure CASES --label L [--no-judge] [--times N]

Each folder in CASES holds marked.pdf, worksheet.xlsx and key.json (report.load_key). Results go to CASES/_results/<label>/.
The steps are the server's own (api._steps), with the settings of agent/.env. Keep client cases outside the repository.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from ..pipeline.jobs import write_json_atomic
from . import api, report
from .core import Stop

COLUMNS = ('found', 'unsure', 'set aside', 'missed', 'wrong', 'unjudged')


def _unfinished(run, judge, state, why):
    """Why a run can't be compared with another. The server goes on after these failures and only logs them."""
    ocr = run / 'ocr/reply.json'
    if ocr.exists():
        try:
            reply = json.loads(ocr.read_text(encoding='utf-8'))
            asked = json.loads((run / 'ocr/pages.json').read_text(encoding='utf-8'))
            failed = 'failed' in reply or {p['no'] for p in asked['pages']} - {p['no'] for p in reply['pages']}
        except (ValueError, TypeError, KeyError, OSError):
            failed = True
        if failed:
            return 'the sandbox could not read the drawing'
    if not judge:
        return None
    if state != 'done':
        return why
    if (run / 'read/TASK.md').exists() and not (run / 'read/reply.json').exists():
        return 'the model could not read the drawing'
    look = run / 'look/reply.json'
    if look.exists() and json.loads(look.read_text(encoding='utf-8')).get('failed'):
        return 'a batch of the second look failed'
    return None


async def _one(case, out, judge):
    out.mkdir(parents=True, exist_ok=True)
    try:
        state, why = await api._steps(out / 'run', case / 'marked.pdf', case / 'worksheet.xlsx', judge, case.name, out, case / 'key.json')
        result = json.loads((out / 'run/score.json').read_text(encoding='utf-8'))
    except Exception as err:  # noqa: BLE001 — one case that stops or crashes must not lose the others
        return {'valid': False, 'why': str(err)}
    bad = _unfinished(out / 'run', judge, state, why)
    return {'valid': not bad, 'judged': state, 'why': bad, 'of': len(result['items']), **report.tally(result)}


def _table(results):
    """One row per case and label; with --times each cell holds one number per valid run."""
    labels = sorted(results.glob('*/scores.json'), key=lambda p: p.stat().st_mtime)
    scores = [json.loads(p.read_text(encoding='utf-8')) for p in labels]
    rows = [['case', 'label', *COLUMNS]]
    for case in sorted({c for s in scores for c in s['cases']}):
        for s in scores:
            if runs := s['cases'].get(case):
                good = [r for r in runs if r['valid']]
                bad = [f'({len(runs) - len(good)} invalid)'] if len(good) < len(runs) else []
                rows.append([case, s['label'], *('/'.join(str(r[c]) for r in good) or '-' for c in COLUMNS), *bad])
    width = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return '\n'.join('  '.join(x.ljust(w) for x, w in zip(r, width + [0])) for r in rows)


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m hazop_agent.client_review.measure')
    p.add_argument('cases')
    p.add_argument('--label', required=True)
    p.add_argument('--no-judge', action='store_true')
    p.add_argument('--times', type=int, default=1)
    a = p.parse_args(argv)
    load_dotenv(Path(__file__).parents[3] / '.env')
    root = Path(a.cases).resolve()
    cases = sorted(c for c in root.iterdir() if (c / 'key.json').is_file())
    if not cases:
        sys.exit(f'STOPPED: no folder in {root} holds a key.json.')
    try:
        for c in cases:   # a bad key stops before any model call is paid for
            report.load_key(c / 'key.json')
    except Stop as err:
        sys.exit(f'STOPPED: {c.name}: {err}')
    out = root / '_results' / a.label

    async def every():
        return {c.name: [await _one(c, out / c.name / str(n), not a.no_judge) for n in range(1, a.times + 1)] for c in cases}
    got = asyncio.run(every())
    write_json_atomic(out / 'scores.json', {'label': a.label, 'cases': got})
    for case, runs in got.items():
        for r in runs:
            if not r['valid']:
                print(f"{case}: invalid run: {r['why']}")
    print(_table(out.parent))


if __name__ == '__main__':
    main()
