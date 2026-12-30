"""Drawing only: when no worksheet is supplied, list what the drawing shows, node by node. Nothing is compared or judged."""
import re

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .core import LINE_RE
from .sheet import lines

KINDS = ['Equipment and other', 'Lines', 'Valves', 'Instruments', 'Interlocks', 'Nozzles']
PLACES = ['In the node', 'Beside the marking', 'On two markings', 'Not in a node']


def kind(t, services, nozzles):
    if t['kind'] != 'tag':
        return 'Lines' if t['kind'] == 'line' else 'Nozzles'
    if t['prefix'] in nozzles and not t.get('bubble'):
        return 'Nozzles'
    if t['prefix'] in services:   # part of a pipe number whose size was not read
        return 'Lines'
    if len(t['prefix']) > 1 and t['prefix'].endswith('V'):
        return 'Valves'
    if t.get('bubble'):
        return 'Interlocks' if t['prefix'] == 'I' else 'Instruments'
    return 'Equipment and other'


def build(pages, nodes, items, refs, step):
    """{'drawing': [...], 'nodes': [...], 'tags': [one row per tag and node], 'notes': [...]}"""
    services = {m for t in items if t['kind'] == 'line' for m in re.findall(r'[A-Z]{2,5}(?=-)', t['tag'])}
    nozzles = {t['prefix'] for t in items if t['kind'] == 'nozzle' and len(t['prefix']) == 1}   # letters this drawing uses for nozzles
    both = {t['key'] for t in items if t['source'] in ('ocr', 'model') and not t.get('doubtful')}   # certain if one printing of it is
    rows = {}
    for t in items:
        if len(t['on']) > 1:
            node, place = '/'.join(sorted(t['on'])), 'On two markings'
        else:
            node, place = t['node'], {'on the marking': 'In the node', 'beside the marking': 'Beside the marking'}.get(t['how'], 'Not in a node')
        row = {'tag': t['tag'], 'kind': kind(t, services, nozzles), 'node': node if place != 'Not in a node' else None, 'nearest': node if place == 'Not in a node' else None,
               'place': place, 'gap': t.get('gap'), 'page': t['page'] + 1, 'printed': 1, 'read_from': 'text' if t['source'] not in ('ocr', 'model') else 'picture, both readers' if t['key'] in both else 'picture, model only' if t['source'] == 'model' else 'picture, text reader only'}
        old = rows.get((t['key'], node))
        if old:
            row['printed'] += old['printed']
            if PLACES.index(old['place']) <= PLACES.index(place):
                row = {**old, 'printed': row['printed']}
        rows[t['key'], node] = row
    placed = {k for (k, _), r in rows.items() if r['place'] != 'Not in a node'}
    loose, kept = {}, []
    for (k, _), r in rows.items():
        if r['place'] != 'Not in a node':
            kept.append(r)
        elif k in loose:   # one row per unplaced tag, naming every node it is near
            o = loose[k]
            o.update(printed=o['printed'] + r['printed'], nearest='/'.join(sorted({*(o['nearest'] or '').split('/'), *(r['nearest'] or '').split('/')} - {''})) or None)
        elif k not in placed:   # a second printing of a placed tag is not a second item
            loose[k] = r
            kept.append(r)
    rows = kept
    order = lambda r: (r['node'] is None, len(r['node'] or ''), r['node'] or '', PLACES.index(r['place']), KINDS.index(r['kind']), r['tag'])
    rows.sort(key=order)
    notes = list(dict.fromkeys(t['text'] for p in pages for t in lines(p) if len(t['text']) > 25 and not LINE_RE.search(t['text'])))
    out = {'drawing': refs, 'pages': len(pages), 'nodes': [{'node': n, 'colour': '#' + ''.join(f'{round(v * 255):02x}' for v in nodes[n]['colour']), 'pages': [p + 1 for p in nodes[n]['pages']],
                                                            'in_node': sum(r['node'] == n and r['place'] == 'In the node' for r in rows), 'beside': sum(r['node'] == n and r['place'] == 'Beside the marking' for r in rows)}
                                                           for n in sorted(nodes, key=lambda s: (len(s), s))], 'tags': rows, 'notes': notes}
    step['result'] = f"{len(rows)} entries: " + ', '.join(f"{sum(r['place'] == p for r in rows)} {p[0].lower() + p[1:]}" for p in PLACES)
    return out


def write_xlsx(data, path):
    wb = openpyxl.Workbook()
    for title, head, body in (
            ('Nodes', ['Node', 'Colour', 'Page', 'Tags in the node', 'Beside, to confirm'], [[n['node'], n['colour'], ', '.join(map(str, n['pages'])), n['in_node'], n['beside']] for n in data['nodes']]),
            ('Tags', ['Tag', 'Kind', 'Node', 'Placement', 'Nearest node', 'Distance (text heights)', 'Page', 'Times printed', 'Read from'],
             [[r['tag'], r['kind'], r['node'], r['place'], r['nearest'], r['gap'], r['page'], r['printed'], r['read_from']] for r in data['tags']]),
            ('Notes', ['Printed text'], [[t] for t in data['notes']])):
        ws = wb.create_sheet(title)
        ws.append(head)
        for row in body:
            ws.append(row)
            for c in ws[ws.max_row]:   # printed text is never a formula
                if isinstance(c.value, str):
                    c.data_type = 's'
        for c in ws[1]:
            c.font = Font(bold=True)
        for i in range(1, len(head) + 1):
            ws.column_dimensions[get_column_letter(i)].width = min(70, 3 + max(len(str(ws.cell(r, i).value or '')) for r in range(1, ws.max_row + 1)))
        ws.freeze_panes = 'A2'
        if ws.max_row > 1:
            ws.auto_filter.ref = ws.dimensions
    del wb['Sheet']
    wb.save(path)
