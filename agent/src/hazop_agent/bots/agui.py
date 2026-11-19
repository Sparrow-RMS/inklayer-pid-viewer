"""The client side of AG-UI, for Bots that are somebody's own agent.

One run is one POST of a RunAgentInput; the agent answers with a stream of
Server-Sent Events. The tool loop stays here, as it does in OpenBot: the Bot's
granted tools are offered in the run's `tools`, a call the agent makes ends its
run, this server runs the call (or refuses one it was not granted) and starts
the next run with the result. So the agent works on the drawing and the MCP
servers without ever reaching them itself.

Events read: TEXT_MESSAGE_START / _CONTENT / _END, TOOL_CALL_START / _ARGS /
_END, RUN_ERROR; the rest (RUN_STARTED, STEP_*, STATE_*, ...) are ignored. The
TEXT_MESSAGE_CHUNK and TOOL_CALL_CHUNK shorthands are read too.
"""
import json
import uuid

import httpx

TIMEOUT = httpx.Timeout(30.0, read=300.0)


class AgUiError(Exception):
    pass


def message_id():
    return uuid.uuid4().hex


def _events(lines):
    """`data:` payloads of an SSE stream as dicts; a multi-line event is joined first."""
    async def gen():
        data = []
        async for line in lines:
            if line.startswith('data:'):
                data.append(line[5:].lstrip())
            elif not line.strip() and data:
                yield json.loads('\n'.join(data))
                data = []
        if data:
            yield json.loads('\n'.join(data))
    return gen()


async def run_once(endpoint, *, authorization, thread_id, messages, tools, context, transport=None):
    """One run. Returns (text, tool_calls) where tool_calls is [{id, name, args}]."""
    body = {'threadId': thread_id, 'runId': message_id(), 'state': {}, 'messages': messages, 'tools': tools, 'context': context,
            'forwardedProps': {}}
    headers = {'Accept': 'text/event-stream', 'Content-Type': 'application/json'}
    if authorization:
        headers['Authorization'] = authorization
    texts, calls, order = {}, {}, []
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport) as client:
        async with client.stream('POST', endpoint, json=body, headers=headers) as response:
            if response.status_code >= 400:
                await response.aread()
                raise AgUiError(f'the agent answered {response.status_code}: {response.text[:300]}')
            async for event in _events(response.aiter_lines()):
                kind = event.get('type')
                if kind in ('TEXT_MESSAGE_START', 'TEXT_MESSAGE_CONTENT', 'TEXT_MESSAGE_CHUNK'):
                    mid = event.get('messageId') or 'text'
                    texts[mid] = texts.get(mid, '') + (event.get('delta') or '')
                elif kind in ('TOOL_CALL_START', 'TOOL_CALL_ARGS', 'TOOL_CALL_CHUNK'):
                    cid = event.get('toolCallId')
                    if cid not in calls:
                        calls[cid] = {'id': cid, 'name': event.get('toolCallName') or '', 'args': ''}
                        order.append(cid)
                    calls[cid]['name'] = calls[cid]['name'] or event.get('toolCallName') or ''
                    calls[cid]['args'] += event.get('delta') or ''
                elif kind == 'RUN_ERROR':
                    raise AgUiError(event.get('message') or 'the agent reported an error')
    out = []
    for cid in order:
        call = calls[cid]
        try:
            args = json.loads(call['args']) if call['args'].strip() else {}
        except json.JSONDecodeError:
            args = None  # reported back to the agent as a refused call
        out.append({'id': cid, 'name': call['name'], 'args': args, 'raw': call['args']})
    return ''.join(texts.values()).strip(), out


def assistant_message(text, calls):
    message = {'id': message_id(), 'role': 'assistant', 'content': text or ''}
    if calls:
        message['toolCalls'] = [{'id': c['id'], 'type': 'function', 'function': {'name': c['name'], 'arguments': c['raw'] or '{}'}}
                                for c in calls]
    return message


def tool_message(call_id, content):
    return {'id': message_id(), 'role': 'tool', 'toolCallId': call_id, 'content': content}
