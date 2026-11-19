"""MCP servers: what one offers, and the tools a Bot was granted from it.

Remote servers only (streamable HTTP or SSE). A stdio server would be a command
this machine runs on behalf of whoever registered it, which is not a power the
Bot editor should hand out.

Each granted tool is renamed `<server>__<tool>`, so two servers offering a tool
of the same name stay apart, and a Bot can only call tools named in its grant.
"""
import re

from langchain_mcp_adapters.client import MultiServerMCPClient

TIMEOUT = 20  # seconds, to connect and per request


def _connection(server):
    conn = {'transport': server['transport'], 'url': server['url'], 'timeout': TIMEOUT}
    if server.get('authorization'):
        conn['headers'] = {'Authorization': server['authorization']}
    return conn


def _key(server):
    return re.sub(r'[^a-z0-9]+', '_', server['name'].lower()).strip('_')[:24] or 'mcp'


async def _tools(server):
    client = MultiServerMCPClient({'server': _connection(server)})
    return await client.get_tools(server_name='server')


async def offered(server):
    """[{name, description}] the server offers: the Bot editor's choices, and the connection test."""
    return [{'name': t.name, 'description': (t.description or '').split('\n')[0]} for t in await _tools(server)]


async def granted(grants, servers):
    """The tools named in a Bot's grants, from servers keyed by id. Returns (tools, problems):
    a server that cannot be reached is a problem to report, not a failed run."""
    out, problems = [], []
    for grant in grants:
        server = servers.get(grant['serverId'])
        allowed = set(grant.get('allowedTools') or [])
        if not server or not allowed:
            continue
        try:
            tools = await _tools(server)
        except Exception as err:  # noqa: BLE001 — any connection failure is the same to the Bot
            problems.append(f"MCP server {server['name']} could not be reached: {type(err).__name__}: {err}")
            continue
        for t in tools:
            if t.name in allowed:
                t.name = f'{_key(server)}__{t.name}'
                out.append(t)
    return out, problems
