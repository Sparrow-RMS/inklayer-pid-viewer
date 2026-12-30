"""Step 3: the tags on the drawing, and which node's marking each one belongs to."""
import math
import re

from . import reading
from .core import LINE_RE, NOT_TAGS, QUOTES, TAG_RE, box_gap, key, parse_tags, shape_dist, union

ON = 1.6       # text heights: the marking runs over the item or its lettering
BESIDE = 6.0   # text heights: beside a marked line
CLEAR = 1.6    # the next node must be this many times further away


def _upright(t):
    """The token's box as seen by someone reading it, so lettering on a turned page or along a riser pairs up the same way."""
    (dx, dy), (x0, y0, x1, y1) = t.get('dir', (1, 0)), t['bbox']
    pts = [(x * dx + y * dy, y * dx - x * dy) for x in (x0, x1) for y in (y0, y1)]
    return [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]


def _tokens_to_tags(page):
    h, out = page['h'], []
    toks = [t for t in page['tokens'] if not any(b[0] - 1 <= t['bbox'][0] and t['bbox'][2] <= b[2] + 1 and b[1] - 1 <= t['bbox'][1] and t['bbox'][3] <= b[3] + 1 for b in page['labels'])]
    for t in toks:
        for g in parse_tags(t['text']):
            out.append({**g, 'bbox': t['bbox'], 'source': t['source'], 'alone': key(t['text']) == g['key'], **({'bubble': True} if t.get('bubble') else {})})
    # An instrument bubble prints its letters above its number.
    letters = [t for t in toks if re.fullmatch(r'[A-Z]{1,5}', t['text'])]
    numbers = [t for t in toks if re.fullmatch(r'\d{2,5}[A-Z]?', t['text'])]
    for a in letters:
        best = None
        for b in numbers:
            if a.get('dir', (1, 0)) != b.get('dir', (1, 0)):
                continue
            p, q = _upright(a), _upright(b)
            dx, dy = abs((p[0] + p[2]) - (q[0] + q[2])) / 2, q[1] - p[3]
            if dx <= h * .9 and -h * .6 <= dy <= h * .9 and (best is None or dx + abs(dy) < best[0]):
                best = (dx + abs(dy), b)
        if best:
            b = best[1]
            out.append({'tag': f"{a['text']}-{b['text']}", 'key': key(a['text'] + b['text']), 'kind': 'tag', 'prefix': a['text'], 'number': b['text'], 'source': a['source'], 'alone': True, 'bubble': True,
                        'bbox': union([a['bbox'], b['bbox']])})
    return out


def build(run, pages, nodes, step):
    items = []
    for page in pages:
        h = page['h']
        by_node = {n: [s for s in v['shapes'] if s['page'] == page['no']] for n, v in nodes.items()}
        for t in _tokens_to_tags(page):
            dist = sorted((min(shape_dist(s, t['bbox']) for s in shapes) / h, n) for n, shapes in by_node.items() if shapes)
            t.update(page=page['no'], on=[], node=None, how=None)
            t.pop('pos', None)
            if t['source'] in ('ocr', 'model'):
                t['doubtful'] = not reading.agreed(page, t['key'], t['bbox'])
            if dist:
                t['on'] = [n for d, n in dist if d <= ON]
                if len(t['on']) == 1:
                    t.update(node=t['on'][0], how='on the marking')
                elif not t['on'] and (len(dist) == 1 or dist[1][0] >= CLEAR * dist[0][0]):
                    t.update(node=dist[0][1], how='beside the marking' if dist[0][0] <= BESIDE else 'nearest marking')
                t['gap'] = round(dist[0][0], 1)
                t['near'] = [n for d, n in dist if d <= BESIDE]
            items.append(t)
    seen, unique = set(), []
    for t in items:
        k = (t['key'], t['page'], round(t['bbox'][0]), round(t['bbox'][1]))
        if k not in seen:
            seen.add(k)
            unique.append(t)
    if not unique:
        run.issue('inventory', 'No tags were recognised on the drawing.', 'Tag checks are skipped.', 'code', 'failed')
    step['result'] = f"{len({t['key'] for t in unique})} different tags in {len(unique)} places; {sum(t['how'] == 'on the marking' for t in unique)} places lie on a marking"
    return unique


def _codes(text):
    """Long codes that could be a drawing's number: letters and digits in three or more parts, and not part of a pipe number."""
    return [m for m in re.findall(r'\b[A-Z0-9]{1,10}(?:[-/][A-Z0-9]{1,10}){2,}\b(?!\s?")', LINE_RE.sub(' ', text.upper().translate(QUOTES)))
            if re.search(r'[A-Z]', m) and re.search(r'\d', m) and not parse_tags(m)]


def _cited(text):
    """The words of a workbook's drawing field that could be a number, however few parts it kept."""
    words = (w.strip('."\'') for w in re.split(r'[\s,;:()&]+', text.upper().translate(QUOTES)))
    return [w for w in words if re.search(r'[A-Z]', w) and re.search(r'\d', w) and len(key(w)) >= (6 if re.search(r'[-/]', w) else 8)]


def is_item(word):
    """Whether the whole word is an item of the plant: a tag, alone or paired (P-901A/B), or a pipe number."""
    m = TAG_RE.fullmatch(word)
    return bool(LINE_RE.fullmatch(word) or m and m[2] not in NOT_TAGS)


def drawing_refs(pages, sheet=None):
    """The codes printed on the drawing that could be its own number. One the workbook cites also counts when a reader of a
    picture saw it, however it was hyphenated, whole or as its end. Those only one reader got go into page['unsure_refs']."""
    out, sure = set(), set()
    for p in pages:
        for t in p['tokens']:
            for m in _codes(t['text']):
                out.add(m)
                if t.get('source') not in ('ocr', 'model') or reading.agreed(p, key(m), t['bbox']):
                    sure.add(m)
    if sheet:
        for text in [n['drawing'] for n in sheet['nodes'].values()] + [u['text'] for u in sheet.get('loose', ()) if u['label'] == 'drawing']:
            for m in _cited(text):
                # shortcut: a drawing numbered like a tag (M-1001) is not recognised from the workbook; tell the two apart by the title block when a set has one
                if is_item(m):
                    continue
                k = key(m)
                places = [(p, box) for p in pages for found in p.get('readers', {}).values() for x, box in found if x.endswith(k)]   # not only its start
                if places:
                    out.add(m)
                    if any(reading.agreed(p, k, box, within=True) for p, box in places):
                        sure.add(m)
    for p in pages:
        if 'readers' in p:
            p['unsure_refs'] = sorted(out - sure)
    return sorted(out)


def paint_gaps(pages, nodes):
    """Stretches of marking with no drawn line under them. Only for drawings kept as lines, not pictures."""
    from .core import seg_point
    from .sheet import chroma
    out = []
    for page in pages:
        if page['picture']:
            continue
        h = page['h']
        cells = {}
        for s in page['shapes']:
            if s['kind'] != 'drawn' or not s['stroke'] or chroma(s['stroke']) > .18 or min(s['stroke']) > .9:
                continue
            for g in s['segs']:
                n = max(1, int(math.hypot(g[2] - g[0], g[3] - g[1]) / (4 * h)))
                for i in range(n + 1):
                    c = (int((g[0] + (g[2] - g[0]) * i / n) / (4 * h)), int((g[1] + (g[3] - g[1]) * i / n) / (4 * h)))
                    cells.setdefault(c, []).append(g)
        for nid, node in nodes.items():
            for s in node['shapes']:
                loop = s['segs'] and math.dist(s['segs'][0][:2], s['segs'][-1][2:]) < h   # an outline round equipment need not lie on a line
                if s['page'] != page['no'] or s['area'] or s['closed'] or loop:
                    continue
                tol = max(s['width'], h * .35)
                for g in s['segs']:
                    L = math.hypot(g[2] - g[0], g[3] - g[1])
                    n, start, begun = max(1, int(L / (h * .25))), None, 0
                    for i in range(n + 2):
                        bare = False
                        if i <= n:
                            x, y = g[0] + (g[2] - g[0]) * i / n, g[1] + (g[3] - g[1]) * i / n
                            cx, cy = int(x / (4 * h)), int(y / (4 * h))
                            bare = not any(seg_point(x, y, q) <= tol for a in (-1, 0, 1) for b in (-1, 0, 1) for q in cells.get((cx + a, cy + b), ()))
                        if bare and start is None:
                            start, begun = (x, y), i
                        if not bare and start is not None:
                            j = min(i, n)
                            end = (g[0] + (g[2] - g[0]) * j / n, g[1] + (g[3] - g[1]) * j / n)
                            # Bare in the middle only: the drawn line breaks to let another pass, which is normal drafting.
                            past = L - math.dist((g[0], g[1]), end)   # how far the marking goes on over a drawn line
                            if math.dist(start, end) >= 1.2 * h and (math.dist((g[0], g[1]), start) < 2 * h or past < 2 * h):
                                box = [min(start[0], end[0]), min(start[1], end[1]), max(start[0], end[0]), max(start[1], end[1])]
                                others = [m for m, v in nodes.items() if m != nid and any(shape_dist(o, box) <= h * .3 for o in v['shapes'] if o['page'] == page['no'])]
                                out.append({'node': nid, 'page': page['no'], 'bbox': box, 'length': round(math.dist(start, end) / h, 1), 'touches': others})
                            start = None
    return out
