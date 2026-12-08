"""Who is calling: users, roles, invitations and the session token.

Roles: admin, member, viewer. The only way to get an admin is the CLI
(`hazop-agent create-admin --email ...`); invitations can only make members and
viewers, and no route here can promote anyone to admin.

    POST   /agent/auth/login            {email, password} -> {token, user}   (open)
    POST   /agent/invitations/check     {token} -> {email, role}: is this invite link still valid?   (open)
    GET    /agent/auth/me               -> {user}: who the token belongs to  (any signed-in user)
    POST   /agent/auth/signup           {token, name, password}              (open, needs a valid invite)
    POST   /agent/invitations           {email, role} -> link token, shown once   (admin)
    GET    /agent/invitations           pending invitations                  (admin)
    DELETE /agent/invitations/{id}      revoke                               (admin)
    GET    /agent/users                 (admin)
    PATCH  /agent/users/{id}            {name?, role?}                       (admin)
    DELETE /agent/users/{id}            (admin)

The token is a JWT (12 h) sent as `Authorization: Bearer <token>`; the app-level
API key travels in `X-API-Key` (access.py). The user is loaded from the database
on every request, so a role change or removal applies at once.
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
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SESSION_HOURS = 12
INVITE_DAYS = 7
MIN_PASSWORD = 10
LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60

_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'member', 'viewer')),
    password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invitations (
    id TEXT PRIMARY KEY, email TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('member', 'viewer')),
    token_hash TEXT NOT NULL UNIQUE, invited_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    expires_at TEXT NOT NULL, used_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL);
"""

EMAIL = r'^[^@\s]+@[^@\s]+\.[^@\s]+$'


def _connect():
    # Same database file as the worksheets. Imported here because worksheets.py imports this module.
    from .worksheets import db_path
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def _now():
    return datetime.now(timezone.utc).isoformat()


def _email(value):
    return value.strip().lower()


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
    claims = {'sub': user['id'], 'role': user['role'], 'iat': now, 'exp': now + timedelta(hours=SESSION_HOURS)}
    return jwt.encode(claims, _secret(), algorithm='HS256')


def _public(user):
    return {'id': user['id'], 'email': user['email'], 'name': user['name'], 'role': user['role']}


def _unauthorized(detail='sign in required'):
    return HTTPException(401, detail, headers={'WWW-Authenticate': 'Bearer'})


def current_user(request: Request):
    """The signed-in user (a dict), or 401. Tests replace this with app.dependency_overrides."""
    header = request.headers.get('authorization', '')
    if header[:7].lower() != 'bearer ':
        raise _unauthorized()
    try:
        claims = jwt.decode(header[7:].strip(), _secret(), algorithms=['HS256'], options={'require': ['exp', 'sub']})
    except jwt.PyJWTError:
        raise _unauthorized('invalid or expired session') from None
    with closing(_connect()) as conn:
        row = conn.execute('SELECT * FROM users WHERE id = ?', (claims['sub'],)).fetchone()
    if row is None:
        raise _unauthorized('invalid or expired session')
    return dict(row)


def require(*roles):
    """Route dependency: the signed-in user must have one of these roles."""
    def check(user=Depends(current_user)):
        if user['role'] not in roles:
            raise HTTPException(403, f"your role ({user['role']}) can't do this")
        return user
    return check


def writes_need(*roles):
    """Router dependency: reads (GET/HEAD) for any signed-in user, everything else needs one of these roles."""
    def check(request: Request, user=Depends(current_user)):
        if request.method not in ('GET', 'HEAD') and user['role'] not in roles:
            raise HTTPException(403, f"your role ({user['role']}) can't do this")
        return user
    return check


# --- routes ----------------------------------------------------------------

router = APIRouter(prefix='/agent')
admin_only = [Depends(require('admin'))]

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
def me(user=Depends(current_user)):
    return {'user': _public(user)}


@router.post('/auth/login')
def login(body: LoginIn, request: Request):
    email = _email(body.email)
    key = (email, request.client.host if request.client else '')
    now = time.monotonic()
    # Count and record the attempt in one step, before the slow password check, so parallel guesses can't all slip under the limit.
    with _failures_lock:
        for k in [k for k, times in _failures.items() if now - times[-1] >= LOGIN_WINDOW_SECONDS]:
            del _failures[k]
        recent = [t for t in _failures.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
        if len(recent) >= LOGIN_FAILURES:
            _failures[key] = recent
            raise HTTPException(429, 'too many failed sign-in attempts; try again later')
        _failures[key] = recent + [now]
    with closing(_connect()) as conn:
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
    # Always hash once, so an unknown email takes as long as a wrong password.
    if not verify_password(body.password, user['password_hash'] if user else _DUMMY_HASH) or user is None:
        raise HTTPException(401, 'wrong email or password')
    with _failures_lock:
        _failures.pop(key, None)
    return {'token': make_token(user), 'user': _public(user)}


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _valid_invite(conn, token):
    return conn.execute('SELECT * FROM invitations WHERE token_hash = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?',
                        (_hash_token(token), _now())).fetchone()


INVALID_INVITE = 'this invite is not valid any more; ask your admin for a new one'


# POST with the token in the body, so it never lands in an access log as part of a URL.
@router.post('/invitations/check')
def check_invitation(body: CheckIn):
    with closing(_connect()) as conn:
        invite = _valid_invite(conn, body.token)
    if invite is None:
        raise HTTPException(404, INVALID_INVITE)
    return {'email': invite['email'], 'role': invite['role']}


@router.post('/auth/signup', status_code=201)
def signup(body: SignupIn):
    with closing(_connect()) as conn:
        try:
            with conn:  # one transaction: the invite is only spent if the user is created
                # The UPDATE is the lock: of two simultaneous signups only one sees rowcount 1.
                spent = conn.execute('UPDATE invitations SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?',
                                     (_now(), _hash_token(body.token), _now()))
                if spent.rowcount != 1:
                    raise HTTPException(404, INVALID_INVITE)
                invite = conn.execute('SELECT email, role FROM invitations WHERE token_hash = ?', (_hash_token(body.token),)).fetchone()
                user = {'id': uuid.uuid4().hex, 'email': invite['email'], 'name': body.name.strip(), 'role': invite['role']}
                conn.execute('INSERT INTO users (id, email, name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                             (user['id'], user['email'], user['name'], user['role'], hash_password(body.password), _now()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'an account with this email already exists') from None
    return _public(user)


@router.post('/invitations', status_code=201)
def create_invitation(body: InviteIn, admin=Depends(require('admin'))):
    email = _email(body.email)
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)
    with closing(_connect()) as conn, conn:
        if conn.execute('SELECT 1 FROM users WHERE email = ?', (email,)).fetchone():
            raise HTTPException(409, 'a user with this email already exists')
        invite_id = uuid.uuid4().hex
        conn.execute('INSERT INTO invitations (id, email, role, token_hash, invited_by, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                     (invite_id, email, body.role, _hash_token(token), admin['id'], expires.isoformat(), _now()))
    # The only time the token is shown: only its hash is stored.
    return {'id': invite_id, 'email': email, 'role': body.role, 'token': token, 'expiresAt': expires.isoformat()}


@router.get('/invitations', dependencies=admin_only)
def list_invitations():
    with closing(_connect()) as conn:
        rows = conn.execute('SELECT id, email, role, expires_at, created_at FROM invitations '
                            'WHERE used_at IS NULL AND revoked_at IS NULL ORDER BY created_at DESC').fetchall()
    return [{'id': r['id'], 'email': r['email'], 'role': r['role'], 'expiresAt': r['expires_at'], 'createdAt': r['created_at']} for r in rows]


@router.delete('/invitations/{invite_id}', status_code=204, dependencies=admin_only)
def revoke_invitation(invite_id: str):
    with closing(_connect()) as conn, conn:
        revoked = conn.execute('UPDATE invitations SET revoked_at = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL', (_now(), invite_id))
    if revoked.rowcount != 1:
        raise HTTPException(404, 'no pending invitation with this id')


@router.get('/users', dependencies=admin_only)
def list_users():
    with closing(_connect()) as conn:
        rows = conn.execute('SELECT * FROM users ORDER BY created_at').fetchall()
    return [{**_public(r), 'createdAt': r['created_at']} for r in rows]


# Matches unless the user is the only admin left, in one statement so two requests can't each remove "the other" admin.
_NOT_LAST_ADMIN = "AND (role != 'admin' OR (SELECT COUNT(*) FROM users WHERE role = 'admin') > 1)"


def _refused_or_missing(conn, user_id):
    if conn.execute('SELECT 1 FROM users WHERE id = ?', (user_id,)).fetchone() is None:
        return HTTPException(404, 'no user with this id')
    return HTTPException(409, 'there must be at least one admin')


@router.patch('/users/{user_id}', dependencies=admin_only)
def update_user(user_id: str, patch: UserPatch):
    with closing(_connect()) as conn:
        with conn:
            if patch.name is not None:
                conn.execute('UPDATE users SET name = ? WHERE id = ?', (patch.name.strip(), user_id))
            if patch.role is not None and conn.execute(f'UPDATE users SET role = ? WHERE id = ? {_NOT_LAST_ADMIN}', (patch.role, user_id)).rowcount != 1:
                raise _refused_or_missing(conn, user_id)
        row = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'no user with this id')
    return _public(row)


@router.delete('/users/{user_id}', status_code=204, dependencies=admin_only)
def delete_user(user_id: str):
    with closing(_connect()) as conn:
        with conn:
            removed = conn.execute(f'DELETE FROM users WHERE id = ? {_NOT_LAST_ADMIN}', (user_id,))
        if removed.rowcount != 1:
            raise _refused_or_missing(conn, user_id)


# --- CLI -------------------------------------------------------------------

def create_admin(email, password):
    """Creates the admin, or resets the password if that admin exists. Returns 'created' or 'reset'."""
    email = _email(email)
    if not re.match(EMAIL, email):
        raise ValueError(f'{email!r} is not an email address')
    if len(password) < MIN_PASSWORD:
        raise ValueError(f'the password needs at least {MIN_PASSWORD} characters')
    with closing(_connect()) as conn, conn:
        row = conn.execute('SELECT role FROM users WHERE email = ?', (email,)).fetchone()
        if row and row['role'] != 'admin':
            raise ValueError(f'{email} is already a {row["role"]}, not an admin')
        if row:
            conn.execute('UPDATE users SET password_hash = ? WHERE email = ?', (hash_password(password), email))
            return 'reset'
        conn.execute('INSERT INTO users (id, email, name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                     (uuid.uuid4().hex, email, email.split('@')[0], 'admin', hash_password(password), _now()))
        return 'created'
