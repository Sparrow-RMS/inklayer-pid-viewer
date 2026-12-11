"""HAZOP pipeline run limit per organisation (runs.py): a total for the contract; only fresh
runs count, and a drawing already run always opens."""
import json
import sqlite3
from contextlib import closing

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from hazop_agent import auth, runs, server
from hazop_agent.pipeline import jobs

from .conftest import FIXTURE_PDF, TEST_TENANT

client = TestClient(server.app)


class FakeGraph:
    """Runs instantly and saves step3, as a real run would, so the next upload is cached."""
    calls = 0

    async def astream(self, payload, config, stream_mode):
        FakeGraph.calls += 1
        job_id = config['configurable']['thread_id']
        jobs.write_artifact(job_id, 'step3', {'pages': []})
        yield 'values', {'job_id': job_id, 'file_name': 'x.pdf', 'step3': {'pages': []}, 'issues': []}


@pytest.fixture(autouse=True)
def fake_graph(jobs_dir, monkeypatch):
    FakeGraph.calls = 0
    monkeypatch.setattr(server, 'graph', FakeGraph())


def set_limit(limit):
    with closing(auth._connect()) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO tenants (id, name, created_at) VALUES (?, 'Test Org', '2026-01-01')", (TEST_TENANT,))
        conn.execute('UPDATE tenants SET run_limit = ? WHERE id = ?', (limit, TEST_TENANT))


def upload(name='drawing-a.pdf', extra=b''):
    return client.post('/agent/run', params={'fileName': name}, content=FIXTURE_PDF.read_bytes() + extra)


def used():
    with closing(auth._connect()) as conn:
        return runs.used(conn, TEST_TENANT)


def finished(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line][-1]['type'] == 'result'


def test_no_limit_by_default_but_runs_are_counted():
    for i in range(3):
        assert finished(upload(f'd{i}.pdf'))
    assert used() == 3


def test_runs_stop_at_the_limit_with_a_plain_message():
    set_limit(2)
    assert finished(upload('d1.pdf')) and finished(upload('d2.pdf'))
    r = upload('d3.pdf')
    assert r.status_code == 429 and r.json()['detail'] == runs.NO_RUNS_LEFT
    # The client is not told its limit or count.
    assert '2' not in r.json()['detail']
    assert used() == 2 and FakeGraph.calls == 2


def test_a_drawing_already_run_is_free_and_opens_even_at_the_limit():
    set_limit(1)
    assert finished(upload('d1.pdf'))
    assert finished(upload('d1.pdf'))  # same drawing: replayed from its saved steps
    assert used() == 1
    assert upload('d2.pdf').status_code == 429


def test_a_limit_of_zero_allows_no_fresh_runs():
    set_limit(0)
    assert upload().status_code == 429 and used() == 0


def test_raising_the_limit_allows_more_runs():
    set_limit(1)
    assert finished(upload('d1.pdf'))
    assert upload('d2.pdf').status_code == 429
    set_limit(3)
    assert finished(upload('d2.pdf'))


def test_a_database_from_before_run_limits_gets_no_limit(data_dir):
    path = auth.accounts_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE tenants (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, tier TEXT NOT NULL DEFAULT 'pooled', "
                     "region TEXT, seat_limit INTEGER, contract_end TEXT, status TEXT NOT NULL DEFAULT 'active', created_by TEXT, "
                     "created_at TEXT NOT NULL, shared_key INTEGER NOT NULL DEFAULT 1)")
        conn.execute("INSERT INTO tenants (id, name, created_at) VALUES ('t1', 'Old', '2026-01-01')")
        conn.commit()
    with closing(auth._connect()) as conn:
        assert conn.execute("SELECT run_limit FROM tenants WHERE id = 't1'").fetchone()[0] is None


class FailingGraph:
    async def astream(self, payload, config, stream_mode):
        raise RuntimeError('model provider is down')
        yield  # an async generator


def test_a_failed_run_gives_its_slot_back(monkeypatch):
    set_limit(1)
    monkeypatch.setattr(server, 'graph', FailingGraph())
    response = upload('d1.pdf')
    assert response.status_code == 200 and '"type": "error"' in response.text
    assert used() == 0
    with closing(auth._connect()) as conn:
        assert conn.execute('SELECT status FROM pipeline_runs').fetchone()[0] == 'failed'
    monkeypatch.setattr(server, 'graph', FakeGraph())
    assert finished(upload('d1.pdf'))  # the slot is still there
    assert used() == 1


def test_a_run_in_progress_holds_its_slot():
    set_limit(1)
    run_id = runs.claim(TEST_TENANT, 'job-1')
    with pytest.raises(HTTPException) as refused:
        runs.claim(TEST_TENANT, 'job-2')
    assert refused.value.status_code == 429
    runs.finish(run_id, produced=False)
    runs.claim(TEST_TENANT, 'job-2')


def test_a_run_that_never_finished_stops_counting_after_a_day():
    set_limit(1)
    runs.claim(TEST_TENANT, 'job-1')
    with closing(auth._connect()) as conn, conn:
        conn.execute("UPDATE pipeline_runs SET at = '2000-01-01T00:00:00+00:00'")
    assert used() == 0
    runs.claim(TEST_TENANT, 'job-2')
