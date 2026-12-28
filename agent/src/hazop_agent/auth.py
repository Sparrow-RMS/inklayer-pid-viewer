"""Who is calling: organisations, users, roles, invitations and the session token.

Every user belongs to exactly one organisation (tenant), and an email belongs to
one user only. Organisations are created by the platform operators (Sparrow's
sales and ops people) in the operator console (operators.py) or from the CLI;
nothing in the client application can create, rename or remove one. Operators are
separate accounts (platform_operators), not members of any organisation, and cannot
sign in to the client application.

Roles inside an organisation: admin, member, viewer. Admins are only made by
operators: an admin invitation from the console, or the CLI (`create-tenant`,
`add-admin`). An admin's own invitations can only make members and viewers, and no
route here can promote anyone to admin. With Grasim set up, roles come from Grasim (below).

    POST   /agent/auth/login            {email, password} -> {token, user}   (open)
    POST   /agent/invitations/check     {token} -> {email, role, organisation}: is this invite link still valid?   (open)
    GET    /agent/auth/me               -> {user}: who the token belongs to  (any signed-in user)
    POST   /agent/auth/signup           {token, name, password}              (open, needs a valid invite)
    POST   /agent/invitations           {email, role} -> link token, shown once   (admin)
    GET    /agent/invitations           pending invitations                  (admin)
    DELETE /agent/invitations/{id}      revoke                               (admin)
    GET    /agent/users                 (admin)
    PATCH  /agent/users/{id}            {name?, role?}                       (admin)
    DELETE /agent/users/{id}            (admin)

Everything an admin manages is limited to the admin's own organisation: another
organisation's users and invitations answer 404, as if they did not exist.

The token is a JWT (12 h) sent as `Authorization: Bearer <token>`, carrying the
user (sub), role and organisation (tid); the app-level API key travels in
`X-API-Key` (access.py). The user and organisation are loaded from the database on
every request, so a role change, removal or suspension applies at once.
`signed_in` then sets the organisation for the rest of the request (tenancy.py).
The app key must also be one this organisation accepts: the shared one by default, or
one of its own (api_keys.py).

With Grasim set up (GRASIM_BASE_URL), only Grasim's people use the application: its frontend sends
the person's Grasim access token as that Bearer token. Our own login, signup and invitation check
answer 403 and our session tokens are refused (operators keep their own sign-in). The token is shown
to Grasim (GET /profile, asked again after a minute), which says who it is: the users row is
grasim-<their Grasim id>, in the organisation mapped to theirs (`map-grasim-organisation`). The role
is admin for a Grasim admin and viewer for everyone else, taken from that answer and kept in memory
with it; the row always stores viewer. Their accounts are managed in Grasim, not by the routes here.
A Grasim viewer who is an Owner of a Hazop may also make a member's changes on the drawing linked
to it, and on no other (may_edit).

Accounts live in their own database, accounts.sqlite3 at the top of the data
directory (ACCOUNTS_DB moves it), apart from the drawings and worksheets, which
move into a folder per organisation later. Accounts that were kept in
hazop.sqlite3 before organisations existed are moved, once, into the first
organisation, Sparrow (internal); the old tables are left in place as a backup.
"""
import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import access, api_keys, grasim, tenancy
from .grasim import accounts
from .grasim.client import GrasimError, SignInNeeded
from .pipeline import jobs

log = logging.getLogger(__name__)

SESSION_HOURS = 12
INVITE_DAYS = 7
MIN_PASSWORD = 10
LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
FIRST_TENANT = 'Sparrow (internal)'  # where the accounts from before organisations existed go

_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS platform_operators (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    tier TEXT NOT NULL DEFAULT 'pooled' CHECK (tier IN ('pooled', 'silo')), region TEXT,
    seat_limit INTEGER CHECK (seat_limit IS NULL OR seat_limit > 0), contract_end TEXT,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    created_by TEXT REFERENCES platform_operators(id) ON DELETE SET NULL, created_at TEXT NOT NULL,
    shared_key INTEGER NOT NULL DEFAULT 1,
    run_limit INTEGER CHECK (run_limit IS NULL OR run_limit >= 0));
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
    email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'member', 'viewer')),
    password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS users_tenant ON users (tenant_id);
{invitations}
CREATE INDEX IF NOT EXISTS invitations_tenant ON invitations (tenant_id);
CREATE TABLE IF NOT EXISTS operator_events (
    id TEXT PRIMARY KEY, operator_id TEXT REFERENCES platform_operators(id) ON DELETE SET NULL,
    tenant_id TEXT REFERENCES tenants(id), action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{{}}', at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage_records (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, at TEXT NOT NULL, feature TEXT NOT NULL, job_id TEXT,
    provider TEXT NOT NULL, model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0, cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL);
CREATE INDEX IF NOT EXISTS usage_tenant_at ON usage_records (tenant_id, at);
CREATE INDEX IF NOT EXISTS usage_at ON usage_records (at);
CREATE TABLE IF NOT EXISTS tenant_api_keys (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id), name TEXT NOT NULL,
    prefix TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
    created_by TEXT REFERENCES platform_operators(id) ON DELETE SET NULL, created_at TEXT NOT NULL,
    last_used_at TEXT, revoked_at TEXT);
CREATE INDEX IF NOT EXISTS api_keys_tenant ON tenant_api_keys (tenant_id);
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, job_id TEXT NOT NULL,
    user_id TEXT, at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed')), finished_at TEXT);
CREATE INDEX IF NOT EXISTS pipeline_runs_tenant ON pipeline_runs (tenant_id);
CREATE TABLE IF NOT EXISTS run_queue (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, job_id TEXT NOT NULL, file_name TEXT NOT NULL,
    max_nodes INTEGER, user_id TEXT, state TEXT NOT NULL CHECK (state IN ('queued', 'running')),
    created_at TEXT NOT NULL, started_at TEXT);
CREATE INDEX IF NOT EXISTS run_queue_tenant ON run_queue (tenant_id);
"""

# Admin invitations come only from operators (operators.py): an admin's own invitations
# make members and viewers (InviteIn), so no route in the client application makes an admin.
_INVITATIONS = """CREATE TABLE IF NOT EXISTS {name} (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
    email TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('admin', 'member', 'viewer')),
    token_hash TEXT NOT NULL UNIQUE, invited_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    operator_id TEXT REFERENCES platform_operators(id) ON DELETE SET NULL,
    expires_at TEXT NOT NULL, used_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL);"""
_INVITATION_COLUMNS = 'id, tenant_id, email, role, token_hash, invited_by, expires_at, used_at, revoked_at, created_at'
_SCHEMA = _SCHEMA.format(invitations=_INVITATIONS.format(name='invitations'))

# No ':' before the @: that is how a Grasim person's email is stored (_shown_email), which no account of ours may take.
EMAIL = r'^[^@\s:]+@[^@\s]+\.[^@\s]+$'


def accounts_db_path():
    # Read at call time, like jobs.data_root(), so tests can redirect it.
    return Path(os.environ.get('ACCOUNTS_DB') or jobs.data_root() / 'accounts.sqlite3')


def _connect():
    path = accounts_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.execute('PRAGMA foreign_keys = ON')
    _upgrade_invitations(conn)
    _upgrade_tenants(conn)
    _import_legacy_accounts(conn)
    return conn


def _upgrade_invitations(conn):
    """Rebuilds an invitations table from phase 1, which could not hold admin invitations
    (its CHECK allowed member and viewer only) and had no operator_id. Nothing references
    invitations, so the rebuild is a copy, a drop and a rename in one transaction."""
    def current():
        return conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'invitations'").fetchone()[0]
    if 'operator_id' in current():
        return
    conn.execute('BEGIN IMMEDIATE')
    try:
        if 'operator_id' not in current():  # another process may have done it meanwhile
            conn.execute(_INVITATIONS.format(name='invitations_rebuilt'))
            conn.execute(f'INSERT INTO invitations_rebuilt ({_INVITATION_COLUMNS}) SELECT {_INVITATION_COLUMNS} FROM invitations ORDER BY rowid')
            conn.execute('DROP TABLE invitations')
            conn.execute('ALTER TABLE invitations_rebuilt RENAME TO invitations')
            conn.execute('CREATE INDEX IF NOT EXISTS invitations_tenant ON invitations (tenant_id)')
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# Columns added to tenants after phase 1, with how an existing row starts out.
_TENANT_COLUMNS = {
    # Every organisation keeps working with the shared app key until an operator changes that (api_keys.py).
    'shared_key': 'INTEGER NOT NULL DEFAULT 1',
    # No run limit until an operator sets one (runs.py).
    'run_limit': 'INTEGER CHECK (run_limit IS NULL OR run_limit >= 0)',
}


def _upgrade_tenants(conn):
    """Adds the columns in _TENANT_COLUMNS to a database made before them."""
    columns = {r['name'] for r in conn.execute('PRAGMA table_info(tenants)')}
    for column, definition in _TENANT_COLUMNS.items():
        if column in columns:
            continue
        try:
            conn.execute(f'ALTER TABLE tenants ADD COLUMN {column} {definition}')
            conn.commit()
        except sqlite3.OperationalError as e:  # another process added it meanwhile
            if 'duplicate column' not in str(e):
                raise


def _now():
    return datetime.now(timezone.utc).isoformat()


def _email(value):
    return value.strip().lower()


# --- moving the accounts from before organisations existed -------------------

def _import_legacy_accounts(conn):
    """One-time move of the users and invitations kept in hazop.sqlite3 into the
    first organisation (FIRST_TENANT). Ids, roles and passwords are kept, so
    nobody signs up again; sessions from before the move must sign in again,
    because their token has no organisation. The old tables stay as a backup."""
    if conn.execute("SELECT 1 FROM meta WHERE key = 'legacy_import'").fetchone():
        return
    # Where hazop.sqlite3 was before each organisation had its own folder; storage.py moves it
    # into Sparrow (internal)'s folder, after this import has run.
    legacy = jobs.data_root() / 'hazop.sqlite3'
    users, invites = [], []
    if legacy.exists() and legacy.resolve() != accounts_db_path().resolve():
        with closing(sqlite3.connect(legacy.resolve().as_uri() + '?mode=ro', uri=True)) as old:
            old.row_factory = sqlite3.Row
            tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if 'users' in tables:
                users = old.execute('SELECT * FROM users ORDER BY created_at').fetchall()
            if 'invitations' in tables:
                invites = old.execute('SELECT * FROM invitations ORDER BY created_at').fetchall()
    conn.execute('BEGIN IMMEDIATE')  # two first requests at once: only one imports
    try:
        if conn.execute("SELECT 1 FROM meta WHERE key = 'legacy_import'").fetchone():
            conn.rollback()
            return
        if users or invites:
            tenant_id = _first_tenant(conn)
            for u in users:
                conn.execute('INSERT OR IGNORE INTO users (id, tenant_id, email, name, role, password_hash, created_at) VALUES (?,?,?,?,?,?,?)',
                             (u['id'], tenant_id, _email(u['email']), u['name'], u['role'], u['password_hash'], u['created_at']))
            known = {r[0] for r in conn.execute('SELECT id FROM users')}
            for i in invites:
                conn.execute('INSERT OR IGNORE INTO invitations (id, tenant_id, email, role, token_hash, invited_by, expires_at, used_at, revoked_at, created_at) '
                             'VALUES (?,?,?,?,?,?,?,?,?,?)',
                             (i['id'], tenant_id, i['email'], i['role'], i['token_hash'], i['invited_by'] if i['invited_by'] in known else None,
                              i['expires_at'], i['used_at'], i['revoked_at'], i['created_at']))
            log.warning('moved %d users and %d invitations from %s into the organisation %r', len(users), len(invites), legacy, FIRST_TENANT)
        conn.execute("INSERT INTO meta (key, value) VALUES ('legacy_import', ?)", (_now(),))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _first_tenant(conn):
    row = conn.execute('SELECT id FROM tenants WHERE name = ?', (FIRST_TENANT,)).fetchone()
    if row:
        return row['id']
    tenant_id = uuid.uuid4().hex
    conn.execute('INSERT INTO tenants (id, name, created_at) VALUES (?, ?, ?)', (tenant_id, FIRST_TENANT, _now()))
    return tenant_id


# --- passwords -------------------------------------------------------------

_SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f'scrypt${salt.hex()}${digest.hex()}'


def verify_password(password, stored):
    try:
        _, salt, digest = stored.split('$')
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except ValueError:
        return False


_DUMMY_HASH = hash_password('not-a-real-password')

# --- organisations ---------------------------------------------------------

CLOSED = "your organisation's access is suspended; contact your admin or Sparrow support"
OWN_KEY_NEEDED = "your organisation uses its own API key: sign in through your organisation's own app, or ask Sparrow support"


def _tenant_open(status, contract_end):
    """Active, and the contract (if it has an end date) runs to the end of that day."""
    return status == 'active' and (not contract_end or contract_end >= date.today().isoformat())


# A user row plus the organisation fields every check needs.
_USER_WITH_TENANT = ('SELECT u.id, u.tenant_id, u.email, u.name, u.role, u.password_hash, u.created_at, '
                     't.name AS tenant_name, t.status AS tenant_status, t.contract_end AS tenant_contract_end, '
                     't.shared_key AS tenant_shared_key '
                     'FROM users u JOIN tenants t ON t.id = u.tenant_id ')

# --- session token ---------------------------------------------------------

_random_secret = None


def _secret():
    global _random_secret
    configured = os.environ.get('AGENT_SESSION_SECRET')
    if configured:
        return configured
    if _random_secret is None:
        log.warning('AGENT_SESSION_SECRET is not set: using a random secret, so everyone is signed out when the server restarts')
        _random_secret = secrets.token_urlsafe(48)
    return _random_secret


def make_token(user):
    now = datetime.now(timezone.utc)
    # iat is a float (sub-second) so a sign-in right after a sign-out is told apart from the old token (revoke_sessions).
    claims = {'sub': user['id'], 'tid': user['tenant_id'], 'role': user['role'], 'iat': now.timestamp(), 'exp': now + timedelta(hours=SESSION_HOURS)}
    return jwt.encode(claims, _secret(), algorithm='HS256')


def presented_iat(request):
    """The iat of the bearer token a route's dependency has already verified."""
    token = request.headers['authorization'][7:].strip()
    return float(jwt.decode(token, options={'verify_signature': False}).get('iat', 0))


def revoke_sessions(account_id, iat):
    """Sign-out: the token with this iat, and every token this account (user or operator) was issued
    before it, stops working. The token's own iat, not the server's clock, so a slow sign-out that arrives
    after the next sign-in can't end the new session. Kept in meta as 'revoked:<id>' (the largest iat
    signed out), so no schema change."""
    with closing(_connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT value FROM meta WHERE key = ?', (f'revoked:{account_id}',)).fetchone()
        newest = max(iat, float(row['value'])) if row else iat
        conn.execute('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)', (f'revoked:{account_id}', repr(newest)))


def session_revoked(conn, account_id, claims):
    row = conn.execute('SELECT value FROM meta WHERE key = ?', (f'revoked:{account_id}',)).fetchone()
    return row is not None and float(claims.get('iat', 0)) <= float(row['value'])


def _shown_email(user):
    """A Grasim person's email is stored as '<user id>:<email>', so it never takes that address from our accounts."""
    return user['email'].removeprefix(f"{user['id']}:")


def _public(user):
    return {'id': user['id'], 'email': _shown_email(user), 'name': user['name'], 'role': user['role']}


def _with_organisation(user):
    return {**_public(user), 'organisation': {'id': user['tenant_id'], 'name': user['tenant_name']}}


def _unauthorized(detail='sign in required'):
    return HTTPException(401, detail, headers={'WWW-Authenticate': 'Bearer'})


GRASIM_CHECK_FAILED = 'Grasim could not check your sign-in. Try again.'


def _grasim_sign_in(token):
    """-> (user id, role, whether this token is new) for a Grasim access token, saving the person's users row.
    Grasim says whose token it is (/profile); it is never just decoded."""
    # One of our own API keys sent as the session token is refused here: keys are never sent to Grasim.
    if not token or not token.isascii() or api_keys.looks_like_own(token) or access.key_is_valid(token, access.api_keys()):
        raise _unauthorized('invalid or expired session')
    if known := accounts.known(token):
        return known
    try:
        person = accounts.profile(token)
    except SignInNeeded:
        raise _unauthorized('invalid or expired session') from None
    except GrasimError:  # a fixed text: an answer about a token may quote it
        raise HTTPException(502, GRASIM_CHECK_FAILED) from None
    person = person if isinstance(person, dict) else {}
    if type(person.get('id')) is not int:
        raise HTTPException(502, GRASIM_CHECK_FAILED)
    if person.get('isActive') is not True:
        raise HTTPException(403, 'your Grasim account is not active')
    account = person.get('account') or {}
    org_id = (account.get('organization') or {}).get('id')
    user_id = f"{accounts.PREFIX}{person['id']}"
    with closing(_connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        mapped = conn.execute('SELECT value FROM meta WHERE key = ?', (f'grasim_org:{org_id}',)).fetchone()
        if mapped is None:
            raise HTTPException(403, f'your Grasim organisation (id {org_id}) is not set up here; ask Sparrow support')
        email = f"{user_id}:{_email(str(person.get('email') or ''))}"
        name = ' '.join(filter(None, (account.get('firstName'), account.get('lastName'))))
        role = 'admin' if person.get('isAdmin') is True else 'viewer'
        # 'grasim' is no password hash, so no password ever signs in to this row. Its role is never read: always 'viewer'.
        conn.execute("INSERT INTO users (id, tenant_id, email, name, role, password_hash, created_at) VALUES (?,?,?,?,'viewer','grasim',?) "
                     'ON CONFLICT (id) DO UPDATE SET tenant_id = excluded.tenant_id, email = excluded.email, name = excluded.name, '
                     'role = excluded.role, password_hash = excluded.password_hash',
                     (user_id, mapped['value'], email, name, _now()))
    return user_id, role, accounts.remember(token, user_id, role)


def current_user(request: Request):
    """The signed-in user (a dict with tenant_id), or 401. Tests replace this with app.dependency_overrides.
    Routes depend on signed_in (below), which also sets the organisation for the request."""
    header = request.headers.get('authorization', '')
    if header[:7].lower() != 'bearer ':
        raise _unauthorized()
    token = header[7:].strip()
    claims, role, fresh = None, None, False
    try:
        # An operator's token (operators.py) carries aud='operator', which this refuses (no audience is expected here).
        claims = jwt.decode(token, _secret(), algorithms=['HS256'], options={'require': ['exp', 'sub', 'tid']})
        user_id = claims['sub']
    except (jwt.DecodeError, jwt.InvalidAlgorithmError):  # not signed by us: Grasim's, when Grasim is set up
        if not grasim.enabled():
            raise _unauthorized('invalid or expired session') from None
        user_id, role, fresh = _grasim_sign_in(token)
    except jwt.PyJWTError:  # signed by us but expired, or an operator's: never sent to Grasim
        raise _unauthorized('invalid or expired session') from None
    with closing(_connect()) as conn:
        row = conn.execute(_USER_WITH_TENANT + 'WHERE u.id = ?', (user_id,)).fetchone()
        revoked = claims is not None and session_revoked(conn, user_id, claims)
    # With Grasim set up no token of ours is taken; without it, none with a Grasim person's id is.
    if row is None or (claims and (row['tenant_id'] != claims['tid'] or revoked or grasim.enabled() or accounts.is_grasim(user_id))):
        raise _unauthorized('invalid or expired session')
    if not _tenant_open(row['tenant_status'], row['tenant_contract_end']):
        # 401, not 403: the session is over, so the viewer drops it and shows sign-in, which explains why.
        raise _unauthorized(CLOSED)
    if not api_keys.allows(request, row['tenant_id'], row['tenant_shared_key']):
        # Same words as access.py's refusal: an organisation's key used with another one's session
        # looks like a wrong key, and says nothing about the other organisation.
        raise HTTPException(401, 'missing or invalid API key', headers={'WWW-Authenticate': 'Bearer'})
    user = dict(row)
    if claims is None:
        user['role'] = role  # Grasim's word, never the stored one
    del user['password_hash']
    del user['tenant_shared_key']
    user['email'] = _shown_email(user)
    if fresh:
        from .grasim import sync  # it imports this module
        sync.resume(user['tenant_id'], user['id'])
    return user


async def signed_in(user=Depends(current_user)):
    """Route dependency: a signed-in user, with their organisation set for the rest of the request.
    Async on purpose: FastAPI runs async dependencies in the request's own context, so the
    organisation is visible to the route (and anything it starts); a sync one would lose it."""
    tenancy.bind(user['tenant_id'], user['id'])
    return user


def may_edit(user, study_id):
    """Whether this person may edit this drawing's worksheet: an admin or member may; a Grasim viewer only when the
    drawing is linked to a Hazop they are an Owner of, as Grasim says. Never yes on an error."""
    if user['role'] in ('admin', 'member'):
        return True
    if not (study_id and grasim.enabled() and accounts.is_grasim(user['id'])):
        return False
    from .grasim import sync  # it imports this module
    hazop_id = sync.hazop_of(study_id)
    if hazop_id is None:
        return False
    try:
        return accounts.owns(user['id'], hazop_id)
    except SignInNeeded as err:
        raise _unauthorized(str(err)) from None
    except GrasimError as err:
        if err.status in (403, 404):
            return False
        raise HTTPException(502, 'Grasim could not check your rights on this drawing. Try again.') from None


def _may(user, roles, request):
    """The user's role is listed, or members may do this and the person may edit the drawing it changes."""
    if user['role'] in roles:
        return True
    if 'member' not in roles or not accounts.is_grasim(user['id']):
        return False
    from .grasim import sync  # it imports this module
    return may_edit(user, sync.study_of(request.scope['path']))


def require(*roles):
    """Route dependency: the signed-in user must have one of these roles (or be the drawing's Owner, see _may)."""
    def check(request: Request, user=Depends(signed_in)):
        if not _may(user, roles, request):
            raise HTTPException(403, f"your role ({user['role']}) can't do this")
        return user
    return check


def writes_need(*roles):
    """Router dependency: reads (GET/HEAD) for any signed-in user, everything else as in require."""
    def check(request: Request, user=Depends(signed_in)):
        if request.method not in ('GET', 'HEAD') and not _may(user, roles, request):
            raise HTTPException(403, f"your role ({user['role']}) can't do this")
        return user
    return check


MANAGED_IN_GRASIM = 'accounts are managed in Grasim'


def _refuse_grasim_person(user_id):
    if accounts.is_grasim(user_id):
        raise HTTPException(403, MANAGED_IN_GRASIM)


def local_admin(admin=Depends(require('admin'))):
    """An admin with one of our own accounts: Grasim's people are listed, invited, changed and removed in Grasim."""
    _refuse_grasim_person(admin['id'])
    return admin


def people(ids, tenant_id):
    """{user id: {name, role}} for those of these ids that are users of this organisation.
    Ids missing from the result belong to removed accounts. With Grasim set up the role is None:
    Grasim is asked about the person signed in only."""
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    with closing(_connect()) as conn:
        rows = conn.execute(f"SELECT id, name, role FROM users WHERE tenant_id = ? AND id IN ({','.join('?' * len(ids))})", [tenant_id, *ids]).fetchall()
    return {r['id']: {'name': r['name'], 'role': None if grasim.enabled() else r['role']} for r in rows}


# --- routes ----------------------------------------------------------------

router = APIRouter(prefix='/agent')

# (email, ip) -> times of recent failed logins. shortcut: in memory, per process; use a shared store if the agent runs as several workers.
_failures = {}
_failures_lock = threading.Lock()


class LoginIn(BaseModel):
    email: str
    password: str


class CheckIn(BaseModel):
    token: str


class SignupIn(BaseModel):
    token: str
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD, max_length=1000)


class InviteIn(BaseModel):
    email: str = Field(pattern=EMAIL, max_length=320)
    role: Literal['member', 'viewer']


class UserPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    role: Literal['member', 'viewer'] | None = None


@router.get('/auth/me')
def me(user=Depends(signed_in)):
    return {'user': _with_organisation(user)}


def count_attempt(key):
    """Records a sign-in attempt (key: who and from where), or 429 if there were too many failed ones lately.
    Counted and recorded in one step, before the slow password check, so parallel guesses can't all slip under the limit."""
    now = time.monotonic()
    with _failures_lock:
        for k in [k for k, times in _failures.items() if now - times[-1] >= LOGIN_WINDOW_SECONDS]:
            del _failures[k]
        recent = [t for t in _failures.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
        if len(recent) >= LOGIN_FAILURES:
            _failures[key] = recent
            raise HTTPException(429, 'too many failed sign-in attempts; try again later')
        _failures[key] = recent + [now]


def attempt_succeeded(key):
    with _failures_lock:
        _failures.pop(key, None)


def password_matches(password, row):
    """Always hashes once, so an unknown email (row None) takes as long as a wrong password."""
    return verify_password(password, row['password_hash'] if row else _DUMMY_HASH) and row is not None


@router.post('/auth/logout', status_code=204)
def logout(request: Request, user=Depends(current_user)):
    if accounts.is_grasim(user['id']):  # the token is Grasim's to end; we only stop holding it
        accounts.forget(request.headers['authorization'][7:].strip())
        return
    revoke_sessions(user['id'], presented_iat(request))


def our_sign_in():
    """Refuses our own email and password sign-in, and the invitations to it, when Grasim is set up."""
    if grasim.enabled():
        raise HTTPException(403, 'sign in through Grasim')


@router.post('/auth/login', dependencies=[Depends(our_sign_in)])
def login(body: LoginIn, request: Request):
    email = _email(body.email)
    key = (email, request.client.host if request.client else '')
    count_attempt(key)
    with closing(_connect()) as conn:
        user = conn.execute(_USER_WITH_TENANT + 'WHERE u.email = ?', (email,)).fetchone()
    if not password_matches(body.password, user):
        raise HTTPException(401, 'wrong email or password')
    attempt_succeeded(key)
    # Checked after the password, so a suspension is only revealed to the account's owner.
    if not _tenant_open(user['tenant_status'], user['tenant_contract_end']):
        raise HTTPException(403, CLOSED)
    if not api_keys.allows(request, user['tenant_id'], user['tenant_shared_key']):
        raise HTTPException(403, OWN_KEY_NEEDED)
    return {'token': make_token(user), 'user': _with_organisation(user)}


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _valid_invite(conn, token):
    return conn.execute('SELECT i.*, t.name AS tenant_name, t.status AS tenant_status, t.contract_end AS tenant_contract_end, t.seat_limit '
                        'FROM invitations i JOIN tenants t ON t.id = i.tenant_id '
                        'WHERE i.token_hash = ? AND i.used_at IS NULL AND i.revoked_at IS NULL AND i.expires_at > ?',
                        (_hash_token(token), _now())).fetchone()


INVALID_INVITE = 'this invite is not valid any more; ask your admin for a new one'
CANNOT_INVITE = "this email can't be invited: it may already have an account. Ask the person to sign in, or contact Sparrow support"


def issue_invitation(conn, tenant_id, email, role, invited_by=None, operator_id=None):
    """Inserts an invitation, inside the caller's transaction, and returns it with its token:
    the only time the token is seen, since only its hash is stored."""
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)
    invite_id = uuid.uuid4().hex
    conn.execute('INSERT INTO invitations (id, tenant_id, email, role, token_hash, invited_by, operator_id, expires_at, created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                 (invite_id, tenant_id, email, role, _hash_token(token), invited_by, operator_id, expires.isoformat(), _now()))
    return {'id': invite_id, 'email': email, 'role': role, 'token': token, 'expiresAt': expires.isoformat()}


def pending_invite(conn, tenant_id, email):
    return conn.execute('SELECT 1 FROM invitations WHERE tenant_id = ? AND email = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?',
                        (tenant_id, email, _now())).fetchone()


def seats_used(conn, tenant_id, pending_invites=True):
    # Grasim people are not invited here and take no seat.
    used = conn.execute('SELECT COUNT(*) FROM users WHERE tenant_id = ? AND id NOT LIKE ?', (tenant_id, accounts.PREFIX + '%')).fetchone()[0]
    if pending_invites:
        used += conn.execute('SELECT COUNT(DISTINCT email) FROM invitations WHERE tenant_id = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?',
                             (tenant_id, _now())).fetchone()[0]
    return used


# POST with the token in the body, so it never lands in an access log as part of a URL.
@router.post('/invitations/check', dependencies=[Depends(our_sign_in)])
def check_invitation(body: CheckIn):
    with closing(_connect()) as conn:
        invite = _valid_invite(conn, body.token)
    if invite is None or not _tenant_open(invite['tenant_status'], invite['tenant_contract_end']):
        raise HTTPException(404, INVALID_INVITE)
    return {'email': invite['email'], 'role': invite['role'], 'organisation': invite['tenant_name']}


@router.post('/auth/signup', status_code=201, dependencies=[Depends(our_sign_in)])
def signup(body: SignupIn):
    with closing(_connect()) as conn:
        try:
            with conn:  # one transaction: the invite is only spent if the user is created
                conn.execute('BEGIN IMMEDIATE')  # seats are counted and taken under one lock
                invite = _valid_invite(conn, body.token)
                if invite is None or not _tenant_open(invite['tenant_status'], invite['tenant_contract_end']):
                    raise HTTPException(404, INVALID_INVITE)
                if invite['seat_limit'] and seats_used(conn, invite['tenant_id'], pending_invites=False) >= invite['seat_limit']:
                    raise HTTPException(409, 'your organisation has no free seats; ask your admin')
                conn.execute('UPDATE invitations SET used_at = ? WHERE id = ?', (_now(), invite['id']))
                user = {'id': uuid.uuid4().hex, 'tenant_id': invite['tenant_id'], 'email': invite['email'], 'name': body.name.strip(), 'role': invite['role']}
                conn.execute('INSERT INTO users (id, tenant_id, email, name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                             (user['id'], user['tenant_id'], user['email'], user['name'], user['role'], hash_password(body.password), _now()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'an account with this email already exists') from None
    return _public(user)


@router.post('/invitations', status_code=201)
def create_invitation(body: InviteIn, admin=Depends(local_admin)):
    email = _email(body.email)
    with closing(_connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        # The same answer whichever organisation the email is in, so it names none.
        if conn.execute('SELECT 1 FROM users WHERE email = ?', (email,)).fetchone():
            raise HTTPException(409, CANNOT_INVITE)
        limit = conn.execute('SELECT seat_limit FROM tenants WHERE id = ?', (admin['tenant_id'],)).fetchone()['seat_limit']
        if limit and not pending_invite(conn, admin['tenant_id'], email) and seats_used(conn, admin['tenant_id']) >= limit:
            raise HTTPException(409, f'all {limit} seats are taken by users or pending invitations; revoke an invitation or remove a user first')
        return issue_invitation(conn, admin['tenant_id'], email, body.role, invited_by=admin['id'])


@router.get('/invitations')
def list_invitations(admin=Depends(local_admin)):
    with closing(_connect()) as conn:
        rows = conn.execute('SELECT id, email, role, expires_at, created_at FROM invitations '
                            'WHERE tenant_id = ? AND used_at IS NULL AND revoked_at IS NULL ORDER BY created_at DESC', (admin['tenant_id'],)).fetchall()
    return [{'id': r['id'], 'email': r['email'], 'role': r['role'], 'expiresAt': r['expires_at'], 'createdAt': r['created_at']} for r in rows]


@router.delete('/invitations/{invite_id}', status_code=204)
def revoke_invitation(invite_id: str, admin=Depends(local_admin)):
    with closing(_connect()) as conn, conn:
        revoked = conn.execute('UPDATE invitations SET revoked_at = ? WHERE id = ? AND tenant_id = ? AND used_at IS NULL AND revoked_at IS NULL',
                               (_now(), invite_id, admin['tenant_id']))
    if revoked.rowcount != 1:
        raise HTTPException(404, 'no pending invitation with this id')


@router.get('/users')
def list_users(admin=Depends(local_admin)):
    with closing(_connect()) as conn:
        rows = conn.execute('SELECT * FROM users WHERE tenant_id = ? ORDER BY created_at', (admin['tenant_id'],)).fetchall()
    return [{**_public(r), 'createdAt': r['created_at']} for r in rows]


# Matches unless the user is the organisation's only admin left, in one statement so two requests can't each remove "the other" admin.
_NOT_LAST_ADMIN = "AND (role != 'admin' OR (SELECT COUNT(*) FROM users AS a WHERE a.role = 'admin' AND a.tenant_id = ?) > 1)"


def _refused_or_missing(conn, user_id, tenant_id):
    if conn.execute('SELECT 1 FROM users WHERE id = ? AND tenant_id = ?', (user_id, tenant_id)).fetchone() is None:
        return HTTPException(404, 'no user with this id')
    return HTTPException(409, 'there must be at least one admin')


@router.patch('/users/{user_id}')
def update_user(user_id: str, patch: UserPatch, admin=Depends(local_admin)):
    _refuse_grasim_person(user_id)
    tid = admin['tenant_id']
    with closing(_connect()) as conn:
        with conn:
            if patch.name is not None:
                conn.execute('UPDATE users SET name = ? WHERE id = ? AND tenant_id = ?', (patch.name.strip(), user_id, tid))
            if patch.role is not None and conn.execute(f'UPDATE users SET role = ? WHERE id = ? AND tenant_id = ? {_NOT_LAST_ADMIN}',
                                                       (patch.role, user_id, tid, tid)).rowcount != 1:
                raise _refused_or_missing(conn, user_id, tid)
        row = conn.execute('SELECT * FROM users WHERE id = ? AND tenant_id = ?', (user_id, tid)).fetchone()
    if row is None:
        raise HTTPException(404, 'no user with this id')
    return _public(row)


@router.delete('/users/{user_id}', status_code=204)
def delete_user(user_id: str, admin=Depends(local_admin)):
    _refuse_grasim_person(user_id)
    tid = admin['tenant_id']
    with closing(_connect()) as conn:
        with conn:
            removed = conn.execute(f'DELETE FROM users WHERE id = ? AND tenant_id = ? {_NOT_LAST_ADMIN}', (user_id, tid, tid))
        if removed.rowcount != 1:
            raise _refused_or_missing(conn, user_id, tid)


# --- CLI (platform operators) ------------------------------------------------

def _check_new_account(email, password):
    email = _email(email)
    if not re.match(EMAIL, email):
        raise ValueError(f'{email!r} is not an email address')
    if len(password) < MIN_PASSWORD:
        raise ValueError(f'the password needs at least {MIN_PASSWORD} characters')
    return email


def _tenant_by_name(conn, name):
    row = conn.execute('SELECT * FROM tenants WHERE name = ?', (name.strip(),)).fetchone()
    if row is None:
        raise ValueError(f'no organisation named {name!r}; `hazop-agent list-tenants` shows them')
    return row


def map_grasim_organisation(org_id, tenant_name):
    """People of this Grasim organisation sign in to this one of ours (meta key grasim_org:<id>)."""
    with closing(_connect()) as conn, conn:
        conn.execute('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)',
                     (f'grasim_org:{org_id}', _tenant_by_name(conn, tenant_name)['id']))


def create_operator(email, password):
    """Creates a platform operator, or resets the password if one exists. Returns 'created' or 'reset'.
    An operator's email may also be a user's: they are separate accounts."""
    email = _check_new_account(email, password)
    with closing(_connect()) as conn, conn:
        if conn.execute('SELECT 1 FROM platform_operators WHERE email = ?', (email,)).fetchone():
            conn.execute('UPDATE platform_operators SET password_hash = ? WHERE email = ?', (hash_password(password), email))
            return 'reset'
        conn.execute('INSERT INTO platform_operators (id, email, name, password_hash, created_at) VALUES (?, ?, ?, ?, ?)',
                     (uuid.uuid4().hex, email, email.split('@')[0], hash_password(password), _now()))
        return 'created'


def insert_tenant(conn, name, admin_email, operator_id, seats=None, region=None, tier='pooled', contract_end=None, run_limit=None):
    """Checks and inserts an organisation, inside the caller's transaction (the CLI's create_tenant and
    the operator console share it). admin_email is its first admin's, which must not have an account yet.
    Returns the new organisation's id; raises ValueError with a message for the operator."""
    name = (name or '').strip()
    if not name:
        raise ValueError('the organisation needs a name')
    if len(name) > 200:
        raise ValueError('the name is longer than 200 characters')
    if seats is not None and seats < 1:
        raise ValueError('seats must be at least 1')
    if run_limit is not None and run_limit < 0:
        raise ValueError('the run limit cannot be negative')
    if contract_end:
        contract_end = date.fromisoformat(str(contract_end)).isoformat()
    if tier not in ('pooled', 'silo'):
        raise ValueError("tier is 'pooled' or 'silo'")
    if conn.execute('SELECT 1 FROM tenants WHERE name = ?', (name,)).fetchone():
        raise ValueError(f'an organisation named {name!r} already exists')
    if conn.execute('SELECT 1 FROM users WHERE email = ?', (admin_email,)).fetchone():
        raise ValueError(f'{admin_email} already has an account; an email belongs to one organisation only')
    tenant_id = uuid.uuid4().hex
    conn.execute('INSERT INTO tenants (id, name, tier, region, seat_limit, contract_end, run_limit, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                 (tenant_id, name, tier, region or None, seats, contract_end, run_limit, operator_id, _now()))
    return tenant_id


def create_tenant(name, operator_email, admin_email, admin_password, seats=None, region=None, tier='pooled', contract_end=None):
    """Creates an organisation and its first admin, recorded as created by this operator. Returns the organisation's id."""
    admin_email = _check_new_account(admin_email, admin_password)
    with closing(_connect()) as conn, conn:
        operator = conn.execute('SELECT id FROM platform_operators WHERE email = ?', (_email(operator_email),)).fetchone()
        if operator is None:
            raise ValueError(f'{operator_email} is not a platform operator; `hazop-agent create-operator` makes one')
        tenant_id = insert_tenant(conn, name, admin_email, operator['id'], seats=seats, region=region, tier=tier, contract_end=contract_end)
        conn.execute('INSERT INTO users (id, tenant_id, email, name, role, password_hash, created_at) VALUES (?,?,?,?,?,?,?)',
                     (uuid.uuid4().hex, tenant_id, admin_email, admin_email.split('@')[0], 'admin', hash_password(admin_password), _now()))
        return tenant_id


def add_admin(tenant_name, email, password):
    """Adds an admin to an organisation, or resets the password of one of its admins. Returns 'created' or 'reset'."""
    email = _check_new_account(email, password)
    with closing(_connect()) as conn, conn:
        tenant = _tenant_by_name(conn, tenant_name)
        row = conn.execute('SELECT tenant_id, role FROM users WHERE email = ?', (email,)).fetchone()
        if row and row['tenant_id'] != tenant['id']:
            raise ValueError(f'{email} belongs to another organisation; an email belongs to one organisation only')
        if row and row['role'] != 'admin':
            raise ValueError(f'{email} is already a {row["role"]}, not an admin')
        if row:
            conn.execute('UPDATE users SET password_hash = ? WHERE email = ?', (hash_password(password), email))
            return 'reset'
        conn.execute('INSERT INTO users (id, tenant_id, email, name, role, password_hash, created_at) VALUES (?,?,?,?,?,?,?)',
                     (uuid.uuid4().hex, tenant['id'], email, email.split('@')[0], 'admin', hash_password(password), _now()))
        return 'created'


def set_tenant_status(tenant_name, status):
    """Suspends an organisation (its users can't sign in; their sessions end at once; data is kept) or makes it active again."""
    if status not in ('active', 'suspended'):
        raise ValueError("status is 'active' or 'suspended'")
    with closing(_connect()) as conn, conn:
        tenant = _tenant_by_name(conn, tenant_name)
        conn.execute('UPDATE tenants SET status = ? WHERE id = ?', (status, tenant['id']))


def list_tenants():
    with closing(_connect()) as conn:
        rows = conn.execute('SELECT t.*, (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id) AS users FROM tenants t ORDER BY t.created_at').fetchall()
    return [dict(r) for r in rows]
