"""The operator console's API (operators.py): operator sign-in kept apart from users', creating
an organisation with an invite link for its first admin, suspending, seats and contract end."""
import sqlite3
from contextlib import closing
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from hazop_agent import auth
from hazop_agent.server import app

client = TestClient(app)
PASSWORD = 'correct horse battery'
OPERATOR = 'ops@sparrow.example'
SECRET = 'test-secret-test-secret-test-secret-0123'


@pytest.fixture(autouse=True)
def admin_user(jobs_dir, monkeypatch):
    # Replaces conftest's fixture: no override, so tokens are really checked.
    monkeypatch.setenv('AGENT_SESSION_SECRET', SECRET)
    auth._failures.clear()
    yield


@pytest.fixture
def op():
    auth.create_operator(OPERATOR, PASSWORD)
    r = client.post('/agent/operator/login', json={'email': OPERATOR, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return {'Authorization': f"Bearer {r.json()['token']}"}


def create(op, name='Acme', admin='boss@acme.example', **extra):
    return client.post('/agent/operator/tenants', json={'name': name, 'adminEmail': admin, **extra}, headers=op)


def accept(token, name='Boss'):
    r = client.post('/agent/auth/signup', json={'token': token, 'name': name, 'password': PASSWORD})
    assert r.status_code == 201, r.text
    return r.json()


def sign_in(email):
    r = client.post('/agent/auth/login', json={'email': email, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return {'Authorization': f"Bearer {r.json()['token']}"}


def org(op, name):
    return next(t for t in client.get('/agent/operator/tenants', headers=op).json() if t['name'] == name)


# --- sign-in --------------------------------------------------------------------------------

def test_an_operator_signs_in_and_sees_who_they_are(op):
    me = client.get('/agent/operator/me', headers=op).json()['operator']
    assert me['email'] == OPERATOR and 'password_hash' not in me


def test_a_wrong_password_or_unknown_operator_is_refused():
    auth.create_operator(OPERATOR, PASSWORD)
    for email, password in ((OPERATOR, 'wrong password!'), ('nobody@sparrow.example', PASSWORD)):
        r = client.post('/agent/operator/login', json={'email': email, 'password': password})
        assert r.status_code == 401 and r.json()['detail'] == 'wrong email or password'


def test_operator_sign_in_is_rate_limited():
    auth.create_operator(OPERATOR, PASSWORD)
    for _ in range(auth.LOGIN_FAILURES):
        client.post('/agent/operator/login', json={'email': OPERATOR, 'password': 'wrong password!'})
    assert client.post('/agent/operator/login', json={'email': OPERATOR, 'password': PASSWORD}).status_code == 429


def test_a_user_is_not_an_operator_and_cannot_use_the_console(op):
    accept(create(op).json()['invitation']['token'])
    user = sign_in('boss@acme.example')
    # A user's password doesn't open the console, and a user's token is refused there.
    assert client.post('/agent/operator/login', json={'email': 'boss@acme.example', 'password': PASSWORD}).status_code == 401
    assert client.get('/agent/operator/tenants', headers=user).status_code == 401
    assert client.get('/agent/operator/tenants').status_code == 401


def test_an_operator_token_does_not_open_the_client_application(op):
    for path in ('/agent/auth/me', '/agent/users', '/agent/hazop/studies/s1/worksheet'):
        assert client.get(path, headers=op).status_code == 401


def test_an_operator_token_for_a_removed_operator_stops_working(op):
    with closing(sqlite3.connect(auth.accounts_db_path())) as conn, conn:
        conn.execute('DELETE FROM platform_operators')
    assert client.get('/agent/operator/me', headers=op).status_code == 401


# --- creating an organisation ---------------------------------------------------------------

def test_creating_an_organisation_sends_its_admin_an_invite_link(op):
    r = create(op, seats=5, region='in', contractEnd='2099-12-31', runLimit=10)
    assert r.status_code == 201, r.text
    tenant, invitation = r.json()['tenant'], r.json()['invitation']
    assert tenant | {'id': None, 'createdAt': None} == {
        'id': None, 'name': 'Acme', 'status': 'active', 'open': True, 'tier': 'pooled', 'region': 'in', 'seats': 5,
        'contractEnd': '2099-12-31', 'users': 0, 'admins': 0, 'pendingInvitations': 1, 'createdAt': None, 'createdBy': OPERATOR,
        'sharedKey': True, 'ownKeys': 0, 'runLimit': 10, 'runsUsed': 0}
    assert invitation['role'] == 'admin' and invitation['email'] == 'boss@acme.example'
    # The admin opens the link, picks a password and is an admin of Acme.
    assert client.post('/agent/invitations/check', json={'token': invitation['token']}).json() == {
        'email': 'boss@acme.example', 'role': 'admin', 'organisation': 'Acme'}
    accept(invitation['token'])
    me = client.get('/agent/auth/me', headers=sign_in('boss@acme.example')).json()['user']
    assert me['role'] == 'admin' and me['organisation']['name'] == 'Acme'
    assert org(op, 'Acme') | {'users': 1, 'admins': 1, 'pendingInvitations': 0} == org(op, 'Acme')


def test_with_grasim_set_up_no_admin_is_invited_here(op, monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.invalid/api')
    r = create(op)
    assert r.status_code == 201 and r.json()['invitation'] is None
    tenant = r.json()['tenant']
    assert tenant['admins'] is None and tenant['pendingInvitations'] == 0
    r = client.post(f"/agent/operator/tenants/{tenant['id']}/admin-invitations", json={'email': 'a@b.example'}, headers=op)
    assert r.status_code == 409 and r.json()['detail'] == 'people sign in through Grasim; make them an admin there'


def test_every_operator_action_is_recorded(op):
    tenant_id = create(op).json()['tenant']['id']
    client.patch(f'/agent/operator/tenants/{tenant_id}', json={'status': 'suspended'}, headers=op)
    with closing(sqlite3.connect(auth.accounts_db_path())) as conn:
        rows = conn.execute('SELECT e.action, o.email FROM operator_events e JOIN platform_operators o ON o.id = e.operator_id '
                            'WHERE e.tenant_id = ? ORDER BY e.at', (tenant_id,)).fetchall()
    assert rows == [('create', OPERATOR), ('update', OPERATOR)]


@pytest.mark.parametrize('body, status', [
    ({'name': ' ', 'adminEmail': 'a@b.example'}, 409),
    ({'name': 'X', 'adminEmail': 'not an email'}, 422),
    ({'name': 'X', 'adminEmail': 'a@b.example', 'seats': 0}, 422),
    ({'name': 'X', 'adminEmail': 'a@b.example', 'contractEnd': 'soon'}, 422),
])
def test_a_bad_organisation_is_refused(op, body, status):
    assert client.post('/agent/operator/tenants', json=body, headers=op).status_code == status
    assert client.get('/agent/operator/tenants', headers=op).json() == []


def test_names_are_unique_and_an_email_belongs_to_one_organisation(op):
    accept(create(op).json()['invitation']['token'])
    r = create(op, name='acme', admin='other@acme.example')
    assert r.status_code == 409 and 'already exists' in r.json()['detail']
    r = create(op, name='Zenith', admin='boss@acme.example')
    assert r.status_code == 409 and 'one organisation only' in r.json()['detail']
    assert [t['name'] for t in client.get('/agent/operator/tenants', headers=op).json()] == ['Acme']


def test_a_client_admin_still_cannot_invite_an_admin(op):
    accept(create(op).json()['invitation']['token'])
    r = client.post('/agent/invitations', json={'email': 'x@acme.example', 'role': 'admin'}, headers=sign_in('boss@acme.example'))
    assert r.status_code == 422


# --- looking after an organisation -----------------------------------------------------------

def test_suspending_ends_sessions_and_reactivating_lets_them_back(op):
    created = create(op).json()
    tenant_id = created['tenant']['id']
    accept(created['invitation']['token'])
    user = sign_in('boss@acme.example')
    r = client.patch(f'/agent/operator/tenants/{tenant_id}', json={'status': 'suspended'}, headers=op)
    assert r.json()['status'] == 'suspended' and r.json()['open'] is False
    assert client.get('/agent/auth/me', headers=user).status_code == 401
    client.patch(f'/agent/operator/tenants/{tenant_id}', json={'status': 'active'}, headers=op)
    assert client.get('/agent/auth/me', headers=user).status_code == 200


def test_seats_and_contract_end_can_be_set_and_cleared(op):
    tenant_id = create(op).json()['tenant']['id']
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    r = client.patch(f'/agent/operator/tenants/{tenant_id}', json={'seats': 3, 'contractEnd': yesterday}, headers=op).json()
    assert (r['seats'], r['contractEnd'], r['status'], r['open']) == (3, yesterday, 'active', False)
    r = client.patch(f'/agent/operator/tenants/{tenant_id}', json={'seats': None, 'contractEnd': None}, headers=op).json()
    assert (r['seats'], r['contractEnd'], r['open']) == (None, None, True)
    r = client.patch(f'/agent/operator/tenants/{tenant_id}', json={}, headers=op)
    assert r.status_code == 200 and r.json()['seats'] is None


@pytest.mark.parametrize('body', [{'status': None}, {'status': 'closed'}, {'seats': 0}])
def test_a_bad_change_is_refused(op, body):
    tenant_id = create(op).json()['tenant']['id']
    assert client.patch(f'/agent/operator/tenants/{tenant_id}', json=body, headers=op).status_code == 422


def test_an_unknown_organisation_is_404(op):
    assert client.patch('/agent/operator/tenants/nope', json={'status': 'suspended'}, headers=op).status_code == 404
    assert client.post('/agent/operator/tenants/nope/admin-invitations', json={'email': 'a@b.example'}, headers=op).status_code == 404


def test_a_new_admin_link_replaces_the_old_one(op):
    created = create(op).json()
    old = created['invitation']['token']
    r = client.post(f"/agent/operator/tenants/{created['tenant']['id']}/admin-invitations", json={'email': 'BOSS@acme.example'}, headers=op)
    assert r.status_code == 201
    assert client.post('/agent/invitations/check', json={'token': old}).status_code == 404
    accept(r.json()['token'])
    assert org(op, 'Acme')['admins'] == 1


def test_a_second_admin_needs_a_new_email_and_a_free_seat(op):
    acme = create(op, seats=1).json()
    accept(acme['invitation']['token'])
    zenith = create(op, name='Zenith', admin='boss@zenith.example').json()
    url = f"/agent/operator/tenants/{acme['tenant']['id']}/admin-invitations"
    r = client.post(url, json={'email': 'boss@acme.example'}, headers=op)
    assert r.status_code == 409 and r.json()['detail'].endswith(' here')
    accept(zenith['invitation']['token'], name='Zed')
    r = client.post(url, json={'email': 'boss@zenith.example'}, headers=op)
    assert r.status_code == 409 and 'another organisation' in r.json()['detail']
    r = client.post(url, json={'email': 'second@acme.example'}, headers=op)
    assert r.status_code == 409 and 'seats' in r.json()['detail']
    client.patch(f"/agent/operator/tenants/{acme['tenant']['id']}", json={'seats': 2}, headers=op)
    assert client.post(url, json={'email': 'second@acme.example'}, headers=op).status_code == 201


# --- the invitations table from phase 1 ----------------------------------------------------

PHASE_1_INVITATIONS = """
CREATE TABLE invitations (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
    email TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('member', 'viewer')),
    token_hash TEXT NOT NULL UNIQUE, invited_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    expires_at TEXT NOT NULL, used_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL);
"""


def test_a_phase_1_invitations_table_is_rebuilt_with_its_rows(op):
    path = auth.accounts_db_path()
    tenant_id = create(op).json()['tenant']['id']
    with closing(sqlite3.connect(path)) as conn, conn:  # put back a phase 1 table holding one member invitation
        conn.execute('DROP TABLE invitations')
        conn.executescript(PHASE_1_INVITATIONS)
        conn.execute("INSERT INTO invitations VALUES ('i1', ?, 'old@acme.example', 'member', 'h', NULL, '2999-01-01', NULL, NULL, '2024-01-01')", (tenant_id,))
    r = client.post(f'/agent/operator/tenants/{tenant_id}/admin-invitations', json={'email': 'boss@acme.example'}, headers=op)
    assert r.status_code == 201, r.text
    with closing(sqlite3.connect(path)) as conn:
        rows = conn.execute('SELECT id, email, role FROM invitations ORDER BY created_at').fetchall()
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'invitations_tenant'").fetchone()
    assert rows[0] == ('i1', 'old@acme.example', 'member') and rows[1][1:] == ('boss@acme.example', 'admin')


def test_run_limit_is_set_changed_and_cleared_with_runs_used_alongside(op):
    tenant_id = create(op, runLimit=10).json()['tenant']['id']
    url = f'/agent/operator/tenants/{tenant_id}'
    r = client.patch(url, json={'runLimit': 25}, headers=op)
    assert r.status_code == 200 and r.json()['runLimit'] == 25 and r.json()['runsUsed'] == 0
    assert client.patch(url, json={'runLimit': -1}, headers=op).status_code == 422
    assert client.patch(url, json={'runLimit': None}, headers=op).json()['runLimit'] is None
    assert client.patch(url, json={'runLimit': 0}, headers=op).json()['runLimit'] == 0


# --- search and sign-out ----------------------------------------------------------------------

def test_the_organisation_list_can_be_searched_by_name_or_region_on_the_server(op):
    create(op, name='Acme Chemicals', admin='a@acme.example', region='in')
    create(op, name='Zenith', admin='z@zenith.example', region='eu-west')
    names = lambda q: [t['name'] for t in client.get('/agent/operator/tenants', params={'q': q}, headers=op).json()]
    assert names('') == ['Acme Chemicals', 'Zenith']
    assert names('ACME') == ['Acme Chemicals']
    assert names('eu') == ['Zenith']
    assert names('100%') == [] and names('_') == []  # LIKE wildcards are plain text


def test_operator_sign_out_ends_that_token_but_a_new_sign_in_at_once_works(op):
    assert client.post('/agent/operator/logout', headers=op).status_code == 204
    assert client.get('/agent/operator/me', headers=op).status_code == 401
    r = client.post('/agent/operator/login', json={'email': OPERATOR, 'password': PASSWORD})
    fresh = {'Authorization': f"Bearer {r.json()['token']}"}
    assert client.get('/agent/operator/me', headers=fresh).status_code == 200


def test_user_sign_out_ends_that_token_but_a_new_sign_in_at_once_works(op):
    accept(create(op).json()['invitation']['token'])
    first = sign_in('boss@acme.example')
    assert client.post('/agent/auth/logout', headers=first).status_code == 204
    assert client.get('/agent/auth/me', headers=first).status_code == 401
    assert client.get('/agent/auth/me', headers=sign_in('boss@acme.example')).status_code == 200


def test_a_late_sign_out_does_not_end_a_newer_session(op):
    accept(create(op).json()['invitation']['token'])
    a, b = sign_in('boss@acme.example'), sign_in('boss@acme.example')  # B is issued before A's sign-out arrives
    assert client.post('/agent/auth/logout', headers=a).status_code == 204
    assert client.get('/agent/auth/me', headers=a).status_code == 401
    assert client.get('/agent/auth/me', headers=b).status_code == 200


def test_a_late_operator_sign_out_does_not_end_a_newer_session(op):
    r = client.post('/agent/operator/login', json={'email': OPERATOR, 'password': PASSWORD})
    b = {'Authorization': f"Bearer {r.json()['token']}"}
    assert client.post('/agent/operator/logout', headers=op).status_code == 204
    assert client.get('/agent/operator/me', headers=op).status_code == 401
    assert client.get('/agent/operator/me', headers=b).status_code == 200
