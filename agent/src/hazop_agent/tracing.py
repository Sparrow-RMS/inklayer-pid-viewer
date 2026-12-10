"""LangSmith tracing, labelled with the organisation.

Tracing is on by default whenever a LangSmith key is set (LANGSMITH_API_KEY); set
LANGSMITH_TRACING=false to switch it off. Every run carries the organisation as
`tenant_id` metadata and a `tenant:<id>` tag, so in LangSmith one organisation's
runs, and their token use and cost, are a filter away (metadata `tenant_id`, or the tag).
The id is used, not the name: names change and are easy to guess.

LangSmith is for watching and debugging, not billing: a run is missing whenever tracing is
off or LangSmith can't be reached, and traces expire. Everyone with access to the LangSmith
workspace sees every organisation's traces, so keep that access to Sparrow's own team.

    run_config(job_id, name)  config for a LangGraph/LangChain run (the pipeline, the chat)
    for_tenant()              labels every traced call made inside it (model calls outside a graph)
    traced_claude             traces one Claude call with its token use (the Anthropic SDK's
                              beta stream isn't covered by langsmith's wrap_anthropic)
"""
import os
from contextlib import contextmanager

import langsmith
from langsmith.run_helpers import get_current_run_tree

from . import tenancy

_SWITCHES = ('LANGSMITH_TRACING', 'LANGCHAIN_TRACING_V2', 'LANGCHAIN_TRACING')


def enable_by_default():
    """Turns tracing on when a LangSmith key is set and nothing says otherwise. Call once
    at start-up, after the .env is loaded and before anything is traced."""
    if any(os.environ.get(name) for name in _SWITCHES):
        return
    if os.environ.get('LANGSMITH_API_KEY') or os.environ.get('LANGCHAIN_API_KEY'):
        os.environ['LANGSMITH_TRACING'] = 'true'


def _labels():
    tenant_id = tenancy.tenant_id_or_none()
    return ({'tenant_id': tenant_id}, [f'tenant:{tenant_id}']) if tenant_id else ({}, [])


def run_config(job_id, run_name=None):
    """The config for a drawing's run: its thread (the job id) and the organisation.
    The checkpointer's thread_id stays the job id (each organisation has its own chat
    database); LangSmith's thread_id gets the organisation in front, so the same drawing
    in two organisations is two threads there too."""
    metadata, tags = _labels()
    tenant_id = metadata.get('tenant_id')
    config = {'configurable': {'thread_id': job_id},
              'metadata': {'thread_id': f'{tenant_id}:{job_id}' if tenant_id else job_id, **metadata},
              'tags': tags}
    if run_name:
        config['run_name'] = run_name
    return config


@contextmanager
def for_tenant():
    """Labels the traced runs made inside it with the current organisation (none set: unlabelled)."""
    metadata, tags = _labels()
    if not metadata:
        yield
        return
    with langsmith.tracing_context(metadata=metadata, tags=tags):
        yield


def _strip_base64(value):
    """Inputs as traced: images and PDFs sent as base64 are replaced by their size."""
    if isinstance(value, dict):
        if value.get('type') == 'base64' and isinstance(value.get('data'), str):
            return {**value, 'data': f'<{len(value["data"])} base64 characters>'}
        return {k: _strip_base64(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_strip_base64(v) for v in value]
    return value


def usage(message):
    """A Claude message's token use, in LangSmith's usage_metadata shape."""
    u = getattr(message, 'usage', None)
    if u is None:
        return None
    cache_read = getattr(u, 'cache_read_input_tokens', 0) or 0
    cache_write = getattr(u, 'cache_creation_input_tokens', 0) or 0
    input_tokens = (u.input_tokens or 0) + cache_read + cache_write
    return {'input_tokens': input_tokens, 'output_tokens': u.output_tokens or 0,
            'total_tokens': input_tokens + (u.output_tokens or 0),
            'input_token_details': {'cache_read': cache_read, 'cache_creation': cache_write}}


def claude_output(message):
    """A Claude message as a traced output."""
    if not hasattr(message, 'content'):  # a stand-in (tests) or nothing
        return {'output': message}
    return {'content': ''.join(getattr(b, 'text', '') for b in message.content if b.type == 'text'),
            'stop_reason': message.stop_reason, 'model': getattr(message, 'model', None),
            'usage_metadata': usage(message)}


def mark_claude(model):
    """Tells LangSmith which model the current run called, so it can price it."""
    run = get_current_run_tree()
    if run is not None:
        run.metadata.update({'ls_provider': 'anthropic', 'ls_model_name': model})


traced_claude = langsmith.traceable(run_type='llm', name='ChatAnthropic',
                                    process_inputs=_strip_base64, process_outputs=claude_output)
