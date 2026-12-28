"""What each organisation's AI use costs: one usage record per model call.

Every model call made for an organisation (the pipeline, worksheet drafts, the chat, the
3D views, the survey) is recorded in usage_records in accounts.sqlite3, with its tokens,
the model, what it was for (feature) and the drawing (job id), and its cost in US dollars
at the price the model has when the call is made. The operator console's billing view
(operators.py) adds them up per organisation and month. This, not LangSmith, is the record
for billing: it is written whether tracing is on or not, and never expires.

A call made for no organisation (building the reference library from the CLI) isn't recorded.
Recording never fails a call: a problem is logged and the call goes on.

Prices are per million tokens. Claude's are built in (list prices, Anthropic first-party API);
any other model, or a change, goes in a JSON file named by MODEL_PRICES_FILE:

    {"gpt-5.6": {"input": 1.25, "output": 10, "cacheRead": 0.125}}

A call on a model without a price is still recorded with its tokens, with no cost; the
console says how many such calls there are, so a missing price is noticed.
"""
import json
import logging
import os
import uuid
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

from . import tenancy

log = logging.getLogger(__name__)

# US dollars per million tokens: input, output, cache read, cache write (5-minute cache: 1.25x input).
# Claude Haiku 5.5's price is for prompts up to 100K tokens; longer ones cost more and are under-counted here.
BUILT_IN_PRICES = {
    'claude-opus-5-5': {'input': 4.0, 'output': 20.0, 'cacheRead': 0.20, 'cacheWrite': 5.0},
    'claude-sonnet-5-5': {'input': 2.0, 'output': 10.0, 'cacheRead': 0.10, 'cacheWrite': 2.5},
    'claude-haiku-5-5': {'input': 0.10, 'output': 0.50, 'cacheRead': 0.01, 'cacheWrite': 0.125},
    'claude-fable-5-2': {'input': 8.0, 'output': 40.0, 'cacheRead': 0.20, 'cacheWrite': 10.0},
}

FEATURES = ('pipeline', 'worksheet', 'chat', '3d-view', '3d-nodes', 'survey', 'client-review', 'other')

# What the current work is for, and on which drawing: set where the work starts (activity()).
_activity: ContextVar[tuple[str, str | None]] = ContextVar('usage_activity', default=('other', None))


@contextmanager
def activity(feature, job_id=None):
    """Records the model calls made inside it as this feature, on this drawing."""
    token = _activity.set((feature, job_id))
    try:
        yield
    finally:
        _activity.reset(token)


def begin(feature, job_id=None):
    """Like activity(), for the start of work that runs in its own task or request (an asyncio
    task, a streamed response, a route): its context is its own, so nothing needs undoing."""
    _activity.set((feature, job_id))


def prices():
    """{model: {input, output, cacheRead, cacheWrite}} in US dollars per million tokens."""
    table = {k: dict(v) for k, v in BUILT_IN_PRICES.items()}
    path = os.environ.get('MODEL_PRICES_FILE')
    if path:
        try:
            for model, price in json.loads(open(path).read()).items():
                table[model] = {**table.get(model, {}), **price}
        except (OSError, ValueError, AttributeError) as err:
            log.warning('MODEL_PRICES_FILE %s could not be read (%s); using the built-in prices', path, err)
    return table


def _price_of(model):
    table = prices()
    if model in table:
        return table[model]
    # A dated or suffixed id (e.g. claude-opus-5-5-fast is not one; "gpt-5.6-2026-01-01" is) falls back to its base name.
    base = next((m for m in sorted(table, key=len, reverse=True) if model.startswith(m + '-')), None)
    return table.get(base)


def cost(model, input_tokens=0, output_tokens=0, cache_read=0, cache_write=0):
    """The call's cost in US dollars, or None when the model has no price."""
    price = _price_of(model)
    if not price or 'input' not in price or 'output' not in price:
        return None
    return (input_tokens * price['input'] + output_tokens * price['output']
            + cache_read * price.get('cacheRead', price['input'])
            + cache_write * price.get('cacheWrite', price['input'])) / 1_000_000


def record(provider, model, input_tokens=0, output_tokens=0, cache_read=0, cache_write=0):
    """One model call. input_tokens are the uncached input tokens."""
    tenant_id = tenancy.tenant_id_or_none()
    if not tenant_id:
        log.debug('model call for no organisation (%s): not recorded', model)
        return
    feature, job_id = _activity.get()
    try:
        from .auth import _connect  # auth's database; imported here, as auth imports modules that import this
        with closing(_connect()) as conn, conn:
            conn.execute('INSERT INTO usage_records (id, tenant_id, at, feature, job_id, provider, model, input_tokens, output_tokens, '
                         'cache_read_tokens, cache_write_tokens, cost_usd) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                         (uuid.uuid4().hex, tenant_id, datetime.now(timezone.utc).isoformat(), feature, job_id, provider, model,
                          input_tokens, output_tokens, cache_read, cache_write,
                          cost(model, input_tokens, output_tokens, cache_read, cache_write)))
    except Exception:  # noqa: BLE001 — billing must never break the work it records
        log.exception('could not record usage of %s for organisation %s', model, tenant_id)


def _n(obj, name):
    """A token count from a usage object, 0 when it is missing or not a number."""
    value = getattr(obj, name, 0) if obj is not None else 0
    return value if isinstance(value, int) else 0


def record_claude(message, model=None):
    """A Claude message (its usage block). The model that served it wins: a fallback may have run."""
    u = getattr(message, 'usage', None)
    if u is None:
        return
    record('anthropic', getattr(message, 'model', None) or model or 'unknown',
           input_tokens=_n(u, 'input_tokens'), output_tokens=_n(u, 'output_tokens'),
           cache_read=_n(u, 'cache_read_input_tokens'), cache_write=_n(u, 'cache_creation_input_tokens'))


def record_openai(response, model):
    """An OpenAI Responses API response. Its input_tokens include the cached ones."""
    u = getattr(response, 'usage', None)
    if u is None:
        return
    cached = _n(getattr(u, 'input_tokens_details', None), 'cached_tokens')
    record('openai', getattr(response, 'model', None) or model,
           input_tokens=max(0, _n(u, 'input_tokens') - cached), output_tokens=_n(u, 'output_tokens'), cache_read=cached)


def record_langchain(message, model):
    """A LangChain AIMessage (the chat). Its usage_metadata input_tokens include the cached ones."""
    u = getattr(message, 'usage_metadata', None)
    if not u:
        return
    cached = (u.get('input_token_details') or {}).get('cache_read', 0) or 0
    name = (getattr(message, 'response_metadata', None) or {}).get('model_name') or model
    record('openai', name, input_tokens=max(0, (u.get('input_tokens') or 0) - cached),
           output_tokens=u.get('output_tokens') or 0, cache_read=cached)
