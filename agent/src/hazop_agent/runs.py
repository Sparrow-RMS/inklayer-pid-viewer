"""How many HAZOP pipeline runs an organisation may make: a total for its contract.

The pipeline is where most of the model cost is, so an operator can cap it per organisation
(tenants.run_limit, set in the operator console; empty means no limit). The limit is a total
that never resets on its own: when a client buys more runs, the operator raises it.

Only fresh runs that produce the drawing's nodes count:

- Uploading a drawing the organisation has already run replays its saved steps without
  model calls, so it is free and always allowed, even at the limit.
- A fresh run holds a slot from the moment it starts (`claim`), so two runs started together
  can't both take the last one. When it ends (`finish`), it counts if the drawing's nodes were
  saved, and the slot is given back if not: a failed run costs the client nothing. Sparrow
  carries its model cost, which Billing still shows.
- A run whose end was never recorded (the server stopped mid-run) holds its slot for a day,
  then stops counting.

The client application is told only that the organisation has no runs left, never its
limit or count (those are the operator's business; see the design's isolation tests).
"""
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from . import auth

NO_RUNS_LEFT = ("your organisation has used all the HAZOP pipeline runs in its contract; "
                "drawings already run still open. Contact Sparrow to add more runs")
STALE_AFTER = timedelta(days=1)


def used(conn, tenant_id):
    """Runs that count: finished with the drawing's nodes, or still running (holding a slot)."""
    cutoff = (datetime.now(timezone.utc) - STALE_AFTER).isoformat()
    return conn.execute("SELECT COUNT(*) FROM pipeline_runs WHERE tenant_id = ? "
                        "AND (status = 'done' OR (status = 'running' AND at > ?))", (tenant_id, cutoff)).fetchone()[0]


def claim(tenant_id, job_id, user_id=None):
    """Holds a slot for a fresh run, or raises 429 when none are left; returns the run's id.
    The check and the hold are one transaction."""
    run_id = uuid.uuid4().hex
    with closing(auth._connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT run_limit FROM tenants WHERE id = ?', (tenant_id,)).fetchone()
        limit = row['run_limit'] if row else None
        if limit is not None and used(conn, tenant_id) >= limit:
            raise HTTPException(429, NO_RUNS_LEFT)
        conn.execute('INSERT INTO pipeline_runs (id, tenant_id, job_id, user_id, at) VALUES (?,?,?,?,?)',
                     (run_id, tenant_id, job_id, user_id, auth._now()))
    return run_id


def finish(run_id, produced):
    """Records how a run ended: 'done' (counts) if it saved the drawing's nodes, else 'failed' (doesn't)."""
    with closing(auth._connect()) as conn, conn:
        conn.execute("UPDATE pipeline_runs SET status = ?, finished_at = ? WHERE id = ? AND status = 'running'",
                     ('done' if produced else 'failed', auth._now(), run_id))
