import json

import pytest
from fastapi.testclient import TestClient

from hazop_agent.pipeline import jobs
from hazop_agent.review import fixup, store
from hazop_agent.server import app

JOB = 'level-review-reuse'
REVIEW = f'/agent/jobs/{JOB}/review'
USER = {'id': 'test', 'name': 'Reviewer'}
SOURCE = 'Test level schedule rev T1'
VALUE = 'LAHH 16.40 m above tank floor in HSD receipt'
SCOPE = {'need': 'level setpoints', 'dataBlock': 'HSD tank level schedule',
         'source': SOURCE, 'mode': 'HSD receipt'}


def question(text, *nodes, **scope):
    return {'kind': 'data', 'purpose': 'needed', 'question': text, 'entityIds': [],
            'nodeIds': list(nodes), 'interlockRefs': [], 'scope': {**SCOPE, **scope}}


def record(*questions):
    path = jobs.harness_dir(JOB) / 'output' / 'questions.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'questions': questions}), encoding='utf-8')


DONOR = question('What are the tank setpoints and source?', 'N1', 'N2', source='')
FOLLOWUP = question('Confirm the level setpoints for TK-01?', 'N1')
ATTESTED = {'source': SOURCE, 'mode': SCOPE['mode'], 'targetIds': ['node:p0-node-1']}


@pytest.fixture
def client(jobs_dir, monkeypatch):
    jobs.write_artifact(JOB, 'step1', {'pages': [{'pageIndex': 0, 'entities': []}]})
    jobs.write_artifact(JOB, 'step1b-sheet', {'pages': []})
    jobs.write_artifact(JOB, 'step3', {'pages': [{'pageIndex': 0, 'nodes': [
        {'id': f'p0-node-{i}', 'label': f'N{i} TK-0{i}', 'hazop': {'localId': f'N{i}'}, 'entityIds': []}
        for i in (1, 2)]}]})
    monkeypatch.setattr(fixup, 'estimate', lambda *_: {'tokens': 1, 'usd': 0.0})
    record(DONOR)
    with TestClient(app) as c:
        yield c


def state(client):
    result = client.get(REVIEW)
    assert result.status_code == 200, result.text
    return result.json()


def items(view):
    return {item['id']: item for item in view['items']}


def put(client, qid, text=VALUE, **fields):
    return client.put(f'{REVIEW}/items/{qid}', json={'answer': text, 'user': USER, **fields})


def confirm(client, qid, suggestion):
    return client.post(f'{REVIEW}/items/{qid}/reuse',
                       json={'fromQuestionId': suggestion['fromQuestionId'],
                             'version': suggestion['version'], 'user': USER})


def test_recorded_followup_prefills_for_confirmation_and_keeps_stale_answer(client):
    q = state(client)['questions'][0]
    assert q['scope']['targets'] == [{'id': 'node:p0-node-1', 'label': 'N1 TK-01'},
                                     {'id': 'node:p0-node-2', 'label': 'N2 TK-02'}]
    assert put(client, 'H1', answerScope=ATTESTED).json()['answerScope'] == ATTESTED
    record(DONOR, FOLLOWUP)
    view = state(client)
    suggestion = items(view)['H2']['reuseSuggestion']
    assert suggestion['fromQuestionId'] == 'H1' and suggestion['scope'] == ATTESTED
    assert items(view)['H2']['answer'] == '' and view['answeredCount'] == 1
    assert client.post(f'{REVIEW}/estimate').json()['items'] == ['H1']

    response = confirm(client, 'H2', suggestion)
    assert response.status_code == 200, response.text
    item = response.json()
    assert item['answer'] == VALUE and item['reusedFrom']['scope'] == ATTESTED
    assert 'reuseSuggestion' not in item and 'answerScope' not in item
    assert client.post(f'{REVIEW}/estimate').json()['items'] == ['H1', 'H2']
    assert not store.load(JOB)['batches']
    assert put(client, 'H2', answerScope=ATTESTED).status_code == 422

    assert put(client, 'H1', '', dontKnow=True).status_code == 200
    assert client.post(f'{REVIEW}/send', json={'batchId': 'stale', 'user': USER}).status_code == 409
    stale = items(state(client))['H2']
    assert stale['answer'] == VALUE and stale['reusedFrom'] == item['reusedFrom']
    assert stale['reuseNeedsReview'] is True
    assert put(client, 'H2', 'Independently checked against the revised schedule').status_code == 200
    assert client.post(f'{REVIEW}/estimate').json()['items'] == ['H2']


@pytest.mark.parametrize('scope, nodes', [
    ({'need': 'overflow elevation'}, ('N1',)),
    ({'dataBlock': 'another schedule'}, ('N1',)),
    ({'source': 'Test level schedule rev T2'}, ('N1',)),
    ({'source': ''}, ('N1',)),
    ({'mode': 'HSD withdrawal'}, ('N1',)),
    ({}, ('N1', 'N2')),
])
def test_reuse_requires_exact_scope_and_attested_target_subset(client, scope, nodes):
    assert put(client, 'H1', answerScope=ATTESTED).status_code == 200
    record(DONOR, question('Follow-up?', *nodes, **scope))
    assert 'reuseSuggestion' not in items(state(client))['H2']


def test_confirmation_rechecks_donor_version_and_current_target_under_lock(client):
    assert put(client, 'H1', answerScope=ATTESTED).status_code == 200
    record(DONOR, FOLLOWUP)
    suggestion = items(state(client))['H2']['reuseSuggestion']
    assert put(client, 'H1', 'LAHH corrected to 16.50 m', answerScope=ATTESTED).status_code == 200
    assert confirm(client, 'H2', suggestion).status_code == 409
    suggestion = items(state(client))['H2']['reuseSuggestion']
    record(DONOR, {**FOLLOWUP, 'question': 'Review the corrected trip threshold for TK-01?'})
    assert confirm(client, 'H2', suggestion).status_code == 409
    suggestion = items(state(client))['H2']['reuseSuggestion']
    record(DONOR, question('Check TK-01 and TK-02?', 'N1', 'N2'))
    assert confirm(client, 'H2', suggestion).status_code == 409
    assert items(state(client))['H2']['answer'] == ''


def test_changed_donor_scope_keeps_snapshot_but_blocks_send(client):
    assert put(client, 'H1', answerScope=ATTESTED).status_code == 200
    record({**DONOR, 'question': 'What are the revised setpoints?'})
    assert client.post(f'{REVIEW}/estimate').json()['items'] == []
    stale = items(state(client))['H1']
    assert stale['answer'] == VALUE and stale['answerScope'] == ATTESTED and stale['reuseNeedsReview']
    assert put(client, 'H1', answerScope=ATTESTED).status_code == 200
    assert client.post(f'{REVIEW}/estimate').json()['items'] == ['H1']


def test_stale_reused_answer_invalidates_its_pending_proposals(client):
    assert put(client, 'H1', answerScope=ATTESTED).status_code == 200
    record(DONOR, FOLLOWUP)
    suggestion = items(state(client))['H2']['reuseSuggestion']
    assert confirm(client, 'H2', suggestion).status_code == 200
    store.start_batch(JOB, 'batch', ['H2'])
    change = {'id': 'card', 'itemId': 'H2', 'type': 'add_flag', 'target': {'node': 'N1'}, 'value': {'text': 'TEST'}}
    store.finish_batch(JOB, 'batch', [{'change': change}], {}, 0, 'test')
    assert put(client, 'H1', 'Corrected level', answerScope=ATTESTED).status_code == 200
    view = state(client)
    assert view['cards'][0]['status'] == 'stale' and items(view)['H2']['status'] == 'unresolved'
    assert put(client, 'H2', 'Independent answer').status_code == 200
    assert client.post(f'{REVIEW}/cards/card/accept', json={'user': USER}).status_code == 409


def test_scope_drops_invalid_mapping_and_rejects_unattested_answers(client):
    record(DONOR, question('Indeterminate scope?', 'N1', 'N99'), FOLLOWUP)
    assert 'scope' not in state(client)['questions'][1]
    assert put(client, 'H1', answerScope={**ATTESTED, 'targetIds': ['node:p0-node-9']}).status_code == 422
    assert put(client, 'H1', answerScope={**ATTESTED, 'mode': 'withdrawal'}).status_code == 422
    assert put(client, 'H1', answerScope={**ATTESTED, 'source': ''}).status_code == 422
    assert put(client, 'H1', dontKnow=True, answerScope=ATTESTED).status_code == 422
    assert put(client, 'H1').status_code == 200
    assert all('reuseSuggestion' not in item for item in items(state(client)).values())


def test_scope_namespaces_every_target_and_has_a_stable_id(client):
    jobs.write_artifact(JOB, 'step1', {'pages': [{'pageIndex': 0, 'entities': [
        {'id': 'p0-entity', 'agentId': 'tank-1', 'tag': 'TK-01', 'category': 'equipment'},
        {'id': 'p0-interlock', 'tag': 'I-01', 'category': 'interlock_ref'},
    ]}]})
    recorded = {**DONOR, 'entityIds': ['tank-1'], 'interlockRefs': ['I01']}
    record(recorded)
    scope = state(client)['questions'][0]['scope']
    assert {target['id']: target['label'] for target in scope['targets']} == {
        'entity:p0-entity': 'TK-01', 'node:p0-node-1': 'N1 TK-01', 'node:p0-node-2': 'N2 TK-02',
        'interlock:I-01': 'I-01',
    }
    record({**recorded, 'nodeIds': ['N2', 'N1']})
    assert state(client)['questions'][0]['scope']['id'] == scope['id']
    record({**recorded, 'interlockRefs': ['I01', 'I99']})
    assert 'scope' not in state(client)['questions'][0]
