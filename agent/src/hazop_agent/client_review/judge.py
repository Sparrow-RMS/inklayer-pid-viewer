"""Steps 6 and 7: the parts that need judgement. The task is written to a file, a model or a person answers in JSON, and
the answer counts only where its evidence can be found: quotes in the cells, tags on the drawing."""
import json
import re

import pymupdf

from .core import box_gap, key, parse_tags, union, shape_dist
from .sheet import lines as text_lines

PROMPT = """# Judge one client worksheet against its marked P&ID

You are a process safety engineer checking somebody else's HAZOP. The files in this folder hold everything you may use:
- `worksheet.txt`: every deviation, cause, consequence, safeguard and action, each with its Excel cell;
- `drawing.txt`: the marked nodes, and every tag with the node it was placed in and how sure that is;
- `already_found.txt`: what the code checks found. Do not repeat these;
- `node_*.png`: each studied node on the drawing. `sheet.png`: the whole sheet.

## What to look for
Work through the node scenario by scenario. For each hazardous consequence ask:
1. **Does each safeguard act on this cause?** Follow the signal from the sensor to what it moves. A trip protects only the path its final element is on. A device that has failed, or is bypassed by the cause, protects nothing.
2. **Is a drawn protection left out?** An interlock, alarm, relief path or check valve the drawing shows but the scenario ignores.
3. **Is a drawn hazard left out?** Sections that can be shut in between closed valves; relief paths that can be isolated; connections to other nodes; shared headers; parallel trains.
4. **Does the row agree with the drawing?** Failure positions, set points, flow direction, which nozzle or line does what, which equipment shares a line.
5. **Is the marking itself right?** Lines or valves marked in a node they do not serve; like units marked unlike each other; arrows against the stated direction.

## Rules
- Report only what you can point to. Every finding needs a worksheet cell with the exact words, or a tag or printed text on the drawing, and usually both.
- On a drawing that is a picture, a printed tag may be missing from `drawing.txt`. Then add `at` (percent of the sheet) so the spot can be looked at again. Leave `at` out otherwise.
- If the sheet cannot settle it, use `"cannot verify"` and put the question that would settle it in `question`.
- One finding per underlying problem; list every affected cell in it.
- Do not report wording, style or missing documents by themselves.
- No findings is a valid answer.

## Answer: `reply.json`
{"findings": [{"title": "...", "detail": "why it is wrong or missing, in two or three plain sentences", "group": "incorrect | missing | cannot verify",
  "severity": "high | medium | low", "node": "N1", "worksheet": [{"sheet": "...", "cell": "F12", "quote": "exact words from the cell"}],
  "drawing": [{"tag": "tag or text as printed", "claim": "what the drawing shows there", "at": [left, top, right, bottom]}], "question": ""}],
 "trouble": ["anything in these files that was missing, unreadable or misleading"]}
"""

CROP = """
## A closer look
`python -m hazop_agent.client_review crop --run RUN --at LEFT TOP RIGHT BOTTOM` (percent of the sheet, for example `--at 40 25 60 45`) writes `judge/crop.png`.
"""   # only for whoever answers from the folder: a model called over the API can't run it

LOOK = """# Look again at the findings that depend on the drawing

For each finding below, open its picture and check only the drawing claim. Do not reason from the worksheet.
Answer `reply.json`: {"verdicts": [{"id": "...", "verdict": "confirmed | wrong | cannot verify", "seen": "what the picture shows"}]}
"""


def crop(pdf_path, page_no, box, out, px=1700):
    page = pymupdf.open(pdf_path)[page_no]
    r = pymupdf.Rect(box) & page.rect
    z = min(px / max(r.width, r.height, 1), 8)
    page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=r).save(out)


def write_task(run, pdf_path, pages, nodes, items, sheet, found):
    d = run.dir / 'judge'
    d.mkdir(exist_ok=True)
    (d / 'TASK.md').write_text(PROMPT + CROP, encoding='utf-8')
    lines = []
    for n in sheet['nodes'].values():
        lines += [f"=== {n['id']} {n['name']} (sheet {n['sheet']})", *(f'{k}: {n[k]}' for k in ('intent', 'scope', 'boundary', 'drawing') if n[k])]
        for v in (x for x in sheet['deviations'] if x['node'] == n['id']):
            lines.append(f"\n## {v['cell']} {'/'.join(v['guides'])} {'/'.join(v['params'])}: {v['text']}")
            for c in v['causes']:
                lines.append(f"  CAUSE {c['cell']}: {c['text']}")
                for q in c['consequences']:
                    lines.append(f"    -> {q['cell']}: {q['text']}" + (f" [S {q['severity']} L {q['likelihood']}]" if q['severity'] else ''))
                    lines += [f"       guard {s['cell']}: {s['text']}" for s in q['safeguards']] + [f"       action {a['cell']}: {a['text']}" for a in q['actions']]
        lines.append('')
    (d / 'worksheet.txt').write_text('\n'.join(lines), encoding='utf-8')
    lines = []
    for nid in sorted(nodes, key=lambda s: (len(s), s)):
        mine = [t for t in items if t['node'] == nid]
        lines.append(f'=== {nid}' + ('' if nid in sheet['nodes'] else ' (no worksheet supplied)'))
        for how in ('on the marking', 'beside the marking', 'nearest marking'):
            tags = sorted({t['tag'] for t in mine if t['how'] == how})
            lines.append(f"{how}: {', '.join(tags) or '-'}")
    lines.append('=== on two markings: ' + (', '.join(sorted({f"{t['tag']} ({'/'.join(t['on'])})" for t in items if len(t['on']) > 1})) or '-'))
    lines.append('=== not placed: ' + (', '.join(sorted({t['tag'] for t in items if not t['node'] and len(t['on']) < 2})) or '-'))
    longer = dict.fromkeys(t['text'] for p in pages for t in text_lines(p) if len(t['text']) > 25)
    lines += ['=== printed notes', *longer]
    (d / 'drawing.txt').write_text('\n'.join(lines), encoding='utf-8')
    (d / 'already_found.txt').write_text('\n'.join(f"- {f['title']}. {f['detail']}" for f in found), encoding='utf-8')
    for p in pages:
        crop(pdf_path, p['no'], [0, 0, p['width'], p['height']], d / ('sheet.png' if len(pages) == 1 else f"sheet_{p['no'] + 1}.png"))
    for nid in set(nodes) & set(sheet['nodes']):
        for no in nodes[nid]['pages']:
            box = union([s['bbox'] for s in nodes[nid]['shapes'] if s['page'] == no] + [t['bbox'] for t in items if t['node'] == nid and t['page'] == no and t['how'] != 'nearest marking'])
            m = 4 * pages[no]['h']
            crop(pdf_path, no, [box[0] - m, box[1] - m, box[2] + m, box[3] + m], d / f'node_{nid}{"" if len(pages) == 1 else f"_p{no + 1}"}.png', 2600)


def check_reply(run, reply, items, pages, nodes, cells, step):
    """Keeps the findings whose evidence is real. The rest are logged with the reason."""
    kept, places, home = [], {}, {n: v['shapes'] for n, v in nodes.items()}
    for t in items:
        places.setdefault(t['key'], []).append(t)
    printed = [(key(t['text']), t, p['no']) for p in pages for t in p['tokens'] + text_lines(p) if len(key(t['text'])) >= 2]
    squash = lambda s: re.sub(r'\s+', ' ', s).strip().lower()
    for i, f in enumerate(reply.get('findings', [])):
        bad, ws, dr = [], [], []
        if f.get('group') not in ('incorrect', 'missing', 'cannot verify') or f.get('severity') not in ('high', 'medium', 'low') or not f.get('title') or not f.get('detail'):
            bad.append('it does not follow the answer format')
        for w in f.get('worksheet') or []:
            text = cells.get((w.get('sheet'), w.get('cell')))
            if text is None:
                bad.append(f"cell {w.get('sheet')} {w.get('cell')} is empty or does not exist")
            elif squash(w.get('quote', '')) not in squash(text) or not w.get('quote'):
                bad.append(f"the words quoted from {w['cell']} are not in it")
            else:
                ws.append({'sheet': w['sheet'], 'cell': w['cell'], 'text': text[:300]})
        node = f.get('node')
        for g in f.get('drawing') or []:
            k = key(g.get('tag'))
            hits = places.get(k) or [{'page': no, 'bbox': t['bbox'], 'node': None, 'on': []} for x, t, no in printed if x == k or len(k) >= 6 and k in x]
            if not hits and (at := g.get('at')) and len(at) == 4 and (p := next((p for p in pages if p['picture']), None)):
                hits = [{'page': p['no'], 'bbox': [at[0] / 100 * p['width'], at[1] / 100 * p['height'], at[2] / 100 * p['width'], at[3] / 100 * p['height']]}]
                run.issue('judge', f"{g.get('tag')} was not read from the picture, but the judge pointed to it.", 'Accepted the place given; the second look must confirm it.', 'code', 'note')
            if not hits:
                bad.append(f"\"{g.get('tag')}\" is not printed on the drawing")
                continue
            if node in home:   # wording printed in many places: take the ones nearest this node's marking
                hits = sorted(hits, key=lambda h: (h.get('node') != node and node not in h.get('on', ()), min((shape_dist(s, h['bbox']) for s in home[node] if s['page'] == h['page']), default=1e9)))
            mine = [h for h in hits if h.get('node') == node or node in h.get('on', ())] or hits
            for h in mine[:3]:
                dr.append({'page': h['page'], 'bbox': [round(v, 1) for v in h['bbox']], 'label': g['tag'], 'claim': g.get('claim', '')})
        if not ws and not dr:
            bad.append('it gives no evidence that could be found')
        if bad:
            run.issue('judge', f"Finding {i + 1} (\"{str(f.get('title'))[:80]}\") was dropped: {'; '.join(bad)}.", 'Not shown to the reviewer.', 'prompt')
            continue
        kept.append({'id': f'j{i + 1}', 'check': 'judgement', 'group': f['group'], 'severity': f['severity'], 'title': f['title'], 'detail': f['detail'], 'node': node, 'by': 'judgement',
                     'question': f.get('question') or '', 'drawing': dr, 'worksheet': ws})
    for t in reply.get('trouble', []):
        run.issue('judge', f'Reported while judging: {t}', 'Logged for a fix.', 'code', 'note')
    step['result'] = f"{len(kept)} of {len(reply.get('findings', []))} findings have evidence that checks out"
    return kept


def write_look(run, pdf_path, pages, kept):
    d = run.dir / 'look'
    d.mkdir(exist_ok=True)
    ask = [f for f in kept if f['drawing']]
    lines = [LOOK]
    for f in ask:
        for no in sorted({x['page'] for x in f['drawing']}):
            near = [x['bbox'] for x in f['drawing'] if x['page'] == no]
            h = pages[no]['h']
            b = union(near)
            crop(pdf_path, no, [b[0] - 12 * h, b[1] - 12 * h, b[2] + 12 * h, b[3] + 12 * h], d / f"{f['id']}{'' if len(pages) == 1 else f'_p{no + 1}'}.png")
        lines.append(f"## {f['id']} (picture {f['id']}.png)\n" + '\n'.join(f"- {x['label']}: {x['claim']}" for x in {(x['label'], x['claim']): x for x in f['drawing']}.values()))
    (d / 'TASK.md').write_text('\n\n'.join(lines), encoding='utf-8')
    return [f['id'] for f in ask]


def apply_look(run, kept, reply, step):
    says, out = {v['id']: v for v in reply.get('verdicts', [])}, []
    for f in kept:
        v = says.get(f['id'])
        if v is None:
            if f['drawing']:
                run.issue('look', f"No second look was given for \"{f['title'][:80]}\".", 'Moved to "can\'t verify".', 'prompt')
                f['group'] = 'cannot verify'
        elif v['verdict'] == 'wrong':
            run.issue('look', f"The second look rejected \"{f['title'][:80]}\": {v.get('seen', '')}", 'Dropped.', 'prompt')
            continue
        elif v['verdict'] == 'cannot verify':
            f['group'] = 'cannot verify'
        f['seen'] = (v or {}).get('seen', '')
        out.append(f)
    step['result'] = f'{len(out)} of {len(kept)} kept'
    return out
