"""Thin wrapper over the OpenAI Responses API for the pipeline: structured-
output calls with bounded concurrency.

Retries on the transient failures a long tiled run will inevitably hit (rate
limits, 408/409/5xx, connection resets) are handled by the SDK's own
`max_retries`, which backs off exponentially and honours Retry-After — the
same policy the JS pipeline implements by hand.

The client is wrapped for LangSmith, so each call shows up as a child run of
the graph node that made it. Tracing is off unless LANGSMITH_TRACING=true.
"""
import asyncio
import json
import os

from langsmith.wrappers import wrap_openai
from openai import AsyncOpenAI

_client = None


def get_client():
    global _client
    if _client is None:
        # PIPELINE_TIMEOUT (seconds) lifts the SDK's 10-minute default for slow
        # reasoning models; a call that times out is retried from scratch.
        timeout = os.environ.get('PIPELINE_TIMEOUT')
        options = {'timeout': float(timeout)} if timeout else {}
        _client = wrap_openai(AsyncOpenAI(max_retries=4, **options))
    return _client


def model_name():
    return os.environ.get('PIPELINE_MODEL') or os.environ.get('OPENAI_MODEL') or 'gpt-5.6'


async def structured_call(*, system, content, schema, schema_name, model=None, with_usage=False):
    """One structured-output call. Returns the parsed object, or `(parsed, usage)`
    with `usage` = {'input', 'cached', 'output'} token counts when `with_usage`.

    `schema` must satisfy the strict JSON-schema subset: every property listed
    in `required`, and `additionalProperties: false` on every object. That
    subset has no free-form maps, which is why open-ended fields in the step
    schemas are modelled as {key, value} arrays rather than objects.
    """
    response = await get_client().responses.create(
        model=model or model_name(),
        input=[
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': content},
        ],
        text={'format': {'type': 'json_schema', 'name': schema_name, 'strict': True, 'schema': schema}},
    )
    parsed = json.loads(response.output_text)
    if not with_usage:
        return parsed
    usage = getattr(response, 'usage', None)
    details = getattr(usage, 'input_tokens_details', None)
    return parsed, {
        'input': getattr(usage, 'input_tokens', 0) or 0,
        'cached': getattr(details, 'cached_tokens', 0) or 0,
        'output': getattr(usage, 'output_tokens', 0) or 0,
    }


async def map_limit(items, limit, worker):
    """Runs `worker(item, index)` with at most `limit` in flight, preserving result order."""
    semaphore = asyncio.Semaphore(max(1, limit))

    async def run(item, index):
        async with semaphore:
            return await worker(item, index)

    return await asyncio.gather(*(run(item, i) for i, item in enumerate(items)))


def text_part(text):
    return {'type': 'input_text', 'text': text}


def image_part(data_url, detail='high'):
    return {'type': 'input_image', 'image_url': data_url, 'detail': detail}
