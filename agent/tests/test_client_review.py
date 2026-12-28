"""The client review pipeline: nothing fitted to one drawing, the planted errors found, invented evidence refused."""
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import openpyxl
import pymupdf
import pytest

from hazop_agent.client_review import core, judge, report, sheet, worksheet

HERE = Path(__file__).parent
SHEETS = HERE / 'fixtures/client_review'
SOURCE = Path(core.__file__).parent
NAMES = ['comments', 'coloured_pipes']


def run(folder, pdf, xlsx=None):
    env = {**os.environ, 'PYTHONPATH': str(SOURCE.parents[1])}
    return subprocess.run([sys.executable, '-m', 'hazop_agent.client_review', 'prepare', str(pdf), *([str(xlsx)] if xlsx else []), '--run', str(folder)], capture_output=True, text=True, env=env)


@pytest.fixture(scope='module')
def runs(tmp_path_factory):
    out = {}
    for name in NAMES:
        out[name] = tmp_path_factory.mktemp(name)
        r = run(out[name], SHEETS / f'{name}.pdf', SHEETS / f'{name}.xlsx')
        assert r.returncode == 0, r.stderr
    return out


def drawings():
    """The test sheets, and any client drawings named in CLIENT_REVIEW_DRAWINGS (kept out of the repository)."""
    return [SHEETS / f'{n}.pdf' for n in NAMES] + [Path(p) for p in os.environ.get('CLIENT_REVIEW_DRAWINGS', '').split(os.pathsep) if p]


@pytest.mark.parametrize('pdf', drawings(), ids=lambda p: p.stem)
def test_no_drawing_is_named_in_the_code(pdf):
    text = ' '.join(page.get_text() + ' '.join((a.info.get('content') or '') for a in page.annots() or []) for page in pymupdf.open(pdf))
    tags = {t['key'] for t in core.parse_tags(text) if t['kind'] != 'nozzle'}
    numbers = set(re.findall(r'\b[A-Z0-9]{2,10}(?:-[A-Z0-9]{1,10}){2,}\b', text))
    assert tags
    for f in SOURCE.glob('*.py'):
        code = f.read_text(encoding='utf-8')
        used = {t['key'] for t in core.parse_tags(code)}
        assert not used & tags, f'{f.name} names {used & tags}'
        assert not [n for n in numbers if n in code], f.name


@pytest.mark.parametrize('name', NAMES)
def test_planted_errors_are_found(runs, name):
    found = json.loads((runs[name] / 'code_findings.json').read_text())
    result = report.score(found, json.loads((SHEETS / f'{name}.key.json').read_text()))
    missed = [x['what'] for x in result['items'] if x['found'] is None]
    assert len(missed) == {'comments': 2, 'coloured_pipes': 1}[name], missed   # these need the judging step


def test_a_drawing_without_markings_stops(tmp_path):
    r = run(tmp_path / 'r', HERE / 'fixtures/pid-sample.pdf', SHEETS / 'comments.xlsx')
    assert r.returncode and 'STOPPED: No node markings' in r.stderr
    assert (tmp_path / 'r/report.html').exists()


def test_a_workbook_without_a_table_stops(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.append(['Shopping list'])
    wb.save(tmp_path / 'x.xlsx')
    r = run(tmp_path / 'r', SHEETS / 'comments.pdf', tmp_path / 'x.xlsx')
    assert r.returncode and 'No HAZOP table' in r.stderr


def test_invented_evidence_is_refused(tmp_path):
    good = {'title': 't', 'detail': 'd', 'group': 'incorrect', 'severity': 'high', 'node': 'N1'}
    pages = [{'no': 0, 'h': 8, 'picture': False, 'width': 100, 'height': 100, 'tokens': [{'text': 'XV-900', 'bbox': [1, 1, 9, 5], 'source': 'text'}]}]
    items = [{'tag': 'XV-900', 'key': 'XV900', 'node': 'N1', 'on': ['N1'], 'page': 0, 'bbox': [1, 1, 9, 5], 'gap': 0}]
    reply = {'findings': [
        {**good, 'worksheet': [{'sheet': 'S', 'cell': 'A1', 'quote': 'valve closes'}], 'drawing': [{'tag': 'XV-900', 'claim': ''}]},
        {**good, 'worksheet': [{'sheet': 'S', 'cell': 'A1', 'quote': 'never written'}]},
        {**good, 'drawing': [{'tag': 'XV-901', 'claim': ''}]},
        good]}
    r = core.Run(tmp_path)
    assert len(judge.check_reply(r, reply, items, pages, {}, {('S', 'A1'): 'The valve closes.'}, {})) == 1
    assert sum(i['fix'] == 'prompt' for i in r.log['issues']) == 3


def test_annotations_are_read_once():
    page = pymupdf.open(SHEETS / 'comments.pdf')[0]
    inks = sum(a.type[1] == 'Ink' for a in page.annots())
    assert inks and not [s for s in sheet._drawn(page, page.rotation_matrix) if s['stroke'] and sheet.chroma(s['stroke']) > .2]


def test_a_crop_of_a_turned_page_shows_the_place_asked_for(tmp_path):
    pdf = SHEETS / 'coloured_pipes.pdf'
    page = pymupdf.open(pdf)[0]
    assert page.rotation
    x, y = page.rect.width * .55, page.rect.height * .83
    judge.crop(pdf, 0, [x - 40, y - 40, x + 40, y + 40], tmp_path / 'c.png', 400)
    whole, part = page.get_pixmap(dpi=360), pymupdf.Pixmap(tmp_path / 'c.png')
    assert abs(part.width - 400) < 3 and abs(part.height - 400) < 3
    dark = lambda p, x0, y0, w: sum(sum(p.pixel(i, j)) < 380 for i in range(x0, x0 + w, 4) for j in range(y0, y0 + w, 4))
    assert dark(part, 0, 0, 398) and abs(dark(part, 0, 0, 398) - dark(whole, round((x - 40) * 5), round((y - 40) * 5), 398)) < 60


@pytest.mark.parametrize('text,expected', [('Node 01', 'N1'), ('3 - Preheater', 'N3'), ('N-4', 'N4'), ('12 m3/h', None)])
def test_node_headings(text, expected):
    assert core.node_id(text, bare=True) == expected


def test_a_combined_deviation_covers_both():
    assert worksheet.classify('', '', 'No / less flow') == (['flow'], ['NO', 'LESS'])


def test_without_a_worksheet_the_drawing_is_listed_and_nothing_is_judged(tmp_path):
    r = run(tmp_path, SHEETS / 'comments.pdf', SHEETS / 'comments.xlsx')
    assert r.returncode == 0 and (tmp_path / 'judge/TASK.md').exists()
    r = run(tmp_path, SHEETS / 'comments.pdf')   # the same folder again: nothing of the first run may stay
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / 'judge').exists() and not (tmp_path / 'worksheet.xlsx').exists()
    data = json.loads((tmp_path / 'extraction.json').read_text())
    held = {(t['tag'], t['node'], t['kind']) for t in data['tags'] if t['place'] == 'In the node'}
    assert [n['node'] for n in data['nodes']] == ['N1', 'N2', 'N3']
    assert {('T-101', 'N1', 'Equipment and other'), ('LIC-101', 'N1', 'Instruments'), ('P-101A', 'N2', 'Equipment and other'), ('FCV-202', 'N2', 'Valves'), ('10"-CR-2202-A1', 'N2', 'Lines')} <= held
    rows = list(openpyxl.load_workbook(tmp_path / 'extraction.xlsx')['Tags'].iter_rows(values_only=True))
    assert len(rows) == len(data['tags']) + 1
    assert not json.loads((tmp_path / 'code_findings.json').read_text())
    assert 'No worksheet was supplied' in (tmp_path / 'report.html').read_text()


def test_unmarked_drawing_alone_lists_tags_without_nodes(tmp_path):
    assert run(tmp_path, HERE / 'fixtures/pid-sample.pdf').returncode == 0
    data = json.loads((tmp_path / 'extraction.json').read_text())
    assert data['tags'] and not data['nodes'] and all(t['node'] is None for t in data['tags'])


def test_a_mistyped_workbook_path_is_not_a_drawing_only_run(tmp_path):
    r = run(tmp_path / 'r', SHEETS / 'comments.pdf', tmp_path / 'missing.xlsx')
    assert r.returncode and 'there is no file' in r.stderr and not (tmp_path / 'r/extraction.json').exists()


def test_text_under_a_cover_box_is_left_out(tmp_path):
    doc = pymupdf.open(SHEETS / 'comments.pdf')
    a = doc[0].add_rect_annot(doc[0].search_for('NORTHPORT')[0])
    a.set_colors(stroke=(1, 0, 0), fill=(0, 0, 0))
    a.update()
    doc.save(tmp_path / 'c.pdf')
    r = core.Run(tmp_path / 'r')
    pages = sheet.read(r, tmp_path / 'c.pdf', {})
    assert not any('NORTHPORT' in t['text'] for p in pages for t in p['tokens'])
    assert any('cover box' in i['what'] for i in r.log['issues'])


@pytest.mark.parametrize('text,kind', [('450-TK-77', 'tag'), ('20-P-901', 'tag'), ('6"-XY-055', 'line'), ('6-XY-055-A25A', 'line'), ('3/4"-XY-071-A21A', 'line')])
def test_area_numbers_are_not_pipe_sizes(text, kind):
    assert [t['kind'] for t in core.parse_tags(text)] == [kind]


def test_the_log_can_be_read_while_it_is_being_saved(tmp_path):
    r, done, half = core.Run(tmp_path), threading.Event(), []
    data = {'steps': ['x' * 1000] * 2000}
    r.save('log', data)

    def read():
        while not done.is_set():
            try:
                r.load('log')
            except json.JSONDecodeError as err:
                half.append(err)
            except PermissionError:   # Windows, during the swap: not a half-written file
                pass
    reader = threading.Thread(target=read)
    reader.start()
    for _ in range(100):
        r.save('log', data)
    done.set()
    reader.join()
    assert not half
