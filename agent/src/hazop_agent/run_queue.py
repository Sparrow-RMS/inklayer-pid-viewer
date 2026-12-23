"""The queue for HAZOP pipeline runs: runs wait their turn instead of being refused, and the
organisations share the capacity fairly.

    upload (POST /agent/run) ──► the PDF is saved, a run-limit slot is held (runs.py) and a
                                 row is added to run_queue: 'queued'. The response follows the run.
    worker ──► starts queued runs while there is room ──► the run's events go to its log
           ──► when it ends: the slot is kept or given back (runs.finish), the row and PDF go.

Capacity, set in agent/.env:

    PIPELINE_CONCURRENCY=2   runs at once, for everyone (model rate limits and CPU set this)
    PIPELINE_PER_ORG=1       runs at once for one organisation, so no client takes every slot

Fairness: when there is room, the next run is taken from the organisation that started a run
least recently, not first come first served. If one organisation queues ten drawings and
another queues one, the other's runs next. Two runs of the same drawing never run at once
(they would write the same folder), and uploading a drawing that is already queued or
running with the same options follows that run instead of starting another.

A run belongs to the queue, not to the browser: closing the tab doesn't stop it, and
GET /agent/runs/{id}/events follows it again (replaying what it has said so far). A run that
was running when the server stopped is queued again when it starts.

Events are kept in memory, in this process: the queue supports one agent process for now.
Several processes (behind nginx) need the run logs and the "pick the next run" step shared;
the run_queue table is ready for that (picking is one transaction), the logs are not.
"""
import asyncio
import logging
import os
import shutil
import sqlite3
from contextlib import aclosing, closing
from dataclasses import dataclass, field


from . import auth, runs, tenancy, usage
from .errors import public_error
from .pipeline import jobs

log = logging.getLogger(__name__)

QUEUE_DIR = '.queue'      # in the organisation's folder; not a valid job id, so never listed as a drawing
KEEP_LOG_SECONDS = 600    # a finished run's events stay this long, for a viewer that reconnects late
ENDED = "your organisation's access has ended"  # why a run is stopped when its organisation is suspended or its contract ends
POLL_SECONDS = 5          # the worker also looks for work this often, besides being woken


def concurrency():
    return max(1, int(os.environ.get('PIPELINE_CONCURRENCY') or 2))


def per_org():
    return max(1, int(os.environ.get('PIPELINE_PER_ORG') or 1))


def artifact_for(max_nodes):
    return 'step3-consolidated' if max_nodes else 'step3'


# --- a run's events ------------------------------------------------------------------------------

@dataclass
class RunLog:
    tenant_id: str
    events: list = field(default_factory=list)
    closed: bool = False
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)

    async def add(self, event):
        async with self.changed:
            self.events.append(event)
            self.changed.notify_all()

    async def close(self):
        async with self.changed:
            self.closed = True
            self.changed.notify_all()


_logs: dict[str, RunLog] = {}


def _log(run_id, tenant_id):
    if run_id not in _logs:
        _logs[run_id] = RunLog(tenant_id)
    return _logs[run_id]


async def follow(run_id):
    """The run's events from the start, then as they come, until it ends."""
    run_log = _logs[run_id]
    seen = 0
    while True:
        async with run_log.changed:
            await run_log.changed.wait_for(lambda n=seen: len(run_log.events) > n or run_log.closed)
            new, closed = run_log.events[seen:], run_log.closed
        seen += len(new)
        for event in new:
            yield event
        if closed and seen == len(run_log.events):
            return


def log_for(run_id, tenant_id):
    """The run's log, if it is this organisation's and still known; else None (a 404 for the caller)."""
    run_log = _logs.get(run_id)
    return run_log if run_log and run_log.tenant_id == tenant_id else None


# --- the queue table -----------------------------------------------------------------------------

def _pdf_dir(tenant_id, run_id):
    return jobs.tenant_root(tenant_id) / QUEUE_DIR / run_id


def _ahead(conn, tenant_id, created_at):
    """This organisation's runs before this one (queued earlier, or running). Only its own: the
    client is never told about other organisations' work."""
    return conn.execute('SELECT COUNT(*) FROM run_queue WHERE tenant_id = ? AND created_at < ?',
                        (tenant_id, created_at)).fetchone()[0]


async def enqueue(tenant_id, user_id, job_id, file_name, data, max_nodes):
    """Queues a fresh run (holding a run-limit slot; 429 when none is left), or finds the same
    drawing already queued or running with the same options. Returns the run's id."""
    with closing(auth._connect()) as conn:
        same = conn.execute('SELECT id FROM run_queue WHERE tenant_id = ? AND job_id = ? AND max_nodes IS ?',
                             (tenant_id, job_id, max_nodes)).fetchone()
    if same and same['id'] in _logs:
        return same['id']
    run_id = runs.claim(tenant_id, job_id, user_id)
    pdf = _pdf_dir(tenant_id, run_id) / file_name
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(data)
    now = auth._now()
    with closing(auth._connect()) as conn, conn:
        conn.execute("INSERT INTO run_queue (id, tenant_id, job_id, file_name, max_nodes, user_id, state, created_at) "
                     "VALUES (?,?,?,?,?,?,'queued',?)", (run_id, tenant_id, job_id, file_name, max_nodes, user_id, now))
        ahead = _ahead(conn, tenant_id, now)
    await _log(run_id, tenant_id).add({'type': 'queued', 'runId': run_id, 'jobId': job_id, 'ahead': ahead})
    wake()
    return run_id


async def cancel(run_id, tenant_id):
    """Takes a queued run out of the queue and gives its slot back. False if it isn't this
    organisation's queued run (a running one can't be cancelled)."""
    with closing(auth._connect()) as conn, conn:
        removed = conn.execute("DELETE FROM run_queue WHERE id = ? AND tenant_id = ? AND state = 'queued'",
                               (run_id, tenant_id)).rowcount == 1
    if not removed:
        return False
    runs.finish(run_id, produced=False)
    await _end_unstarted(run_id, tenant_id, 'the run was cancelled before it started')
    return True


async def _end_unstarted(run_id, tenant_id, message):
    """The rest of ending a run that never started (its slot is already given back): PDF gone, followers told."""
    shutil.rmtree(_pdf_dir(tenant_id, run_id), ignore_errors=True)
    run_log = _log(run_id, tenant_id)
    await run_log.add({'type': 'error', 'message': message})
    await run_log.close()
    _forget_later(run_id)


def _closed_tenants(conn):
    """Organisations that are suspended or past their contract end. One with no tenants row counts as open."""
    return {t['id'] for t in conn.execute('SELECT id, status, contract_end FROM tenants').fetchall()
            if not auth._tenant_open(t['status'], t['contract_end'])}


def _is_open(tenant_id):
    try:
        with closing(auth._connect()) as conn:
            return tenant_id not in _closed_tenants(conn)
    except sqlite3.Error:  # a locked database must not abort a healthy run: keep it going
        log.exception('pipeline queue: could not check whether organisation %s is open', tenant_id)
        return True


async def _end_closed_queued():
    """Queued runs of a suspended or ended organisation never start: they end with ENDED and give their slot back."""
    with closing(auth._connect()) as conn:
        closed = _closed_tenants(conn)
        rows = [r for r in conn.execute("SELECT id, tenant_id FROM run_queue WHERE state = 'queued'") if r['tenant_id'] in closed]
    for r in rows:
        try:  # one run failing must not strand the others; its row stays queued and is tried again at the next look
            runs.finish(r['id'], produced=False)
            with closing(auth._connect()) as conn, conn:
                if conn.execute("DELETE FROM run_queue WHERE id = ? AND state = 'queued'", (r['id'],)).rowcount != 1:
                    continue  # cancelled meanwhile
            await _end_unstarted(r['id'], r['tenant_id'], ENDED)
        except Exception:
            log.exception('pipeline queue: could not end queued run %s', r['id'])


def active(tenant_id):
    """This organisation's queued and running runs, oldest first."""
    with closing(auth._connect()) as conn:
        rows = conn.execute('SELECT * FROM run_queue WHERE tenant_id = ? ORDER BY created_at', (tenant_id,)).fetchall()
        return [{'runId': r['id'], 'jobId': r['job_id'], 'fileName': r['file_name'], 'maxNodes': r['max_nodes'],
                 'state': r['state'], 'queuedAt': r['created_at'], 'startedAt': r['started_at'],
                 'ahead': _ahead(conn, tenant_id, r['created_at'])} for r in rows]


def running_count():
    with closing(auth._connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM run_queue WHERE state = 'running'").fetchone()[0]


# --- the worker ----------------------------------------------------------------------------------

_last_started: dict[str, int] = {}  # organisation -> when it last started a run (a counter), for fairness
_started = 0
_tasks: dict[str, asyncio.Task] = {}
_worker: asyncio.Task | None = None
_wake: asyncio.Event | None = None


def wake():
    if _wake is not None:
        _wake.set()


def _pick(conn):
    """The next queued run to start, fairly; None when nothing may start now."""
    rows = conn.execute('SELECT * FROM run_queue ORDER BY created_at').fetchall()
    running = [r for r in rows if r['state'] == 'running']
    if len(running) >= concurrency():
        return None
    closed = _closed_tenants(conn)
    busy_jobs = {(r['tenant_id'], r['job_id']) for r in running}
    per_tenant = {}
    for r in running:
        per_tenant[r['tenant_id']] = per_tenant.get(r['tenant_id'], 0) + 1
    candidates = [r for r in rows if r['state'] == 'queued' and per_tenant.get(r['tenant_id'], 0) < per_org()
                  and r['tenant_id'] not in closed
                  and (r['tenant_id'], r['job_id']) not in busy_jobs]
    if not candidates:
        return None
    # The organisation that started a run least recently; within it, its oldest queued run.
    return min(candidates, key=lambda r: (_last_started.get(r['tenant_id'], -1), r['created_at']))


def _start_what_fits():
    global _started
    while True:
        with closing(auth._connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = _pick(conn)
            if row is None:
                return
            conn.execute("UPDATE run_queue SET state = 'running', started_at = ? WHERE id = ?", (auth._now(), row['id']))
        _started += 1
        _last_started[row['tenant_id']] = _started
        task = asyncio.create_task(_execute(dict(row)), name=f"pipeline-run-{row['id']}")
        _tasks[row['id']] = task
        task.add_done_callback(lambda _t, run_id=row['id']: (_tasks.pop(run_id, None), wake()))


async def _execute(row):
    """Runs one queued run to its end, in this task (LangGraph keeps run state in context variables)."""
    # The same steps and events as a replay; imported here because server imports this module.
    from .server import pipeline_events

    run_id, tenant_id, job_id, max_nodes = row['id'], row['tenant_id'], row['job_id'], row['max_nodes']
    run_log = _log(run_id, tenant_id)
    pdf = _pdf_dir(tenant_id, run_id) / row['file_name']
    with tenancy.acting_for(tenant_id, row['user_id']):
        usage.begin('pipeline', job_id)
        ended = False
        try:
            await run_log.add({'type': 'started', 'runId': run_id})
            async with aclosing(pipeline_events(pdf, max_nodes)) as events:
                async for event in events:
                    if not _is_open(tenant_id):  # the cost already recorded stays
                        await run_log.add({'type': 'error', 'message': ENDED})
                        ended = True
                        break
                    await run_log.add(event)
        except Exception as err:  # reported to whoever follows the run
            await run_log.add({'type': 'error', 'message': public_error(err, f'pipeline run {run_id}')})
        finally:
            produced = not ended and jobs.has_artifact(job_id, artifact_for(max_nodes))
            runs.finish(run_id, produced)
            with closing(auth._connect()) as conn, conn:
                conn.execute('DELETE FROM run_queue WHERE id = ?', (run_id,))
            shutil.rmtree(_pdf_dir(tenant_id, run_id), ignore_errors=True)
            await run_log.close()
            _forget_later(run_id)


def _forget_later(run_id):
    asyncio.get_running_loop().call_later(KEEP_LOG_SECONDS, _logs.pop, run_id, None)


def recover():
    """At start: runs that were running when the server stopped are queued again (their PDFs
    are kept until a run ends); a queued run whose PDF is gone gives its slot back."""
    with closing(auth._connect()) as conn, conn:
        conn.execute("UPDATE run_queue SET state = 'queued', started_at = NULL WHERE state = 'running'")
        lost = [r for r in conn.execute('SELECT * FROM run_queue').fetchall()
                if not (_pdf_dir(r['tenant_id'], r['id']) / r['file_name']).exists()]
        for r in lost:
            conn.execute('DELETE FROM run_queue WHERE id = ?', (r['id'],))
    for r in lost:
        runs.finish(r['id'], produced=False)
    with closing(auth._connect()) as conn:
        for r in conn.execute('SELECT id, tenant_id FROM run_queue').fetchall():
            _log(r['id'], r['tenant_id'])


async def _loop():
    while True:
        _wake.clear()
        try:
            await _end_closed_queued()
            _start_what_fits()
        except Exception:  # the worker must outlive a bad moment (a locked database)
            log.exception('pipeline queue: could not start the next run')
        try:
            await asyncio.wait_for(_wake.wait(), POLL_SECONDS)
        except TimeoutError:
            pass


def ensure_worker():
    """Starts the worker on the running event loop if it isn't running there (the server starts
    it at startup; a test client, whose loop can change between requests, starts it on demand)."""
    global _worker, _wake
    loop = asyncio.get_running_loop()
    if _worker is not None and not _worker.done() and _worker.get_loop() is loop:
        return
    if _worker is None:
        recover()
    _wake = asyncio.Event()
    _worker = loop.create_task(_loop(), name='pipeline-queue')


async def stop_worker():
    global _worker
    if _worker is not None:
        _worker.cancel()
        _worker = None
