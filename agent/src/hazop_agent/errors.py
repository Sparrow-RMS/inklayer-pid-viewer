"""What a customer may read when a model call (or anything behind it) fails.

An exception's text can carry the provider's reply, a fragment of the API key, request ids,
URLs and class names: none of that may reach a client. `public_error` logs the original once,
with the organisation and drawing, and returns one of four fixed sentences instead.
"""
import logging
import re

from . import tenancy, usage

log = logging.getLogger(__name__)

AUTH = 'The AI service rejected this request. Please contact Sparrow support.'
BUSY = 'The AI service is busy right now. Please try again in a few minutes.'
UNREACHABLE = 'The AI service could not be reached. Please try again.'
OTHER = 'Something went wrong while processing this drawing. Please contact Sparrow support.'

_SENTENCES = {AUTH, BUSY, UNREACHABLE, OTHER}
_CODE = r'(?:error code:?|status)\s*'  # "Error code: 401" in a provider's text, "status 401" from status_code
# A quota or billing 429 is no use retrying, so it reads as "contact support", not "busy".
_AUTH = re.compile(rf'invalid_api_key|authentication|permissiondenied|unauthorized|api[ _]?key|quota|billing|{_CODE}40[13]', re.I)
_BUSY = re.compile(rf'rate.?limit|too many requests|overloaded|{_CODE}(?:429|529)', re.I)
_UNREACHABLE = re.compile(rf'timeout|timed out|connection|internalserver|unavailable|{_CODE}5\d\d', re.I)


def public_error(err, what='model call'):
    """The customer-safe sentence for an exception (or an error string); `what` goes in the log only.
    One of the four sentences passes through unchanged, so a stored one is not logged or remapped again."""
    if isinstance(err, str) and err in _SENTENCES:
        return err
    text = f'{type(err).__name__} {err}' if isinstance(err, BaseException) else str(err)
    status = getattr(err, 'status_code', None)
    if status:
        text += f' status {status}'
    log.warning('%s failed (organisation %s, drawing %s): %s', what, tenancy.tenant_id_or_none(), usage._activity.get()[1], text,
                exc_info=err if isinstance(err, BaseException) else None)
    # An answer that failed validation quotes the model's own words (labels, tags): never read them for keywords.
    if isinstance(err, ValueError) or 'conform' in text:
        return OTHER
    for pattern, sentence in ((_AUTH, AUTH), (_BUSY, BUSY), (_UNREACHABLE, UNREACHABLE)):
        if pattern.search(text):
            return sentence
    return OTHER


def scrub(document):
    """Read-time: an artifact written before errors were hidden holds the provider's raw text under
    'error' / 'modelError'. Replaces those in place (nested too) and returns the document."""
    if isinstance(document, dict):
        for key, value in document.items():
            if key in ('error', 'modelError') and isinstance(value, str) and value:
                document[key] = public_error(value, 'a saved model error')
            else:
                scrub(value)
    elif isinstance(document, list):
        for item in document:
            scrub(item)
    return document
