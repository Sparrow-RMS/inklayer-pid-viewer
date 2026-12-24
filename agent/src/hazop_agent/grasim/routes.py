"""Linking a drawing to a Grasim Hazop, and how its push stands.

    GET  /agent/grasim/hazops?page=&pageSize=          the Hazops this person can see in Grasim
    GET  /agent/grasim/hazops/{hazop_id}/drawing       {jobId, canEdit}: the drawing linked to this Hazop, to open it again
    GET  /agent/grasim/studies/{study_id}              link and push status
    PUT  /agent/grasim/studies/{study_id}/link         {hazopId} -> status; the first push starts
                                                       (POST /agent/run?hazopId= links the same way, server.py)
    POST /agent/grasim/studies/{study_id}/sync         Retry -> status
"""
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from .. import grasim, tenancy
from ..auth import may_edit, signed_in
from ..pipeline import jobs
from . import accounts, sync
from .assumptions import CLOSED_REVISIONS
from .client import GrasimError, SignInNeeded


def _on():
    if not grasim.enabled():
        raise HTTPException(404, 'Grasim is not set up on this server')


router = APIRouter(prefix='/agent/grasim', dependencies=[Depends(_on)])


def _ask(user, call):
    try:
        with accounts.client_for(user['id']) as client:
            return call(client)
    except GrasimError as err:
        # 401 only when it is the person's own Grasim token: signing in again helps them. A local account's calls use
        # the server's token, and a 401 would sign that account out of the viewer for nothing.
        own = isinstance(err, SignInNeeded) and accounts.is_grasim(user['id'])
        raise HTTPException(401 if own else err.status if err.status in (403, 404) else 502, str(err)) from None


def _name(part):
    return (part or {}).get('name')


@router.get('/hazops')
def list_hazops(page: int = Query(1, ge=1), pageSize: int = Query(50, ge=1, le=200), user=Depends(signed_in)):
    found = _ask(user, lambda c: c.hazops(page, pageSize))
    return {'count': found['count'], 'items': [
        {'id': h['id'], 'name': h['name'], 'pidNumber': (h.get('hazopPid') or {}).get('number'), 'site': _name(h.get('site')),
         'department': _name(h.get('department')), 'state': h.get('workflowState'), 'revision': _name(h.get('currentRevision'))}
        for h in (row['resource'] for row in found['data'] or [])]}


@router.get('/hazops/{hazop_id}/drawing')
def drawing(hazop_id: int = Path(ge=1), user=Depends(signed_in)):
    _ask(user, lambda c: c.detail(hazop_id))  # first: only someone Grasim shows the Hazop to learns of its drawing
    with closing(sync._connect()) as conn:  # the caller's organisation's own database
        row = conn.execute('SELECT study_id FROM grasim_studies WHERE hazop_id = ?', (hazop_id,)).fetchone()
    if row is None:
        return {'jobId': None, 'canEdit': False}
    return {'jobId': row['study_id'], 'canEdit': may_edit(user, row['study_id'])}


@router.get('/studies/{study_id}')
def get_status(study_id: str):
    return sync.status(study_id)


class LinkIn(BaseModel):
    hazopId: int = Field(ge=1)


@router.put('/studies/{study_id}/link')
def link(study_id: str, body: LinkIn, user=Depends(signed_in)):
    if user['role'] not in ('admin', 'member'):  # a Hazop's Owner edits its drawing, but does not say which drawing that is
        raise HTTPException(403, f"your role ({user['role']}) can't do this")
    manifest = jobs.read_manifest(study_id)
    if not manifest and not sync.status(study_id)['linked']:  # linked by its run, which has not saved anything yet
        raise HTTPException(404, 'no such drawing; run the Workflow first')
    if manifest.get('source') == 'harness':
        raise HTTPException(422, 'only Workflow results can be sent to Grasim')
    record_link(study_id, body.hazopId, user)
    sync.start(study_id)
    return sync.status(study_id)


def record_link(study_id, hazop_id, user):
    """Checks the Hazop and records the link, without pushing. True when the drawing had none before."""
    detail = _ask(user, lambda c: c.detail(hazop_id))
    revision = detail.get('currentRevisionDetail')
    if not revision:
        raise HTTPException(409, 'this Hazop has no working revision')
    if revision.get('status') in CLOSED_REVISIONS:
        raise HTTPException(409, f"this Hazop's revision is {revision['status']}, so nothing can be sent to it")
    with closing(sync._connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT hazop_id FROM grasim_studies WHERE study_id = ?', (study_id,)).fetchone()
        sent = conn.execute("SELECT 1 FROM grasim_items WHERE study_id = ? AND (kind != 'file' OR grasim_id IS NOT NULL)", (study_id,)).fetchone()
        running = (tenancy.current_tenant_id(), study_id) in sync._active  # its rows are not recorded yet
        if row and row['hazop_id'] != hazop_id and (sent or running):
            raise HTTPException(409, 'this drawing was already sent to another Hazop')
        if conn.execute('SELECT 1 FROM grasim_studies WHERE hazop_id = ? AND study_id != ?', (hazop_id, study_id)).fetchone():
            raise HTTPException(409, 'another drawing is already linked to this Hazop')
        if not sent:  # nothing is there yet, so the revision is read afresh
            sync.forget_refused_files(conn, study_id)
            conn.execute('INSERT OR REPLACE INTO grasim_studies (study_id, hazop_id, hazop_name, revision_id) VALUES (?,?,?,?)',
                         (study_id, hazop_id, detail.get('name') or '', revision['id']))
    return row is None


def forget_link(study_id):
    """Takes back a link just recorded for a run that was then refused."""
    with closing(sync._connect()) as conn, conn:
        conn.execute('DELETE FROM grasim_studies WHERE study_id = ?', (study_id,))


@router.post('/studies/{study_id}/sync', status_code=202)
def retry(study_id: str):
    if not sync.status(study_id)['linked']:
        raise HTTPException(409, 'this drawing is not linked to a Hazop')
    with closing(sync._connect()) as conn, conn:
        sync.forget_refused_files(conn, study_id)
    sync.start(study_id)
    return sync.status(study_id)
