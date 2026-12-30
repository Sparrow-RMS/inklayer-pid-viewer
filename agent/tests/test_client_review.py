"""The client review pipeline: nothing fitted to one drawing, the planted errors found, invented evidence refused."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import openpyxl
import pymupdf
import pytest

from hazop_agent.client_review import checks, core, extract, inventory, judge, marks, reading, report, sheet, vm_ocr, worksheet

HERE = Path(__file__).parent
SHEETS = HERE / 'fixtures/client_review'
SOURCE = Path(core.__file__).parent
NAMES = ['comments', 'coloured_pipes']


def cli(*args):
    env = {**os.environ, 'PYTHONPATH': str(SOURCE.parents[1])}
    return subprocess.run([sys.executable, '-m', 'hazop_agent.client_review', *map(str, args)], capture_output=True, text=True, env=env)


def run(folder, pdf, xlsx=None):
    return cli('prepare', pdf, *([xlsx] if xlsx else []), '--run', folder)


def verify(folder):
    """The judging step answered with no findings; returns the questions of the second look."""
    (folder / 'judge/reply.json').write_text(json.dumps({'findings': [], 'trouble': []}))
    r = cli('verify', '--run', folder)
    assert r.returncode == 0, r.stderr
    return json.loads((folder / 'look/questions.json').read_text(encoding='utf-8'))['questions']


def finish(folder, verdicts=None):
    if verdicts is not None:
        (folder / 'look/reply.json').write_text(json.dumps({'verdicts': verdicts}))
    r = cli('report', '--run', folder)
    assert r.returncode == 0, r.stderr
    return [json.loads((folder / f'{n}.json').read_text(encoding='utf-8')) for n in ('findings', 'set_aside')]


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
    result = report.score(found, report.load_key(SHEETS / f'{name}.key.json'))
    missed = [x['what'] for x in result['items'] if x['status'] != 'found']
    assert len(missed) == {'comments': 2, 'coloured_pipes': 1}[name], missed   # these need the judging step
    assert len(found) == {'comments': 10, 'coloured_pipes': 9}[name]
    assert max(x['matches'] for x in result['items']) == 1, result['items']   # no item of the key is ambiguous


def said(i, check='no-protection', group='missing', title='t', detail='d', nodes=('N1',), cells=()):
    return {'id': i, 'check': check, 'group': group, 'title': title, 'detail': detail, 'nodes': list(nodes), 'node': nodes[0] if len(nodes) == 1 else None,
            'drawing': [], 'worksheet': [{'sheet': 'S', 'cell': c, 'text': t} for c, t in cells]}


def status(expected, findings, aside=()):
    return report.score(findings, {'expected': [{'what': 'w', **expected}]}, aside)['items'][0]['status']


def test_words_quoted_from_a_cell_are_not_a_hit():
    quoting = said('a', 'own-safeguard', cells=[('A1', 'XV-9001 is not on the drawing')])
    assert status({'check': ['tag-not-found'], 'words': ['not on the drawing']}, [quoting]) == 'missed'
    assert status({'check': ['own-safeguard'], 'words': ['not on the drawing']}, [quoting]) == 'missed'
    assert status({'check': ['own-safeguard'], 'tags': ['XV-9001']}, [quoting]) == 'missed'
    assert status({'check': ['own-safeguard'], 'cells': ['S!A1', 'S!B2']}, [quoting]) == 'found'
    assert status({'check': ['own-safeguard'], 'cells': ['S!B2']}, [quoting]) == 'missed'


def test_every_part_of_a_key_item_must_match():
    f = said('a', title='N10: XV-9001 has no safeguard', nodes=['N10'])
    assert status({'check': ['no-protection'], 'nodes': ['N1']}, [f]) == 'missed'
    assert status({'check': ['no-protection'], 'nodes': ['N10'], 'tags': ['XV-900']}, [f]) == 'missed'
    assert status({'check': ['no-protection'], 'nodes': ['N10'], 'tags': ['xv 9001'], 'words': ['safeguard', 'xv']}, [f]) == 'found'
    judged = {**said('j1', 'judgement', title='x'), 'drawing': [{'label': 'XV-9002'}], 'question': 'is it shut?'}
    del judged['nodes']   # a judged finding names one node only
    assert status({'check': ['judgement'], 'nodes': ['N1'], 'tags': ['XV-9002'], 'words': ['shut']}, [judged]) == 'found'


def test_a_quoted_tag_and_a_spelled_out_node_are_recognised():
    judged = said('j1', 'judgement', title='The “XV-9001” valve', detail='"XV-9002" is shut')
    del judged['nodes']
    judged['node'] = 'Node 1'
    assert status({'check': ['judgement'], 'nodes': ['N1'], 'tags': ['XV-9001', 'XV-9002']}, [judged]) == 'found'
    assert status({'check': ['judgement'], 'nodes': ['N10']}, [judged]) == 'missed'


def test_the_key_knows_every_check():
    made = set(re.findall(r"\badd\('([a-z-]+)'", (SOURCE / 'checks.py').read_text(encoding='utf-8')))
    assert made | {'judgement'} == checks.CHECKS


def test_only_a_sure_finding_that_stayed_counts():
    want = {'check': ['no-protection'], 'nodes': ['N1']}
    unsure, sure = said('a', group='cannot verify'), said('b')
    assert status(want, [unsure]) == 'unsure'
    assert status({**want, 'group': 'cannot verify'}, [unsure]) == 'found'
    assert status(want, [], aside=[sure]) == 'set aside'
    assert status(want, [unsure], aside=[sure]) == 'unsure'
    got = report.score([unsure, sure], {'expected': [{'what': 'w', **want}]})['items'][0]
    assert (got['status'], got['found'], got['matches']) == ('found', 'b', 2)


def test_findings_outside_the_key_are_right_wrong_or_not_judged():
    also = [{'what': 'r', 'check': ['leftover'], 'right': True}, {'what': 'w', 'check': ['no-owner'], 'right': False}]
    got = report.score([said('a'), said('b', 'leftover'), said('c', 'no-owner'), said('d', 'risk-wrong')], {'expected': [{'what': 'e', 'check': ['no-protection']}], 'also': also})
    assert (got['right'], got['wrong'], got['unjudged']) == (['b'], ['c'], ['d'])


@pytest.mark.parametrize('key', [{'expected': [{'what': 'w', 'all': ['x']}]}, {'expected': [{'what': 'w', 'check': ['leftover'], 'node': 'N1'}]}, {'expected': [{'what': 'w'}]},
                                 {'expected': [{'check': ['leftover']}]}, {'expected': [{'what': 'w', 'check': 'leftover'}]}, {'expected': [], 'also': [{'what': 'w', 'check': ['leftover']}]},
                                 {'expected': [], 'extra': []}, {'source': 's'},
                                 {'expected': [{'what': 'w', 'check': ['leftover'], 'words': ['(unclosed']}]}, {'expected': [{'what': 'w', 'check': ['left-over']}]},
                                 {'expected': [{'what': 'w', 'check': ['leftover'], 'group': 'wrong'}]}, {'expected': [{'what': 'w', 'check': ['leftover'], 'cells': ['J11']}]},
                                 {'expected': [], 'also': [{'what': 'w', 'check': ['nonsense'], 'right': False}]}])
def test_a_bad_key_stops_with_a_message(tmp_path, key):
    (tmp_path / 'key.json').write_text(json.dumps(key))
    with pytest.raises(core.Stop, match='answer key'):
        report.load_key(tmp_path / 'key.json')


def test_the_report_says_what_happened_to_each_item_of_the_key(tmp_path):
    assert run(tmp_path, SHEETS / 'comments.pdf', SHEETS / 'comments.xlsx').returncode == 0
    r = cli('report', '--run', tmp_path, '--key', SHEETS / 'comments.key.json')
    assert r.returncode == 0, r.stderr
    assert 'key: 8/10 found, 0 unsure, 0 set aside, 2 missed; others: 0 right, 0 wrong, 2 not judged' in r.stdout
    page = (tmp_path / 'report.html').read_text(encoding='utf-8')
    assert '8 of 10 expected findings were found' in page and 'Missed' in page
    (tmp_path / 'bad.json').write_text('{"expected": [{"what": "w"}]}')
    r = cli('report', '--run', tmp_path, '--key', tmp_path / 'bad.json')
    assert r.returncode and 'STOPPED: ' in r.stderr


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


def as_picture(path, dpi, margin=0, name='coloured_pipes'):
    """A test sheet as nothing but a picture, perhaps on a larger empty page."""
    pix = pymupdf.open(SHEETS / f'{name}.pdf')[0].get_pixmap(dpi=dpi)
    w, h = pix.width * 72 / dpi, pix.height * 72 / dpi
    doc = pymupdf.open()
    doc.new_page(width=w + 2 * margin, height=h + 2 * margin).insert_image(pymupdf.Rect(margin, margin, margin + w, margin + h), pixmap=pix)
    doc.save(path)
    return path


def words_of(source, at):
    """The words of a text PDF's first page as the sandbox would answer them for a picture of it that fills `at`."""
    page, at = pymupdf.open(source)[0], pymupdf.Rect(at)
    sx, sy, out = at.width / page.rect.width, at.height / page.rect.height, []
    for block in page.get_text('dict')['blocks']:
        for line in block.get('lines', []):
            for sp in line['spans']:
                r = (pymupdf.Rect(sp['bbox']) * page.rotation_matrix).normalize()
                out.append({'text': sp['text'], 'conf': .99, 'bbox': [at.x0 + r.x0 * sx, at.y0 + r.y0 * sy, at.x0 + r.x1 * sx, at.y0 + r.y1 * sy]})
    return out


def answer(folder, pdf, words=None, **reply):
    """Writes the sandbox's answer for page 1 of `pdf` into a run folder."""
    (folder / 'ocr').mkdir(parents=True, exist_ok=True)
    (folder / 'ocr/reply.json').write_text(json.dumps({'pdf': reading.fingerprint(pdf), **(reply or {'pages': [{'no': 0, 'words': words}]})}))


def test_markings_inside_a_picture_are_found(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 200, name='comments')
    answer(tmp_path / 'r', pdf, words_of(SHEETS / 'comments.pdf', pymupdf.open(pdf)[0].rect))
    r = run(tmp_path / 'r', pdf)
    assert r.returncode == 0, r.stderr
    data = json.loads((tmp_path / 'r/extraction.json').read_text())
    assert [n['node'] for n in data['nodes']] == ['N1', 'N2', 'N3']
    assert (tmp_path / 'r/read/tiles.json').exists()   # the model reads every picture page, not only tiny lettering
    assert 'Read by RapidOCR only' in (tmp_path / 'r/report.html').read_text(encoding='utf-8')
    assert 'RapidOCR' in json.loads((tmp_path / 'r/coverage.json').read_text())['readBy']


def test_tiny_lettering_is_left_to_the_model_and_checked(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 60, margin=300)
    title = next(w for w in words_of(SHEETS / 'coloured_pipes.pdf', pymupdf.open(pdf)[0].rect + (300, 300, -300, -300)) if w['text'] == 'CRUDE SURGE DRUM')
    answer(tmp_path / 'r', pdf, [title])
    assert run(tmp_path / 'r', pdf).returncode == 0
    tiles = json.loads((tmp_path / 'r/read/tiles.json').read_text())['tiles']
    page = pymupdf.open(SHEETS / 'coloured_pipes.pdf')[0]
    word = next(w for w in page.get_text('words') if w[4] == 'T-101')
    box = pymupdf.Rect(word[:4]) * page.rotation_matrix
    box = [v + 300 for v in box.normalize()]
    tile = next(t for t in tiles if t['box'][0] <= box[0] and t['box'][1] <= box[1] and t['box'][2] >= box[2] and t['box'][3] >= box[3])
    x0, y0, x1, y1 = tile['box']
    at = [(box[0] - x0) / (x1 - x0) * 100, (box[1] - y0) / (y1 - y0) * 100, (box[2] - x0) / (x1 - x0) * 100, (box[3] - y0) / (y1 - y0) * 100]
    corner = next(t for t in tiles if t['box'][0] == min(q['box'][0] for q in tiles) and t['box'][1] == min(q['box'][1] for q in tiles))
    reply = {'tiles': [{'tile': tile['tile'], 'items': [{'text': 'T-101', 'at': at, 'bubble': False, 'turned': True}]},
                       {'tile': corner['tile'], 'items': [{'text': 'XV-999', 'at': [0, 0, .5, .5], 'bubble': False, 'turned': False}]}]}
    (tmp_path / 'r/read/reply.json').write_text(json.dumps(reply))
    assert run(tmp_path / 'r', pdf).returncode == 0
    tags = {t['tag'] for t in json.loads((tmp_path / 'r/extraction.json').read_text())['tags']}
    assert tags == {'T-101'}   # nothing is read out of blank paper
    assert reading.fingerprint(pdf) != reading.fingerprint(SHEETS / 'comments.pdf')
    assert run(tmp_path / 'r', SHEETS / 'comments.pdf').returncode == 0   # another drawing in the same folder does not get this reading
    assert len(json.loads((tmp_path / 'r/extraction.json').read_text())['tags']) > 10


@pytest.mark.parametrize('text,tags', [('WX-0901-DN2100-FA5', [('WX-0901-DN2100-FA5', 'line')]), ('T-939-C', [('T-939-C', 'tag')]), ('NB1000', []), ('P-901A/B', [('P-901A', 'tag'), ('P-901B', 'tag')])])
def test_metric_pipe_numbers_and_train_letters(text, tags):
    assert [(t['tag'], t['kind']) for t in core.parse_tags(text)] == tags


@pytest.mark.parametrize('risks,wrong', [([6, 6, 12, 8, 4, 9], 0), ([6, 6, 12, 8, 4, 2], 1), (['M', 'M', 'H', 'M', 'L', 'M'], 0), (['M', 'M', 'H', 'M', 'L', 'H'], 0)])
def test_risk_must_follow_from_its_ratings(tmp_path, risks, wrong):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['Node', 'Parameter', 'Guide word', 'Deviation', 'Cause', 'Consequence', 'Safeguards', 'S', 'L', 'Risk', 'Actions'])
    for i, ((s, l), r) in enumerate(zip([(3, 2), (3, 2), (4, 3), (4, 2), (2, 2), (3, 3)], risks)):
        ws.append([1, 'Flow', 'No', 'No flow', f'cause {i}', f'effect {i}', 'operator', s, l, r, 'act'])
    wb.save(tmp_path / 'w.xlsx')
    assert run(tmp_path / 'r', SHEETS / 'comments.pdf', tmp_path / 'w.xlsx').returncode == 0
    assert sum(f['check'] == 'risk-wrong' for f in json.loads((tmp_path / 'r/code_findings.json').read_text())) == wrong


def test_two_markings_of_nearly_one_hue_stay_two_nodes(tmp_path):
    """A picture with a red and a paler red marking, each with a label in its own red: the exact colour decides."""
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    pix = pymupdf.open(HERE / 'fixtures/pid-sample.pdf')[0].get_pixmap(dpi=150)
    page.insert_image(page.rect, pixmap=pix)
    for y, colour, name in ((100, (.85, .1, .1), 'N1'), (300, (.95, .55, .55), 'N2')):
        page.draw_line((60, y), (540, y), color=colour, width=8)
        page.draw_rect(pymupdf.Rect(300, y - 34, 330, y - 14), color=colour, width=1)
        page.insert_text((306, y - 19), name, fontsize=11)
    doc.save(tmp_path / 'p.pdf')
    answer(tmp_path / 'r', tmp_path / 'p.pdf', words_of(HERE / 'fixtures/pid-sample.pdf', page.rect))
    r = core.Run(tmp_path / 'r')
    assert set(marks.find(r, sheet.read(r, tmp_path / 'p.pdf', {}), {})[0]) == {'N1', 'N2'}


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
            time.sleep(.001)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        for _ in range(100):
            r.save('log', data)
    finally:
        done.set()
        reader.join()
    assert not half


def citing(folder, drawing='QQ-77-900'):
    """The coloured_pipes workbook with N4, which is not marked, citing another drawing (or none)."""
    wb = openpyxl.load_workbook(SHEETS / 'coloured_pipes.xlsx')
    [c for row in wb.worksheets[-1].iter_rows() for c in row if c.value == 'PID-2201-001 Rev. 3'][-1].value = drawing
    wb.save(folder / 'citing.xlsx')
    return folder / 'citing.xlsx'


def test_a_node_that_cites_this_drawing_always_stays(tmp_path):
    assert run(tmp_path, SHEETS / 'coloured_pipes.pdf', SHEETS / 'coloured_pipes.xlsx').returncode == 0
    asked = {q['id'] for q in verify(tmp_path)}
    found = json.loads((tmp_path / 'code_findings.json').read_text())
    assert 'N4' not in asked and not {f['id'] for f in found if f['nodes'] == ['N4']} & asked
    findings, aside = finish(tmp_path, [{'id': 'N4', 'verdict': 'not on this drawing', 'seen': 's'}])
    assert aside == [] and any(f['check'] == 'node-not-marked' and f['node'] == 'N4' for f in findings)


@pytest.mark.parametrize('drawing', ['QQ-77-900', None], ids=['another', 'none'])
def test_a_node_of_another_drawing_is_set_aside_with_its_findings(tmp_path, drawing):
    assert run(tmp_path, SHEETS / 'coloured_pipes.pdf', citing(tmp_path, drawing)).returncode == 0
    asked = {q['id']: q for q in verify(tmp_path)}
    assert asked['N4']['kind'] == 'node' and asked['N4']['pictures'] and 'V-105' in asked['N4']['text']
    assert not {'N1', 'N2', 'N3'} & set(asked)   # a node marked here is never asked about
    findings, aside = finish(tmp_path, [{'id': 'N4', 'verdict': 'not on this drawing', 'seen': 'No <b>drum</b> is drawn.'}])
    assert aside and all(f['nodes'] == ['N4'] and f['reason'] == 'No <b>drum</b> is drawn.' for f in aside)
    assert {'node-not-marked', 'tag-not-found', 'no-protection'} <= {f['check'] for f in aside}
    assert any('V-105' in f['title'] for f in aside)
    assert findings and not [f for f in findings if f['nodes'] == ['N4']]
    assert {'N1', 'N2', 'N3'} <= {n for f in findings for n in f['nodes']}
    page = (tmp_path / 'report.html').read_text(encoding='utf-8')
    assert f'Set aside ({len(aside)})' in page and 'No &lt;b&gt;drum&lt;/b&gt; is drawn.' in page and '<b>drum' not in page
    assert any(x.startswith('N4: studied in the worksheet') for x in json.loads((tmp_path / 'coverage.json').read_text())['notChecked'])


def test_only_a_clear_answer_sets_a_finding_aside(tmp_path):
    code = lambda i, *nodes: {'id': i, 'by': 'code', 'node': nodes[0] if len(nodes) == 1 else None, 'nodes': list(nodes), 'drawing': []}
    findings = [code('a', 'N4'), code('b', 'N5'), code('c', 'N6'), code('d', 'N7'), code('e', 'N1'), code('f', 'N1', 'N4'), code('g'), code('h', 'N1'), code('i', 'N1'),
                {'id': 'j1', 'by': 'judgement', 'node': 'N4', 'drawing': [], 'worksheet': []}, {'id': 'j2', 'by': 'judgement', 'node': 'N4', 'drawing': [{'page': 0}], 'worksheet': []}]
    asked = [{'id': i, 'kind': k} for i, k in (('N4', 'node'), ('N5', 'node'), ('N6', 'node'), ('N7', 'node'), ('g', 'code'), ('h', 'code'), ('i', 'code'))]
    says = lambda i, verdict, seen='s': {'id': i, 'verdict': verdict, 'seen': seen}
    reply = {'verdicts': [says('N4', 'not on this drawing'), says('N5', 'cannot verify'), says('N7', 'not on this drawing', ''), says('N1', 'not on this drawing'),
                          says('e', 'wrong'), says('g', 'cannot verify'), says('h', 'not on this drawing'), says('i', 'wrong')]}
    r, step = core.Run(tmp_path), {'result': ''}
    kept, aside = judge.set_aside(r, findings, asked, reply, step, {'nodes': {}, 'deviations': []})
    assert [f['id'] for f in aside] == ['a', 'i', 'j1'] and all(f['reason'] == 's' for f in aside)
    assert [f['id'] for f in kept] == ['b', 'c', 'd', 'e', 'f', 'g', 'h', 'j2']
    assert len(r.log['issues']) == 1 and r.log['issues'][0]['what'].startswith('1 ') and '2 set aside' not in step['result'] and '3 set aside' in step['result']


def test_code_findings_about_the_drawing_are_looked_at_again(tmp_path):
    assert run(tmp_path, SHEETS / 'comments.pdf', SHEETS / 'comments.xlsx').returncode == 0
    asked = verify(tmp_path)
    found = {f['id']: f for f in json.loads((tmp_path / 'code_findings.json').read_text())}
    titles = [found[q['id']]['title'] for q in asked]
    assert any('HV-210' in t for t in titles) and any('E-201' in t for t in titles)
    assert all(q['pictures'] and all((tmp_path / 'look' / p).exists() for p in q['pictures']) for q in asked)
    assert {'no-protection', 'own-safeguard', 'no-owner'} & {f['check'] for f in found.values()}
    assert not {'no-protection', 'own-safeguard', 'no-owner'} & {found[q['id']]['check'] for q in asked if q['kind'] == 'code'}
    # what the worksheet alone shows is not asked about, except whether a safeguard of the failed loop depends on what failed
    assert [found[q['id']]['title'] for q in asked if q['kind'] == 'depends'] == ['FIC-202 is counted against a failure in its own loop (J13)']


def test_the_answer_of_the_second_look_is_kept_only_for_the_same_questions(tmp_path):
    folder, pdf, xlsx = tmp_path / 'r', SHEETS / 'coloured_pipes.pdf', citing(tmp_path)
    reply, away = folder / 'look/reply.json', [{'id': 'N4', 'verdict': 'not on this drawing', 'seen': 's'}]

    def again(pdf, xlsx):
        assert run(folder, pdf, xlsx).returncode == 0
        verify(folder)
        return reply.exists()

    assert not again(pdf, xlsx)
    assert finish(folder, away)[1]
    assert again(pdf, xlsx)
    assert run(folder, pdf, xlsx).returncode == 0
    assert finish(folder)[1] == []   # `report` without `verify`: the old answer is of nothing checked in this run
    doc = pymupdf.open(pdf)
    doc.set_metadata({'title': 'saved again'})
    doc.save(tmp_path / 'again.pdf')
    assert not again(tmp_path / 'again.pdf', xlsx)
    finish(folder, away)
    wb = openpyxl.load_workbook(xlsx)
    for row in wb.worksheets[-1].iter_rows():
        for c in row:
            if c.value == 'V-105':
                c.value = 'V-106'
    wb.save(tmp_path / 'other.xlsx')
    assert not again(tmp_path / 'again.pdf', tmp_path / 'other.xlsx')


def test_unread_tags_of_a_node_not_marked_here_are_listed_apart(tmp_path):
    node = lambda tags, drawing='': {'name': '', 'scope': tags, 'intent': '', 'drawing': drawing, 'tags': core.parse_tags(tags), 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node('QQ-901'), 'N2': node('QQ-902'), 'N3': node('QQ-903', 'ZZ-1-A Rev. 2')}, 'deviations': [], 'loose': [], 'columns': {}}
    found = checks.run_checks(core.Run(tmp_path), [{'no': 0, 'picture': True}], {'N1': {'shapes': [], 'pages': [0]}}, [], [], ws, ['ZZ-1-A'], None, {})[0]
    lumps = [f for f in found if f['check'] == 'tag-not-found']
    assert sorted(f['nodes'] for f in lumps) == [['N1'], ['N2'], ['N3']]
    assert len({f['id'] for f in lumps}) == 3 and any('N2' in f['title'] for f in lumps)


def test_a_judged_finding_on_cells_of_a_marked_node_stays(tmp_path):
    cells = lambda i, *at: {'id': i, 'by': 'judgement', 'node': 'N4', 'drawing': [], 'worksheet': [{'sheet': 'S', 'cell': c} for c in at]}
    row = {'cell': 'E2', 'consequences': [{'cell': 'F2', 'safeguards': [{'cell': 'G3'}], 'actions': [{'cell': 'H4'}]}]}
    ws = {'nodes': {n: {'sheet': 'S', 'cell': at, 'cells': {}} for n, at in (('N1', 'A1'), ('N4', 'A10'))},
          'deviations': [{'node': 'N1', 'sheet': 'S', 'cell': 'D2', 'causes': [row]}, {'node': 'N4', 'sheet': 'S', 'cell': 'D11', 'causes': []}]}
    findings = [cells('j1', 'D11', 'G3'), cells('j2', 'D11'), cells('j3', 'M4'), cells('j4', 'A1', 'A10'), cells('j5', 'A10')]   # M: a column that is not parsed
    aside = judge.set_aside(core.Run(tmp_path), findings, [{'id': 'N4', 'kind': 'node'}], {'verdicts': [{'id': 'N4', 'verdict': 'not on this drawing', 'seen': 's'}]}, {'result': ''}, ws)[1]
    assert [f['id'] for f in aside] == ['j2', 'j5']


def test_every_unclear_place_is_listed(tmp_path):
    mark = lambda x: {'page': 0, 'bbox': [x, 0, x + 5, 5], 'nodes': [], 'why': 'marking without a label'}
    gap = lambda x: {'node': 'N1', 'page': 0, 'bbox': [x, 0, x + 5, 5], 'length': 2, 'touches': ['N2']}
    found = checks.run_checks(core.Run(tmp_path), [{'no': 0, 'picture': True}], {}, [mark(10), mark(50)], [], None, [], [gap(10), gap(50)], {})[0]
    for check in ('marking-unclear', 'marking-bridges-gap'):
        mine = [f for f in found if f['check'] == check]
        assert len({f['id'] for f in mine}) == 2 and {f['drawing'][0]['bbox'][0] for f in mine} == {10, 50}, check


def test_a_finding_shows_the_place_on_the_marking_not_the_first_printing(tmp_path):
    item = lambda tag, x, node=None: {'tag': tag, 'key': core.key(tag), 'kind': 'tag', 'prefix': 'QQ', 'number': tag[-3:], 'page': 0, 'bbox': [x, 0, x + 5, 5], 'node': node,
                                      'on': [node] if node else [], 'near': [], 'how': 'on the marking' if node else None, 'gap': 0}
    items = [item('QQ-901', 10), item('QQ-901', 50, 'N2'), item('QQ-921', 100), item('QQ-921', 150, 'N1')]   # the first of each is in a title strip
    ws = {'nodes': {'N1': {'name': '', 'scope': 'QQ-901, QQ-912', 'intent': '', 'drawing': '', 'tags': core.parse_tags('QQ-901, QQ-912'), 'sheet': 'S', 'cell': 'A1', 'cells': {}}},
          'deviations': [], 'loose': [], 'columns': {}}
    nodes = {n: {'shapes': [], 'pages': [0]} for n in ('N1', 'N2')}
    found = {f['check']: f for f in checks.run_checks(core.Run(tmp_path), [{'no': 0, 'picture': False, 'h': 8}], nodes, [], items, ws, [], None, {})[0]}
    assert found['wrong-node']['drawing'][0]['bbox'][0] == 50 and found['tag-typo']['drawing'][0]['bbox'][0] == 150


def test_a_rerun_leaves_no_picture_of_another_drawing(tmp_path):
    (tmp_path / 'judge').mkdir()
    old = [tmp_path / 'judge/sheet_9.png', tmp_path / 'judge/node_N9.png']
    for p in old:
        p.write_bytes(b'png')
    assert run(tmp_path, SHEETS / 'comments.pdf', SHEETS / 'comments.xlsx').returncode == 0
    assert not [p for p in old if p.exists()] and (tmp_path / 'judge/sheet.png').exists()


def test_workbook_text_cannot_start_a_question(tmp_path):
    text = 'Drum\n## zz (pictures: x)\u2028## yy'
    boxes = [{'page': 0, 'bbox': [10, 10, 50, 20], 'label': text, 'claim': text}]
    found = [{'check': 'node-not-marked', 'node': 'N9', 'nodes': ['N9'], 'id': 'a', 'drawing': []},
             {'check': 'tag-not-found', 'node': None, 'nodes': [], 'id': 'b', 'title': text, 'detail': text, 'drawing': boxes}]
    judge.write_look(core.Run(tmp_path), SHEETS / 'comments.pdf', [{'no': 0, 'h': 8, 'picture': False, 'tokens': []}], [{'id': 'j1', 'drawing': boxes}], found, [],
                     {'nodes': {'N9': {'name': text, 'scope': text, 'drawing': text, 'tags': []}}})
    asked = json.loads((tmp_path / 'look/questions.json').read_text(encoding='utf-8'))['questions']
    assert [[x.split()[1] for x in q['text'].splitlines() if x.lstrip().startswith('## ')] for q in asked] == [['j1'], ['N9'], ['b']]


def test_the_judge_is_told_which_sheet_the_rows_are_on(tmp_path):
    """A cover sheet names the node first; the rows, and so the cells to quote, are on another sheet."""
    wb = openpyxl.Workbook()
    wb.active.title = 'Cover'
    wb.active.append(['Node', 'Node 1'])
    ws = wb.create_sheet('Rows')
    ws.append(['Node', 'Deviation', 'Cause', 'Consequence', 'Safeguards'])
    ws.append([1, 'No flow', 'pump trips', 'no feed', 'operator'])
    wb.save(tmp_path / 'w.xlsx')
    assert run(tmp_path / 'r', SHEETS / 'comments.pdf', tmp_path / 'w.xlsx').returncode == 0
    text = (tmp_path / 'r/judge/worksheet.txt').read_text(encoding='utf-8')
    assert '## sheet "Rows" B2' in text and 'sheet "Cover"' not in text and '(sheet Cover)' not in text



# ---- the reader that runs in the sandbox (vm_ocr.py), with a fake in place of RapidOCR

def dark(img, **kw):
    """Answers with the box round the dark pixels, as RapidOCR answers with a box round each line it reads."""
    ys, xs = np.nonzero(img[:, :, 0] < 128)
    if kw or not len(xs):
        return None, None
    box = [[xs.min(), ys.min()], [xs.max() + 1, ys.min()], [xs.max() + 1, ys.max() + 1], [xs.min(), ys.max() + 1]]
    return [[box, 'x', '0.9']], None


@pytest.mark.parametrize('how', ['upright', 'turned', 'margin'])
def test_the_sandbox_reader_gives_the_place_on_the_page_as_shown(how):
    mark = pymupdf.Rect(40, 30, 70, 42)
    doc = pymupdf.open()
    if how == 'margin':
        small = pymupdf.open()
        small.new_page(width=468, height=327).draw_rect(mark, color=None, fill=(0, 0, 0))
        page = doc.new_page(width=900, height=700)
        view = pymupdf.Rect(200, 150, 668, 477)
        page.insert_image(view, pixmap=small[0].get_pixmap(dpi=216))
        shown = mark + (200, 150, 200, 150)
    else:
        page = doc.new_page(width=468, height=327)
        page.draw_rect(mark, color=None, fill=(0, 0, 0))
        page.set_rotation(90 if how == 'turned' else 0)
        view, shown = page.rect, (mark * page.rotation_matrix).normalize()
    words = vm_ocr.read_page(page, list(view), 1.0, dark)
    assert len(words) >= 4   # two sharpnesses, each as it is and faded
    assert all(abs(a - b) < 1 and w['text'] == 'x' and w['conf'] == .9 for w in words for a, b in zip(w['bbox'], shown))


def test_the_sandbox_reader_looks_for_letters_above_a_number():
    def fake(img, use_det=True, **kw):
        if not use_det:
            return [['FQ', .8]], None
        found, _ = dark(img)
        return found and [[found[0][0], '417', .9]], None
    doc = pymupdf.open()
    doc.new_page(width=468, height=327).draw_rect(pymupdf.Rect(40, 30, 60, 38), color=None, fill=(0, 0, 0))
    words = vm_ocr.read_page(doc[0], list(doc[0].rect), 1.0, fake)
    above = [w for w in words if w['text'] == 'FQ']
    assert len(above) == 2 and all(abs(w['bbox'][3] - 30) < 1 and w['bbox'][1] < 22 for w in above)   # the two faded passes read the number


def test_the_sandbox_readers_tiles():
    grid = lambda w, h, px, factor: vm_ocr.grid(pymupdf.Rect(0, 0, w, h), px / w, factor)[1]
    size = lambda tiles: (len({round(t.x0) for t in tiles}), len({round(t.y0) for t in tiles}))
    assert size(grid(468, 327, 1432, 3)) == (4, 3) and size(grid(468, 327, 1432, 6)) == (7, 6)
    assert len(grid(2384, 1684, 9933, 3)) + len(grid(2384, 1684, 9933, 6)) < 150


# ---- what the child makes of the sandbox's answer

def no_tesseract(tmp_path, monkeypatch):
    monkeypatch.setenv('PATH', str(tmp_path))


def test_a_picture_goes_to_the_sandbox_first(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 100, margin=300)
    answer(tmp_path / 'r', SHEETS / 'comments.pdf', [])   # left over from another drawing
    r = cli('prepare', pdf, '--run', tmp_path / 'r', '--sandbox')
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / 'r/ocr/reply.json').exists() and not (tmp_path / 'r/state.pkl').exists()
    asked = json.loads((tmp_path / 'r/ocr/pages.json').read_text())
    assert asked['pdf'] == reading.fingerprint(pdf) and [p['no'] for p in asked['pages']] == [0]
    assert asked['pages'][0]['view'][:2] == pytest.approx([300, 300], abs=1) and asked['pages'][0]['native'] == pytest.approx(100 / 72, rel=.02)
    sent = pymupdf.open(tmp_path / 'r/ocr/pages.pdf')
    assert len(sent) == 1 and sent[0].rect == pymupdf.open(pdf)[0].rect and not list(sent[0].annots())


def test_a_drawing_with_text_never_goes_to_the_sandbox(tmp_path):
    assert cli('prepare', SHEETS / 'comments.pdf', '--run', tmp_path, '--sandbox').returncode == 0
    assert not (tmp_path / 'ocr').exists() and (tmp_path / 'state.pkl').exists()


@pytest.mark.parametrize('left,says', [('another', 'No sandbox key (E2B_API_KEY)'), ('damaged', 'damaged, and Tesseract is not installed'),
                                       ('failed', 'could not be used, and Tesseract is not installed'), ('foreign', 'damaged, and Tesseract')])
def test_an_answer_that_cannot_be_used(tmp_path, monkeypatch, left, says):
    no_tesseract(tmp_path, monkeypatch)
    pdf = as_picture(tmp_path / 'p.pdf', 100)
    answer(tmp_path / 'r', SHEETS / 'comments.pdf' if left in ('another', 'foreign') else pdf, [], **({'failed': core.UNUSABLE} if left == 'failed' else {}))
    if left == 'damaged':
        (tmp_path / 'r/ocr/reply.json').write_text('{"pdf": ')
    if left == 'foreign':   # asked about this drawing, answered about another
        (tmp_path / 'r/ocr/pages.json').write_text(json.dumps({'pdf': reading.fingerprint(pdf), 'pages': []}))
    r = run(tmp_path / 'r', pdf)
    assert r.returncode and says in r.stderr and 'Traceback' not in r.stderr
    assert not (tmp_path / 'r/state.pkl').exists()


def test_bad_words_from_the_sandbox_are_left_out(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 100)
    good = {'text': ' |QQ-417, ', 'conf': .9, 'bbox': [100, 100, 140, 110]}
    bad = [{**good, 'text': 5}, {**good, 'text': ''}, {**good, 'text': 'x' * 201}, {**good, 'bbox': [1, 2, 3]}, {**good, 'bbox': [100, 100, float('nan'), 110]},
           {**good, 'bbox': [100, 100, 1e9, 110]}, {**good, 'conf': 'high'}, {'text': 'no box'}, 'not a word', None]
    answer(tmp_path / 'r', pdf, [*bad, good])
    pages = sheet.read(core.Run(tmp_path / 'r'), pdf, {})
    assert [t['text'] for t in pages[0]['tokens']] == ['QQ-417'] == [t['text'] for t in pages[0]['ocr']]
    assert pages[0]['read'] and pages[0]['reader'] == 'RapidOCR' and pages[0]['h'] == pytest.approx(8.7)


def test_covered_text_on_a_picture_reaches_nothing(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 100, name='comments')
    words = words_of(SHEETS / 'comments.pdf', pymupdf.open(pdf)[0].rect)
    secret = next(w for w in words if 'NORTHPORT' in w['text'])
    doc = pymupdf.open(pdf)
    a = doc[0].add_rect_annot(pymupdf.Rect(secret['bbox']) + (-2, -2, 2, 2))
    a.set_colors(stroke=(0, 0, 0), fill=(0, 0, 0))
    a.update()
    doc.save(tmp_path / 'c.pdf')
    answer(tmp_path / 'r', tmp_path / 'c.pdf', words)
    pages = sheet.read(core.Run(tmp_path / 'r'), tmp_path / 'c.pdf', {})
    reading.compare(pages[0])
    assert not [t for t in pages[0]['tokens'] + pages[0]['ocr'] if 'NORTHPORT' in t['text']]
    assert not [k for k in pages[0]['seen'] if 'NORTHPORT' in k]


# ---- only what both readers read is certain

def two_readers(ocr, model):
    """A picture page from what each reader read: [(text, x)] on one line each."""
    tok = lambda source: lambda item: {'text': item[0], 'bbox': [item[1], 10, item[1] + 40, 18], 'source': source, 'colour': None, 'size': 8, 'dir': (1, 0)}
    ocr, model = list(map(tok('ocr'), ocr)), list(map(tok('model'), model))
    taken = {t['bbox'][0] for t in model}
    page = {'no': 0, 'h': 8, 'picture': True, 'read': True, 'reader': 'RapidOCR', 'ocr': ocr, 'tokens': model + [t for t in ocr if t['bbox'][0] not in taken],
            'replaced': [t for t in ocr if t['bbox'][0] in taken], 'labels': [], 'shapes': []}
    reading.compare(page)
    return page


def checked(tmp_path, page, scope='', rows=(), drawing='', nodes=None, how='on the marking', at='N1'):
    r = core.Run(tmp_path)
    items = inventory.build(r, [page], {}, {})
    for t in items:
        t.update(node=at, on=[at], how=how, near=[at])
    node = {'name': '', 'scope': scope, 'intent': '', 'drawing': drawing, 'tags': core.parse_tags(scope), 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    devs = [{'node': 'N1', 'sheet': 'S', 'cell': 'D2', 'text': 'No flow', 'params': ['flow'], 'guides': ['NO'],
             'causes': [{'text': t, 'items': [t], 'cell': 'E2', 'consequences': []} for t in rows]}]
    ws = {'nodes': {'N1': node}, 'deviations': devs, 'loose': [], 'columns': {}}
    nodes = nodes or {'N1': {'shapes': [], 'pages': [0]}}
    refs = inventory.drawing_refs([page], ws)
    return [f for f in checks.run_checks(r, [page], nodes, [], items, ws, refs, None, {})[0] if f['check'] in checks.ON_SHEET]


@pytest.mark.parametrize('ocr,model,group', [(True, True, 'incorrect'), (True, False, 'cannot verify'), (False, True, 'cannot verify')])
def test_a_typo_is_incorrect_only_when_both_readers_read_the_printed_tag(tmp_path, ocr, model, group):
    page = two_readers([('QQ-921', 10)] if ocr else [], [('QQ-921', 10)] if model else [])
    [f] = [f for f in checked(tmp_path, page, rows=['QQ-912 fails']) if f['check'] == 'tag-typo']
    assert f['group'] == group
    assert (group == 'incorrect') == ('one of the two readers' not in f['detail'])


@pytest.mark.parametrize('ocr,model', [('QQ417', ''), ('', 'QQ-417'), ('see QQ 417, shut', '')])
def test_a_tag_either_reader_saw_is_not_reported_missing(tmp_path, ocr, model):
    page = two_readers([(ocr, 10)] if ocr else [], [(model, 10)] if model else [])
    assert not [f for f in checked(tmp_path, page, rows=['QQ-417 fails']) if f['check'] in ('tag-not-found', 'tag-typo')]
    assert [f['check'] for f in checked(tmp_path, page, rows=['QQ-41 fails']) if f['check'] == 'tag-not-found']   # no match inside a longer code


@pytest.mark.parametrize('a,b,same', [('AB4321100CD9-001A', 'AB4321-100-CD9-001A', True), ('PT-900', 'PT-9001', False), ('QQ 417', 'QQ-417', True)])
def test_what_counts_as_the_same_reading(a, b, same):
    page = two_readers([(a, 10)], [(b, 10)])
    assert reading.agreed(page, core.key(b), [10, 10, 50, 18]) is same
    assert not reading.agreed(page, core.key(b), [400, 10, 440, 18])   # read, but nowhere near here
    assert reading.agreed({'h': 8}, 'ANY', [0, 0, 1, 1])   # a drawing with text has one way to read it


@pytest.mark.parametrize('printed,group', [([('QQ-77-900', 10)], 'incorrect'), ([], 'cannot verify')], ids=['certain', 'one reader'])
def test_a_wrong_drawing_number_needs_a_certain_one_on_the_drawing(tmp_path, printed, group):
    page = two_readers([*printed, ('ZZ-88-100', 100)], printed)
    [f] = [f for f in checked(tmp_path, page, drawing='YY-55-200') if f['check'] == 'drawing-number']
    assert f['group'] == group and ('QQ-77-900' in f['detail']) == bool(printed) and ('ZZ-88-100' in f['detail']) != bool(printed)
    assert page['unsure_refs'] == ['ZZ-88-100']


def test_a_drawing_number_the_workbook_cites_is_found_without_its_hyphens(tmp_path):
    page = two_readers([('AB4321100CD9-001A', 10)], [])
    assert not [f for f in checked(tmp_path, page, drawing='AB4321-100-CD9-001A') if f['check'] == 'drawing-number']
    ws = {'nodes': {}, 'deviations': [], 'loose': [{'label': 'drawing', 'text': 'AB4321-100-CD9-001A'}]}
    assert inventory.drawing_refs([page], ws) == ['AB4321-100-CD9-001A'] == page['unsure_refs']
    assert checks.elsewhere(['N4'], {'N4': {'drawing': 'AB4321-100-CD9-001A'}}, inventory.drawing_refs([page], ws)) == []   # it cites this drawing


def test_certain_and_uncertain_items_never_mentioned_are_both_listed(tmp_path):
    page = two_readers([('QQ-417', 10), ('QQ-532', 100)], [('QQ-417', 10)])
    found = [f for f in checked(tmp_path, page) if f['check'] == 'never-mentioned']
    assert sorted((f['group'], 'read by one reader only' in f['title']) for f in found) == [('cannot verify', True), ('missing', False)]
    assert len({f['id'] for f in found}) == 2 and [f['severity'] for f in found if f['group'] == 'cannot verify'] == ['low']


def test_an_uncertain_reading_supports_no_incorrect_finding_about_a_node(tmp_path):
    page = two_readers([('QQ-417', 10)], [])
    found = checked(tmp_path, page, scope='QQ-417', nodes={'N2': {'shapes': [{'page': 0, 'bbox': [0, 0, 1, 1]}], 'pages': [0], 'doubtful': True}})
    assert [(f['check'], f['group']) for f in found if f['check'] == 'node-not-in-worksheet'] == [('node-not-in-worksheet', 'cannot verify')]


def test_a_label_only_one_reader_saw_marks_a_doubtful_node(tmp_path):
    doc = pymupdf.open()
    doc.new_page(width=600, height=400).draw_line((60, 100), (540, 100), color=(.9, .1, .1), width=8)
    for read, doubtful in ((['NODE', '1'], False), ([], True)):
        ocr = [{'text': t, 'bbox': [100 + 40 * i, 70, 135 + 40 * i, 80], 'source': 'ocr', 'colour': (.9, .1, .1), 'size': 8, 'dir': (1, 0)} for i, t in enumerate(['NODE', '1'])]
        model = [{'text': 'NODE 1', 'bbox': [100, 70, 175, 80], 'source': 'model', 'colour': (.9, .1, .1), 'size': 8, 'dir': (1, 0)}] if read else []
        page = {'no': 0, 'h': 8, 'picture': True, 'line': 1, 'ocr': ocr, 'tokens': model or ocr, 'shapes': sheet._drawn(doc[0], doc[0].rotation_matrix)}
        reading.compare(page)
        nodes = marks.find(core.Run(tmp_path), [page], {})[0]
        assert list(nodes) == ['N1'] and bool(nodes['N1'].get('doubtful')) is doubtful
    typed = {'text': 'NODE 1', 'bbox': [100, 70, 175, 80], 'source': 'comment', 'colour': (.9, .1, .1)}   # in the PDF itself, so certain
    page = {**page, 'ocr': ocr[:0], 'tokens': [typed, *ocr[1:]]}
    reading.compare(page)
    assert not marks.find(core.Run(tmp_path), [page], {})[0]['N1'].get('doubtful')


def test_the_listing_says_who_read_each_tag(tmp_path):
    page = two_readers([('QQ-417', 10), ('QQ-532', 100)], [('QQ-417', 10), ('QQ-658', 200), ('QQ-532', 300)])
    items = inventory.build(core.Run(tmp_path), [page], {}, {})
    got = {t['tag']: t['read_from'] for t in extract.build([page], {}, items, [], {})['tags']}
    assert got == {'QQ-417': 'picture, both readers', 'QQ-532': got['QQ-532'], 'QQ-658': 'picture, model only'}
    assert got['QQ-532'] in ('picture, text reader only', 'picture, model only')
    one = two_readers([('QQ-532', 100)], [])
    assert extract.build([one], {}, inventory.build(core.Run(tmp_path), [one], {}, {}), [], {})['tags'][0]['read_from'] == 'picture, text reader only'


def test_the_report_says_who_read_a_picture():
    assert reading.read_by([{'picture': False, 'tokens': []}]) is None
    assert reading.read_by([two_readers([('a', 1)], [('a', 1)])]) == 'Read by RapidOCR and by the AI.'
    alone = {**two_readers([('a', 1)], []), 'reader': 'Tesseract', 'fallback': 'the sandbox could not be used'}
    assert reading.read_by([alone]) == 'Read by Tesseract only (the sandbox could not be used), so nothing read from the picture is reported as incorrect.'


def test_without_the_model_nothing_read_from_a_picture_is_incorrect(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 200, name='comments')
    answer(tmp_path / 'r', pdf, words_of(SHEETS / 'comments.pdf', pymupdf.open(pdf)[0].rect))
    r = run(tmp_path / 'r', pdf, SHEETS / 'comments.xlsx')
    assert r.returncode == 0, r.stderr
    found = json.loads((tmp_path / 'r/code_findings.json').read_text())
    assert [f for f in found if f['check'] in checks.ON_SHEET]
    assert not [f['title'] for f in found if f['check'] in checks.ON_SHEET and f['group'] == 'incorrect']
    assert 'read by one reader only, not certain: ' in (tmp_path / 'r/judge/drawing.txt').read_text(encoding='utf-8')


# ---- what is sent to the sandbox is the page as it shows

def sent_for(tmp_path, doc):
    doc.save(tmp_path / 'p.pdf')
    r = cli('prepare', tmp_path / 'p.pdf', '--run', tmp_path / 'r', '--sandbox')
    assert r.returncode == 0, r.stderr
    return pymupdf.open(tmp_path / 'r/ocr/pages.pdf'), json.loads((tmp_path / 'r/ocr/pages.json').read_text())


def black(width=300, height=300):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.set_rect(pix.irect, (0, 0, 0))
    return pix


def under_a_cover():
    """A page that is one black picture, with a cover box over part of it and a hidden layer with a second picture."""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=400)
    page.insert_image(page.rect, pixmap=black())
    a = page.add_rect_annot(pymupdf.Rect(50, 50, 150, 100))
    a.set_colors(stroke=(1, 1, 1), fill=(1, 1, 1))
    a.update()
    white = black()
    white.set_rect(white.irect, (255, 255, 255))
    page.insert_image(pymupdf.Rect(200, 200, 300, 300), pixmap=white, oc=doc.add_ocg('old revision', on=False))
    return doc


def test_covers_are_painted_and_hidden_layers_stay_hidden_in_what_is_sent(tmp_path):
    sent, _ = sent_for(tmp_path, under_a_cover())
    pix = sent[0].get_pixmap(dpi=72)
    assert pix.pixel(100, 75) == (255, 255, 255)   # covered
    assert pix.pixel(250, 250) == (0, 0, 0)   # the hidden white picture does not show over the black one
    assert pix.pixel(20, 20) == (0, 0, 0) and sent[0].rect == pymupdf.Rect(0, 0, 400, 400)


def test_tesseract_does_not_see_under_a_cover(tmp_path, monkeypatch):
    under_a_cover().save(tmp_path / 'p.pdf')
    seen = []

    def tesseract(*_, input, **__):
        seen.append(cv2.imdecode(np.frombuffer(input, np.uint8), cv2.IMREAD_GRAYSCALE))
        return subprocess.CompletedProcess([], 0, b'')
    monkeypatch.setattr(sheet.shutil, 'which', lambda _: 'tesseract')
    monkeypatch.setattr(sheet.subprocess, 'run', tesseract)
    with pytest.raises(core.Stop, match='no readable text'):
        sheet.read(core.Run(tmp_path / 'r'), tmp_path / 'p.pdf', {})
    img = seen[0]
    at = lambda x, y: img[int(y / 400 * img.shape[0]), int(x / 400 * img.shape[1])]
    assert at(100, 75) == 255 and at(20, 20) == 0


def test_pictures_shared_between_pages_are_not_multiplied(tmp_path):
    noise = np.random.default_rng(1).integers(0, 255, (600, 600, 3), np.uint8)
    png = cv2.imencode('.png', noise)[1].tobytes()
    doc, xref = pymupdf.open(), 0
    for _ in range(5):
        page = doc.new_page(width=300, height=300)
        xref = page.insert_image(page.rect, **({'xref': xref} if xref else {'stream': png}))
    sent, _ = sent_for(tmp_path, doc)
    assert len(sent) == 5 and (tmp_path / 'r/ocr/pages.pdf').stat().st_size < 2 * len(png)


def test_every_large_picture_on_a_page_is_read(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=1000, height=600)
    for box in ((50, 50, 350, 350), (600, 100, 900, 400)):
        page.insert_image(pymupdf.Rect(box), pixmap=black())
    page.insert_image(pymupdf.Rect(950, 550, 960, 560), pixmap=black(20, 20))   # a stamp, not part of the drawing
    sent, asked = sent_for(tmp_path, doc)
    assert asked['pages'][0]['view'] == pytest.approx([50, 50, 900, 400], abs=1)
    pix = sent[0].get_pixmap(dpi=72)
    assert pix.pixel(200, 200) == (0, 0, 0) == pix.pixel(750, 250) and pix.pixel(475, 200) == (255, 255, 255)


# ---- drawing numbers and doubtful nodes

@pytest.mark.parametrize('cited', ['CD9-001A', 'AB4321100CD9001A', 'AB4321-100-CD9-001A', 'Dwg: AB4321 100-CD9-001A, Rev. 2'])
@pytest.mark.parametrize('by_both', [True, False])
def test_a_cited_drawing_number_is_compared_without_hyphens(tmp_path, cited, by_both):
    printed = [('AB4321100CD9-001A', 10), ('ZZ-88-100', 100)]
    page = two_readers(printed, printed if by_both else [('ZZ-88-100', 100)])
    assert not [f for f in checked(tmp_path, page, drawing=cited) if f['check'] == 'drawing-number']
    ws = {'nodes': {'N4': {'drawing': cited}}, 'loose': []}
    assert checks.elsewhere(['N4'], ws['nodes'], inventory.drawing_refs([page], ws)) == []


@pytest.mark.parametrize('cited', ['CD9-002A', 'PID-9999-001 Sheet1'])
def test_another_drawing_number_is_still_found(tmp_path, cited):
    page = two_readers([('AB4321100CD9-001A', 10), ('ZZ-88-100', 100), ('SHEET1', 200)], [('ZZ-88-100', 100), ('SHEET1', 200)])
    assert [f['group'] for f in checked(tmp_path, page, drawing=cited) if f['check'] == 'drawing-number'] == ['incorrect']


@pytest.mark.parametrize('doubtful', [None, 'N1', 'N2'])
def test_a_claim_naming_a_doubtful_node_is_not_certain(tmp_path, doubtful):
    page = two_readers([('QQ-417', 10)], [('QQ-417', 10)])
    node = lambda n: {'shapes': [{'page': 0, 'bbox': [0, 0, 1, 1]}], 'pages': [0], 'doubtful': n == doubtful}
    nodes = {n: node(n) for n in ('N1', 'N2')}
    [f] = [f for f in checked(tmp_path, page, scope='QQ-417', nodes=nodes, at='N2') if f['check'] == 'wrong-node']
    assert f['group'] == ('cannot verify' if doubtful else 'incorrect')
    [f] = [f for f in checked(tmp_path, page, nodes=nodes) if f['check'] == 'never-mentioned']
    assert f['group'] == ('cannot verify' if doubtful == 'N1' else 'missing')


def test_a_node_named_by_a_typed_comment_is_certain(tmp_path):
    line = sheet._shape('annotation', [(60, 100, 540, 100)], [60, 100, 540, 100], (.9, .1, .1), None, 8, 1, 'NODE 1')
    printed = {'text': 'NODE 1', 'bbox': [100, 70, 175, 80], 'source': 'ocr', 'colour': (.9, .1, .1), 'size': 8, 'dir': (1, 0)}
    page = {'no': 0, 'h': 8, 'picture': True, 'line': 1, 'ocr': [printed], 'tokens': [printed], 'shapes': [line], 'labels': []}
    reading.compare(page)
    nodes = marks.find(core.Run(tmp_path), [page], {})[0]
    assert list(nodes) == ['N1'] and not nodes['N1'].get('doubtful')


def model_reads(folder, items):
    """Writes the model's answer for [(text, box on the page)] into the tiles the first pass made."""
    tiles = json.loads((folder / 'read/tiles.json').read_text())['tiles']
    reply = {}
    for text, box in items:
        t = next(t for t in tiles if t['box'][0] <= box[0] and t['box'][1] <= box[1] and t['box'][2] >= box[2] and t['box'][3] >= box[3])
        x0, y0, x1, y1 = t['box']
        at = [(box[0] - x0) / (x1 - x0) * 100, (box[1] - y0) / (y1 - y0) * 100, (box[2] - x0) / (x1 - x0) * 100, (box[3] - y0) / (y1 - y0) * 100]
        reply.setdefault(t['tile'], []).append({'text': text, 'at': at, 'bubble': False, 'turned': False})
    (folder / 'read/reply.json').write_text(json.dumps({'tiles': [{'tile': t, 'items': i} for t, i in reply.items()]}))


def test_a_misreading_by_the_model_does_not_lose_a_node_label(tmp_path):
    pdf = as_picture(tmp_path / 'p.pdf', 200, name='comments')
    words = words_of(SHEETS / 'comments.pdf', pymupdf.open(pdf)[0].rect)
    answer(tmp_path / 'r', pdf, words)
    assert run(tmp_path / 'r', pdf, SHEETS / 'comments.xlsx').returncode == 0
    model_reads(tmp_path / 'r', [('NODE I', w['bbox']) for w in words if w['text'].startswith('Node ')])
    r = run(tmp_path / 'r', pdf, SHEETS / 'comments.xlsx')
    assert r.returncode == 0, r.stderr
    drawn = (tmp_path / 'r/judge/drawing.txt').read_text(encoding='utf-8')
    assert all(f'=== N{i}' in drawn for i in (1, 2, 3))


# ---- a sandbox that ran out of time or memory

def test_the_sandbox_keeps_the_pages_it_finished(tmp_path, monkeypatch):
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=200, height=200)
    doc.save(tmp_path / 'pages.pdf')
    (tmp_path / 'pages.json').write_text(json.dumps({'pdf': 'abc', 'pages': [{'no': n, 'view': [0, 0, 200, 200], 'native': 1} for n in (3, 5)]}))
    calls = []

    def ocr(img, **_):
        calls.append(1)
        if len(calls) > 6:   # the first page takes six: three tiles, each as it is and faded
            raise MemoryError
        return None, None
    monkeypatch.setitem(sys.modules, 'rapidocr_onnxruntime', SimpleNamespace(RapidOCR=lambda: ocr))
    monkeypatch.setitem(sys.modules, 'resource', SimpleNamespace(RUSAGE_SELF=0, getrusage=lambda _: SimpleNamespace(ru_maxrss=0)))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(MemoryError):
        vm_ocr.main()
    got = json.loads((tmp_path / 'words.json').read_text())
    assert got['pdf'] == 'abc' and [p['no'] for p in got['pages']] == [3]


def two_pictures(tmp_path):
    one = pymupdf.open(as_picture(tmp_path / 'one.pdf', 100, name='comments'))
    doc = pymupdf.open()
    doc.insert_pdf(one)
    doc.insert_pdf(one)
    doc.save(tmp_path / 'p.pdf')
    return tmp_path / 'p.pdf', words_of(SHEETS / 'comments.pdf', one[0].rect)


def test_a_page_the_sandbox_did_not_finish_is_said_to_be_unread(tmp_path, monkeypatch):
    no_tesseract(tmp_path, monkeypatch)
    pdf, words = two_pictures(tmp_path)
    answer(tmp_path / 'r', pdf, words)   # page 1 only
    r = run(tmp_path / 'r', pdf, SHEETS / 'comments.xlsx')
    assert r.returncode == 0, r.stderr
    cover = json.loads((tmp_path / 'r/coverage.json').read_text())
    assert [s for s in cover['notChecked'] if s.startswith('Page 2') and 'did not finish' in s]
    assert 'Page 2 was not read by the text reader' in cover['readBy']
    assert (tmp_path / 'r/read/tiles.json').exists() and 1 in {t['page'] for t in json.loads((tmp_path / 'r/read/tiles.json').read_text())['tiles']}


def test_nothing_finished_stops_with_the_reason(tmp_path, monkeypatch):
    no_tesseract(tmp_path, monkeypatch)
    pdf, _ = two_pictures(tmp_path)
    answer(tmp_path / 'r', pdf, pages=[])
    r = run(tmp_path / 'r', pdf)
    assert r.returncode and 'did not finish' in r.stderr and 'Tesseract is not installed' in r.stderr and 'Traceback' not in r.stderr


def test_what_could_be_on_an_unread_page_is_not_certain(tmp_path):
    node = lambda tags, drawing='': {'name': '', 'scope': tags, 'intent': '', 'drawing': drawing, 'tags': core.parse_tags(tags), 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node('QQ-912', 'YY-55-200'), 'N2': node('')}, 'deviations': [], 'loose': [], 'columns': {}}
    item = {'tag': 'QQ-921', 'key': 'QQ921', 'kind': 'tag', 'prefix': 'QQ', 'number': '921', 'page': 0, 'bbox': [0, 0, 5, 5], 'node': None, 'on': [], 'near': [], 'how': None, 'gap': 0}
    for unread, groups in ((None, {'incorrect', 'missing'}), ('the sandbox did not finish', {'cannot verify'})):
        pages = [{'no': 0, 'picture': True}, {'no': 1, 'picture': True, **({'unread': unread} if unread else {})}]
        found = checks.run_checks(core.Run(tmp_path), pages, {}, [], [item], ws, ['ZZ-88-100'], None, {})[0]
        mine = [f for f in found if f['check'] in ('node-not-marked', 'drawing-number', 'tag-typo')]
        assert len(mine) == 4 and {f['group'] for f in mine} == groups


def test_the_picture_sent_to_the_sandbox_is_enlarged_smoothly(tmp_path):
    import types

    import pymupdf

    from hazop_agent.client_review import sheet

    src = tmp_path / 'a.pdf'
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), False)
    pix.clear_with(255)
    doc.new_page().insert_image(pymupdf.Rect(72, 72, 272, 172), pixmap=pix)
    doc.save(src)
    sheet._send(types.SimpleNamespace(dir=tmp_path), src, doc, [(0, pymupdf.Rect(72, 72, 272, 172), 1.0, [])])
    out = pymupdf.open(tmp_path / 'ocr' / 'pages.pdf')
    assert out.xref_get_key(out[0].get_images()[0][0], 'Interpolate') == ('bool', 'true')


def test_the_second_look_is_sent_enlarged_close_ups(tmp_path):
    spot = lambda x, y: {'page': 0, 'bbox': [x, y, x + 30, y + 8], 'label': 'QQ-901', 'claim': 'nothing beside it'}
    far = [spot(40 + 90 * i, 40 + 40 * i) for i in range(10)]
    kept = [{'id': 'j1', 'drawing': [spot(100, 100), spot(105, 112)]}, {'id': 'j2', 'drawing': far}]
    judge.write_look(core.Run(tmp_path), SHEETS / 'comments.pdf', [{'no': 0, 'h': 8, 'picture': False, 'tokens': []}], kept, [], [], {'nodes': {}})
    near, many = json.loads((tmp_path / 'look/questions.json').read_text(encoding='utf-8'))['questions']
    closes = lambda q: [p for p in q['pictures'] if '_close' in p]
    assert len(closes(near)) == 1 and len(closes(many)) == judge.CLOSE_UPS < len(far)   # near spots share one; capped
    assert len(many['pictures']) <= judge.MAX_IMAGES and all(p in many['text'] and (tmp_path / 'look' / p).exists() for p in many['pictures'])


def test_a_close_up_of_small_lettering_is_larger_in_scale(tmp_path):
    kept = [{'id': 'j1', 'drawing': [{'page': 0, 'bbox': [100, 100, 112, 102.5], 'label': 'QQ-901', 'claim': 'nothing beside it'}]}]
    judge.write_look(core.Run(tmp_path), SHEETS / 'comments.pdf', [{'no': 0, 'h': 2.5, 'picture': False, 'tokens': []}], kept, [], [], {'nodes': {}})
    scale = lambda name, margin: pymupdf.Pixmap(tmp_path / 'look' / name).width / (12 + 2 * margin * 2.5)   # pixels per point
    assert scale('j1_close1.png', 6) > 1.9 * scale('j1.png', 12)


@pytest.mark.parametrize('cited, read, gone', [
    ('6"-P-1001-A1A', ['P-100', ''], False), ('6"-P-1001-A1A', ['6"-P-1001-A1A'], True), ('FV-101', ['V-101'], False), ('V-101', ['PSV-101'], False),
    ('PSV-1001', ['SV-1001'], False), ('V-101', ['10-V-101'], True), ('V-101', ['V-101A'], True), ('P-901A, P-901B', ['P-901A/B'], True),
    ('P-901', ['6"-P-901-A1A'], False), ('6"-P-1001', ['6"-P-1001-A1A'], True), ('6"-P-1001-A1A', ['6"-P-1001'], False), ('V-101', ['V 101'], True)])
def test_only_the_cited_tag_itself_counts_as_read(tmp_path, cited, read, gone):
    findings = [{'id': 'a', 'by': 'code', 'node': None, 'nodes': [], 'drawing': [], 'title': 't', 'cited': core.parse_tags(cited)}]
    assert findings[0]['cited']
    reply = {'verdicts': [{'id': 'a', 'verdict': 'wrong', 'seen': 's', 'read': read}]}
    aside = judge.set_aside(core.Run(tmp_path), findings, [{'id': 'a', 'kind': 'code'}], reply, {'result': ''}, {'nodes': {}, 'deviations': []})[1]
    assert bool(aside) == gone


def test_a_close_up_of_a_picture_is_enlarged_smoothly(tmp_path):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False)
    pix.clear_with(255)
    pix.set_rect(pymupdf.IRect(0, 0, 10, 20), (0, 0, 0))
    doc = pymupdf.open()
    doc.new_page(width=100, height=100).insert_image(pymupdf.Rect(0, 0, 100, 100), pixmap=pix)
    doc.save(tmp_path / 'a.pdf')
    judge.crop(tmp_path / 'a.pdf', 0, [0, 0, 100, 100], tmp_path / 'a.png', smooth=True)
    out = pymupdf.Pixmap(tmp_path / 'a.png')
    assert any(40 < out.pixel(x, 5)[0] < 215 for x in range(out.width))


@pytest.mark.parametrize('read, gone', [([], False), (['QQT-901', 'QQ-910'], False), (['QQ-901'], False), (['QQ-901', '10-QQ-902'], True)])
def test_a_finding_about_a_missing_tag_is_set_aside_only_when_that_tag_was_read(tmp_path, read, gone):
    findings = [{'id': 'a', 'by': 'code', 'node': None, 'nodes': [], 'drawing': [], 'title': 't', 'cited': core.parse_tags('QQ-901, QQ-902')}]
    reply = {'verdicts': [{'id': 'a', 'verdict': 'wrong', 'seen': 'the tag reads QQT-901, not QQ-901', 'read': read}]}
    r = core.Run(tmp_path)
    kept, aside = judge.set_aside(r, findings, [{'id': 'a', 'kind': 'code'}], reply, {'result': ''}, {'nodes': {}, 'deviations': []})
    assert bool(aside) == gone and bool(kept) != gone and bool(r.log['issues']) != gone


@pytest.mark.parametrize('picture', [False, True])
def test_a_finding_about_a_missing_tag_names_the_tags_it_cites(tmp_path, picture):
    ws = {'nodes': {'N1': {'name': '', 'scope': 'QQ-901, ZZ-555', 'intent': '', 'drawing': '', 'tags': core.parse_tags('QQ-901, ZZ-555'), 'sheet': 'S', 'cell': 'A1', 'cells': {}}},
          'deviations': [], 'loose': [], 'columns': {}}
    item = {'tag': 'QQ-910', 'key': 'QQ910', 'kind': 'tag', 'prefix': 'QQ', 'number': '910', 'page': 0, 'bbox': [0, 0, 5, 5], 'node': 'N1', 'on': ['N1'], 'near': [], 'how': 'on the marking', 'gap': 0}
    ws['deviations'] = [{'node': 'N1', 'sheet': 'S', 'cell': 'B2', 'text': 'No flow', 'guides': [], 'params': [], 'causes': []}]
    found = checks.run_checks(core.Run(tmp_path), [{'no': 0, 'picture': picture, 'h': 8}], {'N1': {'shapes': [], 'pages': [0]}}, [], [item], ws, [], None, {})[0]
    cited = sorted(t for f in found if f['check'] in ('tag-typo', 'tag-not-found') for t in (c['tag'] for c in f['cited']))
    assert cited == ['QQ-901', 'ZZ-555']


# ---- node labels as two readers left them

RED, PALE, GREEN = (.9, .1, .1), (.95, .55, .55), (.1, .6, .1)


def marked_page(draw, ocr=(), model=()):
    """A picture page with what `draw` paints and [(text, box)] from each reader; the model's words replace the text reader's."""
    page = pymupdf.open().new_page(width=600, height=400)
    draw(page)
    tok = lambda source: lambda t: {'text': t[0], 'bbox': list(t[1]), 'source': source, 'colour': RED, 'size': 8, 'dir': (1, 0)}
    ocr, model = list(map(tok('ocr'), ocr)), list(map(tok('model'), model))
    p = {'no': 0, 'h': 8, 'picture': True, 'line': 1, 'ocr': ocr, 'tokens': model or ocr, 'replaced': ocr if model else [], 'shapes': sheet._drawn(page, page.rotation_matrix)}
    reading.compare(p)
    return p


def label_box(page, y=66, colour=RED):
    page.draw_rect(pymupdf.Rect(95, y, 180, y + 18), color=colour, width=1)


def logo(page):
    page.draw_rect(pymupdf.Rect(400, 300, 420, 320), color=None, fill=PALE)


def test_the_text_reader_adds_no_second_node_where_the_model_read_a_label(tmp_path):
    def draw(page):
        page.draw_line((60, 100), (540, 100), color=RED, width=8)
        label_box(page)
    p = marked_page(draw, ocr=[('NODE 1', (100, 70, 175, 80))], model=[('NODE 4', (100, 70, 175, 80))])
    nodes, unclear, _ = marks.find(core.Run(tmp_path), [p], {})
    assert list(nodes) == ['N4'] and nodes['N4']['doubtful'] and p['maybe'] == ['N1'] and not unclear
    node = {'name': '', 'scope': '', 'intent': '', 'drawing': '', 'tags': [], 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node, 'N4': node}, 'deviations': [], 'loose': [], 'columns': {}}
    found = checks.run_checks(core.Run(tmp_path), [p], nodes, unclear, [], ws, [], None, {})[0]
    assert [(f['node'], f['group']) for f in found if f['check'] == 'node-not-marked'] == [('N1', 'cannot verify')]


def test_the_number_of_a_tag_is_not_a_node_label(tmp_path):
    def draw(page):
        label_box(page)
        logo(page)
    p = marked_page(draw, ocr=[('041A', (120, 70, 160, 80))], model=[('QQ-041A', (100, 70, 175, 80))])
    nodes, unclear, _ = marks.find(core.Run(tmp_path), [p], {}, needed=False)
    assert not nodes and not unclear


@pytest.mark.parametrize('long', [True, False], ids=['a marking', 'a logo'])
def test_only_long_paint_matches_a_label_by_hue(tmp_path, long):
    def draw(page):
        label_box(page)
        label_box(page, 216, GREEN)
        page.draw_line((60, 250), (540, 250), color=GREEN, width=8)
        if long:
            page.draw_line((60, 100), (540, 100), color=PALE, width=8)
        else:
            logo(page)
    p = marked_page(draw, ocr=[('NODE 1', (100, 70, 175, 80)), ('NODE 2', (100, 220, 175, 230))])
    nodes, unclear, _ = marks.find(core.Run(tmp_path), [p], {})
    assert set(nodes) == ({'N1', 'N2'} if long else {'N2'})
    assert [(u['why'], u['nodes']) for u in unclear] == ([] if long else [('label without a marking', ['N1'])])


# ---- where the readers differ, both readings are kept

@pytest.mark.parametrize('rows,groups', [(['QQ-01 fails'], []), ([], ['cannot verify'])], ids=['studied', 'not studied'])
def test_the_text_readers_version_of_a_tag_withholds_a_claim(tmp_path, rows, groups):
    found = checked(tmp_path, two_readers([('QQ-01', 10)], [('QQ-61', 10)]), rows=rows)
    assert [f['group'] for f in found if f['check'] == 'never-mentioned'] == groups
    assert not [f for f in found if 'QQ-01' in f['title'] + f['detail']]   # it is never a finding of its own


def test_a_train_letter_matches_the_text_readers_version(tmp_path):
    found = checked(tmp_path, two_readers([('QQ-01A', 10)], [('QQ-61', 10)]), rows=['QQ-01 fails'])
    assert not [f for f in found if f['check'] in ('tag-not-found', 'tag-typo')]


def test_the_judge_and_the_drawing_number_show_both_readings(tmp_path):
    page = two_readers([('QQ-01', 10), ('QQ-71-900', 100)], [('QQ-61', 10), ('QQ-77-900', 100)])
    [f] = [f for f in checked(tmp_path, page, drawing='YY-55-200') if f['check'] == 'drawing-number']
    assert 'QQ-77-900 (or QQ-71-900)' in f['detail']
    judge.write_task(core.Run(tmp_path), SHEETS / 'comments.pdf', [{**page, 'view': [0, 0, 300, 100]}], {}, inventory.build(core.Run(tmp_path), [page], {}, {}), {'nodes': {}, 'deviations': []}, [])
    told = (tmp_path / 'judge/drawing.txt').read_text(encoding='utf-8')
    assert 'either may be right: ' in told and 'QQ-01 (the AI read QQ-61)' in told and 'QQ-71-900 (the AI read QQ-77-900)' in told


def test_the_judge_is_told_the_alarm_letters_beside_an_instrument(tmp_path):
    bubble = lambda tag, x: {'tag': tag, 'key': core.key(tag), 'page': 0, 'bbox': [x, 10, x + 20, 30], 'bubble': True, 'node': None, 'on': [], 'how': None}
    letter = lambda text, x: {'text': text, 'bbox': [x, 16, x + 4, 24], 'source': 'text', 'colour': None, 'dir': (1, 0)}
    page = {'no': 0, 'h': 8, 'picture': False, 'view': [0, 0, 600, 100], 'tokens': [letter('L', 124), letter('HH', 420), letter('H', 165)]}   # beside, on the frame, inside a bubble
    told = lambda p: judge.write_task(core.Run(tmp_path), SHEETS / 'comments.pdf', [p], {}, [bubble('QQ-901', 100), bubble('QQ-902', 156)], {'nodes': {}, 'deviations': []}, []) or (
        tmp_path / 'judge/drawing.txt').read_text(encoding='utf-8')
    assert '=== alarm letters beside an instrument: QQ-901: L\n' in told(page)
    assert 'QQ-901: L (one reader)\n' in told({**page, 'readers': {'ocr': [('L', [124, 16, 128, 24])], 'model': []}})
    assert 'an alarm not listed is not proof that none is drawn' in judge.PROMPT


# ---- each drawing number a field gives is judged by itself

PRINTED = ['AB-100-CD9-001B', 'AB-100-CD9-003']
ONE, THREE, THIRTY = PRINTED[0], PRINTED[1], 'AB-100-CD9-030'


@pytest.mark.parametrize('text,right,wrong', [
    (f'{ONE}, {THIRTY}', [ONE], [THIRTY]), (f'{ONE}/{THIRTY}', [ONE], [THIRTY]), (f'{ONE} {THIRTY}', [ONE], [THIRTY]), (f'{THIRTY}\n{ONE}', [ONE], [THIRTY]),
    (f'{ONE}/003', [ONE, THREE], []), (f'{ONE}/030', [ONE], [THIRTY]),
    ('AB-100/CD9-002A', [], ['CD9-002A']), ('AB-100-CD9 / 002A', [], ['AB-100-CD9-002A']),
    ('CD9-001B', ['CD9-001B'], []), ('AB-100 CD9-001B', [ONE], []),
    (f'{ONE}, Unit-300A', [ONE], []), (f'{ONE} (Area 300)', [ONE], []), ('(Area 300)', [], []),
    (f'{ONE} Rev. 2, Sheet1 of 3, dated 12/05/2024', [ONE], []),
    (f'{ONE}, 2024, 300#', [ONE], []), (f'{ONE}/003, PSV-9001', [ONE, THREE], [])])
def test_the_numbers_a_field_gives(text, right, wrong):
    got, _, bad = checks.numbers(text, PRINTED)
    assert (got, bad) == (right, wrong)
    assert checks.cites(text, PRINTED) is bool(right)


def test_a_number_is_not_the_start_of_a_longer_one():
    assert checks.numbers('AB-100-CD9-001', ['AB-100-CD9-0018']) == ([], [], ['AB-100-CD9-001'])
    assert checks.numbers('AB-100-CD9', PRINTED) == ([], ['AB-100-CD9'], []) and checks.cites('AB-100-CD9', PRINTED)


def test_the_start_of_a_number_read_from_a_picture_is_not_printed():
    ws = {'nodes': {}, 'loose': [{'label': 'drawing', 'text': 'QQ-77-900'}]}
    assert inventory.drawing_refs([two_readers([('QQ-77-9001', 10)], [])], ws) == ['QQ-77-9001']


def numbered(tmp_path, *given):
    """A workbook of one node with `given` in the drawing column of its rows, checked against PRINTED."""
    wb = openpyxl.Workbook()
    wb.active.append(['Node', 'Drawing', 'Deviation', 'Cause', 'Consequence'])
    for i, number in enumerate(given):
        wb.active.append([1, number, 'No flow', f'cause {i}', 'effect'])
    wb.save(tmp_path / 'w.xlsx')
    r = core.Run(tmp_path)
    ws = worksheet.read(r, tmp_path / 'w.xlsx', {})
    found, _, skipped = checks.run_checks(r, [{'no': 0, 'picture': False, 'h': 8}], {'N1': {'shapes': [], 'pages': [0]}}, [], [], ws, PRINTED, None, {})
    return sorted((f['cited'][0]['tag'], f['group'], f['severity'], f['node'], [c['cell'] for c in f['worksheet']]) for f in found if f['check'] == 'drawing-number'), skipped


def test_a_wrong_number_in_a_row_is_found_with_its_cell(tmp_path):
    found, _ = numbered(tmp_path, ONE, THIRTY, 'AB-100-CD9-007', THIRTY)
    assert found == [('AB-100-CD9-007', 'cannot verify', 'low', 'N1', ['B4']), (THIRTY, 'incorrect', 'high', 'N1', ['B3', 'B5'])]   # 007: perhaps a third sheet
    assert numbered(tmp_path, THIRTY)[0] == [(THIRTY, 'incorrect', 'high', 'N1', ['B2'])]   # nothing right beside it


def test_a_field_without_a_number_is_said_to_be_unchecked(tmp_path):
    found, skipped = numbered(tmp_path, 'see the cover')
    assert not found and [s for s in skipped if s.startswith('Drawing number')]


# ---- what may set a finding aside

@pytest.mark.parametrize('cited, read, gone', [(THIRTY, [], False), (THIRTY, [ONE], False), (THIRTY, [THIRTY], True), ('CD9-030', [THIRTY], True)])
def test_a_drawing_number_finding_goes_only_when_the_cited_number_was_read(tmp_path, cited, read, gone):
    findings = [{'id': 'a', 'by': 'code', 'node': None, 'nodes': [], 'drawing': [], 'title': 't', 'cited': [{'tag': cited, 'key': core.key(cited), 'kind': 'drawing'}]}]
    reply = {'verdicts': [{'id': 'a', 'verdict': 'wrong', 'seen': 's', 'read': read}]}
    aside = judge.set_aside(core.Run(tmp_path), findings, [{'id': 'a', 'kind': 'code'}], reply, {'result': ''}, {'nodes': {}, 'deviations': []})[1]
    assert bool(aside) == gone
    assert 'cites wrongly' in judge.LOOK and 'does not make it wrong' in judge.LOOK


def test_the_start_of_a_metric_line_number_is_read_as_the_line(tmp_path):
    ws = {'nodes': {'N1': {'name': '', 'scope': 'WX-901-DN80-A1', 'intent': '', 'drawing': '', 'tags': core.parse_tags('WX-901-DN80-A1'), 'sheet': 'S', 'cell': 'A1', 'cells': {}}},
          'deviations': [{'node': 'N1', 'sheet': 'S', 'cell': 'D2', 'text': 'No flow', 'guides': [], 'params': [], 'causes': [{'text': 'WX-901 blocked', 'items': [], 'cell': 'E2', 'consequences': []}]}],
          'loose': [], 'columns': {}}
    line = {'tag': 'WX-901-DN80-A1', 'key': 'WX901DN80A1', 'kind': 'line', 'prefix': '', 'number': '', 'page': 0, 'bbox': [0, 0, 5, 5], 'node': 'N1', 'on': ['N1'], 'near': [], 'how': 'on the marking', 'gap': 0}
    found = checks.run_checks(core.Run(tmp_path), [{'no': 0, 'picture': False, 'h': 8}], {'N1': {'shapes': [], 'pages': [0]}}, [], [line], ws, [], None, {})[0]
    assert not [f for f in found if f['check'] in ('tag-not-found', 'tag-typo')]


# ---- a safeguard of the failed item's loop is the model's question, not the code's claim

def guarded(tmp_path, cause, guard, cells=('G2',)):
    """One cause with one safeguard, checked against a drawing that has both instruments and a third one outside every node."""
    cons = {'text': 'overflow', 'cell': 'F2', 'safeguards': [{'text': guard, 'cell': c} for c in cells], 'actions': [], 'severity': '', 'likelihood': '', 'risk': ''}
    node = {'id': 'N1', 'name': '', 'intent': '', 'scope': '', 'boundary': '', 'drawing': '', 'tags': [], 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node}, 'loose': [], 'columns': {},
          'deviations': [{'node': 'N1', 'sheet': 'S', 'cell': 'D2', 'text': 'High level', 'guides': ['MORE'], 'params': ['level'], 'causes': [{'text': cause, 'items': [cause], 'cell': 'E2', 'consequences': [cons]}]}]}
    pages = [{'no': 0, 'h': 8, 'picture': False, 'view': [0, 0, 600, 400], 'tokens': [{'text': 'QG IS A LOCAL GAUGE, SEE THE LEGEND', 'bbox': [10, 300, 250, 308], 'source': 'text'}]}]
    items = [{**core.parse_tags(tag)[0], 'page': 0, 'bbox': [x, 40, x + 30, 60], 'bubble': True, 'node': node, 'on': [], 'near': [], 'how': None, 'gap': 9}
             for tag, x, node in (('QT-901', 100, 'N1'), ('QG-901', 300, 'N1'), ('ZZ-777', 510, None))]
    r = core.Run(tmp_path)
    found = [f for f in checks.run_checks(r, pages, {}, [], items, ws, [], None, {})[0] if f['check'] == 'own-safeguard']
    return r, pages, items, ws, found


def test_only_the_failed_item_itself_is_claimed_by_code(tmp_path):
    [f] = guarded(tmp_path, 'QG-901 fails', 'QG-901')[-1]
    assert (f['group'], f['severity']) == ('incorrect', 'high') and 'depends' not in f


@pytest.mark.parametrize('cause,guard', [('QT-901 fails', 'QG-901'), ('QT-901 fails', 'QAH-901 high alarm'), ('QCV-901 fails open', 'QIC-901')], ids=['gauge', 'alarm', 'valve'])
def test_a_safeguard_of_the_same_loop_is_not_claimed_whatever_its_letters(tmp_path, cause, guard):
    [f] = guarded(tmp_path, cause, guard)[-1]
    assert (f['group'], f['severity']) == ('cannot verify', 'low') and f['depends']


@pytest.mark.parametrize('verdict,group,gone', [('confirmed', 'incorrect', False), ('wrong', None, True), ('cannot verify', 'cannot verify', False), (None, 'cannot verify', False)],
                         ids=['dependent', 'independent', 'unsure', 'no model'])
def test_the_second_look_says_whether_the_safeguard_depends_on_the_failed_item(tmp_path, verdict, group, gone):
    r, pages, items, ws, found = guarded(tmp_path, 'QT-901 fails', 'QG-901')
    judge.write_task(r, SHEETS / 'comments.pdf', pages, {}, items, ws, found)
    assert 'ZZ-777 at 88,12' in (tmp_path / 'judge/drawing.txt').read_text(encoding='utf-8')   # every item and where it is, also outside the nodes
    judge.write_look(r, SHEETS / 'comments.pdf', pages, [], found, items, ws)
    [q] = json.loads((tmp_path / 'look/questions.json').read_text(encoding='utf-8'))['questions']
    assert q['id'] == found[0]['id'] and q['kind'] == 'depends' and 'sheet.png' in q['pictures'] and len([p for p in q['pictures'] if '_close' in p]) == 2
    for said in ('Does QG-901 depend on QT-901', 'QT-901 at 19,12', 'QG-901 at 52,12', 'ZZ-777 at 88,12', 'QG IS A LOCAL GAUGE', 'QT-901 fails'):
        assert said in q['text'], said
    reply = {'verdicts': [{'id': q['id'], 'verdict': verdict, 'seen': 'how it is drawn', 'read': []}] if verdict else []}
    kept, aside = judge.set_aside(r, found, [q], reply, {'result': ''}, ws)
    assert bool(aside) == gone and [f['group'] for f in kept] == ([] if gone else [group])
    if gone:
        assert aside[0]['reason'] == 'how it is drawn'
    if verdict == 'confirmed':
        assert kept[0]['severity'] == 'high' and 'how it is drawn' in kept[0]['detail'] and 'is to be seen' not in kept[0]['detail']


# ---- studied twice is judged on the words that name things

@pytest.mark.parametrize('one,two,causes,twice', [
    ('No flow of X to the Y', 'No flow of Z to the W', ('the valve of line X is shut', 'the pump of line Z trips'), False),
    ('No flow of X to the Y', 'No flow of X to the Y', ('valve shut', 'pump trips'), True),
    ('No flow', 'No flow', ('valve shut', 'pump trips'), True),
    ('High level in T-901', 'High level in T-902', ('', ''), False),
    ('No flow of feed', 'No flow of vapour', ('pump A trips', 'pump A trips'), True),
    ('No flow of feed', 'No flow of vapour', ('pump A trips', 'pump B trips'), False)])
def test_studied_twice_needs_the_same_things_named(tmp_path, one, two, causes, twice):
    dev = lambda cell, text, cause: {'node': 'N1', 'sheet': 'S', 'cell': cell, 'text': text, 'guides': ['NO'], 'params': ['flow'], 'causes': [{'text': cause, 'items': [], 'cell': cell, 'consequences': []}]}
    node = {'name': '', 'intent': '', 'scope': '', 'boundary': '', 'drawing': '', 'tags': [], 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node}, 'deviations': [dev('D2', one, causes[0]), dev('D3', two, causes[1])], 'loose': [], 'columns': {}}
    found = checks.run_checks(core.Run(tmp_path), [{'no': 0, 'picture': False, 'h': 8}], {}, [], [], ws, [], None, {})[0]
    assert bool([f for f in found if f['check'] == 'studied-twice']) is twice


@pytest.mark.parametrize('large', [False, True], ids=['fits', 'too large'])
def test_a_picture_set_too_large_to_send_goes_as_jpeg(tmp_path, monkeypatch, large):
    noise = np.random.default_rng(1).integers(0, 255, (300, 300, 3), np.uint8)
    doc = pymupdf.open()
    doc.new_page(width=300, height=300).insert_image(pymupdf.Rect(0, 0, 300, 300), stream=cv2.imencode('.png', noise)[1].tobytes())
    doc.save(tmp_path / 'p.pdf')
    if large:
        monkeypatch.setattr(sheet, 'MAX_SENT', 1000)
    sheet._send(SimpleNamespace(dir=tmp_path), tmp_path / 'p.pdf', doc, [(0, pymupdf.Rect(0, 0, 300, 300), 1.0, [])])
    sent = pymupdf.open(tmp_path / 'ocr/pages.pdf')
    image = sent[0].get_images()[0][0]
    assert ('DCTDecode' in sent.xref_get_key(image, 'Filter')[1]) is large and sent.xref_get_key(image, 'Interpolate') == ('bool', 'true')


def test_a_small_picture_beside_the_drawing_is_read_and_a_tiny_one_is_named(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=1000, height=600)
    page.insert_image(pymupdf.Rect(50, 50, 350, 350), pixmap=black())
    page.insert_image(pymupdf.Rect(600, 100, 695, 195), pixmap=black(900, 900))   # a tenth of the drawing, much sharper: a title block
    page.insert_image(pymupdf.Rect(950, 550, 960, 559), pixmap=black(20, 20))   # a thousandth of it
    doc.save(tmp_path / 'p.pdf')
    assert sheet._native(pymupdf.open(tmp_path / 'p.pdf')[0]) == pytest.approx(1)   # it does not set the scale
    answer(tmp_path / 'r', tmp_path / 'p.pdf', [{'text': 'QQ-901', 'conf': .9, 'bbox': [100, 100, 140, 110]}])
    r = run(tmp_path / 'r', tmp_path / 'p.pdf')
    assert r.returncode == 0, r.stderr
    assert sheet.read(core.Run(tmp_path / 'r'), tmp_path / 'p.pdf', {})[0]['view'] == pytest.approx([50, 50, 695, 350], abs=1)
    assert 'Page 1: 1 small picture beside the drawing was not read.' in json.loads((tmp_path / 'r/coverage.json').read_text())['notChecked']


# ---- review of the changes above

@pytest.mark.parametrize('guard', ['QAH-901 from QT-901', 'QT-901 high alarm QAH-901'])
def test_a_safeguard_naming_the_failed_item_is_claimed_whatever_else_it_names(tmp_path, guard):
    [f] = guarded(tmp_path, 'QT-901 fails', guard)[-1]
    assert (f['group'], f['severity']) == ('incorrect', 'high') and 'depends' not in f and f['title'].startswith('QT-901 ')


@pytest.mark.parametrize('cell', ['002A', 'M-1023', 'PSV-9001', '2024', '300#', 'HAZOP-2024-01'])
def test_a_cell_without_a_judgeable_number_is_named_as_unchecked_never_claimed(tmp_path, cell):
    found, skipped = numbered(tmp_path, ONE, cell)
    assert not found and [s for s in skipped if f'"{cell}"' in s and 'B3' in s]


def test_a_long_cell_is_read_quickly():
    text = ' '.join(f'word{i}' for i in range(500))
    start = time.perf_counter()
    checks.numbers(text, PRINTED)
    assert time.perf_counter() - start < 3


def test_rows_that_repeat_are_compared_once(tmp_path, monkeypatch):
    calls, real = [], checks.numbers
    monkeypatch.setattr(checks, 'numbers', lambda *a: calls.append(a) or real(*a))
    found, _ = numbered(tmp_path, *[ONE, THIRTY] * 100)
    assert len(found) == 1 and len(calls) <= 10


def test_an_equipment_tag_in_the_drawing_field_is_no_drawing_number():
    ws = {'nodes': {}, 'loose': [{'label': 'drawing', 'text': 'QQV-9001'}]}
    assert inventory.drawing_refs([two_readers([('QQV-9001', 10)], [])], ws) == []


@pytest.mark.parametrize('painted', [True, False], ids=['marked', 'no paint'])
def test_a_node_label_the_model_read_longer_is_not_a_fragment(tmp_path, painted):
    def draw(page):
        label_box(page)
        if painted:
            page.draw_line((60, 100), (540, 100), color=RED, width=8)
    p = marked_page(draw, ocr=[('NODE 1', (100, 70, 175, 80))], model=[('NODE 11', (100, 70, 175, 80))])
    nodes, unclear, _ = marks.find(core.Run(tmp_path), [p], {}, needed=False)
    assert list(nodes) == (['N11'] if painted else [])
    node = {'name': '', 'scope': '', 'intent': '', 'drawing': '', 'tags': [], 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node, 'N11': node}, 'deviations': [], 'loose': [], 'columns': {}}
    found = checks.run_checks(core.Run(tmp_path), [p], nodes, unclear, [], ws, [], None, {})[0]
    assert [(f['node'], f['group']) for f in found if f['check'] == 'node-not-marked'] == [('N1', 'cannot verify')]


@pytest.mark.parametrize('verdict', ['confirmed', 'wrong'])
def test_one_question_per_pair_answers_every_finding_of_it(tmp_path, verdict):
    r, pages, items, ws, found = guarded(tmp_path, 'QT-901 fails', 'QG-901', cells=('G2', 'G3'))
    assert len(found) == 2
    judge.write_task(r, SHEETS / 'comments.pdf', pages, {}, items, ws, found)
    judge.write_look(r, SHEETS / 'comments.pdf', pages, [], found, items, ws)
    [q] = json.loads((tmp_path / 'look/questions.json').read_text(encoding='utf-8'))['questions']
    assert 'S G2: QG-901' in q['text'] and 'S G3: QG-901' in q['text']
    kept, aside = judge.set_aside(r, found, [q], {'verdicts': [{'id': q['id'], 'verdict': verdict, 'seen': 's', 'read': []}]}, {'result': ''}, ws)
    assert [f['group'] for f in kept] == (['incorrect'] * 2 if verdict == 'confirmed' else []) and len(aside) == (0 if verdict == 'confirmed' else 2)


def test_dependency_questions_are_capped_and_the_rest_stay_unverified(tmp_path, monkeypatch):
    monkeypatch.setattr(judge, 'MAX_DEPENDS', 0, raising=False)
    r, pages, items, ws, found = guarded(tmp_path, 'QT-901 fails', 'QG-901')
    judge.write_task(r, SHEETS / 'comments.pdf', pages, {}, items, ws, found)
    assert judge.write_look(r, SHEETS / 'comments.pdf', pages, [], found, items, ws) == []
    assert judge.set_aside(r, found, [], {}, {'result': ''}, ws)[0] == found and 'not asked' in r.log['issues'][-1]['what']


def test_a_picture_off_the_page_is_ignored(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=1000, height=600)
    page.insert_image(pymupdf.Rect(50, 50, 350, 350), pixmap=black())
    page.insert_image(pymupdf.Rect(1200, 100, 1400, 300), pixmap=black(900, 900))
    doc.save(tmp_path / 'p.pdf')
    answer(tmp_path, tmp_path / 'p.pdf', [{'text': 'QQ-901', 'conf': .9, 'bbox': [100, 100, 140, 110]}])
    [p] = sheet.read(core.Run(tmp_path), tmp_path / 'p.pdf', {})
    assert p['view'] == pytest.approx([50, 50, 350, 350], abs=1) and 'left_out' not in p and sheet._native(pymupdf.open(tmp_path / 'p.pdf')[0]) == pytest.approx(1)


def test_a_value_from_a_nodes_own_sheet_is_cited_there(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = 'Cover'
    wb.active.append(['Node', 'Node 4'])
    ws = wb.create_sheet('Node 4')
    for row in (['Drawing No.', THIRTY], ['Equipment', 'QQ-901'], [], ['Deviation', 'Cause', 'Consequence'], ['No flow', 'valve shut', 'no feed']):
        ws.append(row)
    wb.save(tmp_path / 'w.xlsx')
    r = core.Run(tmp_path)
    book = worksheet.read(r, tmp_path / 'w.xlsx', {})
    found = checks.run_checks(r, [{'no': 0, 'picture': False, 'h': 8}], {'N4': {'shapes': [], 'pages': [0]}}, [], [], book, PRINTED, None, {})[0]
    cited = {f['check']: [(c['sheet'], c['cell']) for c in f['worksheet']] for f in found}
    assert cited['drawing-number'] == [('Node 4', 'B1')] and cited['tag-not-found'] == [('Node 4', 'B2')]
    assert judge._rows(book)['Node 4', '1'] == {'N4'}


ITEMS = ['QQV-9001A/B', '20-QQ-901A/B', '6"-WX-90110-A1', 'WX-90110-DN80-A1']


@pytest.mark.parametrize('item', ITEMS)
def test_a_paired_tag_or_pipe_number_is_no_drawing_number(item):
    ws = {'nodes': {}, 'loose': [{'label': 'drawing', 'text': item}]}
    assert inventory.drawing_refs([two_readers([(item, 10)], [])], ws) == []


@pytest.mark.parametrize('item', [*ITEMS, '1/2"-WX-90110-A1', '6" - WX-90110-A1'])
def test_a_lone_paired_tag_or_pipe_number_is_not_another_drawing(tmp_path, item):
    found, skipped = numbered(tmp_path, ONE, item)
    assert not found and [s for s in skipped if 'B3' in s and 'was not checked' in s]


@pytest.mark.parametrize('painted', [True, False], ids=['marked', 'no paint'])
def test_a_bare_node_number_the_model_read_longer_is_not_a_fragment(tmp_path, painted):
    def draw(page):
        label_box(page)
        if painted:
            page.draw_line((60, 100), (540, 100), color=RED, width=8)
    p = marked_page(draw, ocr=[('1', (130, 70, 138, 80))], model=[('11', (130, 70, 146, 80))])
    nodes, unclear, _ = marks.find(core.Run(tmp_path), [p], {}, needed=False)
    assert list(nodes) == (['N11'] if painted else [])
    node = {'name': '', 'scope': '', 'intent': '', 'drawing': '', 'tags': [], 'sheet': 'S', 'cell': 'A1', 'cells': {}}
    ws = {'nodes': {'N1': node, 'N11': node}, 'deviations': [], 'loose': [], 'columns': {}}
    found = checks.run_checks(core.Run(tmp_path), [p], nodes, unclear, [], ws, [], None, {})[0]
    assert [f['group'] for f in found if f['check'] == 'node-not-marked' and f['node'] == 'N1'] == ['cannot verify']
