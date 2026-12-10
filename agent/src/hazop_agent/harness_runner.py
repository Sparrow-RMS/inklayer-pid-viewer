"""Start the extraction harness from the app, as a separate process, and follow it.

    POST /agent/harness/run?fileName=   (body: the PDF)  -> NDJSON
        {"type": "started", "runId": ...}
        {"type": "progress", "message": ..., "elapsedS": ..., "costUsd": ...}
        {"type": "result", "jobId": ...}  or  {"type": "error", "message": ..., "offerWorkflow": true}
    GET  /agent/harness/runs/{runId}      the saved status (also after a server restart)

A watcher task, not tied to the request, owns RUN_LOCK from start to exit, so a closed
browser tab never leaves a half-watched run or a stuck lock.
"""
import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from .harness.import_job import import_run
from .harness.prices import PRICES
from .locks import RUN_LOCK
from .pipeline import jobs
from .streaming import STREAM_HEADERS, with_heartbeat

router = APIRouter()
RUNS: dict[str, dict] = {}
_TASKS: set[asyncio.Task] = set()
AGENT_ROOT = Path(__file__).resolve().parents[2]
POLL_S = 1.0
INTERRUPTED = 'interrupted: the server stopped during the run'


def _line(event):
    return json.dumps(event) + '\n'


def describe_event(line: str) -> str | None:
    """A short progress message for one events.jsonl line, or None when there is nothing to say."""
    try:
        data = (json.loads(line).get('message') or {}).get('data') or {}
        calls = data.get('tool_calls') or []
        if not calls:
            return None
        name, args = calls[0].get('name'), calls[0].get('args') or {}
        text = str(args.get('description') or '')
        if name == 'task' and text.lower().startswith('region '):
            return f"region {text[7:].split(':')[0].strip().lower()}: started"
        target = args.get('file_path') or args.get('path') or args.get('command') or ''
        return f"tool: {name} {(str(target).lstrip('/') or str(target))[:80]}".strip()
    except (ValueError, AttributeError, TypeError):
        return None


def _usage_cost(line, model, total):
    """Adds one line's token usage to total and returns the running cost in USD."""
    try:
        u = ((json.loads(line).get('message') or {}).get('data') or {}).get('usage_metadata') or {}
    except ValueError:
        return total.get('cost', 0.0)
    d, p = u.get('input_token_details') or {}, PRICES.get(model)
    if p and u:
        cached, written = d.get('cache_read') or 0, d.get('cache_creation') or 0
        fresh = (u.get('input_tokens') or 0) - cached - written
        total['cost'] = total.get('cost', 0.0) + (fresh * p['in'] + cached * p['cached'] + written * p['cache_write']
                                                  + (u.get('output_tokens') or 0) * p['out']) / 1e6
    return total.get('cost', 0.0)


def _command(pdf):
    if os.environ.get('HARNESS_COMMAND'):
        return os.environ['HARNESS_COMMAND'].split() + [str(pdf)] + _flags()
    return [sys.executable, '-m', 'hazop_agent.harness', str(pdf)] + _flags()


def _flags():
    e = os.environ.get
    return ['--variant', e('HARNESS_VARIANT') or 'B', '--model', e('HARNESS_MODEL') or 'gpt-6.2-sol',
            '--minutes', e('HARNESS_MINUTES') or '15', '--max-usd', e('HARNESS_MAX_USD') or '2.5']


def _status_path(st):
    return jobs.jobs_root() / 'harness-runs' / st['key'] / f"{st['runId']}.status.json"


def _save(st):
    st['elapsedS'] = round(time.time() - st['t0'], 1)
    RUNS[st['runId']] = st
    _status_path(st).write_text(json.dumps({k: v for k, v in st.items() if k != 'proc'}), encoding='utf-8')


def _public(st):
    return {'runId': st['runId'], 'status': st['status'], 'startedAt': st['startedAt'], 'elapsedS': st['elapsedS'],
            'costUsd': st['costUsd'], 'message': st['message'], 'jobId': st.get('jobId')}


async def _watch(st, proc):
    """Follow the process to its exit, import the run, and always release RUN_LOCK."""
    run_dir, offset, usage = [None], 0, {}
    model = os.environ.get('HARNESS_MODEL') or 'gpt-6.2-sol'

    async def read_stdout():
        # Keep every line: the OpenAI client's retry and 429 messages only appear here.
        with open(_status_path(st).with_suffix('').with_suffix('.stdout.log'), 'a', encoding='utf-8') as log:
            async for raw in proc.stdout:
                text = raw.decode('utf-8', 'replace').strip()
                log.write(text + '\n')
                log.flush()
                if text.startswith('run folder:'):
                    run_dir[0] = Path(text.split(':', 1)[1].strip())

    def tail():
        nonlocal offset
        f = run_dir[0] and run_dir[0] / 'trace' / 'events.jsonl'
        if not f or not f.exists():
            return
        with open(f, 'rb') as fh:
            fh.seek(offset)
            chunk = fh.read()
        done = chunk.rfind(b'\n') + 1  # a half-written last line waits for the next poll
        offset += done
        for ln in chunk[:done].decode('utf-8', 'replace').splitlines():
            st['costUsd'] = round(_usage_cost(ln, model, usage), 4)
            st['message'] = describe_event(ln) or st['message']
        _save(st)

    try:
        reader = asyncio.create_task(read_stdout())
        waiter = asyncio.create_task(proc.wait())
        while not waiter.done():
            await asyncio.wait({waiter}, timeout=POLL_S)
            tail()
        await reader
        tail()
        st.update(await asyncio.to_thread(_finish, run_dir[0], proc.returncode))  # the import keys the PDF's content (about 0.5 s)
    except Exception as err:  # noqa: BLE001  # reason: any failure must still end the run as failed, with the lock released
        st.update(status='failed', message=f'{type(err).__name__}: {err}')
    finally:
        try:
            if proc.returncode is None:
                proc.kill()
            if st['status'] == 'running':  # cancelled mid-run
                st.update(status='failed', message=INTERRUPTED)
            _save(st)
        finally:
            RUN_LOCK.release()


def _finish(run_dir, code):
    if code != 0:
        return {'status': 'failed', 'message': f'the harness exited with code {code}'}
    if not run_dir or not (run_dir / 'run.json').exists():
        return {'status': 'failed', 'message': 'the harness left no run.json'}
    rec = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
    if rec.get('stopReason') == 'error' or not (run_dir / 'output' / 'entities.json').exists():
        return {'status': 'failed', 'message': rec.get('error') or 'the harness produced no entities'}
    note = '' if rec.get('stopReason') == 'finished' else f" (stopped early: {rec.get('stopReason')})"
    return {'status': 'done', 'jobId': import_run(run_dir), 'costUsd': rec.get('costUsd') or 0, 'message': f'finished{note}'}


@router.post('/agent/harness/run')
async def run(request: Request, fileName: str = Query('document.pdf')):
    data = await request.body()
    if not data.startswith(b'%PDF'):
        raise HTTPException(400, 'request body must be a PDF')
    if RUN_LOCK.locked():
        raise HTTPException(409, 'a pipeline run is already in progress')
    name = Path(fileName).name or 'document.pdf'
    if not name.lower().endswith('.pdf'):
        name += '.pdf'
    await RUN_LOCK.acquire()  # no await between the check and this, so the 409 above is race-free
    proc = None
    try:
        key = jobs.job_id_for(name, data)
        folder = jobs.jobs_root() / 'harness-runs' / key
        folder.mkdir(parents=True, exist_ok=True)
        pdf = folder / name  # the import names the job after this file
        pdf.write_bytes(data)
        st = {'runId': uuid.uuid4().hex[:12], 'key': key, 'status': 'running', 'startedAt': jobs.now_iso(), 't0': time.time(),
              'elapsedS': 0, 'costUsd': 0, 'message': 'starting the harness', 'jobId': None}
        proc = await asyncio.create_subprocess_exec(*_command(pdf), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT, cwd=AGENT_ROOT,
                                                    env={**os.environ, 'OPENAI_LOG': 'info'})
        _save(st)
        task = asyncio.create_task(_watch(st, proc))  # from here the watcher releases the lock
    except BaseException as err:
        if proc and proc.returncode is None:
            proc.kill()
        RUN_LOCK.release()
        if isinstance(err, (OSError, ValueError)):  # e.g. the command does not exist: the viewer offers the workflow
            return StreamingResponse(iter([_line({'type': 'started', 'runId': ''}),
                                           _line({'type': 'error', 'message': f'could not start the harness: {err}', 'offerWorkflow': True})]),
                                     media_type='application/x-ndjson')
        raise
    _TASKS.add(task)  # keep a reference; the watcher outlives the request
    task.add_done_callback(_TASKS.discard)
    return StreamingResponse(with_heartbeat(_stream(st)), media_type='application/x-ndjson', headers=STREAM_HEADERS)


async def _stream(st):
    yield _line({'type': 'started', 'runId': st['runId']})
    last = None
    while st['status'] == 'running':
        await asyncio.sleep(0.25)
        if st['status'] == 'running' and st['message'] != last:
            last = st['message']
            yield _line({'type': 'progress', 'message': last, 'elapsedS': st['elapsedS'], 'costUsd': st['costUsd']})
    if st['status'] == 'done':
        yield _line({'type': 'result', 'jobId': st['jobId'], 'message': st['message']})
    else:
        yield _line({'type': 'error', 'message': st['message'], 'offerWorkflow': True})


@router.get('/agent/harness/runs/{run_id}')
async def status(run_id: str):
    st = RUNS.get(run_id)
    if not st:  # after a restart: the saved file
        found = next(iter((jobs.jobs_root() / 'harness-runs').glob(f'*/{Path(run_id).name}.status.json')), None)
        if not found:
            raise HTTPException(404, 'unknown run')
        st = json.loads(found.read_text(encoding='utf-8'))
        if st['status'] == 'running':  # one server process: a saved 'running' is from a run that died with it
            st = {**st, 'status': 'failed', 'message': INTERRUPTED}
    return _public(st)
