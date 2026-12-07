from hazop_agent.harness.check_entities import check

TEXTS = [
    {'id': 'p0-t1', 'str': 'LT-025', 'bbox': {'x': 0.5, 'y': 0.5, 'width': 0.01, 'height': 0.005}},
    {'id': 'p0-t2', 'str': '4"-OWS-011-A25A', 'bbox': {'x': 0.3, 'y': 0.3, 'width': 0.04, 'height': 0.005}},
]
BOX = {'x': 0.1, 'y': 0.1, 'width': 0.01, 'height': 0.01}


def entity(**over):
    base = {'id': 'e1', 'category': 'valve', 'tag': None, 'type': 'gate valve', 'description': '', 'attributes': [],
            'textAnchorIds': [], 'symbolBbox': BOX, 'routes': [], 'connectsTo': [], 'confidence': 0.9}
    return {**base, **over}


def test_errors_and_warnings_follow_step1s_tag_rules():
    line = entity(id='e2', category='line', tag='4"-OWS-011-A25A', textAnchorIds=['p0-t2'], routes=[], connectsTo=['e1'])
    # Step 1's normalize_tag keeps the inch mark, so this tag reference will not resolve there.
    valve = entity(connectsTo=['4-OWS-011-A25A'])
    summary, errors, warnings = check({'drawingMeta': {}, 'entities': [valve, line]}, TEXTS)

    assert errors == ['e2 4"-OWS-011-A25A: line needs a route of at least two distinct points along the pipe']
    assert any("connectsTo '4-OWS-011-A25A' matches no entity id or tag" in w for w in warnings)
    assert any("tag-like text p0-t1 'LT-025'" in w for w in warnings)
    assert summary.startswith('2 entities, 1 text items anchored, 1 tag-like texts unanchored')


def test_a_tag_reference_step1_can_resolve_passes():
    line = entity(id='e2', category='line', tag='4"-OWS-011-A25A', textAnchorIds=['p0-t2'],
                  routes=[[{'x': 0.1, 'y': 0.3}, {'x': 0.3, 'y': 0.3}]], connectsTo=['e1'])
    valve = entity(connectsTo=['4" OWS 011 A25A'])  # spacing and case differ, inch mark kept: step 1 resolves it
    _, errors, warnings = check({'drawingMeta': {}, 'entities': [valve, line]}, TEXTS)
    assert errors == [] and not any('connectsTo' in w for w in warnings)
