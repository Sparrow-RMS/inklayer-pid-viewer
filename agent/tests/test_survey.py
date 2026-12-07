"""The survey's checks and outputs, without model calls."""
import pymupdf
import pytest

from hazop_agent.survey.run import check_nodes, check_operations, node_document
from hazop_agent.survey.views import Drawing


@pytest.fixture
def drawing(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=1000, height=500)
    page.insert_text((100, 100), 'TK-101', fontsize=10)   # near (0.12, 0.2)
    page.insert_text((800, 400), 'P-201A', fontsize=10)   # near (0.82, 0.8)
    path = tmp_path / 'd.pdf'
    doc.save(path)
    return Drawing(path)


OPS = [
    {'id': 'O1', 'pattern': 'receive-hold', 'verdict': 'own-node', 'partOf': None, 'page': 0},
    {'id': 'O2', 'pattern': 'transfer', 'verdict': 'part-of-another', 'partOf': 'O1', 'page': 0},
]


def node(node_id, ops, tags, regions):
    return {'id': node_id, 'page': 0, 'name': 'x', 'designIntent': 'x', 'operationIds': ops, 'equipmentTags': tags,
            'boundaryFrom': 'a', 'boundaryTo': 'b', 'regions': regions, 'typicalOf': None, 'justification': 'x'}


def test_operations_check(drawing):
    assert check_operations(drawing, {'operations': OPS}) == []
    bad = [{**OPS[1], 'partOf': 'O9'}]
    problems = check_operations(drawing, {'operations': bad})
    assert any('partOf' in p for p in problems) and any('no operation is a node' in p for p in problems)


def test_nodes_check_finds_tags_outside_rectangles_and_missing_operations(drawing):
    left = {'x': 0.05, 'y': 0.1, 'width': 0.2, 'height': 0.2}
    assert check_nodes(drawing, OPS, {'nodes': [node('N1', ['O1', 'O2'], ['TK-101', 'P-201A', 'NOT-ON-SHEET'], [left, {'x': 0.75, 'y': 0.7, 'width': 0.15, 'height': 0.15}])]}) == []
    problems = check_nodes(drawing, OPS, {'nodes': [node('N1', ['O2'], ['P 201A'], [left])]})
    assert any('P 201A is at' in p for p in problems)
    assert any('O1 is a node of its own but no node includes it' in p for p in problems)


def test_nodes_check_flags_heavy_overlap(drawing):
    r = {'x': 0.1, 'y': 0.1, 'width': 0.3, 'height': 0.3}
    problems = check_nodes(drawing, OPS, {'nodes': [node('N1', ['O1'], [], [r]), node('N2', [], [], [r])]})
    assert any('overlap heavily' in p for p in problems)


def test_document_is_viewer_shaped(drawing):
    one = node('N1', ['O1'], [], [{'x': 0.1, 'y': 0.1, 'width': 0.2, 'height': 0.2}])
    two = node('N2', ['O2'], [], [{'x': 0.5, 'y': 0.5, 'width': 0.1, 'height': 0.1}, {'x': 0.7, 'y': 0.2, 'width': 0.1, 'height': 0.1}])
    doc = node_document('d.pdf', drawing, OPS, {'nodes': [one, two], 'outOfScope': []}, [])
    n1, n2 = doc['pages'][0]['nodes']
    assert n1['label'] == 'N1 x' and n1['routes'] == []  # one rectangle: the viewer shades its bbox
    assert len(n2['routes']) == 2 and n2['routes'][0]['flow'] is False
    assert n2['bbox'] == pytest.approx({'x': 0.5, 'y': 0.2, 'width': 0.3, 'height': 0.4})
