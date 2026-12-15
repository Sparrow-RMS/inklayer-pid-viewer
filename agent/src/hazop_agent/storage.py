"""The one-time move of the data from before organisations had their own folders.

Until phase 2 of the multi-tenant rollout, drawings, worksheets, chats and study packages
were kept straight in the data directory, shared by everyone. They all belong to Sparrow's
own team, so on the first start of this version they move, as they are, into the folder
of the first organisation, Sparrow (internal):

    data/jobs/<jobId>/, hazop.sqlite3, chat.sqlite3, studies/, ...
        -> data/jobs/tenants/<Sparrow (internal) id>/...

Only accounts.sqlite3 (shared by every organisation) and tenants/ stay where they are.
Each item is renamed, not copied, so the move is quick and nothing is duplicated; an item
already at the destination is left alone (and logged), never overwritten. Runs when the
server starts and before CLI commands that use drawings; with nothing to move it does nothing.
"""
import logging
from contextlib import closing

from . import auth
from .pipeline import jobs

log = logging.getLogger(__name__)

# What stays at the top of the data directory.
_STAYS = {jobs.TENANTS_DIR, '.DS_Store'} | {f'accounts.sqlite3{suffix}' for suffix in ('', '-wal', '-shm', '-journal')}


def move_shared_data():
    """Moves what is left at the top of the data directory into Sparrow (internal)'s folder.
    Returns the names moved (empty when there was nothing to move)."""
    root = jobs.data_root()
    if not root.is_dir():
        return []
    items = sorted(p for p in root.iterdir() if p.name not in _STAYS)
    if not items:
        return []
    # Opening the accounts database first also runs the import of the accounts from before
    # organisations existed, which reads hazop.sqlite3 where it is now.
    with closing(auth._connect()) as conn, conn:
        tenant_id = auth._first_tenant(conn)
    dest = jobs.tenant_root(tenant_id)
    dest.mkdir(parents=True, exist_ok=True)
    moved = []
    for item in items:
        target = dest / item.name
        if target.exists():
            log.warning('not moving %s: %s already exists', item, target)
            continue
        item.rename(target)
        moved.append(item.name)
    if moved:
        log.warning('moved %d item(s) from %s into the organisation %r (%s): %s',
                    len(moved), root, auth.FIRST_TENANT, dest, ', '.join(moved))
    return moved
