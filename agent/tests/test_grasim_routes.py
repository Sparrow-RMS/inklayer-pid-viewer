"""Linking, status, Retry and what starts a push (grasim/routes.py, sync.start)."""
import threading

import pytest
from fastapi.testclient import TestClient

from hazop_agent import chat, tenancy, worksheets
from hazop_agent.auth import current_user
from hazop_agent.grasim import accounts, sync
from hazop_agent.grasim.client import GrasimError, SignInNeeded
from hazop_agent.pipeline import jobs
from hazop_agent.server import app

from .conftest import TEST_TENANT, user_as
from .fake_grasim import FakeGrasim
from .test_edits_and_chat import JOB, _node
from .test_grasim_sync import H, deviation, publish, uuid_of

client = TestClient(app)
G = f'/agent/grasim/studies/{JOB}'


@pytest.fixture
def fake(jobs_dir, monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.example/api')
    server = FakeGrasim()
    server.asked_as = []
    monkeypatch.setattr(accounts, 'client_for', lambda user_id, **_: (server.asked_as.append(user_id), server)[1])
    monkeypatch.setattr(sync._pool, 'submit', lambda run, *args: run(*args))  # at once, in this thread
    jobs.ensure_job(JOB, fileName='pid-sample.pdf')
    publish(_node(1, ['a']), _node(2, ['b']))
    return server


def link(hazop=7):
    return client.put(f'{G}/link', json={'hazopId': hazop})


def test_nothing_is_pushed_until_the_drawing_is_linked(fake):
    deviation()
    status = client.get(G).json()
    assert (status['state'], status['hazop']) == ('unlinked', None) and client.post(f'{G}/sync').status_code == 409 and fake.calls == []
    r = link()
    assert r.status_code == 200 and r.json()['hazop'] == {'id': 7, 'name': 'HAZOP-7', 'revisionId': 70}
    status = client.get(G).json()
    assert (status['state'], status['error'], status['held']) == ('synced', None, []) and status['syncedAt']
    assert len(fake.rows['node']) == 2 and len(fake.rows['cause']) == 1
    assert link(8).status_code == 409 and link(7).status_code == 200


def test_every_worksheet_change_is_pushed_as_the_person_who_made_it(fake):
    link()
    app.dependency_overrides[current_user] = lambda: user_as('member')
    fake.asked_as.clear()
    d = deviation()
    cause = d['causes'][0]
    q = cause['consequences'][0]
    assert fake.asked_as == ['test-member'] and fake.texts('cause') == ['valve closed']
    client.post(f"{H}/consequences/{q['id']}/safeguards", json={'text': 'PAH-1'})
    client.patch(f"{H}/consequences/{q['id']}", json={'text': 'spill'})
    (row,) = fake.rows['cause'].values()
    assert (row['existingSafeguards'], row['consequences']) == ('1.1 PAH-1', '1. spill')
    client.patch(f"{H}/recommendations/{q['recommendations'][0]['id']}", json={'targetDate': '2027-06-30', 'residualSeverity': 2})
    (row,) = fake.rows['recommendation'].values()
    assert (row['targetDate'], row['residualSeverity']) == ('2027-06-30T00:00:00Z', 2)
    client.delete(f"{H}/causes/{cause['id']}")
    assert fake.rows['cause'] == {} and fake.rows['recommendation'] == {} and len(fake.rows['deviation']) == 1


def test_chat_edits_are_pushed(fake):
    link()
    with tenancy.acting_for(TEST_TENANT, 'test-admin'):
        config = {'configurable': {'thread_id': JOB}}
        chat.rename_node.invoke({'node_id': 'p0-node-1', 'new_name': 'Diesel tank'}, config)
        assert fake.texts('node') == ['Diesel tank', 'Tank 2']
        chat.merge_nodes.invoke({'node_ids': ['p0-node-1', 'p0-node-2'], 'new_name': 'All', 'reason': ''}, config)
        assert fake.texts('node') == ['All']
        chat.undo_last_edit.invoke({}, config)
        assert fake.texts('node') == ['Diesel tank', 'Tank 2']


def test_a_failure_is_shown_the_save_stays_and_retry_or_sign_in_finishes_it(fake):
    link()
    fake.fail['get', 'detail'] = SignInNeeded()
    assert deviation()['id']
    status = client.get(G).json()
    assert (status['state'], status['signInNeeded']) == ('failed', True) and len(client.get(f'{H}/studies/{JOB}/worksheet').json()) == 1
    fake.fail.clear()
    sync.resume(TEST_TENANT, 'someone-else')
    assert client.get(G).json()['state'] == 'failed'
    sync.resume(TEST_TENANT, 'test-admin')
    assert client.get(G).json()['state'] == 'synced' and len(fake.rows['deviation']) == 1
    fake.fail['create', 'deviation'] = GrasimError('Grasim answered 403: not allowed', 403)
    deviation('p0-node-2')
    assert client.get(G).json()['error'] == 'Grasim answered 403: not allowed'
    fake.fail.clear()
    assert client.post(f'{G}/sync').status_code == 202 and client.get(G).json()['state'] == 'synced' and len(fake.rows['deviation']) == 2


def test_a_change_during_a_push_is_pushed_too(fake, monkeypatch):
    link()
    real, seen = sync.push, []

    def slow(study_id, user_id):
        seen.append(user_id)
        if len(seen) == 1:
            sync.start(study_id)  # a change arrives while this push runs
        real(study_id, user_id)
    monkeypatch.setattr(sync, 'push', slow)
    assert client.post(f'{G}/sync').json()['state'] == 'synced' and seen == ['test-admin', 'test-admin'] and sync._active == {}


def test_the_hazop_cannot_be_switched_while_the_first_push_runs(fake, monkeypatch):
    monkeypatch.setattr(sync, '_active', {})
    monkeypatch.setattr(sync._pool, 'submit', lambda *a: None)  # it never finishes
    assert link().json()['state'] == 'syncing'
    assert link(8).status_code == 409 and link(7).status_code == 200


def test_errors_and_limits(fake, monkeypatch):
    assert client.get('/agent/grasim/hazops').json() == {'count': 1, 'items': [
        {'id': 7, 'name': 'HAZOP-7', 'pidNumber': 'PID-1', 'site': 'Nagda', 'department': None, 'state': 'InProgress', 'revision': 'Rev-01'}]}
    for error, code in ((SignInNeeded(), 502), (GrasimError('no', 403), 403), (GrasimError('no', 404), 404), (GrasimError('down'), 502)):
        fake.fail['get', 'detail'] = error
        assert link().status_code == code
    fake.fail.clear()
    assert client.put('/agent/grasim/studies/other-000000000000/link', json={'hazopId': 7}).status_code == 404
    jobs.ensure_job(JOB, source='harness')
    assert link().status_code == 422
    app.dependency_overrides[current_user] = lambda: user_as('viewer')
    assert link().status_code == 403 and client.get(G).status_code == 200
    monkeypatch.delenv('GRASIM_BASE_URL')
    assert client.get(G).status_code == 404


def decide(node_uuid, status, study=JOB):
    return client.put(f'{H}/studies/{study}/nodes/{node_uuid}/status', json={'status': status})


def test_node_decisions_are_kept_and_checked(fake):
    first, second = uuid_of('p0-node-1'), uuid_of('p0-node-2')
    assert client.get(f'{H}/studies/other-000000000000/node-statuses').json() == {}
    assert decide(first, 'rejected').status_code == 200 and decide(second, 'accepted').status_code == 200
    assert client.get(f'{H}/studies/{JOB}/node-statuses').json() == {first: 'rejected', second: 'accepted'}
    assert decide(second, 'pending').json() == {first: 'rejected'}
    assert decide('no-such-node', 'accepted').status_code == 409 and decide(first, 'accepted', 'other-000000000000').status_code == 409
    assert decide(first, 'maybe').status_code == 422
    assert sync.study_of(f'{H}/studies/{JOB}/nodes/{first}/status') == JOB
    app.dependency_overrides[current_user] = lambda: user_as('viewer')
    assert decide(first, 'accepted').status_code == 403 and client.get(f'{H}/studies/{JOB}/node-statuses').status_code == 200


def test_accepting_a_node_sends_it_at_once_and_rejecting_it_deletes_it(fake):
    first, second = uuid_of('p0-node-1'), uuid_of('p0-node-2')
    for node in (first, second):
        decide(node, 'pending')
    link()
    assert client.get(G).json()['state'] == 'synced' and fake.rows['node'] == {}
    decide(first, 'accepted')
    assert fake.texts('node') == ['Tank 1']
    decide(first, 'rejected')
    assert fake.rows['node'] == {}


def test_off_or_unlinked_costs_nothing(fake, monkeypatch):
    monkeypatch.setattr(sync._pool, 'submit', lambda *a: pytest.fail('pushed'))
    deviation()
    monkeypatch.delenv('GRASIM_BASE_URL')
    monkeypatch.setattr(sync, 'study_of', lambda path: pytest.fail('looked up'))
    deviation()


def test_a_document_upload_and_delete_are_pushed(fake):
    link()
    doc = client.post(f'{H}/studies/{JOB}/documents', params={'docType': 'pfd', 'fileName': 'pfd.pdf'}, content=b'pfd').json()
    assert [f[0] for f in fake.files.values()] == ['pfd.pdf']
    client.delete(f"{H}/documents/{doc['id']}")
    assert fake.files == {}


def test_a_generated_worksheet_and_an_accepted_proposal_are_pushed(fake, monkeypatch):
    link()
    started = []
    monkeypatch.setattr(sync, 'start', lambda study: started.append((study, tenancy.current_user_id())))

    async def generated(study_id, node_id, requested_uuid, node):
        return {'deviations': []}
    monkeypatch.setattr(worksheets, '_generate_locked', generated)
    r = client.post(f'{H}/studies/{JOB}/nodes/p0-node-1/generate', json={'nodeUuid': uuid_of('p0-node-1')})
    assert r.json() == {'deviations': []} and (JOB, 'test-admin') in started
    with worksheets._connect() as conn:
        conn.execute("INSERT INTO hazop_proposals (id, study_id, node_id, run_id, created_at, change_type, value, key) VALUES ('p1', ?, 'n', 'r', 'now', 'add_cause', '{}', 'k')", (JOB,))
    assert sync.study_of('/agent/hazop/proposals/p1/accept') == JOB and sync.study_of('/agent/hazop/causes/nope') is None


def test_retry_uploads_a_refused_file_again(fake):
    jobs.stash_source(JOB, b'%PDF-1')
    fake.fail['create', 'file'] = GrasimError('Grasim answered 413', 413)
    link()
    fake.fail.clear()
    deviation()
    assert fake.files == {} and client.get(G).json()['held'][0]['kind'] == 'file'
    client.post(f'{G}/sync')
    assert [f[0] for f in fake.files.values()] == ['pid-sample.pdf'] and client.get(G).json()['held'] == []


def test_a_hazop_takes_one_drawing(fake):
    link()
    jobs.ensure_job('other-000000000000', fileName='other.pdf')
    r = client.put('/agent/grasim/studies/other-000000000000/link', json={'hazopId': 7})
    assert r.status_code == 409 and 'another drawing' in r.json()['detail']


@pytest.mark.parametrize('revision', ['Published', 'Superseded'])
def test_a_closed_hazop_is_refused_at_link(fake, revision):
    fake.revision['status'] = revision
    r = link()
    assert r.status_code == 409 and revision in r.json()['detail'] and client.get(G).json()['state'] == 'unlinked'


def test_a_queued_push_is_never_reported_as_failed(fake, monkeypatch):
    link()
    monkeypatch.setattr(sync, '_active', {})
    monkeypatch.setattr(sync._pool, 'submit', lambda *a: None)  # queued, not yet running
    lock, seen, asking = threading.Lock(), [], []

    class Watched:  # asks for the status each time the queue is about to be touched
        def __enter__(self):
            if not asking:
                asking.append(1)
                seen.append(sync.status(JOB)['state'])
                asking.pop()
            lock.acquire()

        def __exit__(self, *_):
            lock.release()
    monkeypatch.setattr(sync, '_lock', Watched())
    with tenancy.acting_for(TEST_TENANT, 'test-admin'):
        sync.start(JOB)
        assert 'failed' not in seen and sync.status(JOB)['state'] == 'syncing'


def drawing(hazop=7):
    return client.get(f'/agent/grasim/hazops/{hazop}/drawing')


def test_a_hazop_reopens_its_drawing(fake):
    assert drawing().json() == {'jobId': None, 'canEdit': False}
    link()
    assert drawing().json() == {'jobId': JOB, 'canEdit': True} and drawing(8).json() == {'jobId': None, 'canEdit': False}
    assert drawing(0).status_code == 422


def test_who_may_edit_the_reopened_drawing(fake):
    link()
    owner = user_as('viewer') | {'id': 'grasim-6'}
    fake.owned = {6}
    for user, may in ((user_as('member'), True), (user_as('viewer'), False), (owner, True), (owner | {'id': 'grasim-9'}, False)):
        app.dependency_overrides[current_user] = lambda: user
        assert drawing().json() == {'jobId': JOB, 'canEdit': may}, user['id']


def test_grasim_says_who_may_see_the_hazop_before_its_drawing_is_named(fake):
    link()
    for code in (403, 404):
        fake.fail['get', 'detail'] = GrasimError('no', code)
        r = drawing()
        assert r.status_code == code and r.json() == {'detail': 'no'}


def test_another_organisation_does_not_get_the_drawing(fake):
    link()
    app.dependency_overrides[current_user] = lambda: user_as('admin', 'other-tenant')
    assert drawing().json() == {'jobId': None, 'canEdit': False}
