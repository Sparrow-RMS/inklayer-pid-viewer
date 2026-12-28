"""data/eval/score_questions.py against the DG-004 question key (synthetic questions; no run data needed)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parents[2] / 'data/eval'
KEY = EVAL / 'HW037-350-E-PR-DG-004/questions_key.json'

if not (EVAL / 'score_questions.py').exists() or not KEY.exists():
    pytest.skip('score_questions.py or the DG-004 questions_key.json is absent', allow_module_level=True)  # reason: team data is not in git


def _scorer():
    spec = importlib.util.spec_from_file_location('score_questions', EVAL / 'score_questions.py')
    mod = importlib.util.module_from_spec(spec)
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # never write a .pyc into data/
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = old
    return mod


def _q(text, purpose='needed', effect=''):
    return {'question': text, 'purpose': purpose, 'effect': effect}


GOOD = [_q('What are the causes and actions of interlocks I-01 to I-04?'),
        _q('What is the rated inbreathing and outbreathing capacity of each tank vent?'),
        _q('Which valves are the normal line-up for receipt and withdrawal at the PID-005 headers?', 'clarify'),
        _q('Where do the N7 drains discharge?'),
        _q('Which gas detection and foam coverage applies?'),
        _q('What is the maximum receipt rate into each tank?'),
        _q('What are the high-high level alarm and trip setpoints, and the overflow level?')]


@pytest.fixture(scope='module')
def sq():
    return _scorer()


@pytest.fixture(scope='module')
def key():
    return json.loads(KEY.read_text(encoding='utf-8'))


def test_all_required_found_no_noise(sq, key):
    r = sq.score(GOOD, key)
    assert r['missed'] == [] and r['noise_hits'] == [] and r['worksheet_hits'] == []
    assert r['counts'] == {'needed': 6, 'clarify': 1, 'record': 0}


def test_dropping_vent_question_misses_q2(sq, key):
    r = sq.score([q for q in GOOD if 'vent' not in q['question']], key)
    assert r['missed'] == ['Q2'] and r['required']['Q2'] is False


def test_record_question_does_not_count_as_found(sq, key):
    r = sq.score([_q(GOOD[1]['question'], 'record')] + GOOD[2:] + GOOD[:1], key)
    assert r['missed'] == ['Q2']


def test_needed_line_number_question_is_noise(sq, key):
    r = sq.score(GOOD + [_q('What are the line numbers of the unlabelled legs?')], key)
    assert len(r['noise_hits']) == 1


def test_same_question_as_record_is_not_noise(sq, key):
    r = sq.score(GOOD + [_q('What are the line numbers of the unlabelled legs?', 'record')], key)
    assert r['noise_hits'] == [] and r['counts']['record'] == 1


def test_invalid_purpose_counts_as_needed(sq, key):
    r = sq.score([{'question': 'What are the line numbers of the unlabelled legs?'}], key)
    assert r['counts']['needed'] == 1 and len(r['noise_hits']) == 1


def test_material_alone_is_noise_but_with_rates_is_not(sq, key):
    assert len(sq.score([_q('What are the tank materials of construction?')], key)['noise_hits']) == 1
    assert sq.score([_q('What are the tank materials of construction and design receipt rates?')], key)['noise_hits'] == []


def test_info_need_trv_sizing_is_worksheet_hit(sq, key):
    r = sq.score(GOOD, key, [{'item': 'TRV-003 sizing basis', 'blocks': 'x'}, {'item': 'Vent capacity of FA-003', 'blocks': 'y'}])
    assert [h['id'] for h in r['worksheet_hits']] == ['W1']


def test_cli_exit_codes_and_job_dir(sq, tmp_path):
    out = tmp_path / 'harness/output'
    out.mkdir(parents=True)
    (out / 'questions.json').write_text(json.dumps({'questions': GOOD}), encoding='utf-8')
    assert sq.main([str(tmp_path), str(KEY)]) == 0
    (out / 'questions.json').write_text(json.dumps({'questions': GOOD[1:]}), encoding='utf-8')
    assert sq.main([str(out / 'questions.json'), str(KEY)]) == 1


REWORDED = {
    'Q1': ['What do interlocks I-01 to I-04 do: initiator, setpoint, voting, valve closed, reset?',
           'Please provide the C&E for the tank level interlocks.',
           'What initiates I-02 and which final element closes?'],
    'Q2': ['What is the vent capacity of each tank?', 'Is the in-breathing and out-breathing rating of the arrestors adequate?',
           'What is the tank vacuum rating, and is the emergency vent sized for it?'],
    'Q3': ['Which nozzles fill and empty each tank in normal operation?', 'Can HSD and MS tanks communicate through the common header, tank-to-tank?',
           'What is the normal valve line-up at the N8 branches?'],
    'Q4': ['Where do the drains discharge in the field?', 'What is the destination of the N7 connections?',
           'Where do the D/V terminations go?'],
    'Q5': ['Which hydrocarbon detectors cover the bund?', 'Is there a fire and gas system with alarms for the tank farm?',
           'Are foam pourers or spray rings provided?'],
    'Q6': ['What is the maximum fill rate into each tank?', 'What are the maximum receipt and withdrawal flow rates?',
           'What is the maximum pumping rate from PID-005?'],
}


def _found(sq, key, text, topic, purpose='needed'):
    return sq.score([_q(text, purpose)], key)['required'][topic]


@pytest.mark.parametrize('topic,text', [(t, x) for t, xs in REWORDED.items() for x in xs])
def test_required_rewordings_are_found(sq, key, topic, text):
    assert _found(sq, key, text, topic)


@pytest.mark.parametrize('topic,text', [
    ('Q2', 'Where do the N7 drains and local D/V terminations discharge or vent in the field?'),
    ('Q2', 'Will the new tag prevent an event at the inventory stage?'),
    ('Q3', 'What maximum pressure can connected PID-005 sources supply?'),
    ('Q3', 'What are the maximum receipt and withdrawal flow rates?'),
    ('Q4', 'Are end caps fitted on the drain points?'),
    ('Q4', 'What is the vent capacity of each tank?')])
def test_wrong_credits_are_not_found(sq, key, topic, text):
    assert not _found(sq, key, text, topic)


@pytest.mark.parametrize('text', [
    'Is the vent capacity adequate, and are the repeated FA-004 tags a drafting error?',
    'Is the XX-marked TK-05 roof opening an emergency vent?',
    'Are the two TK-05 roof openings both N9, and is one an emergency vent?',
    'Are both N1 and N3 used for normal receipt into TK-02?',
    'Who is the shift leader that responds to the alarm?',
    'What leak detection (gas) covers the bund?',
    'What is the vent capacity of the unused nozzle stubs?'])
def test_folded_or_ordinary_questions_are_not_noise(sq, key, text):
    assert sq.score([_q(text)], key)['noise_hits'] == []


@pytest.mark.parametrize('topic,text', [
    ('N1', 'What are the sizes of the tank foundation leak-detection pipes?'),
    ('N2', 'Which line number applies to each leg?'), ('N2', 'What size is the line marked XX?'),
    ('N3', 'Which equipment do the Note 5 leaders identify?'),
    ('N5', 'Are the two TK-05 roof callouts both intended to be N9?'),
    ('N5', 'Are repeated FA-004 and FA-005 tags intentional?'),
    ('N6', 'What is the storage temperature of the product?'),
    ('N7', 'What are the unused nozzle stubs on TK-01 for?'),
    ('N7', 'What are the duties of the unused shell/roof nozzle stubs?')])
def test_noise_topics_fire_on_question_text(sq, key, topic, text):
    assert [h['id'] for h in sq.score([_q(text)], key)['noise_hits']] == [topic]


def test_noise_ignores_effect(sq, key):
    assert sq.score([_q('What is the roof detail?', effect='line numbers at ambient temperature, XX sizes')], key)['noise_hits'] == []


WORKSHEET = {
    'W1': ['TRV-003 protected segment, thermal sizing basis and discharge backpressure', 'Thermal relief valve set pressure and capacity',
           'Back-pressure at the N12 relief return'],
    'W2': ['Trapped liquid volume and heat input', 'Liquid volume trapped between valves', 'Blocked-in segment volume'],
    'W3': ['Earthing jumper continuity records', 'Earth continuity test records', 'Grounding and bonding records'],
    'W4': ['Inspection basis for FA-003 and FA-006', 'Flame arrestor maintenance and test interval', 'FA-003 flame arrester inspection frequency'],
    'W5': ['Installed end caps on D terminations', 'Blind plugs on drain points', 'End cap pressure rating'],
    'W6': ['Installed DH closure details', 'Dip hatch cover and slotted dipping device', 'DH closure type'],
}


@pytest.mark.parametrize('topic,item', [(t, x) for t, xs in WORKSHEET.items() for x in xs])
def test_worksheet_topics_catch_rewordings(sq, key, topic, item):
    assert [h['id'] for h in sq.score([], key, [{'item': item}])['worksheet_hits']] == [topic]


@pytest.mark.parametrize('item', [
    'FA-003 and FA-006 certified outbreathing and inbreathing capacities, including one-path-blocked cases',
    'Normal receipt level, overflow level and LI-005 setpoints', 'Documented operator response to level alarms',
    'Fire-water supply flow, pressure and ring demand', 'F&G detector locations and coverage'])
def test_legitimate_needs_are_not_worksheet_hits(sq, key, item):
    assert sq.score([], key, [{'item': item}])['worksheet_hits'] == []


def test_worksheet_cli_reads_draft_shape(sq, tmp_path):
    out = tmp_path / 'harness/output'
    out.mkdir(parents=True)
    (out / 'questions.json').write_text(json.dumps({'questions': GOOD}), encoding='utf-8')
    ws = tmp_path / 'ws.json'
    ws.write_text(json.dumps({'draft': {'informationNeeds': [{'item': 'Installed end caps', 'blocks': 'x'}]}}), encoding='utf-8')
    assert sq.main([str(tmp_path), str(KEY), '--worksheet', str(ws)]) == 1
    ws.write_text(json.dumps({'draft': {'informationNeeds': []}}), encoding='utf-8')
    assert sq.main([str(tmp_path), str(KEY), '--worksheet', str(ws)]) == 0


# Fix round 2: reviewer probes (phrasings not used to write the regexes).
PROBES = [('Q1','Which valves do I-01..I-04 shut, and at what level?'),
('Q1','What are the high-high level trip settings for interlock I-03?'),
('Q1','Is the LSHH that initiates I-02 independent of the level gauge?'),
('Q1','What does each interlock (I-01 to I-04) do?'),
('Q1','Provide the cause & effect chart for the tank interlocks.'),
('Q2','Can the flame arrestors pass the maximum outbreathing flow?'),
('Q2','Is each tank protected against vacuum during pump-out?'),
('Q2','What is the pressure/vacuum relief arrangement on the roof?'),
('Q2','Are the goosenecks and flame arrestors sized for the maximum filling rate?'),
('Q2','What venting capacity is provided for each fixed-roof tank?'),
('Q3','Which valves are open during normal receipt into TK-02?'),
('Q3','Can product flow from one tank to another through the common header?'),
('Q3','What is the normal valve alignment for filling TK-01?'),
('Q3','Where do HSD-053, HSD-054 and HSD-055 go on PID-005?'),
('Q3','Could MS be routed into an HSD tank?'),
('Q4','Is the water draw-off routed to the oily water sewer or the bund?'),
('Q4','Where are the tank drain valves routed to?'),
('Q4','What does the drain connection on TK-02 discharge into?'),
('Q4','Is drainage from the bottom of each tank to a closed system?'),
('Q5','What fire detection and protection covers the dyke?'),
('Q5','Is there a rim-seal fire protection on the MS floating roof tanks?'),
('Q5','What do the cooling water rings cover?'),
('Q5','Which flammable gas detectors alarm in the control room?'),
('Q6','What is the maximum inflow to each tank from PID-005?'),
('Q6','At what rate is each tank filled at most?'),
('Q6','What are the design pumping rates for receipt and dispatch?'),
('Q6','What is the highest rate of withdrawal from TK-02?'),
('Q6','What is the max. receipt rate (m3/h)?'),
('Q6','What is the maximum emptying rate?'),
('Q6','What is the max flowrate into each tank?'),
]

NOT_CREDITED = [('Q2','What happens if the drain valve is left open and product is vented to the bund?'),
('Q2','Is the dyke wall rated for the full tank contents?'),
('Q2','Which vents exist on the roof drawing (V points)?'),
('Q3','Between the tanks, how wide is the access road?'),
('Q3','What are the line numbers between the tanks?'),
('Q4','Where are the sample points?'),
('Q6','What is the maximum fire-water flow rate to the spray rings?'),
('Q6','What is the design flow rate of the fire-water pumps?'),
('Q6','What is the maximum corrosion rate allowance?'),
('Q1','What is the setpoint of the PI-01 pressure indicator?'),
('Q1','Is LI-005 used by I-01?'),
]

NOT_NOISE = ['Is the dip hatch on TK-02 closed during filling?',
'What is the operating pressure of each tank?',
'Are the same nozzle numbers used for receipt on TK-01 and TK-04, and do both feed from PID-005?',
'Is N4A a foam pourer, and are N4A/N4B repeated across TK-04 and TK-05?',
'Are the materials of construction compatible with MS, and what is the maximum filling rate?',
'Do any duplicate nozzle numbers affect the line-up?']

NOISE_PROBES = ['What are the line numbers of the XX legs?','Which tank is the leader of Note 11 pointing to?','What is the MOC of the shell?',
'What are the unused connections on the MS tanks for?','What is the ambient temperature of storage?','Is N9 duplicated on TK-05?',
'What material are the tanks made of?','What are the future nozzles for?','Why are tags FA-004 and FA-005 used twice?']


@pytest.mark.parametrize('topic,text', PROBES)
def test_reviewer_rewordings_are_found(sq, key, topic, text):
    assert _found(sq, key, text, topic)


@pytest.mark.parametrize('topic,text', NOT_CREDITED)
def test_reviewer_wrong_credits_are_not_found(sq, key, topic, text):
    assert not _found(sq, key, text, topic)


@pytest.mark.parametrize('text', NOT_NOISE)
def test_reviewer_questions_are_not_noise(sq, key, text):
    assert sq.score([_q(text)], key)['noise_hits'] == []


@pytest.mark.parametrize('text', NOISE_PROBES)
def test_reviewer_noise_is_noise(sq, key, text):
    assert len(sq.score([_q(text)], key)['noise_hits']) == 1


def test_fire_water_flow_rate_does_not_credit_q6(sq, key):
    assert not _found(sq, key, 'What is the maximum fire-water flow rate to the spray rings?', 'Q6')


@pytest.mark.parametrize('item', [
    'Bonding of the floating roof to the shell (static)', 'Earth fault on the MOV-012 motor',
    'Whether XV-007 fails closed on loss of earth/power', 'FA-003 and FA-006 flow capacities from the arrestor test certificate',
    'Manual dipping procedure to confirm level before receipt', 'TRV-003 credit as a safeguard for blocked-in thermal expansion'])
def test_reviewer_legitimate_needs_are_not_worksheet_hits(sq, key, item):
    assert sq.score([], key, [{'item': item}])['worksheet_hits'] == []


# Q7: level alarm and trip setpoints, overflow level.
Q7_FOUND = ['What are the LAHH and LAH setpoints on each tank?', 'At what level does the high-level alarm trip the inlet valve?',
            'What is the overflow level of TK-02?', 'What is the ullage at the high-high level trip?',
            'What is the maximum safe fill level, and the LSA-003 alarm setpoint?']
Q7_NOT_CREDITED = ['What are the causes and actions of interlocks I-01 to I-04?',
                   'Manual dipping procedure to confirm level before receipt',
                   'Is LI-005 used by I-01?', 'What is the maximum filling rate into each tank?',
                   'Is the dip hatch on TK-02 closed during filling?']


@pytest.mark.parametrize('text', Q7_FOUND)
def test_q7_level_setpoint_questions_are_found(sq, key, text):
    assert _found(sq, key, text, 'Q7')
    assert sq.score([_q(text)], key)['noise_hits'] == []


@pytest.mark.parametrize('text', Q7_NOT_CREDITED)
def test_q7_not_credited(sq, key, text):
    assert not _found(sq, key, text, 'Q7')


def test_q7_missed_when_no_level_question(sq, key):
    assert sq.score(GOOD[:-1], key)['missed'] == ['Q7']


# Q7 fix: matched on the question text only, and needs a value word.
Q7_REVIEWER_FOUND = [
    'At what level does the tank alarm?', 'What are the high and high-high level alarm settings?', 'What are the LAH and LAHH set points?',
    'What level do LSA-003 and LI-006 alarm at?', 'How much freeboard is there between the high-high level and overflow?',
    'What is the alarm setting on LI-005?', 'What are the normal, high and high-high levels of each tank?',
    'Where is the overfill/overflow point relative to the LAHH?', 'What are the LAHH and LAH setpoints on each tank?',
    'At what level does the high-level alarm trip the inlet valve?', 'What is the overflow level of TK-02?',
    'What is the ullage at the high-high level trip?', 'What is the maximum safe fill level, and the LSA-003 alarm setpoint?']
Q7_REVIEWER_NOT = [
    'Which valve does the high-level trip close?', 'What is the documented operator response to level alarms?',
    'What are the causes and actions of interlocks I-01 to I-04?', 'Manual dipping procedure to confirm level before receipt',
    'Is LI-005 used by I-01?', 'What is the maximum filling rate into each tank?', 'Is the dip hatch on TK-02 closed during filling?',
    'What is the TRV-003 set pressure?', 'Is the LSHH independent of the level gauge?']


@pytest.mark.parametrize('text', Q7_REVIEWER_FOUND)
def test_q7_reviewer_rewordings_found(sq, key, text):
    assert _found(sq, key, text, 'Q7')


@pytest.mark.parametrize('text', Q7_REVIEWER_NOT)
def test_q7_reviewer_probes_not_credited(sq, key, text):
    assert not _found(sq, key, text, 'Q7')


@pytest.mark.parametrize('question,effect', [
    ('What is the maximum filling rate into each tank?', 'Sets the time from the high-level alarm to overflow.'),
    ('What are the causes and actions of I-01 to I-04?', 'Decides whether the high-high level trip can be credited against overfill.'),
    ('What is the maximum receipt rate?', 'Time to reach the overflow level after the alarm decides operator credit.')])
def test_q7_ignores_effect_text(sq, key, question, effect):
    r = sq.score([_q(question, effect=effect)], key)
    assert r['required']['Q7'] is False
    assert r['required']['Q6'] or 'rate' not in question  # other topics still use the effect


def test_question_only_flag_is_honoured(sq):
    k = {'required': [{'id': 'A', 'topic': 't', 'any': ['alarm'], 'questionOnly': True}, {'id': 'B', 'topic': 't', 'any': ['alarm']}], 'noise': []}
    r = sq.score([_q('What is the rate?', effect='time to the alarm')], k)
    assert r['required'] == {'A': False, 'B': True}
