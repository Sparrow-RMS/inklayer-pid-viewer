"""A small tool-use loop on Claude's Messages API, for the survey agent.

The survey looks at the drawing the way an engineer does: the whole sheet
first, then zooms into whatever it can't read. Tool results carry images, so
this talks to the Messages API directly (the client is wrapped for LangSmith,
so each call shows up under the stage that made it).

A stage either ends with the agent's final text, or, when it has a `submit`
tool, with a submission that the stage's validator accepts. A rejected
submission goes back to the agent as a tool error so it can fix it.
"""
import json
import os
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from anthropic import AsyncAnthropic
from langsmith.wrappers import wrap_anthropic

from .. import usage
from ..pipeline import llm

_client = None

# Old zoom images are dropped from the conversation once there are this many,
# down to KEEP_IMAGES, so a long survey stays inside the context window. Done
# in batches so the cached prompt prefix survives most turns.
MAX_IMAGES = 14
KEEP_IMAGES = 6
MAX_TOKENS = 32000


def client():
    global _client
    if _client is None:
        timeout = os.environ.get('PIPELINE_TIMEOUT')
        options = {'timeout': float(timeout)} if timeout else {}
        _client = wrap_anthropic(AsyncAnthropic(max_retries=4, **options))
    return _client


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    # Returns the tool_result content: a string or a list of text/image blocks.
    run: Callable[[dict], Awaitable[Any]]


@dataclass
class Submit:
    """The tool that ends a stage. `check` returns a list of problems; empty means accepted."""
    name: str
    description: str
    schema: dict
    check: Callable[[dict], list]
    # After this many rejected submissions the last one is accepted with its problems recorded.
    max_rejections: int = 2


@dataclass
class Outcome:
    text: str = ''
    submission: dict | None = None
    problems: list = field(default_factory=list)
    turns: int = 0
    tool_calls: int = 0


class _Rejected(Exception):
    pass


def _prune_images(messages):
    spots = []
    for m in messages:
        if m['role'] != 'user' or not isinstance(m['content'], list):
            continue
        for block in m['content']:
            if isinstance(block, dict) and block.get('type') == 'tool_result' and isinstance(block.get('content'), list):
                for i, part in enumerate(block['content']):
                    if part.get('type') == 'image':
                        spots.append((block['content'], i))
    if len(spots) <= MAX_IMAGES:
        return
    for content, i in spots[:-KEEP_IMAGES]:
        content[i] = {'type': 'text', 'text': '[image dropped to save context; zoom again if you need it]'}


async def _call(system, messages, tools):
    effort = os.environ.get('ANTHROPIC_PIPELINE_EFFORT') or 'high'
    async with client().messages.stream(
        model=llm.anthropic_model_name(),
        max_tokens=MAX_TOKENS,
        system=system,
        messages=messages,
        tools=tools,
        output_config={'effort': effort},
        cache_control={'type': 'ephemeral'},
    ) as stream:
        message = await stream.get_final_message()
    usage.record_claude(message, llm.anthropic_model_name())
    if message.stop_reason == 'refusal':
        raise RuntimeError('Claude declined the request')
    if message.stop_reason == 'max_tokens':
        raise RuntimeError(f'Claude ran out of output tokens ({message.usage.output_tokens}) mid-answer')
    return message


async def run(*, system, prompt, tools, submit=None, max_turns=60, on_event=None):
    """Runs one stage. `prompt` is the first user message (a string or content blocks)."""
    emit = on_event or (lambda e: None)
    by_name = {t.name: t for t in tools}
    specs = [{'name': t.name, 'description': t.description, 'input_schema': t.schema} for t in tools]
    if submit:
        specs.append({'name': submit.name, 'description': submit.description, 'input_schema': submit.schema})
    messages = [{'role': 'user', 'content': prompt}]
    outcome = Outcome()
    rejections = 0
    nudged = False

    for turn in range(1, max_turns + 1):
        outcome.turns = turn
        _prune_images(messages)
        message = await _call(system, messages, specs)
        messages.append({'role': 'assistant', 'content': message.content})
        text = ''.join(b.text for b in message.content if b.type == 'text').strip()
        if text:
            emit({'type': 'thought', 'text': text})
        calls = [b for b in message.content if b.type == 'tool_use']

        if not calls:
            if not submit:
                outcome.text = text
                return outcome
            if nudged:
                raise RuntimeError(f'the agent stopped without calling {submit.name}')
            nudged = True
            messages.append({'role': 'user', 'content': f'Call {submit.name} with your answer to finish.'})
            continue

        results = []
        done = False
        for call in calls:
            outcome.tool_calls += 1
            emit({'type': 'tool', 'name': call.name, 'args': call.input})
            if submit and call.name == submit.name:
                problems = submit.check(call.input)
                if problems and rejections < submit.max_rejections:
                    rejections += 1
                    emit({'type': 'rejected', 'problems': problems})
                    listed = '\n'.join(f'- {p}' for p in problems)
                    results.append({'type': 'tool_result', 'tool_use_id': call.id, 'is_error': True,
                                    'content': f'Not accepted yet. Fix these and submit again:\n{listed}'})
                    continue
                outcome.submission, outcome.problems, done = call.input, problems, True
                results.append({'type': 'tool_result', 'tool_use_id': call.id, 'content': 'Accepted.'})
                continue
            tool = by_name.get(call.name)
            if tool is None:
                results.append({'type': 'tool_result', 'tool_use_id': call.id, 'is_error': True, 'content': f'There is no tool {call.name}.'})
                continue
            try:
                content = await tool.run(call.input)
                results.append({'type': 'tool_result', 'tool_use_id': call.id,
                                'content': content if isinstance(content, list) else str(content)})
            except Exception as err:  # noqa: BLE001 — the agent is told and can adjust
                results.append({'type': 'tool_result', 'tool_use_id': call.id, 'is_error': True,
                                'content': f'{type(err).__name__}: {err}'})
        if not done and turn == max_turns - 3:
            finish = f'call {submit.name} with your answer' if submit else 'write your final answer'
            results.append({'type': 'text', 'text': f'You have 3 turns left: stop looking and {finish} now.'})
        messages.append({'role': 'user', 'content': results})
        if done:
            return outcome

    raise RuntimeError(f'the agent did not finish within {max_turns} turns')


def as_json(value):
    return json.dumps(value, ensure_ascii=False)
