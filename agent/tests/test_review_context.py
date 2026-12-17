import json

from hazop_agent.review import fixup


def test_distant_tagged_equipment_is_available_as_a_link_target(monkeypatch):
    entities = [
        {'id': 'tk02-e75', 'category': 'fitting', 'type': 'nozzle', 'connectsTo': ['tk02-e1']},
        {'id': 'tk02-e1', 'category': 'equipment', 'tag': '350-TK-02', 'type': 'tank'},
        {'id': 'tk03-e1', 'category': 'equipment', 'tag': '350-TK-03', 'type': 'tank',
         'attributes': {'detail': 'not needed to identify a link target'}},
        {'id': 'untagged-tank', 'category': 'equipment', 'type': 'tank'},
        {'id': 'valve', 'category': 'valve', 'tag': 'XV-001', 'type': 'valve'},
    ]
    outputs = {'entities': {'entities': entities}, 'nodes': {'nodes': [
        {'localId': 'N2', 'name': 'Current node', 'entityIds': ['tk02-e75', 'tk02-e1']},
        {'localId': 'N3', 'name': 'Distant node', 'entityIds': ['tk03-e1']},
    ]}, 'interlocks': {'interlocks': []}}
    step1 = {'pages': [{'entities': [{'id': 'p0-nozzle', 'agentId': 'tk02-e75'}]}]}
    monkeypatch.setattr(fixup, 'effective_outputs', lambda _: outputs)
    monkeypatch.setattr(fixup.jobs, 'read_effective', lambda _, step: step1 if step == 'step1' else {})
    item = {'id': 'test-comment', 'kind': 'comment', 'text': 'Test only: connect this draw-off.',
            'answer': '', 'entityIds': ['p0-nozzle'], 'nodeIds': []}

    sections = dict(text.split(':\n', 1) for text in fixup._texts('test-job', [item]))

    targets = json.loads(sections.pop('Tagged equipment elsewhere on the sheet (link targets only)'))
    assert targets == [{'id': 'tk03-e1', 'tag': '350-TK-03', 'type': 'tank'}]
    assert '350-TK-03' not in ''.join(sections.values())
    assert '350-TK-02' in sections['Entities (pinned and neighbours)']
    assert 'Other explicitly named nodes (move destinations only)' not in sections
    item['text'] = 'Move this draw-off to node N3.'
    sections = dict(text.split(':\n', 1) for text in fixup._texts('test-job', [item]))
    assert json.loads(sections['Other explicitly named nodes (move destinations only)']) == [
        {'id': 'N3', 'name': 'Distant node'},
    ]


def test_confirmed_scope_restricts_setpoint_edits_to_its_node_source_and_mode():
    scope = {'entities': [], 'nodes': ['N2'], 'interlocks': [], 'source': 'schedule T1', 'mode': 'receipt'}
    entry = {'point': 'LAHH', 'value': '16.4', 'unit': 'm', 'source': 'schedule T1', 'mode': 'receipt'}
    change = {'type': 'set_node_value', 'target': {'node': 'N2'},
              'value': {'field': 'levelSetpoints', 'value': [entry]}}
    assert fixup._within_scope(change, scope)
    assert not fixup._within_scope({**change, 'target': {'node': 'N1'}}, scope)
    for altered in ({'source': 'schedule T2'}, {'mode': 'transfer'}):
        assert not fixup._within_scope({**change, 'value': {**change['value'], 'value': [{**entry, **altered}]}}, scope)


def test_confirmed_scope_checks_actual_move_destination_and_connection_endpoints():
    scope = {'entities': ['nozzle', 'tank'], 'nodes': ['N2'], 'interlocks': [], 'source': 'T1', 'mode': 'receipt'}
    assert not fixup._within_scope({'type': 'move_to_node', 'target': {'entities': ['nozzle'], 'node': 'N2'},
                                     'value': {'node': 'N3'}}, scope)
    assert not fixup._within_scope({'type': 'set_connection', 'target': {'entity': 'nozzle'},
                                     'value': {'add': ['tank'], 'remove': ['uncovered-valve']}}, scope)
