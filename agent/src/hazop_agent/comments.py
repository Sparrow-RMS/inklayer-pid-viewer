"""Comments on the HAZOP worksheet: a thread is a first comment plus replies, pinned to one or
more worksheet items (anchors). Tables live in worksheets.py's _SCHEMA; anchors are swept
there (sweep_anchors) when an item is deleted.

    GET    /agent/hazop/studies/{study}/comments[?nodeId=]   {threads: [...]}   (any signed-in role)
    POST   /agent/hazop/studies/{study}/comments             {anchors, body} -> thread
    POST   /agent/hazop/comment-threads/{id}/replies         {body} -> thread
    PATCH  /agent/hazop/comments/{id}                        {body}: author or admin -> thread
    DELETE /agent/hazop/comments/{id}                        a reply -> thread; the first comment -> 204, whole thread (author or admin)
    PATCH  /agent/hazop/comment-threads/{id}                 {status: open|resolved} -> thread
    PATCH  /agent/hazop/comment-threads/{id}/anchors         {anchors}: move the pin; thread author or admin -> thread
    DELETE /agent/hazop/comment-threads/{id}                 thread author or admin -> 204

Writes need admin or member (server.py), or the drawing's Grasim Owner (auth.may_edit); other viewers read only.
"""
import uuid
from contextlib import closing
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

from . import tenancy
from .auth import people, signed_in
from .pipeline import jobs
from .worksheets import KINDS, _connect, _deviation_of, _get, _tree

Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
Kind = Literal['deviations', 'causes', 'consequences', 'safeguards', 'recommendations']
assert set(Kind.__args__) == set(KINDS)

REMOVED = 'Removed user'  # the author's account was deleted: shown with no id, so only an admin can edit or delete

router = APIRouter(prefix='/agent/hazop')


class AnchorIn(BaseModel):
    kind: Kind
    itemId: str = Field(max_length=100)
    field: str | None = Field(None, max_length=50)
    quote: str | None = Field(None, max_length=5000)
    quoteStart: int | None = Field(None, ge=0)
    quoteEnd: int | None = Field(None, ge=0)

    @model_validator(mode='after')
    def _end_after_start(self):
        if self.quoteStart is not None and self.quoteEnd is not None and self.quoteEnd < self.quoteStart:
            raise ValueError('quoteEnd is before quoteStart')
        return self


def _anchor_list():
    return Field(min_length=1, max_length=50)


def _no_duplicates(anchors):
    if len({(a.kind, a.itemId) for a in anchors}) != len(anchors):
        raise ValueError('the same item is anchored twice')
    return anchors


class CommentIn(BaseModel):
    anchors: Annotated[list[AnchorIn], _anchor_list(), AfterValidator(_no_duplicates)]
    body: Body


class AnchorsIn(BaseModel):
    anchors: Annotated[list[AnchorIn], _anchor_list(), AfterValidator(_no_duplicates)]


class ReplyIn(BaseModel):
    body: Body


class StatusIn(BaseModel):
    status: Literal['open', 'resolved']


# ───────────────────────────────────────────────────────────── reading

def _threads(conn, where='', args=()):
    rows = conn.execute(f'SELECT t.* FROM comment_threads t {where} ORDER BY t.created_at, t.rowid', args).fetchall()
    if not rows:
        return []
    marks = ','.join('?' * len(rows))
    ids = [r['id'] for r in rows]
    comments = conn.execute(f'SELECT * FROM comments WHERE thread_id IN ({marks}) ORDER BY created_at, rowid', ids).fetchall()
    # Names and roles come from the accounts database; an id that isn't there is a removed user.
    known = people([r['created_by'] for r in rows] + [c['author_id'] for c in comments], tenancy.current_tenant_id())
    out = {r['id']: {'id': r['id'], 'kind': r['kind'], 'status': r['status'], 'resolvedBy': r['resolved_by'],
                     'resolvedAt': r['resolved_at'],
                     'createdBy': {'id': r['created_by'], 'name': known[r['created_by']]['name']} if r['created_by'] in known else {'id': None, 'name': REMOVED},
                     'createdAt': r['created_at'], 'anchors': [], 'comments': []} for r in rows}
    for a in conn.execute(f'SELECT * FROM comment_anchors WHERE thread_id IN ({marks}) ORDER BY rowid', ids):
        out[a['thread_id']]['anchors'].append({'id': a['id'], 'kind': a['kind'], 'itemId': a['item_id'], 'field': a['field'],
                                               'quote': a['quote'], 'quoteStart': a['quote_start'], 'quoteEnd': a['quote_end']})
    for c in comments:
        author = {'id': c['author_id'], **known[c['author_id']]} if c['author_id'] in known else {'id': None, 'name': REMOVED, 'role': None}
        out[c['thread_id']]['comments'].append({'id': c['id'], 'author': author,
                                                'body': c['body'], 'createdAt': c['created_at'], 'editedAt': c['edited_at']})
    return list(out.values())


def _thread(conn, thread_id):
    found = _threads(conn, 'WHERE t.id = ?', (thread_id,))
    if not found:
        raise HTTPException(404, f'no comment thread {thread_id}')
    return found[0]


def _item_ids(deviations):
    """(kind, id) of every item in a worksheet tree."""
    pairs = set()
    for d in deviations:
        pairs.add(('deviations', d['id']))
        for c in d['causes']:
            pairs.add(('causes', c['id']))
            for q in c['consequences']:
                pairs.add(('consequences', q['id']))
                pairs.update(('safeguards', s['id']) for s in q['safeguards'])
                pairs.update(('recommendations', r['id']) for r in q['recommendations'])
    return pairs


@router.get('/studies/{study_id}/comments')
def list_comments(study_id: str, nodeId: str | None = None):
    with closing(_connect()) as conn:
        threads = _threads(conn, 'WHERE t.study_id = ?', (study_id,))
        if nodeId:  # a thread belongs to a node through its items, since chat merge moves items between nodes
            here = _item_ids(_tree(conn, study_id, nodeId))
            threads = [t for t in threads if any((a['kind'], a['itemId']) in here for a in t['anchors'])]
        return {'threads': threads}


# ───────────────────────────────────────────────────────────── writing

def _lock(conn):
    # Take the write lock before checking that the items exist, so a delete can't slip in between the check and the anchor INSERT.
    conn.execute('BEGIN IMMEDIATE')


def _check_anchors(conn, study_id, anchors):
    for a in anchors:
        try:
            dev = _get(conn, 'deviations', _deviation_of(conn, a.kind, a.itemId))
        except HTTPException:
            raise HTTPException(422, f'no {a.kind[:-1]} {a.itemId}') from None
        if dev['study_id'] != study_id:
            raise HTTPException(422, f'{a.kind[:-1]} {a.itemId} is not in study {study_id}')


def _insert_anchors(conn, thread_id, anchors, keep_quotes_of=None):
    for a in anchors:
        quote = (a.quote, a.quoteStart, a.quoteEnd)
        if keep_quotes_of is not None and (a.kind, a.itemId) not in keep_quotes_of:
            quote = (None, None, None)  # the quote belongs to the old cell's text
        conn.execute('INSERT INTO comment_anchors (id, thread_id, kind, item_id, field, quote, quote_start, quote_end) VALUES (?,?,?,?,?,?,?,?)',
                     (uuid.uuid4().hex, thread_id, a.kind, a.itemId, a.field, *quote))


def _add_comment(conn, thread_id, user, body):
    conn.execute('INSERT INTO comments (id, thread_id, author_id, body, created_at) VALUES (?,?,?,?,?)',
                 (uuid.uuid4().hex, thread_id, user['id'], body, jobs.now_iso()))


@router.post('/studies/{study_id}/comments', status_code=201)
def create_thread(study_id: str, body: CommentIn, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        _lock(conn)
        _check_anchors(conn, study_id, body.anchors)
        thread_id = uuid.uuid4().hex
        conn.execute('INSERT INTO comment_threads (id, study_id, created_by, created_at) VALUES (?,?,?,?)',
                     (thread_id, study_id, user['id'], jobs.now_iso()))
        _insert_anchors(conn, thread_id, body.anchors)
        _add_comment(conn, thread_id, user, body.body)
        return _thread(conn, thread_id)


@router.post('/comment-threads/{thread_id}/replies')
def reply(thread_id: str, body: ReplyIn, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        _thread(conn, thread_id)
        _add_comment(conn, thread_id, user, body.body)
        return _thread(conn, thread_id)


def _author_or_admin(user, author_id):
    if user['role'] != 'admin' and user['id'] != author_id:
        raise HTTPException(403, 'only the author or an admin can do this')


def _comment(conn, comment_id):
    row = conn.execute('SELECT * FROM comments WHERE id = ?', (comment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f'no comment {comment_id}')
    return row


@router.patch('/comments/{comment_id}')
def edit_comment(comment_id: str, body: ReplyIn, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        row = _comment(conn, comment_id)
        _author_or_admin(user, row['author_id'])
        conn.execute('UPDATE comments SET body = ?, edited_at = ? WHERE id = ?', (body.body, jobs.now_iso(), comment_id))
        return _thread(conn, row['thread_id'])


@router.delete('/comments/{comment_id}', responses={204: {}})
def delete_comment(comment_id: str, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        row = _comment(conn, comment_id)
        _author_or_admin(user, row['author_id'])
        first = conn.execute('SELECT id FROM comments WHERE thread_id = ? ORDER BY created_at, rowid LIMIT 1', (row['thread_id'],)).fetchone()
        if first['id'] == comment_id:  # deleting the opening comment deletes the thread (children cascade)
            conn.execute('DELETE FROM comment_threads WHERE id = ?', (row['thread_id'],))
            return Response(status_code=204)
        conn.execute('DELETE FROM comments WHERE id = ?', (comment_id,))
        return _thread(conn, row['thread_id'])


@router.patch('/comment-threads/{thread_id}')
def set_status(thread_id: str, body: StatusIn, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        _thread(conn, thread_id)
        resolved = body.status == 'resolved'
        conn.execute('UPDATE comment_threads SET status = ?, resolved_by = ?, resolved_at = ? WHERE id = ?',
                     (body.status, user['id'] if resolved else None, jobs.now_iso() if resolved else None, thread_id))
        return _thread(conn, thread_id)


@router.patch('/comment-threads/{thread_id}/anchors')
def move_anchors(thread_id: str, body: AnchorsIn, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        _lock(conn)
        thread = _thread(conn, thread_id)
        _author_or_admin(user, thread['createdBy']['id'])
        study_id = conn.execute('SELECT study_id FROM comment_threads WHERE id = ?', (thread_id,)).fetchone()['study_id']
        _check_anchors(conn, study_id, body.anchors)
        conn.execute('DELETE FROM comment_anchors WHERE thread_id = ?', (thread_id,))
        _insert_anchors(conn, thread_id, body.anchors, keep_quotes_of={(a['kind'], a['itemId']) for a in thread['anchors']})
        return _thread(conn, thread_id)


@router.delete('/comment-threads/{thread_id}', status_code=204)
def delete_thread(thread_id: str, user=Depends(signed_in)):
    with closing(_connect()) as conn, conn:
        _author_or_admin(user, _thread(conn, thread_id)['createdBy']['id'])
        conn.execute('DELETE FROM comment_threads WHERE id = ?', (thread_id,))
