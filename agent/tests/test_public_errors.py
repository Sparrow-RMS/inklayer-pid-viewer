"""A failing model provider never shows its text to the customer: every route and event carries one of
errors.py's fixed sentences, and the original goes to the log."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from hazop_agent import errors
from hazop_agent.errors import AUTH, BUSY, OTHER, UNREACHABLE, public_error
from hazop_agent.server import app

from .conftest import FIXTURE_PDF
from .test_graph import FakeModel, use_model

client = TestClient(app)

SECRET = "Error code: 401 - {'error': {'code': 'invalid_api_key', 'message': 'Incorrect API key provided: sk-secret-123. See https://platform.openai.com/account/api-keys', 'request_id': 'req_abc'}}"
LEAKS = ('invalid_api_key', 'sk-secret-123', 'https://', 'platform.openai.com', 'req_abc', 'Error code', 'RuntimeError', 'AuthenticationError')


class AuthenticationError(Exception):  # the provider SDK's class name is part of what must not leak
    pass


def provider_down():
    return AuthenticationError(SECRET)


def assert_clean(text):
    for leak in LEAKS:
        assert leak not in text, leak


def assert_logged(caplog):
    assert any('sk-secret-123' in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize('err, sentence', [
    (AuthenticationError(SECRET), AUTH),
    (RuntimeError('Error code: 403 - forbidden'), AUTH),
    (RuntimeError('Could not resolve authentication method'), AUTH),
    (RuntimeError('Error code: 429 - rate_limit_exceeded'), BUSY),
    (RuntimeError('Request timed out.'), UNREACHABLE),
    (RuntimeError('Connection error.'), UNREACHABLE),
    (RuntimeError('Error code: 503 - bad gateway'), UNREACHABLE),
    (RuntimeError("Error code: 529 - {'type': 'overloaded_error'}"), BUSY),
    # Retrying never fixes an exhausted quota, even though it arrives as a 429.
    (RuntimeError("Error code: 429 - {'error': {'code': 'insufficient_quota', 'message': 'You exceeded your current quota, check billing'}}"), AUTH),
    # A failed validation quotes the model's own words: never read them for keywords.
    (RuntimeError("Claude's pid_tile_inventory answer did not conform to its schema after a repair turn: tag 'connection timeout authentication'"), OTHER),
    (ValueError('1 validation error: label \'authentication rate limit connection\''), OTHER),
    (RuntimeError('list index out of range'), OTHER),
    ('step1 needs a model call but OPENAI_API_KEY is not set', AUTH),
])
def test_public_error_maps_to_a_fixed_sentence_and_logs_the_original(err, sentence, caplog):
    with caplog.at_level(logging.WARNING, logger=errors.log.name):
        assert public_error(err, 'a test call') == sentence
    assert 'a test call' in caplog.text and str(err) in caplog.text


def test_a_public_sentence_passes_through_unchanged_and_is_not_logged_again(caplog):
    with caplog.at_level(logging.WARNING, logger=errors.log.name):
        assert [public_error(x) for x in (AUTH, BUSY, UNREACHABLE, OTHER)] == [AUTH, BUSY, UNREACHABLE, OTHER]
    assert not caplog.records


def events(response):
    return [json.loads(line) for line in response.text.splitlines() if line]


def test_a_rejected_key_shows_one_friendly_line_per_failing_step_and_a_public_final_error(jobs_dir, monkeypatch, caplog):
    async def reject(**kwargs):
        raise provider_down()
    use_model(monkeypatch, reject)

    with caplog.at_level(logging.WARNING):
        response = client.post('/agent/run', params={'fileName': 'pid-sample.pdf'}, content=FIXTURE_PDF.read_bytes())

    assert_clean(response.text)
    stream = events(response)
    failures = [e['message'] for e in stream if e['type'] == 'progress' and '!' in e['message']]
    # One line per failing step, however many tiles failed.
    assert len(failures) == 2 and 'Step 1: some parts of the drawing could not be read' in failures[0] and 'Step 2' in failures[1]
    assert 'p0-tile' not in response.text and 'tile-failed' not in response.text
    assert stream[-1] == {'type': 'error', 'message': AUTH}
    assert_logged(caplog)


RAW_429 = "Error code: 429 - {'error': {'message': 'Rate limit reached for gpt in organization org-SECRET9 on tokens. See https://platform.openai.com/account/limits', 'type': 'rate_limit_error'}}"


def test_a_drawing_saved_before_errors_were_hidden_replays_and_opens_without_the_raw_text(jobs_dir, monkeypatch, caplog):
    from hazop_agent.pipeline import jobs

    use_model(monkeypatch, FakeModel())
    first = client.post('/agent/run', params={'fileName': 'pid-sample.pdf'}, content=FIXTURE_PDF.read_bytes())
    job_id = events(first)[-1]['jobId']
    # What an earlier version stored: the provider's text, in every place it reached.
    step1 = jobs.read_artifact(job_id, 'step1')
    step1['pages'][0]['diagnostics']['failedTiles'] = [{'tile': 'p0-tile-1-0', 'error': RAW_429}]
    step1['pages'][0]['drawingMeta'] = {**(step1['pages'][0].get('drawingMeta') or {}), 'error': RAW_429}
    jobs.write_artifact(job_id, 'step1', step1)
    for name in ('step2', 'step1b-sheet', 'step3'):
        doc = jobs.read_artifact(job_id, name)
        doc['pages'][0]['diagnostics']['modelError'] = RAW_429
        jobs.write_artifact(job_id, name, doc)

    with caplog.at_level(logging.WARNING):
        replay = client.post('/agent/run', params={'fileName': 'pid-sample.pdf'}, content=FIXTURE_PDF.read_bytes())
        opened = client.get(f'/agent/jobs/{job_id}/nodes')

    result = events(replay)[-1]
    assert result['type'] == 'result'
    problems = [i['problem'] for i in result['issues']]
    assert any(BUSY in p for p in problems)
    for text in (replay.text, opened.text):
        assert 'SECRET9' not in text and 'platform.openai.com' not in text and 'Error code' not in text
    assert any('SECRET9' in r.getMessage() for r in caplog.records)
