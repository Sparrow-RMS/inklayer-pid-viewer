import json
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from hazop_agent.pipeline import jobs
from hazop_agent.review import api, fixup, store
from hazop_agent.review.ids import IdMap
from hazop_agent.server import app

from .test_review_fixup import REPLIES, U, job  # noqa: F401  # reason: the imported DG-004 job fixture


@pytest.fixture
def client():
    with TestClient(app) as c:  # one event loop for the whole test, so background sends survive a request
        yield c


def pinned(job, client, monkeypatch, tmp_path, reply='fa004_c1'):
    m = IdMap.from_step1(jobs.read_artifact(job, 'step1'), jobs.read_artifact(job, 'step3'))
    ids = [m.entity_to_pipeline(a) for a in ('tk01-fa4', 'tk05-e44')]
    r = client.post(f'/agent/jobs/{job}/review/items', json={'text': 'FA-004 is wrong', 'entityIds': ids, 'area': None, 'user': U})
    assert r.status_code == 200
    key = fixup.batch_key(store.sendable(store.load(job)))
    d = tmp_path / 'replay'
    d.mkdir(exist_ok=True)
    shutil.copy(REPLIES / f'{reply}.json', d / f'{key}.json')
    monkeypatch.setenv('REVIEW_REPLAY_DIR', str(d))
    return r.json()


def lines(response):
    return [json.loads(x) for x in response.text.splitlines() if x]


def send(client, job, batch='b1'):
    return client.post(f'/agent/jobs/{job}/review/send', json={'batchId': batch, 'user': U})


def test_review_lists_derived_questions(job, client):
    first = client.get(f'/agent/jobs/{job}/review').json()
    assert first['questions'] and len(first['items']) == len(first['questions'])
    assert first['openCount'] == len(first['items']) and first['answeredCount'] == 0
    assert first['effectiveNodes']['pages']
    assert client.get(f'/agent/jobs/{job}/review').json()['items'] == first['items']
    q = first['items'][0]['id']
    client.put(f'/agent/jobs/{job}/review/items/{q}', json={'answer': 'yes', 'user': U})
    assert client.get(f'/agent/jobs/{job}/review').json()['answeredCount'] == 1


@pytest.mark.slow
def test_send_streams_started_then_done(job, client, monkeypatch, tmp_path):
    item = pinned(job, client, monkeypatch, tmp_path)
    ev = lines(send(client, job))
    assert [e['type'] for e in ev] == ['started', 'done']
    assert ev[0]['items'] == [item['id']] and ev[1]['batch']['status'] == 'done'
    assert [c['batchId'] for c in ev[1]['cards']] == ['b1', 'b1']


def test_send_with_nothing_sendable_is_409(job, client):
    r = send(client, job)
    assert r.status_code == 409 and 'nothing to send' in r.text


def test_move_preview_includes_source_and_destination_memberships(jobs_dir, client, monkeypatch):
    job = 'node-move-preview'
    jobs.ensure_job(job)
    baseline = {'entities': {'entities': [{'id': key} for key in ('moved', 'left', 'right')]},
                'nodes': {'nodes': [{'localId': 'N2', 'entityIds': ['moved', 'left']},
                                    {'localId': 'N3', 'entityIds': ['right']}]},
                'interlocks': {'interlocks': []}}
    monkeypatch.setattr('hazop_agent.review.effective.effective_outputs', lambda _: baseline)
    points = [{'x': .2, 'y': .4}, {'x': .3, 'y': .4}]
    route = {'entityId': 'span', 'points': points, 'flow': True}
    def document(owner):
        return {'pages': [{'pageIndex': 0, 'nodes': [
            {'hazop': {'localId': node}, 'routes': [route] if node == owner else []}
            for node in ('N2', 'N3')]}]}
    jobs.write_artifact(job, 'step3', document('N2'))
    monkeypatch.setattr('hazop_agent.review.effective._rebuild',
                        lambda _job, _outputs, name: {'step3': document('N3' if name.endswith('after') else 'N2')})
    change = {'id': 'move', 'itemId': 'H1', 'type': 'move_to_node', 'target': {'entities': ['moved']}, 'value': {'node': 'N3'}}
    store.save(job, {'items': {}, 'batches': {}, 'log': [], 'cards': {'move': {'change': change, 'status': 'pending'}}})

    response = client.get(f'/agent/jobs/{job}/review/cards/move/preview')
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['before']['nodes'] == baseline['nodes']['nodes']
    assert result['after']['nodes'] == [{'localId': 'N2', 'entityIds': ['left']},
                                         {'localId': 'N3', 'entityIds': ['right', 'moved']}]
    assert result['nodeRoutes']['before'][0] == {'id': 'span', 'nodeId': 'N2', 'pageIndex': 0, 'points': points, 'flow': True}
    assert result['nodeRoutes']['after'][0] == {**result['nodeRoutes']['before'][0], 'nodeId': 'N3'}
    assert store.load(job)['cards']['move']['status'] == 'pending'


def test_unknown_answer_is_open_and_excluded_from_estimate_and_send(job, client, monkeypatch):
    review = f'/agent/jobs/{job}/review'
    questions = client.get(review).json()
    item_id = questions['items'][0]['id']
    response = client.put(f'{review}/items/{item_id}', json={'answer': '', 'dontKnow': True, 'user': U})
    assert response.status_code == 200
    state = client.get(review).json()
    assert state['items'][0]['dontKnow'] is True and state['items'][0]['tries'] == 0
    assert state['openCount'] == questions['openCount'] and state['answeredCount'] == 0
    assert client.post(f'{review}/estimate').json()['items'] == []
    assert send(client, job).status_code == 409

    monkeypatch.setattr(fixup, 'estimate', lambda *_: {'tokens': 10, 'usd': 0.01})
    response = client.put(f'{review}/items/{item_id}', json={'answer': 'Custom answer', 'user': U})
    assert response.json()['dontKnow'] is False
    assert client.post(f'{review}/estimate').json()['items'] == [item_id]
    assert client.get(review).json()['answeredCount'] == 1


@pytest.mark.slow
def test_failed_rebuild_on_accept_is_409_and_changes_nothing(job, client, monkeypatch, tmp_path):
    from hazop_agent.review import effective
    pinned(job, client, monkeypatch, tmp_path)
    cid = lines(send(client, job))[1]['cards'][0]['id']
    log = len(store.load(job)['log'])

    def boom(_):
        raise ValueError('rebuild produced no nodes')
    monkeypatch.setattr(effective, 'refresh', boom)
    r = client.post(f'/agent/jobs/{job}/review/cards/{cid}/accept', json={'user': U})
    assert r.status_code == 409 and 'rebuild failed' in r.text
    state = store.load(job)
    assert state['cards'][cid]['status'] == 'pending' and len(state['log']) == log


@pytest.mark.slow
def test_accept_returns_effective_nodes(job, client, monkeypatch, tmp_path):
    pinned(job, client, monkeypatch, tmp_path)
    cid = lines(send(client, job))[1]['cards'][0]['id']
    r = client.post(f'/agent/jobs/{job}/review/cards/{cid}/accept', json={'user': U})
    assert r.status_code == 200
    body = r.json()
    assert body['cards'][0]['status'] == 'accepted' and body['effectiveNodes']['pages'] and body['stale'] == []
    assert jobs.has_artifact(job, 'step3-reviewed')
    undone = client.post(f'/agent/jobs/{job}/review/cards/{cid}/undo', json={'user': U}).json()
    assert undone['cards'][0]['status'] == 'undone'
    assert client.post(f'/agent/jobs/{job}/review/cards/{cid}/undo', json={'user': U}).status_code == 409


@pytest.mark.slow
def test_unresolved_card_cannot_be_accepted(job, client, monkeypatch, tmp_path):
    pinned(job, client, monkeypatch, tmp_path)
    cid = lines(send(client, job))[1]['cards'][0]['id']
    state = store.load(job)
    state['cards'][cid]['change']['type'] = 'unresolved'
    store.save(job, state)
    r = client.post(f'/agent/jobs/{job}/review/cards/{cid}/accept', json={'user': U})
    assert r.status_code == 409 and 'nothing to apply' in r.text


def test_put_answer_on_locked_item_is_409(job, client):
    q = client.get(f'/agent/jobs/{job}/review').json()['items'][0]['id']
    state = store.load(job)
    state['items'][q]['status'] = 'locked'
    store.save(job, state)
    assert client.put(f'/agent/jobs/{job}/review/items/{q}', json={'answer': 'x', 'user': U}).status_code == 409


def test_the_session_is_the_user_and_unknown_job_is_404(job, client):
    q = client.get(f'/agent/jobs/{job}/review').json()['items'][0]['id']
    # No `user` in the body is fine (the session user acts); one that is sent is ignored.
    assert client.put(f'/agent/jobs/{job}/review/items/{q}', json={'answer': 'x'}).status_code == 200
    assert client.put(f'/agent/jobs/{job}/review/items/{q}', json={'answer': 'y', 'user': U}).status_code == 200
    assert client.get('/agent/jobs/nope/review').status_code == 404
    assert client.get('/agent/jobs/nope/crop', params={'x': 0, 'y': 0, 'w': .5, 'h': .5}).status_code == 404


def test_manual_change_makes_a_pending_card_and_bad_one_is_422(job, client):
    q = client.get(f'/agent/jobs/{job}/review').json()['items'][0]['id']
    good = {'type': 'add_flag', 'reason': 'r', 'evidence': 'e', 'drawingDisagrees': False,
            'target': {'entity': 'tk01-fa4'}, 'value': {'text': 'check'}}
    r = client.post(f'/agent/jobs/{job}/review/manual', json={'itemId': q, 'change': good, 'user': U})
    assert r.status_code == 200 and r.json()['batchId'] == 'manual' and r.json()['status'] == 'pending'
    assert store.load(job)['items'][q]['tries'] == 0
    bad = {**good, 'target': {'entity': 'no-such'}}
    assert client.post(f'/agent/jobs/{job}/review/manual', json={'itemId': q, 'change': bad, 'user': U}).status_code == 422


def test_crop_returns_png(job, client):
    r = client.get(f'/agent/jobs/{job}/crop', params={'x': .1, 'y': .1, 'w': .2, 'h': .2})
    assert r.status_code == 200 and r.headers['content-type'] == 'image/png' and r.content[:4] == b'\x89PNG'
    assert client.get(f'/agent/jobs/{job}/crop', params={'x': .1, 'y': .1, 'w': 0, 'h': .2}).status_code == 422
    assert client.get(f'/agent/jobs/{job}/crop', params={'x': 2, 'y': .1, 'w': .2, 'h': .2}).status_code == 422


def test_entities_lists_step1_entities(job, client):
    es = client.get(f'/agent/jobs/{job}/entities').json()
    assert es and set(es[0]) == {'id', 'agentId', 'pageIndex', 'tag', 'category', 'type', 'bbox', 'routes'}


def test_preview_shows_actual_before_and_after_without_applying(job, client):
    q = client.get(f'/agent/jobs/{job}/review').json()['items'][0]['id']
    change = {'type': 'set_tag', 'target': {'entity': 'tk01-fa4'}, 'value': {'tag': 'FA-NEW'}}
    card = client.post(f'/agent/jobs/{job}/review/manual', json={'itemId': q, 'change': change, 'user': U}).json()
    preview = client.get(f"/agent/jobs/{job}/review/cards/{card['id']}/preview")
    assert preview.status_code == 200
    assert preview.json()['before']['entities'][0]['tag'] != 'FA-NEW'
    assert preview.json()['after']['entities'][0]['tag'] == 'FA-NEW'
    assert store.load(job)['cards'][card['id']]['status'] == 'pending'


def _write_questions(job, *purposes):
    qs = [{'kind': 'node', 'question': f'q{i}', 'whyItMatters': 'w', 'assumedMeanwhile': 'a', 'entityIds': [],
           'nodeIds': [], 'interlockRefs': [], 'purpose': p} for i, p in enumerate(purposes, 1)]
    (jobs.harness_dir(job) / 'output' / 'questions.json').write_text(json.dumps({'questions': qs}), encoding='utf-8')


def test_record_questions_are_not_open_items(job, client):
    _write_questions(job, 'needed', 'clarify', 'record')
    r = client.get(f'/agent/jobs/{job}/review').json()
    h_items = [i for i in r['items'] if i['questionId'] in {'H1', 'H2', 'H3'}]  # derived questions add other items
    assert sorted(i['questionId'] for i in h_items) == ['H1', 'H2']
    assert r['recordedCount'] == 1 and r['openCount'] == len(r['items'])
    assert 'H3' in {q['id'] for q in r['questions']}


def test_answered_item_survives_purpose_record(job, client):
    _write_questions(job, 'needed')
    client.get(f'/agent/jobs/{job}/review')
    client.put(f'/agent/jobs/{job}/review/items/H1', json={'answer': 'yes', 'user': U})
    _write_questions(job, 'record')
    r = client.get(f'/agent/jobs/{job}/review').json()
    assert 'H1' in {i['id'] for i in r['items']} and r['recordedCount'] == 1


@pytest.mark.slow
def test_preview_selection_warns_before_accept(job, client, monkeypatch, tmp_path):
    pinned(job, client, monkeypatch, tmp_path, reply='interlock_conflict')
    add, n1, n2 = [c['id'] for c in lines(send(client, job))[1]['cards']]
    url = f'/agent/jobs/{job}/review/preview'
    ok = client.post(url, json={'changeIds': [add, n1]})
    assert ok.status_code == 200 and not [f for f in ok.json()['findings'] if '[V2-' in f['text']]
    bad = client.post(url, json={'changeIds': [add, n1, n2]})
    assert any('[V2-duplicate]' in f['text'] for f in bad.json()['findings'])
    assert {c['status'] for c in store.load(job)['cards'].values()} == {'pending'}
    assert not jobs.has_artifact(job, 'step3-reviewed')
    twice = client.post(url, json={'changeIds': [add, n1, add, n1]})  # repeats count once
    assert twice.status_code == 200 and twice.json() == ok.json()
    assert client.post(url, json={'changeIds': [add, 'nope']}).status_code == 404
    state = store.load(job)
    state['cards'][n1]['status'] = 'accepted'
    state['cards'][n2]['change']['type'] = 'unresolved'
    state['cards'][add]['change']['type'] = 'no_change'
    store.save(job, state)
    for cid in (n1, n2, add):
        assert client.post(url, json={'changeIds': [cid]}).status_code == 409


@pytest.mark.parametrize('bad', ['%2e', '%2e%2e'])
def test_a_dot_job_id_is_404_and_writes_nothing_outside_the_job_folders(jobs_dir, client, bad):
    r = client.post(f'/agent/jobs/{bad}/review/items', json={'text': 'x', 'entityIds': [], 'area': None, 'user': U})
    assert r.status_code == 404
    assert not (jobs_dir.parent / 'review.json').exists() and not (jobs_dir / 'review.json').exists()


def test_estimate_and_send_refuse_under_the_claude_provider_before_anything_starts(jobs_dir, client, monkeypatch):
    jobs.ensure_job('demo-0123456789ab')
    monkeypatch.setenv('PIPELINE_PROVIDER', 'anthropic')
    for r in (client.post('/agent/jobs/demo-0123456789ab/review/estimate'), send(client, 'demo-0123456789ab')):
        assert r.status_code == 409 and 'runs on the OpenAI provider for now' in r.json()['detail']
    assert not api._TASKS and not jobs.has_artifact('demo-0123456789ab', 'review')
