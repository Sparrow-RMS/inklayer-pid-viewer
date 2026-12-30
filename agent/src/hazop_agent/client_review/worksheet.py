"""Step 4: read the client's Excel worksheet as deviation -> cause -> consequence -> safeguards, actions.

Column names are matched by meaning. A cell merged down several rows, or left blank under a filled one, belongs to the
item above it. Every value keeps the cell it came from.
"""
import re

import openpyxl
from openpyxl.utils import get_column_letter as letter

from .core import Stop, node_id, parse_tags

COLUMNS = {
    'ref': r'(s\.?\s*no|sr\.?\s*no|ref|no|item|#|id)\.?',
    'node': r'(hazop\s*)?node(\s*(no|number|id|#|ref))?\.?',
    'node_name': r'node\s*(description|name|title)',
    'intent': r'(design\s*)?intent(ion)?',
    'scope': r'(major\s*)?equipment(\s*(tags?|list|included))?|lines?(\s*/\s*equipment)?',
    'boundary': r'(node\s*)?(boundar(y|ies)|limits)',
    'drawing': r'(p\s*&\s*id|pid|drawing|dwg|drg|study)s?(\s*(no|number|ref|reference))?s?\.?',
    'guideword': r'guide\s*-?\s*words?',
    'parameter': r'(process\s*)?param(eter)?s?',
    'deviation': r'(process\s*)?deviations?',
    'cause': r'((possible|potential|credible)\s*)?causes?',
    'consequence': r'((possible|potential|ultimate|unmitigated)\s*)?(consequences?|effects?)(\s*\(.*\))?',
    'safeguard': r'((existing|current|present)\s*)?(safeguards?|protections?|controls?|barriers?)(\s*(credited|\(.*\)))?',
    'action': r'(recommendations?|(recommended\s*)?actions?(\s*(required|items?))?)(\s*/\s*(recommendations?|actions?))?',
    'severity': r's|sev(erity)?|c(onseq)?\s*rank',
    'likelihood': r'l|likelihood|p(rob(ability)?)?|f(req(uency)?)?',
    'risk': r'r|rr|risk(\s*(rank(ing)?|rating|level))?',
    'owner': r'owner|by|action\s*by|responsib(le|ility)(\s*party)?|assigned\s*to',
    'status': r'status',
}
COLUMNS = {k: re.compile(rf'\s*(?:{v})\s*[:*]?\s*', re.I) for k, v in COLUMNS.items()}
CORE = {'deviation', 'cause', 'consequence', 'safeguard', 'guideword', 'parameter'}
META = ('node', 'node_name', 'intent', 'scope', 'boundary', 'drawing')
NUMBERING = re.compile(r'^\s*(?:\d+(?:\.\d+)*[.)]?\s+|[•\-*▪]\s+)')

GUIDE = [('REVERSE', r'revers\w*|back\s*-?\s*flow\w*|backs? up'), ('OTHER THAN', r'other\s*than|mis-?direct\w*|mis-?rout\w*|wrong'), ('AS WELL AS', r'as\s*well\s*as|contaminat\w*'),
         ('PART OF', r'part\s*of'), ('NO', r'no|none|loss\s*of|zero|nil'), ('MORE', r'more|high(er)?|excess\w*|over\w*'), ('LESS', r'less|low(er)?|reduced|under\w*|restricted')]
PARAM = [('flow', r'flow'), ('pressure', r'press(ure)?|over-?pressur\w*|vacuum'), ('temperature', r'temp(erature)?'), ('level', r'level|overfill\w*|overflow\w*'),
         ('composition', r'composition|contaminat\w*|quality|phase|concentration'), ('mixing', r'mixing|agitation'), ('other', r'others?|general|utilit(y|ies)|service|operation|maintenance|safety|corrosion|static|ignition|power|fire')]


def words(text, table):
    return [name for name, rx in table if re.search(rf'\b(?:{rx})\b', text or '', re.I)]


def classify(guideword, parameter, deviation):
    """(parameters, guide words) as lists: 'No / less flow' covers two."""
    head = re.split(r'[:;]', deviation or '')[0]
    return words(parameter, PARAM) or words(head, PARAM) or words(deviation, PARAM), words(guideword, GUIDE) or words(head, GUIDE)


def clean(text):
    return NUMBERING.sub('', str(text)).strip()


def _split(text):
    """One cell may list several items on separate lines."""
    parts = [clean(p) for p in re.split(r'\n+|;\s+(?=[A-Z])', str(text)) if clean(p)]
    return parts or []


def _header(line):
    found = {}
    for c, v in line.items():
        for name, rx in COLUMNS.items():
            if name not in found and len(v) < 60 and rx.fullmatch(v):
                found[name] = c
                break
    return found if len(CORE & set(found)) >= 2 or len(CORE & set(found)) >= 1 and len(found) >= 5 else None


def read(run, path, step):
    wb, raw = openpyxl.load_workbook(path, data_only=True), openpyxl.load_workbook(path)
    nodes, devs, unread, uncached, seen_cols, trailing = {}, [], [], 0, {}, []

    def node(nid, sheet, cell):
        return nodes.setdefault(nid, {'id': nid, 'name': '', 'intent': '', 'scope': '', 'boundary': '', 'drawing': '', 'sheet': sheet, 'cell': cell, 'cells': {}})

    for ws in wb.worksheets:
        if ws.sheet_state != 'visible':
            continue
        cols, current, table = None, None, False
        if (nid := node_id(ws.title)):
            current = nid
            node(nid, ws.title, 'A1')
        dev = cause = cons = None
        for r in range(1, ws.max_row + 1):
            line = {c: str(v).strip() for c in range(1, ws.max_column + 1) if (v := ws.cell(r, c).value) is not None and str(v).strip()}
            for c in range(1, ws.max_column + 1):
                f = raw[ws.title].cell(r, c).value
                uncached += isinstance(f, str) and f.startswith('=') and ws.cell(r, c).value is None
            if not line:
                continue
            if (head := _header(line)):
                cols, table = head, True
                seen_cols[ws.title] = {k: letter(c) for k, c in head.items()} | {'(not recognised)': [line[c] for c in line if c not in head.values()]}
                dev = cause = cons = None
                continue
            # headings above or between tables: "Node 3: OWS pit", or a label with its value beside it
            cells, took = sorted(line.items()), False
            in_table = cols and any(line.get(cols.get(k, -1)) for k in ('deviation', 'cause', 'consequence', 'safeguard'))
            if not in_table or len(line) <= 2 and not cols:
                for i, (c, v) in enumerate(cells):
                    label = next((n for n in META if COLUMNS[n].fullmatch(v)), None)
                    value, at = (cells[i + 1][1], cells[i + 1][0]) if label and i + 1 < len(cells) else (None, c)
                    if not label and (m := re.match(r'([^:\n]{2,30}):\s*(.+)', v, re.S)):
                        label = next((n for n in META if COLUMNS[n].fullmatch(m[1].strip())), None)
                        value, at = m[2] if label else None, c
                    if (label in (None, 'node')) and (nid := node_id(value, bare=True) if label == 'node' and value else node_id(v)):
                        current, took = nid, True
                        dev = cause = cons = None
                        n = node(nid, ws.title, f'{letter(at)}{r}')
                        n['name'] = n['name'] or re.sub(r'^\W*(?:HAZOP\s+)?(?:NODE|N)?\s*(?:NO\.?)?\s*[-#.:]?\s*\d+[A-Z]?\s*[-:.–—]*\s*', '', value or v, flags=re.I)
                    elif label and value and label != 'node' and current:
                        took, k = True, 'name' if label == 'node_name' else label
                        n = node(current, ws.title, f'{letter(at)}{r}')
                        n[k] = n[k] or value
                        n['cells'].setdefault(k, (ws.title, f'{letter(at)}{r}'))
                    elif label and value and label != 'node':
                        took = True
                        unread.append({'sheet': ws.title, 'cell': f'{letter(at)}{r}', 'text': value, 'label': label})
            if took or not cols:
                continue
            get = lambda k: line.get(cols.get(k, -1), '')
            at = lambda k: f'{letter(cols[k])}{r}'
            if get('node') and (nid := node_id(get('node'), bare=True)):
                if nid != current:
                    dev = cause = cons = None
                current = nid
                n = node(nid, ws.title, at('node'))
                for k, src in (('name', 'node_name'), ('intent', 'intent'), ('scope', 'scope'), ('boundary', 'boundary'), ('drawing', 'drawing')):
                    if get(src) and not n[k]:
                        n[k] = get(src)
                        n['cells'][k] = ws.title, at(src)
            if not current:
                trailing.append(f'{ws.title} row {r}')
                continue
            if get('drawing') and (ws.title, at('drawing')) != nodes[current]['cells'].get('drawing'):   # a row may name its own drawing
                unread.append({'sheet': ws.title, 'cell': at('drawing'), 'text': get('drawing'), 'label': 'drawing', 'node': current})
            filled = [k for k in ('cause', 'consequence', 'safeguard', 'action') if get(k)]
            starts = [k for k in ('guideword', 'parameter', 'deviation') if get(k)]
            if not filled:
                if len(starts) >= 2 or get('ref') and starts:   # a deviation listed with nothing worked out
                    pass
                else:           # a footer, or a parameter heading on its own row
                    continue
            if starts and not (dev and all(get(k) == dev['raw'].get(k, '') for k in starts)):
                p, g = classify(get('guideword'), get('parameter'), get('deviation'))
                dev = {'node': current, 'sheet': ws.title, 'row': r, 'raw': {k: get(k) for k in starts}, 'params': p, 'guides': g, 'causes': [],
                       'text': clean(get('deviation')) or f"{get('guideword')} {get('parameter')}".strip(), 'cell': at(starts[-1])}
                devs.append(dev)
                cause = cons = None
            if dev is None:
                trailing.append(f'{ws.title} row {r}')
                continue
            if get('cause'):
                cause = {'text': clean(get('cause')), 'items': _split(get('cause')), 'cell': at('cause'), 'row': r, 'consequences': []}
                dev['causes'].append(cause)
                cons = None
            if get('consequence') or cause and cons is None and (get('safeguard') or get('action')):
                if cause is None:
                    cause = {'text': '', 'items': [], 'cell': at('consequence') if 'consequence' in cols else dev['cell'], 'row': r, 'consequences': []}
                    dev['causes'].append(cause)
                cons = {'text': clean(get('consequence')), 'cell': at('consequence') if 'consequence' in cols else cause['cell'], 'row': r, 'safeguards': [], 'actions': [],
                        'severity': get('severity'), 'likelihood': get('likelihood'), 'risk': get('risk'), 'risk_cell': at('risk') if 'risk' in cols else None}
                cause['consequences'].append(cons)
            if cons is not None:
                cons['safeguards'] += [{'text': s, 'cell': at('safeguard')} for s in _split(get('safeguard'))] if get('safeguard') else []
                cons['actions'] += [{'text': s, 'cell': at('action'), 'owner': get('owner')} for s in _split(get('action'))] if get('action') else []
        if not table:
            unread.append({'sheet': ws.title, 'cell': '', 'text': '', 'label': 'sheet'})
    if not nodes or not devs:
        raise Stop('No HAZOP table was recognised in the workbook.' if not seen_cols else 'The worksheet does not say which node its rows belong to.' if trailing else 'The HAZOP table has no rows.', 'code')
    for s in [u['sheet'] for u in unread if u['label'] == 'sheet']:
        run.issue('worksheet', f'Sheet "{s}" has no HAZOP table that could be recognised.', 'Skipped it.', 'none', 'note')
    for s, c in seen_cols.items():
        if c['(not recognised)']:
            run.issue('worksheet', f"Sheet \"{s}\" has columns that were not recognised: {', '.join(c['(not recognised)'])}.", 'Ignored them.', 'code')
    if trailing:
        run.issue('worksheet', f'{len(trailing)} row(s) could not be placed under a node or deviation: {", ".join(trailing[:5])}.', 'Ignored them.', 'code')
    if uncached:
        run.issue('worksheet', f'{uncached} formula cell(s) have no saved value.', 'Read as blank. Severity and likelihood are read from their own columns.', 'none', 'note')
    odd = [d for d in devs if not (d['params'] and d['guides']) and 'other' not in d['params']]
    if odd:
        run.issue('worksheet', f"{len(odd)} deviation(s) could not be matched to a parameter and guide word, e.g. \"{odd[0]['text'][:60]}\" ({odd[0]['cell']}).", 'Kept them, but left them out of the required-deviation check.', 'none', 'note')
    for n in nodes.values():
        n['tags'] = parse_tags(' '.join((n['name'], n['intent'], n['scope'], n['boundary'])))
    step['result'] = f"{len(nodes)} node(s), {len(devs)} deviations, {sum(len(d['causes']) for d in devs)} causes, {sum(len(c['consequences']) for d in devs for c in d['causes'])} consequences"
    return {'nodes': nodes, 'deviations': devs, 'columns': seen_cols, 'loose': [u for u in unread if u['label'] != 'sheet']}


def cell_texts(path):
    """{(sheet, cell): text}, for checking quotes."""
    wb = openpyxl.load_workbook(path, data_only=True)
    return {(ws.title, c.coordinate): str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None}
