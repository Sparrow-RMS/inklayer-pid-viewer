import copy
import json
from pathlib import Path

import pytest

from hazop_agent.review.changes import (CHANGE_TYPES, ENTITY_FIELDS, INTERLOCK_FIELDS, NODE_FIELDS,
                                        apply_change, check_change, touched)
from hazop_agent.review.prompts import FIXUP_SYSTEM

RUN = Path(__file__).resolve().parents[2] / 'data/eval/HW037-350-E-PR-DG-004/runs/B-20261130T055040Z/output'


@pytest.fixture
def outputs():
    if not RUN.exists():
        pytest.skip('saved DG-004 run absent')  # reason: constraints.md requires skipping when saved data is absent
    return {k: json.loads((RUN / f'{k}.json').read_text(encoding='utf-8'))
            for k in ('entities', 'interlocks', 'nodes')}


def ch(type_, target, value, id_='c1'):
    return {'id': id_, 'type': type_, 'itemId': 'q1', 'reason': 'r', 'evidence': 'e',
            'drawingDisagrees': False, 'target': target, 'value': value}


def ent(o, i):
    return next(e for e in o['entities']['entities'] if e['id'] == i)


def test_types():
    assert {'unresolved', 'no_change'} <= set(CHANGE_TYPES)


def test_no_change_requires_a_reason_and_cannot_modify_data():
    outcome = ch('no_change', {}, {'reason': 'Both records already match the drawing'})
    assert check_change(outcome, {}) == outcome
    assert apply_change({}, outcome) == {}
    assert check_change({**outcome, 'value': {'reason': ' '}}, {})['invalid']
    assert check_change({**outcome, 'target': {'node': 'N5'}}, {})['invalid']
    assert check_change({**outcome, 'drawingDisagrees': True}, {})['invalid']


def test_set_connection_adds_and_removes(outputs):
    c = check_change(ch('set_connection', {'entity': 'tk01-fa4'},
                        {'add': ['tk01-tank', 'tk01-tank'], 'remove': ['tk01-vent4']}), outputs)
    assert c['type'] == 'set_connection'
    out = apply_change(outputs, c)
    assert ent(out, 'tk01-fa4')['connectsTo'].count('tk01-tank') == 1
    assert 'tk01-vent4' not in ent(out, 'tk01-fa4')['connectsTo']


def test_unknown_entity_becomes_unresolved(outputs):
    c = check_change(ch('set_tag', {'entity': 'zz-1'}, {'tag': 'X'}), outputs)
    assert c['type'] == 'unresolved' and 'zz-1' in c['value']['reason']
    assert c['id'] == 'c1' and c['itemId'] == 'q1' and c['target'] == {}
    assert apply_change(outputs, c) == outputs


def test_unknown_connection_id_named(outputs):
    c = check_change(ch('set_connection', {'entity': 'tk01-fa4'}, {'add': ['nope-9'], 'remove': []}), outputs)
    assert c['type'] == 'unresolved' and 'nope-9' in c['value']['reason']


def test_move_that_empties_node_is_refused(outputs):
    ids = outputs['nodes']['nodes'][1]['entityIds']
    c = check_change(ch('move_to_node', {'entities': list(ids)}, {'node': 'N1'}), outputs)
    assert c['type'] == 'unresolved' and 'empty' in c['value']['reason']


def test_move_to_node(outputs):
    c = check_change(ch('move_to_node', {'entities': ['tk01-fa4']}, {'node': 'N2'}), outputs)
    assert c['type'] == 'move_to_node'
    n = {x['localId']: x for x in apply_change(outputs, c)['nodes']['nodes']}
    assert 'tk01-fa4' in n['N2']['entityIds'] and 'tk01-fa4' not in n['N1']['entityIds']
    bad = check_change(ch('move_to_node', {'entities': ['tk01-fa4']}, {'node': 'N99'}), outputs)
    assert bad['type'] == 'unresolved'


def test_add_interlock_requires_drawn_symbol(outputs):
    c = check_change(ch('add_interlock', {'ref': 'I-01'},
                        {'kind': 'trip', 'text': 'T', 'causeTags': ['LS-1'], 'finalElementTags': ['XV-1']}), outputs)
    assert c['type'] == 'add_interlock'
    rows = apply_change(outputs, c)['interlocks']['interlocks']
    assert rows[-1]['ref'] == 'I-01' and rows[-1]['source'] == 'reviewer'
    c2 = check_change(ch('add_interlock', {'ref': 'I-99'}, {'kind': 'trip', 'text': 'T',
                                                            'causeTags': [], 'finalElementTags': []}), outputs)
    assert c2['type'] == 'unresolved'


def test_set_interlock_and_node_interlocks(outputs):
    add = check_change(ch('add_interlock', {'ref': 'I-01'},
                          {'kind': 'trip', 'text': 'T', 'causeTags': [], 'finalElementTags': []}), outputs)
    o = apply_change(outputs, add)
    dup = check_change(ch('add_interlock', {'ref': 'I-01'}, {'kind': 'k', 'text': 't',
                                                             'causeTags': [], 'finalElementTags': []}), o)
    assert dup['type'] == 'unresolved' and 'already' in dup['value']['reason']
    s = check_change(ch('set_interlock', {'ref': 'I-01'}, {'field': 'text', 'value': 'New'}), o)
    assert s['type'] == 'set_interlock'
    assert apply_change(o, s)['interlocks']['interlocks'][-1]['text'] == 'New'
    assert check_change(ch('set_interlock', {'ref': 'I-77'}, {'field': 'text', 'value': 'x'}), o)['type'] == 'unresolved'
    n = check_change(ch('set_node_interlocks', {'node': 'N1'}, {'add': ['I-01'], 'remove': []}), o)
    assert n['type'] == 'set_node_interlocks'
    assert 'I-01' in apply_change(o, n)['nodes']['nodes'][0]['interlockRefs']


def test_set_node_value_material(outputs):
    c = check_change(ch('set_node_value', {'node': 'N1'}, {'field': 'designConditions.material',
                     'value': 'CS', 'source': 'datasheet 3'}), outputs)
    assert c['type'] == 'set_node_value'
    dc = apply_change(outputs, c)['nodes']['nodes'][0]['designConditions']
    assert dc['material'] == 'CS' and 'datasheet 3' in dc['source']


def test_set_node_value_lists(outputs):
    n1 = outputs['nodes']['nodes'][0]
    b = check_change(ch('set_node_value', {'node': 'N1'}, {'field': 'boundaryFrom', 'value': 'P-9',
                     'source': 's'}), outputs)
    assert {'tag': 'P-9', 'kind': 'other', 'note': 's'} in apply_change(outputs, b)['nodes']['nodes'][0]['boundaryFrom']
    bad = check_change(ch('set_node_value', {'node': 'N1'}, {'field': 'reliefSetPressure', 'key': 'NOPE',
                       'value': '5', 'source': 's'}), outputs)
    assert bad['type'] == 'unresolved'
    t = n1['reliefDevices'][0]['tag']
    g = check_change(ch('set_node_value', {'node': 'N1'}, {'field': 'reliefSetPressure', 'key': t,
                     'value': '5.5 barg', 'source': 's'}), outputs)
    assert g['type'] == 'set_node_value'
    assert apply_change(outputs, g)['nodes']['nodes'][0]['reliefDevices'][0]['setPressure'] == '5.5 barg'


def test_flags_fields_and_tag(outputs):
    f = check_change(ch('add_flag', {'entity': 'tk01-fa4'}, {'text': 'check'}), outputs)
    assert {'key': 'reviewFlag', 'value': 'check'} in ent(apply_change(outputs, f), 'tk01-fa4')['attributes']
    nf = check_change(ch('add_flag', {'node': 'N1'}, {'text': 'check'}), outputs)
    assert apply_change(outputs, nf)['nodes']['consistencyFindings'][-1]['check'] == 'other'
    sf = check_change(ch('set_field', {'entity': 'tk01-fa4'}, {'field': 'attribute', 'key': 'k', 'value': 'v'}), outputs)
    assert {'key': 'k', 'value': 'v'} in ent(apply_change(outputs, sf), 'tk01-fa4')['attributes']
    keep = check_change(ch('set_tag', {'entity': 'tk01-fa4'}, {'tag': 'as printed'}), outputs)
    assert ent(apply_change(outputs, keep), 'tk01-fa4')['tag'] == ent(outputs, 'tk01-fa4')['tag']
    st = check_change(ch('set_tag', {'entity': 'tk01-fa4'}, {'tag': 'FA-4X'}), outputs)
    assert ent(apply_change(outputs, st), 'tk01-fa4')['tag'] == 'FA-4X'


def test_touched():
    c = ch('set_connection', {'entity': 'a'}, {'add': ['b'], 'remove': ['c']})
    assert touched(c) == {'a', 'b', 'c'}
    assert touched(ch('move_to_node', {'entities': ['a']}, {'node': 'N1'})) == {'a', 'N1'}


def test_apply_is_pure(outputs):
    before = copy.deepcopy(outputs)
    apply_change(outputs, check_change(ch('set_connection', {'entity': 'tk01-fa4'},
                                          {'add': ['tk01-tank'], 'remove': ['tk01-vent4']}), outputs))
    assert outputs == before


@pytest.mark.parametrize('change', [
    {'id': 'c', 'type': 'set_tag', 'value': {'tag': 'X'}},
    {'id': 'c', 'type': 'set_tag', 'target': 'tk01-fa4', 'value': {'tag': 'X'}},
    {'id': 'c', 'type': 'set_tag', 'target': {'entity': 'tk01-fa4'}, 'value': ['X']},
    {'id': 'c', 'type': 'bogus', 'target': {}, 'value': {}},
    {'id': 'c', 'type': 'set_field', 'target': {'entity': 'tk01-fa4'}, 'value': {'field': 'nope', 'value': 'x'}},
    {'id': 'c', 'type': 'set_interlock', 'target': {'ref': 'I-01'}, 'value': {'field': 'text'}},
    {'id': 'c', 'type': 'set_interlock', 'target': {'ref': 'I-01'}, 'value': {'field': 'causeTags', 'value': 'LS-1'}},
    {'id': 'c', 'type': 'set_interlock', 'target': {'ref': 5}, 'value': {'field': 'text', 'value': 'x'}},
    {'id': 'c', 'type': 'add_interlock', 'target': {'ref': 5}, 'value': {}},
    'not a dict',
    None,
])
def test_malformed_changes_degrade_to_unresolved(outputs, change):
    c = check_change(change, outputs)
    assert c['type'] == 'unresolved' and c['value']['reason']
    assert apply_change(outputs, c) == outputs
    touched(c)
    touched(change if isinstance(change, dict) else {})


def test_set_interlock_bad_value_on_existing_row(outputs):
    add = check_change(ch('add_interlock', {'ref': 'I-01'},
                          {'kind': 'trip', 'text': 'T', 'causeTags': [], 'finalElementTags': []}), outputs)
    o = apply_change(outputs, add)
    for val in (None, 'LS-1'):
        c = check_change(ch('set_interlock', {'ref': 'I-01'}, {'field': 'causeTags', 'value': val}), o)
        assert c['type'] == 'unresolved'
    ok = check_change(ch('set_interlock', {'ref': 'I-01'}, {'field': 'causeTags', 'value': ['LS-1']}), o)
    assert apply_change(o, ok)['interlocks']['interlocks'][-1]['causeTags'] == ['LS-1']


SMALL = {'entities': {'entities': [{'id': 'e1', 'tag': 'X-1', 'connectsTo': []}]}, 'interlocks': {'interlocks': []}, 'nodes': {'nodes': []}}


def test_invalid_marker_only_on_validation_failures():
    bad = check_change(ch('set_tag', {'entity': 'nope'}, {'tag': 'A-1'}), SMALL)
    assert bad['type'] == 'unresolved' and bad['invalid'] is True and 'nope' in bad['value']['reason']
    assert check_change('not a dict', SMALL)['invalid'] is True
    assert 'invalid' not in check_change(ch('set_tag', {'entity': 'e1'}, {'tag': 'A-1'}), SMALL)
    assert 'invalid' not in check_change(ch('unresolved', {}, {'reason': 'x', 'needed': 'y'}), SMALL)  # the model's own unresolved


def test_prompt_lists_every_allowed_field():
    for f in (*ENTITY_FIELDS, *NODE_FIELDS, *INTERLOCK_FIELDS):
        assert f in FIXUP_SYSTEM


@pytest.mark.parametrize('type_, target, field', [
    ('set_field', {'entity': 'e1'}, 'attributes'),
    ('set_node_value', {'node': 'N1'}, 'levelSetponts'),
    ('set_interlock', {'ref': 'I-1'}, 'overflowLevel'),
])
def test_unknown_field_reason(type_, target, field):
    o = {'entities': {'entities': [{'id': 'e1', 'category': 'interlock_ref', 'tag': 'I-1'}]},
         'interlocks': {'interlocks': [{'ref': 'I-1'}]},
         'nodes': {'nodes': [{'localId': 'N1', 'entityIds': ['e1']}]}}
    c = check_change(ch(type_, target, {'field': field, 'value': 'x', 'source': 's'}), o)
    assert c['type'] == 'unresolved' and c['value']['reason'] == f'unknown field {field} for {type_}'


SETPOINT = {'point': 'LAHH', 'value': '16.40', 'unit': 'm above tank floor',
            'source': 'test level schedule rev T1', 'mode': 'HSD receipt'}


@pytest.fixture
def setpoint_outputs():
    return {**SMALL, 'nodes': {'nodes': [{'localId': 'N1'}, {'localId': 'N2'}]}}


def setpoint_change(entries):
    return ch('set_node_value', {'node': 'N1'}, {'field': 'levelSetpoints', 'value': entries})


@pytest.mark.parametrize('entries', [
    [], '16.40', [SETPOINT, None], [SETPOINT, {**SETPOINT, 'value': '16.5'}],
    [SETPOINT, {**SETPOINT, 'point': ' lahh ', 'mode': ' hsd\tRECEIPT ', 'value': '16.5'}],
    *[[{**SETPOINT, k: ' '}] for k in ('point', 'value', 'unit', 'source')],
    *[[{k: v for k, v in SETPOINT.items() if k != missing}] for missing in SETPOINT],
    [{**SETPOINT, 'value': 16.4}], [{**SETPOINT, 'mode': None}],
])
def test_level_setpoints_reject_the_entire_invalid_card(setpoint_outputs, entries):
    checked = check_change(setpoint_change(entries), setpoint_outputs)
    assert checked['type'] == 'unresolved' and checked['invalid']
    assert apply_change(setpoint_outputs, checked) == setpoint_outputs


def test_level_setpoints_replace_matching_points_and_modes_and_append_new_ones(setpoint_outputs):
    other_mode = {**SETPOINT, 'value': '15.8', 'mode': 'transfer'}
    overflow = {**SETPOINT, 'point': 'overflow', 'value': '17.6', 'mode': ''}
    first = check_change(setpoint_change([SETPOINT, other_mode, overflow]), setpoint_outputs)
    assert first['type'] == 'set_node_value'
    base = apply_change(setpoint_outputs, first)

    correction = {**SETPOINT, 'point': ' lahh ', 'mode': ' hsd\tRECEIPT ',
                  'value': '16.50', 'source': 'test level schedule rev T2'}
    overflow_correction = {**overflow, 'point': 'OVERFLOW', 'mode': '  ', 'value': '17.7'}
    low = {**SETPOINT, 'point': 'LAL', 'value': '1.20'}
    update = check_change(setpoint_change([correction, overflow_correction, low]), base)
    assert update['type'] == 'set_node_value'
    changed, untouched = apply_change(base, update)['nodes']['nodes']
    assert changed['levelSetpoints'] == [correction, other_mode, overflow_correction, low]
    assert untouched == {'localId': 'N2'}
    assert base['nodes']['nodes'][0]['levelSetpoints'] == [SETPOINT, other_mode, overflow]
