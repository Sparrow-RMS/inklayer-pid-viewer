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


def bind(tenant_id: str):
    """Sets the organisation for the rest of the current context (a request). Returns a token for reset()."""
    if not tenant_id:
        raise NoTenant('cannot bind an empty organisation id')
    return _tenant_id.set(tenant_id)


@contextmanager
def acting_for(tenant_id: str):
    """Runs the block for one organisation, then restores whatever was set before."""
    token = bind(tenant_id)
    try:
        yield tenant_id
    finally:
        _tenant_id.reset(token)
