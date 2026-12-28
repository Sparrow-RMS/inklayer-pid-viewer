import json

import pymupdf

from hazop_agent.harness import check_nodes
from hazop_agent.pipeline.pdf import extract_text_items


def node(**over):
    base = {'localId': 'N1', 'name': 'Slop pumps', 'processIds': [], 'entityIds': ['pumps-e1', 'pumps-e2'],
            'boundaryFrom': [{'tag': 'TK-06', 'kind': 'nozzle', 'note': 'N2'}], 'boundaryTo': [{'tag': 'Tanker', 'kind': 'connector', 'note': ''}],
            'equipmentTags': ['P-14A'], 'designIntent': 'To transfer slop', 'designConditions': {'pressure': '', 'temperature': '', 'material': '', 'source': ''},
            'controlLoops': [], 'interlockRefs': ['I-11'], 'reliefDevices': [], 'parameters': [], 'vacuumProtection': None, 'keyDeviations': [],
            'operatingModes': [], 'utilitiesAsSafeguards': [], 'typicalOf': None, 'differencesFromTypical': [], 'revisedScope': False,
            'justification': [{'rule': 'R2', 'reason': 'owns its suction'}], 'unverified': []}
    return {**base, **over}


def entity(eid, category, tag, x):
    return {'id': eid, 'category': category, 'tag': tag, 'type': '', 'description': '', 'attributes': [], 'textAnchorIds': [],
            'symbolBbox': {'x': x, 'y': 0.5, 'width': 0.02, 'height': 0.02},
            'routes': [[{'x': x, 'y': 0.5}, {'x': x + 0.1, 'y': 0.5}]] if category == 'line' else [],
            'connectsTo': [], 'confidence': 0.9}


def make_run(tmp_path, nodes):
    for sub in ('input', 'output'):
        (tmp_path / sub).mkdir()
    pdf = pymupdf.open()
    pdf.new_page(width=842, height=595).insert_text((400, 300), 'P-14A')
    pdf.save(tmp_path / 'input' / 'drawing.pdf')
    (tmp_path / 'input' / 'text_items.json').write_text(json.dumps(extract_text_items(pymupdf.open(tmp_path / 'input' / 'drawing.pdf')[0], 0)))
    entities = [entity('pumps-e1', 'equipment', 'P-14A', 0.4), entity('pumps-e2', 'line', '3"-SLP-005-A21A', 0.5)]
    (tmp_path / 'output' / 'entities.json').write_text(json.dumps({'entities': entities}))
    rows = [{'ref': ref, 'mode': None, 'kind': 'trip', 'text': '', 'causeTags': [], 'finalElementTags': ['P-14A'], 'requiredStates': [],
             'markedRevised': False, 'unverified': False, 'unverifiedReason': ''} for ref in ('I-11', 'I-12')]
    (tmp_path / 'output' / 'interlocks.json').write_text(json.dumps({'tablePresent': False, 'interlocks': rows}))
    (tmp_path / 'output' / 'nodes.json').write_text(json.dumps(nodes))


def test_nodes_are_assembled_in_pipeline_ids_and_checked_by_the_step7_rules(tmp_path):
    make_run(tmp_path, {'nodes': [node()]})
    doc, step1, network_doc = check_nodes.load_step1(tmp_path, 'drawing.pdf', {})
    built = check_nodes.build_nodes(tmp_path, doc, step1, network_doc)
    ours = {e['agentId']: e['id'] for e in step1['pages'][0]['entities']}

    page = built['step3']['pages'][0]
    assert page['nodes'][0]['entityIds'] == [ours['pumps-e1'], ours['pumps-e2']]
    assert page['nodes'][0]['primaryEquipmentIds'] == [ours['pumps-e1']]
    assert built['sheet']['totals']['interlocks'] == 2 and built['problems'] == []
    # I-12 is in the table but in no node: V2, an error
    v2 = [f for f in page['validation']['findings'] if f['check'] == 'V2-unassigned']
    assert v2 and v2[0]['severity'] == 'error' and 'I-12' in v2[0]['detail']

    text, errors = check_nodes.report(step1, built)
    assert errors >= 1 and 'V2-unassigned' in text
    assert check_nodes.main([str(tmp_path)]) == 1


def test_unknown_entity_ids_and_missing_fields_are_reported_not_guessed(tmp_path):
    make_run(tmp_path, {'nodes': [node(entityIds=['pumps-e1', 'nope-e9'])]})
    doc, step1, network_doc = check_nodes.load_step1(tmp_path, 'drawing.pdf', {})
    text, _ = check_nodes.report(step1, check_nodes.build_nodes(tmp_path, doc, step1, network_doc))
    assert 'ERROR entity ids that match none of your entities: nope-e9' in text
    # the agent is shown its own ids, never the step 1 ids it has not seen
    assert 'p0-h' not in text

    broken = node()
    del broken['justification']
    (tmp_path / 'output' / 'nodes.json').write_text(json.dumps({'nodes': [broken]}))
    built = check_nodes.build_nodes(tmp_path, doc, step1, network_doc)
    assert built['step3'] is None and "missing fields ['justification']" in built['problems'][0]
