"""Step 8: one report per run: what was found, what was not checked, what went wrong and where the fix belongs."""
import base64
import html
import json
import re

import pymupdf

GROUPS = [('incorrect', 'Incorrect'), ('missing', 'Missing'), ('cannot verify', "Can't verify")]
SEVERITY = {'high': 0, 'medium': 1, 'low': 2}
FIX = {'code': 'Fix in the code', 'prompt': 'Fix in the prompt', 'input': 'Limit of the files supplied', 'none': 'For information'}
STEPS = {'read': 'Read the drawing', 'markings': 'Find the markings', 'inventory': 'Place tags in nodes', 'worksheet': 'Read the worksheet', 'checks': 'Code checks', 'extract': 'List the drawing', 'judge': 'Judge scenarios', 'look': 'Look again'}
CSS = """body{font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1b1f23;background:#fff;margin:0 auto;max-width:1060px;padding:28px 24px 60px}
h1{font-size:26px;line-height:1.2;margin:0 0 4px}h2{font-size:19px;margin:36px 0 8px}h3{font-size:16px;margin:22px 0 6px}p{margin:6px 0;max-width:75ch}.m{color:#5b636b}
table{border-collapse:collapse;width:100%;font-size:14px;margin:8px 0}th,td{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid #dad8d2}th{color:#5b636b;font-weight:600}
td.n{white-space:nowrap;font-variant-numeric:tabular-nums}img{width:100%;border:1px solid #dad8d2}.s{font-weight:600}.bad{color:#8c2f23;font-weight:600}.ok{color:#0f5f5c;font-weight:600}.wrap{overflow-x:auto}
details{margin:6px 0}summary{cursor:pointer;color:#1f4e79}code{font-size:13px}"""


def score(findings, answer):
    """Compares with an answer key: every pattern of an expected item must match one finding's text."""
    text = {f['id']: ' '.join([f['title'], f['detail'], f['question'] if f.get('question') else '', *(c['cell'] + ' ' + c['text'] for c in f['worksheet']), *(d['label'] for d in f['drawing'])]) for f in findings}
    hits, used = [], set()
    for e in answer['expected']:
        m = next((i for i, t in text.items() if all(re.search(rx, t, re.I | re.S) for rx in e['all'])), None)
        hits.append({**e, 'found': m})
        used |= {i for i, t in text.items() if all(re.search(rx, t, re.I | re.S) for rx in e['all'])}
    return {'source': answer.get('source', ''), 'items': hits, 'extra': [f['id'] for f in findings if f['id'] not in used]}


def _picture(pdf_path, pages, numbered):
    out = []
    for p in pages:
        page = pymupdf.open(pdf_path)[p['no']]
        r, h = 1.5 * p['h'], p['h']
        taken = []
        for n, f in numbered:
            for x in [x for x in f['drawing'] if x['page'] == p['no']][:3]:
                b = x['bbox']
                shape = page.new_shape()
                box = pymupdf.Rect(b[0] - h * .5, b[1] - h * .5, b[2] + h * .5, b[3] + h * .5)
                c = pymupdf.Point(box.x0 - r, box.y0 - r)
                while any(abs(c - t) < 2 * r for t in taken):
                    c = pymupdf.Point(c.x + 2.1 * r, c.y)
                taken.append(c)
                m = page.derotation_matrix
                shape.draw_rect(box * m)
                shape.finish(color=(.1, .12, .14), width=h * .18)
                shape.draw_circle(c * m, r)
                shape.finish(color=(.1, .12, .14), fill=(.1, .12, .14))
                shape.commit()
                fs = h * 1.5
                w = pymupdf.get_text_length(str(n), 'hebo', fs)
                page.insert_text(pymupdf.Point(c.x - w / 2, c.y + fs * .35) * m, str(n), fontname='hebo', fontsize=fs, color=(1, 1, 1), rotate=page.rotation)
        z = 2200 / max(page.rect.width, page.rect.height)
        jpg = page.get_pixmap(matrix=pymupdf.Matrix(z, z)).tobytes('jpeg', jpg_quality=80)
        out.append(f'<img alt="Page {p["no"] + 1} of the marked drawing with numbered findings" src="data:image/jpeg;base64,{base64.b64encode(jpg).decode()}">')
    return ''.join(out)


def write(run, pdf_path, title, pages, sheet, nodes, findings, done, skipped, result=None):
    e = html.escape
    findings = sorted(findings, key=lambda f: ([g for g, _ in GROUPS].index(f['group']) == 2, SEVERITY[f['severity']], [g for g, _ in GROUPS].index(f['group'])))
    num = {f['id']: i for i, f in enumerate(findings, 1)}
    count = {g: sum(f['group'] == g for f in findings) for g, _ in GROUPS}
    b = [f'<h1>{e(title)}</h1>', f"<p class=m>{len(nodes)} marked node(s) · {len(sheet['nodes'])} in the worksheet · {len(sheet['deviations'])} deviations</p>",
         f"<p><span class=s>{len(findings)} findings:</span> {count['incorrect']} incorrect, {count['missing']} missing, {count['cannot verify']} that can't be verified. "
         f"{sum(f['by'] == 'code' for f in findings)} came from code and {sum(f['by'] != 'code' for f in findings)} from judgement.</p>"]
    if result:
        got = sum(x['found'] is not None for x in result['items'])
        b.append(f"<p><span class=s>Against the answer key:</span> {got} of {len(result['items'])} expected findings were found. {len(result['extra'])} finding(s) are not in the key.</p>")
    b += ['<h2>Findings</h2>', _picture(pdf_path, pages, [(num[f['id']], f) for f in findings])]
    for g, name in GROUPS:
        rows = [f for f in findings if f['group'] == g]
        if not rows:
            continue
        b.append(f'<h3>{name}</h3><div class=wrap><table><tr><th>No.</th><th>Finding</th><th>Severity</th><th>Worksheet</th><th>From</th></tr>')
        for f in rows:
            cells = ', '.join(dict.fromkeys(f"{c['cell']}" if len(sheet['columns']) < 2 else f"{c['sheet']} {c['cell']}" for c in f['worksheet'][:16])) + (' …' if len(f['worksheet']) > 16 else '')
            b.append(f"<tr><td class=n>{num[f['id']]}</td><td><span class=s>{e(f['title'])}</span><br>{e(f['detail'])}" + (f"<br><span class=m>To settle it: {e(f['question'])}</span>" if f.get('question') else '')
                     + f"</td><td class=n>{f['severity']}</td><td>{e(cells) or '-'}</td><td class=n>{'Code' if f['by'] == 'code' else 'Judgement'}</td></tr>")
        b.append('</table></div>')
    if result:
        b.append(f"<h2>Answer key</h2><p class=m>{e(result['source'])}</p><div class=wrap><table><tr><th>Expected</th><th>Result</th></tr>")
        b += [f"<tr><td>{e(x['what'])}</td><td class=n>{f'<span class=ok>Found (no. {num[x['found']]})</span>' if x['found'] else '<span class=bad>Missed</span>'}</td></tr>" for x in result['items']]
        b.append('</table></div>')
        if result['extra']:
            b.append('<p>Not in the key, so each needs a person to say whether it is right: ' + ', '.join(f'no. {num[i]}' for i in result['extra']) + '.</p>')
    b += _tail(run, done, skipped)
    _page(run, title, b)
    run.save('findings', findings)


def _tail(run, done, skipped):
    e, b, issues = html.escape, ['<h2>What to fix</h2>'], run.log['issues']
    real = [i for i in issues if i['fix'] in ('code', 'prompt', 'input')]
    if real:
        b.append('<div class=wrap><table><tr><th>Where</th><th>Step</th><th>What happened</th><th>What the pipeline did</th></tr>')
        b += [f"<tr><td class=n>{FIX[i['fix']]}</td><td class=n>{STEPS.get(i['step'], i['step'])}</td><td>{e(i['what'])}</td><td>{e(i['did'])}</td></tr>" for k in ('code', 'prompt', 'input') for i in real if i['fix'] == k]
        b.append('</table></div>')
    else:
        b.append('<p>No issues were logged in this run.</p>')
    b.append('<h2>What was checked</h2><p>' + (e('; '.join(done)) or 'Nothing') + '.</p>')
    if skipped:
        b.append('<h3>Not checked</h3><ul>' + ''.join(f'<li>{e(s)}</li>' for s in skipped) + '</ul>')
    b.append('<h2>Run log</h2><div class=wrap><table><tr><th>Step</th><th>Status</th><th>Result</th><th>Seconds</th></tr>')
    b += [f"<tr><td class=n>{STEPS.get(s['name'], s['name'])}</td><td class=n><span class={'ok' if s['status'] == 'ok' else 'bad'}>{s['status']}</span></td><td>{e(s['result'])}</td><td class=n>{s['seconds']}</td></tr>" for s in run.log['steps']]
    b.append('</table></div>')
    note = [i for i in issues if i['fix'] == 'none']
    if note:
        b.append('<details><summary>Notes that need no fix (' + str(len(note)) + ')</summary><ul>' + ''.join(f"<li>{e(i['what'])} {e(i['did'])}</li>" for i in note) + '</ul></details>')
    return b


def _page(run, title, b):
    e = html.escape
    (run.dir / 'report.html').write_text(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{CSS}</style></head><body>{"".join(b)}</body></html>', encoding='utf-8')


def write_extraction(run, pdf_path, title, pages, nodes, items, data, found, done, skipped):
    """The report of a run without a worksheet: what is on the drawing, and problems in the markings themselves."""
    e, b = html.escape, [f'<h1>{html.escape(title)}</h1>']
    b.append(f"<p><span class=s>No worksheet was supplied, so this run only reads the drawing.</span> Nothing was compared or judged.</p><p class=m>{len(nodes)} marked node(s) · {len({t['key'] for t in items})} different tags"
             + (f" · drawing number(s) printed: {e(', '.join(data['drawing'][:4]))}" if data['drawing'] else '') + '</p>')
    if not nodes:
        b.append('<p class=bad>No node markings were found, so the tags are listed without nodes.</p>')
    if any(p['picture'] for p in pages):
        b.append('<p class=bad>The drawing is a picture. Its tags were read from the image, so some are missing or misread.</p>')
    b.append('<h2>On the drawing</h2><p class=m>Solid boxes are in the node of that colour. Dashed boxes are beside it and need confirming.</p>')
    for p in pages:
        page = pymupdf.open(pdf_path)[p['no']]
        shape, m = page.new_shape(), page.derotation_matrix
        for t in items:
            n = t['on'][0] if t['on'] else t['node']
            if t['page'] == p['no'] and (t['how'] in ('on the marking', 'beside the marking') or t['on']):
                x = t['bbox']
                h = p['h'] * .3
                shape.draw_rect(pymupdf.Rect(x[0] - h, x[1] - h, x[2] + h, x[3] + h) * m)
                shape.finish(color=nodes[n]['colour'], width=p['h'] * .2, dashes=None if t['on'] else f"[{p['h'] * .4:.1f} {p['h'] * .3:.1f}]", fill=nodes[n]['colour'] if t['on'] else None, fill_opacity=.18)
        shape.commit()
        z = 2200 / max(page.rect.width, page.rect.height)
        jpg = page.get_pixmap(matrix=pymupdf.Matrix(z, z)).tobytes('jpeg', jpg_quality=80)
        b.append(f'<img alt="Page {p["no"] + 1} with the tags of each node boxed" src="data:image/jpeg;base64,{base64.b64encode(jpg).decode()}">')

    def table(rows, head):
        out = [f'<div class=wrap><table><tr><th>Kind</th><th>{head}</th></tr>']
        for k in dict.fromkeys(r['kind'] for r in rows):
            out.append(f"<tr><td class=n>{k}</td><td>{e(', '.join(r['tag'] for r in rows if r['kind'] == k))}</td></tr>")
        return ''.join(out) + '</table></div>'
    for n in data['nodes']:
        b.append(f"<h2><span style=\"display:inline-block;width:.8em;height:.8em;background:{n['colour']};margin-right:.4em\"></span>{n['node']}</h2>")
        for place, head in (('In the node', 'In the node'), ('Beside the marking', 'Beside the marking, please confirm')):
            if (rows := [r for r in data['tags'] if r['node'] == n['node'] and r['place'] == place]):
                b.append(table(rows, head))
    if (rows := [r for r in data['tags'] if r['place'] == 'On two markings']):
        b.append('<h2>On two markings</h2><p>' + e(', '.join(f"{r['tag']} ({r['node']})" for r in rows)) + '</p>')
    if (rows := [r for r in data['tags'] if r['place'] == 'Not in a node']):
        b.append(f"<h2>{'Not in any node' if nodes else 'Tags'}</h2>" + ('<p>Main equipment is often listed here, because a marking follows the pipes and not the vessel.</p>' if nodes else '')
                 + table([{**r, 'tag': r['tag'] + (f" (nearest {r['nearest']})" if r['nearest'] else '')} for r in rows], 'Tags'))
    if found:
        b.append('<h2>Problems in the markings</h2><div class=wrap><table><tr><th>Problem</th><th>Kind</th></tr>' + ''.join(f"<tr><td><span class=s>{e(f['title'])}</span><br>{e(f['detail'])}</td><td class=n>{dict(GROUPS)[f['group']]}</td></tr>" for f in found) + '</table></div>')
    _page(run, title, b + _tail(run, done, skipped))


def write_failed(run, title):
    e = html.escape
    bad = [i for i in run.log['issues'] if i['level'] == 'failed']
    rows = ''.join(f"<tr><td>{STEPS.get(s['name'], s['name'])}</td><td class={'ok' if s['status'] == 'ok' else 'bad'}>{s['status']}</td><td>{e(s['result'])}</td></tr>" for s in run.log['steps'])
    (run.dir / 'report.html').write_text(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title><style>{CSS}</style></head><body><h1>{e(title)}</h1><p class=bad>The run stopped: {e(bad[-1]["what"] if bad else "unknown")}</p>'
                                         f'<p>{FIX[bad[-1]["fix"]] if bad else ""}. No findings are reported, because they could not be trusted.</p><table><tr><th>Step</th><th>Status</th><th>Result</th></tr>{rows}</table></body></html>', encoding='utf-8')


def load_key(path):
    return json.loads(open(path, encoding='utf-8').read())
