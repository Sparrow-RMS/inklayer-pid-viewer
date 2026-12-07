import asyncio
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from hazop_agent import harness_runner
from hazop_agent.locks import RUN_LOCK
from hazop_agent.pipeline import jobs
from hazop_agent.server import app

from .conftest import FIXTURE_PDF, REPO_ROOT

RUN = REPO_ROOT / 'data' / 'eval' / 'HW037-350-E-PR-DG-004' / 'runs' / 'B-20261130T055040Z'
STUB = Path(__file__).parent / 'fixtures' / 'fake_harness.py'


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def saved(tmp_path):
    if not (RUN / 'output' / 'nodes.json').exists():
        pytest.skip('saved DG-004 harness run is absent')  # reason: team data, not in git; constraints say skip, never fail
    d = tmp_path / 'saved'
    for sub in ('input', 'output', 'trace'):
        shutil.copytree(RUN / sub, d / sub)
    for n in ('step1.json', 'step1-network.json', 'step3.json', 'sheet.json', 'run.json'):
        shutil.copy(RUN / n, d / n)
    return d


def use_stub(monkeypatch, saved, code=0):
    monkeypatch.setenv('HARNESS_COMMAND', f'{sys.executable} {STUB} {saved} {code}')


def post(client, name='dg004.pdf'):
    return client.post('/agent/harness/run', params={'fileName': name}, content=FIXTURE_PDF.read_bytes())


def events(r):
    return [json.loads(x) for x in r.text.splitlines() if x]


def wait_status(client, run_id, want, secs=20):
    end = time.time() + secs
    while time.time() < end:
        s = client.get(f'/agent/harness/runs/{run_id}').json()
        if s['status'] == want:
            return s
        time.sleep(0.2)
    raise AssertionError(f'never reached {want}: {s}')


def test_describe_event():
    def line(msg):
        return json.dumps({'t': 1, 'namespace': [], 'node': 'model', 'message': {'type': 'ai', 'data': {'tool_calls': [msg]}}})
    assert harness_runner.describe_event(line({'name': 'write_file', 'args': {'file_path': '/output/entities.json'}})) == 'tool: write_file output/entities.json'
    assert harness_runner.describe_event(line({'name': 'task', 'args': {'description': 'Region tk01: (.066,.088,.337,.414). Own x'}})) == 'region tk01: started'
    assert harness_runner.describe_event(line({'name': 'execute', 'args': {'command': 'python kit/render.py 0 0 1 1'}})) == 'tool: execute python kit/render.py 0 0 1 1'
    assert harness_runner.describe_event('not json') is None
    assert harness_runner.describe_event(json.dumps({'message': {'type': 'tool', 'data': {'content': 'x'}}})) is None


def test_describe_real_lines(saved):
    lines = (saved / 'trace' / 'events.jsonl').read_text(encoding='utf-8').splitlines()
    out = [harness_runner.describe_event(x) for x in lines]
    assert any(o and o.startswith('region tk01') for o in out) and any(o == 'tool: ls /' for o in out)


def test_harness_run_streams_progress_and_imports_job(jobs_dir, saved, client, monkeypatch):
    use_stub(monkeypatch, saved)
    ev = events(post(client))
    assert ev[0]['type'] == 'started' and len(ev[0]['runId']) == 12
    assert any(e['type'] == 'progress' and e['message'] and 'elapsedS' in e and 'costUsd' in e for e in ev)
    assert ev[-1]['type'] == 'result'
    stamp = next((jobs_dir / 'harness-runs').glob('*/runs/*')).name.split('-', 1)[1].lower()
    assert ev[-1]['jobId'].endswith(stamp)
    # the job (and the study its documents come from) follow the uploaded file name, not 'drawing.pdf'
    pdf_job = jobs.job_id_for('dg004.pdf', (saved / 'input' / 'drawing.pdf').read_bytes())  # the stub replays the saved run's drawing
    assert ev[-1]['jobId'].startswith(pdf_job + '-h')
    assert jobs.read_manifest(ev[-1]['jobId'])['pdfJob'] == pdf_job
    assert client.get(f"/agent/jobs/{ev[-1]['jobId']}/review").status_code == 200
    s = client.get(f"/agent/harness/runs/{ev[0]['runId']}").json()
    assert s['status'] == 'done' and s['jobId'] == ev[-1]['jobId'] and s['costUsd'] > 0
    harness_runner.RUNS.clear()  # a status survives a server restart
    assert client.get(f"/agent/harness/runs/{ev[0]['runId']}").json()['status'] == 'done'
    assert client.get('/agent/harness/runs/nope').status_code == 404


def test_harness_output_is_kept_with_openai_logging_on(jobs_dir, saved, client, monkeypatch):
    use_stub(monkeypatch, saved, code=1)
    run_id = events(post(client))[0]['runId']
    log = next((jobs_dir / 'harness-runs').glob(f'*/{run_id}.stdout.log')).read_text(encoding='utf-8')
    assert 'run folder:' in log and 'OPENAI_LOG=info' in log  # retries and 429s from the OpenAI client land here


def test_failed_harness_releases_lock_and_reports(jobs_dir, saved, client, monkeypatch):
    use_stub(monkeypatch, saved, code=1)
    ev = events(post(client))
    assert ev[-1]['type'] == 'error' and ev[-1]['offerWorkflow'] is True and ev[-1]['message']
    assert client.get(f"/agent/harness/runs/{ev[0]['runId']}").json()['status'] == 'failed'
    assert not RUN_LOCK.locked()
    assert client.get('/agent/health').json()['busy'] is False  # /agent/run would not be 409


def test_missing_command_fails_cleanly(jobs_dir, client, monkeypatch):
    monkeypatch.setenv('HARNESS_COMMAND', 'no-such-program-xyz')
    ev = events(post(client))
    assert ev[-1]['type'] == 'error' and ev[-1]['offerWorkflow'] is True
    assert not RUN_LOCK.locked()


async def test_status_survives_client_disconnect(jobs_dir, saved, monkeypatch):
    use_stub(monkeypatch, saved)
    data = FIXTURE_PDF.read_bytes()

    async def receive():
        return {'type': 'http.request', 'body': data, 'more_body': False}
    resp = await harness_runner.run(Request({'type': 'http', 'method': 'POST', 'headers': []}, receive), 'dg004.pdf')
    first = json.loads(await resp.body_iterator.__anext__())
    assert first['type'] == 'started'
    await resp.body_iterator.aclose()  # the client went away
    end = time.time() + 20
    while harness_runner.RUNS[first['runId']]['status'] == 'running' and time.time() < end:
        await asyncio.sleep(0.2)
    assert harness_runner.RUNS[first['runId']]['status'] == 'done'
    assert not RUN_LOCK.locked()


def test_second_run_while_running_is_409(jobs_dir, client, monkeypatch):
    class Busy:
        locked = staticmethod(lambda: True)
    monkeypatch.setattr(harness_runner, 'RUN_LOCK', Busy)
    assert post(client).status_code == 409


def test_save_failure_still_releases_lock(jobs_dir, saved, client, monkeypatch):
    use_stub(monkeypatch, saved)
    monkeypatch.setattr(harness_runner, '_save', lambda st: (_ for _ in ()).throw(OSError('disk full')))
    ev = events(post(client))
    assert ev[-1]['type'] == 'error' and ev[-1]['offerWorkflow'] is True
    assert not RUN_LOCK.locked()


async def test_watcher_save_failure_still_releases_lock(jobs_dir, saved, monkeypatch):
    use_stub(monkeypatch, saved)
    calls = []

    def flaky(st):
        calls.append(1)
        if len(calls) > 1:  # the first save (in run()) works; the watcher's all fail
            raise OSError('disk full')
        harness_runner.RUNS[st['runId']] = st
    monkeypatch.setattr(harness_runner, '_save', flaky)
    data = FIXTURE_PDF.read_bytes()

    async def receive():
        return {'type': 'http.request', 'body': data, 'more_body': False}
    resp = await harness_runner.run(Request({'type': 'http', 'method': 'POST', 'headers': []}, receive), 'dg004.pdf')
    await resp.body_iterator.aclose()
    await asyncio.gather(*harness_runner._TASKS, return_exceptions=True)
    assert not RUN_LOCK.locked()


def test_stale_running_status_reads_as_interrupted(jobs_dir, client):
    d = jobs_dir / 'harness-runs' / 'k'
    d.mkdir(parents=True)
    st = {'runId': 'abc123abc123', 'key': 'k', 'status': 'running', 'startedAt': 'x', 'elapsedS': 3, 'costUsd': 0, 'message': 'tool: ls', 'jobId': None}
    (d / 'abc123abc123.status.json').write_text(json.dumps(st), encoding='utf-8')
    harness_runner.RUNS.clear()
    s = client.get('/agent/harness/runs/abc123abc123').json()
    assert s['status'] == 'failed' and 'interrupted' in s['message']
