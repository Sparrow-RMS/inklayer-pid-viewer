"""Linking a drawing to a Grasim Hazop, and how its push stands.

    GET  /agent/grasim/hazops?page=&pageSize=          the Hazops this person can see in Grasim
    GET  /agent/grasim/studies/{study_id}              link and push status
    PUT  /agent/grasim/studies/{study_id}/link         {hazopId} -> status; the first push starts
    POST /agent/grasim/studies/{study_id}/sync         Retry -> status
"""
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import grasim, tenancy
from ..auth import signed_in
from ..pipeline import jobs
from . import accounts, sync
from .assumptions import CLOSED_REVISIONS
from .client import GrasimError


def _on():
    if not grasim.enabled():
        raise HTTPException(404, 'Grasim is not set up on this server')


router = APIRouter(prefix='/agent/grasim', dependencies=[Depends(_on)])


def _ask(user, call):
    try:
        with accounts.client_for(user['id']) as client:
            return call(client)
    except GrasimError as err:  # never 401, the viewer would log the person out: until sign-in exists a bad token is a server setting
        raise HTTPException(err.status if err.status in (403, 404) else 502, str(err)) from None


def _name(part):
    return (part or {}).get('name')


@router.get('/hazops')
def list_hazops(page: int = Query(1, ge=1), pageSize: int = Query(50, ge=1, le=200), user=Depends(signed_in)):
    found = _ask(user, lambda c: c.hazops(page, pageSize))
    return {'count': found['count'], 'items': [
        {'id': h['id'], 'name': h['name'], 'pidNumber': (h.get('hazopPid') or {}).get('number'), 'site': _name(h.get('site')),
         'department': _name(h.get('department')), 'state': h.get('workflowState'), 'revision': _name(h.get('currentRevision'))}
        for h in (row['resource'] for row in found['data'] or [])]}


@router.get('/studies/{study_id}')
def get_status(study_id: str):
    return sync.status(study_id)


class LinkIn(BaseModel):
    hazopId: int = Field(ge=1)


@router.put('/studies/{study_id}/link')
def link(study_id: str, body: LinkIn, user=Depends(signed_in)):
    manifest = jobs.read_manifest(study_id)
    if not manifest:
        raise HTTPException(404, 'no such drawing; run the Workflow first')
    if manifest.get('source') == 'harness':
        raise HTTPException(422, 'only Workflow results can be sent to Grasim')
    detail = _ask(user, lambda c: c.detail(body.hazopId))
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
        if row and row['hazop_id'] != body.hazopId and (sent or running):
            raise HTTPException(409, 'this drawing was already sent to another Hazop')
        if conn.execute('SELECT 1 FROM grasim_studies WHERE hazop_id = ? AND study_id != ?', (body.hazopId, study_id)).fetchone():
            raise HTTPException(409, 'another drawing is already linked to this Hazop')
        if not sent:  # nothing is there yet, so the revision is read afresh
            sync.forget_refused_files(conn, study_id)
            conn.execute('INSERT OR REPLACE INTO grasim_studies (study_id, hazop_id, hazop_name, revision_id) VALUES (?,?,?,?)',
                         (study_id, body.hazopId, detail.get('name') or '', revision['id']))
    sync.start(study_id)
    return sync.status(study_id)


@router.post('/studies/{study_id}/sync', status_code=202)
def retry(study_id: str):
    if not sync.status(study_id)['linked']:
        raise HTTPException(409, 'this drawing is not linked to a Hazop')
    with closing(sync._connect()) as conn, conn:
        sync.forget_refused_files(conn, study_id)
    sync.start(study_id)
    return sync.status(study_id)
