from hazop_agent.harness.assemble import assemble_document, assemble_page

GEOMETRY = {'pageIndex': 0, 'width': 2384.0, 'height': 1684.0, 'rotation': 0}
TEXTS = [
    {'id': 'p0-t1', 'page': 0, 'str': 'P-14A', 'bbox': {'x': 0.5, 'y': 0.7, 'width': 0.02, 'height': 0.01}},
    {'id': 'p0-t2', 'page': 0, 'str': '3"-SLP-003-A21A', 'bbox': {'x': 0.3, 'y': 0.67, 'width': 0.04, 'height': 0.006}},
]


def entity(**over):
    base = {'id': 'e1', 'category': 'equipment', 'tag': 'P-14A', 'type': 'centrifugal pump', 'description': '',
            'attributes': [], 'textAnchorIds': [], 'symbolBbox': {'x': 0.45, 'y': 0.65, 'width': 0.04, 'height': 0.05},
            'routes': [], 'connectsTo': [], 'confidence': 0.9}
    return {**base, **over}


def test_positions_come_from_the_text_layer_and_agent_ids_become_entity_ids():
    out = {'drawingMeta': {'overallDescription': 'x'}, 'notes': 'n', 'entities': [
        entity(textAnchorIds=['p0-t1', 'p0-t99'], connectsTo=['e2']),
        entity(id='e2', category='line', tag='3"-SLP-003-A21A', textAnchorIds=['p0-t2'], symbolBbox=None,
               routes=[[{'x': 0.2, 'y': 0.68}, {'x': 0.45, 'y': 0.68}], [{'x': 'bad'}]], connectsTo=['P-14A'], confidence=0.3),
    ]}
    page = assemble_page(out, GEOMETRY, TEXTS, [], {'variant': 'B'})
    pump, line = page['entities']

    assert pump['tagBbox'] == TEXTS[0]['bbox'] and pump['anchored']
    assert pump['textAnchorIds'] == ['p0-t1'] and pump['flags']['invalidAnchors'] == ['p0-t99']
    assert page['diagnostics']['invalidAnchors'] == 1 and page['diagnostics']['source'] == 'harness'
    # connectsTo by the agent's own id and by tag both resolve to our ids
    assert pump['connectsTo'] == [line['id']] and pump['resolvedConnections'] == [line['id']]
    assert line['resolvedConnections'] == [pump['id']]
    # a malformed route is dropped; the line's box comes from its route and tag
    assert line['routes'] == [[{'x': 0.2, 'y': 0.68}, {'x': 0.45, 'y': 0.68}]]
    assert line['bbox']['x'] == 0.2 and line['flags']['lowConfidence']


def test_an_item_with_no_box_and_no_anchor_still_assembles():
    page = assemble_page({'entities': [entity(tag=None, symbolBbox='nope')]}, GEOMETRY, TEXTS, [], {})
    e = page['entities'][0]
    assert e['bbox'] == {'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0} and not e['anchored']
    doc = assemble_document(page, 'drawing.pdf')
    assert doc['step'] == 'step1-extract' and doc['totals']['entities'] == 1 and doc['pages'][0]['textItems'] == TEXTS
