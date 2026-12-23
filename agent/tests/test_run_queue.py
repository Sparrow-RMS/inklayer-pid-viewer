"""The pipeline run queue (run_queue.py): fresh runs wait their turn, organisations share the
capacity fairly, a run outlives its browser, and a drawing already run skips the queue."""
import asyncio
import json
import logging
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from hazop_agent import auth, run_queue, runs, server, tenancy
from hazop_agent.auth import current_user
from hazop_agent.errors import AUTH
from hazop_agent.pipeline import jobs

from .conftest import FIXTURE_PDF, TEST_TENANT, user_as
from .test_public_errors import assert_clean, assert_logged, provider_down

OTHER = 'other-tenant'
client = TestClient(server.app)


class FakeGraph:
    """Saves step3 like a real run; waits for `gate` first when one is set, to hold a run 'running'."""
    gate: asyncio.Event | None = None
    started: list = []

    async def astream(self, payload, config, stream_mode):
        job_id = config['configurable']['thread_id']
        FakeGraph.started.append((tenancy.current_tenant_id(), job_id))
        if FakeGraph.gate is not None:
            await FakeGraph.gate.wait()
        jobs.write_artifact(job_id, 'step3', {'pages': []})
        yield 'values', {'job_id': job_id, 'file_name': 'x.pdf', 'step3': {'pages': []}, 'issues': []}


@pytest.fixture(autouse=True)
def fresh_queue(jobs_dir, monkeypatch):
    for name, value in (('_worker', None), ('_wake', None), ('_logs', {}), ('_last_started', {}), ('_tasks', {}), ('_started', 0)):
        monkeypatch.setattr(run_queue, name, value)
    monkeypatch.setattr(server, 'graph', FakeGraph())
    monkeypatch.setenv('PIPELINE_CONCURRENCY', '2')
    monkeypatch.setenv('PIPELINE_PER_ORG', '1')
    FakeGraph.gate, FakeGraph.started = None, []
    yield
    if run_queue._worker is not None:
        run_queue._worker.cancel()


def pdf(name):
    return FIXTURE_PDF.read_bytes() + name.encode()  # a different drawing per name


async def queue(tenant_id, name, max_nodes=None):
    run_queue.ensure_worker()
    data = pdf(name)
    return await run_queue.enqueue(tenant_id, 'user-1', jobs.job_id_for(f'{name}.pdf', data), f'{name}.pdf', data, max_nodes)


async def until(condition, timeout=5.0):
    for _ in range(int(timeout / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError('timed out')


def states():
    return {(r['tenant_id'], r['file_name']): r['state'] for r in _rows()}


def _rows():
    with closing(auth._connect()) as conn:
        return [dict(r) for r in conn.execute('SELECT * FROM run_queue')]


def started_names():
    return [job.split('-')[0] for _, job in FakeGraph.started]


# --- fairness and capacity ----------------------------------------------------------------------

async def test_organisations_take_turns_instead_of_first_come_first_served(monkeypatch):
    monkeypatch.setenv('PIPELINE_CONCURRENCY', '1')
    FakeGraph.gate = asyncio.Event()
    for name in ('a1', 'a2', 'a3'):
        await queue(TEST_TENANT, name)
    await queue(OTHER, 'b1')
    await until(lambda: len(FakeGraph.started) == 1)
    FakeGraph.gate.set()
    await until(lambda: not _rows())
    # Acme queued three before the other organisation's one; the other's still runs second.
    assert started_names() == ['a1', 'b1', 'a2', 'a3']


async def test_one_organisation_cannot_take_every_slot():
    FakeGraph.gate = asyncio.Event()
    await queue(TEST_TENANT, 'a1')
    await queue(TEST_TENANT, 'a2')
    await queue(OTHER, 'b1')
    await until(lambda: len(FakeGraph.started) == 2)
    await asyncio.sleep(0.05)
    assert states() == {(TEST_TENANT, 'a1.pdf'): 'running', (TEST_TENANT, 'a2.pdf'): 'queued', (OTHER, 'b1.pdf'): 'running'}
    FakeGraph.gate.set()
    await until(lambda: not _rows())


async def test_the_same_drawing_queued_twice_is_one_run_and_one_slot():
    FakeGraph.gate = asyncio.Event()
    first = await queue(TEST_TENANT, 'a1')
    second = await queue(TEST_TENANT, 'a1')
    assert first == second
    with closing(auth._connect()) as conn:
        assert runs.used(conn, TEST_TENANT) == 1
    FakeGraph.gate.set()
    await until(lambda: not _rows())


# --- a run's life -------------------------------------------------------------------------------

async def test_a_run_finishes_with_nobody_following_it():
    run_id = await queue(TEST_TENANT, 'a1')  # never followed, like a closed browser tab
    await until(lambda: not _rows())
    with closing(auth._connect()) as conn:
        assert conn.execute('SELECT status FROM pipeline_runs WHERE id = ?', (run_id,)).fetchone()[0] == 'done'
    # Its PDF copy is gone once it ends.
    assert not (jobs.tenant_root(TEST_TENANT) / run_queue.QUEUE_DIR / run_id).exists()
    events = [e async for e in run_queue.follow(run_id)]
    assert [e['type'] for e in events] == ['queued', 'started', 'run', 'result']


async def test_a_queued_run_can_be_cancelled_and_gives_its_slot_back(monkeypatch):
    monkeypatch.setenv('PIPELINE_CONCURRENCY', '1')
    FakeGraph.gate = asyncio.Event()
    running = await queue(TEST_TENANT, 'a1')
    waiting = await queue(OTHER, 'b1')
    await until(lambda: len(FakeGraph.started) == 1)
    assert await run_queue.cancel(waiting, TEST_TENANT) is False  # not this organisation's
    assert await run_queue.cancel(running, TEST_TENANT) is False  # already started
    assert await run_queue.cancel(waiting, OTHER) is True
    with closing(auth._connect()) as conn:
        assert runs.used(conn, OTHER) == 0
    assert [e['type'] for e in [e async for e in run_queue.follow(waiting)]] == ['queued', 'error']
    FakeGraph.gate.set()
    await until(lambda: not _rows())
    assert started_names() == ['a1']


async def test_an_error_outside_the_graph_also_reaches_followers_as_public_text(monkeypatch, caplog):
    # Raised before pipeline_events' own try, so it is run_queue._execute's except that reports it.
    async def broken(pdf, max_nodes):
        raise provider_down()
        yield

    monkeypatch.setattr(server, 'pipeline_events', broken)
    with caplog.at_level(logging.WARNING):
        run_id = await queue(TEST_TENANT, 'a1')
        await until(lambda: not _rows())
    events = [e async for e in run_queue.follow(run_id)]
    assert events[-1] == {'type': 'error', 'message': AUTH}
    assert_clean(json.dumps(events))
    assert_logged(caplog)
    with closing(auth._connect()) as conn:
        assert runs.used(conn, TEST_TENANT) == 0


async def test_a_failed_run_gives_its_slot_back_and_tells_followers_only_the_public_text(monkeypatch, caplog):
    class Broken:
        async def astream(self, payload, config, stream_mode):
            raise provider_down()
            yield

    monkeypatch.setattr(server, 'graph', Broken())
    with caplog.at_level(logging.WARNING):
        run_id = await queue(TEST_TENANT, 'a1')
        await until(lambda: not _rows())
    events = [e async for e in run_queue.follow(run_id)]
    assert events[-1] == {'type': 'error', 'message': AUTH}
    assert_clean(json.dumps(events))
    assert_logged(caplog)
    with closing(auth._connect()) as conn:
        assert runs.used(conn, TEST_TENANT) == 0


def test_recover_requeues_a_running_run_and_drops_one_whose_pdf_is_gone():
    with closing(auth._connect()) as conn, conn:
        for run_id, state in (('kept', 'running'), ('lost', 'queued')):
            conn.execute("INSERT INTO run_queue (id, tenant_id, job_id, file_name, max_nodes, user_id, state, created_at) "
                         "VALUES (?, ?, 'j', 'a.pdf', NULL, 'u', ?, ?)", (run_id, TEST_TENANT, state, auth._now()))
            conn.execute("INSERT INTO pipeline_runs (id, tenant_id, job_id, at) VALUES (?, ?, 'j', ?)", (run_id, TEST_TENANT, auth._now()))
    kept = jobs.tenant_root(TEST_TENANT) / run_queue.QUEUE_DIR / 'kept' / 'a.pdf'
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b'%PDF')
    run_queue.recover()
    assert {r['id']: r['state'] for r in _rows()} == {'kept': 'queued'}
    with closing(auth._connect()) as conn:
        assert conn.execute("SELECT status FROM pipeline_runs WHERE id = 'lost'").fetchone()[0] == 'failed'


# --- over HTTP ----------------------------------------------------------------------------------

def lines(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line]


def test_upload_is_queued_then_runs_and_can_be_followed_again():
    events = lines(client.post('/agent/run', params={'fileName': 'a1.pdf'}, content=pdf('a1')))
    assert [e['type'] for e in events] == ['queued', 'started', 'run', 'result']
    run_id = events[0]['runId']
    assert events[0]['ahead'] == 0
    again = lines(client.get(f'/agent/runs/{run_id}/events'))
    assert again == events
    assert client.get('/agent/runs').json() == []


def test_another_organisation_cannot_follow_or_cancel_a_run():
    run_id = lines(client.post('/agent/run', params={'fileName': 'a1.pdf'}, content=pdf('a1')))[0]['runId']
    server.app.dependency_overrides[current_user] = lambda: user_as('admin', tenant_id=OTHER)
    try:
        assert client.get(f'/agent/runs/{run_id}/events').status_code == 404
        assert client.delete(f'/agent/runs/{run_id}').status_code == 404
    finally:
        server.app.dependency_overrides[current_user] = lambda: user_as('admin')


def test_a_drawing_already_run_replays_without_queueing():
    lines(client.post('/agent/run', params={'fileName': 'a1.pdf'}, content=pdf('a1')))
    events = lines(client.post('/agent/run', params={'fileName': 'a1.pdf'}, content=pdf('a1')))
    assert events[0] == {'type': 'run', 'jobId': jobs.job_id_for('a1.pdf', pdf('a1')), 'cached': True}
    assert events[-1]['type'] == 'result'


def test_at_the_run_limit_an_upload_is_refused_before_queueing():
    with closing(auth._connect()) as conn, conn:
        conn.execute("INSERT INTO tenants (id, name, created_at, run_limit) VALUES (?, 'Test Org', '2026-01-01', 0)", (TEST_TENANT,))
    r = client.post('/agent/run', params={'fileName': 'a1.pdf'}, content=pdf('a1'))
    assert r.status_code == 429 and r.json()['detail'] == runs.NO_RUNS_LEFT
    assert _rows() == []


async def test_with_room_to_spare_one_organisation_still_runs_one_at_a_time():
    FakeGraph.gate = asyncio.Event()
    await queue(TEST_TENANT, 'a1')
    await queue(TEST_TENANT, 'a2')
    await until(lambda: len(FakeGraph.started) == 1)
    await asyncio.sleep(0.1)
    # Two slots overall, but PIPELINE_PER_ORG=1: the second waits.
    assert states() == {(TEST_TENANT, 'a1.pdf'): 'running', (TEST_TENANT, 'a2.pdf'): 'queued'}
    FakeGraph.gate.set()
    await until(lambda: not _rows())
    assert started_names() == ['a1', 'a2']


# --- an organisation whose access has ended ------------------------------------------------------

def set_tenant(tenant_id, status='active', contract_end=None):
    with closing(auth._connect()) as conn, conn:
        conn.execute('INSERT OR REPLACE INTO tenants (id, name, created_at, status, contract_end) VALUES (?, ?, ?, ?, ?)',
                     (tenant_id, tenant_id, '2026-01-01', status, contract_end))


def slot_used(tenant_id):
    with closing(auth._connect()) as conn:
        return runs.used(conn, tenant_id)


async def test_queued_runs_of_a_suspended_organisation_never_start_and_give_their_slot_back():
    set_tenant(TEST_TENANT, status='suspended')
    run_id = await queue(TEST_TENANT, 'a1')
    await until(lambda: not _rows())
    events = [e async for e in run_queue.follow(run_id)]
    assert [e['type'] for e in events] == ['queued', 'error'] and events[-1]['message'] == run_queue.ENDED
    assert FakeGraph.started == [] and slot_used(TEST_TENANT) == 0
    assert not (jobs.tenant_root(TEST_TENANT) / run_queue.QUEUE_DIR / run_id).exists()


async def test_a_run_going_when_the_contract_ends_stops_and_gives_its_slot_back():
    set_tenant(TEST_TENANT, contract_end='2999-01-01')
    FakeGraph.gate = asyncio.Event()
    run_id = await queue(TEST_TENANT, 'a1')
    await until(lambda: len(FakeGraph.started) == 1)
    set_tenant(TEST_TENANT, contract_end='2000-01-01')
    FakeGraph.gate.set()
    await until(lambda: not _rows())
    events = [e async for e in run_queue.follow(run_id)]
    assert events[-1] == {'type': 'error', 'message': run_queue.ENDED} and 'result' not in [e['type'] for e in events]
    assert slot_used(TEST_TENANT) == 0


async def test_one_queued_run_failing_to_end_does_not_strand_the_others(monkeypatch):
    set_tenant(TEST_TENANT, status='suspended')
    real_finish = runs.finish
    bad = []

    def finish(run_id, produced):
        if run_id in bad:
            raise sqlite3.OperationalError('database is locked')
        real_finish(run_id, produced)

    monkeypatch.setattr(runs, 'finish', finish)
    bad.append(await queue(TEST_TENANT, 'a1'))
    good = await queue(TEST_TENANT, 'a2')
    await until(lambda: states() == {(TEST_TENANT, 'a1.pdf'): 'queued'})  # a2 ended; a1 waits to be tried again
    assert [e['type'] for e in [e async for e in run_queue.follow(good)]] == ['queued', 'error']
    bad.clear()
    run_queue.wake()
    await until(lambda: not _rows())
    assert slot_used(TEST_TENANT) == 0


def test_a_locked_database_while_checking_the_organisation_does_not_stop_a_run(monkeypatch):
    def locked(_conn):
        raise sqlite3.OperationalError('database is locked')

    monkeypatch.setattr(run_queue, '_closed_tenants', locked)
    assert run_queue._is_open(TEST_TENANT) is True


async def test_a_run_is_pushed_to_grasim_as_the_person_who_started_it(monkeypatch):
    pushed = []
    monkeypatch.setattr(server.grasim_sync, 'start', lambda study: pushed.append((study, tenancy.current_tenant_id(), tenancy.current_user_id())))
    await queue(TEST_TENANT, 'one')
    await until(lambda: pushed)
    assert pushed == [(jobs.job_id_for('one.pdf', pdf('one')), TEST_TENANT, 'user-1')]
