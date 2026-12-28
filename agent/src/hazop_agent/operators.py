"""The operator console's API: Sparrow's sales and ops people create and look after
client organisations. Operators are platform_operators accounts (auth.py), made with
`hazop-agent create-operator`; they belong to no organisation and see no drawings or
worksheets, only the organisations' accounts.

    POST  /agent/operator/login                            {email, password} -> {token, operator}   (open)
    GET   /agent/operator/me                               -> {operator}
    GET   /agent/operator/tenants?q=                       every organisation (or those whose name or region contains q), with users, seats and status
    POST  /agent/operator/logout                           ends this session: this token, and earlier ones of this operator, stop working
    POST  /agent/operator/tenants                          {name, adminEmail, seats?, region?, contractEnd?, runLimit?}
                                                           -> {tenant, invitation}: the first admin's invite link, shown once
    PATCH /agent/operator/tenants/{id}                     {status?, seats?, contractEnd?, runLimit?, sharedKey?} (null clears seats, contractEnd or runLimit)
    POST  /agent/operator/tenants/{id}/admin-invitations   {email} -> invitation: another admin, or a new link for the first
    GET   /agent/operator/tenants/{id}/api-keys            the organisation's own API keys (api_keys.py), revoked ones too
    POST  /agent/operator/tenants/{id}/api-keys            {name} -> {key, secret}: the key itself, shown once
    DELETE /agent/operator/tenants/{id}/api-keys/{key_id}  revoke
    GET   /agent/operator/billing?month=YYYY-MM            every organisation's AI cost and use that month (usage.py)
    GET   /agent/operator/billing.csv?month=YYYY-MM        the same, as a spreadsheet
    GET   /agent/operator/tenants/{id}/billing?months=6    one organisation, month by month, by feature and model
    GET   /agent/operator/prices                           the prices costs are worked out with

runLimit is the HAZOP pipeline runs the organisation may make in its contract, in all (runs.py);
null means no limit. The tenant lists show runsUsed against it.

Operators never set a client's password: an admin gets an invite link and picks their own.

With Grasim set up (GRASIM_BASE_URL) people sign in through Grasim, so no admin is invited here:
creating an organisation returns invitation null, inviting an admin answers 409, and admins is null.

The operator token is a JWT like a user's, but with aud='operator' and no organisation
(tid). The two never stand in for each other: a user's token has no aud, so it fails here,
and auth.current_user refuses a token that has one (and needs a tid). Every action is
written to operator_events, with who did it.
"""
import csv
import io
import json
import os
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from . import api_keys, auth, grasim, runs, usage

AUDIENCE = 'operator'
SESSION_HOURS = 8

router = APIRouter(prefix='/agent/operator')


def make_token(operator):
    now = datetime.now(timezone.utc)
    claims = {'sub': operator['id'], 'aud': AUDIENCE, 'iat': now.timestamp(), 'exp': now + timedelta(hours=SESSION_HOURS)}
    return jwt.encode(claims, auth._secret(), algorithm='HS256')


def _public(row):
    return {'id': row['id'], 'email': row['email'], 'name': row['name']}


def current_operator(request: Request):
    """The signed-in operator, or 401. Every operator route depends on this."""
    header = request.headers.get('authorization', '')
    if header[:7].lower() != 'bearer ':
        raise auth._unauthorized()
    if api_keys.presented(request)[0] == api_keys.OWN:
        # An organisation's own key is for that organisation's app, never for the console.
        raise HTTPException(401, 'missing or invalid API key', headers={'WWW-Authenticate': 'Bearer'})
    try:
        claims = jwt.decode(header[7:].strip(), auth._secret(), algorithms=['HS256'], audience=AUDIENCE,
                            options={'require': ['exp', 'sub', 'aud']})
    except jwt.PyJWTError:
        raise auth._unauthorized('invalid or expired operator session') from None
    with closing(auth._connect()) as conn:
        row = conn.execute('SELECT id, email, name FROM platform_operators WHERE id = ?', (claims['sub'],)).fetchone()
        revoked = auth.session_revoked(conn, claims['sub'], claims)
    if row is None or revoked:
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
    runLimit: int | None = Field(None, ge=0, le=1_000_000)


class TenantPatch(BaseModel):
    status: Literal['active', 'suspended'] | None = None
    seats: int | None = Field(None, ge=1, le=100_000)
    contractEnd: date | None = None
    runLimit: int | None = Field(None, ge=0, le=1_000_000)
    sharedKey: bool | None = None


class AdminInviteIn(BaseModel):
    email: str = Field(pattern=auth.EMAIL, max_length=320)


class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def _record(conn, operator, tenant_id, action, **detail):
    conn.execute('INSERT INTO operator_events (id, operator_id, tenant_id, action, detail, at) VALUES (?,?,?,?,?,?)',
                 (uuid.uuid4().hex, operator['id'], tenant_id, action, json.dumps(detail, default=str), auth._now()))


_TENANTS = """
SELECT t.*, o.email AS created_by_email,
       (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id) AS users,
       (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id AND u.role = 'admin') AS admins,
       (SELECT COUNT(DISTINCT i.email) FROM invitations i
         WHERE i.tenant_id = t.id AND i.used_at IS NULL AND i.revoked_at IS NULL AND i.expires_at > ?) AS pending,
       (SELECT COUNT(*) FROM tenant_api_keys k WHERE k.tenant_id = t.id AND k.revoked_at IS NULL) AS own_keys,
       (SELECT COUNT(*) FROM pipeline_runs r WHERE r.tenant_id = t.id
         AND (r.status = 'done' OR (r.status = 'running' AND r.at > ?))) AS runs_used
FROM tenants t LEFT JOIN platform_operators o ON o.id = t.created_by
"""


def _tenant_params():
    """_TENANTS's parameters: now (pending invitations) and the cutoff for runs that never finished (runs.py)."""
    return auth._now(), (datetime.now(timezone.utc) - runs.STALE_AFTER).isoformat()


def _tenant_out(row):
    return {'id': row['id'], 'name': row['name'], 'status': row['status'],
            'open': auth._tenant_open(row['status'], row['contract_end']),
            'tier': row['tier'], 'region': row['region'], 'seats': row['seat_limit'], 'contractEnd': row['contract_end'],
            'users': row['users'], 'admins': None if grasim.enabled() else row['admins'], 'pendingInvitations': row['pending'],
            'sharedKey': bool(row['shared_key']), 'ownKeys': row['own_keys'],
            'runLimit': row['run_limit'], 'runsUsed': row['runs_used'],
            'createdAt': row['created_at'], 'createdBy': row['created_by_email']}


def _tenant(conn, tenant_id):
    row = conn.execute(_TENANTS + 'WHERE t.id = ?', (*_tenant_params(), tenant_id)).fetchone()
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


@router.post('/logout', status_code=204)
def logout(request: Request, operator=Depends(current_operator)):
    auth.revoke_sessions(operator['id'], auth.presented_iat(request))


@router.get('/me')
def me(operator=Depends(current_operator)):
    return {'operator': operator}


@router.get('/tenants')
def list_tenants(q: str = '', operator=Depends(current_operator)):
    like = '%' + q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    with closing(auth._connect()) as conn:
        rows = conn.execute(_TENANTS + "WHERE t.name LIKE ? ESCAPE '\\' OR t.region LIKE ? ESCAPE '\\' ORDER BY t.name",
                            (*_tenant_params(), like, like)).fetchall()
    return [_tenant_out(r) for r in rows]


@router.post('/tenants', status_code=201)
def create_tenant(body: TenantIn, operator=Depends(current_operator)):
    admin_email = auth._email(body.adminEmail)
    with closing(auth._connect()) as conn:
        try:
            with conn:  # the organisation and its first admin's invitation (none with Grasim), or neither
                conn.execute('BEGIN IMMEDIATE')
                tenant_id = auth.insert_tenant(conn, body.name, admin_email, operator['id'], seats=body.seats,
                                               region=(body.region or '').strip() or None, contract_end=body.contractEnd,
                                               run_limit=body.runLimit)
                invitation = None if grasim.enabled() else auth.issue_invitation(conn, tenant_id, admin_email, 'admin', operator_id=operator['id'])
                _record(conn, operator, tenant_id, 'create', name=body.name.strip(), admin=admin_email, seats=body.seats,
                        region=body.region, contractEnd=body.contractEnd, runLimit=body.runLimit)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        return {'tenant': _tenant(conn, tenant_id), 'invitation': invitation}


@router.patch('/tenants/{tenant_id}')
def update_tenant(tenant_id: str, patch: TenantPatch, operator=Depends(current_operator)):
    given = patch.model_fields_set
    if 'status' in given and patch.status is None:
        raise HTTPException(422, "status is 'active' or 'suspended'")
    if 'sharedKey' in given and patch.sharedKey is None:
        raise HTTPException(422, 'sharedKey is true or false')
    columns = {'status': 'status', 'seats': 'seat_limit', 'contractEnd': 'contract_end', 'runLimit': 'run_limit', 'sharedKey': 'shared_key'}
    changes = {columns[k]: getattr(patch, k) for k in given}
    if 'contract_end' in changes and changes['contract_end'] is not None:
        changes['contract_end'] = changes['contract_end'].isoformat()
    if 'shared_key' in changes:
        changes['shared_key'] = int(changes['shared_key'])
    with closing(auth._connect()) as conn:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            _tenant(conn, tenant_id)  # 404 first
            if changes.get('shared_key') == 0 and not api_keys.active_count(conn, tenant_id):
                raise HTTPException(409, 'make a key for this organisation first: with the shared key off and no key of its own, nobody could reach it')
            if changes:
                sets = ', '.join(f'{c} = ?' for c in changes)
                conn.execute(f'UPDATE tenants SET {sets} WHERE id = ?', (*changes.values(), tenant_id))
                _record(conn, operator, tenant_id, 'update', **{k: getattr(patch, k) for k in given})
        return _tenant(conn, tenant_id)


@router.post('/tenants/{tenant_id}/admin-invitations', status_code=201)
def invite_admin(tenant_id: str, body: AdminInviteIn, operator=Depends(current_operator)):
    """A new admin, or a fresh link for one whose link expired or was lost (the older
    pending links for that email stop working). Seats count as for any invitation."""
    if grasim.enabled():
        raise HTTPException(409, 'people sign in through Grasim; make them an admin there')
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


# --- the organisation's own API keys (api_keys.py) -----------------------------------------------

@router.get('/tenants/{tenant_id}/api-keys')
def list_api_keys(tenant_id: str, operator=Depends(current_operator)):
    with closing(auth._connect()) as conn:
        tenant = _tenant(conn, tenant_id)
        return {'sharedKey': tenant['sharedKey'], 'keys': api_keys.list_keys(conn, tenant_id)}


@router.post('/tenants/{tenant_id}/api-keys', status_code=201)
def create_api_key(tenant_id: str, body: KeyIn, operator=Depends(current_operator)):
    with closing(auth._connect()) as conn, conn:
        _tenant(conn, tenant_id)
        key, secret = api_keys.create(conn, tenant_id, body.name, operator['id'])
        _record(conn, operator, tenant_id, 'create-api-key', key=key['id'], name=key['name'], prefix=key['prefix'])
        return {'key': key, 'secret': secret}


@router.delete('/tenants/{tenant_id}/api-keys/{key_id}', status_code=204)
def revoke_api_key(tenant_id: str, key_id: str, operator=Depends(current_operator)):
    with closing(auth._connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        tenant = _tenant(conn, tenant_id)
        active = {k['id'] for k in api_keys.list_keys(conn, tenant_id) if not k['revokedAt']}
        if key_id not in active:
            raise HTTPException(404, 'no active key with this id in this organisation')
        if not tenant['sharedKey'] and len(active) == 1:
            raise HTTPException(409, "this is the organisation's last key and the shared key is off: switch the shared key on first, or make another key")
        api_keys.revoke(conn, tenant_id, key_id)
        _record(conn, operator, tenant_id, 'revoke-api-key', key=key_id)


# --- billing: what each organisation's AI use costs (usage.py) ------------------------------------

def _month(value=None):
    """'YYYY-MM' (default: this month, UTC) -> (month, first instant, first instant of the next)."""
    if value is None:
        now = datetime.now(timezone.utc)
        value = f'{now.year:04d}-{now.month:02d}'
    try:
        year, month = (int(part) for part in value.split('-'))
        start = datetime(year, month, 1, tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(422, 'month is YYYY-MM') from None
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=timezone.utc)
    return value, start.isoformat(), end.isoformat()


_TOTALS = """COUNT(r.id) AS calls, COALESCE(SUM(r.cost_usd), 0) AS cost, COALESCE(SUM(r.id IS NOT NULL AND r.cost_usd IS NULL), 0) AS unpriced,
             COALESCE(SUM(r.input_tokens), 0) AS input, COALESCE(SUM(r.output_tokens), 0) AS output,
             COALESCE(SUM(r.cache_read_tokens), 0) AS cache_read, COALESCE(SUM(r.cache_write_tokens), 0) AS cache_write,
             COUNT(DISTINCT CASE WHEN r.feature = 'pipeline' THEN r.job_id END) AS drawings"""


def _totals(row):
    return {'calls': row['calls'], 'cost': round(row['cost'], 6), 'unpricedCalls': row['unpriced'],
            'tokens': {'input': row['input'], 'output': row['output'], 'cacheRead': row['cache_read'], 'cacheWrite': row['cache_write']},
            'drawingsRun': row['drawings']}


def _billing(conn, month):
    month, start, end = _month(month)
    rows = conn.execute(f"""
        SELECT t.id, t.name, t.status, t.contract_end, t.seat_limit,
               (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id) AS users, {_TOTALS}
        FROM tenants t LEFT JOIN usage_records r ON r.tenant_id = t.id AND r.at >= ? AND r.at < ?
        GROUP BY t.id ORDER BY cost DESC, t.name""", (start, end)).fetchall()
    features = {}
    for f in conn.execute('SELECT tenant_id, feature, COUNT(*) AS calls, COALESCE(SUM(cost_usd), 0) AS cost FROM usage_records '
                          'WHERE at >= ? AND at < ? GROUP BY tenant_id, feature', (start, end)):
        features.setdefault(f['tenant_id'], {})[f['feature']] = {'calls': f['calls'], 'cost': round(f['cost'], 6)}
    unpriced = [r[0] for r in conn.execute('SELECT DISTINCT model FROM usage_records WHERE at >= ? AND at < ? AND cost_usd IS NULL ORDER BY model',
                                           (start, end))]
    tenants = [{'id': r['id'], 'name': r['name'], 'status': r['status'], 'open': auth._tenant_open(r['status'], r['contract_end']),
                'users': r['users'], 'seats': r['seat_limit'], **_totals(r), 'byFeature': features.get(r['id'], {})} for r in rows]
    total = {'calls': sum(t['calls'] for t in tenants), 'cost': round(sum(t['cost'] for t in tenants), 6),
             'unpricedCalls': sum(t['unpricedCalls'] for t in tenants)}
    return {'month': month, 'currency': 'USD', 'tenants': tenants, 'total': total, 'unpricedModels': unpriced}


@router.get('/billing')
def billing(month: str | None = Query(None, pattern=r'^\d{4}-\d{2}$'), operator=Depends(current_operator)):
    """Every organisation's AI cost and use for one month (UTC), most expensive first."""
    with closing(auth._connect()) as conn:
        return _billing(conn, month)


@router.get('/billing.csv')
def billing_csv(month: str | None = Query(None, pattern=r'^\d{4}-\d{2}$'), operator=Depends(current_operator)):
    with closing(auth._connect()) as conn:
        report = _billing(conn, month)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['month', 'organisation', 'organisation id', 'status', 'users', 'seats', 'model calls', 'drawings run',
                     'input tokens', 'output tokens', 'cache read tokens', 'cache write tokens', 'cost (USD)', 'calls without a price',
                     *[f'{f} (USD)' for f in usage.FEATURES]])
    for t in report['tenants']:
        writer.writerow([report['month'], t['name'], t['id'], t['status'], t['users'], t['seats'] or '', t['calls'], t['drawingsRun'],
                         t['tokens']['input'], t['tokens']['output'], t['tokens']['cacheRead'], t['tokens']['cacheWrite'],
                         f"{t['cost']:.4f}", t['unpricedCalls'],
                         *[f"{t['byFeature'].get(f, {}).get('cost', 0):.4f}" for f in usage.FEATURES]])
    name = f"sparrow-billing-{report['month']}.csv"
    return Response(out.getvalue(), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="{name}"'})


@router.get('/tenants/{tenant_id}/billing')
def tenant_billing(tenant_id: str, months: int = Query(6, ge=1, le=24), operator=Depends(current_operator)):
    """One organisation's cost month by month (the latest `months`, oldest first), by feature and by model."""
    month, _, end = _month()
    first = month
    for _ in range(months - 1):
        year, m = (int(p) for p in first.split('-'))
        first = f'{year - (m == 1):04d}-{(m - 2) % 12 + 1:02d}'
    start = _month(first)[1]
    with closing(auth._connect()) as conn:
        tenant = _tenant(conn, tenant_id)
        by_month = {r['month']: _totals(r) for r in conn.execute(
            f'SELECT substr(r.at, 1, 7) AS month, {_TOTALS} FROM usage_records r WHERE r.tenant_id = ? AND r.at >= ? AND r.at < ? GROUP BY month',
            (tenant_id, start, end))}
        features = {}
        for f in conn.execute('SELECT substr(at, 1, 7) AS month, feature, COALESCE(SUM(cost_usd), 0) AS cost FROM usage_records '
                              'WHERE tenant_id = ? AND at >= ? AND at < ? GROUP BY month, feature', (tenant_id, start, end)):
            features.setdefault(f['month'], {})[f['feature']] = round(f['cost'], 6)
        models = [{'model': r['model'], 'provider': r['provider'], 'calls': r['calls'], 'cost': round(r['cost'], 6) if r['priced'] else None,
                   'unpricedCalls': r['unpriced'], 'inputTokens': r['input'], 'outputTokens': r['output']}
                  for r in conn.execute('SELECT model, provider, COUNT(*) AS calls, SUM(cost_usd) AS cost, COUNT(cost_usd) AS priced, '
                                        'SUM(cost_usd IS NULL) AS unpriced, SUM(input_tokens + cache_read_tokens + cache_write_tokens) AS input, '
                                        'SUM(output_tokens) AS output FROM usage_records WHERE tenant_id = ? AND at >= ? AND at < ? '
                                        'GROUP BY model, provider ORDER BY cost DESC', (tenant_id, start, end))]
    empty = {'calls': 0, 'cost': 0, 'unpricedCalls': 0, 'tokens': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0}, 'drawingsRun': 0}
    series, m = [], first
    for _ in range(months):
        series.append({'month': m, **by_month.get(m, empty), 'byFeature': features.get(m, {})})
        year, mm = (int(p) for p in m.split('-'))
        m = f'{year + (mm == 12):04d}-{mm % 12 + 1:02d}'
    return {'tenant': tenant, 'currency': 'USD', 'months': series, 'byModel': models}


@router.get('/prices')
def model_prices(operator=Depends(current_operator)):
    """The prices costs are worked out with (US dollars per million tokens), and models used without one."""
    with closing(auth._connect()) as conn:
        unpriced = [r[0] for r in conn.execute('SELECT DISTINCT model FROM usage_records WHERE cost_usd IS NULL ORDER BY model')]
    return {'currency': 'USD', 'unit': 'per million tokens', 'prices': usage.prices(), 'modelsWithoutPrice': unpriced,
            'pricesFile': bool(os.environ.get('MODEL_PRICES_FILE'))}
