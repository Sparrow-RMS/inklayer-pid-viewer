"""The operator console's API: Sparrow's sales and ops people create and look after
client organisations. Operators are platform_operators accounts (auth.py), made with
`hazop-agent create-operator`; they belong to no organisation and see no drawings or
worksheets, only the organisations' accounts.

    POST  /agent/operator/login                            {email, password} -> {token, operator}   (open)
    GET   /agent/operator/me                               -> {operator}
    GET   /agent/operator/tenants                          every organisation, with users, seats and status
    POST  /agent/operator/tenants                          {name, adminEmail, seats?, region?, contractEnd?}
                                                           -> {tenant, invitation}: the first admin's invite link, shown once
    PATCH /agent/operator/tenants/{id}                     {status?, seats?, contractEnd?} (null clears seats or contractEnd)
    POST  /agent/operator/tenants/{id}/admin-invitations   {email} -> invitation: another admin, or a new link for the first

Operators never set a client's password: an admin gets an invite link and picks their own.

The operator token is a JWT like a user's, but with aud='operator' and no organisation
(tid). The two never stand in for each other: a user's token has no aud, so it fails here,
and auth.current_user refuses a token that has one (and needs a tid). Every action is
written to operator_events, with who did it.
"""
import json
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import auth

AUDIENCE = 'operator'
SESSION_HOURS = 8

router = APIRouter(prefix='/agent/operator')


def make_token(operator):
    now = datetime.now(timezone.utc)
    claims = {'sub': operator['id'], 'aud': AUDIENCE, 'iat': now, 'exp': now + timedelta(hours=SESSION_HOURS)}
    return jwt.encode(claims, auth._secret(), algorithm='HS256')


def _public(row):
    return {'id': row['id'], 'email': row['email'], 'name': row['name']}


def current_operator(request: Request):
    """The signed-in operator, or 401. Every operator route depends on this."""
    header = request.headers.get('authorization', '')
    if header[:7].lower() != 'bearer ':
        raise auth._unauthorized()
    try:
        claims = jwt.decode(header[7:].strip(), auth._secret(), algorithms=['HS256'], audience=AUDIENCE,
                            options={'require': ['exp', 'sub', 'aud']})
    except jwt.PyJWTError:
        raise auth._unauthorized('invalid or expired operator session') from None
    with closing(auth._connect()) as conn:
        row = conn.execute('SELECT id, email, name FROM platform_operators WHERE id = ?', (claims['sub'],)).fetchone()
    if row is None:
        raise auth._unauthorized('invalid or expired operator session')
    return dict(row)


class LoginIn(BaseModel):
    email: str
    password: str


class TenantIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    adminEmail: str = Field(pattern=auth.EMAIL, max_length=320)
    seats: int | None = Field(None, ge=1, le=100_000)
    region: str | None = Field(None, max_length=50)
    contractEnd: date | None = None


class TenantPatch(BaseModel):
    status: Literal['active', 'suspended'] | None = None
    seats: int | None = Field(None, ge=1, le=100_000)
    contractEnd: date | None = None


class AdminInviteIn(BaseModel):
    email: str = Field(pattern=auth.EMAIL, max_length=320)


def _record(conn, operator, tenant_id, action, **detail):
    conn.execute('INSERT INTO operator_events (id, operator_id, tenant_id, action, detail, at) VALUES (?,?,?,?,?,?)',
                 (uuid.uuid4().hex, operator['id'], tenant_id, action, json.dumps(detail, default=str), auth._now()))


_TENANTS = """
SELECT t.*, o.email AS created_by_email,
       (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id) AS users,
       (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id AND u.role = 'admin') AS admins,
       (SELECT COUNT(DISTINCT i.email) FROM invitations i
         WHERE i.tenant_id = t.id AND i.used_at IS NULL AND i.revoked_at IS NULL AND i.expires_at > ?) AS pending
FROM tenants t LEFT JOIN platform_operators o ON o.id = t.created_by
"""


def _tenant_out(row):
    return {'id': row['id'], 'name': row['name'], 'status': row['status'],
            'open': auth._tenant_open(row['status'], row['contract_end']),
            'tier': row['tier'], 'region': row['region'], 'seats': row['seat_limit'], 'contractEnd': row['contract_end'],
            'users': row['users'], 'admins': row['admins'], 'pendingInvitations': row['pending'],
            'createdAt': row['created_at'], 'createdBy': row['created_by_email']}


def _tenant(conn, tenant_id):
    row = conn.execute(_TENANTS + 'WHERE t.id = ?', (auth._now(), tenant_id)).fetchone()
    if row is None:
        raise HTTPException(404, 'no organisation with this id')
    return _tenant_out(row)


@router.post('/login')
def login(body: LoginIn, request: Request):
    email = auth._email(body.email)
    key = ('operator', email, request.client.host if request.client else '')
    auth.count_attempt(key)
    with closing(auth._connect()) as conn:
        operator = conn.execute('SELECT * FROM platform_operators WHERE email = ?', (email,)).fetchone()
    if not auth.password_matches(body.password, operator):
        raise HTTPException(401, 'wrong email or password')
    auth.attempt_succeeded(key)
    return {'token': make_token(operator), 'operator': _public(operator)}


@router.get('/me')
def me(operator=Depends(current_operator)):
    return {'operator': operator}


@router.get('/tenants')
def list_tenants(operator=Depends(current_operator)):
    with closing(auth._connect()) as conn:
        rows = conn.execute(_TENANTS + 'ORDER BY t.name', (auth._now(),)).fetchall()
    return [_tenant_out(r) for r in rows]


@router.post('/tenants', status_code=201)
def create_tenant(body: TenantIn, operator=Depends(current_operator)):
    admin_email = auth._email(body.adminEmail)
    with closing(auth._connect()) as conn:
        try:
            with conn:  # the organisation and its first admin's invitation, or neither
                conn.execute('BEGIN IMMEDIATE')
                tenant_id = auth.insert_tenant(conn, body.name, admin_email, operator['id'], seats=body.seats,
                                               region=(body.region or '').strip() or None, contract_end=body.contractEnd)
                invitation = auth.issue_invitation(conn, tenant_id, admin_email, 'admin', operator_id=operator['id'])
                _record(conn, operator, tenant_id, 'create', name=body.name.strip(), admin=admin_email, seats=body.seats,
                        region=body.region, contractEnd=body.contractEnd)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        return {'tenant': _tenant(conn, tenant_id), 'invitation': invitation}


@router.patch('/tenants/{tenant_id}')
def update_tenant(tenant_id: str, patch: TenantPatch, operator=Depends(current_operator)):
    given = patch.model_fields_set
    if 'status' in given and patch.status is None:
        raise HTTPException(422, "status is 'active' or 'suspended'")
    columns = {'status': 'status', 'seats': 'seat_limit', 'contractEnd': 'contract_end'}
    changes = {columns[k]: getattr(patch, k) for k in given}
    if 'contract_end' in changes and changes['contract_end'] is not None:
        changes['contract_end'] = changes['contract_end'].isoformat()
    with closing(auth._connect()) as conn:
        with conn:
            _tenant(conn, tenant_id)  # 404 first
            if changes:
                sets = ', '.join(f'{c} = ?' for c in changes)
                conn.execute(f'UPDATE tenants SET {sets} WHERE id = ?', (*changes.values(), tenant_id))
                _record(conn, operator, tenant_id, 'update', **{k: getattr(patch, k) for k in given})
        return _tenant(conn, tenant_id)


@router.post('/tenants/{tenant_id}/admin-invitations', status_code=201)
def invite_admin(tenant_id: str, body: AdminInviteIn, operator=Depends(current_operator)):
    """A new admin, or a fresh link for one whose link expired or was lost (the older
    pending links for that email stop working). Seats count as for any invitation."""
    email = auth._email(body.email)
    with closing(auth._connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        tenant = _tenant(conn, tenant_id)
        user = conn.execute('SELECT tenant_id FROM users WHERE email = ?', (email,)).fetchone()
        if user:
            elsewhere = user['tenant_id'] != tenant_id
            raise HTTPException(409, f'{email} already has an account' + (' in another organisation; an email belongs to one organisation only' if elsewhere else ' here'))
        reissue = auth.pending_invite(conn, tenant_id, email)
        if tenant['seats'] and not reissue and auth.seats_used(conn, tenant_id) >= tenant['seats']:
            raise HTTPException(409, f"all {tenant['seats']} seats are taken by users or pending invitations; add seats first")
        conn.execute('UPDATE invitations SET revoked_at = ? WHERE tenant_id = ? AND email = ? AND used_at IS NULL AND revoked_at IS NULL',
                     (auth._now(), tenant_id, email))
        invitation = auth.issue_invitation(conn, tenant_id, email, 'admin', operator_id=operator['id'])
        _record(conn, operator, tenant_id, 'invite-admin', email=email)
        return invitation
