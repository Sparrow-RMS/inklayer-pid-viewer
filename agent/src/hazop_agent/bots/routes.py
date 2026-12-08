"""HTTP routes for Bots and MCP servers.

    GET    /agent/bots                       every Bot, plus the drawing-tool catalogue and the contribution list
    POST   /agent/bots                       make a Bot
    GET    /agent/bots/{id}
    PATCH  /agent/bots/{id}                  change it (authorization: omitted keeps it, "" clears it)
    DELETE /agent/bots/{id}
    POST   /agent/bots/{id}/try              {message, history?, studyId?} -> newline-delimited events (runner.py),
                                             with an empty keep-alive line while it is quiet

    GET    /agent/mcp-servers
    POST   /agent/mcp-servers                register a server (streamable HTTP or SSE)
    PATCH  /agent/mcp-servers/{id}
    DELETE /agent/mcp-servers/{id}           also removes it from every Bot
    GET    /agent/mcp-servers/{id}/tools     connect and list what it offers: the connection test

Credentials are write-only: a record says `hasAuthorization`, never the value.
"""
import json
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..auth import require
from ..streaming import STREAM_HEADERS, with_heartbeat
from . import mcp, runner, store, tools

router = APIRouter(prefix='/agent')

Kind = Literal['built-in', 'remote-ag-ui']
Transport = Literal['streamable_http', 'sse']
Contribution = Literal['nodes', 'causes', 'consequences', 'safeguards', 'recommendations', 'review']


class McpGrant(BaseModel):
    serverId: str
    allowedTools: list[str] = []


class BotIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    title: str = Field('', max_length=80)
    kind: Kind = 'built-in'
    instructions: str = Field('', max_length=8000)
    model: str = Field('', max_length=80)
    contributes: list[Contribution] = []
    tools: list[str] = []
    mcp: list[McpGrant] = []
    endpoint: str = ''
    authorization: str | None = Field(None, max_length=4000)
    enabled: bool = True


class BotPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    title: str | None = Field(None, max_length=80)
    kind: Kind | None = None
    instructions: str | None = Field(None, max_length=8000)
    model: str | None = Field(None, max_length=80)
    contributes: list[Contribution] | None = None
    tools: list[str] | None = None
    mcp: list[McpGrant] | None = None
    endpoint: str | None = None
    authorization: str | None = Field(None, max_length=4000)
    enabled: bool | None = None


class ServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str
    transport: Transport = 'streamable_http'
    authorization: str | None = Field(None, max_length=4000)


class ServerPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    url: str | None = None
    transport: Transport | None = None
    authorization: str | None = Field(None, max_length=4000)


class HistoryItem(BaseModel):
    role: Literal['user', 'assistant']
    text: str


class TryIn(BaseModel):
    message: str = Field(min_length=1)
    history: list[HistoryItem] = []
    studyId: str | None = None


def _http_url(url, what):
    parsed = urlparse(url or '')
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise HTTPException(422, f'{what} must be an http:// or https:// address')
    return url


def _check_bot(bot):
    """The rules a whole Bot (after a patch) must meet."""
    unknown = [t for t in bot['tools'] if t not in tools.CATALOGUE]
    if unknown:
        raise HTTPException(422, f"no such drawing tool: {', '.join(unknown)}")
    servers = {s['id'] for s in store.list_servers()}
    missing = [g['serverId'] for g in bot['mcp'] if g['serverId'] not in servers]
    if missing:
        raise HTTPException(422, f"no such MCP server: {', '.join(missing)}")
    if bot['kind'] == 'built-in' and not bot['instructions'].strip():
        raise HTTPException(422, 'a built-in Bot needs instructions: they are its whole job description')
    if bot['kind'] == 'remote-ag-ui':
        _http_url(bot['endpoint'], 'the agent endpoint')


def _not_found(what, ident):
    return HTTPException(404, f'no {what} {ident}')


@router.get('/bots')
def list_bots():
    return {'bots': store.list_bots(), 'drawingTools': tools.describe(), 'contributions': list(store.CONTRIBUTIONS)}


@router.post('/bots', status_code=201)
def create_bot(body: BotIn):
    fields = body.model_dump()
    fields['mcp'] = [g.model_dump() for g in body.mcp]
    _check_bot(fields)
    return store.create_bot(fields)


@router.get('/bots/{bot_id}')
def get_bot(bot_id: str):
    try:
        return store.get_bot(bot_id)
    except KeyError:
        raise _not_found('Bot', bot_id) from None


@router.patch('/bots/{bot_id}')
def update_bot(bot_id: str, body: BotPatch):
    try:
        current = store.get_bot(bot_id)
    except KeyError:
        raise _not_found('Bot', bot_id) from None
    patch = body.model_dump(exclude_unset=True)
    if 'mcp' in patch and patch['mcp'] is not None:
        patch['mcp'] = [g.model_dump() for g in body.mcp]
    patch = {k: v for k, v in patch.items() if v is not None or k == 'authorization'}
    _check_bot({**current, **{k: v for k, v in patch.items() if k != 'authorization'}})
    return store.update_bot(bot_id, patch)


@router.delete('/bots/{bot_id}', status_code=204)
def delete_bot(bot_id: str):
    try:
        store.delete_bot(bot_id)
    except KeyError:
        raise _not_found('Bot', bot_id) from None


@router.post('/bots/{bot_id}/try')
async def try_bot(bot_id: str, body: TryIn):
    try:
        store.get_bot(bot_id)
    except KeyError:
        raise _not_found('Bot', bot_id) from None

    async def stream():
        try:
            async for event in runner.run(bot_id, body.message, [h.model_dump() for h in body.history], body.studyId):
                yield json.dumps(event) + '\n'
        except Exception as err:  # noqa: BLE001 — reported to the viewer instead of a dropped stream
            yield json.dumps({'type': 'error', 'message': f'{type(err).__name__}: {err}'}) + '\n'

    # A Bot can think for minutes between events: keep-alives stop proxies closing the stream (streaming.py).
    return StreamingResponse(with_heartbeat(stream()), media_type='application/x-ndjson', headers=STREAM_HEADERS)


@router.get('/mcp-servers')
def list_servers():
    return store.list_servers()


@router.post('/mcp-servers', status_code=201)
def create_server(body: ServerIn):
    _http_url(body.url, 'the MCP server address')
    return store.create_server(body.model_dump())


@router.patch('/mcp-servers/{server_id}')
def update_server(server_id: str, body: ServerPatch):
    patch = body.model_dump(exclude_unset=True)
    if patch.get('url') is not None:
        _http_url(patch['url'], 'the MCP server address')
    patch = {k: v for k, v in patch.items() if v is not None or k == 'authorization'}
    try:
        return store.update_server(server_id, patch)
    except KeyError:
        raise _not_found('MCP server', server_id) from None


@router.delete('/mcp-servers/{server_id}', status_code=204)
def delete_server(server_id: str):
    try:
        store.delete_server(server_id)
    except KeyError:
        raise _not_found('MCP server', server_id) from None


# Opens a connection with the server's stored secret, so admin only even though it is a GET.
@router.get('/mcp-servers/{server_id}/tools', dependencies=[Depends(require('admin'))])
async def server_tools(server_id: str):
    try:
        server = store.get_server(server_id, with_secret=True)
    except KeyError:
        raise _not_found('MCP server', server_id) from None
    try:
        return {'ok': True, 'tools': await mcp.offered(server)}
    except Exception as err:  # noqa: BLE001 — the connection test reports any failure as text
        return {'ok': False, 'tools': [], 'error': _describe(err)}


def _describe(err):
    """The innermost error of an exception group (the MCP client wraps its failures in them)."""
    while isinstance(err, BaseExceptionGroup) and err.exceptions:
        err = err.exceptions[0]
    return f'{type(err).__name__}: {err}'
