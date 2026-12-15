"""Start the extraction harness from the app, as a separate process, and follow it.

    POST /agent/harness/run?fileName=   (body: the PDF)  -> NDJSON
        {"type": "started", "runId": ...}
        {"type": "progress", "message": ..., "elapsedS": ..., "costUsd": ...}
        {"type": "result", "jobId": ..., "answer": the agent's last message}  or  {"type": "error", "message": ..., "offerWorkflow": true}
        {"type": "cancelled", "runId": ...}   after POST .../cancel (admin): the trace and zooms are kept, nothing is imported
    POST /agent/harness/runs/{runId}/cancel   kills the harness; {"status": ...}; a finished or cancelled run is left as it is
    GET  /agent/harness/runs/{runId}      the saved status (also after a server restart)
    GET  /agent/harness/runs/{runId}/files/{name}.png   a crop the agent rendered (any signed-in user)
    GET  /agent/harness/runs/{runId}/trace              {"events": [...], "status", "answer", "elapsedS", "costUsd"}: re-parsed from the trace
The stream also carries {"type": "step", ...} and {"type": "zoom", ...} events, built by TraceEvents (each with an `order`, equal `seq`,
an `agentKey` 'main'|'a1'.. per sub-agent namespace, and `parentId`/`agentName` saying which start row owns a sub-agent's events).

A watcher task, not tied to the request, owns RUN_LOCK from start to exit, so a closed
browser tab never leaves a half-watched run or a stuck lock.
"""
import asyncio
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse

from .harness.import_job import import_run
from .harness.prices import PRICES
from .locks import RUN_LOCK
from .pipeline import jobs
from .streaming import STREAM_HEADERS, with_heartbeat

router = APIRouter()
RUNS: dict[str, dict] = {}
_TASKS: set[asyncio.Task] = set()
AGENT_ROOT = Path(__file__).resolve().parents[2]
STDOUT_LINE_LIMIT = 16 * 1024 * 1024
POLL_S = 1.0
INTERRUPTED = 'interrupted: the server stopped during the run'


def _kill_tree(proc):
    """Kill the harness and everything it spawned (the agent's shell commands run in the cloud, but the harness may have helper processes); a plain kill leaves the children running."""
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, timeout=10, check=False)
        else:
            os.killpg(proc.pid, signal.SIGKILL)  # the harness leads its own group (start_new_session at spawn)
    except Exception:  # noqa: BLE001  # reason: best effort; the plain kill below is the fallback
        pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass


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


_NUM = r'-?(?:\d*\.\d+|\d+)'
_REGION = re.compile(rf'^\s*Region\s+([\w-]+)[,:]?\s*(?:box\s*)?[\[(]?\s*({_NUM})[,\s]+({_NUM})[,\s]+({_NUM})[,\s]+({_NUM})', re.I)
_RENDER = re.compile(rf'render\.py\s+({_NUM})\s+({_NUM})\s+({_NUM})\s+({_NUM})((?:\s+--\w+\s+[^\s;&|]+)*)')
_FLAG = re.compile(r'--(\w+)\s+([^\s;&|]+)')
_TITLED = re.compile(r'^\s*\*\*(.+?)\*\*\s*(.*)$', re.S)
_REGION_FILE = re.compile(r'regions/([\w.-]+?)\.json')


def _box(vals):
    """Four numbers as a box clamped to 0..1, or None when it is empty or upside down."""
    x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in vals)
    return [x0, y0, x1, y1] if x1 > x0 and y1 > y0 else None


def _heading(text):
    """First sentence of an agent message, markdown stripped, at most 80 characters."""
    plain = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)
    plain = re.sub(r'[*_`#>]+', '', plain).strip()
    first = re.split(r'(?<=[.!?])\s|\n', plain, maxsplit=1)[0].strip()
    if len(first) <= 80:
        return first
    return (first[:80].rsplit(' ', 1)[0] if ' ' in first[:80] else first[:80]).rstrip(' ,;:') + '…'  # cut at a word, and say it was cut


class TraceEvents:
    """Turns events.jsonl lines into the step/zoom events of the live view (one instance per run, lines in order)."""

    def __init__(self):
        self.t0, self.n = None, 0
        self.answer = ''  # the last main-agent text block, capped like a step
        self.regions = []  # (name, box) from the task descriptions
        self.pending = {}  # tool_call_id -> [(out, dpi arg, box)] for renders waiting for their result
        self.keys = {}  # namespace -> 'a1', 'a2'.. by first appearance
        self.names = {}  # agentKey -> region name from a regions/<name>.json step text
        self.prefixes = {}  # agentKey -> Counter of zoom label prefixes
        self.starts = {}  # lowercase region name -> id of its 'Region <name> started' row
        self.generics = []  # ids of the generic 'Sub-agent started' rows
        self.parent = {}  # agentKey -> region start row id, sticky once claimed
        self.claimed = {}  # agentKey -> generic row id; released when a region claim replaces it

    def feed(self, line: str) -> list[dict]:
        try:
            return self._feed(json.loads(line))
        except (ValueError, AttributeError, TypeError, KeyError):
            return []

    def _feed(self, rec):
        data = (rec.get('message') or {}).get('data') or {}
        self.t0 = self.t0 if self.t0 is not None else rec['t']
        ns = '/'.join(map(str, rec.get('namespace') or []))
        key = self.keys.setdefault(ns, f'a{len(self.keys) + 1}') if ns else 'main'
        base = {'agent': 'sub-agent' if ns else 'main', 'agentKey': key, 'elapsedS': round(rec['t'] - self.t0, 1)}
        out = []
        if data.get('tool_call_id') is not None:
            return self._zooms(data, base)
        content = data.get('content')
        for block in content if isinstance(content, list) else []:
            if block.get('type') == 'reasoning':
                for item in block.get('summary') or []:
                    text = (item.get('text') if isinstance(item, dict) else item) or ''
                    m = _TITLED.match(text)
                    out.append(self._step('reasoning', m.group(1).strip() if m else _heading(text[:1000]), (m.group(2) if m else text).strip(), base))
            elif block.get('type') == 'text' and (block.get('text') or '').strip():
                out.append(self._step('text', _heading(block['text'][:1000]), block['text'].strip(), base))
                if not rec.get('namespace'):
                    self.answer = block['text'].strip()[:4000]
        for call in data.get('tool_calls') or []:
            args = call.get('args') or {}
            if call.get('name') == 'task':
                desc = str(args.get('description') or '')
                m = _REGION.match(desc[:500])  # capped: the pattern is run on the event loop
                box = m and _box(m.groups()[1:])
                if m and box:
                    self.regions.append((m.group(1), box))
                step = self._step('region', f'Region {m.group(1)} started' if m else 'Sub-agent started', desc, base, box=box or None, region_name=m and m.group(1))
                out.append(step)
                if key == 'main':
                    self.starts.setdefault(m.group(1).lower(), step['id']) if m else self.generics.append(step['id'])
            elif call.get('name') == 'execute':
                renders = []
                for m in _RENDER.finditer(str(args.get('command') or '')):
                    flags = dict(_FLAG.findall(m.group(5)))
                    box = _box(m.groups()[:4])
                    if box and flags.get('out'):
                        dpi = re.match(r'\d+', flags.get('dpi') or '')
                        renders.append((flags['out'].strip('\'"'), int(dpi.group()) if dpi else None, box))
                if renders and call.get('id'):
                    self.pending[call['id']] = renders
        return out

    def _step(self, source, heading, text, base, box=None, region_name=None):
        self.n += 1
        if base['agentKey'] != 'main' and (m := _REGION_FILE.search(text)):
            self.names.setdefault(base['agentKey'], m.group(1).lower())
        step = {'type': 'step', 'id': f's{self.n}', 'order': self.n, 'seq': self.n, 'heading': heading, 'text': text[:4000], 'source': source,
                'notable': source == 'text', **base, **self._owner(base['agentKey'])}
        step = {**step, 'regionName': region_name} if region_name else step
        return {**step, 'box': box} if box else step

    def _owner(self, key):
        """parentId (and agentName) for a sub-agent's event from what is known now; main has no parent."""
        if key == 'main':
            return {'parentId': None}
        name = self.names.get(key) or (self.prefixes[key].most_common(1)[0][0] if self.prefixes.get(key) else None)
        if key not in self.parent and name in self.starts:
            self.parent[key], self.names[key] = self.starts[name], name  # sticky: later evidence never moves it
            self.claimed.pop(key, None)
        pid = self.parent.get(key) or self.claimed.get(key)
        if pid is None and (free := next((g for g in self.generics if g not in self.claimed.values()), None)):
            pid = self.claimed[key] = free
        return {'parentId': pid, 'agentName': self.names.get(key) or name}

    def _zooms(self, data, base):
        renders, result = self.pending.pop(data['tool_call_id'], []), data.get('content')
        if not isinstance(result, str):
            return []
        result, out = result.replace('\\', '/'), []
        for path, dpi_arg, box in renders:
            norm = path.replace('\\', '/').removeprefix('./')
            hit = re.search(r'(?:^|/)' + re.escape(norm) + ':', result, re.M)  # a longer path must not match its tail
            if not hit:  # the render failed: no crop exists
                continue
            dpi = re.search(r'at (\d+) dpi', result[hit.start():].split('\n', 1)[0])
            name = norm.rsplit('/', 1)[-1]
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            hits = [r for r in self.regions if r[1][0] <= cx <= r[1][2] and r[1][1] <= cy <= r[1][3]]
            region = min(hits, key=lambda r: (r[1][2] - r[1][0]) * (r[1][3] - r[1][1]))[0] if hits else None  # the tightest region
            self.n += 1
            if base['agentKey'] != 'main':
                self.prefixes.setdefault(base['agentKey'], Counter())[re.split(r'[-_]', name.removesuffix('.png'), maxsplit=1)[0].lower()] += 1
            out.append({'type': 'zoom', 'id': f'z{self.n}', 'order': self.n, 'seq': self.n, 'page': 0, 'box': box,
                        'bbox': [round(box[0], 4), round(box[1], 4), round(box[2] - box[0], 4), round(box[3] - box[1], 4)], 'dpi': int(dpi.group(1)) if dpi else dpi_arg,
                        'image': name if re.fullmatch(r'scratch/[\w.-]+\.png', norm) else None, 'label': name.removesuffix('.png'),
                        'region': region, **base, **self._owner(base['agentKey'])})
        return out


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


def _ledger():
    return jobs.jobs_root() / 'harness-runs' / 'e2b-ledger.jsonl'  # every E2B run of this organisation; the harness appends its own line


async def _kill_run(st, proc):
    """Kill the harness, and its E2B VM too: a harness killed mid-run never gets to close it, nor to write its ledger line."""
    await asyncio.to_thread(_kill_tree, proc)  # taskkill blocks: not on the event loop
    if st.get('sandboxId'):
        from .harness import e2b_shell  # only E2B runs need the SDK
        await asyncio.to_thread(e2b_shell.kill_sandbox, st['sandboxId'])
        seconds = round(time.time() - st.get('sandboxT0', time.time()), 1)  # from the harness's `e2b sandbox:` line: a little short
        e2b_shell.ledger_append(_ledger(), {'ts': jobs.now_iso(), 'run': Path(st['runDir']).name if st.get('runDir') else None, 'runId': None,
                                            'appRunId': st['runId'], 'sandboxId': st['sandboxId'], 'sandboxSeconds': seconds,
                                            'e2bUsd': e2b_shell.e2b_usd(seconds), 'modelUsd': st['costUsd'], 'estimated': True})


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
    _status_path(st).write_text(json.dumps({k: v for k, v in st.items() if k not in ('proc', 'events')}), encoding='utf-8')


def _timing_cost(st):
    """The `timing` and `cost` run.json holds, once the harness has written it; additive keys for the status and trace routes."""
    try:
        rec = json.loads((Path(st['runDir']) / 'run.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    return {k: rec[k] for k in ('timing', 'cost') if k in rec}


def _public(st):
    return {'runId': st['runId'], 'status': st['status'], 'startedAt': st['startedAt'], 'elapsedS': st['elapsedS'],
            'costUsd': st['costUsd'], 'message': st['message'], 'jobId': st.get('jobId'), **_timing_cost(st)}


async def _watch(st, proc):
    """Follow the process to its exit, import the run, and always release RUN_LOCK."""
    run_dir, offset, usage, parser = [None], 0, {}, TraceEvents()
    model = os.environ.get('HARNESS_MODEL') or 'gpt-6.2-sol'

    async def read_stdout():
        # Keep every line: the OpenAI client's retry and 429 messages only appear here.
        # Also kept in the run folder (trace/stdout.log), so the record of a failed or cancelled run holds what the harness printed.
        with open(_status_path(st).with_suffix('').with_suffix('.stdout.log'), 'a', encoding='utf-8') as log, contextlib.ExitStack() as stack:
            mirror = None
            async for raw in proc.stdout:
                text = raw.decode('utf-8', 'replace').strip()
                log.write(text + '\n')
                log.flush()
                if text.startswith('run folder:'):
                    run_dir[0] = Path(text.split(':', 1)[1].strip())
                    st['runDir'] = str(run_dir[0])
                elif text.startswith('e2b sandbox:'):
                    st.update(sandboxId=text.split(':', 1)[1].strip(), sandboxT0=time.time())
                if run_dir[0] and mirror is None:
                    try:
                        (run_dir[0] / 'trace').mkdir(parents=True, exist_ok=True)
                        mirror = stack.enter_context(open(run_dir[0] / 'trace' / 'stdout.log', 'a', encoding='utf-8'))
                        mirror.write(text + '\n')  # the `run folder:` line itself
                        mirror.flush()
                    except OSError:
                        mirror = False
                elif mirror:
                    mirror.write(text + '\n')
                    mirror.flush()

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
            st['events'].extend(parser.feed(ln))
        st['answer'] = parser.answer
        _save(st)

    try:
        reader = asyncio.create_task(read_stdout())
        waiter = asyncio.create_task(proc.wait())
        while not waiter.done():
            await asyncio.wait({waiter}, timeout=POLL_S)
            tail()
        await reader
        tail()
        if st.get('cancelRequested'):  # the half-written run is never imported
            st.update(status='cancelled', message='cancelled')
        else:
            st.update(await asyncio.to_thread(_finish, run_dir[0], proc.returncode))  # the import keys the PDF's content (about 0.5 s)
    except Exception as err:  # noqa: BLE001  # reason: any failure must still end the run as failed, with the lock released
        st.update(status='failed', message=f'{type(err).__name__}: {err}')
    finally:
        try:
            if proc.returncode is None:
                await _kill_run(st, proc)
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
              'elapsedS': 0, 'costUsd': 0, 'message': 'starting the harness', 'jobId': None, 'runDir': None, 'events': [], 'answer': '', 'proc': None}
        proc = await asyncio.create_subprocess_exec(*_command(pdf), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT, cwd=AGENT_ROOT,
                                                    limit=STDOUT_LINE_LIMIT,  # default 64 KB; LangSmith warnings can be far longer
                                                    env={**os.environ, 'OPENAI_LOG': 'info', 'HARNESS_LEDGER': str(_ledger())},
                                                    start_new_session=os.name != 'nt')
        st['proc'] = proc
        _save(st)
        task = asyncio.create_task(_watch(st, proc))  # from here the watcher releases the lock
    except BaseException as err:
        try:
            if proc and proc.returncode is None:
                await asyncio.to_thread(_kill_tree, proc)
        finally:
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
    last, sent = None, 0
    while st['status'] == 'running':
        await asyncio.sleep(0.25)
        batch = st['events'][sent:]
        sent += len(batch)
        for e in batch:
            yield _line(e)
        if st['status'] == 'running' and st['message'] != last:
            last = st['message']
            yield _line({'type': 'progress', 'message': last, 'elapsedS': st['elapsedS'], 'costUsd': st['costUsd']})
    for e in st['events'][sent:]:  # every step and zoom goes out before the result
        yield _line(e)
    if st['status'] == 'done':
        yield _line({'type': 'result', 'jobId': st['jobId'], 'message': st['message'], 'answer': st.get('answer', '')})
    elif st['status'] == 'cancelled':
        yield _line({'type': 'cancelled', 'runId': st['runId']})
    else:
        yield _line({'type': 'error', 'message': st['message'], 'offerWorkflow': True})


def _load(run_id):
    """The run's status: in memory, or after a restart from the saved file (a saved 'running' died with the server)."""
    st = RUNS.get(run_id)
    if not st:
        found = next(iter((jobs.jobs_root() / 'harness-runs').glob(f'*/{Path(run_id).name}.status.json')), None)
        if not found:
            raise HTTPException(404, 'unknown run')
        st = json.loads(found.read_text(encoding='utf-8'))
        if st['status'] == 'running':  # one server process: a saved 'running' is from a run that died with it
            st = {**st, 'status': 'failed', 'message': INTERRUPTED}
    return st


def _run_dir(st):
    """The run folder, only when it lies inside harness-runs; 404 for runs from before it was recorded."""
    root = (jobs.jobs_root() / 'harness-runs').resolve()
    d = Path(st['runDir']).resolve() if st.get('runDir') else None
    if not d or not d.is_relative_to(root):
        raise HTTPException(404, 'no recorded run folder')
    return d


@router.get('/agent/harness/runs/{run_id}')
async def status(run_id: str):
    return _public(_load(run_id))


@router.get('/agent/harness/runs/{run_id}/files/{name}')
async def crop(run_id: str, name: str):
    if not re.fullmatch(r'[\w.-]+\.png', name):
        raise HTTPException(404, 'no such crop')
    run_dir = _run_dir(_load(run_id))
    scratch = (run_dir / 'scratch').resolve()
    f = (scratch / name).resolve()
    if not scratch.is_relative_to(run_dir) or f.parent != scratch or not f.is_file():  # a symlink out of scratch resolves elsewhere
        raise HTTPException(404, 'no such crop')
    return FileResponse(f, media_type='image/png', headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-cache'})


@router.get('/agent/harness/runs/{run_id}/trace')
def trace(run_id: str):
    f = _run_dir(_load(run_id)) / 'trace' / 'events.jsonl'
    if not f.is_file():
        raise HTTPException(404, 'no trace')
    st, parser = _load(run_id), TraceEvents()
    events = [e for ln in f.read_text(encoding='utf-8', errors='replace').splitlines() for e in parser.feed(ln)]
    return {'events': events, 'status': st['status'], 'answer': parser.answer, 'elapsedS': st['elapsedS'], 'costUsd': st['costUsd'], **_timing_cost(st)}


@router.post('/agent/harness/runs/{run_id}/cancel')  # admin only: the router's writes_need('admin')
async def cancel(run_id: str):
    st = _load(run_id)
    proc = st.get('proc')
    if st['status'] != 'running' or not proc or proc.returncode is not None:  # finished, cancelled, or already exiting
        return {'status': st['status']}
    st['cancelRequested'] = True
    await _kill_run(st, proc)
    for _ in range(100):  # the watcher flushes the last events and sets the status
        if st['status'] != 'running':
            break
        await asyncio.sleep(0.05)
    return {'status': st['status']}
