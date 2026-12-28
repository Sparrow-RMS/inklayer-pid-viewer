"""Step 2: find the client's node markings and separate them from the drawing.

A node marking is a colour that carries a node label. Colour alone is not enough, because many plants colour pipes by
service. The evidence, strongest first: the label sits in a small shape of that colour, the label is written in that
colour, or the label is a comment beside it. What cannot be tied to one node is reported, not guessed.
"""
import math
import statistics

from .core import Stop, box_gap, node_id, shape_dist, union
from .sheet import chroma

CHROMA = 0.18       # channel spread above which a colour is a colour
SAME = 0.12         # RGB distance within which two colours are one pen
BADGE = 9.0         # text heights: a label's box or circle is no bigger than this
REACH = 12.0        # text heights: how far a label may sit from the marking it names
THICK = 2.0         # times the sheet's usual line weight: paint is drawn wider than pipes


def _pen(shape):
    """The shape's own colour: its stroke, or its fill when the outline is black or absent."""
    for c in (shape['stroke'], shape['fill']):
        if c and chroma(c) > CHROMA:
            return c
    return None


def _labels(page, small, h):
    out = []
    for t in page['tokens']:
        if t['source'] == 'note' or len(t['text']) > 60:
            continue
        cx, cy = (t['bbox'][0] + t['bbox'][2]) / 2, (t['bbox'][1] + t['bbox'][3]) / 2
        holder = min((s for s in small if s['bbox'][0] <= cx <= s['bbox'][2] and s['bbox'][1] <= cy <= s['bbox'][3]),
                     key=lambda s: (s['bbox'][2] - s['bbox'][0]) * (s['bbox'][3] - s['bbox'][1]), default=None)
        if holder and (nid := node_id(t['text'], bare=True)):
            out.append({'node': nid, 'text': t['text'], 'bbox': holder['bbox'], 'pen': _pen(holder), 'how': 'label box'})
        elif t['colour'] and chroma(t['colour']) > CHROMA and (nid := node_id(t['text'])):
            out.append({'node': nid, 'text': t['text'], 'bbox': t['bbox'], 'pen': t['colour'], 'how': 'coloured label'})
        elif t['source'] == 'comment' and (nid := node_id(t['text'])):
            out.append({'node': nid, 'text': t['text'], 'bbox': t['bbox'], 'pen': None, 'how': 'comment'})
        elif t['text'].upper().startswith('NODE') and (nid := node_id(t['text'])):
            out.append({'node': nid, 'text': t['text'], 'bbox': t['bbox'], 'pen': None, 'how': 'printed label'})
    return out


def _groups(shapes, h):
    """Shapes that touch, as lists."""
    groups = []
    for s in shapes:
        hit = [g for g in groups if any(box_gap(s['bbox'], o['bbox']) <= h and (s['area'] or o['area'] or shape_dist(o, s['bbox']) <= h) for o in g)]
        groups = [g for g in groups if g not in hit] + [[s, *(o for g in hit for o in g)]]
    return groups


def find(run, pages, step, needed=True):
    nodes, others, unclear, labels_all = {}, [], [], []
    for page in pages:
        h = page['h']
        dark = [s['width'] for s in page['shapes'] if s['kind'] == 'drawn' and s['width'] and s['stroke'] and chroma(s['stroke']) < CHROMA and max(s['stroke']) < .9]
        usual = statistics.median(dark) if dark else 0.0
        coloured = []
        for s in page['shapes']:
            s['h'] = h
            pen = _pen(s)
            s['area'] = bool(s['fill'] and chroma(s['fill']) > CHROMA and s['closed']) or (s['kind'] == 'annotation' and s['closed'])
            if pen:
                coloured.append({**s, 'pen': pen, 'page': page['no']})
        size = lambda s: max(s['bbox'][2] - s['bbox'][0], s['bbox'][3] - s['bbox'][1])
        small = [s for s in coloured if s['closed'] and h * .8 < size(s) <= BADGE * h or s['kind'] == 'drawn' and s['fill'] and h * .8 < size(s) <= BADGE * h]
        labels = _labels(page, small, h)
        for s in coloured:   # a number typed into the marking's own comment names it outright
            if s['kind'] == 'annotation' and (nid := node_id(s['text'])):
                s['node'] = nid
        badge_boxes = [lab['bbox'] for lab in labels if lab['how'] == 'label box']
        body = [s for s in coloured if s['bbox'] not in badge_boxes]

        pens = []
        for s in body:
            pen = next((p for p in pens if math.dist(p['colour'], s['pen']) < SAME), None)
            if pen is None:
                pens.append(pen := {'colour': s['pen'], 'shapes': [], 'labels': []})
            pen['shapes'].append(s)
        for p in pens:   # keep what is drawn like paint; thinner strokes of the same colour are arrowheads or service colours
            paint = [s for s in p['shapes'] if s['kind'] == 'annotation' or s['area'] or s['opacity'] < .95 or (usual and s['width'] >= THICK * usual)]
            p['paint'], p['thin'] = paint, [s for s in p['shapes'] if not any(s is o for o in paint)]
        for lab in labels:
            cand = [p for p in pens if p['paint'] and lab['pen'] and math.dist(p['colour'], lab['pen']) < SAME]
            if not cand and not lab['pen']:
                near = sorted(((min(shape_dist(s, lab['bbox']) for s in p['paint']), i) for i, p in enumerate(pens) if p['paint']))
                cand = [pens[near[0][1]]] if near and near[0][0] <= REACH * h else []
            if cand:
                cand[0]['labels'].append(lab)
                labels_all.append({**lab, 'page': page['no']})
            elif lab['how'] == 'label box' and any(math.dist(lab['pen'], o['pen']) < SAME and o is not lab for o in labels):
                continue
            elif lab['how'] != 'label box' or lab['text'].upper().startswith('N'):
                unclear.append({'page': page['no'], 'bbox': lab['bbox'], 'nodes': [lab['node']], 'why': 'label without a marking'})

        for p in pens:
            if not p['paint']:
                others.append({'page': page['no'], 'colour': p['colour'], 'shapes': len(p['shapes']), 'why': 'no thicker than the drawing\'s own lines'})
                continue
            names = {lab['node'] for lab in p['labels']} | {s['node'] for s in p['paint'] if s.get('node')}
            if not names:
                big = union(s['bbox'] for s in p['paint'])
                others.append({'page': page['no'], 'colour': p['colour'], 'shapes': len(p['paint']), 'why': 'looks like paint but has no node label'})
                if any(s['kind'] == 'annotation' or s['opacity'] < .95 for s in p['paint']):
                    unclear.append({'page': page['no'], 'bbox': big, 'nodes': [], 'why': 'marking without a label'})
                continue
            if len(names) == 1:
                for s in p['paint']:
                    s['node'] = s.get('node') or next(iter(names))
            else:   # one pen for several nodes: split into touching groups and go by the nearest label
                for g in _groups(p['paint'], h):
                    own = {s['node'] for s in g if s.get('node')}
                    if not own:
                        d = sorted((min(shape_dist(s, lab['bbox']) for s in g), lab['node']) for lab in p['labels'])
                        own = {n for x, n in d if x <= REACH * h and x - d[0][0] <= h}
                    if len(own) == 1:
                        for s in g:
                            s['node'] = next(iter(own))
                    else:
                        unclear.append({'page': page['no'], 'bbox': union(s['bbox'] for s in g), 'nodes': sorted(own or names), 'why': 'one colour is used for several nodes'})
            for s in p['paint']:
                if s.get('node'):
                    n = nodes.setdefault(s['node'], {'id': s['node'], 'colour': p['colour'], 'shapes': [], 'pages': []})
                    n['shapes'].append(s)
                    if page['no'] not in n['pages']:
                        n['pages'].append(page['no'])
        page['paint'] = [s for p in pens for s in p['paint'] if s.get('node')]
        page['usual_line'] = usual
        page['labels'] = [lab['bbox'] for lab in labels]
    if not nodes:
        why = ('No node markings were found: no coloured marking carries a node label.' + (f' Colours seen: {len(others)}.' if others else ' The page has no coloured shapes; markings that are part of a picture cannot be read yet.'))
        if needed:
            raise Stop(why, 'code')
        run.issue('markings', why, 'Listed the tags without nodes.', 'input')
        step['result'] = 'no node markings found'
    for o in others:
        run.issue('markings', f"Colour #{''.join(f'{round(v * 255):02x}' for v in o['colour'])} on page {o['page'] + 1} ({o['shapes']} shapes) was not used: it {o['why']}." if 'looks' in o['why'] else
                  f"Colour #{''.join(f'{round(v * 255):02x}' for v in o['colour'])} on page {o['page'] + 1} ({o['shapes']} shapes) was not used: it is {o['why']}.", 'Left it as part of the drawing.', 'none', 'note')
    if nodes:
        step['result'] = f"{len(nodes)} nodes: {', '.join(sorted(nodes, key=lambda s: (len(s), s)))}"
    return nodes, unclear, labels_all
