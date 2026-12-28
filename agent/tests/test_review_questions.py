import json
import re
import shutil
from pathlib import Path

import pytest

from hazop_agent.pipeline import jobs
from hazop_agent.review.ids import IdMap
from hazop_agent.review.questions import derive_questions, load_harness_questions, open_questions

RUN = Path(__file__).resolve().parents[2] / 'data/eval/HW037-350-E-PR-DG-004/runs/B-20261130T055040Z'


@pytest.fixture
def dg004_run(tmp_path):
    if not RUN.exists():
        pytest.skip('DG-004 run not present')  # reason: saved run lives in untracked data/, skip when absent per project constraints
    dest = tmp_path / 'run'
    dest.mkdir()
    for f in ('step1.json', 'sheet.json', 'step3.json'):
        shutil.copy(RUN / f, dest / f)
    (dest / 'output').mkdir()
    shutil.copy(RUN / 'output/interlocks.json', dest / 'output/interlocks.json')
    return dest


def _load(run, name):
    return json.loads((run / name).read_text(encoding='utf-8'))


@pytest.fixture
def parts(dg004_run):
    return (_load(dg004_run, 'step1.json'), _load(dg004_run, 'sheet.json'), _load(dg004_run, 'step3.json'),
            _load(dg004_run, 'output/interlocks.json'))


def _ids(parts):
    return IdMap.from_step1(parts[0], parts[2])


def test_derived_data_purpose_follows_the_named_test(parts):
    step3 = {'pages': [{'nodes': [_node('n1', ['Vent capacity: not shown (safeguard)', 'Shell material: not printed']),
                                  _node('n2', ['Fill rate: not shown (Severity, credibility)'])]}]}
    by_key = {q['question'].split(': ')[1].split('.')[0]: q for q in derive_questions({'pages': []}, {}, step3, {}) if q['kind'] == 'data'}
    assert (by_key['Vent capacity'].get('purpose'), by_key['Vent capacity']['effect']) == ('needed', 'safeguard')
    assert (by_key['Fill rate']['purpose'], by_key['Fill rate']['effect']) == ('needed', 'credibility, severity')
    assert (by_key['Shell material']['purpose'], by_key['Shell material']['effect']) == ('clarify', '')
    # the real job's plain data questions stay clarify, and the interlock question names its effect
    qs = derive_questions(*parts)
    assert all(q['purpose'] == 'clarify' for q in qs if q['kind'] == 'data' and 'Shell material of construction' in q['question'])
    assert [q['effect'] for q in qs if q['kind'] == 'interlock'] == ['safeguard credit']


RAW = {'questions': [{'id': 'Q1', 'kind': 'identity', 'question': 'q', 'whyItMatters': 'w', 'assumedMeanwhile': 'a',
                      'entityIds': ['tk01-fa4'], 'nodeIds': ['N1'], 'interlockRefs': []}]}


def test_question_choices_default_and_filter():
    base = {'kind': 'data', 'question': 'Can the vent pass the maximum flow?'}
    raw = {'questions': [
        base,
        {**base, 'choices': ['  Capacity verified  ', 'capacity verified', 'Capacity too low', 'Other', "I don’t know", None]},
        {**base, 'choices': ['Capacity verified']},
        {**base, 'choices': ['A', 'B', 'C', 'D', 'E']},
        {**base, 'kind': 'identity', 'choices': ['From equipment list', 'From vendor drawing']},
    ]}
    assert [q['choices'] for q in load_harness_questions(raw, IdMap())] == [
        [], ['Capacity verified', 'Capacity too low'], [], ['A', 'B', 'C', 'D'], ['One item', 'Different items'],
    ]


def test_derived_interlock_without_action(parts):
    qs = [q for q in derive_questions(*parts) if q['kind'] == 'interlock']
    assert len(qs) == 1  # one question for every undefined interlock: the same C&E answers them all
    assert qs[0]['interlockRefs'] == ['I-01', 'I-02', 'I-03', 'I-04']
    assert {'p0-h200', 'p0-h322', 'p0-h482', 'p0-h595', 'p0-h79'} <= set(qs[0]['entityIds'])


def test_derived_duplicate_tags(parts):
    qs = [q for q in derive_questions(*parts) if q['kind'] == 'identity']
    ident = {tuple(sorted(q['entityIds'])) for q in qs}
    assert ('p0-h34', 'p0-h584') in ident
    assert ('p0-h304', 'p0-h443') in ident
    # drain/vent marks are never questions; a nozzle number is one only when it repeats inside a single
    # node (N9 twice on TK-05 here), never when it is the typical repeat across tanks
    assert not any(re.match(r'Tag (?:D|V)\b', q['question']) for q in qs)
    node_of = {e: n['id'] for n in parts[2]['pages'][0]['nodes'] for e in n['entityIds']}
    nozzle_qs = [q for q in qs if re.match(r'Tag (?:[NM]\d|CS\d|PM\b)', q['question'])]
    assert nozzle_qs and all(len({node_of.get(e) for e in q['entityIds']}) == 1 for q in nozzle_qs)


def _fitting(i, tag):
    return {'id': i, 'category': 'fitting', 'tag': tag, 'connectsTo': []}


def _node(i, unverified):
    return {'id': i, 'entityIds': [], 'hazop': {'unverified': unverified}}


def test_nozzle_repeat_only_asked_inside_one_node():
    e = _fitting
    step1 = {'pages': [{'entities': [e('a', 'N9'), e('b', 'N9'), e('c', 'N9'), e('d', 'D'), e('f', 'D')]}]}
    step3 = {'pages': [{'nodes': [{'id': 'n1', 'entityIds': ['a']}, {'id': 'n2', 'entityIds': ['b', 'c']}]}]}
    qs = [q for q in derive_questions(step1, {}, step3, {}) if q['kind'] == 'identity']
    assert [sorted(q['entityIds']) for q in qs] == [['b', 'c']]  # the repeat inside n2; n1's is the typical; D is a mark
    assert qs[0]['choices'] == ['One item', 'Different items']


def test_unverified_prefix_does_not_merge_different_values():
    step3 = {'pages': [{'nodes': [_node('n1', ['UNVERIFIED: Tank design rate: not printed']),
                                  _node('n2', ['UNVERIFIED: Vent capacity: not printed'])]}]}
    qs = [q for q in derive_questions({'pages': []}, {}, step3, {}) if q['kind'] == 'data']
    assert sorted(q['question'] for q in qs) == ['Unverified in the worksheet: Tank design rate. What is the actual value?',
                                                 'Unverified in the worksheet: Vent capacity. What is the actual value?']


def test_derived_unverified_values_grouped(parts):
    qs = [q for q in derive_questions(*parts) if q['kind'] == 'data' and 'Shell material of construction' in q['question']]
    assert len(qs) == 1
    assert sorted(qs[0]['nodeIds']) == [f'p0-node-{i}' for i in range(1, 6)]


def test_harness_questions_map_ids(parts):
    q = load_harness_questions(RAW, _ids(parts))[0]
    assert q['id'] == 'H1' and q['source'] == 'harness'
    assert q['entityIds'] == ['p0-h34'] and q['nodeIds'] == ['p0-node-1'] and q['located'] is True


def test_questions_with_unknown_ids_have_no_location(parts):
    raw = {'questions': [{**RAW['questions'][0], 'entityIds': ['nope'], 'nodeIds': []}]}
    q = load_harness_questions(raw, _ids(parts))[0]
    assert q['entityIds'] == [] and q['located'] is False


def test_malformed_questions_file_is_ignored(parts):
    assert load_harness_questions({'questions': 'x'}, _ids(parts)) == []


def test_derived_duplicate_of_harness_question_removed(jobs_dir, dg004_run):
    job = 'j1'
    jobs.ensure_job(job)
    for art, f in (('step1', 'step1.json'), ('step1b-sheet', 'sheet.json'), ('step3', 'step3.json')):
        shutil.copy(dg004_run / f, jobs.artifact_path(job, art))
    out = jobs.harness_dir(job) / 'output'
    out.mkdir(parents=True)
    shutil.copy(dg004_run / 'output/interlocks.json', out / 'interlocks.json')
    before = open_questions(job)
    assert any(q['kind'] == 'interlock' for q in before) and any(q['kind'] == 'data' for q in before)
    # the harness asks about all four interlocks (a superset of no derived question's items is needed: refs cover it)
    (out / 'questions.json').write_text(json.dumps({'questions': [
        {**RAW['questions'][0], 'kind': 'interlock', 'entityIds': [], 'nodeIds': [],
         'interlockRefs': ['I-01', 'I-02', 'I-03', 'I-04']}]}), encoding='utf-8')
    after = open_questions(job)
    assert after[0]['id'] == 'H1'
    assert not any(q['kind'] == 'interlock' and q['source'] == 'derived' for q in after)
    # the harness writes its own UNVERIFIED values as questions, so derived data questions would repeat them
    assert not any(q['kind'] == 'data' and q['source'] == 'derived' for q in after)
    assert [q['id'] for q in after if q['source'] == 'derived'] == [f'D{i}' for i in range(1, len(after))]


def test_question_without_purpose_defaults_to_needed(parts):
    q = load_harness_questions(RAW, _ids(parts))[0]
    assert q['purpose'] == 'needed' and q['effect'] == ''  # no effect given: not a copy of whyItMatters


def test_question_purpose_and_effect_are_read(parts):
    def load(**extra):
        return load_harness_questions({'questions': [{**RAW['questions'][0], **extra}]}, _ids(parts))[0]
    q = load(purpose='clarify', effect='boundary of N2')
    assert (q['purpose'], q['effect']) == ('clarify', 'boundary of N2')
    assert load(purpose='urgent')['purpose'] == 'needed'


def test_derived_purposes(parts):
    qs = derive_questions(*parts)
    assert [q['purpose'] for q in qs if q['kind'] == 'interlock'] == ['needed']
    idents = [q for q in qs if q['kind'] == 'identity']
    assert idents and all(q['purpose'] == 'clarify' for q in idents)


def _synthetic_job(purpose):
    """No DG-004: two undefined interlock refs, one UNVERIFIED value, and one harness question about the interlocks."""
    jobs.ensure_job('syn')
    jobs.write_artifact('syn', 'step1', {'pages': [{'entities': [
        {'id': 'e1', 'category': 'interlock_ref', 'tag': 'I-01'}, {'id': 'e2', 'category': 'interlock_ref', 'tag': 'I-02'}]}]})
    jobs.write_artifact('syn', 'step1b-sheet', {'pages': []})
    jobs.write_artifact('syn', 'step3', {'pages': [{'nodes': [{'id': 'n1', 'entityIds': [], 'hazop': {'unverified': ['UNVERIFIED: relief set pressure']}}]}]})
    out = jobs.harness_dir('syn') / 'output'
    out.mkdir(parents=True)
    (out / 'questions.json').write_text(json.dumps({'questions': [
        {'kind': 'interlock', 'question': 'What do I-01 and I-02 do?', 'purpose': purpose, 'interlockRefs': ['I-01', 'I-02']}]}), encoding='utf-8')
    return open_questions('syn')


def test_record_harness_question_does_not_hide_derived_ones(jobs_dir):
    qs = _synthetic_job('record')
    derived = {q['kind'] for q in qs if q['source'] == 'derived'}
    assert derived == {'interlock', 'data'}  # a record question asks for nothing, so nothing is covered


def test_needed_harness_question_still_covers_derived_ones(jobs_dir):
    assert [q['source'] for q in _synthetic_job('needed')] == ['harness']


def test_record_question_does_not_stop_another_harness_question_covering(jobs_dir):
    # a record interlock question (covers nothing) beside a needed data question (covers the derived data ones)
    _synthetic_job('record')
    out = jobs.harness_dir('syn') / 'output'
    qs = json.loads((out / 'questions.json').read_text(encoding='utf-8'))['questions']
    qs.append({'kind': 'data', 'question': 'What is the relief set pressure?', 'purpose': 'needed'})
    (out / 'questions.json').write_text(json.dumps({'questions': qs}), encoding='utf-8')
    got = open_questions('syn')
    assert [q['purpose'] for q in got if q['source'] == 'harness'] == ['record', 'needed']
    assert {q['kind'] for q in got if q['source'] == 'derived'} == {'interlock'}  # data covered by the needed one, interlock not by the record one
