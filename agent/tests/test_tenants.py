"""Organisations (tenants), phase 1 of the multi-tenant rollout: accounts belong to one
organisation, admins only see their own, suspension and seats, the move of the accounts
from before organisations existed, and every route resolving the caller's organisation."""
import contextvars
import sqlite3
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from hazop_agent import auth, operators, storage, tenancy, worksheets
from hazop_agent.pipeline import jobs
from hazop_agent.server import app

from .conftest import user_as

client = TestClient(app)
PASSWORD = 'correct horse battery'
OPERATOR = 'ops@sparrow.example'
SECRET = 'test-secret-test-secret-test-secret-0123'


@pytest.fixture(autouse=True)
def admin_user(jobs_dir, monkeypatch):
    # Replaces conftest's fixture: no override here, so the token is really checked.
    monkeypatch.setenv('AGENT_SESSION_SECRET', SECRET)
    auth._failures.clear()
    yield


def make_org(name, admin, **options):
    auth.create_operator(OPERATOR, PASSWORD)
    return auth.create_tenant(name, OPERATOR, admin, PASSWORD, **options)


def sign_in(email):
    r = client.post('/agent/auth/login', json={'email': email, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return {'Authorization': f"Bearer {r.json()['token']}"}


def invite(headers, email, role='member'):
    return client.post('/agent/invitations', json={'email': email, 'role': role}, headers=headers)


def join(headers, email, role='member'):
    r = invite(headers, email, role)
    assert r.status_code == 201, r.text
    assert client.post('/agent/auth/signup', json={'token': r.json()['token'], 'name': email.split('@')[0], 'password': PASSWORD}).status_code == 201
    return sign_in(email)


@pytest.fixture
def two_orgs():
    make_org('Acme', 'boss@acme.example')
    make_org('Zenith', 'boss@zenith.example')
    acme, zenith = sign_in('boss@acme.example'), sign_in('boss@zenith.example')
    join(acme, 'ravi@acme.example')
    join(zenith, 'priya@zenith.example')
    return acme, zenith


def ids(headers):
    return {u['email']: u['id'] for u in client.get('/agent/users', headers=headers).json()}


# --- isolation between organisations --------------------------------------------------------

def test_an_admin_sees_and_manages_only_their_own_organisation(two_orgs):
    acme, zenith = two_orgs
    assert set(ids(acme)) == {'boss@acme.example', 'ravi@acme.example'}
    assert set(ids(zenith)) == {'boss@zenith.example', 'priya@zenith.example'}
    priya = ids(zenith)['priya@zenith.example']
    # Another organisation's user answers 404, exactly like one that doesn't exist.
    assert client.patch(f'/agent/users/{priya}', json={'role': 'viewer'}, headers=acme).status_code == 404
    assert client.patch(f'/agent/users/{priya}', json={'name': 'Hacked'}, headers=acme).status_code == 404
    assert client.delete(f'/agent/users/{priya}', headers=acme).status_code == 404
    assert client.get('/agent/users', headers=zenith).json()[1]['name'] == 'priya'
    assert sign_in('priya@zenith.example')


def test_invitations_are_per_organisation(two_orgs):
    acme, zenith = two_orgs
    pending = invite(zenith, 'new@zenith.example').json()
    assert [i['email'] for i in client.get('/agent/invitations', headers=acme).json()] == []
    assert client.delete(f"/agent/invitations/{pending['id']}", headers=acme).status_code == 404
    assert client.post('/agent/invitations/check', json={'token': pending['token']}).json()['organisation'] == 'Zenith'


def test_inviting_an_email_from_another_organisation_is_refused_without_naming_it(two_orgs):
    acme, _ = two_orgs
    r = invite(acme, 'priya@zenith.example')
    assert r.status_code == 409
    assert 'Zenith' not in r.text
    # the same answer as for an email already in this organisation
    assert invite(acme, 'ravi@acme.example').json() == r.json()


def test_the_last_admin_rule_counts_only_the_organisations_own_admins(two_orgs):
    acme, _ = two_orgs
    boss = ids(acme)['boss@acme.example']
    # Zenith has an admin too, but Acme's only admin still can't step down.
    assert client.patch(f'/agent/users/{boss}', json={'role': 'member'}, headers=acme).status_code == 409


def test_a_token_is_bound_to_the_users_organisation(two_orgs):
    acme, zenith = two_orgs
    ravi = ids(acme)['ravi@acme.example']
    zenith_id = client.get('/agent/auth/me', headers=zenith).json()['user']['organisation']['id']
    now = datetime.now(timezone.utc)
    forged = jwt.encode({'sub': ravi, 'tid': zenith_id, 'role': 'admin', 'iat': now, 'exp': now + timedelta(hours=1)}, SECRET, algorithm='HS256')
    assert client.get('/agent/auth/me', headers={'Authorization': f'Bearer {forged}'}).status_code == 401
    # A token from before organisations existed has no tid and must sign in again.
    old = jwt.encode({'sub': ravi, 'role': 'member', 'iat': now, 'exp': now + timedelta(hours=1)}, SECRET, algorithm='HS256')
    assert client.get('/agent/auth/me', headers={'Authorization': f'Bearer {old}'}).status_code == 401


def test_me_and_login_name_the_organisation(two_orgs):
    acme, _ = two_orgs
    assert client.get('/agent/auth/me', headers=acme).json()['user']['organisation']['name'] == 'Acme'


# --- suspension, contract end and seats -----------------------------------------------------

def test_a_suspended_organisation_is_locked_out_at_once_and_can_come_back(two_orgs):
    acme, zenith = two_orgs
    pending = invite(acme, 'later@acme.example').json()
    auth.set_tenant_status('Acme', 'suspended')
    r = client.get('/agent/auth/me', headers=acme)
    assert r.status_code == 401 and 'suspended' in r.json()['detail']
    r = client.post('/agent/auth/login', json={'email': 'ravi@acme.example', 'password': PASSWORD})
    assert r.status_code == 403 and 'suspended' in r.json()['detail']
    # A wrong password still gets the ordinary answer: the suspension is only told to the account's owner.
    assert client.post('/agent/auth/login', json={'email': 'ravi@acme.example', 'password': 'wrong password!!'}).status_code == 401
    assert client.post('/agent/invitations/check', json={'token': pending['token']}).status_code == 404
    assert client.get('/agent/auth/me', headers=zenith).status_code == 200  # others are unaffected
    auth.set_tenant_status('Acme', 'active')
    assert client.get('/agent/auth/me', headers=acme).status_code == 200


def test_access_ends_after_the_contract_end_date():
    make_org('Acme', 'boss@acme.example', contract_end=date.today().isoformat())
    headers = sign_in('boss@acme.example')  # the last day still works
    with sqlite3.connect(auth.accounts_db_path()) as conn:
        conn.execute('UPDATE tenants SET contract_end = ?', ((date.today() - timedelta(days=1)).isoformat(),))
    assert client.get('/agent/auth/me', headers=headers).status_code == 401
    assert client.post('/agent/auth/login', json={'email': 'boss@acme.example', 'password': PASSWORD}).status_code == 403


def test_invitations_stop_at_the_seat_limit_and_revoking_frees_a_seat():
    make_org('Acme', 'boss@acme.example', seats=3)
    boss = sign_in('boss@acme.example')
    join(boss, 'one@acme.example')
    second = invite(boss, 'two@acme.example')
    assert second.status_code == 201
    full = invite(boss, 'three@acme.example')
    assert full.status_code == 409 and '3 seats' in full.json()['detail']
    assert invite(boss, 'two@acme.example').status_code == 201  # a fresh link for someone already invited takes no new seat
    assert client.delete(f"/agent/invitations/{second.json()['id']}", headers=boss).status_code == 204
    assert invite(boss, 'three@acme.example').status_code == 409  # the second link for two@ is still pending
    for pending in client.get('/agent/invitations', headers=boss).json():
        client.delete(f"/agent/invitations/{pending['id']}", headers=boss)
    assert invite(boss, 'three@acme.example').status_code == 201


def test_signup_is_refused_when_the_organisation_is_full():
    make_org('Acme', 'boss@acme.example', seats=2)
    boss = sign_in('boss@acme.example')
    token = invite(boss, 'one@acme.example').json()['token']
    with sqlite3.connect(auth.accounts_db_path()) as conn:  # an operator lowers the limit after the invite was sent
        conn.execute('UPDATE tenants SET seat_limit = 1')
    r = client.post('/agent/auth/signup', json={'token': token, 'name': 'One', 'password': PASSWORD})
    assert r.status_code == 409 and 'seats' in r.json()['detail']
    assert client.post('/agent/invitations/check', json={'token': token}).status_code == 200  # the invite was not spent


# --- operators and the CLI ------------------------------------------------------------------

def test_an_operator_email_can_also_be_a_users_email():
    make_org('Sparrow (internal)', OPERATOR)  # the operator is also an admin of the internal organisation
    assert sign_in(OPERATOR)


def test_one_email_belongs_to_one_organisation():
    make_org('Acme', 'boss@acme.example')
    with pytest.raises(ValueError, match='one organisation only'):
        make_org('Zenith', 'boss@acme.example')
    make_org('Zenith', 'boss@zenith.example')
    with pytest.raises(ValueError, match='one organisation only'):
        auth.add_admin('Zenith', 'boss@acme.example', PASSWORD)


def test_creating_an_organisation_needs_an_operator_and_a_new_name():
    auth.create_operator(OPERATOR, PASSWORD)
    with pytest.raises(ValueError, match='not a platform operator'):
        auth.create_tenant('Acme', 'someone@acme.example', 'boss@acme.example', PASSWORD)
    auth.create_tenant('Acme', OPERATOR, 'boss@acme.example', PASSWORD)
    with pytest.raises(ValueError, match='already exists'):
        auth.create_tenant('acme', OPERATOR, 'other@acme.example', PASSWORD)
    (acme,) = auth.list_tenants()
    assert (acme['name'], acme['users'], acme['status']) == ('Acme', 1, 'active')


# --- the move of the accounts from before organisations existed ----------------------------

LEGACY_SCHEMA = """
CREATE TABLE users (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'member', 'viewer')),
    password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE invitations (
    id TEXT PRIMARY KEY, email TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('member', 'viewer')),
    token_hash TEXT NOT NULL UNIQUE, invited_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    expires_at TEXT NOT NULL, used_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL);
CREATE TABLE comment_threads (
    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'comment',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')), resolved_by TEXT, resolved_at TEXT,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL, created_at TEXT NOT NULL);
CREATE TABLE comments (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES comment_threads(id) ON DELETE CASCADE,
    author_id TEXT REFERENCES users(id) ON DELETE SET NULL, body TEXT NOT NULL, created_at TEXT NOT NULL, edited_at TEXT);
CREATE TABLE comment_anchors (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES comment_threads(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, item_id TEXT NOT NULL, field TEXT, quote TEXT, quote_start INTEGER, quote_end INTEGER);
"""


@pytest.fixture
def legacy_db():
    # Where hazop.sqlite3 was before organisations: at the top of the data directory.
    path = jobs.data_root() / 'hazop.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_SCHEMA)
        conn.execute("INSERT INTO users VALUES ('u-admin', 'Boss@Example.com', 'Boss', 'admin', ?, '2026-01-01')", (auth.hash_password(PASSWORD),))
        conn.execute("INSERT INTO users VALUES ('u-member', 'ann@example.com', 'Ann', 'member', ?, '2026-01-02')", (auth.hash_password(PASSWORD),))
        conn.execute("INSERT INTO invitations VALUES ('i1', 'later@example.com', 'viewer', ?, 'u-admin', ?, NULL, NULL, '2026-01-03')",
                     (auth._hash_token('legacy-token'), future))
        conn.execute("INSERT INTO comment_threads VALUES ('t1', 'study', 'comment', 'open', NULL, NULL, 'u-member', '2026-01-04')")
        conn.execute("INSERT INTO comments VALUES ('c1', 't1', 'u-member', 'first', '2026-01-04', NULL)")
        conn.execute("INSERT INTO comments VALUES ('c2', 't1', 'u-admin', 'reply', '2026-01-05', NULL)")
        conn.execute("INSERT INTO comment_anchors VALUES ('a1', 't1', 'deviations', 'd1', NULL, NULL, NULL, NULL)")
    return path


def test_existing_accounts_move_into_sparrow_internal_once(legacy_db):
    boss = sign_in('boss@example.com')  # old password still works
    me = client.get('/agent/auth/me', headers=boss).json()['user']
    assert (me['id'], me['role'], me['organisation']['name']) == ('u-admin', 'admin', 'Sparrow (internal)')
    assert set(ids(boss)) == {'boss@example.com', 'ann@example.com'}
    assert [i['email'] for i in client.get('/agent/invitations', headers=boss).json()] == ['later@example.com']
    r = client.post('/agent/auth/signup', json={'token': 'legacy-token', 'name': 'Later', 'password': PASSWORD})
    assert r.status_code == 201
    # A second start does not import again.
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("INSERT INTO users VALUES ('u-late', 'late@example.com', 'Late', 'member', 'x', '2026-02-01')")
    assert 'late@example.com' not in ids(boss)
    assert [t['name'] for t in auth.list_tenants()] == ['Sparrow (internal)']


def test_existing_comments_keep_their_authors_after_the_move(legacy_db):
    storage.move_shared_data()  # what the server does when it starts
    legacy_db = worksheets.db_path_for(auth.list_tenants()[0]['id'])
    boss = sign_in('boss@example.com')
    (thread,) = client.get('/agent/hazop/studies/study/comments', headers=boss).json()['threads']
    assert thread['createdBy'] == {'id': 'u-member', 'name': 'Ann'}
    assert [(c['author']['name'], c['body']) for c in thread['comments']] == [('Ann', 'first'), ('Boss', 'reply')]
    with sqlite3.connect(legacy_db) as conn:
        for table in ('comment_threads', 'comments'):
            assert all(fk[2] != 'users' for fk in conn.execute(f'PRAGMA foreign_key_list({table})'))
        assert conn.execute('SELECT COUNT(*) FROM comment_anchors').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 2  # the old table stays as a backup
    # Removing Ann keeps her comments, shown as a removed user.
    assert client.delete('/agent/users/u-member', headers=boss).status_code == 204
    (thread,) = client.get('/agent/hazop/studies/study/comments', headers=boss).json()['threads']
    assert thread['createdBy'] == {'id': None, 'name': 'Removed user'}
    # Deleting the thread still cascades to its comments and anchors.
    assert client.delete('/agent/hazop/comment-threads/t1', headers=boss).status_code == 204
    with sqlite3.connect(legacy_db) as conn:
        assert conn.execute('SELECT COUNT(*) FROM comments').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM comment_anchors').fetchone()[0] == 0


def test_a_fresh_install_creates_no_organisation():
    assert auth.list_tenants() == []


# --- every request resolves its organisation ------------------------------------------------

OPEN_ROUTES = {'/agent/auth/login', '/agent/auth/signup', '/agent/invitations/check', '/agent/health', '/agent/operator/login',
               '/agent/docs', '/agent/docs/oauth2-redirect', '/agent/openapi.json'}


def _calls(dependant):
    yield dependant.call
    for d in dependant.dependencies:
        yield from _calls(d)


def test_every_route_goes_through_signed_in():
    routes = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith('/agent') and r.path not in OPEN_ROUTES]
    assert routes
    # The operator console's routes have their own sign-in instead (operators.current_operator).
    gate = lambda r: operators.current_operator if r.path.startswith('/agent/operator/') else auth.signed_in  # noqa: E731
    missing = [f'{sorted(r.methods)} {r.path}' for r in routes if gate(r) not in set(_calls(r.dependant))]
    assert missing == []


def test_bots_and_mcp_servers_are_switched_off(two_orgs):
    acme, _ = two_orgs
    for path in ('/agent/bots', '/agent/mcp-servers', '/agent/bots/hazop-lead'):
        assert client.get(path, headers=acme).status_code == 404


def test_the_organisation_reaches_async_and_sync_routes():
    probe = FastAPI()

    @probe.get('/async')
    async def async_route(user=Depends(auth.signed_in)):
        return tenancy.current_tenant_id()

    @probe.get('/sync')
    def sync_route(user=Depends(auth.signed_in)):  # runs in a worker thread
        return tenancy.current_tenant_id()

    probe.dependency_overrides[auth.current_user] = lambda: user_as('member', tenant_id='org-42')
    probe_client = TestClient(probe)
    assert probe_client.get('/async').json() == 'org-42'
    assert probe_client.get('/sync').json() == 'org-42'


def test_no_organisation_means_an_error_not_a_default():
    contextvars.Context().run(_no_organisation_set)


def _no_organisation_set():  # in a fresh context: this file's fixtures set the test organisation
    with pytest.raises(tenancy.NoTenant):
        tenancy.current_tenant_id()
    with tenancy.acting_for('org-1'):
        assert tenancy.current_tenant_id() == 'org-1'
        with tenancy.acting_for('org-2'):
            assert tenancy.current_tenant_id() == 'org-2'
        assert tenancy.current_tenant_id() == 'org-1'
    with pytest.raises(tenancy.NoTenant):
        tenancy.current_tenant_id()
