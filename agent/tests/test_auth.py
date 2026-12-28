"""Sign-in, invitations, signup and user management (auth.py), with the real token check."""
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from hazop_agent import auth, cli
from hazop_agent.server import app

client = TestClient(app)
PASSWORD = 'correct horse battery'


@pytest.fixture(autouse=True)
def admin_user(jobs_dir, monkeypatch):
    # Replaces conftest's fixture: no override here, so the token is really checked.
    monkeypatch.setenv('AGENT_SESSION_SECRET', 'test-secret-test-secret-test-secret-0123')
    auth._failures.clear()
    yield


def sign_in(email='boss@example.com'):
    r = client.post('/agent/auth/login', json={'email': email, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return {'Authorization': f"Bearer {r.json()['token']}"}


OPERATOR = 'ops@sparrow.example'


def make_org(name='Acme', admin='boss@example.com', **options):
    auth.create_operator(OPERATOR, PASSWORD)  # creates, or resets: either way it exists
    return auth.create_tenant(name, OPERATOR, admin, PASSWORD, **options)


@pytest.fixture
def admin():
    make_org()
    return sign_in()


def invite(admin, email='new@example.com', role='member'):
    r = client.post('/agent/invitations', json={'email': email, 'role': role}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def check(token):
    return client.post('/agent/invitations/check', json={'token': token})


def signup(token, name='New Person', password=PASSWORD):
    return client.post('/agent/auth/signup', json={'token': token, 'name': name, 'password': password})


def test_login_returns_a_token_that_current_user_accepts(admin):
    assert client.get('/agent/users', headers=admin).status_code == 200
    assert client.get('/agent/users').status_code == 401
    assert client.get('/agent/users', headers={'Authorization': 'Bearer garbage'}).status_code == 401


def test_me_reflects_the_database_on_every_call(admin):
    signup(invite(admin)['token'])
    member = sign_in('new@example.com')
    me = client.get('/agent/auth/me', headers=member).json()['user']
    assert me == {'id': mock_id(admin), 'email': 'new@example.com', 'name': 'New Person', 'role': 'member',
                  'organisation': {'id': me['organisation']['id'], 'name': 'Acme'}}
    assert client.get('/agent/auth/me').status_code == 401
    client.patch(f"/agent/users/{mock_id(admin)}", json={'role': 'viewer'}, headers=admin)
    assert client.get('/agent/auth/me', headers=member).json()['user']['role'] == 'viewer'
    client.delete(f"/agent/users/{mock_id(admin)}", headers=admin)
    assert client.get('/agent/auth/me', headers=member).status_code == 401


def mock_id(admin):
    return next(u['id'] for u in client.get('/agent/users', headers=admin).json() if u['email'] == 'new@example.com')


def test_a_removed_user_is_locked_out_at_once(admin):
    token = invite(admin)['token']
    assert signup(token).status_code == 201
    member = sign_in('new@example.com')
    (user,) = [u for u in client.get('/agent/users', headers=admin).json() if u['role'] == 'member']
    assert client.delete(f"/agent/users/{user['id']}", headers=admin).status_code == 204
    assert client.get('/agent/chat/t', headers=member).status_code == 401


def test_an_expired_session_is_refused(admin):
    import jwt
    (user,) = client.get('/agent/users', headers=admin).json()
    old = jwt.encode({'sub': user['id'], 'role': 'admin', 'exp': datetime.now(timezone.utc) - timedelta(seconds=5)},
                     auth._secret(), algorithm='HS256')
    assert client.get('/agent/users', headers={'Authorization': f'Bearer {old}'}).status_code == 401


def test_login_errors_are_identical_for_unknown_user_and_wrong_password(admin):
    wrong = client.post('/agent/auth/login', json={'email': 'boss@example.com', 'password': 'nope-nope-nope'})
    unknown = client.post('/agent/auth/login', json={'email': 'nobody@example.com', 'password': 'nope-nope-nope'})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json()) == (401, {'detail': 'wrong email or password'})


def test_repeated_failures_are_rate_limited_but_not_other_emails(admin):
    for _ in range(auth.LOGIN_FAILURES):
        assert client.post('/agent/auth/login', json={'email': 'boss@example.com', 'password': 'bad'}).status_code == 401
    # Even the right password is refused for now.
    assert client.post('/agent/auth/login', json={'email': 'boss@example.com', 'password': PASSWORD}).status_code == 429
    assert client.post('/agent/auth/login', json={'email': 'other@example.com', 'password': 'bad'}).status_code == 401


def test_parallel_wrong_guesses_cannot_slip_past_the_limit(admin):
    codes = []

    def guess():
        codes.append(client.post('/agent/auth/login', json={'email': 'boss@example.com', 'password': 'bad'}).status_code)

    threads = [threading.Thread(target=guess) for _ in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes.count(401) == auth.LOGIN_FAILURES and codes.count(429) == 30 - auth.LOGIN_FAILURES


def test_old_failures_are_pruned():
    auth._failures[('old@example.com', 'ip')] = [0.0]
    client.post('/agent/auth/login', json={'email': 'x@example.com', 'password': 'bad'})
    assert ('old@example.com', 'ip') not in auth._failures


def test_an_invitation_is_single_use(admin):
    token = invite(admin)['token']
    assert check(token).json() == {'email': 'new@example.com', 'role': 'member', 'organisation': 'Acme'}
    assert signup(token).status_code == 201
    assert signup(token, name='Someone else').status_code == 404
    assert check(token).status_code == 404
    assert sign_in('new@example.com')


def test_signup_takes_email_and_role_from_the_invite_and_cannot_choose_them(admin):
    token = invite(admin, role='viewer')['token']
    r = client.post('/agent/auth/signup', json={'token': token, 'name': 'V', 'password': 'a-long-password',
                                                'role': 'admin', 'email': 'boss2@example.com'})
    assert r.status_code == 201
    assert (r.json()['email'], r.json()['role']) == ('new@example.com', 'viewer')


def test_signup_needs_a_long_enough_password_and_keeps_the_invite_if_refused(admin):
    token = invite(admin)['token']
    assert signup(token, password='short').status_code == 422
    assert signup(token).status_code == 201


def test_an_expired_invitation_fails(admin):
    token = invite(admin)['token']
    with sqlite3.connect(auth.accounts_db_path()) as conn:
        conn.execute('UPDATE invitations SET expires_at = ?', ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
    assert check(token).status_code == 404
    assert signup(token).status_code == 404


def test_a_revoked_invitation_fails_and_pending_ones_are_listed(admin):
    first = invite(admin)
    token = first['token']
    assert [i['email'] for i in client.get('/agent/invitations', headers=admin).json()] == ['new@example.com']
    assert client.delete(f"/agent/invitations/{first['id']}", headers=admin).status_code == 204
    assert client.get('/agent/invitations', headers=admin).json() == []
    assert check(token).status_code == 404
    assert signup(token).status_code == 404


def test_only_the_token_hash_is_stored(admin):
    token = invite(admin)['token']
    with sqlite3.connect(auth.accounts_db_path()) as conn:
        (stored,) = conn.execute('SELECT token_hash FROM invitations').fetchone()
    assert stored != token and token not in stored


def test_inviting_an_existing_email_is_refused(admin):
    assert client.post('/agent/invitations', json={'email': 'BOSS@example.com', 'role': 'member'}, headers=admin).status_code == 409
    signup(invite(admin)['token'])
    assert client.post('/agent/invitations', json={'email': 'new@example.com', 'role': 'viewer'}, headers=admin).status_code == 409


def test_two_invites_for_one_email_make_one_user(admin):
    a, b = invite(admin)['token'], invite(admin)['token']
    assert signup(a).status_code == 201
    assert signup(b).status_code == 409
    # The refused signup did not spend its invite.
    with sqlite3.connect(auth.accounts_db_path()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM invitations WHERE used_at IS NULL').fetchone()[0] == 1


def test_non_admins_cannot_manage_invitations_or_users(admin):
    signup(invite(admin)['token'])
    member = sign_in('new@example.com')
    assert client.post('/agent/invitations', json={'email': 'x@example.com', 'role': 'member'}, headers=member).status_code == 403
    assert client.get('/agent/users', headers=member).status_code == 403


def test_the_last_admin_cannot_be_removed_or_demoted(admin):
    (me,) = client.get('/agent/users', headers=admin).json()
    assert client.patch(f"/agent/users/{me['id']}", json={'role': 'member'}, headers=admin).status_code == 409
    assert client.delete(f"/agent/users/{me['id']}", headers=admin).status_code == 409
    assert client.get('/agent/users', headers=admin).json()[0]['role'] == 'admin'
    # With a second admin (only the CLI can make one) either may go.
    auth.add_admin('Acme', 'second@example.com', PASSWORD)
    assert client.patch(f"/agent/users/{me['id']}", json={'role': 'viewer'}, headers=sign_in('second@example.com')).status_code == 200


def test_unknown_users_are_404(admin):
    assert client.patch('/agent/users/nope', json={'role': 'viewer'}, headers=admin).status_code == 404
    assert client.patch('/agent/users/nope', json={'name': 'X'}, headers=admin).status_code == 404
    assert client.delete('/agent/users/nope', headers=admin).status_code == 404


def test_roles_and_names_can_be_changed_but_never_to_admin(admin):
    signup(invite(admin)['token'])
    (user,) = [u for u in client.get('/agent/users', headers=admin).json() if u['role'] == 'member']
    url = f"/agent/users/{user['id']}"
    assert client.patch(url, json={'role': 'admin'}, headers=admin).status_code == 422
    assert client.patch(url, json={'role': 'viewer', 'name': 'Renamed'}, headers=admin).json()['role'] == 'viewer'


def test_no_route_can_create_an_admin(admin):
    # Admin is not an accepted role anywhere, and every account-creating route is covered above.
    assert client.post('/agent/invitations', json={'email': 'x@example.com', 'role': 'admin'}, headers=admin).status_code == 422
    schema = app.openapi()['components']['schemas']
    for name in ('InviteIn', 'UserPatch'):
        assert 'admin' not in str(schema[name]['properties']['role'])
    # signup and the CLI are the only code that inserts into users.
    writers = {c.endpoint.__name__ for c in iter_route_contexts(app.routes) if c.path.startswith('/agent')
               and c.endpoint.__module__ == auth.__name__ and c.methods & {'POST', 'PATCH', 'PUT'}}
    assert writers == {'login', 'logout', 'signup', 'check_invitation', 'create_invitation', 'update_user'}


def cli_passwords(monkeypatch, *passwords):
    """Answers getpass with each password twice (typed, then repeated)."""
    answers = iter([p for p in passwords for _ in range(2)])
    monkeypatch.setattr(cli.getpass, 'getpass', lambda prompt: next(answers))


def login_status(email, password):
    return client.post('/agent/auth/login', json={'email': email, 'password': password}).status_code


def test_cli_creates_operator_organisation_and_admins(monkeypatch, capsys):
    cli_passwords(monkeypatch, 'operator-password', 'first-password-1', 'second-password-2', 'third-password-3')
    assert cli.main(['create-operator', '--email', 'Ops@Sparrow.example']) == 0
    assert cli.main(['create-tenant', '--name', 'Acme', '--admin-email', 'Boss@Example.com', '--operator', 'ops@sparrow.example', '--seats', '5']) == 0
    assert login_status('boss@example.com', 'first-password-1') == 200
    # add-admin resets an existing admin's password, or adds a new admin
    assert cli.main(['add-admin', '--tenant', 'acme', '--email', 'boss@example.com']) == 0
    assert 'reset' in capsys.readouterr().out
    assert login_status('boss@example.com', 'first-password-1') == 401
    assert login_status('boss@example.com', 'second-password-2') == 200
    assert cli.main(['add-admin', '--tenant', 'Acme', '--email', 'deputy@example.com']) == 0
    assert login_status('deputy@example.com', 'third-password-3') == 200
    assert cli.main(['list-tenants']) == 0
    assert 'Acme' in capsys.readouterr().out
    # an operator is not a user: it can't sign in to the client application
    assert login_status('ops@sparrow.example', 'operator-password') == 401


def test_cli_refuses_bad_input(admin, monkeypatch, capsys):
    cli_passwords(monkeypatch, 'short')
    assert cli.main(['create-operator', '--email', 'x@sparrow.example']) == 1
    cli_passwords(monkeypatch, PASSWORD, PASSWORD, PASSWORD, PASSWORD)
    assert cli.main(['create-tenant', '--name', 'Beta', '--admin-email', 'b@beta.example', '--operator', 'nobody@sparrow.example']) == 1
    assert 'not a platform operator' in capsys.readouterr().out
    assert cli.main(['create-tenant', '--name', 'ACME', '--admin-email', 'b@beta.example', '--operator', OPERATOR]) == 1
    assert 'already exists' in capsys.readouterr().out
    signup(invite(admin)['token'])
    assert cli.main(['add-admin', '--tenant', 'Acme', '--email', 'new@example.com']) == 1
    assert 'not an admin' in capsys.readouterr().out
