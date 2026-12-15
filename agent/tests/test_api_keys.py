"""API keys per organisation (api_keys.py): the shared app key works for every organisation by
default; an operator can give one its own keys and switch the shared key off for it."""
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from hazop_agent import api_keys, auth
from hazop_agent.server import app

client = TestClient(app)
PASSWORD = 'correct horse battery'
OPERATOR = 'ops@sparrow.example'
SHARED = 'shared-app-key'


@pytest.fixture(autouse=True)
def admin_user(jobs_dir, monkeypatch):
    # Replaces conftest's fixture: no override, so tokens and keys are really checked.
    monkeypatch.setenv('AGENT_SESSION_SECRET', 'test-secret-test-secret-test-secret-0123')
    monkeypatch.setenv('AGENT_API_KEYS', SHARED)
    auth._failures.clear()
    yield


def key(value):
    return {'X-API-Key': value}


@pytest.fixture
def op():
    auth.create_operator(OPERATOR, PASSWORD)
    r = client.post('/agent/operator/login', json={'email': OPERATOR, 'password': PASSWORD}, headers=key(SHARED))
    assert r.status_code == 200, r.text
    return {'Authorization': f"Bearer {r.json()['token']}", **key(SHARED)}


def organisation(op, name, admin):
    r = client.post('/agent/operator/tenants', json={'name': name, 'adminEmail': admin}, headers=op)
    assert r.status_code == 201, r.text
    signup = client.post('/agent/auth/signup', json={'token': r.json()['invitation']['token'], 'name': 'Boss', 'password': PASSWORD},
                         headers=key(SHARED))
    assert signup.status_code == 201, signup.text
    return r.json()['tenant']['id']


def login(email, with_key):
    return client.post('/agent/auth/login', json={'email': email, 'password': PASSWORD}, headers=key(with_key))


def session(email, with_key):
    r = login(email, with_key)
    assert r.status_code == 200, r.text
    return r.json()['token']


def me(token, with_key):
    return client.get('/agent/auth/me', headers={'Authorization': f'Bearer {token}', **key(with_key)})


def make_key(op, tenant_id, name='ERP'):
    r = client.post(f'/agent/operator/tenants/{tenant_id}/api-keys', json={'name': name}, headers=op)
    assert r.status_code == 201, r.text
    return r.json()


def shared_key(op, tenant_id, on):
    return client.patch(f'/agent/operator/tenants/{tenant_id}', json={'sharedKey': on}, headers=op)


@pytest.fixture
def acme(op):
    return organisation(op, 'Acme', 'boss@acme.example')


# --- the default: one shared key for everyone ---------------------------------------------------

def test_every_organisation_uses_the_shared_key_by_default(op, acme):
    organisation(op, 'Globex', 'boss@globex.example')
    tenants = client.get('/agent/operator/tenants', headers=op).json()
    assert all(t['sharedKey'] and t['ownKeys'] == 0 for t in tenants)
    for email in ('boss@acme.example', 'boss@globex.example'):
        assert me(session(email, SHARED), SHARED).status_code == 200


def test_a_database_from_before_keys_gets_the_shared_key_on(jobs_dir):
    # A phase-1 tenants table, without shared_key: the upgrade adds it, switched on.
    path = auth.accounts_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE tenants (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, tier TEXT NOT NULL DEFAULT 'pooled', "
                     "region TEXT, seat_limit INTEGER, contract_end TEXT, status TEXT NOT NULL DEFAULT 'active', created_by TEXT, created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO tenants (id, name, created_at) VALUES ('t1', 'Old', '2026-01-01')")
        conn.commit()
    with closing(auth._connect()) as conn:
        assert conn.execute("SELECT shared_key FROM tenants WHERE id = 't1'").fetchone()[0] == 1


# --- an organisation's own keys -----------------------------------------------------------------

def test_a_key_is_shown_once_and_only_its_hash_is_kept(op, acme):
    made = make_key(op, acme)
    secret = made['secret']
    assert secret.startswith('inkl_') and made['key']['prefix'] == secret[:api_keys.SHOWN]
    listed = client.get(f'/agent/operator/tenants/{acme}/api-keys', headers=op).json()
    assert listed['sharedKey'] is True and [k['name'] for k in listed['keys']] == ['ERP']
    assert secret not in str(listed)
    with closing(auth._connect()) as conn:
        stored = [tuple(r) for r in conn.execute('SELECT * FROM tenant_api_keys')]
    assert secret not in str(stored)


def test_own_key_works_for_its_organisation_alongside_the_shared_key(op, acme):
    own = make_key(op, acme)['secret']
    token = session('boss@acme.example', own)
    assert me(token, own).status_code == 200
    assert me(token, SHARED).status_code == 200  # shared key still on for Acme


def test_own_key_is_refused_for_another_organisation(op, acme):
    organisation(op, 'Globex', 'boss@globex.example')
    acme_key = make_key(op, acme)['secret']
    globex = session('boss@globex.example', SHARED)
    r = me(globex, acme_key)
    # Looks exactly like a wrong key: nothing says the key belongs to someone else.
    assert r.status_code == 401 and r.json()['detail'] == 'missing or invalid API key'
    assert login('boss@globex.example', acme_key).status_code == 403


def test_an_unknown_or_revoked_own_key_is_refused(op, acme):
    made = make_key(op, acme)
    assert me(session('boss@acme.example', SHARED), 'inkl_not-a-real-key').status_code == 401
    assert client.delete(f"/agent/operator/tenants/{acme}/api-keys/{made['key']['id']}", headers=op).status_code == 204
    r = client.get('/agent/auth/me', headers=key(made['secret']))
    assert r.status_code == 401 and r.json()['detail'] == 'missing or invalid API key'


def test_own_key_is_refused_by_the_operator_console(op, acme):
    own = make_key(op, acme)['secret']
    r = client.get('/agent/operator/tenants', headers={**op, **key(own)})
    assert r.status_code == 401


def test_use_is_recorded(op, acme):
    made = make_key(op, acme)
    me(session('boss@acme.example', made['secret']), made['secret'])
    listed = client.get(f'/agent/operator/tenants/{acme}/api-keys', headers=op).json()['keys']
    assert listed[0]['lastUsedAt'] is not None


# --- switching the shared key off ---------------------------------------------------------------

def test_shared_key_cannot_be_switched_off_without_a_key_of_its_own(op, acme):
    r = shared_key(op, acme, False)
    assert r.status_code == 409 and 'make a key' in r.json()['detail']


def test_with_the_shared_key_off_only_its_own_key_works(op, acme):
    globex_id = organisation(op, 'Globex', 'boss@globex.example')
    own = make_key(op, acme)['secret']
    before = session('boss@acme.example', SHARED)
    r = shared_key(op, acme, False)
    assert r.status_code == 200 and r.json()['sharedKey'] is False
    # The shared key stops working for Acme at once, even for a session made before.
    assert me(before, SHARED).status_code == 401
    r = login('boss@acme.example', SHARED)
    assert r.status_code == 403 and 'its own API key' in r.json()['detail']
    assert me(session('boss@acme.example', own), own).status_code == 200
    # Other organisations are untouched.
    assert me(session('boss@globex.example', SHARED), SHARED).status_code == 200
    assert next(t for t in client.get('/agent/operator/tenants', headers=op).json() if t['id'] == globex_id)['sharedKey']
    # And back on.
    assert shared_key(op, acme, True).status_code == 200
    assert me(session('boss@acme.example', SHARED), SHARED).status_code == 200


def test_the_last_key_cannot_be_revoked_while_the_shared_key_is_off(op, acme):
    first, second = make_key(op, acme, 'one'), make_key(op, acme, 'two')
    shared_key(op, acme, False)
    url = f'/agent/operator/tenants/{acme}/api-keys'
    assert client.delete(f"{url}/{first['key']['id']}", headers=op).status_code == 204
    r = client.delete(f"{url}/{second['key']['id']}", headers=op)
    assert r.status_code == 409 and 'last key' in r.json()['detail']


def test_shared_key_off_applies_in_local_dev_without_shared_keys(op, acme, monkeypatch):
    own = make_key(op, acme)['secret']
    shared_key(op, acme, False)
    monkeypatch.delenv('AGENT_API_KEYS')
    # No shared keys configured: a request without a key gets past the app-key check,
    # but Acme still needs its own key.
    assert login('boss@acme.example', '').status_code == 403
    assert me(session('boss@acme.example', own), own).status_code == 200


def test_another_organisations_key_is_not_found_or_revoked_through_this_one(op, acme):
    globex = organisation(op, 'Globex', 'boss@globex.example')
    made = make_key(op, acme)
    assert client.delete(f"/agent/operator/tenants/{globex}/api-keys/{made['key']['id']}", headers=op).status_code == 404
    assert client.get(f'/agent/operator/tenants/{globex}/api-keys', headers=op).json()['keys'] == []


def test_key_actions_are_in_the_operator_log(op, acme):
    made = make_key(op, acme)
    client.delete(f"/agent/operator/tenants/{acme}/api-keys/{made['key']['id']}", headers=op)
    with closing(auth._connect()) as conn:
        actions = [r[0] for r in conn.execute('SELECT action FROM operator_events WHERE tenant_id = ? ORDER BY at', (acme,))]
        details = ' '.join(r[0] for r in conn.execute('SELECT detail FROM operator_events'))
    assert actions[-2:] == ['create-api-key', 'revoke-api-key']
    assert made['secret'] not in details
