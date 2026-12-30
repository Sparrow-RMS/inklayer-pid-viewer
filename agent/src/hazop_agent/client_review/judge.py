"""Steps 6 and 7: the parts that need judgement. The task is written to a file, a model or a person answers in JSON, and
the answer counts only where its evidence can be found: quotes in the cells, tags on the drawing."""
import json
import re
import shutil

import pymupdf

from . import checks, inventory, reading
from .core import QUOTES, box_gap, key, on_page, parse_tags, union, shape_dist
from .sheet import lines as text_lines

PROMPT = """# Judge one client worksheet against its marked P&ID

You are a process safety engineer checking somebody else's HAZOP. The files in this folder hold everything you may use:
- `worksheet.txt`: every deviation, cause, consequence, safeguard and action, each with its Excel cell;
- `drawing.txt`: the marked nodes, and every tag with the node it was placed in and how sure that is. Alarm letters listed beside an instrument are alarms drawn at that instrument; the list may miss some, so an alarm not listed is not proof that none is drawn: look at the picture;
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

LOOK = """# Look again at what depends on the drawing

For each item below (`## id`), open its pictures and check only what the drawing shows. Do not reason from the worksheet.
An item is a drawing claim of a finding, a finding made by code, or a node the worksheet studies that was not found marked.
- `confirmed`: the claim or finding holds. For a node: the node is on this drawing.
- `wrong`: only when a picture clearly shows it; for an item that lists several entries, only if it is wrong for every entry. Not seeing a thing is never a reason.
- `not on this drawing`: for a node only. Equipment that is drawn but not marked means the node is here; a tag that appears only in a to or from connector does not count.
- `cannot verify`: whenever unsure.
Pictures named `..._close...` are enlarged views of the spots the item points at. When an item says something is absent or missing, look through every close-up for small letters, marks and symbols drawn on the line, beside a tag or on the adjoining stretch of line before you agree. `confirmed` only if the close-ups show the place where it would be and it is not there; if you cannot tell, or no close-up shows that place, answer `cannot verify`.
`wrong` needs something you saw that disproves the item. Mentioning another tag, or agreeing that the thing is not there, disproves nothing.
An item that asks whether a safeguard depends on a failed item is `confirmed` if it does (the same sensor, transmitter or connection) and `wrong` only if the pictures clearly show it is independent. Decide from how this drawing draws, connects and labels the two, with its notes and legend, never from the tag letters alone.
`read`: the tags or drawing numbers the item says are not on the drawing, or cites wrongly, that you can read in a picture, letter for letter as printed there, otherwise []. An item about such a tag is `wrong` only with that tag in `read`.
A drawing-number item is `wrong` only if the cited number is printed as this drawing's own number and is in `read`. Correcting how this drawing's number was read does not make it wrong.
Answer `reply.json`: {"verdicts": [{"id": "...", "verdict": "confirmed | wrong | cannot verify | not on this drawing", "seen": "the reason, in one sentence", "read": []}]}
"""


ALARM = re.compile(r'(?:HHH|HH|H|LLL|LL|L)(?:[\s/]+(?:HHH|HH|H|LLL|LL|L))*')
MAX_IMAGES = 20   # pictures in one call
CLOSE_UPS = 6   # per question
MAX_DEPENDS = 20   # questions about a safeguard and what failed, each carrying the whole item list


def crop(pdf_path, page_no, box, out, px=1700, smooth=False, cap=8):
    page = pymupdf.open(pdf_path)[page_no]
    for image in page.get_images(full=True) if smooth else ():   # in memory only: enlarged in hard blocks, small lettering can't be read
        page.parent.xref_set_key(image[0], 'Interpolate', 'true')
    r = pymupdf.Rect(box) & page.rect
    z = min(px / max(r.width, r.height, 1), cap)
    page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=r).save(out)


def _where(pages, items):
    """Every item read on the drawing and where it is, in percent of the sheet (across, down)."""
    out = {}
    for t in items:
        (x0, y0, x1, y1), (a, b, c, d) = pages[t['page']]['view'], t['bbox']
        sheet = f"page {t['page'] + 1}: " if len(pages) > 1 else ''
        out.setdefault(t['tag'], {})[f'{sheet}{(a + c - 2 * x0) * 50 / (x1 - x0):.0f},{(b + d - 2 * y0) * 50 / (y1 - y0):.0f}'] = None
    return '; '.join(f"{tag} at {' and '.join(at)}" for tag, at in sorted(out.items()))


def _alarms(pages, items):
    """{instrument tag: the alarm letters drawn beside it}. Either reader's letters count: they are evidence, never a finding."""
    out = {}
    for p in pages:
        bubbles = [t for t in items if t.get('bubble') and t['page'] == p['no']]
        for t in p['tokens'] + p.get('replaced', []):
            text, (x0, y0, x1, y1) = t['text'].strip(), t['bbox']
            if not bubbles or not ALARM.fullmatch(text):
                continue
            b = min(bubbles, key=lambda b: box_gap(b['bbox'], t['bbox']))
            inside = b['bbox'][0] <= (x0 + x1) / 2 <= b['bbox'][2] and b['bbox'][1] <= (y0 + y1) / 2 <= b['bbox'][3]   # part of the tag, misread
            if not inside and box_gap(b['bbox'], t['bbox']) <= 2 * p['h']:
                out.setdefault(b['tag'], {})[text + ('' if reading.agreed(p, key(text), t['bbox']) else ' (one reader)')] = None
    return out


def write_task(run, pdf_path, pages, nodes, items, sheet, found):
    d = run.dir / 'judge'
    d.mkdir(exist_ok=True)
    (d / 'TASK.md').write_text(PROMPT + CROP, encoding='utf-8')
    lines = []
    for n in sheet['nodes'].values():
        lines += [f"=== {n['id']} {n['name']}", *(f'{k}: {n[k]}' for k in ('intent', 'scope', 'boundary', 'drawing') if n[k])]
        for v in (x for x in sheet['deviations'] if x['node'] == n['id']):
            lines.append(f"\n## sheet \"{v['sheet']}\" {v['cell']} {'/'.join(v['guides'])} {'/'.join(v['params'])}: {v['text']}")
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
    if unsure := sorted({t['tag'] for t in items if t.get('doubtful')} - {t['tag'] for t in items if not t.get('doubtful')}):
        lines.append(f"=== read by one reader only, not certain: {', '.join(unsure)}")
    if differ := dict.fromkeys(f"{d['tag']} (the AI read {', '.join(d['ai'])})" for p in pages for d in p.get('differ', ())):
        lines.append(f"=== the two readers differ, either may be right: {'; '.join(differ)}")
    if alarms := _alarms(pages, items):
        lines.append('=== alarm letters beside an instrument: ' + '; '.join(f"{tag}: {', '.join(v)}" for tag, v in sorted(alarms.items())))
    lines.append(f'=== every item read, and where it is (percent of the sheet: across, down): {_where(pages, items)}')
    longer = dict.fromkeys(t['text'] for p in pages for t in text_lines(p) if len(t['text']) > 25)
    lines += ['=== printed notes', *longer]
    (d / 'drawing.txt').write_text('\n'.join(lines), encoding='utf-8')
    (d / 'already_found.txt').write_text('\n'.join(f"- {f['title']}. {f['detail']}" for f in found), encoding='utf-8')
    for p in pages:
        crop(pdf_path, p['no'], p['view'], d / ('sheet.png' if len(pages) == 1 else f"sheet_{p['no'] + 1}.png"))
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
    read = [(k, {'bbox': b}, p['no']) for p in pages for found in p.get('readers', {}).values() for k, b in found if len(k) >= 2]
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
            found = lambda where: [{'page': no, 'bbox': t['bbox'], 'node': None, 'on': []} for x, t, no in where if x == k or len(k) >= 6 and k in x]
            hits = places.get(k) or found(printed) or found(read)
            if not hits and (at := g.get('at')) and len(at) == 4 and (p := next((p for p in pages if p['picture']), None)):
                hits = [{'page': p['no'], 'bbox': on_page(p, at)}]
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


def _groups(pages, boxes, span=100):
    """(page, box) per picture: boxes of a page that lie near each other share one."""
    out = []
    for b in sorted(boxes, key=lambda b: (b['page'], b['bbox'][1], b['bbox'][0])):
        for g in out:
            u = union([g[1], b['bbox']])
            if g[0] == b['page'] and max(u[2] - u[0], u[3] - u[1]) <= span * pages[g[0]]['h']:
                g[1] = u
                break
        else:
            out.append([b['page'], b['bbox']])
    return out


def _elsewhere(f, pages, items):
    """Where to look for a finding that names no place on the drawing."""
    if f['check'] == 'tag-not-found':   # the detail names nodes too, which read like tags
        numbers = {t['number'] for t in parse_tags(f"{f['title']}. {f['detail']}") if t['number'] and t['key'] not in f['nodes']}
        return [t for t in items if t['number'] in numbers][:3]
    if f['check'] == 'drawing-number':
        refs = inventory.drawing_refs(pages)
        return [{'page': p['no'], 'bbox': t['bbox']} for p in pages for t in p['tokens'] if any(r in t['text'].upper().translate(QUOTES) for r in refs)]
    return []


def write_look(run, pdf_path, pages, kept, found, items, sheet):
    """One question, with its pictures, for each judged finding, node not marked here and code finding about the drawing."""
    d = run.dir / 'look'
    d.mkdir(exist_ok=True)
    for p in d.glob('*.png'):
        p.unlink()
    questions = []

    def picture_of(name, no, box, margin=12, **how):
        m = margin * pages[no]['h']
        crop(pdf_path, no, [box[0] - m, box[1] - m, box[2] + m, box[3] + m], d / name, **how)
        return name

    def ask(i, kind, lines, pictures, boxes, also=()):
        if kind != 'node':   # a small letter or symbol is lost in the wide picture, and then looks absent
            spots = _groups(pages, boxes, 10)[:max(0, min(CLOSE_UPS, MAX_IMAGES - len(pictures)))]
            pictures = pictures + [picture_of(f'{i}_close{n}.png', no, box, 6, smooth=True, cap=16) for n, (no, box) in enumerate(spots, 1)]
        text = '\n'.join(' '.join(x.split()) for x in lines)   # a line break in the client's text must not start another `## id`
        questions.append({'id': i, 'kind': kind, 'text': f"## {i} (pictures: {', '.join(pictures)})\n{text}", 'pictures': pictures, 'boxes': [{'page': b['page'], 'bbox': b['bbox']} for b in boxes], **({'also': list(also)} if also else {})})

    for f in (f for f in kept if f['drawing']):
        pictures = [picture_of(f"{f['id']}{'' if len(pages) == 1 else f'_p{no + 1}'}.png", no, union([x['bbox'] for x in f['drawing'] if x['page'] == no])) for no in sorted({x['page'] for x in f['drawing']})]
        ask(f['id'], 'judged', [f"- {x['label']}: {x['claim']}" for x in {(x['label'], x['claim']): x for x in f['drawing']}.values()], pictures, f['drawing'])

    missing = [f['node'] for f in found if f['check'] == 'node-not-marked']
    foreign = checks.elsewhere(missing, sheet['nodes'], inventory.drawing_refs(pages, sheet)) if missing else []
    places, picture, sheets = {}, any(p['picture'] for p in pages), []
    for t in items:
        places.setdefault(t['key'], []).append(t)
    depends = [f for f in found if f.get('depends') and not (f['nodes'] and set(f['nodes']) <= set(missing))]
    for p in sorted((run.dir / 'judge').glob('sheet*.png')) if foreign or depends else []:
        shutil.copy(p, d / p.name)
        sheets.append(p.name)
    seen = lambda k: [{'page': p['no'], 'bbox': b} for p in pages for readings in p.get('readers', {}).values() for x, b in readings if x == k]
    printed = lambda t: [places[x][0] for x in checks.printed_as(t, places, picture)] or seen(t['key'])
    for nid in foreign:
        n = sheet['nodes'][nid]
        tags = [(t['tag'], printed(t)) for t in n['tags']]
        boxes = [hit[0] for _, hit in tags if hit][:3]
        pictures = [picture_of(f'{nid}_{i}.png', no, box) for i, (no, box) in enumerate(_groups(pages, boxes), 1)]
        ask(nid, 'node', [f'The worksheet studies node {nid}, but no marking with that label was found. Is this node on this drawing?',
                         f"Name: {n['name'] or '-'}", f"Scope: {n['scope'][:300] or '-'}", f"Drawing it cites: {n['drawing'] or '-'}",
                         f"Its tags printed here: {checks.names([t for t, hit in tags if hit], 40) or '-'}",
                         f"Its tags not found: {checks.names([t for t, hit in tags if not hit], 40) or '-'}",
                         *(['This drawing is a picture, so a tag may be there and not have been read.'] if picture else [])], pictures + sheets, boxes)

    notes = dict.fromkeys(t['text'] for p in pages for t in text_lines(p) if len(t['text']) > 25 or len(t['text'].split()) >= 3) if depends else {}   # a legend line is short
    pairs = {}   # the same failed item against the same safeguard is one question, however many cells repeat it
    for f in depends:
        pairs.setdefault(tuple(tuple(sorted(t['key'] for t in f['depends'][side])) for side in ('failed', 'guards')), []).append(f)
    if (over := len(pairs) - MAX_DEPENDS) > 0:
        run.issue('judge', f'{over} question(s) about whether a safeguard depends on what failed were over the limit of {MAX_DEPENDS} and were not asked.', 'Left those findings as "can\'t verify".', 'code')
    for same in list(pairs.values())[:MAX_DEPENDS]:
        f = same[0]
        tags = [t for side in ('failed', 'guards') for t in f['depends'][side]]
        hits = [(t['tag'], printed(t)) for t in tags]
        failed, guards = (checks.names(t['tag'] for t in f['depends'][side]) for side in ('failed', 'guards'))
        ask(f['id'], 'depends', [f'Does {guards} depend on {failed}, which a cause says has failed (the same sensor, transmitter or connection), or is it independent?',
                                 *dict.fromkeys(f"{x['sheet']} {x['cell']}: {x['text']}" for g in same for x in g['worksheet']),
                                 f'Not found among the items read: {checks.names([t for t, hit in hits if not hit]) or "-"}',
                                 f'Every item read on the drawing, and where it is (percent of the sheet: across, down): {_where(pages, items)}',
                                 'Printed notes:', *notes], list(sheets), [hit[0] for _, hit in hits if hit], [g['id'] for g in same[1:]])

    for f in found:
        # shortcut: a finding's places are capped at 12, so a full list can't be shown to be wrong for every entry; raise the cap to ask about these
        if f['check'] not in checks.ON_SHEET or f['nodes'] and set(f['nodes']) <= set(missing) or len(f['drawing']) >= 12:
            continue
        if boxes := f['drawing'] or _elsewhere(f, pages, items):
            ask(f['id'], 'code', [f"{f['title']}. {f['detail']}"], [picture_of(f"{f['id']}_{i}.png", no, box) for i, (no, box) in enumerate(_groups(pages, boxes), 1)], boxes)

    old = run.load('look/questions') if run.has('look/questions') else None
    run.save('look/questions', {'pdf': reading.fingerprint(pdf_path), 'questions': questions})
    if old != run.load('look/questions'):   # an answer to other questions, or about another drawing, must not count
        (d / 'reply.json').unlink(missing_ok=True)
    (d / 'TASK.md').write_text('\n\n'.join([LOOK, *(q['text'] for q in questions)]), encoding='utf-8')
    return [q['id'] for q in questions]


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
        elif v['verdict'] != 'confirmed':
            f['group'] = 'cannot verify'
        f['seen'] = (v or {}).get('seen', '')
        out.append(f)
    step['result'] = f'{len(out)} of {len(kept)} kept'
    return out


def _row(sheet, cell):
    return sheet, re.sub('[A-Z]', '', cell)


def _rows(sheet):
    """(sheet, row) -> the nodes whose entries stand on that row of the workbook."""
    out = {}
    put = lambda where, cell, nid: out.setdefault(_row(where, cell), set()).add(nid)
    for nid, n in sheet['nodes'].items():
        for where, cell in [(n['sheet'], n['cell']), *n['cells'].values()]:
            put(where, cell, nid)
    for d in sheet['deviations']:
        under = [q for c in d['causes'] for q in c['consequences']]
        for x in [d, *d['causes'], *under, *(x for q in under for x in q['safeguards'] + q['actions'])]:
            put(d['sheet'], x['cell'], d['node'])
    return out


def _disproved(f, verdict):
    """A tag or drawing number said to be missing from the drawing is only there if it was read."""
    read = [x for x in verdict.get('read') or [] if key(x)]
    seen = [s for x in read for s in parse_tags(x) or [{'tag': x, 'key': key(x), 'kind': 'raw'}]]   # "P-901A/B" is both pumps
    return all(any(checks.cites(t['tag'], [x]) for x in read) if t['kind'] == 'drawing' else any(_same_tag(t, s) for s in seen) for t in f.get('cited', ()))


def _same_tag(t, s):
    """The cited tag itself; a tag may also carry a digit area prefix or a train letter, a line number more parts than were cited."""
    k, seen = t['key'], s['key']
    if t['kind'] == 'line':
        parts = t['tag'].split('-')
        return seen == k or s['kind'] == 'line' and s['tag'].split('-')[:len(parts)] == parts
    if s['kind'] == 'line':   # a tag is not there just because a pipe number holds its letters
        return False
    if seen == k:
        return True
    if k[0].isalpha():
        seen = seen.lstrip('0123456789')
    elif seen[0].isalpha():
        k = k.lstrip('0123456789')
    return seen == k or k[-1].isdigit() and seen[:-1] == k and seen[-1].isalpha()


def set_aside(run, findings, questions, reply, step, sheet):
    """(kept, aside). Only a clear answer to a question that was asked sets a finding aside, with its reason."""
    asked = {q['id']: q['kind'] for q in questions if q['kind'] != 'judged'}
    says = {v['id']: v for v in reply.get('verdicts', [])}
    for q in questions:   # one answer may stand for several findings
        for i in q.get('also', ()):
            asked[i] = q['kind']
            if q['id'] in says:
                says[i] = says[q['id']]
    clear = {'node': 'not on this drawing', 'code': 'wrong', 'depends': 'wrong'}
    yes = {i: says[i]['seen'] for i, k in asked.items() if i in says and says[i].get('verdict') == clear[k] and (says[i].get('seen') or '').strip()}
    gone = {i: why for i, why in yes.items() if asked[i] == 'node'}
    rows, kept, aside = _rows(sheet), [], []
    for f in findings:
        why = None
        if f['by'] != 'code':
            # it may name one node and still quote the rows of another, which stays
            if f['node'] in gone and not f['drawing'] and not any(rows.get(_row(w['sheet'], w['cell']), set()) - set(gone) for w in f['worksheet']):
                why = gone[f['node']]
        elif asked.get(f['id']) == 'code' and f['id'] in yes and _disproved(f, says[f['id']]):
            why = yes[f['id']]
        elif asked.get(f['id']) == 'depends' and f['id'] in yes:
            why = yes[f['id']]
        elif f['nodes'] and set(f['nodes']) <= set(gone):
            why = ' '.join(dict.fromkeys(gone[n] for n in f['nodes']))
        if not why and f['by'] == 'code' and asked.get(f['id']) == 'code' and f['id'] in yes:
            run.issue('look', f"The second look called \"{f['title'][:80]}\" wrong without reading the tag or number it cites: {yes[f['id']]}", 'The finding stays.', 'prompt')
        v = says.get(f['id'], {})
        if why:
            aside.append({**f, 'reason': why})
            continue
        if asked.get(f['id']) == 'depends' and v.get('verdict') == 'confirmed' and (v.get('seen') or '').strip():
            f = {**f, 'group': 'incorrect', 'severity': f['depends']['severity'], 'detail': f"{f['depends']['claim']} On the drawing it depends on what failed: {v['seen']}"}
        kept.append(f)
    if missing := len(asked.keys() - says.keys()):
        run.issue('look', f'{missing} question(s) about the code findings got no answer.', 'Those findings stay.', 'prompt')
    step['result'] += f'; {len(asked)} code findings and nodes asked about, {len(aside)} set aside'
    return kept, aside
