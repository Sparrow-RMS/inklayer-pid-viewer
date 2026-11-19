"""Running one Bot on one message: the editor's "Try it", and the step the team runs build on.

    run(bot_id, message, history=[...], study_id=None)  ->  async events:
        {type: tool, name, args, source}   the Bot used a tool (source: drawing | mcp)
        {type: refused, name, reason}      it asked for a tool it was not granted
        {type: nodes, document}            a tool changed the node breakdown
        {type: notice, text}               something it was given is unavailable (an MCP server down)
        {type: message, text}              its answer
        {type: error, message}

A run keeps no conversation of its own; the caller passes the history. Drawing
tools need a study: without one the Bot is run with its MCP tools only.
"""
import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

from ..chat import thread_config
from ..pipeline import llm
from . import agui, mcp, store, tools

MAX_REMOTE_ROUNDS = 12

COMMON = """You are a member of a HAZOP team, working in a P&ID review app on one drawing.
The person writing to you is a member of the human team. Use your tools to look things up
before you answer; answer from what they return, not from memory."""


def _text(message):
    content = message.content
    if isinstance(content, str):
        return content
    return ''.join(part.get('text', '') for part in content if isinstance(part, dict) and part.get('type') in ('text', 'output_text'))


async def _granted_tools(bot, study_id):
    drawing = tools.granted(bot['tools']) if study_id else []
    servers = {s['id']: store.get_server(s['id'], with_secret=True) for s in store.list_servers()}
    remote, problems = await mcp.granted(bot['mcp'], servers)
    notices = list(problems)
    if bot['tools'] and not study_id:
        notices.append('No drawing is open, so the drawing tools are not available in this run.')
    return drawing, remote, notices


async def run(bot_id, message, history=(), study_id=None, transport=None):
    bot = store.get_bot(bot_id, with_secret=True)
    if not bot['enabled']:
        yield {'type': 'error', 'message': f"{bot['name']} is switched off."}
        return
    drawing, remote, notices = await _granted_tools(bot, study_id)
    for text in notices:
        yield {'type': 'notice', 'text': text}
    source = {t.name: 'drawing' for t in drawing} | {t.name: 'mcp' for t in remote}
    runner = _run_builtin if bot['kind'] == 'built-in' else _run_remote
    async for event in runner(bot, message, history, study_id, [*drawing, *remote], source, transport):
        yield event


def chat_model(bot):
    """The model a built-in Bot runs on: the pipeline's provider (PIPELINE_PROVIDER) and model by
    default. A model named on the Bot picks its own provider: claude-* runs on Anthropic, any other
    name on OpenAI."""
    name = bot['model'].strip()
    provider = ('anthropic' if name.startswith('claude') else 'openai') if name else llm.provider()
    if provider == 'anthropic':
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=name or llm.anthropic_model_name(), max_tokens=8192)
    return ChatOpenAI(model=name or llm.openai_model_name(), use_responses_api=True)


def _system(bot, study_id):
    parts = [COMMON, f"You are {bot['name']}" + (f", {bot['title']}" if bot['title'] else '') + '.', bot['instructions']]
    if study_id:
        parts.append(tools.drawing_context(study_id))
    return '\n\n'.join(p for p in parts if p)


async def _run_builtin(bot, message, history, study_id, granted, source, _transport):
    agent = create_react_agent(chat_model(bot), granted, prompt=SystemMessage(_system(bot, study_id)), name=bot['id'])
    messages = [HumanMessage(m['text']) if m['role'] == 'user' else AIMessage(m['text']) for m in history]
    config = {**(thread_config(study_id) if study_id else {}), 'run_name': f"bot-{bot['id']}"}
    async for update in agent.astream({'messages': [*messages, HumanMessage(message)]}, config=config, stream_mode='updates'):
        for step, value in update.items():
            for m in (value or {}).get('messages', []):
                if isinstance(m, AIMessage):
                    for call in m.tool_calls:
                        yield {'type': 'tool', 'name': call['name'], 'args': call['args'], 'source': source.get(call['name'], 'drawing')}
                    if not m.tool_calls and _text(m).strip():
                        yield {'type': 'message', 'text': _text(m)}
                elif step == 'tools' and isinstance(m, ToolMessage) and m.name in tools.REPAINTS and study_id:
                    yield tools.repaint(study_id)


async def _run_remote(bot, message, history, study_id, granted, source, transport):
    by_name = {t.name: t for t in granted}
    offered = [tools.as_ag_ui(t) for t in granted]
    context = [{'description': 'Your role in this team', 'value': _system(bot, study_id)}]
    messages = [{'id': agui.message_id(), 'role': m['role'], 'content': m['text']} for m in history]
    messages.append({'id': agui.message_id(), 'role': 'user', 'content': message})
    thread_id = f"{bot['id']}:{study_id or 'no-study'}"
    config = thread_config(study_id) if study_id else {}
    for _ in range(MAX_REMOTE_ROUNDS):
        try:
            text, calls = await agui.run_once(bot['endpoint'], authorization=bot.get('authorization'), thread_id=thread_id,
                                              messages=messages, tools=offered, context=context, transport=transport)
        except Exception as err:  # noqa: BLE001 — an unreachable or broken agent is reported, not raised
            yield {'type': 'error', 'message': f"{bot['name']} could not be reached at {bot['endpoint']}: {err}"}
            return
        if text and not calls:
            yield {'type': 'message', 'text': text}
        if not calls:
            if not text:
                yield {'type': 'error', 'message': f"{bot['name']} answered with nothing."}
            return
        messages.append(agui.assistant_message(text, calls))
        for call in calls:
            result = await _call(call, by_name, source, config, study_id)
            for event in result['events']:
                yield event
            messages.append(agui.tool_message(call['id'], result['content']))
    yield {'type': 'error', 'message': f"{bot['name']} was stopped after {MAX_REMOTE_ROUNDS} rounds of tool calls without an answer."}


async def _call(call, by_name, source, config, study_id):
    """Runs one tool call a remote agent made, if it was granted. Its result goes back to the agent."""
    name = call['name']
    if name not in by_name:
        reason = 'not a tool this Bot was given'
        return {'events': [{'type': 'refused', 'name': name, 'reason': reason}], 'content': f'Refused: {name} is {reason}.'}
    if call['args'] is None:
        return {'events': [{'type': 'refused', 'name': name, 'reason': 'arguments were not valid JSON'}],
                'content': 'Refused: the arguments were not valid JSON.'}
    events = [{'type': 'tool', 'name': name, 'args': call['args'], 'source': source[name]}]
    try:
        out = await by_name[name].ainvoke(call['args'], config=config)
    except Exception as err:  # noqa: BLE001 — the agent is told, and can try again
        return {'events': events, 'content': f'The tool failed: {type(err).__name__}: {err}'}
    if name in tools.REPAINTS and study_id:
        events.append(tools.repaint(study_id))
    return {'events': events, 'content': out if isinstance(out, str) else json.dumps(out, default=str)}
