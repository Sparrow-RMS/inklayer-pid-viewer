"""HAZOP worksheet -> XLSX, one sheet per node, styled by a template.

A template is a folder with template.json (+ its logo). Built-in ones live in
xlsx_templates/; HAZOP_XLSX_TEMPLATES may name another folder of template
folders, which wins on name clashes. Any template only has to say what differs
from "sparrow": colours merge key by key, every other key replaces the default.
What a template cannot change is the layout rule: a cause cell spans its
consequences, a consequence cell spans its safeguard / recommendation rows.
"""
import json
import math
import os
import re
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.drawing.image import Image
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BUILTIN = Path(__file__).parent / 'xlsx_templates'
DEFAULT = 'sparrow'
FIRST = 2  # column A is a margin

# key -> indent level. 0 = deviation (parameter, guide word, text), 1 = cause, 2 = consequence (also S / L / risk), 3 = one row per safeguard / recommendation.
LEVEL = {'parameter': 0, 'guideword': 0, 'deviation': 0, 'cause': 1, 'consequence': 2, 'severity': 2, 'likelihood': 2, 'risk': 2,
         'safeguards': 3, 'recommendation': 3, 'owner': 3, 'status': 3}
DEVIATION_KEYS = ('parameter', 'guideword', 'deviation')
CENTERED = {'severity', 'likelihood', 'risk'}
META = {'node': 'Node', 'study': 'Study', 'exported': 'Exported'}
HEX = re.compile(r'^[0-9A-Fa-f]{6}$')


def _roots():
    extra = os.environ.get('HAZOP_XLSX_TEMPLATES')
    return ([Path(extra)] if extra else []) + [BUILTIN]


def load_template(name=DEFAULT):
    """Defaults + the named template. Raises ValueError for an unknown or malformed one."""
    if not re.fullmatch(r'[A-Za-z0-9_-]+', name or ''):
        raise ValueError(f'bad template name {name!r}')

    def read(n):
        for root in ([BUILTIN] if n == DEFAULT else _roots()):
            f = root / n / 'template.json'
            if f.is_file():
                try:
                    t = json.loads(f.read_text(encoding='utf-8'))
                except json.JSONDecodeError as e:
                    raise ValueError(f'template {n!r} is not valid JSON: {e}')
                if t.get('logo'):
                    logo = (f.parent / t['logo']).resolve()
                    if not logo.is_relative_to(f.parent.resolve()):
                        raise ValueError('logo must sit inside the template folder')
                    t['logo'] = str(logo)
                return t
        raise ValueError(f'unknown template {n!r}')

    t = read(DEFAULT)
    if name != DEFAULT:
        over = read(name)
        t = {**t, **{k: v for k, v in over.items() if k != 'colors'}, 'colors': {**t['colors'], **over.get('colors', {})}}
        if 'logo' not in over:
            t['logo'] = None  # another company's sheet must not carry Sparrow's logo
    cols = t['columns']
    if len(cols) < 2 or any(c['key'] not in LEVEL for c in cols) or len({c['key'] for c in cols}) != len(cols):
        raise ValueError(f'columns must be 2+ distinct keys from {sorted(LEVEL)}')
    for col in cols:
        if not isinstance(col.get('header'), str) or not isinstance(col.get('width'), (int, float)):
            raise ValueError(f'column {col["key"]} needs a text header and a numeric width')
    if any(k not in META for k in t['meta']):
        raise ValueError(f'meta entries must be from {sorted(META)}')
    bands = t['risk']['bands']
    if (not bands or bands[-1].get('max') is not None or any(not isinstance(b.get('max'), int) for b in bands[:-1])
            or [b['max'] for b in bands[:-1]] != sorted(b['max'] for b in bands[:-1])
            or any(not re.fullmatch(r'[A-Za-z0-9+-]{1,4}', str(b.get('label', ''))) for b in bands)):
        raise ValueError('risk bands: ascending integer max, the last one null, short plain labels')
    bad = [v for v in t['colors'].values() if not (isinstance(v, str) and HEX.match(v))] + [b.get(k) for b in bands for k in ('fill', 'text') if not (isinstance(b.get(k), str) and HEX.match(b[k]))]
    if bad:
        raise ValueError(f'colours must be 6-digit hex, got {bad}')
    return t


def list_templates():
    return sorted({p.name for r in _roots() if r.is_dir() for p in r.iterdir() if (p / 'template.json').is_file()})


PARAMETERS = ['flow', 'level', 'pressure', 'temperature', 'composition', 'mixing', 'phase', 'reaction', 'other']  # = PARAMETERS in src/lib/hazopApi.ts


def parameter_rank(parameter):
    p = (parameter or '').strip().lower()
    return PARAMETERS.index(p) if p in PARAMETERS else len(PARAMETERS)


def risk_of(s, l, bands):
    if not s or not l:
        return ''
    score = s * l
    label = next((b['label'] for b in bands if b['max'] is not None and score <= b['max']), bands[-1]['label'])
    return f'{score} {label}'


def _risk_formula(s, l, bands):
    """Excel formula giving the same text as risk_of, so editing S or L in the workbook re-rates it."""
    p = f'{s}*{l}'
    expr = f'"{bands[-1]["label"]}"'
    for b in reversed(bands[:-1]):
        expr = f'IF({p}<={b["max"]},"{b["label"]}",{expr})'
    return f'=IF(OR({s}="",{l}=""),"",{p}&" "&{expr})'


def _sheet_name(label, used):
    base = re.sub(r'[\[\]:*?/\\]', ' ', ILLEGAL_CHARACTERS_RE.sub('', label)).strip().strip("'").strip()[:31] or 'Node'  # Excel: no ' at either end
    name, n = base, 2
    while name.lower() in used:
        suffix = f' ({n})'
        name, n = base[:31 - len(suffix)].rstrip() + suffix, n + 1
    used.add(name.lower())
    return name


def _lines(text, width):
    return sum(max(1, math.ceil(len(p) / (width * 1.05))) for p in str(text).split('\n')) if text not in (None, '') else 1


def _set(ws, r, c, v):
    """Write user text as text: openpyxl would turn a leading '=' into a formula, and control characters raise."""
    cell = ws.cell(r, c)
    if isinstance(v, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub('', v)
        cell.data_type = 's'
    else:
        cell.value = v
    return cell


def _fill(h):
    return PatternFill('solid', fgColor=h)


def _write_sheet(ws, t, node_label, study_id, devs):
    c, font = t['colors'], t['font']
    cols = t['columns']
    last = FIRST + len(cols) - 1
    at = {col['key']: FIRST + i for i, col in enumerate(cols)}
    width = {col['key']: col['width'] for col in cols}
    L = lambda key: get_column_letter(at[key])
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 2
    for col in cols:
        ws.column_dimensions[get_column_letter(at[col['key']])].width = col['width']
    hair = Side(style='thin', color=c['line'])

    for r, h in ((1, 10), (2, 34), (3, 10)):
        ws.row_dimensions[r].height = h
        for k in range(1, last + 2):
            ws.cell(r, k).fill = _fill(c['band'])
    if t.get('logo'):
        logo = Image(t['logo'])
        logo.width, logo.height = round(t['logoHeight'] * logo.width / logo.height), t['logoHeight']
        ws.add_image(logo, f'{get_column_letter(FIRST)}2')
    start = max(FIRST, last - 2)
    if start < last:
        ws.merge_cells(start_row=2, start_column=start, end_row=2, end_column=last)
    title = _set(ws, 2, start, t['title'])
    title.font = Font(name=font, size=16, bold=True, color=c['bandText'])
    title.alignment = Alignment(horizontal='right', vertical='center')

    values = {'node': node_label, 'study': study_id, 'exported': date.today().isoformat()}
    for i, key in enumerate(t['meta'], 5):
        ws.cell(i, FIRST, META[key]).font = Font(name=font, size=9, bold=True, color=c['muted'])
        if FIRST + 2 <= last:
            ws.merge_cells(start_row=i, start_column=FIRST + 1, end_row=i, end_column=min(FIRST + 3, last))
        _set(ws, i, FIRST + 1, values[key]).font = Font(name=font, size=10, color=c['text'])

    hr = 5 + len(t['meta']) + 1
    ws.row_dimensions[hr].height = 22
    for col in cols:
        k = col['key']
        cell = ws.cell(hr, at[k], col['header'])
        cell.font, cell.fill = Font(name=font, size=10, bold=True, color=c['headerText']), _fill(c['header'])
        cell.alignment = Alignment(horizontal='center' if k in CENTERED else 'left', vertical='center', indent=0 if k in CENTERED else 1)
    ws.freeze_panes = ws.cell(hr + 1, FIRST)

    bands = t['risk']['bands']
    live_risk = 'severity' in at and 'likelihood' in at
    body = Font(name=font, size=10, color=c['text'])
    r = hr + 1
    # same order as the screen and CSV (grouped by parameter), so numbers match across them
    for di, d in enumerate(sorted(devs, key=lambda d: (parameter_rank(d['parameter']), d['position'])), 1):
        dev_top = r
        for ci, cause in enumerate(d['causes'] or [None], 1):  # a deviation with no cause yet still takes one row
            cause_top = r
            for qi, q in enumerate((cause or {}).get('consequences') or [None], 1):
                n = max(len(q['safeguards']), len(q['recommendations']), 1) if q else 1
                top = r
                need = {}  # key -> text, for the merged cells' height
                for k in range(n):
                    h = 15
                    if q and k < len(q['safeguards']) and 'safeguards' in at:
                        v = f"{di}.{ci}.{qi}.{k + 1}  {q['safeguards'][k]['text']}"
                        _set(ws, r, at['safeguards'], v)
                        h = max(h, 13 * _lines(v, width['safeguards']))
                    if q and k < len(q['recommendations']):
                        rec = q['recommendations'][k]
                        for key, v in (('recommendation', rec['text']), ('owner', rec['owner']), ('status', rec['status'])):
                            if key in at:
                                _set(ws, r, at[key], v)
                                h = max(h, 13 * _lines(v, width[key]))
                    ws.row_dimensions[r].height = h
                    r += 1
                if q:
                    ctext = f"{di}.{ci}.{qi}  {q['text']}"
                    for key, v in (('consequence', ctext), ('severity', q['severity']), ('likelihood', q['likelihood'])):
                        if key in at:
                            _set(ws, top, at[key], v)
                    if 'risk' in at:
                        ws.cell(top, at['risk'], _risk_formula(f"{L('severity')}{top}", f"{L('likelihood')}{top}", bands) if live_risk
                                else risk_of(q['severity'], q['likelihood'], bands))
                    if 'consequence' in at:
                        extra = 13 * _lines(ctext, width['consequence']) - sum(ws.row_dimensions[x].height for x in range(top, r))
                        if extra > 0:
                            ws.row_dimensions[r - 1].height += extra
                    if r - 1 > top:
                        for key in ('consequence', 'severity', 'likelihood', 'risk'):
                            if key in at:
                                ws.merge_cells(start_row=top, start_column=at[key], end_row=r - 1, end_column=at[key])
            if 'cause' in at and cause:
                ctext = f"{di}.{ci}  {cause['text']}"
                _set(ws, cause_top, at['cause'], ctext)
                extra = 13 * _lines(ctext, width['cause']) - sum(ws.row_dimensions[x].height for x in range(cause_top, r))
                if extra > 0:
                    ws.row_dimensions[r - 1].height += extra
                if r - 1 > cause_top:
                    ws.merge_cells(start_row=cause_top, start_column=at['cause'], end_row=r - 1, end_column=at['cause'])
            for row in range(cause_top, r):
                for col in cols:  # indent = depth in the hierarchy
                    k = col['key']
                    if k in DEVIATION_KEYS:
                        continue
                    cell = ws.cell(row, at[k])
                    cell.font = body
                    cell.border = Border(left=hair, right=hair, bottom=hair)
                    cell.alignment = Alignment(wrap_text=True, vertical='top', horizontal='center' if k in CENTERED else 'left',
                                               indent=0 if k in CENTERED else LEVEL[k])
        # deviation columns: one cell per block, spanning every row of the deviation, like the worksheet screen
        for key, v in (('parameter', d['parameter']), ('guideword', d['guideword']), ('deviation', f"{di}  {d['deviation']}")):
            if key in at:
                cell = _set(ws, dev_top, at[key], v)
                cell.font = Font(name=font, size=10, bold=True, color=c['accent'])
                cell.alignment = Alignment(wrap_text=True, vertical='top', indent=LEVEL[key])
                for row in range(dev_top, r):
                    ws.cell(row, at[key]).fill = _fill(c['soft'])
                    ws.cell(row, at[key]).border = Border(left=hair, right=hair, bottom=hair)
                extra = 13 * _lines(v, width[key]) - sum(ws.row_dimensions[x].height for x in range(dev_top, r))
                if extra > 0:
                    ws.row_dimensions[r - 1].height += extra
                if r - 1 > dev_top:
                    ws.merge_cells(start_row=dev_top, start_column=at[key], end_row=r - 1, end_column=at[key])
        for col in cols:  # a heavier rule opens each deviation block
            ws.cell(dev_top, at[col['key']]).border = Border(left=hair, right=hair, bottom=hair, top=Side(style='medium', color=c['accent']))
        ws.row_dimensions[r].height = 14  # breathing room between deviation blocks
        r += 1
    end = r - 1

    if 'risk' in at:
        g = L('risk')
        for b in sorted(bands, key=lambda b: -len(b['label'])):  # "VH" before "H", so a band's suffix test can't catch another's
            ws.conditional_formatting.add(f'{g}{hr + 1}:{g}{end}', FormulaRule(
                formula=[f'RIGHT({g}{hr + 1},{len(b["label"]) + 1})=" {b["label"]}"'],
                fill=_fill(b['fill']), font=Font(name=font, bold=True, color=b['text']), stopIfTrue=True))

    if t.get('footer'):
        _set(ws, end + 2, FIRST, t['footer']).font = Font(name=font, size=9, italic=True, color=c['muted'])
        ws.oddFooter.left.text, ws.oddFooter.left.size = t['footer'], 8
    ws.oddFooter.right.text, ws.oddFooter.right.size = 'Page &P of &N', 8
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 'landscape', 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f'{hr}:{hr}'


def build_xlsx(study_id, deviations, out, template=DEFAULT):
    """deviations: the worksheet API's JSON (camelCase tree). One sheet per node, in first-seen order. `out`: path or file object."""
    t = load_template(template)
    nodes = {}
    for d in deviations:
        nodes.setdefault(d.get('nodeUuid') or d['nodeId'], (d.get('currentNodeLabel') or d['nodeLabel'], []))[1].append(d)
    if not nodes:
        raise ValueError('no deviations to export')
    wb = Workbook()
    wb.properties.creator, wb.properties.title = 'Sparrow RMS', t['title']
    wb.remove(wb.active)
    used = set()
    for label, devs in nodes.values():
        _write_sheet(wb.create_sheet(_sheet_name(label, used)), t, label, study_id, devs)
    wb.save(out)
