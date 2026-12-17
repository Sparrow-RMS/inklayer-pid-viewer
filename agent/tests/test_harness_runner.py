import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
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
SYNTH = Path(__file__).parent / 'fixtures' / 'fake_trace_harness.py'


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


PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 20  # the same bytes fake_trace_harness.py writes


# --- step / zoom events (synthetic lines shaped like the real trace; no client text) ---

def ai(t, blocks=(), calls=(), ns=()):
    return json.dumps({'t': t, 'namespace': list(ns), 'node': 'model',
                       'message': {'type': 'ai', 'data': {'content': list(blocks), 'tool_calls': list(calls)}}})


def tool_result(t, call_id, content, ns=()):
    return json.dumps({'t': t, 'namespace': list(ns), 'node': 'tools',
                       'message': {'type': 'tool', 'data': {'content': content, 'tool_call_id': call_id}}})


def execute(call_id, command):
    return {'name': 'execute', 'id': call_id, 'args': {'command': command}}


def task(call_id, desc):
    return {'name': 'task', 'id': call_id, 'args': {'description': desc, 'subagent_type': 'x'}}


def feed_all(lines):
    p = harness_runner.TraceEvents()
    return [e for ln in lines for e in p.feed(ln)]


def test_task_region_formats_and_started_steps():
    descs = ['Region aa box [0.1,0.2,0.5,0.6]. Own it', 'Region bb: (.1,.2,.5,.6) x', 'Region cc box .1 .2 .5 .6 x', 'Region dd, box (.1, .2, .5, .6)']
    ev = feed_all([ai(10 + i, calls=[task(f'c{i}', d)]) for i, d in enumerate(descs)])
    assert [e['heading'] for e in ev] == ['Region aa started', 'Region bb started', 'Region cc started', 'Region dd started']
    assert all(e['box'] == [0.1, 0.2, 0.5, 0.6] and e['source'] == 'region' and e['text'] and e['notable'] is False for e in ev)
    assert ev[1]['elapsedS'] == 1.0 and ev[0]['agent'] == 'main'
    odd = feed_all([ai(1, calls=[task('c', 'Table agent. Read the notes')])])
    assert odd[0]['heading'] == 'Sub-agent started' and 'box' not in odd[0]


def test_chained_renders_give_one_zoom_each_in_the_tightest_region():
    cmd = r'python kit\render.py 0.1 0.1 0.2 0.2 --dpi 150 --out scratch\a.png; python kit/render.py .6 .6 .7 .7 --out scratch/b.png'
    res = 'scratch\\a.png: 1600x900px at 140 dpi (x)\nscratch/b.png: 800x600px at 77 dpi\n\n[Command succeeded with exit code 0]'
    ev = feed_all([ai(1, calls=[task('t1', 'Region big box [0,0,1,1] x'), task('t2', 'Region small box [0,0,0.4,0.4] x')]),
                   ai(2, calls=[execute('e1', cmd)]), tool_result(3, 'e1', res, ns=['tools:u1'])])
    zooms = [e for e in ev if e['type'] == 'zoom']
    assert [(z['image'], z['dpi'], z['region'], z['label'], z['agent']) for z in zooms] == [
        ('a.png', 140, 'small', 'a', 'sub-agent'), ('b.png', 77, 'big', 'b', 'sub-agent')]
    assert zooms[0]['box'] == [0.1, 0.1, 0.2, 0.2]


def test_zoom_dpi_falls_back_to_the_argument_then_null_and_no_region_is_null():
    ev = feed_all([ai(1, calls=[execute('e1', 'python kit/render.py 0 0 1 1 --dpi 90 --out scratch/a.png; python kit/render.py 0 0 1 1 --out scratch/b.png')]),
                   tool_result(2, 'e1', 'scratch/a.png: ok\nscratch/b.png: ok')])
    assert [(e['dpi'], e['region']) for e in ev] == [(90, None), (None, None)]


def test_render_without_its_out_in_the_result_gives_no_zoom():
    ev = feed_all([ai(1, calls=[execute('e1', 'python kit/render.py 0 0 1 1 --out scratch/a.png')]),
                   tool_result(2, 'e1', 'Traceback: render failed\n\n[Command failed with exit code 1]')])
    assert ev == []


def test_image_only_for_a_direct_scratch_out_and_the_result_match_must_start_a_line_or_follow_a_slash():
    cmd = (r'python kit/render.py 0 0 1 1 --out scratch\r1\p.png; python kit/render.py 0 0 1 1 --out crops\q.png; '
           r'python kit/render.py 0 0 1 1 --out \scratch\s.png; python kit/render.py 0 0 1 1 --out ./scratch/t.png; python kit/render.py 0 0 1 1 --out x.png')
    res = 'scratch/r1/p.png: 1x1px at 5 dpi\ncrops/q.png: ok\n/scratch/s.png: ok\nscratch/t.png: ok\nscratch/bx.png: ok'
    ev = feed_all([ai(1, calls=[execute('e1', cmd)]), tool_result(2, 'e1', res)])
    assert [(e['label'], e['image']) for e in ev] == [('p', None), ('q', None), ('s', None), ('t', 't.png')]


def test_hostile_long_inputs_are_parsed_fast():
    t = time.perf_counter()
    ev = feed_all([ai(1, calls=[task('t', 'Region a' + ' ' * 20000 + 'x')]), ai(2, blocks=[{'type': 'text', 'text': '[' * 20000}])])
    assert len(ev) == 2 and time.perf_counter() - t < 0.5


def test_upside_down_and_out_of_range_boxes():
    ev = feed_all([ai(1, calls=[execute('e1', 'python kit/render.py 0.5 0.1 0.2 0.3 --out scratch/a.png; python kit/render.py -0.5 0.1 1.5 0.3 --out scratch/b.png')]),
                   tool_result(2, 'e1', 'scratch/a.png: 1x1px at 5 dpi\nscratch/b.png: 1x1px at 6 dpi'),
                   ai(3, calls=[task('t', 'Region x box [0.5,0.5,0.2,0.9]')])])
    assert [(e['type'], e.get('box')) for e in ev] == [('zoom', [0.0, 0.1, 1.0, 0.3]), ('step', None)]


def test_other_tools_and_results_give_nothing():
    ev = feed_all([ai(1, calls=[{'name': 'ls', 'id': 'l', 'args': {'path': '/'}}, {'name': 'read_file', 'id': 'r', 'args': {'file_path': '/x'}},
                                execute('p', 'python kit/probe.py 0 0 1 1')]),
                   tool_result(2, 'l', 'a\nb'), tool_result(3, 'r', [{'type': 'image', 'base64': 'AA'}]), tool_result(4, 'p', 'out.png: 1x1px at 1 dpi'),
                   'not json', json.dumps({'t': 1}), json.dumps([1, 2])])
    assert ev == []


def test_reasoning_and_text_steps():
    reasoning = {'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': '**Checking the pump header**\n\nLooking at line numbers.'},
                                                  {'type': 'summary_text', 'text': 'No title here. More words.'}], 'content': []}
    empty = {'type': 'reasoning', 'summary': [], 'content': [], 'encrypted_content': 'x'}
    text = {'type': 'text', 'text': '**Region aa done.** I found `3` items; see [notes](http://x).\n\nMore.' + 'z' * 5000}
    short = {'type': 'text', 'text': 'x' * 200}
    ev = feed_all([ai(100, blocks=[empty, reasoning, text, short, {'type': 'text', 'text': '  '}])])
    assert [(e['source'], e['notable']) for e in ev] == [('reasoning', False), ('reasoning', False), ('text', True), ('text', True)]
    assert (ev[0]['heading'], ev[0]['text']) == ('Checking the pump header', 'Looking at line numbers.')
    assert ev[1]['heading'] == 'No title here.'
    assert ev[2]['heading'] == 'Region aa done.' and len(ev[2]['text']) == 4000
    assert len(ev[3]['heading']) == 81 and ev[3]['heading'].endswith('…')  # no space to cut at: cut hard, mark it
    long = feed_all([ai(100, blocks=[{'type': 'text', 'text': 'The node checker is treating the red reducer-size arrows as revision marks on nearby fittings.'}])])
    assert long[0]['heading'] == 'The node checker is treating the red reducer-size arrows as revision marks on…'
    assert len({e['id'] for e in ev}) == 4


def test_run_streams_steps_and_zooms_before_the_error_and_serves_its_crops(jobs_dir, client, monkeypatch):
    monkeypatch.setenv('HARNESS_COMMAND', f'{sys.executable} {SYNTH}')  # a synthetic trace; exits 1 so no import is needed
    ev = events(post(client))
    kinds = [e['type'] for e in ev]
    assert kinds[0] == 'started' and kinds[-1] == 'error' and kinds.count('error') == 1
    assert kinds.index('error') > max(i for i, k in enumerate(kinds) if k in ('step', 'zoom'))
    assert [e['heading'] for e in ev if e['type'] == 'step'] == ['Region aa started', 'Checking the header']
    zoom = next(e for e in ev if e['type'] == 'zoom')
    assert (zoom['image'], zoom['dpi'], zoom['region']) == ('a.png', 33, 'aa')
    run_id = ev[0]['runId']
    saved_status = next((jobs_dir / 'harness-runs').glob(f'*/{run_id}.status.json')).read_text(encoding='utf-8')
    assert 'events' not in json.loads(saved_status) and json.loads(saved_status)['runDir']
    assert client.get(f'/agent/harness/runs/{run_id}/files/a.png').content == PNG
    assert [e['type'] for e in client.get(f'/agent/harness/runs/{run_id}/trace').json()['events']] == ['step', 'step', 'zoom']


async def test_stream_flushes_late_events_before_an_error():
    st = {'runId': 'r', 'status': 'running', 'message': 'm', 'elapsedS': 0, 'costUsd': 0, 'events': []}
    gen = harness_runner._stream(st)
    assert json.loads(await gen.__anext__())['type'] == 'started'
    st['events'].append({'type': 'step', 'id': 's1'})
    st.update(status='failed', message='boom')  # the run ends between two ticks
    rest = [json.loads(x)['type'] async for x in gen]
    assert rest == ['step', 'error']


async def test_stream_does_not_skip_an_event_appended_while_yielding():
    st = {'runId': 'r', 'status': 'running', 'message': 'm', 'elapsedS': 0, 'costUsd': 0, 'events': [{'type': 'step', 'id': 's1'}]}
    gen = harness_runner._stream(st)
    await gen.__anext__()
    assert json.loads(await gen.__anext__())['id'] == 's1'
    st['events'].append({'type': 'step', 'id': 's2'})  # lands while the consumer holds s1
    st['status'] = 'failed'
    assert [json.loads(x).get('id') for x in [y async for y in gen]] == ['s2', None]


def make_run(jobs_dir, trace_lines=None, scratch=None, run_dir=None):
    d = run_dir or jobs_dir / 'harness-runs' / 'k' / 'runs' / 'B-1'
    (d / 'trace').mkdir(parents=True)
    (jobs_dir / 'harness-runs' / 'k').mkdir(parents=True, exist_ok=True)
    if trace_lines is not None:
        (d / 'trace' / 'events.jsonl').write_text('\n'.join(trace_lines) + '\n', encoding='utf-8')
    for name, data in (scratch or {}).items():
        (d / 'scratch').mkdir(exist_ok=True)
        (d / 'scratch' / name).write_bytes(data)
    st = {'runId': 'abc123abc123', 'key': 'k', 'status': 'done', 'startedAt': 'x', 'elapsedS': 3, 'costUsd': 0, 'message': 'finished',
          'jobId': None, 'runDir': str(d)}
    (jobs_dir / 'harness-runs' / 'k' / 'abc123abc123.status.json').write_text(json.dumps(st), encoding='utf-8')
    harness_runner.RUNS.clear()
    return d



@pytest.mark.parametrize('role', ['admin', 'member'])
def test_crop_route_serves_a_png_to_any_signed_in_user(jobs_dir, client, role):
    from hazop_agent.auth import current_user
    from .conftest import user_as
    make_run(jobs_dir, scratch={'a.png': PNG})
    app.dependency_overrides[current_user] = lambda: user_as(role)
    r = client.get('/agent/harness/runs/abc123abc123/files/a.png')
    assert r.status_code == 200 and r.content == PNG and r.headers['content-type'] == 'image/png'
    assert r.headers['x-content-type-options'] == 'nosniff' and r.headers['cache-control'] == 'private, no-cache'


def test_crop_route_refuses_anything_else(jobs_dir, tmp_path, client):
    d = make_run(jobs_dir, scratch={'a.png': PNG, 'a.txt': b'x'})
    (jobs_dir / 'harness-runs' / 'k' / 'secret.png').write_bytes(PNG)
    base = '/agent/harness/runs/abc123abc123/files/'
    for name in ('..%2Fx.png', '..%2F..%2Fsecret.png', 'a.txt', 'missing.png', 'a.png.txt'):
        assert client.get(base + name).status_code == 404, name
    assert client.get('/agent/harness/runs/nope/files/a.png').status_code == 404
    try:
        (d / 'scratch' / 'link.png').symlink_to(tmp_path / 'outside.png')
        (tmp_path / 'outside.png').write_bytes(PNG)
        assert client.get(base + 'link.png').status_code == 404  # a symlink out of scratch
    except OSError:
        pass  # no symlink permission on this OS


def test_crop_route_refuses_a_run_dir_outside_harness_runs(jobs_dir, tmp_path, client):
    make_run(jobs_dir, scratch={'a.png': PNG}, run_dir=tmp_path / 'elsewhere')
    assert client.get('/agent/harness/runs/abc123abc123/files/a.png').status_code == 404
    assert client.get('/agent/harness/runs/abc123abc123/trace').status_code == 404


def test_trace_route_reparses_the_whole_trace(jobs_dir, client):
    make_run(jobs_dir, trace_lines=[ai(1, calls=[task('t', 'Region aa box [0,0,1,1] x')]),
                                    ai(2, calls=[execute('e', 'python kit/render.py 0 0 .5 .5 --out scratch/a.png')]),
                                    tool_result(3, 'e', 'scratch/a.png: 9x9px at 12 dpi')])
    ev = client.get('/agent/harness/runs/abc123abc123/trace').json()['events']
    assert [e['type'] for e in ev] == ['step', 'zoom'] and ev[1]['region'] == 'aa' and ev[1]['dpi'] == 12


def test_trace_route_survives_a_half_written_last_line(jobs_dir, client):
    d = make_run(jobs_dir, trace_lines=[ai(1, calls=[task('t', 'Region aa box [0,0,1,1] x')])])
    with open(d / 'trace' / 'events.jsonl', 'ab') as f:
        f.write('{"t": 2, "x": "\u00e9"'.encode('utf-8')[:-2])  # cut inside the two-byte character
    r = client.get('/agent/harness/runs/abc123abc123/trace')
    assert r.status_code == 200 and len(r.json()['events']) == 1


def test_crop_route_refuses_a_scratch_that_points_outside_the_run_dir(jobs_dir, tmp_path, client):
    d = make_run(jobs_dir)
    (tmp_path / 'other').mkdir()
    (tmp_path / 'other' / 'a.png').write_bytes(PNG)
    try:
        (d / 'scratch').symlink_to(tmp_path / 'other', target_is_directory=True)
    except OSError:
        if sys.platform != 'win32' or subprocess.run(['cmd', '/c', 'mklink', '/J', str(d / 'scratch'), str(tmp_path / 'other')], capture_output=True).returncode:
            pytest.skip('cannot link folders on this OS')  # a Windows junction needs no privilege
    assert client.get('/agent/harness/runs/abc123abc123/files/a.png').status_code == 404


def test_trace_route_404s_without_a_run_dir_or_file(jobs_dir, client):
    d = make_run(jobs_dir)  # a trace folder without events.jsonl
    assert client.get('/agent/harness/runs/abc123abc123/trace').status_code == 404
    st = json.loads((jobs_dir / 'harness-runs' / 'k' / 'abc123abc123.status.json').read_text(encoding='utf-8'))
    del st['runDir']  # a run from before runDir was recorded
    (jobs_dir / 'harness-runs' / 'k' / 'abc123abc123.status.json').write_text(json.dumps(st), encoding='utf-8')
    assert client.get('/agent/harness/runs/abc123abc123/trace').status_code == 404
    assert client.get('/agent/harness/runs/abc123abc123/files/a.png').status_code == 404


# --- order / page / bbox / answer on the events, the trace route, and cancel ---

def test_order_runs_across_steps_and_zooms_and_zooms_carry_page_and_bbox():
    ev = feed_all([ai(1, calls=[task('t', 'Region aa box [0,0,1,1] x')]),
                   ai(2, blocks=[{'type': 'text', 'text': 'Looking.'}], calls=[execute('e', 'python kit/render.py 0.1 0.2 0.35 0.6 --out scratch/a.png; python kit/render.py 0 0 0.3333 0.5 --out scratch/b.png')]),
                   tool_result(3, 'e', 'scratch/a.png: 1x1px at 5 dpi\nscratch/b.png: 1x1px at 6 dpi'),
                   ai(4, blocks=[{'type': 'text', 'text': 'Done.'}])])
    assert [(e['type'], e['order']) for e in ev] == [('step', 1), ('step', 2), ('zoom', 3), ('zoom', 4), ('step', 5)]
    a, b = (e for e in ev if e['type'] == 'zoom')
    assert (a['page'], a['bbox'], a['box']) == (0, [0.1, 0.2, 0.25, 0.4], [0.1, 0.2, 0.35, 0.6])
    assert b['bbox'] == [0.0, 0.0, 0.3333, 0.5]


def test_answer_is_the_last_main_agent_text_block():
    p = harness_runner.TraceEvents()
    assert p.answer == ''
    for ln in [ai(1, blocks=[{'type': 'text', 'text': 'first'}]),
               ai(2, blocks=[{'type': 'text', 'text': '  The final answer.  '}]),
               ai(3, blocks=[{'type': 'text', 'text': 'a sub-agent speaking'}], ns=['tools:u1']),
               ai(4, blocks=[{'type': 'reasoning', 'summary': [{'text': 'thinking'}]}])]:
        p.feed(ln)
    assert p.answer == 'The final answer.'
    p.feed(ai(5, blocks=[{'type': 'text', 'text': 'z' * 5000}]))
    assert len(p.answer) == 4000
    assert harness_runner.TraceEvents().answer == '' and feed_all([ai(1, calls=[task('t', 'x')])]) != []


def trace_run(jobs_dir):
    return make_run(jobs_dir, trace_lines=[ai(1, calls=[task('t', 'Region aa box [0,0,1,1] x')]),
                                           ai(2, calls=[execute('e', 'python kit/render.py 0 0 .5 .5 --out scratch/a.png')]),
                                           tool_result(3, 'e', 'scratch/a.png: 9x9px at 12 dpi'),
                                           ai(4, blocks=[{'type': 'text', 'text': 'All regions read.'}])])


def test_trace_route_has_order_status_answer_and_cost(jobs_dir, client):
    trace_run(jobs_dir)
    body = client.get('/agent/harness/runs/abc123abc123/trace').json()
    assert [(e['type'], e['order']) for e in body['events']] == [('step', 1), ('zoom', 2), ('step', 3)]
    assert body['events'][1]['bbox'] == [0.0, 0.0, 0.5, 0.5] and body['events'][1]['page'] == 0
    assert (body['status'], body['answer'], body['elapsedS'], body['costUsd']) == ('done', 'All regions read.', 3, 0)


def test_result_event_carries_the_answer():
    async def go(answer):
        st = {'runId': 'r', 'status': 'done', 'message': 'finished', 'jobId': 'j', 'elapsedS': 0, 'costUsd': 0, 'events': [], **answer}
        return [json.loads(x) async for x in harness_runner._stream(st)][-1]
    assert asyncio.run(go({'answer': 'Fin.'}))['answer'] == 'Fin.'
    assert asyncio.run(go({}))['answer'] == ''


def start_hanging(client, monkeypatch):
    """Start the slow fake harness in a thread (the test client blocks until the stream ends); returns once its zoom has arrived."""
    monkeypatch.setenv('HARNESS_COMMAND', f'{sys.executable} {SYNTH}')
    monkeypatch.setenv('FAKE_HARNESS_HANG', '1')
    harness_runner.RUNS.clear()
    out = []
    t = threading.Thread(target=lambda: out.append(post(client)))
    t.start()
    end = time.time() + 20
    while time.time() < end:
        st = next(iter(harness_runner.RUNS.values()), None)
        if st and any(e['type'] == 'zoom' for e in st['events']):
            return st['runId'], t, out
        time.sleep(0.1)
    raise AssertionError('the slow harness never produced its zoom')


def test_cancel_keeps_the_trace_ends_the_stream_and_imports_nothing(jobs_dir, client, monkeypatch):
    run_id, t, out = start_hanging(client, monkeypatch)
    r = client.post(f'/agent/harness/runs/{run_id}/cancel')
    t.join(20)
    assert not t.is_alive() and r.status_code == 200 and r.json() == {'status': 'cancelled'}
    ev = events(out[0])
    kinds = [e['type'] for e in ev]
    assert kinds[-1] == 'cancelled' and ev[-1]['runId'] == run_id and 'result' not in kinds and 'error' not in kinds
    assert [k for k in kinds if k in ('step', 'zoom')] == ['step', 'step', 'zoom']  # every event was flushed before the end
    s = client.get(f'/agent/harness/runs/{run_id}').json()
    assert s['status'] == 'cancelled' and s['jobId'] is None
    assert [j['jobId'] for j in jobs.list_jobs() if j['jobId'] != 'harness-runs'] == []  # the folder itself always lists; no job came from the run
    assert not RUN_LOCK.locked()
    body = client.get(f'/agent/harness/runs/{run_id}/trace').json()  # the trace stays readable
    assert body['status'] == 'cancelled' and [e['type'] for e in body['events']] == ['step', 'step', 'zoom']
    assert client.post(f'/agent/harness/runs/{run_id}/cancel').json() == {'status': 'cancelled'}  # a second cancel is a no-op
    harness_runner.RUNS.clear()  # and a restart still reads it as cancelled
    assert client.get(f'/agent/harness/runs/{run_id}').json()['status'] == 'cancelled'


def _alive(pid):
    if os.name == 'nt':
        out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True).stdout
        return str(pid) in out.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_cancel_kills_the_harness_children_too(jobs_dir, client, monkeypatch, tmp_path):
    pid_file = tmp_path / 'child.pid'
    monkeypatch.setenv('FAKE_HARNESS_CHILD_PID_FILE', str(pid_file))
    run_id, t, out = start_hanging(client, monkeypatch)
    child = None
    try:
        end = time.time() + 10
        while time.time() < end and not (pid_file.exists() and pid_file.read_text()):
            time.sleep(0.1)
        child = int(pid_file.read_text())
        assert _alive(child)
        client.post(f'/agent/harness/runs/{run_id}/cancel')
        t.join(20)
        end = time.time() + 5
        while time.time() < end and _alive(child):
            time.sleep(0.1)
        assert not _alive(child)
    finally:
        if child and _alive(child):
            subprocess.run(['taskkill', '/PID', str(child), '/F'] if os.name == 'nt' else ['kill', '-9', str(child)], capture_output=True)


def test_cancel_roles_unknown_and_finished_runs(jobs_dir, client):
    from hazop_agent.auth import current_user
    from .conftest import user_as
    make_run(jobs_dir)  # status: done
    url = '/agent/harness/runs/abc123abc123/cancel'
    assert client.post(url).json() == {'status': 'done'}  # nothing to cancel
    assert client.post('/agent/harness/runs/nope/cancel').status_code == 404
    app.dependency_overrides[current_user] = lambda: user_as('member')
    assert client.post(url).status_code == 403


# --- which sub-agent and which row owns an event: seq, agentKey, parentId, agentName ---

def zoom_lines(t, cid, label, ns):
    return [ai(t, calls=[execute(cid, f'python kit/render.py 0 0 .5 .5 --out scratch/{label}.png')], ns=ns),
            tool_result(t + 0.5, cid, f'scratch/{label}.png: 1x1px at 5 dpi', ns=ns)]


def wrote(t, name, ns):
    return ai(t, blocks=[{'type': 'text', 'text': f'Wrote /scratch/regions/{name}.json with 3 items.'}], ns=ns)


U = {k: [f'tools:{k}'] for k in ('u1', 'u2', 'u3', 'u4')}


def ownership_trace(generics=1):
    """Main starts regions loading and transfer plus `generics` generic agents; four sub-agents interleave."""
    calls = [task('t1', 'Region loading box [0,0,.5,.5] x'), task('t2', 'Region transfer box [.5,0,1,.5] x')]
    calls += [task(f'g{i}', f'Table agent {i}. Read the notes') for i in range(generics)]
    return ([ai(1, calls=calls)] + zoom_lines(2, 'e1', 'loading-all', U['u1']) + zoom_lines(3, 'e2', 'zzz-1', U['u2'])
            + [wrote(4, 'Transfer', U['u2'])] + zoom_lines(5, 'e4', 'zzz-2', U['u2']) + zoom_lines(6, 'e3', 'meta-title', U['u3'])
            + zoom_lines(7, 'e5', 'loading_b', U['u1']) + zoom_lines(8, 'e6', 'other-1', U['u4'])
            + [ai(9, blocks=[{'type': 'text', 'text': 'Main again.'}])])


def by_agent(ev, kind=None):
    out = {}
    for e in ev:
        if kind is None or e['type'] == kind:
            out.setdefault(e['agentKey'], []).append(e)
    return out


def test_agent_keys_are_numbered_by_first_appearance_and_seq_is_order():
    ev = feed_all(ownership_trace())
    assert all(e['seq'] == e['order'] for e in ev)
    assert [e['agentKey'] for e in ev if e['type'] == 'zoom'] == ['a1', 'a2', 'a2', 'a3', 'a1', 'a4']
    assert all(e['agentKey'] == 'main' and e['agent'] == 'main' and e['parentId'] is None for e in ev if e['agent'] == 'main')
    assert all(e['agent'] == 'sub-agent' for e in ev if e['agentKey'] != 'main')
    assert {k: len(v) for k, v in by_agent(ev, 'zoom').items()} == {'a1': 2, 'a2': 2, 'a3': 1, 'a4': 1}
    assert [e['agentKey'] for e in feed_all(ownership_trace())] == [e['agentKey'] for e in ev]  # stable on a re-parse


def test_parent_is_resolved_by_label_prefix_and_by_a_regions_file_step():
    ev = feed_all(ownership_trace())
    steps = {e['regionName']: e['id'] for e in ev if e.get('regionName')}
    assert steps.keys() == {'loading', 'transfer'}
    z = by_agent(ev, 'zoom')
    assert [(e['parentId'], e['agentName']) for e in z['a1']] == [(steps['loading'], 'loading')] * 2  # 'loading-all', 'loading_b'
    generic = next(e['id'] for e in ev if e['heading'] == 'Sub-agent started')
    assert z['a2'][0]['parentId'] == generic  # 'zzz' matches nothing yet: it holds the generic row until its region is known
    # the step naming regions/Transfer.json (case-insensitive) fixes a2: it and its later zoom point at the transfer row
    wrote_step = next(e for e in ev if e['type'] == 'step' and e['agentKey'] == 'a2')
    assert (wrote_step['parentId'], wrote_step['agentName'], z['a2'][1]['parentId']) == (steps['transfer'], 'transfer', steps['transfer'])
    assert z['a3'][0]['parentId'] == generic  # released by a2, so a3 can take it


def test_a_generic_row_is_claimed_by_one_agent_only_and_the_rest_are_unmatched():
    ev = feed_all(ownership_trace(generics=1))
    generic = next(e['id'] for e in ev if e['heading'] == 'Sub-agent started')
    z = by_agent(ev, 'zoom')
    assert z['a3'][0]['parentId'] == generic and z['a3'][0]['agentName'] == 'meta'
    assert z['a4'][0]['parentId'] is None and z['a4'][0]['agentName'] == 'other'
    two = feed_all(ownership_trace(generics=2))
    ids = [e['id'] for e in two if e.get('heading') == 'Sub-agent started']
    z2 = by_agent(two, 'zoom')
    assert (z2['a3'][0]['parentId'], z2['a4'][0]['parentId']) == (ids[0], ids[1])  # a second generic agent takes the next row


def test_a_regions_claim_is_sticky_and_a_later_match_never_rewrites_earlier_events():
    t = [ai(1, calls=[task('t1', 'Region loading box [0,0,.5,.5] x'), task('t2', 'Region fill box [.5,0,1,.5] x')])]
    t += zoom_lines(2, 'e1', 'loading-a', U['u1']) + zoom_lines(3, 'e2', 'fill-a', U['u1']) + zoom_lines(4, 'e3', 'fill-b', U['u1'])
    ev = feed_all(t)
    first = next(e['id'] for e in ev if e.get('regionName') == 'loading')
    assert [z['parentId'] for z in ev if z['type'] == 'zoom'] == [first] * 3  # fill outvotes loading later, but the first claim stays
    # an agent with no evidence yet claims the generic row, and gives it back once its region is known
    u = [ai(1, calls=[task('t1', 'Region loading box [0,0,.5,.5] x'), task('g', 'Table agent. notes')]),
         ai(2, blocks=[{'type': 'reasoning', 'summary': [{'text': 'Thinking.'}]}], ns=U['u1'])] + zoom_lines(3, 'e1', 'loading-a', U['u1']) + zoom_lines(4, 'e2', 'meta-a', U['u2'])
    ev2 = feed_all(u)
    gen, load = (next(e['id'] for e in ev2 if e['heading'] == h) for h in ('Sub-agent started', 'Region loading started'))
    assert [(e['agentKey'], e['parentId']) for e in ev2 if e['agentKey'] != 'main'] == [('a1', gen), ('a1', load), ('a2', gen)]


def test_trace_route_returns_the_ownership_fields(jobs_dir, client):
    make_run(jobs_dir, trace_lines=ownership_trace())
    ev = client.get('/agent/harness/runs/abc123abc123/trace').json()['events']
    assert ev == feed_all(ownership_trace())
    assert {'seq', 'agentKey', 'parentId'} <= ev[1].keys() and ev[0]['regionName'] == 'loading'


def test_a_stdout_line_over_64kb_does_not_kill_the_run(jobs_dir, client, monkeypatch):
    # LangSmith warnings can be megabytes on one line; the default 64 KB stream limit raised ValueError.
    monkeypatch.setenv('HARNESS_COMMAND', f'{sys.executable} {SYNTH.parent / "long_line_harness.py"}')
    run_id = events(post(client))[0]['runId']
    wait_status(client, run_id, 'failed')  # stub makes no job, so it ends failed, but through the normal path
    log = next((jobs_dir / 'harness-runs').glob(f'*/{run_id}.stdout.log')).read_text(encoding='utf-8')
    assert 'tail-line' in log  # the reader got past the long line
