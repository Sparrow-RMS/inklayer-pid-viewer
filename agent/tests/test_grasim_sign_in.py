"""Signing in with the Grasim frontend's access token, and what a Hazop's Owner may edit (auth.py, grasim/accounts.py), against a mock Grasim."""
import logging
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import partial
from types import SimpleNamespace

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from hazop_agent import auth, cli, operators, tenancy, worksheets
from hazop_agent.grasim import accounts, sync
from hazop_agent.grasim.client import Client
from hazop_agent.pipeline import jobs
from hazop_agent.server import app

from .test_auth import PASSWORD, make_org, sign_in
from .test_edits_and_chat import _node

client = TestClient(app)


def person(id=5, admin=False, org=1, email='Asha@Grasim.example', first='Asha', last='Rao', active=True):
    return {'id': id, 'email': email, 'isAdmin': admin, 'isActive': active,
            'account': {'firstName': first, 'lastName': last, 'organization': {'id': org}}}


class Grasim:
    """/profile and the Owner assignments, for the people whose tokens it takes."""
    def __init__(self):
        self.people = {'tok-admin': person(5, admin=True), 'tok-viewer': person(6, email='vik@grasim.example', first='Vik')}
        self.owner_ids = {}  # hazop id -> ids
        self.profiles, self.calls, self.down = [], [], None

    def handle(self, request):
        token, path = request.headers['authorization'].removeprefix('Bearer '), request.url.path.removeprefix('/api')
        self.calls.append((path, token))
        if self.down is httpx.ConnectError:
            raise httpx.ConnectError('down', request=request)
        if self.down:
            return httpx.Response(self.down, json={'detail': 'secret internals'})
        if token not in self.people:
            return httpx.Response(401)
        if path == '/profile':
            self.profiles.append(token)
            return httpx.Response(200, json=self.people[token])
        if path.endswith('/assignments'):
            return httpx.Response(200, json=[{'workflowRole': 'Owner', 'appUser': {'id': i}} for i in self.owner_ids.get(int(path.split('/')[2]), ())])
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def admin_user(jobs_dir, monkeypatch):
    # Replaces conftest's fixture: no override here, so the token is really checked.
    monkeypatch.setenv('AGENT_SESSION_SECRET', 'test-secret-test-secret-test-secret-0123')
    for name in ('AGENT_API_KEYS', 'AGENT_OUT_LOG'):
        monkeypatch.delenv(name, raising=False)
    auth._failures.clear()
    yield


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.invalid/api')
    grasim = Grasim()
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(grasim.handle)))
    return grasim


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(accounts, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    return now


def later(clock):
    clock[0] += accounts.CHECK_SECONDS + 1


@pytest.fixture
def org():
    tenant_id = make_org('Grasim')
    auth.map_grasim_organisation(1, 'Grasim')
    return tenant_id


def bearer(token):
    return {'Authorization': f'Bearer {token}'}


def me(token, **headers):
    return client.get('/agent/auth/me', headers={**bearer(token), **headers})


def row(user_id):
    with closing(auth._connect()) as conn:
        found = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    return found and dict(found)


def drawing(tenant_id, job_id):
    with tenancy.acting_for(tenant_id):
        jobs.ensure_job(job_id, fileName=f'{job_id}.pdf')
        jobs.stash_source(job_id, b'%PDF-1')
        jobs.write_artifact(job_id, 'step3', {'pages': [{'pageIndex': 0, 'nodes': [_node(1, ['a'])]}]})


def test_a_grasim_token_signs_in_as_that_person_with_their_role(server, org, clock):
    r = me('tok-admin')
    assert r.status_code == 200, r.text
    assert r.json()['user'] == {'id': 'grasim-5', 'email': 'asha@grasim.example', 'name': 'Asha Rao', 'role': 'admin',
                                'organisation': {'id': org, 'name': 'Grasim'}}
    assert me('tok-viewer').json()['user']['role'] == 'viewer'
    me('tok-admin')
    assert server.profiles == ['tok-admin', 'tok-viewer']  # repeats ask nothing
    server.people['tok-admin']['isAdmin'] = False
    assert me('tok-admin').json()['user']['role'] == 'admin'
    later(clock)
    assert me('tok-admin').json()['user']['role'] == 'viewer' and server.profiles[2:] == ['tok-admin']


def test_the_role_is_grasims_word_never_the_stored_one(server, org):
    assert me('tok-admin').status_code == 200 and me('tok-viewer').status_code == 200
    assert row('grasim-5')['role'] == row('grasim-6')['role'] == 'viewer'
    with closing(auth._connect()) as conn, conn:
        conn.execute("UPDATE users SET role = 'admin' WHERE id = 'grasim-6'")
    assert me('tok-viewer').json()['user']['role'] == 'viewer'
    assert client.post('/agent/run', content=b'%PDF-1', headers=bearer('tok-viewer')).status_code == 403
    assert me('tok-admin').json()['user']['role'] == 'admin'
    assert server.profiles == ['tok-admin', 'tok-viewer']  # the repeats were answered from memory


def test_a_token_of_ours_is_refused_while_grasim_is_on(server, org, monkeypatch):
    monkeypatch.delenv('GRASIM_BASE_URL')
    local = sign_in()
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.invalid/api')
    assert client.get('/agent/auth/me', headers=local).status_code == 401 and server.calls == []
    monkeypatch.delenv('GRASIM_BASE_URL')
    assert client.get('/agent/auth/me', headers=local).status_code == 200


def test_our_own_sign_in_and_invitations_are_off_while_grasim_is_on(server):
    for path, body in (('/agent/auth/login', {'email': 'a@b.co', 'password': PASSWORD}),
                       ('/agent/auth/signup', {'token': 't', 'name': 'A', 'password': PASSWORD}),
                       ('/agent/invitations/check', {'token': 't'})):
        for _ in range(auth.LOGIN_FAILURES + 1):  # refused before the rate limiter counts
            r = client.post(path, json=body)
            assert r.status_code == 403 and r.json() == {'detail': 'sign in through Grasim'}, path
    assert auth._failures == {}
    assert client.get('/agent/health').json()['grasim'] is True


def test_refusals(server, org, clock):
    assert me('tok-unknown').status_code == 401 and me('tok-unknown').json() == {'detail': 'invalid or expired session'}
    asked = len(server.calls)
    assert me('').status_code == 401 and client.get('/agent/auth/me', headers={'Authorization': 'Bearer tök'.encode('latin-1')}).status_code == 401
    assert len(server.calls) == asked
    for down in (httpx.ConnectError, 500):
        server.down = down
        r = me('tok-admin')
        assert r.status_code == 502 and r.json() == {'detail': auth.GRASIM_CHECK_FAILED}
    server.down = None
    for body in (person(id='5'), person(id=True)):
        server.people['tok-odd'] = body
        assert me('tok-odd').status_code == 502
    server.people['tok-off'] = person(8, active=False)
    assert me('tok-off').status_code == 403
    server.people['tok-else'] = person(9, org=77)
    r = me('tok-else')
    assert r.status_code == 403 and '77' in r.json()['detail']
    assert row('grasim-8') is None and row('grasim-9') is None


def test_without_grasim_a_foreign_token_is_refused_and_nothing_is_asked(server, org, monkeypatch):
    monkeypatch.delenv('GRASIM_BASE_URL')
    assert me('tok-admin').status_code == 401 and server.calls == []


def test_our_own_expired_or_operator_token_is_never_sent_to_grasim(server, org):
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    expired = jwt.encode({'sub': 'u', 'tid': org, 'exp': past}, auth._secret(), algorithm='HS256')
    operator = operators.make_token({'id': 'op'})
    forged = jwt.encode({'sub': 'grasim-5', 'tid': org, 'exp': past + timedelta(hours=2)}, auth._secret(), algorithm='HS256')
    assert me('tok-admin').status_code == 200
    asked = len(server.calls)
    assert [me(t).status_code for t in (expired, operator, forged)] == [401, 401, 401] and len(server.calls) == asked


def test_a_local_account_with_the_same_email_is_not_taken_over(server):
    tenant_id = make_org('Grasim', admin='asha@grasim.example')
    auth.map_grasim_organisation(1, 'Grasim')
    with closing(auth._connect()) as conn:
        before = dict(conn.execute("SELECT * FROM users WHERE email = 'asha@grasim.example'").fetchone())
    assert me('tok-admin').json()['user']['id'] == 'grasim-5'
    assert row('grasim-5')['email'] == 'grasim-5:asha@grasim.example' and row(before['id']) == before
    for email in ('asha@grasim.example', 'grasim-5:asha@grasim.example'):  # our own sign-in is off
        assert client.post('/agent/auth/login', json={'email': email, 'password': PASSWORD}).status_code == 403
    assert row(before['id']) == before and tenant_id == before['tenant_id']


def test_each_organisation_sees_only_its_own_drawings(server, org):
    drawing(org, 'theirs-000000000000')
    other = make_org('Other', admin='boss@other.example')
    auth.map_grasim_organisation(2, 'Other')
    drawing(other, 'others-000000000000')
    server.people['tok-two'] = person(7, org=2, email='two@other.example')

    def seen(token):
        return [j['jobId'] for j in client.get('/agent/jobs', headers=bearer(token)).json()]
    assert seen('tok-viewer') == ['theirs-000000000000'] and seen('tok-two') == ['others-000000000000']
    auth.set_tenant_status('Grasim', 'suspended')
    r = me('tok-viewer')
    assert r.status_code == 401 and r.json()['detail'] == auth.CLOSED


def test_with_api_keys_set_the_app_key_is_still_needed(server, org, monkeypatch):
    monkeypatch.setenv('AGENT_API_KEYS', 'app-key')
    assert me('tok-admin').status_code == 401 and server.calls == []
    assert me('tok-admin', **{'X-API-Key': 'app-key'}).status_code == 200


def test_sign_out_forgets_the_token(server, org):
    assert me('tok-admin').status_code == 200
    assert client.post('/agent/auth/logout', headers=bearer('tok-admin')).status_code == 204
    assert accounts._tokens == {}
    assert me('tok-admin').status_code == 200 and server.profiles == ['tok-admin', 'tok-admin']


def test_accounts_of_grasim_people_are_managed_in_grasim(server, org):
    admin = bearer('tok-admin')
    for method, path, body in (('POST', '/agent/invitations', {'email': 'a@b.co', 'role': 'member'}), ('DELETE', '/agent/invitations/x', None),
                               ('PATCH', '/agent/users/x', {'name': 'N'}), ('DELETE', '/agent/users/x', None),
                               ('GET', '/agent/users', None), ('GET', '/agent/invitations', None)):
        r = client.request(method, path, json=body, headers=admin)
        assert r.status_code == 403 and r.json()['detail'] == 'accounts are managed in Grasim', (method, path)


def test_no_admin_of_ours_changes_or_removes_a_grasim_person(server, org, monkeypatch):
    assert me('tok-viewer').status_code == 200
    monkeypatch.delenv('GRASIM_BASE_URL')  # our own accounts only sign in with Grasim off
    before, local = row('grasim-6'), sign_in()
    for method, body in (('PATCH', {'role': 'member'}), ('PATCH', {'name': 'N'}), ('DELETE', None)):
        r = client.request(method, '/agent/users/grasim-6', json=body, headers=local)
        assert r.status_code == 403 and r.json()['detail'] == 'accounts are managed in Grasim', method
    assert row('grasim-6') == before


def test_a_grasim_sign_in_takes_no_email_from_our_accounts(server, org, monkeypatch):
    server.people['tok-cara'] = person(7, email='cara@grasim.example')
    assert me('tok-admin').json()['user']['email'] == 'asha@grasim.example'
    assert me('tok-viewer').status_code == 200 and me('tok-cara').status_code == 200
    asha, vik = row('grasim-5'), row('grasim-6')
    assert asha['email'] == 'grasim-5:asha@grasim.example'
    monkeypatch.delenv('GRASIM_BASE_URL')  # our own accounts only sign in with Grasim off
    local = sign_in()
    listed = {u['email'] for u in client.get('/agent/users', headers=local).json()}
    assert listed == {'boss@example.com', 'asha@grasim.example', 'vik@grasim.example', 'cara@grasim.example'}
    r = client.post('/agent/invitations', json={'email': 'asha@grasim.example', 'role': 'member'}, headers=local)
    assert r.status_code == 201, r.text
    r = client.post('/agent/auth/signup', json={'token': r.json()['token'], 'name': 'Asha', 'password': PASSWORD})
    assert r.status_code == 201 and r.json()['email'] == 'asha@grasim.example', r.text
    assert auth.add_admin('Grasim', 'vik@grasim.example', PASSWORD) == 'created'
    make_org('Other', admin='cara@grasim.example')
    # The stored form is not an address anyone can be given.
    with pytest.raises(ValueError):
        auth.add_admin('Grasim', 'grasim-5:asha@grasim.example', PASSWORD)
    assert client.post('/agent/invitations', json={'email': 'grasim-9:x@y.co', 'role': 'member'}, headers=local).status_code == 422
    assert row('grasim-5') == asha and row('grasim-6') == vik


def test_our_own_keys_are_never_sent_to_grasim(server, org, monkeypatch):
    assert me('inkl_abc').status_code == 401
    monkeypatch.setenv('AGENT_API_KEYS', 'app-key,other-key')
    for headers in ({}, {'X-API-Key': 'app-key'}):
        for token in ('app-key', 'other-key', 'inkl_abc'):
            assert me(token, **headers).status_code == 401
    assert server.calls == []


def test_a_token_still_vouched_for_is_held_again_when_none_is(server, org):
    server.people['tok-second'] = person(5, admin=True)
    assert me('tok-admin').status_code == 200 and me('tok-second').status_code == 200
    assert me('tok-admin').status_code == 200 and accounts._tokens == {'grasim-5': 'tok-second'}  # the newer one stays
    accounts.forget('tok-second')  # as when Grasim rejects it
    assert me('tok-admin').status_code == 200 and accounts._tokens == {'grasim-5': 'tok-admin'}
    assert server.profiles == ['tok-admin', 'tok-second']


def test_grasim_people_take_no_seats(server, monkeypatch):
    make_org('Grasim', seats=2)
    auth.map_grasim_organisation(1, 'Grasim')
    assert me('tok-admin').status_code == 200 and me('tok-viewer').status_code == 200
    monkeypatch.delenv('GRASIM_BASE_URL')  # our own accounts only sign in with Grasim off
    r = client.post('/agent/invitations', json={'email': 'a@b.co', 'role': 'member'}, headers=sign_in())
    assert r.status_code == 201, r.text
    assert client.post('/agent/auth/signup', json={'token': r.json()['token'], 'name': 'A', 'password': PASSWORD}).status_code == 201


def test_a_token_grasim_stops_taking_asks_a_grasim_person_to_sign_in_again(server, org):
    assert me('tok-viewer').status_code == 200
    del server.people['tok-viewer']
    assert client.get('/agent/grasim/hazops', headers=bearer('tok-viewer')).status_code == 401
    assert accounts._tokens == {} and me('tok-viewer').status_code == 401


def test_an_unfinished_push_goes_on_when_a_new_token_arrives(server, org, clock, monkeypatch):
    pushed = []
    monkeypatch.setattr(sync, '_active', {})
    monkeypatch.setattr(sync, 'push', lambda study_id, user_id: pushed.append((study_id, user_id)))  # leaves the row unfinished
    monkeypatch.setattr(sync._pool, 'submit', lambda run, *args: run(*args))
    with tenancy.acting_for(org), closing(sync._connect()) as conn, conn:
        conn.execute("INSERT INTO grasim_studies (study_id, hazop_id, revision_id, pushed_by, last_error) VALUES ('d', 7, 70, 'grasim-5', 'x')")
    assert me('tok-admin').status_code == 200 and pushed == [('d', 'grasim-5')]
    later(clock)
    assert me('tok-admin').status_code == 200 and len(pushed) == 1
    server.people['tok-newer'] = person(5, admin=True)
    assert me('tok-newer').status_code == 200 and len(pushed) == 2


def test_a_failing_resume_does_not_fail_the_request(server, org, monkeypatch, caplog):
    monkeypatch.setattr(sync, '_connect', lambda: 1 / 0)
    assert me('tok-admin').status_code == 200 and 'ZeroDivisionError' in caplog.text


def test_the_token_is_written_nowhere(server, org, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv('AGENT_OUT_LOG', str(tmp_path / 'out.log'))
    token = 'tok-must-stay-in-memory'
    server.people[token] = person(5, admin=True)
    assert me(token).status_code == 200
    assert client.get('/agent/grasim/hazops', headers=bearer(token)).status_code == 404  # this mock has no Hazops
    assert client.post('/agent/auth/logout', headers=bearer(token)).status_code == 204
    server.down = 500
    assert me(token).status_code == 502
    assert (tmp_path / 'out.log').exists() and token not in caplog.text
    assert not [p for p in tmp_path.rglob('*') if p.is_file() and token.encode() in p.read_bytes()]


def test_the_mapping_command(server, monkeypatch, capsys):
    monkeypatch.setattr(cli, '_load_env', lambda: None)
    make_org('Grasim')
    assert cli.main(['map-grasim-organisation', '--org-id', '1', '--tenant', 'grasim']) == 0
    assert cli.main(['map-grasim-organisation', '--org-id', '2', '--tenant', 'Nobody']) == 1
    assert me('tok-admin').status_code == 200


# --- the Owner of a Hazop (a Grasim viewer here) edits the drawing linked to it, and no other ---

H = '/agent/hazop'
MINE, THEIRS, LOOSE = 'mine-000000000000', 'theirs-000000000000', 'loose-000000000000'
OWNER, ADMIN = bearer('tok-viewer'), bearer('tok-admin')


@pytest.fixture
def drawings(org, server, monkeypatch):
    """Three drawings: MINE is linked to Hazop 7, whose Owner is the viewer; THEIRS to Hazop 8; LOOSE to none."""
    monkeypatch.setattr(sync, '_active', {})
    monkeypatch.setattr(sync._pool, 'submit', lambda *a: None)  # the pushes themselves are test_grasim_sync.py's
    server.owner_ids = {7: [6]}
    with tenancy.acting_for(org):
        for job in (MINE, THEIRS, LOOSE):
            jobs.ensure_job(job, fileName=f'{job}.pdf')
        with closing(sync._connect()) as conn, conn:
            conn.executemany('INSERT INTO grasim_studies (study_id, hazop_id, revision_id) VALUES (?,?,70)', [(MINE, 7), (THEIRS, 8)])
    return org


def call(method, path, who=OWNER, body=None):
    return client.request(method, path, headers=who, json=body)


def worksheet(study):
    return call('GET', f'{H}/studies/{study}/worksheet', ADMIN).json()


def rows(org, study):
    """A deviation with a cause, a note, a comment by the admin and a proposal, made by the admin."""
    note = {'kind': 'information', 'item': 'the set pressure'}
    body = {'nodeId': 'n1', 'parameter': 'Flow', 'guideword': 'NO', 'deviation': 'no flow', 'notes': [note], 'causes': [{'text': 'valve closed'}]}
    d = call('POST', f'{H}/studies/{study}/deviations', ADMIN, body).json()
    thread = call('POST', f'{H}/studies/{study}/comments', ADMIN, {'anchors': [{'kind': 'deviations', 'itemId': d['id']}], 'body': 'why?'}).json()
    with tenancy.acting_for(org), closing(worksheets._connect()) as conn, conn:
        conn.execute("INSERT INTO hazop_proposals (id, study_id, node_id, run_id, created_at, change_type, value, key) "
                     "VALUES (?, ?, 'n1', 'r', 'now', 'add_cause', '{}', 'k')", (f'p-{study}', study))
        note_id = conn.execute('SELECT id FROM hazop_notes WHERE deviation_id = ?', (d['id'],)).fetchone()[0]
    return {'study': study, 'dev': d['id'], 'cause': d['causes'][0]['id'], 'note': note_id, 'thread': thread['id'],
            'comment': thread['comments'][0]['id'], 'proposal': f'p-{study}'}


def writes(r):
    study = r['study']
    return [
        ('POST', f'{H}/studies/{study}/deviations', {'nodeId': 'n1', 'parameter': 'Flow', 'guideword': 'MORE', 'deviation': 'more'}),
        ('POST', f"{H}/deviations/{r['dev']}/causes", {'text': 'pump trip'}),
        ('PATCH', f"{H}/causes/{r['cause']}", {'text': 'valve shut'}),
        ('DELETE', f"{H}/notes/{r['note']}", None),
        ('POST', f'{H}/studies/{study}/comments', {'anchors': [{'kind': 'causes', 'itemId': r['cause']}], 'body': 'mine'}),
        ('POST', f"{H}/comment-threads/{r['thread']}/replies", {'body': 'because'}),
        ('PATCH', f"{H}/comment-threads/{r['thread']}", {'status': 'resolved'}),
        ('POST', f"{H}/proposals/{r['proposal']}/reject", None),
        ('PUT', f'/agent/jobs/{study}/review/items/i', {'answer': 'yes'}),
        ('POST', f'/agent/grasim/studies/{study}/sync', None),
        ('PUT', f'{H}/studies/{study}/nodes/n1/status', {'status': 'accepted'}),
        ('DELETE', f"{H}/causes/{r['cause']}", None),
    ]


@pytest.mark.usefixtures('drawings')
def test_an_owner_writes_on_the_linked_drawing(drawings):
    r = rows(drawings, MINE)
    for method, path, body in writes(r):
        status = call(method, path, body=body).status_code
        # no review item 'i' and no node 'n1' exist, so those answers are 404 and 409: past the role check
        allowed = (404,) if '/review/' in path else (409,) if path.endswith('/status') else (200, 201, 202, 204)
        assert status in allowed, f'{method} {path} -> {status}'
    comment = call('POST', f"{H}/comment-threads/{r['thread']}/replies", body={'body': 'own'}).json()['comments'][-1]['id']
    assert call('PATCH', f'{H}/comments/{comment}', body={'body': 'own, edited'}).status_code == 200
    assert call('PATCH', f"{H}/comments/{r['comment']}", body={'body': 'not mine'}).status_code == 403
    assert call('DELETE', f"{H}/comments/{r['comment']}").status_code == 403
    assert call('DELETE', f"{H}/comment-threads/{r['thread']}").status_code == 403
    assert call('DELETE', f'{H}/comments/{comment}').status_code == 200
    assert me('tok-viewer').json()['user']['role'] == 'viewer'


@pytest.mark.usefixtures('drawings')
@pytest.mark.parametrize('study', [THEIRS, LOOSE])
def test_and_on_no_other(drawings, study):
    r = rows(drawings, study)
    before = worksheet(study)
    for method, path, body in [*writes(r), ('PATCH', f"{H}/comments/{r['comment']}", {'body': 'x'})]:
        status = call(method, path, body=body).status_code
        assert status == 403, f'{method} {path} -> {status}'
    assert worksheet(study) == before


@pytest.mark.usefixtures('drawings')
def test_what_stays_with_admins(drawings):
    for method, path, body in (('POST', f'{H}/studies/{MINE}/nodes/n1/generate', None), ('POST', '/agent/run', None),
                               ('POST', '/agent/chat', {'threadId': MINE, 'message': 'hi'}),
                               ('POST', f'{H}/studies/{MINE}/documents?docType=pfd&fileName=a.pdf', None),
                               ('POST', f'/agent/jobs/{MINE}/review/send', {'batchId': 'b'}),
                               ('PUT', f'/agent/grasim/studies/{MINE}/link', {'hazopId': 7})):
        status = call(method, path, body=body).status_code
        assert status == 403, f'{method} {path} -> {status}'


DEVIATION = ('POST', f'{H}/studies/{MINE}/deviations', {'nodeId': 'n1', 'parameter': 'Flow', 'guideword': 'NO', 'deviation': 'x'})


@pytest.mark.usefixtures('drawings')
def test_ownership_is_asked_again_after_a_minute(server, clock):
    method, path, body = DEVIATION
    assert call(method, path, body=body).status_code == 201
    server.owner_ids = {}
    assert call(method, path, body=body).status_code == 201
    later(clock)
    assert call(method, path, body=body).status_code == 403
    server.owner_ids = {7: [6]}  # a no is not kept
    assert call(method, path, body=body).status_code == 201


@pytest.mark.usefixtures('drawings')
@pytest.mark.parametrize('answer,status', [(500, 502), (403, 403), (404, 403), (401, 401)])
def test_nothing_is_written_when_grasim_does_not_say_owner(server, answer, status):
    method, path, body = DEVIATION
    assert me('tok-viewer').status_code == 200
    server.down = answer
    assert call(method, path, body=body).status_code == status
    server.down = None
    assert worksheet(MINE) == []
