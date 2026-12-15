"""Who may call the agent: API keys, allowed browser origins, and the OpenAPI docs.

Set in agent/.env (read when the server starts):

    AGENT_API_KEYS=key-for-viewer,key-for-erp     # comma-separated; empty = no key needed (local dev only)
    AGENT_CORS_ORIGINS=https://hazop.example.com  # comma-separated origins allowed to call from a browser

With keys set, every /agent/* request must carry one in a header:

    X-API-Key: <key>

(`Authorization: Bearer <key>` is still accepted when X-API-Key is absent, but
the viewer sends Bearer as the signed-in user's session token, see auth.py.)

except the health check and the API docs (/agent/docs, /agent/openapi.json),
so a load balancer and an integrator can reach those without one. Browser
preflights (OPTIONS) are answered by the CORS layer before any key check.

A key handed to a browser app is readable by anyone who can load that app, so
it identifies the app, not the person; keep the viewer behind your sign-in.

Organisations can also have keys of their own (`inkl_...`, made in the operator
console, api_keys.py), sent the same way in X-API-Key. One is accepted here like a
shared key; once the user is known, auth checks that it belongs to the user's
organisation, and whether that organisation still accepts the shared keys. With no
AGENT_API_KEYS set (local dev) a request may still come without a key, unless the
user's organisation has the shared key switched off.
"""
import hmac
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import api_keys as own_keys

OPEN_PATHS = frozenset({'/agent/health', '/agent/docs', '/agent/docs/oauth2-redirect', '/agent/openapi.json'})


def _split(value):
    return [v.strip() for v in (value or '').split(',') if v.strip()]


def api_keys():
    # Read per request, so a test (or a restart-free key rotation script) can change it.
    return _split(os.environ.get('AGENT_API_KEYS'))


def cors_origins():
    return _split(os.environ.get('AGENT_CORS_ORIGINS'))


def presented_key(headers):
    # X-API-Key first: Authorization: Bearer now carries the signed-in user's token (auth.py).
    key = headers.get('x-api-key', '').strip()
    if key:
        return key
    auth = headers.get('authorization', '')
    return auth[7:].strip() if auth[:7].lower() == 'bearer ' else ''


def key_is_valid(key, keys):
    # Compare against every key, in constant time, so timing reveals nothing.
    return bool(key) and any([hmac.compare_digest(key.encode(), k.encode()) for k in keys])


def identify(headers, keys):
    """(kind, tenant id) for the key in these headers: ('shared', None), ('own', tid), or
    (None, None) when there is none, or 'invalid' when an `inkl_` key is unknown or revoked."""
    key = presented_key(headers)
    if key and key_is_valid(key, keys):
        return own_keys.SHARED, None
    own = headers.get('x-api-key', '').strip()
    if own and own_keys.looks_like_own(own):
        tenant_id = own_keys.tenant_for(own)
        return (own_keys.OWN, tenant_id) if tenant_id else ('invalid', None)
    return None, None


class ApiKeyMiddleware:
    """Plain ASGI, so the pipeline's long NDJSON streams pass through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            keys = api_keys()
            path = scope['path']
            if path.startswith('/agent') and path not in OPEN_PATHS and scope['method'] != 'OPTIONS':
                kind, tenant_id = identify(Headers(scope=scope), keys)
                if kind == 'invalid' or (keys and kind is None):
                    response = JSONResponse({'detail': 'missing or invalid API key'}, status_code=401,
                                            headers={'WWW-Authenticate': 'Bearer'})
                    await response(scope, receive, send)
                    return
                # Read by api_keys.allows once the user (and so the organisation) is known.
                scope.setdefault('state', {})['api_key'] = (kind, tenant_id)
        await self.app(scope, receive, send)


def install(app: FastAPI):
    """Adds the key check, then CORS around it, so a 401 still carries CORS headers."""
    app.add_middleware(ApiKeyMiddleware)
    origins = cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
            allow_headers=['Authorization', 'X-API-Key', 'Content-Type'],
            # Keys travel in headers, never cookies.
            allow_credentials=False,
            max_age=3600,
        )

    def openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
        schema.setdefault('components', {})['securitySchemes'] = {
            'bearer': {'type': 'http', 'scheme': 'bearer', 'bearerFormat': 'JWT',
                       'description': "The signed-in user's session token from POST /agent/auth/login"},
            'apiKey': {'type': 'apiKey', 'in': 'header', 'name': 'X-API-Key', 'description': "An AGENT_API_KEYS entry (the shared app key), or an organisation's own inkl_ key"},
        }
        schema['security'] = [{'bearer': []}, {'apiKey': []}]
        app.openapi_schema = schema
        return schema

    app.openapi = openapi
