"""API keys per organisation, on top of the shared app keys (access.py).

By default every organisation is reached with the shared keys in AGENT_API_KEYS, as
before organisations existed: the viewer build carries one of them. An operator can
change that for one organisation in the console (operators.py):

- give it keys of its own (for its integrations, or a viewer built just for it). A key
  of its own works only for that organisation's users: presented with another
  organisation's session, it is refused as if it were wrong;
- switch the shared key off for it, once it has a key of its own. Its users must then
  come with one of its own keys; the shared viewer build no longer works for them.

A key is shown once, when it is made, and only its SHA-256 is kept: a key is 32 random
bytes, so a plain hash is enough (there is nothing to guess). Keys start with `inkl_`,
so one is easy to spot in a config file or a leak scan, and the first 12 characters are
kept to tell keys apart in the console.

The check happens in two places. The API key middleware (access.py) says which kind of
key came with the request ('shared', an organisation's own, or none) and puts it in the
request state; once the user is known, `allows` (called by auth.current_user and
auth.login) decides whether that key may be used for the user's organisation.
"""
import hashlib
import secrets
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

PREFIX = 'inkl_'
SHOWN = 12            # characters kept to tell keys apart: 'inkl_' and 7 more
TOUCH_EVERY = timedelta(minutes=10)  # last_used_at is written at most this often per key

SHARED = 'shared'
OWN = 'own'


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def new_key():
    return PREFIX + secrets.token_urlsafe(32)


def looks_like_own(key):
    return key.startswith(PREFIX)


def tenant_for(key):
    """The organisation an `inkl_` key belongs to, or None if it is unknown or revoked."""
    # Imported here, not at the top: auth imports this module.
    from . import auth
    with closing(auth._connect()) as conn:
        row = conn.execute('SELECT id, tenant_id, last_used_at FROM tenant_api_keys WHERE key_hash = ? AND revoked_at IS NULL',
                           (_hash(key),)).fetchone()
        if row is None:
            return None
        now = datetime.now(timezone.utc)
        if row['last_used_at'] is None or datetime.fromisoformat(row['last_used_at']) < now - TOUCH_EVERY:
            with conn:
                conn.execute('UPDATE tenant_api_keys SET last_used_at = ? WHERE id = ?', (now.isoformat(), row['id']))
        return row['tenant_id']


def presented(request):
    """(kind, tenant id) of the key the middleware accepted: ('shared', None), ('own', tid) or (None, None)."""
    return getattr(request.state, 'api_key', None) or (None, None)


def allows(request, tenant_id, shared_allowed):
    """May this request's key be used for this organisation?"""
    kind, key_tenant = presented(request)
    if kind == OWN:
        return key_tenant == tenant_id
    return bool(shared_allowed)


# --- managing keys (operator console) ---------------------------------------------------------

def _out(row):
    return {'id': row['id'], 'name': row['name'], 'prefix': row['prefix'], 'createdAt': row['created_at'],
            'createdBy': row['created_by_email'], 'lastUsedAt': row['last_used_at'], 'revokedAt': row['revoked_at']}


_KEYS = ('SELECT k.*, o.email AS created_by_email FROM tenant_api_keys k '
         'LEFT JOIN platform_operators o ON o.id = k.created_by WHERE k.tenant_id = ? ')


def list_keys(conn, tenant_id):
    """Active keys first, newest first within each group."""
    rows = conn.execute(_KEYS + 'ORDER BY k.revoked_at IS NOT NULL, k.created_at DESC', (tenant_id,)).fetchall()
    return [_out(r) for r in rows]


def active_count(conn, tenant_id):
    return conn.execute('SELECT COUNT(*) FROM tenant_api_keys WHERE tenant_id = ? AND revoked_at IS NULL', (tenant_id,)).fetchone()[0]


def create(conn, tenant_id, name, operator_id):
    """Makes a key; returns (its record, the key itself). The key is never stored or shown again."""
    from . import auth
    key = new_key()
    key_id = uuid.uuid4().hex
    conn.execute('INSERT INTO tenant_api_keys (id, tenant_id, name, prefix, key_hash, created_by, created_at) VALUES (?,?,?,?,?,?,?)',
                 (key_id, tenant_id, name.strip(), key[:SHOWN], _hash(key), operator_id, auth._now()))
    row = conn.execute(_KEYS + 'AND k.id = ?', (tenant_id, key_id)).fetchone()
    return _out(row), key


def revoke(conn, tenant_id, key_id):
    """Revokes an active key. False if there is no such active key in this organisation."""
    from . import auth
    return conn.execute('UPDATE tenant_api_keys SET revoked_at = ? WHERE id = ? AND tenant_id = ? AND revoked_at IS NULL',
                        (auth._now(), key_id, tenant_id)).rowcount == 1
