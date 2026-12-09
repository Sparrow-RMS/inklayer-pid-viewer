"""Bots: making and changing them, their credentials, MCP servers, and running one
built-in (scripted model) and one remote (a scripted AG-UI agent)."""
import json
import socket
import sqlite3
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from mcp.server.fastmcp import FastMCP

from hazop_agent import access
from hazop_agent.auth import current_user, writes_need
from hazop_agent.bots import runner
from hazop_agent.bots.routes import router as bots_router
from hazop_agent.worksheets import db_path

from .conftest import user_as
from .test_edits_and_chat import JOB, ScriptedModel, make_job

# Bots are parked: the server doesn't mount their routes (test_tenants.py checks that), so the
# parked code is tested on an app of its own, mounted the way server.py used to.
app = FastAPI()
access.install(app)
app.include_router(bots_router, dependencies=[Depends(writes_need('admin'))])
client = TestClient(app)


@pytest.fixture(autouse=True)
def bots_admin():
    app.dependency_overrides[current_user] = lambda: user_as('admin')
    yield
    app.dependency_overrides.clear()


def bots():
    return {b['id']: b for b in client.get('/agent/bots').json()['bots']}


def new_bot(**fields):
    return client.post('/agent/bots', json={'name': 'Fire Safety', 'instructions': 'You review fire protection.', **fields})


# --- the standard team, and making and changing Bots ---------------------------------------


def test_the_standard_team_is_there_once_and_a_deleted_default_stays_deleted(jobs_dir):
    team = bots()
    assert list(team) == ['hazop-lead', 'process-engineer', 'operations', 'psm-expert', 'ehs-expert', 'ic-engineer']
    assert team['ic-engineer']['contributes'] == ['safeguards']
    # only the chair may change the node breakdown
    writers = {b for b, v in team.items() if {'merge_nodes', 'rename_node'} & set(v['tools'])}
    assert writers == {'hazop-lead'}
    assert client.delete('/agent/bots/operations').status_code == 204
    assert 'operations' not in bots()


def test_a_bot_is_made_changed_and_removed(jobs_dir):
    r = new_bot(title='Fire & gas', contributes=['safeguards'], tools=['interlock_table'])
    assert r.status_code == 201, r.text
    bot = r.json()
    assert bot['id'] == 'fire-safety' and bot['kind'] == 'built-in' and bot['tools'] == ['interlock_table']
    assert new_bot().json()['id'] == 'fire-safety-2'  # ids stay readable, for @mentions

    r = client.patch('/agent/bots/fire-safety', json={'tools': ['interlock_table', 'pipe_links'], 'enabled': False})
    assert r.status_code == 200 and r.json()['tools'] == ['interlock_table', 'pipe_links'] and r.json()['enabled'] is False
    assert r.json()['instructions'] == 'You review fire protection.'  # untouched fields are kept
    assert client.delete('/agent/bots/fire-safety').status_code == 204
    assert client.get('/agent/bots/fire-safety').status_code == 404


@pytest.mark.parametrize('fields, problem', [
    ({'instructions': ''}, 'needs instructions'),
    ({'tools': ['drop_database']}, 'no such drawing tool'),
    ({'mcp': [{'serverId': 'nope', 'allowedTools': ['x']}]}, 'no such MCP server'),
    ({'kind': 'remote-ag-ui', 'endpoint': 'ftp://agents'}, 'http:// or https://'),
    ({'contributes': ['everything']}, None),
])
def test_a_bot_that_could_not_run_is_refused(jobs_dir, fields, problem):
    r = new_bot(**fields)
    assert r.status_code == 422
    if problem:
        assert problem in r.json()['detail']


def test_a_patch_is_checked_against_the_whole_bot(jobs_dir):
    new_bot()
    r = client.patch('/agent/bots/fire-safety', json={'kind': 'remote-ag-ui'})
    assert r.status_code == 422 and 'endpoint' in r.json()['detail']


def test_a_credential_is_stored_encrypted_and_never_sent_back(jobs_dir):
    bot = new_bot(kind='remote-ag-ui', endpoint='https://agents.example.com/ag-ui', authorization='Bearer s3cret').json()
    assert bot['hasAuthorization'] is True and 'authorization' not in bot
    assert 's3cret' not in client.get('/agent/bots').text
    with sqlite3.connect(db_path()) as conn:
        stored = conn.execute("SELECT auth FROM bots WHERE id = 'fire-safety'").fetchone()[0]
    assert stored and b's3cret' not in stored

    client.patch('/agent/bots/fire-safety', json={'name': 'Fire Safety Agent'})  # omitted: kept
    assert client.get('/agent/bots/fire-safety').json()['hasAuthorization'] is True
    client.patch('/agent/bots/fire-safety', json={'authorization': ''})  # empty: cleared
    assert client.get('/agent/bots/fire-safety').json()['hasAuthorization'] is False


# --- MCP servers ---------------------------------------------------------------------------------


@pytest.fixture(scope='module')
def plant_mcp():
    """A real MCP server over streamable HTTP, with two tools."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = FastMCP('plant', host='127.0.0.1', port=port)

    @server.tool()
    def design_pressure(tag: str) -> str:
        """Design pressure of an item of equipment."""
        return f'{tag}: 3.5 barg'

    @server.tool()
    def delete_records() -> str:
        """Deletes everything."""
        return 'deleted'

    uv = uvicorn.Server(uvicorn.Config(server.streamable_http_app(), host='127.0.0.1', port=port, log_level='warning'))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not uv.started and time.time() < deadline:
        time.sleep(0.05)
    yield f'http://127.0.0.1:{port}/mcp'
    uv.should_exit = True
    thread.join(5)


def test_an_mcp_server_is_registered_tested_and_its_tools_listed(jobs_dir, plant_mcp):
    server = client.post('/agent/mcp-servers', json={'name': 'Plant data', 'url': plant_mcp}).json()
    listed = client.get(f"/agent/mcp-servers/{server['id']}/tools").json()
    assert listed['ok'] is True
    assert {t['name'] for t in listed['tools']} == {'design_pressure', 'delete_records'}


def test_an_unreachable_mcp_server_is_reported_not_raised(jobs_dir):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]  # closed again: nothing listens there
    server = client.post('/agent/mcp-servers', json={'name': 'Down', 'url': f'http://127.0.0.1:{port}/mcp'}).json()
    listed = client.get(f"/agent/mcp-servers/{server['id']}/tools").json()
    assert listed['ok'] is False and listed['error']


def test_removing_an_mcp_server_removes_it_from_every_bot(jobs_dir, plant_mcp):
    server = client.post('/agent/mcp-servers', json={'name': 'Plant data', 'url': plant_mcp}).json()
    new_bot(mcp=[{'serverId': server['id'], 'allowedTools': ['design_pressure']}])
    assert client.delete(f"/agent/mcp-servers/{server['id']}").status_code == 204
    assert client.get('/agent/bots/fire-safety').json()['mcp'] == []


async def collect(gen):
    return [e async for e in gen]


async def test_a_built_in_bot_uses_its_drawing_tools_and_only_the_granted_mcp_tools(jobs_dir, plant_mcp, monkeypatch):
    make_job()
    server = client.post('/agent/mcp-servers', json={'name': 'Plant data', 'url': plant_mcp}).json()
    new_bot(tools=['list_nodes'], mcp=[{'serverId': server['id'], 'allowedTools': ['design_pressure']}])
    offered = {}

    class Model(ScriptedModel):
        def bind_tools(self, tools, **kwargs):
            offered['names'] = [t.name for t in tools]
            return self

    monkeypatch.setattr(runner, 'chat_model', lambda bot: Model(messages=iter([
        AIMessage('', tool_calls=[{'name': 'list_nodes', 'id': 'c1', 'args': {}},
                                  {'name': 'plant_data__design_pressure', 'id': 'c2', 'args': {'tag': 'TK-01'}}]),
        AIMessage('TK-01 is designed for 3.5 barg.'),
    ])))
    events = await collect(runner.run('fire-safety', 'what is the design pressure of TK-01?', study_id=JOB))
    assert offered['names'] == ['list_nodes', 'plant_data__design_pressure']  # delete_records was never offered
    assert [(e['type'], e.get('name'), e.get('source')) for e in events] == [
        ('tool', 'list_nodes', 'drawing'), ('tool', 'plant_data__design_pressure', 'mcp'), ('message', None, None)]


@pytest.mark.parametrize('provider, model, expect', [
    ('openai', '', ('ChatOpenAI', 'gpt-5.6')),
    ('anthropic', '', ('ChatAnthropic', 'claude-opus-5-5')),
    ('openai', 'claude-sonnet-5-5', ('ChatAnthropic', 'claude-sonnet-5-5')),
    ('anthropic', 'gpt-5.5', ('ChatOpenAI', 'gpt-5.5')),
])
def test_a_built_in_bot_runs_on_the_pipelines_provider_unless_it_names_a_model(monkeypatch, provider, model, expect):
    monkeypatch.setenv('PIPELINE_PROVIDER', provider)
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test')
    for name in ('PIPELINE_MODEL', 'OPENAI_MODEL', 'ANTHROPIC_PIPELINE_MODEL'):
        monkeypatch.delenv(name, raising=False)
    chosen = runner.chat_model({'model': model})
    assert (type(chosen).__name__, getattr(chosen, 'model_name', None) or chosen.model) == expect


# --- your own agent, over AG-UI ----------------------------------------------------------------


def sse(*events):
    return ''.join(f'data: {json.dumps(e)}\n\n' for e in events)


def scripted_agent(runs, seen):
    """A fake AG-UI agent: answers each POST with the next scripted event list, and records the input."""
    script = iter(runs)

    def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, text=sse(*next(script)), headers={'content-type': 'text/event-stream'})

    return httpx.MockTransport(handle)


def tool_call(cid, name, args):
    return [{'type': 'TOOL_CALL_START', 'toolCallId': cid, 'toolCallName': name},
            {'type': 'TOOL_CALL_ARGS', 'toolCallId': cid, 'delta': json.dumps(args)},
            {'type': 'TOOL_CALL_END', 'toolCallId': cid}]


def text(t):
    return [{'type': 'TEXT_MESSAGE_START', 'messageId': 'm', 'role': 'assistant'},
            {'type': 'TEXT_MESSAGE_CONTENT', 'messageId': 'm', 'delta': t},
            {'type': 'TEXT_MESSAGE_END', 'messageId': 'm'}]


async def test_your_own_agent_gets_the_granted_tools_and_its_calls_are_run_here(jobs_dir):
    make_job()
    new_bot(kind='remote-ag-ui', endpoint='https://agents.example.com/ag-ui', instructions='', tools=['list_nodes'],
            authorization='Bearer s3cret')
    seen = []
    transport = scripted_agent([
        [{'type': 'RUN_STARTED'}, *tool_call('t1', 'list_nodes', {}), *tool_call('t2', 'merge_nodes', {'node_ids': ['a']}),
         {'type': 'RUN_FINISHED'}],
        [{'type': 'RUN_STARTED'}, *text('The drawing has 3 nodes.'), {'type': 'RUN_FINISHED'}],
    ], seen)
    events = await collect(runner.run('fire-safety', 'how many nodes?', study_id=JOB, transport=transport))

    assert [(e['type'], e.get('name')) for e in events] == [('tool', 'list_nodes'), ('refused', 'merge_nodes'), ('message', None)]
    assert events[-1]['text'] == 'The drawing has 3 nodes.'
    first, second = seen
    assert [t['name'] for t in first['tools']] == ['list_nodes']  # only what it was granted
    assert first['messages'][-1] == {'id': first['messages'][-1]['id'], 'role': 'user', 'content': 'how many nodes?'}
    assert 'N1 Tank 1' in first['context'][0]['value']  # it is told about the drawing
    # the second run carries the call and both results: the real one and the refusal
    results = {m['toolCallId']: m['content'] for m in second['messages'] if m['role'] == 'tool'}
    assert 'N1 Tank 1' in results['t1'] and results['t2'].startswith('Refused')


async def test_an_agent_that_errors_or_is_unreachable_is_reported(jobs_dir):
    new_bot(kind='remote-ag-ui', endpoint='https://agents.example.com/ag-ui', instructions='')
    erroring = scripted_agent([[{'type': 'RUN_STARTED'}, {'type': 'RUN_ERROR', 'message': 'model overloaded'}]], [])
    events = await collect(runner.run('fire-safety', 'hello', transport=erroring))
    assert events[-1]['type'] == 'error' and 'model overloaded' in events[-1]['message']

    down = httpx.MockTransport(lambda request: httpx.Response(503, text='unavailable'))
    events = await collect(runner.run('fire-safety', 'hello', transport=down))
    assert events[-1]['type'] == 'error' and '503' in events[-1]['message']


def test_try_streams_events_and_a_switched_off_bot_does_not_run(jobs_dir):
    new_bot(enabled=False)
    r = client.post('/agent/bots/fire-safety/try', json={'message': 'hello'})
    events = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    assert events == [{'type': 'error', 'message': 'Fire Safety is switched off.'}]
    assert client.post('/agent/bots/nobody/try', json={'message': 'hello'}).status_code == 404


def test_bots_and_mcp_servers_need_the_agents_api_key(jobs_dir, monkeypatch):
    monkeypatch.setenv('AGENT_API_KEYS', 'viewer-key')
    for path in ('/agent/bots', '/agent/mcp-servers'):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={'Authorization': 'Bearer viewer-key'}).status_code == 200
    assert client.post('/agent/bots', json={'name': 'X', 'instructions': 'y'}).status_code == 401
