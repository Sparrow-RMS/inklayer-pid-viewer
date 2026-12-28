"""Locks shared by the routes: one pipeline run at a time, one review write at a time per job, one Generate at a time per node."""
import asyncio

RUN_LOCK = asyncio.Lock()
_JOB_LOCKS: dict[str, asyncio.Lock] = {}


def job_lock(job_id) -> asyncio.Lock:
    return _JOB_LOCKS.setdefault(job_id, asyncio.Lock())


_NODE_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def node_lock(study_id, node_key) -> asyncio.Lock:
    """One Generate at a time per study + node UUID (the node id for a node without one).
    shortcut: held in this process only (the CLI and a second server worker are not covered), upgrade when the server runs several workers."""
    return _NODE_LOCKS.setdefault((study_id, node_key), asyncio.Lock())
