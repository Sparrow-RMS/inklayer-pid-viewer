"""Where a person's Grasim client comes from. A stand-in: sign-in is built separately (docs/handoff-grasim-frontend.md).

Testing only: every push uses one account, from GRASIM_REFRESH_TOKEN (renewed here) or else GRASIM_TOKEN."""
import hashlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone

from ..pipeline import jobs
from .client import Client, SignInNeeded

_lock = threading.Lock()  # one renewal at a time: a renewal may replace the refresh token
_access = None  # (which GRASIM_REFRESH_TOKEN, access token, when it ends)


def client_for(user_id):
    """A Client that acts as this person; SignInNeeded when there is no token."""
    # shortcut: one account from the environment, for testing only; whoever builds sign-in replaces this with the signed-in person's tokens
    if os.environ.get('GRASIM_REFRESH_TOKEN'):
        return Client(token=_renewed, rejected=_forget)
    if os.environ.get('GRASIM_TOKEN'):
        return Client(token=lambda: os.environ['GRASIM_TOKEN'])
    raise SignInNeeded()


def _forget(token):
    """Grasim rejected this access token before its time: the next call renews. Another push may already have."""
    global _access
    with _lock:
        if _access and _access[1] == token:
            _access = None


def _renewed():
    """A live access token. A refresh token Grasim replaces is kept in the data directory, for the next start."""
    global _access
    given = os.environ['GRASIM_REFRESH_TOKEN']
    source = hashlib.sha256(given.encode()).hexdigest()
    with _lock:
        if not _access or _access[0] != source or _access[2] <= datetime.now(timezone.utc) + timedelta(seconds=60):
            stored = jobs.data_root() / 'grasim-token.json'
            saved = json.loads(stored.read_text('utf-8')) if stored.exists() else {}
            with Client() as client:  # a newly set GRASIM_REFRESH_TOKEN wins over what was stored for an earlier one
                token, ends, replaced = client.refresh(saved['refreshToken'] if saved.get('from') == source else given)
            if replaced:
                stored.parent.mkdir(parents=True, exist_ok=True)
                jobs.write_json_atomic(stored, {'from': source, 'refreshToken': replaced})  # readable by us only (a temporary file's rights)
            _access = source, token, ends
        return _access[1]
