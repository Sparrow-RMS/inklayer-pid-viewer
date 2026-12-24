"""The push to Grasim: compares what Grasim should hold (mapping.py) with what was sent, and sends the difference.

start(study_id) after any change; it returns at once and the push runs in a thread as the person who made the change.
Only accepted nodes are sent. One already there stays without a decision. A node is deleted when it is rejected or merged
into another; when in doubt it stays and `held` says why.
grasim_studies: the Hazop a drawing is linked to, and how its last push went.
grasim_items: every row sent, under which Grasim parent, and the body last sent. grasim_id NULL: a create whose answer was lost."""
import hashlib
import json
import logging
import mimetypes
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date

from fastapi import Depends, HTTPException, Request

from .. import grasim, study_package, tenancy, worksheets
from ..auth import signed_in
from ..pipeline import edits, jobs
from . import accounts, mapping
from .assumptions import CHILDREN, CLOSED_REVISIONS, FIELDS, KEPT, PATCH_REQUIRED, REBUILDS, REFS
from .client import SIGN_IN, GrasimError

log = logging.getLogger(__name__)

KINDS = ('node', 'deviation', 'cause', 'recommendation')  # parents first
CHILD_OF = dict(zip(KINDS, KINDS[1:]))
NOT_SENT = 'Not sent yet.'
PID = 'pid'  # our id of the drawing's own PDF among the files

_SCHEMA = """
CREATE TABLE IF NOT EXISTS grasim_studies (
    study_id TEXT PRIMARY KEY, hazop_id INTEGER NOT NULL, hazop_name TEXT NOT NULL DEFAULT '', revision_id INTEGER NOT NULL,
    pushed_by TEXT, last_error TEXT, held TEXT NOT NULL DEFAULT '[]', synced_at TEXT);
CREATE TABLE IF NOT EXISTS grasim_items (
    study_id TEXT NOT NULL, kind TEXT NOT NULL, our_id TEXT NOT NULL, parent_id INTEGER NOT NULL DEFAULT 0,
    grasim_id INTEGER, payload TEXT NOT NULL, PRIMARY KEY (study_id, kind, our_id, parent_id));
"""


def _connect():
    path = worksheets.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


# --- when --------------------------------------------------------------------------------------

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='grasim')
_active = {}  # (tenant, study) -> who asked again while it runs, or None. shortcut: per process, like the run queue
_lock = threading.Lock()


def start(study_id):
    """Pushes this study soon, as the current person. Never fails the save it follows; does nothing for an unlinked drawing."""
    if not grasim.enabled():
        return
    try:
        key, user_id = (tenancy.current_tenant_id(), study_id), tenancy.current_user_id()
        if not user_id:
            return
        with _lock:  # the mark and the queue entry change together, so status() never sees the mark alone and calls it failed
            with closing(_connect()) as conn, conn:
                if conn.execute('UPDATE grasim_studies SET last_error = ?, pushed_by = ? WHERE study_id = ?', (NOT_SENT, user_id, study_id)).rowcount == 0:
                    return
            if key in _active:
                _active[key] = user_id
                return
            _active[key] = None
        _pool.submit(_run, key, user_id)
    except Exception:
        log.exception('grasim: could not start the push of %s', study_id)


def resume(tenant_id, user_id):
    """At sign-in: the pushes of this person that did not finish. Never fails the sign-in."""
    try:
        with tenancy.acting_for(tenant_id, user_id):
            with closing(_connect()) as conn:
                waiting = [r[0] for r in conn.execute('SELECT study_id FROM grasim_studies WHERE pushed_by = ? AND last_error IS NOT NULL', (user_id,))]
            for study_id in waiting:
                start(study_id)
    except Exception:
        log.exception('grasim: could not resume the pushes of %s', user_id)


def _run(key, user_id):
    while True:
        with tenancy.acting_for(key[0], user_id):
            try:
                push(key[1], user_id)
            except Exception:
                log.exception('grasim: push of %s failed', key[1])
        with _lock:
            user_id, _active[key] = _active[key], None
            if user_id is None:
                del _active[key]
                return


def push(study_id, user_id):
    """One push, with its outcome written on the study."""
    error, held = None, None
    with closing(_connect()) as conn, conn:  # a restart during this push leaves it listed as unfinished
        conn.execute('UPDATE grasim_studies SET last_error = ? WHERE study_id = ?', (NOT_SENT, study_id))
    try:
        with accounts.client_for(user_id) as client:
            held = sync(study_id, client)
    except GrasimError as err:
        error = str(err)
    except Exception:
        log.exception('grasim: push of %s failed', study_id)
        error = 'Something went wrong while sending to Grasim. Retry, or contact Sparrow support.'
    with closing(_connect()) as conn, conn:
        conn.execute('UPDATE grasim_studies SET last_error = ?, held = COALESCE(?, held), synced_at = CASE WHEN ? IS NULL THEN ? ELSE synced_at END '
                     'WHERE study_id = ?', (error, None if held is None else json.dumps(held), error, jobs.now_iso(), study_id))


def hazop_of(study_id):
    """The Hazop this drawing is linked to; None when it is not."""
    with closing(_connect()) as conn:
        row = conn.execute('SELECT hazop_id FROM grasim_studies WHERE study_id = ?', (study_id,)).fetchone()
    return row['hazop_id'] if row else None


# The drawing of a row, by the route segment before the row's id.
_STUDY_OF_ROW = {
    'proposals': 'SELECT study_id FROM hazop_proposals WHERE id = ?',
    'documents': 'SELECT study_id FROM study_documents WHERE id = ?',
    'comment-threads': 'SELECT study_id FROM comment_threads WHERE id = ?',
    'comments': 'SELECT t.study_id FROM comments c JOIN comment_threads t ON t.id = c.thread_id WHERE c.id = ?',
    'notes': 'SELECT d.study_id FROM hazop_notes n JOIN hazop_deviations d ON d.id = n.deviation_id WHERE n.id = ?',
}


def study_of(path):
    """The drawing a worksheet, comment, study-package or review route changes, from its path; None when there is none."""
    parts = path.split('/')  # /agent/hazop/<what>/<id>/... or /agent/jobs/<job>/...
    if parts[2:3] == ['jobs']:
        return parts[3] if len(parts) > 4 else None
    what, item_id = (parts[3], parts[4]) if len(parts) > 4 else ('', '')
    if what == 'studies':
        return jobs.package_study(item_id) if parts[5:] == ['documents'] else item_id  # where an upload is filed
    query = _STUDY_OF_ROW.get(what)
    with closing(worksheets._connect()) as conn:
        try:
            if what in worksheets.KINDS:
                query, item_id = 'SELECT study_id FROM hazop_deviations WHERE id = ?', worksheets._deviation_of(conn, what, item_id)
            row = conn.execute(query, (item_id,)).fetchone() if query else None
        except (HTTPException, sqlite3.OperationalError):  # no such row, or no document was ever attached
            return None
    return row['study_id'] if row else None


def after_write(request: Request, user=Depends(signed_in)):
    """Router dependency: a successful write on a drawing is followed by a push. The drawing is looked up first: a DELETE removes the row."""
    study_id = None
    if grasim.enabled() and request.method not in ('GET', 'HEAD'):
        with tenancy.acting_for(user['tenant_id'], user['id']):
            study_id = study_of(request.scope['path'])
    yield
    if study_id:
        with tenancy.acting_for(user['tenant_id'], user['id']):
            start(study_id)


def status(study_id):
    with _lock, closing(_connect()) as conn:
        row = conn.execute('SELECT * FROM grasim_studies WHERE study_id = ?', (study_id,)).fetchone()
        running = (tenancy.current_tenant_id(), study_id) in _active
    if row is None:
        return {'linked': False, 'state': 'unlinked', 'hazop': None, 'error': None, 'signInNeeded': False, 'held': [], 'syncedAt': None}
    # waiting: linked, but no push has had a result to send (the run that linked it has not ended, or failed)
    state = 'syncing' if running else 'failed' if row['last_error'] else 'synced' if row['synced_at'] and jobs.has_artifact(study_id, 'step3') else 'waiting'
    return {'linked': True, 'state': state,
            'hazop': {'id': row['hazop_id'], 'name': row['hazop_name'], 'revisionId': row['revision_id']},
            'error': None if running else row['last_error'], 'signInNeeded': not running and row['last_error'] == SIGN_IN,
            'held': json.loads(row['held']), 'syncedAt': row['synced_at']}


# --- what --------------------------------------------------------------------------------------

def _nodes(study_id):
    """(the nodes as the viewer shows them, whether that is all of them: every page has a result and every node its identity)."""
    pages = edits.current_document(study_id)['pages']
    failed = [p for p in pages if not p.get('nodes') and (p.get('skipped') or any((p.get('diagnostics') or {}).get(k) for k in ('skipped', 'modelError')))]
    nodes = [n for p in pages for n in p.get('nodes') or []]
    return nodes, not failed and all(n.get('nodeUuid') for n in nodes)


def _flat(row):
    """A Grasim row with its referenced objects as the ids we send."""
    return {**row, **{key: (row[name] or {}).get('id') for key, name in REFS.items() if name in row}}


def _same(key, a, b):
    """Whether two values of a field say the same: blank is none, and only the day of a target date counts."""
    a, b = (v.replace('\r\n', '\n').strip() if isinstance(v, str) else v for v in (a, b))
    if key == 'targetDate':
        a, b = (v[:10] if v else v for v in (a, b))
    return (a or None) == (b or None)


def _changed_there(key, payload, now):
    """Whether Grasim's value is neither what we sent, nor what Grasim set itself, nor what was already carried over."""
    ours = {**payload.get('_grasim', {}), **payload}
    return not any(_same(key, seen.get(key), now.get(key)) for seen in (ours, payload.get('_carried')) if seen is not None)


def _under(live, kind, gid):
    """The Grasim row and every row under it."""
    yield live[kind][gid]
    if child := CHILD_OF.get(kind):
        for below in [g for g, r in live[child].items() if r['_parent'] == gid]:
            yield from _under(live, child, below)


def _someones(live, item):
    """Whether deleting our row would lose something done to it in Grasim."""
    now = live[item['kind']].get(item['grasim_id'])
    return now is not None and (any(now.get(k) for k in KEPT) or any(_changed_there(k, item['payload'], now) for k in FIELDS[item['kind']]))


def _carry(live, row, old):
    """The body for a row that moved to another parent. What someone set on its old copy goes along, by the same rule as an update."""
    if any(r.get(k) for r in _under(live, row.kind, old['grasim_id']) for k in KEPT):
        raise GrasimError('Grasim holds something on it that a copy would lose (a CAPA, an updated risk, a reference), so it was not moved', 409)
    now, sent, body = live[row.kind][old['grasim_id']], old['payload'], dict(row.body)
    for k in FIELDS[row.kind]:
        if _changed_there(k, sent, now) and (k in row.soft or k not in body or _same(k, body[k], sent.get(k))):
            body[k] = now.get(k)
    return body


def _index(detail_nodes):
    """{kind: {grasim id: its fields}} of the whole worksheet, each with _parent."""
    live, level = {k: {} for k in KINDS}, [(0, n) for n in detail_nodes or []]
    for kind in KINDS:
        live[kind] = {row['id']: {**_flat(row), '_parent': parent} for parent, row in level}
        level = [(row['id'], child) for _, row in level for child in row.get(CHILDREN.get(kind)) or []]
    return live


class _Items:
    """grasim_items of one study, saved after every successful call so a retry continues where it stopped."""
    def __init__(self, conn, study_id):
        self.conn, self.study_id = conn, study_id
        self.all = {(r['kind'], r['our_id'], r['parent_id']): {**dict(r), 'payload': json.loads(r['payload'])}
                    for r in conn.execute('SELECT * FROM grasim_items WHERE study_id = ?', (study_id,))}

    def save(self, kind, our_id, parent, grasim_id, payload):
        with self.conn:
            self.conn.execute('INSERT OR REPLACE INTO grasim_items VALUES (?,?,?,?,?,?)', (self.study_id, kind, our_id, parent, grasim_id, json.dumps(payload)))
        item = self.all[kind, our_id, parent] = {'kind': kind, 'our_id': our_id, 'parent_id': parent, 'grasim_id': grasim_id, 'payload': payload}
        return item

    def drop(self, item):
        key = item['kind'], item['our_id'], item['parent_id']
        with self.conn:
            self.conn.execute('DELETE FROM grasim_items WHERE study_id = ? AND kind = ? AND our_id = ? AND parent_id = ?', (self.study_id, *key))
        self.all.pop(key, None)

    def ids(self, kind):
        return {i['grasim_id'] for i in self.all.values() if i['kind'] == kind and i['grasim_id']}

    def tree(self, item):
        """The item and everything we sent under it."""
        yield item
        for c in list(self.all.values()):
            if item['grasim_id'] and c['kind'] == CHILD_OF.get(item['kind']) and c['parent_id'] == item['grasim_id']:
                yield from self.tree(c)


def _learn(items, live, item):
    """Grasim wrote this deviation's text again: records what it says now, so it does not pass for someone's edit."""
    payload = {k: v for k, v in item['payload'].items() if k not in ('_rebuilt', 'deviation')}
    if now := live['deviation'].get(item['grasim_id']):
        payload['_grasim'] = {**payload.get('_grasim', {}), 'deviation': now.get('deviation')}
    items.save(item['kind'], item['our_id'], item['parent_id'], item['grasim_id'], payload)


def _lost(live, items, kind, parent, payload):
    """The row a create made although its answer never came: new under that parent since then, with all we sent, not ours yet."""
    for gid, row in live[kind].items():
        if (row['_parent'] == parent and gid not in payload['before'] and gid not in items.ids(kind)
                and all(_same(k, row.get(k), v) for k, v in payload['body'].items() if v is not None and k in FIELDS[kind])):
            return row
    return None


def _adopt(items, key, gid, payload):
    """Records a row found by _lost. Its contents are all that say it is ours, so it is never deleted (_delete_gone)."""
    return items.save(*key, gid, {**{k: v for k, v in payload['ours'].items() if k != 'deviation'}, '_matched': True})


def _put(client, ref, items, live, row, parent):
    """Creates or updates one row; returns its Grasim id."""
    key = row.kind, row.our_id, parent
    item, body = items.all.get(key), row.body
    if item is None or not item['grasim_id']:
        # A row that moved here: its copy under the old parent, which is deleted later.
        old = next((i for (kind, our_id, under), i in items.all.items()
                    if (kind, our_id) == key[:2] and under != parent and i['grasim_id'] in live[kind]), None)
        carried = _carry(live, row, old) if old else body
        create = {k: v for k, v in carried.items() if v is not None and k != 'deviation'}
        made = _lost(live, items, row.kind, parent, item['payload']) if item else None
        if made:
            took = item['payload']['body'] == create
            item = _adopt(items, key, made['id'], item['payload'])
        else:
            took = True
            before = [gid for gid, r in live[row.kind].items() if r['_parent'] == parent]
            item = items.save(*key, None, {'before': before, 'body': create, 'ours': body})
            try:
                made = client.create(ref, row.kind, parent, create)
            except GrasimError as err:
                if err.not_made:
                    items.drop(item)
                raise
            made = _flat(made)
            filled = {k: made[k] for k in FIELDS[row.kind] if k not in create and made.get(k) is not None}
            item = items.save(*key, made['id'], {**body, '_grasim': filled, **({'deviation': made.get('deviation')} if 'deviation' in body else {})})
            live[row.kind][made['id']] = {**made, '_parent': parent}
        if row.kind == 'deviation' and carried.get('deviation'):  # Grasim writes its own on create; ours, or the carried one, follows
            client.update(ref, row.kind, parent, made['id'], {'deviation': carried['deviation']})
            item = items.save(*key, made['id'], {**item['payload'], **({'deviation': body['deviation']} if 'deviation' in body else {})})
        if old and took:  # the old copy now holds nothing the new one lacks, so it may be deleted
            now = live[row.kind][old['grasim_id']]
            items.save(old['kind'], old['our_id'], old['parent_id'], old['grasim_id'], {**old['payload'], '_carried': {k: now.get(k) for k in FIELDS[row.kind]}})
    gid, sent = item['grasim_id'], item['payload']
    changed = {k: v for k, v in body.items() if k not in sent or sent[k] != v}
    cleared = row.kind == 'deviation' and 'deviation' in sent and 'deviation' not in body
    if not changed and not cleared:
        return gid
    now = live[row.kind].get(gid)
    if now is None:
        raise GrasimError('it was deleted in Grasim', 404)
    update = {k: v for k, v in changed.items() if k not in row.soft or _same(k, now.get(k), sent.get(k))}
    # With no text of ours, Grasim's is out of date after these changes: a PATCH without one makes Grasim write it again.
    rebuild = row.kind == 'deviation' and 'deviation' not in body and bool(cleared or update.keys() & REBUILDS)
    if rebuild:
        if _changed_there('deviation', sent, now):
            raise GrasimError('its text was changed in Grasim, so this change was not sent', 409)
        if not update.keys() & REBUILDS:
            raise GrasimError('its text was cleared here, but Grasim writes its own only when the parameter, guide word or reason changes', 409)
    if update:
        required = () if rebuild else PATCH_REQUIRED[row.kind]
        update |= {k: now.get(k) or body.get(k) for k in required if k not in update}
        if rebuild:
            items.save(row.kind, row.our_id, parent, gid, {**sent, '_rebuilt': True})  # in case the answer is lost
        try:
            client.update(ref, row.kind, parent, gid, update)
        except GrasimError as err:
            if rebuild and err.not_made:
                items.save(row.kind, row.our_id, parent, gid, sent)
            raise
    item = items.save(row.kind, row.our_id, parent, gid, {**sent, **body, **({'_rebuilt': True} if rebuild else {})})
    if rebuild:
        detail = _revision(client, {'hazop_id': ref[0], 'revision_id': ref[1]})
        _learn(items, _index(detail.get('hazopNodes')), item)
    return gid


def _foreign(live, items, item):
    """Whether someone added rows under this one in Grasim: deleting it would delete theirs."""
    ids, kind = {item['grasim_id']}, item['kind']
    while kind := CHILD_OF.get(kind):
        ids = {gid for gid, r in live[kind].items() if r['_parent'] in ids}
        if ids - items.ids(kind):
            return True
    return False


def _revision(client, study):
    """The linked working revision as it stands now; GrasimError when nothing may be written to it."""
    detail = client.detail(study['hazop_id'])['currentRevisionDetail']
    if not detail:
        raise GrasimError('The Hazop has no working revision, so nothing was sent.')
    if detail['id'] != study['revision_id']:
        raise GrasimError(f"The Hazop moved to another revision ({detail.get('name')}) after it was linked, so nothing more was sent.")
    if detail.get('status') in CLOSED_REVISIONS:
        raise GrasimError(f"The Hazop's revision is {detail['status']}, so nothing more was sent.")
    return detail


def sync(study_id, client):
    """Brings the linked Hazop in line with our study. Returns the held rows [{kind, id, label, reason}].
    Raises GrasimError when it has to stop; everything sent so far is recorded."""
    with closing(_connect()) as conn:
        study = conn.execute('SELECT * FROM grasim_studies WHERE study_id = ?', (study_id,)).fetchone()
        try:
            nodes, complete = _nodes(study_id)
        except FileNotFoundError:  # linked before its first run: nothing to send, and nothing to delete
            return []
        tree = worksheets.get_worksheet(study_id)
        statuses = worksheets.node_statuses(study_id)
        rejected = {node_uuid for node_uuid, decided in statuses.items() if decided == 'rejected'}
        # node -> the node it was merged into; of rejected nodes too, whose members go with them
        merged = _merged_into(nodes, edits.current_document(study_id).get('edits') or [])
        nodes = [n for n in nodes if n.get('nodeUuid') not in rejected]
        tree = [d for d in tree if d['nodeUuid'] not in rejected]
        ref, live, items = (study['hazop_id'], study['revision_id']), _index(_revision(client, study).get('hazopNodes')), _Items(conn, study_id)
        for item in [i for i in items.all.values() if i['payload'].get('_rebuilt')]:  # an earlier push could not read it back
            _learn(items, live, item)
        sent = {(kind, our_id): i['payload'] for (kind, our_id, _), i in items.all.items() if i['grasim_id']}
        known = mapping.catalogue(client.parameters()) if tree else {}
        rows = mapping.rows(nodes, tree, known, sent, date.today())
        held, used, waiting, failed = [], set(), set(), set()
        view = edits.view_base(study_id)  # the breakdown the viewer shows: its full one or the reduced one

        def hold(kind, our_id, label, reason):
            held.append({'kind': kind, 'id': our_id, 'label': label, 'reason': reason})

        # Our id -> Grasim id of every possible parent. Nodes sent earlier count even when they left the breakdown.
        at = {('node', i['our_id']): i['grasim_id'] for i in items.all.values() if i['kind'] == 'node' and i['grasim_id']}
        # No decision and never sent, so not sent. Its rows stay in `rows` and only wait: a row missing there is deleted.
        undecided = {('node', node_uuid) for n in nodes if (node_uuid := n.get('nodeUuid'))
                     and statuses.get(node_uuid) != 'accepted' and ('node', node_uuid) not in at}
        for row in rows:
            above = None if row.kind == 'node' else (KINDS[KINDS.index(row.kind) - 1], row.parent)
            if undecided & {(row.kind, row.our_id), above}:
                undecided.add((row.kind, row.our_id))
                waiting.add((row.kind, row.our_id))
                if (row.kind, row.our_id) in sent:  # it moved here from a node that is in Grasim
                    hold(row.kind, row.our_id, row.label, 'its node is not accepted, so it stays where it was in Grasim')
                continue
            parent = 0 if above is None else at.get(above)
            old = items.all.get((row.kind, row.our_id, parent))
            gid = old['grasim_id'] if old else None
            if row.held:
                hold(row.kind, row.our_id, row.label, row.held)
                failed.add((row.kind, row.our_id))
            elif parent is not None:
                try:
                    gid = _put(client, ref, items, live, row, parent)
                except GrasimError as err:
                    if not err.refused:
                        raise
                    hold(row.kind, row.our_id, row.label, str(err))
                    failed.add((row.kind, row.our_id))
            if row.note and gid and not row.held:
                hold(row.kind, row.our_id, row.label, row.note)
            if gid:
                at[row.kind, row.our_id] = gid
                used.add((row.kind, row.our_id, parent))
                if row.kind == 'node' and (item := items.all.get((row.kind, row.our_id, parent))) and item['payload'].get('_view') != view:
                    items.save(row.kind, row.our_id, parent, gid, {**item['payload'], '_view': view})
            else:
                waiting.add((row.kind, row.our_id))
        if any(i['kind'] in KINDS and key not in used for key, i in items.all.items()):
            live = _index(_revision(client, study).get('hazopNodes'))  # again: rows may have been added or changed during the push
        _delete_gone(client, ref, items, live, used, waiting, failed, complete, view, hold, statuses, merged, bool(undecided))
        _put_files(client, study['hazop_id'], study_id, items, hold)  # last: a file that fails must not stop the rows
        return held


def forget_refused_files(conn, study_id):
    """So that the next push uploads them again."""
    conn.execute("DELETE FROM grasim_items WHERE study_id = ? AND kind = 'file' AND grasim_id IS NULL", (study_id,))


def _files(study_id):
    """{our id: (path, file name, category)}: the P&ID and the study package's documents."""
    name = jobs.read_manifest(study_id).get('fileName') or 'pid.pdf'
    out = {PID: (jobs.source_path(study_id), name, 'PidDrawing')}
    with closing(study_package._connect()) as conn:
        for d in conn.execute('SELECT id, study_id, file_name FROM study_documents WHERE study_id = ? ORDER BY uploaded_at', (study_id,)):
            out[d['id']] = (study_package._documents_dir(study_id) / d['id'] / d['file_name'], d['file_name'], 'ReferenceDocument')
    return out


def _put_files(client, hazop_id, study_id, items, hold):
    # shortcut: an upload whose answer is lost is attached again on Retry; match detail's hazopAttachments if that happens in practice
    ours = _files(study_id)
    for our_id, (path, name, category) in ours.items():
        item = items.all.get(('file', our_id, 0))
        if (item and item['grasim_id']) or not path.exists():
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if item and item['payload']['refused'] == digest:  # these contents were refused: only Retry asks again
            hold('file', our_id, name, item['payload']['reason'])
            continue
        try:
            made = client.attach(hazop_id, name, data, mimetypes.guess_type(name)[0] or 'application/octet-stream', category)
            items.save('file', our_id, 0, made['id'], {'description': name})
        except GrasimError as err:
            if not err.refused:
                raise
            items.save('file', our_id, 0, None, {'description': name, 'refused': digest, 'reason': str(err)})
            hold('file', our_id, name, str(err))
    for item in [i for i in items.all.values() if i['kind'] == 'file' and i['our_id'] not in ours]:
        if not item['grasim_id']:  # refused, never attached
            items.drop(item)
            continue
        try:
            client.detach(hazop_id, item['grasim_id'])
        except GrasimError as err:
            if err.status != 404:
                if not err.refused:
                    raise
                hold('file', item['our_id'], item['payload']['description'], str(err))
                continue
        items.drop(item)


def _delete(client, ref, items, item, below, label, hold):
    try:
        client.delete(ref, item['kind'], item['parent_id'], item['grasim_id'])
    except GrasimError as err:
        if err.status != 404:  # 404: already gone
            if not err.refused:
                raise
            hold(item['kind'], item['our_id'], label, str(err))
            return
    for i in below:
        items.drop(i)


def _merged_into(nodes, applied):
    """member uuid -> the uuid it ended up in. mergedFrom names only direct members, so a merge of a merge is followed through the edits."""
    into = {m.get('nodeUuid'): n.get('nodeUuid') for n in nodes for m in n.get('mergedFrom') or []}
    for edit in applied:
        if edit['type'] == 'merge':
            for member in (edit.get('nodeUuids') or [])[1:]:
                into[member] = edit['nodeUuids'][0]
    for member in into:
        seen = {member}
        while into.get(into[member], into[member]) != into[member] and into[member] not in seen:
            seen.add(into[member])
            into[member] = into[into[member]]
    return into


def _delete_gone(client, ref, items, live, used, waiting, failed, complete, view, hold, statuses, merged, new_nodes):
    stuck, kept = waiting | failed, set()  # (kind, our_id) not updated, and those left alone under one of them
    for item in sorted((i for i in items.all.values() if i['kind'] in KINDS), key=lambda i: KINDS.index(i['kind'])):  # parents first: their rows go with them
        key = item['kind'], item['our_id'], item['parent_id']
        if key in used or key not in items.all:
            continue
        if not item['grasim_id']:
            made = _lost(live, items, item['kind'], item['parent_id'], item['payload'])
            if not made:
                items.drop(item)
                continue
            item = _adopt(items, key, made['id'], item['payload'])
        below = list(items.tree(item))
        label = item['payload'].get('description') or ''
        if item['kind'] == 'node' and statuses.get(item['our_id']) == 'rejected':
            # A person said no: it goes with everything under it, what was typed in Grasim too. Kept or gone, never row by row.
            kept.add(key[:2])
            gid = item['grasim_id']
            if worksheets.node_statuses(items.study_id).get(item['our_id']) != 'rejected':
                continue  # taken back during this push
            if any((i['kind'], i['our_id']) in waiting for i in below):
                hold(item['kind'], item['our_id'], label, 'rows that moved to another node are still under it, as they could not be sent there, so it was not deleted in Grasim')
            elif item['payload'].get('_matched'):
                hold(item['kind'], item['our_id'], label, 'it was matched to a Grasim row only by its contents, after the answer to its create was lost, so it was not deleted there')
            elif gid in live['node'] and any(row.get(k) for row in _under(live, 'node', gid) for k in KEPT):
                hold(item['kind'], item['our_id'], label, 'something there depends on it (a CAPA, a reference), so it was not deleted in Grasim')
            else:
                _delete(client, ref, items, item, below, label, hold)
            continue
        if item['kind'] == 'node' and ('node', merged.get(item['our_id'])) in stuck:
            hold(item['kind'], item['our_id'], label, 'the node it was merged into was not sent or updated (not accepted, or refused), so it was not deleted in Grasim')
            continue
        if any((i['kind'], i['our_id']) in waiting for i in below):
            continue  # the row could not be put in its new place yet, so its old copy stays
        above = None
        if item['kind'] != 'node':
            kind = KINDS[KINDS.index(item['kind']) - 1]
            above = next(((kind, o) for (k, o, _), i in items.all.items() if k == kind and i['grasim_id'] == item['parent_id']), None)
        if above in stuck or above in kept:
            kept.add(key[:2])
            if above in stuck:
                hold(item['kind'], item['our_id'], label, 'the row above it could not be updated, so it was not deleted in Grasim')
            continue
        if any((i['kind'], i['our_id'], i['parent_id']) in used for i in below):
            hold(item['kind'], item['our_id'], label, 'it is no longer in the breakdown but still has worksheet rows here, so it was not deleted in Grasim')
            continue
        if item['kind'] == 'node' and item['payload'].get('_view', view) != view:
            hold(item['kind'], item['our_id'], label, 'it belongs to the other breakdown view (full or reduced), so it was not deleted in Grasim')
            continue
        if item['kind'] == 'node' and not complete:
            hold(item['kind'], item['our_id'], label, 'the last run did not give every node (a failed page, or a node without identity), so it was not deleted in Grasim')
            continue
        if item['kind'] == 'node' and item['our_id'] not in merged:  # gone by no merge: a new run may have renamed it
            if statuses.get(item['our_id']) == 'accepted' and item['grasim_id'] in live['node']:
                hold(item['kind'], item['our_id'], label, 'it was accepted but is no longer in the breakdown, so it was not deleted in Grasim: remove it there if it is not wanted')
                continue
            if new_nodes:
                hold(item['kind'], item['our_id'], label, 'it is no longer in the breakdown and there are nodes not accepted yet, so it was not deleted in Grasim')
                continue
        if any(i['payload'].get('_matched') for i in below):
            hold(item['kind'], item['our_id'], label, 'it was matched to a Grasim row only by its contents, after the answer to its create was lost, so it was not deleted there')
            continue
        if _foreign(live, items, item):
            hold(item['kind'], item['our_id'], label, 'someone added rows under it in Grasim, so it was not deleted there')
            continue
        if any(_someones(live, i) for i in below):
            hold(item['kind'], item['our_id'], label, 'someone changed it in Grasim, or something there depends on it (a CAPA, a reference), so it was not deleted there')
            continue
        if item['kind'] == 'node' and item['our_id'] in merged and statuses.get(merged[item['our_id']]) != 'rejected':
            # It was in Grasim, so undoing the merge must send it again. IGNORE: a decision a person made stays.
            with closing(worksheets._connect()) as conn, conn:
                conn.execute("INSERT OR IGNORE INTO node_statuses VALUES (?,?,'accepted')", (items.study_id, item['our_id']))
        _delete(client, ref, items, item, below, label, hold)
