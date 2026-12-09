"""XLSX export: one sheet per node, template-driven."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from hazop_agent.server import app
from hazop_agent.worksheet_xlsx import build_xlsx, load_template, risk_of

client = TestClient(app)


def cells(ws):
    return [c for row in ws.iter_rows() for c in row if c.value is not None]


def dev(node, label, text='No flow', consequences=None, parameter='flow', position=1):
    return {'position': position, 'nodeId': node, 'nodeLabel': label, 'parameter': parameter, 'guideword': 'NO', 'deviation': text, 'causes': [
        {'text': 'Pump trips', 'consequences': consequences if consequences is not None else [
            {'text': 'Loss of feed', 'severity': 3, 'likelihood': 3, 'safeguards': [{'text': 'Standby'}, {'text': 'Alarm'}],
             'recommendations': [{'text': 'Test it', 'owner': 'Ops', 'status': 'open'}]}]}]}


def build(devs, **kw):
    out = io.BytesIO()
    build_xlsx('study-1', devs, out, **kw)
    return load_workbook(io.BytesIO(out.getvalue()))


def test_one_sheet_per_node_with_unique_names_and_merged_hierarchy():
    wb = build([dev('n1', 'Feed: pump/[A]'), dev('n2', 'Feed: pump/[A]'), dev('n1', 'ignored', 'More flow')])
    assert wb.sheetnames == ['Feed  pump  A', 'Feed  pump  A (2)']
    ws = wb.worksheets[0]
    assert len(ws._images) == 1
    values = [c for row in ws.iter_rows(values_only=True) for c in row if c]
    assert any('1.1.1.2  Alarm' == v for v in values) and any('2  More flow' == v for v in values)
    assert any('E10:E11' == str(m) for m in ws.merged_cells.ranges)  # cause spans its two safeguard rows
    assert any(isinstance(v, str) and v.startswith('=IF(OR(H') for v in values)  # live risk formula


def test_template_changes_columns_colours_and_logo(tmp_path, monkeypatch):
    (tmp_path / 'acme').mkdir()
    (tmp_path / 'acme' / 'template.json').write_text(json.dumps({
        'name': 'Acme', 'title': 'PHA', 'footer': 'Acme Safety', 'colors': {'band': '112233'},
        'columns': [{'key': 'cause', 'header': 'Why', 'width': 30}, {'key': 'consequence', 'header': 'So what', 'width': 30},
                    {'key': 'severity', 'header': 'Sev', 'width': 6}, {'key': 'likelihood', 'header': 'Lik', 'width': 6},
                    {'key': 'risk', 'header': 'R', 'width': 8}]}))
    monkeypatch.setenv('HAZOP_XLSX_TEMPLATES', str(tmp_path))
    ws = build([dev('n1', 'Node')], template='acme').worksheets[0]
    assert [c.value for c in ws[9]][1:6] == ['Why', 'So what', 'Sev', 'Lik', 'R']
    assert ws['A1'].fill.fgColor.rgb.endswith('112233') and not ws._images  # Sparrow's logo is not inherited
    assert ws['F10'].value.startswith('=IF(OR(D10')  # risk formula follows the S / L columns


def test_bad_templates_and_risk_text():
    for bad in ('../x', 'nope'):
        with pytest.raises(ValueError):
            load_template(bad)
    assert risk_of(4, 5, load_template()['risk']['bands']) == '20 VH' and risk_of(None, 3, []) == ''


def test_endpoint_downloads_xlsx_and_404s_when_empty(jobs_dir):
    assert client.get('/agent/hazop/studies/none/worksheet.xlsx').status_code == 404
    client.post('/agent/hazop/studies/s1/deviations', json={'nodeId': 'n1', 'nodeLabel': 'N1', 'parameter': 'flow', 'guideword': 'NO', 'deviation': 'x'})
    r = client.get('/agent/hazop/studies/s1/worksheet.xlsx')
    assert r.status_code == 200 and load_workbook(io.BytesIO(r.content)).sheetnames == ['N1']
    assert client.get('/agent/hazop/studies/s1/worksheet.xlsx?template=nope').status_code == 400


def test_user_text_is_never_a_formula_and_control_characters_are_dropped():
    q = {'text': 'ab', 'severity': 3, 'likelihood': 3, 'safeguards': [],
         'recommendations': [{'text': '=HYPERLINK("http://x","click")', 'owner': '=1+1', 'status': 'open'}]}
    ws = build([dev('n1', '=A1', consequences=[q])]).worksheets[0]
    formulas = [c.coordinate for c in cells(ws) if c.data_type == 'f']
    assert len(formulas) == 1 and ws[formulas[0]].value.startswith('=IF(OR(')  # only the risk formula
    assert any(c.value == '1.1.1  ab' for c in cells(ws))


def test_sheet_names_stay_valid_for_long_duplicate_and_quoted_labels():
    wb = build([dev(f'n{i}', 'N' * 40) for i in range(12)] + [dev('q', "'x'")])
    assert all(len(n) <= 31 for n in wb.sheetnames) and len(set(wb.sheetnames)) == 13 and 'x' in wb.sheetnames


def test_numbering_follows_the_screen_order_not_insertion_order():
    ws = build([dev('n1', 'N', 'Pressure first', parameter='pressure', position=1), dev('n1', 'N', 'Flow second', parameter='flow', position=2)]).worksheets[0]
    heads = [c.value for c in cells(ws) if c.column == 4 and c.row > 9]
    assert heads == ['1  Flow second', '2  Pressure first']


def test_edge_shapes_and_risk_without_s_l(tmp_path, monkeypatch):
    (tmp_path / 'slim').mkdir()
    (tmp_path / 'slim' / 'template.json').write_text(json.dumps({'columns': [{'key': 'consequence', 'header': 'C', 'width': 30}, {'key': 'risk', 'header': 'R', 'width': 8}]}))
    monkeypatch.setenv('HAZOP_XLSX_TEMPLATES', str(tmp_path))
    ws = build([dev('n1', 'N'), dev('n1', 'N', 'Nothing yet', consequences=[])], template='slim').worksheets[0]
    assert any(c.value == '9 M' for c in cells(ws))  # static: no S / L columns to point a formula at


@pytest.mark.parametrize('bad', [
    {'meta': ['owner']}, {'colors': {'band': 1}}, {'columns': [{'key': 'cause'}, {'key': 'risk'}]},
    {'risk': {'bands': []}}, {'risk': {'bands': [{'max': None, 'label': 'A', 'fill': '000000', 'text': '000000'}, {'max': None, 'label': 'B', 'fill': '000000', 'text': '000000'}]}},
    {'risk': {'bands': [{'max': None, 'label': 'A"', 'fill': '000000', 'text': '000000'}]}}, {'logo': '../../x.png'}])
def test_malformed_templates_are_rejected_not_crashed(bad, tmp_path, monkeypatch):
    (tmp_path / 'bad').mkdir()
    (tmp_path / 'bad' / 'template.json').write_text(json.dumps(bad))
    monkeypatch.setenv('HAZOP_XLSX_TEMPLATES', str(tmp_path))
    with pytest.raises(ValueError):
        load_template('bad')


def test_deviation_with_no_cause_still_gets_a_row_and_risk_bands_are_pastel():
    d = dev('n1', 'N', 'Empty')
    d['causes'] = []
    ws = build([d]).worksheets[0]
    assert ws['D10'].value == '1  Empty' and ws['B10'].value == 'flow'
    assert all(b['fill'] in {'BBF7D0', 'FEF08A', 'FDBA74', 'FCA5A5'} for b in load_template()['risk']['bands'])
