"""The organisation (tenant) the current request acts for.

auth.signed_in sets it on every signed-in request, from the user's account.
Code that needs it calls current_tenant_id(), which raises when none is set:
there is no default organisation, so code that forgot the tenant fails instead
of reading or writing someone else's data.

Work that runs outside a request (background tasks started after the request
returned, the CLI, queue workers) sets it explicitly with `acting_for(...)`.
asyncio tasks and asyncio.to_thread copy it from where they were started.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_tenant_id: ContextVar[str | None] = ContextVar('tenant_id', default=None)
_user_id: ContextVar[str | None] = ContextVar('user_id', default=None)


class NoTenant(RuntimeError):
    """Raised when tenant-scoped code runs without an organisation set."""


def current_tenant_id() -> str:
    tenant_id = _tenant_id.get()
    if not tenant_id:
        raise NoTenant('no organisation is set for this work; sign in, or use tenancy.acting_for(...)')
    return tenant_id


def tenant_id_or_none() -> str | None:
    """For code that only labels work with the organisation (tracing), where none is fine."""
    return _tenant_id.get()


def current_user_id() -> str | None:
    """Who the current work is done for: Grasim is called with their account. None from the CLI."""
    return _user_id.get()


def bind(tenant_id: str, user_id: str | None = None):
    """Sets the organisation for the rest of the current context (a request). Returns a token for reset()."""
    if not tenant_id:
        raise NoTenant('cannot bind an empty organisation id')
    _user_id.set(user_id)
    return _tenant_id.set(tenant_id)


@contextmanager
def acting_for(tenant_id: str, user_id: str | None = None):
    """Runs the block for one organisation, then restores whatever was set before."""
    before = _user_id.get()
    token = bind(tenant_id, user_id)
    try:
        yield tenant_id
    finally:
        _tenant_id.reset(token)
        _user_id.set(before)
