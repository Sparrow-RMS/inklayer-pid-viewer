"""Keeps the pictures out of what the harness sends to LangSmith, which refuses a trace over 20 MB.

The agent looks at rendered PNGs, so its messages carry base64 images (OpenAI `image_url` data URLs, Anthropic
`source.data`, LangChain `base64` blocks) and a full run is far over the limit. The local trace/events.jsonl and
what the model sees are untouched: this is only the `hide_inputs` / `hide_outputs` hook of the LangSmith client the
tracing uses (langsmith.configure(client=...) makes it the one LangChain's tracer picks up).
"""
import re

BASE64 = re.compile(r'[A-Za-z0-9+/=_-]+')
DATA_URL = re.compile(r'data:(?:image|application)/([\w.+-]+);base64,')
MIN_BLOB = 2000  # characters; a shorter string is kept whatever it is
MAX_DEPTH = 60
SIGNATURES = (('iVBORw0KGgo', 'png'), ('/9j/', 'jpeg'), ('R0lGOD', 'gif'), ('UklGR', 'webp'))
DATA_KEYS = ('data', 'base64', 'image_data')  # Anthropic `source.data`, LangChain `base64`


def _kb(chars):
    return max(1, round(chars * 3 / 4 / 1024))  # the decoded size of base64 text


def _blob(text, kind=None):
    """The placeholder for a base64 string, or None if the string is ordinary text."""
    if len(text) < MIN_BLOB:
        return None
    match = DATA_URL.match(text)
    if match:
        return f'[image omitted: {match.group(1)} {_kb(len(text) - match.end())} KB]'
    if not (BASE64.fullmatch(text[:256]) and BASE64.fullmatch(text)):  # a space or a newline within the first lines: text
        return None
    kind = kind or next((name for prefix, name in SIGNATURES if text.startswith(prefix)), None)
    return f'[{"image" if kind else "base64"} omitted: {kind or "data"} {_kb(len(text))} KB]'


def _kind(block):
    media = block.get('media_type') or block.get('mime_type') or ''
    return media.split('/')[-1] or None


def omit_images(value, depth=0):
    """`value` with every base64 image or blob replaced by a short note. Builds new containers where something changed
    and returns the same object where nothing did (never edits its argument); never raises, returning `value` as it was."""
    try:
        return _omit(value, depth)
    except Exception:  # noqa: BLE001  # reason: a hook that fails would lose the trace, or the run
        return value


def _omit(value, depth):
    if depth > MAX_DEPTH:
        return value
    if isinstance(value, str):
        return _blob(value) or value
    if isinstance(value, (bytes, bytearray)):
        return f'[bytes omitted: {_kb(len(value) * 4 / 3)} KB]' if len(value) >= MIN_BLOB else value
    if isinstance(value, dict):
        changed, out = False, {}
        for key, item in value.items():
            new = _blob(item, _kind(value)) if key in DATA_KEYS and isinstance(item, str) else None
            new = new or _omit(item, depth + 1)
            changed = changed or new is not item
            out[key] = new
        return out if changed else value
    if isinstance(value, (list, tuple)):
        items = [_omit(item, depth + 1) for item in value]
        return value if all(a is b for a, b in zip(items, value)) else items
    content = getattr(value, 'content', None)  # a LangChain message: its content may be a list of blocks
    if isinstance(content, list) and hasattr(value, 'model_dump'):
        new = _omit(content, depth + 1)
        return value if new is content else {**value.model_dump(), 'content': new}  # LangSmith serializes a message as its dump anyway
    return value


def hide_images_in_langsmith():
    """Makes LangSmith tracing use a client that drops images from inputs and outputs. True if tracing is on and it was set up."""
    from langsmith.utils import tracing_is_enabled
    if not tracing_is_enabled():
        return False
    import langsmith
    langsmith.configure(client=langsmith.Client(hide_inputs=omit_images, hide_outputs=omit_images))
    return True
