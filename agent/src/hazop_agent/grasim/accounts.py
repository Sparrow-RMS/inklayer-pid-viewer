"""Where a person's Grasim client comes from, and what Grasim said about them.

A person who signed in with a Grasim token (id grasim-<their Grasim id>) is called with that token only; it is kept in
memory, never written. Local accounts (testing) use one account, from GRASIM_REFRESH_TOKEN (renewed here) or else GRASIM_TOKEN."""
import hashlib
import json
import os
import threading
import time
from concurrent.futures import Future
from datetime import datetime, timedelta, timezone

from ..pipeline import jobs
from .client import Client, SignInNeeded

_lock = threading.Lock()  # one renewal at a time: a renewal may replace the refresh token
_access = None  # (which GRASIM_REFRESH_TOKEN, access token, when it ends)

PREFIX = 'grasim-'
CHECK_SECONDS = 60  # how long Grasim's word on a token, or on an Owner, is taken
CHECK_TIMEOUT = 10  # a person is waiting on these checks (a push keeps Client's long default)
# shortcut: per process, like the run queue; share it if the service runs as several workers
_checked = {}  # sha256 of a token -> (user id, until)
_tokens = {}   # user id -> their latest token, for the calls and pushes made as them
_owners = {}   # (user id, hazop id) -> until
_asking = {}   # sha256 of a token -> the Future of its /profile call under way
_people = threading.Lock()  # guards the four above


def is_grasim(user_id):
    return user_id.startswith(PREFIX)


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def known(token):
    """(user id, held again) when Grasim vouched for this token a moment ago, else None.
    Holds the token again if none is held for them: True then, so a push that stopped for want of one restarts."""
    with _people:
        user_id, until = _checked.get(_digest(token), (None, 0))
        if until <= time.monotonic():
            return None
        again = user_id not in _tokens
        _tokens.setdefault(user_id, token)
    return user_id, again


def profile(token):
    """Grasim's /profile for this token: Grasim, not our reading of the token, says who this is.
    Requests arriving together with one token share one call and its outcome."""
    key = _digest(token)
    with _people:
        asked = _asking.get(key)
        if first := asked is None:
            asked = _asking[key] = Future()
    if first:
        try:
            with Client(token=lambda: token, timeout=CHECK_TIMEOUT) as client:
                asked.set_result(client.profile())
        except BaseException as err:  # those waiting must get it too
            if isinstance(err, SignInNeeded):
                forget(token)
            asked.set_exception(err)
        finally:
            with _people:
                del _asking[key]
    return asked.result()


def remember(token, user_id):
    """Grasim has just vouched for this token. True when it is not the one held for this person before."""
    now = time.monotonic()
    with _people:
        for key in [k for k, (_, until) in _checked.items() if until <= now]:
            del _checked[key]
        for key in [k for k, until in _owners.items() if until <= now]:
            del _owners[key]
        _checked[_digest(token)] = user_id, now + CHECK_SECONDS
        before, _tokens[user_id] = _tokens.get(user_id), token
    return before != token


def forget(token):
    """At sign-out, and when Grasim rejects the token."""
    with _people:
        _checked.pop(_digest(token), None)
        for user_id in [u for u, held in _tokens.items() if held == token]:
            del _tokens[user_id]


def owns(user_id, hazop_id):
    """Whether Grasim has this person as an Owner of the Hazop. Only a yes is kept."""
    with _people:
        if _owners.get((user_id, hazop_id), 0) > time.monotonic():
            return True
    with client_for(user_id, timeout=CHECK_TIMEOUT) as client:
        found = int(user_id.removeprefix(PREFIX)) in client.owners(hazop_id)
    if found:
        with _people:
            _owners[user_id, hazop_id] = time.monotonic() + CHECK_SECONDS
    return found


def client_for(user_id, timeout=None):
    """A Client that acts as this person; SignInNeeded when there is no token. timeout: for a Grasim person only."""
    if is_grasim(user_id):  # their own token or none, never the server's
        def held():
            if token := _tokens.get(user_id):
                return token
            raise SignInNeeded()
        return Client(token=held, rejected=forget, timeout=timeout)
    # shortcut: local accounts share one account from the environment, for testing only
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
