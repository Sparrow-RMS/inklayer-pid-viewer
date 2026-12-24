"""HAZOP worksheets, in the hierarchy HAZOP teams record them:

    node -> deviation (parameter, guide word, text)
         -> cause
         -> consequence (severity, likelihood: the risk is rated per consequence)
         -> safeguards, recommendations (each consequence has its own lists)

Numbered 1 / 1.1 / 1.1.1 / 1.1.1.1 by position, as worksheets are read.

    GET    /agent/hazop/studies/{study}/worksheet[?nodeId=]       the tree (one node or the whole drawing)
    GET    /agent/hazop/studies/{study}/worksheet.xlsx[?nodeId=&template=]   XLSX, one sheet per node, styled by a template
    GET    /agent/hazop/xlsx-templates                            template names
    GET    /agent/hazop/studies/{study}/summary[?needsReview=true] deviation counts per node (only flagged ones)
    POST   /agent/hazop/studies/{study}/nodes/{nodeId}/needs-review/clear   "mark node reviewed" (rows flagged up to seenAt)
    GET    /agent/hazop/studies/{study}/proposals                 cards Generate proposed (harness jobs, node already has rows)
    POST   /agent/hazop/proposals/{id}/accept|reject|undo         decide a card
    DELETE /agent/hazop/notes/{id}                                dismiss a note (an edit of its row)
    PUT    /agent/hazop/studies/{study}/nodes/{nodeUuid}/status   {status: accepted|rejected|pending}: the decision on a node
    GET    /agent/hazop/studies/{study}/node-statuses             {nodeUuid: accepted|rejected}
    POST   /agent/hazop/studies/{study}/deviations                add a deviation
    POST   /agent/hazop/studies/{study}/deviations/bulk           add deviations with their whole subtree
    POST   /agent/hazop/studies/{study}/nodes/{nodeId}/generate   draft a node's worksheet with the model (step 4);
                                                                  repeats of existing rows are skipped (all rows go to one model check); new rows and
                                                                  causes are added, or on a harness job whose node has rows proposed as cards
    POST   /agent/hazop/deviations/{id}/causes                    add a cause
    POST   /agent/hazop/causes/{id}/consequences                  add a consequence
    POST   /agent/hazop/consequences/{id}/safeguards              add a safeguard
    POST   /agent/hazop/consequences/{id}/recommendations         add a recommendation
    PATCH  /agent/hazop/{deviations|causes|consequences|safeguards|recommendations}/{id}
    DELETE /agent/hazop/{deviations|causes|consequences|safeguards|recommendations}/{id}   (and everything under it)

A study is one drawing, keyed by the pipeline's job id. Worksheets saved in
the earlier flat format (one row per cause) are migrated on first use and the
old table is kept as hazop_rows_legacy.
"""
import asyncio
import io
import json
import re
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import AfterValidator, BaseModel, Field

from . import locks, tenancy, usage
from .auth import require, signed_in
from .pipeline import edits, jobs
from .streaming import STREAM_HEADERS, json_when_done
from .worksheet_xlsx import DEFAULT as DEFAULT_TEMPLATE
from .worksheet_xlsx import build_xlsx, list_templates

RecommendationStatus = Literal['open', 'in progress', 'closed']

# Comment authors are user ids from the accounts database (auth.py), so these columns
# have no foreign key: a removed user's comments keep the id and show as "Removed user".
_COMMENT_COLUMNS = {
    'comment_threads': """
    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'comment',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')), resolved_by TEXT, resolved_at TEXT,
    created_by TEXT, created_at TEXT NOT NULL""",
    'comments': """
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES comment_threads(id) ON DELETE CASCADE,
    author_id TEXT, body TEXT NOT NULL, created_at TEXT NOT NULL, edited_at TEXT""",
}

_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS hazop_deviations (
    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, node_id TEXT NOT NULL, node_label TEXT NOT NULL DEFAULT '',
    parameter TEXT NOT NULL DEFAULT '', guideword TEXT NOT NULL DEFAULT '', deviation TEXT NOT NULL DEFAULT '',
    position REAL NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS hazop_deviations_node ON hazop_deviations (study_id, node_id);
CREATE TABLE IF NOT EXISTS hazop_causes (
    id TEXT PRIMARY KEY, deviation_id TEXT NOT NULL REFERENCES hazop_deviations(id) ON DELETE CASCADE,
    text TEXT NOT NULL DEFAULT '', position REAL NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hazop_consequences (
    id TEXT PRIMARY KEY, cause_id TEXT NOT NULL REFERENCES hazop_causes(id) ON DELETE CASCADE,
    text TEXT NOT NULL DEFAULT '', severity INTEGER, likelihood INTEGER,
    position REAL NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hazop_safeguards (
    id TEXT PRIMARY KEY, consequence_id TEXT NOT NULL REFERENCES hazop_consequences(id) ON DELETE CASCADE,
    text TEXT NOT NULL DEFAULT '', position REAL NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hazop_recommendations (
    id TEXT PRIMARY KEY, consequence_id TEXT NOT NULL REFERENCES hazop_consequences(id) ON DELETE CASCADE,
    text TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open',
    position REAL NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
-- Q4. What a person deleted (deviations and causes, by owner and normalized text), so Generate does not propose it again.
CREATE TABLE IF NOT EXISTS hazop_deleted (
    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, owner TEXT NOT NULL, kind TEXT NOT NULL, dev_key TEXT NOT NULL,
    cause_key TEXT, text TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
-- B2. Which person attached which legacy row (no node identity) to which node, and when.
CREATE TABLE IF NOT EXISTS hazop_owner_bindings (
    deviation_id TEXT NOT NULL, node_uuid TEXT NOT NULL, node_id TEXT NOT NULL, bound_by TEXT NOT NULL, bound_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS hazop_deleted_owner ON hazop_deleted (study_id, owner, dev_key);
-- Q4. Cards proposed by Generate (harness jobs, node already has rows); change_type is add_deviation or add_cause.
CREATE TABLE IF NOT EXISTS hazop_proposals (
    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, node_id TEXT NOT NULL, node_uuid TEXT, run_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', stale_reason TEXT NOT NULL DEFAULT '', unchecked INTEGER NOT NULL DEFAULT 0,
    decided_by TEXT, decided_at TEXT, created_at TEXT NOT NULL, applied_ids TEXT NOT NULL DEFAULT '[]',
    deleted_nearby TEXT NOT NULL DEFAULT '[]', change_type TEXT NOT NULL, target TEXT, value TEXT NOT NULL, key TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS hazop_proposals_node ON hazop_proposals (study_id, node_uuid, node_id);
-- Q4. "Information needed" / "Action to verify" items from a draft, on the deviation (cause_id NULL) or cause they refer to.
CREATE TABLE IF NOT EXISTS hazop_notes (
    id TEXT PRIMARY KEY, deviation_id TEXT NOT NULL REFERENCES hazop_deviations(id) ON DELETE CASCADE,
    cause_id TEXT REFERENCES hazop_causes(id) ON DELETE CASCADE, kind TEXT NOT NULL, item TEXT NOT NULL DEFAULT '',
    blocks TEXT NOT NULL DEFAULT '', decides TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
-- A person's decision on a node (pending: no row). Only accepted nodes are sent to Grasim.
CREATE TABLE IF NOT EXISTS node_statuses (study_id TEXT NOT NULL, node_uuid TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY (study_id, node_uuid));
CREATE TABLE IF NOT EXISTS comment_threads ({threads});
CREATE INDEX IF NOT EXISTS comment_threads_study ON comment_threads (study_id);
CREATE TABLE IF NOT EXISTS comments ({comments});
CREATE TABLE IF NOT EXISTS comment_anchors (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES comment_threads(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, item_id TEXT NOT NULL, field TEXT, quote TEXT, quote_start INTEGER, quote_end INTEGER);
CREATE INDEX IF NOT EXISTS comment_anchors_item ON comment_anchors (kind, item_id);
CREATE INDEX IF NOT EXISTS comment_anchors_thread ON comment_anchors (thread_id);
CREATE INDEX IF NOT EXISTS comments_thread ON comments (thread_id);
""".format(threads=_COMMENT_COLUMNS['comment_threads'], comments=_COMMENT_COLUMNS['comments'])

# Columns added after the first release, per table. One migration adds whatever is missing (see _connect).
# origin: model / person / NULL (legacy, unknown). edited: a person changed the row or something under it.
_COLUMNS = {table: {'origin': 'TEXT', 'edited': 'INTEGER NOT NULL DEFAULT 0'}
            for table in ('hazop_deviations', 'hazop_causes', 'hazop_consequences', 'hazop_safeguards', 'hazop_recommendations')}
_COLUMNS['hazop_recommendations'].update(target_date='TEXT', responsible_user_id='INTEGER', residual_severity='INTEGER', residual_probability='INTEGER')
_COLUMNS['hazop_deviations'].update(needs_review='TEXT', needs_review_at='TEXT', node_uuid='TEXT')

# kind -> (table, parent column, parent kind, editable fields)
KINDS = {
    'deviations': ('hazop_deviations', None, None, ('parameter', 'guideword', 'deviation', 'node_label')),
    'causes': ('hazop_causes', 'deviation_id', 'deviations', ('text',)),
    'consequences': ('hazop_consequences', 'cause_id', 'causes', ('text', 'severity', 'likelihood')),
    'safeguards': ('hazop_safeguards', 'consequence_id', 'consequences', ('text',)),
    'recommendations': ('hazop_recommendations', 'consequence_id', 'consequences', ('text', 'owner', 'status', 'target_date', 'responsible_user_id', 'residual_severity', 'residual_probability')),
}

# The standard parameters, for deriving one from free text (migration, suggestions).
PARAMETER_WORDS = (
    ('Pressure', ('pressure', 'vacuum')), ('Temperature', ('temperature', 'temp')),
    ('Level', ('level', 'inventory', 'overflow', 'overfill', 'empty')), ('Mixing', ('agitation', 'mixing')),
    ('Composition', ('composition', 'material', 'concentration', 'contamina', 'solids', 'component', 'inhibitor', 'batch', 'foreign')),
    ('Flow', ('flow', 'route', 'routing', 'backflow', 'transfer', 'delivery', 'unloading')), ('Phase', ('phase',)),
    ('Reaction', ('reaction',)),
)


def parameter_of(text):
    t = (text or '').lower()
    for name, words in PARAMETER_WORDS:
        if any(w in t for w in words):
            return name
    return 'Other'


def db_path():
    """The current organisation's worksheet database (jobs.jobs_root())."""
    return jobs.jobs_root() / 'hazop.sqlite3'


def db_path_for(tenant_id):
    """One organisation's worksheet database, for work that names it (tests, maintenance)."""
    return jobs.tenant_root(tenant_id) / 'hazop.sqlite3'


def _connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        _drop_user_foreign_keys(conn)  # outside a transaction; leaves foreign keys ON
        if _worksheet_migration_pending(conn):
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                missing_node_uuid = 'node_uuid' not in _table_columns(conn, 'hazop_deviations')
                migrated_flat = _migrate_flat_rows(conn)  # before the ALTERs: it inserts into the child tables without column names
                for table, columns in _COLUMNS.items():
                    have = _table_columns(conn, table)
                    for column, ddl in columns.items():
                        if column not in have:
                            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')
                            if column == 'edited':  # once: an earlier updated_at is the best sign of a person's edit
                                conn.execute(f'UPDATE {table} SET edited = 1 WHERE updated_at != created_at')
                conn.execute('CREATE INDEX IF NOT EXISTS hazop_deviations_node_uuid ON hazop_deviations (study_id, node_uuid)')
                if missing_node_uuid or migrated_flat:
                    _backfill_node_uuids(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _has_flat_rows(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hazop_rows'").fetchone() is not None


def _table_columns(conn, table):
    return {r['name'] for r in conn.execute(f'PRAGMA table_info({table})')}


def _worksheet_migration_pending(conn):
    return any(not set(columns) <= _table_columns(conn, table) for table, columns in _COLUMNS.items()) or _has_flat_rows(conn)


def _drop_user_foreign_keys(conn):
    """One-time rebuild of the comment tables made when users lived in this database:
    their author columns referenced users(id), and users now live in the accounts
    database (auth.py). Rows, ids and order are kept. The old users table is left
    alone, as a backup of the accounts moved out of it."""
    def stale():
        return [t for t in _COMMENT_COLUMNS
                if any(fk['table'] == 'users' for fk in conn.execute(f'PRAGMA foreign_key_list({t})'))]
    if not stale():
        return
    conn.execute('PRAGMA foreign_keys = OFF')  # only takes effect outside a transaction
    conn.execute('BEGIN IMMEDIATE')
    try:
        for table in stale():  # checked again under the lock: another connection may have just done it
            columns = [c['name'] for c in conn.execute(f'PRAGMA table_info({table})')]
            conn.execute(f'CREATE TABLE {table}_rebuilt ({_COMMENT_COLUMNS[table]})')
            conn.execute(f"INSERT INTO {table}_rebuilt ({','.join(columns)}) SELECT {','.join(columns)} FROM {table} ORDER BY rowid")
            conn.execute(f'DROP TABLE {table}')
            conn.execute(f'ALTER TABLE {table}_rebuilt RENAME TO {table}')
        conn.execute('CREATE INDEX IF NOT EXISTS comment_threads_study ON comment_threads (study_id)')
        conn.execute('CREATE INDEX IF NOT EXISTS comments_thread ON comments (thread_id)')
        if conn.execute('PRAGMA foreign_key_check').fetchall():
            raise RuntimeError('rebuilding the comment tables broke a foreign key; nothing was changed')
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.execute('PRAGMA foreign_keys = ON')


def _migrate_flat_rows(conn):
    """One-time move of the earlier flat worksheet (one row = guide word +
    parameter text + cause + consequence + safeguards + rating + one
    recommendation) into the hierarchy. The old table is kept, renamed."""
    if not _has_flat_rows(conn):
        return False
    for k, r in enumerate(conn.execute('SELECT * FROM hazop_rows ORDER BY created_at, rowid').fetchall()):
        stamp = r['created_at']
        dev_id, cause_id = uuid.uuid4().hex, uuid.uuid4().hex
        detail = r['parameter'].strip()
        conn.execute('INSERT INTO hazop_deviations (id, study_id, node_id, node_label, parameter, guideword, deviation, position, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                     (dev_id, r['study_id'], r['node_id'], r['node_label'], parameter_of(detail), r['guideword'],
                      f"{r['guideword']} {detail}".strip(), k + 1, stamp, r['updated_at']))
        conn.execute('INSERT INTO hazop_causes VALUES (?,?,?,?,?,?)', (cause_id, dev_id, r['cause'], 1, stamp, r['updated_at']))
        safeguards = [s.strip() for s in (r['safeguards'] or '').splitlines() if s.strip() and s.strip().lower() != 'none shown']
        if r['consequence'] or safeguards or r['severity'] or r['likelihood'] or r['recommendation']:
            cons_id = uuid.uuid4().hex
            conn.execute('INSERT INTO hazop_consequences VALUES (?,?,?,?,?,?,?,?)',
                         (cons_id, cause_id, r['consequence'], r['severity'], r['likelihood'], 1, stamp, r['updated_at']))
            for i, s in enumerate(safeguards):
                conn.execute('INSERT INTO hazop_safeguards VALUES (?,?,?,?,?,?)', (uuid.uuid4().hex, cons_id, s, i + 1, stamp, stamp))
            if r['recommendation']:
                conn.execute('INSERT INTO hazop_recommendations VALUES (?,?,?,?,?,?,?,?)',
                             (uuid.uuid4().hex, cons_id, r['recommendation'], r['owner'], r['status'], 1, stamp, stamp))
    conn.execute('ALTER TABLE hazop_rows RENAME TO hazop_rows_legacy')
    return True


def _current_nodes(study_id, base=None):
    """Read the viewer's current nodes with UUIDs verified in this job."""
    if not jobs.is_job_id(study_id):
        return []
    try:
        current = edits.current_document(study_id, base)
    except FileNotFoundError:
        return []
    nodes = [node for page in current.get('pages', []) for node in (page.get('nodes') or [])]
    counts = Counter(node.get('nodeUuid') for node in nodes)
    return [node if counts[node.get('nodeUuid')] == 1 else {**node, 'nodeUuid': None} for node in nodes]


def node_statuses(study_id):
    """{nodeUuid: 'accepted' | 'rejected'}; a node with no decision is not in it."""
    if not db_path().exists():
        return {}
    with closing(_connect()) as conn:
        return dict(conn.execute('SELECT node_uuid, status FROM node_statuses WHERE study_id = ?', (study_id,)).fetchall())


def _unique_node(nodes, node_id, label=None):
    matches = [node for node in nodes if node['id'] == node_id and (label is None or node.get('label') == label)]
    return matches[0] if len(matches) == 1 else {}


def _backfill_node_uuids(conn):
    # The stored display ID and label do not prove historical ownership: both
    # can be reused after a rebuild. Keep legacy rows unbound for reconciliation.
    return None


def _owner_filter(node_id, node_uuid):
    if node_uuid:
        return 'node_uuid = ?', (node_uuid,)
    return '(node_uuid IS NULL AND node_id = ?)', (node_id,)


def mark_needs_review(study_id, node_ids, reason, *, node_uuids=()):
    """Flags the deviations of these nodes as needing another look (a review change altered the node)."""
    node_ids = set(node_ids)
    owners = set(node_uuids)
    if not (node_ids or owners) or not db_path().exists():
        return
    for base in edits.BASES if node_ids else ():  # ids resolve even when uuids were passed too
        nodes = _current_nodes(study_id, base)
        owners.update(owner for node_id in node_ids if (owner := _unique_node(nodes, node_id).get('nodeUuid')))
    conditions, args = [], []
    if owners:
        conditions.append(f"node_uuid IN ({','.join('?' * len(owners))})")
        args.extend(owners)
    if node_ids:  # also the node's rows from before it had an identity
        conditions.append(f"(node_uuid IS NULL AND node_id IN ({','.join('?' * len(node_ids))}))")
        args.extend(node_ids)
    with closing(_connect()) as conn, conn:
        conn.execute(f"UPDATE hazop_deviations SET needs_review = ?, needs_review_at = ? WHERE study_id = ? AND ({' OR '.join(conditions)})",
                     (reason, jobs.now_iso(), study_id, *args))
        # the node changed under the waiting cards: they were drafted for the old one (same owner columns as the deviations)
        conn.execute(f"UPDATE hazop_proposals SET status = 'stale', stale_reason = 'node changed by review' "
                     f"WHERE status = 'pending' AND study_id = ? AND ({' OR '.join(conditions)})", (study_id, *args))


# ───────────────────────────────────────────────────────────── reading

def _tree(conn, study_id, node_id=None, *, node_uuid=None, nodes=None, deviation_id=None, unassigned_only=False):
    if nodes is None:
        nodes = _current_nodes(study_id)
    q, args = 'SELECT * FROM hazop_deviations WHERE study_id = ?', [study_id]
    if unassigned_only:
        q += ' AND node_uuid IS NULL'
    if node_id or node_uuid:
        owner = node_uuid or _unique_node(nodes, node_id).get('nodeUuid')
        if node_id and not owner and any(node.get('nodeUuid') for node in nodes):
            return []
        condition, owner_args = _owner_filter(node_id, owner)
        q += f' AND {condition}'
        args.extend(owner_args)
    if deviation_id:
        q += ' AND id = ?'
        args.append(deviation_id)
    deviations = [dict(r) for r in conn.execute(q + ' ORDER BY position, created_at', args)]
    by_dev = {d['id']: d for d in deviations}
    by_uuid = {node['nodeUuid']: node for node in nodes if node.get('nodeUuid')}
    for d in deviations:
        d['causes'], d['notes'] = [], []
        if not d['node_uuid'] and by_uuid:
            d['identity_warning'] = 'Legacy worksheet owner is unresolved; reconcile manually.'
        if owner := by_uuid.get(d['node_uuid']):
            if d['node_id'] != owner['id']:
                d['legacy_node_id'], d['node_id'] = d['node_id'], owner['id']
            d['current_node_label'] = owner.get('label', '')
    if not deviations:
        return []
    marks = ','.join('?' * len(by_dev))
    causes = [dict(r) for r in conn.execute(f'SELECT * FROM hazop_causes WHERE deviation_id IN ({marks}) ORDER BY position, created_at', list(by_dev))]
    by_cause = {}
    for c in causes:
        c['consequences'], c['notes'] = [], []
        by_cause[c['id']] = c
        by_dev[c['deviation_id']]['causes'].append(c)
    for n in conn.execute(f'SELECT * FROM hazop_notes WHERE deviation_id IN ({marks}) ORDER BY created_at, rowid', list(by_dev)):
        (by_cause[n['cause_id']] if n['cause_id'] else by_dev[n['deviation_id']])['notes'].append(dict(n))
    if by_cause:
        marks = ','.join('?' * len(by_cause))
        cons = [dict(r) for r in conn.execute(f'SELECT * FROM hazop_consequences WHERE cause_id IN ({marks}) ORDER BY position, created_at', list(by_cause))]
        by_cons = {}
        for c in cons:
            c['safeguards'], c['recommendations'] = [], []
            by_cons[c['id']] = c
            by_cause[c['cause_id']]['consequences'].append(c)
        if by_cons:
            marks = ','.join('?' * len(by_cons))
            for s in conn.execute(f'SELECT * FROM hazop_safeguards WHERE consequence_id IN ({marks}) ORDER BY position, created_at', list(by_cons)):
                by_cons[s['consequence_id']]['safeguards'].append(dict(s))
            for s in conn.execute(f'SELECT * FROM hazop_recommendations WHERE consequence_id IN ({marks}) ORDER BY position, created_at', list(by_cons)):
                by_cons[s['consequence_id']]['recommendations'].append(dict(s))
    return [_to_json(d) for d in deviations]


def _to_json(item):
    """snake_case columns -> camelCase for the viewer, recursively."""
    out = {}
    for k, v in item.items():
        key = re.sub(r'_([a-z])', lambda m: m.group(1).upper(), k)
        out[key] = [_to_json(x) for x in v] if isinstance(v, list) else v
    return out


def sweep_anchors(conn):
    """Comment anchors point at items by (kind, id) with no foreign key, so after any delete
    (cascades included) drop the anchors whose item is gone, then the threads left with none."""
    for kind, (table, *_) in KINDS.items():
        conn.execute(f'DELETE FROM comment_anchors WHERE kind = ? AND item_id NOT IN (SELECT id FROM {table})', (kind,))
    conn.execute('DELETE FROM comment_threads WHERE id NOT IN (SELECT thread_id FROM comment_anchors)')


def _get(conn, kind, item_id):
    table = KINDS[kind][0]
    row = conn.execute(f'SELECT * FROM {table} WHERE id = ?', (item_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f'no {kind[:-1]} {item_id}')
    return row


def _next_position(conn, kind, parent_id=None, study_id=None, node_id=None, node_uuid=None):
    table, parent_col, _, _ = KINDS[kind]
    if parent_col:
        row = conn.execute(f'SELECT MAX(position) FROM {table} WHERE {parent_col} = ?', (parent_id,)).fetchone()
    else:
        condition, args = _owner_filter(node_id, node_uuid)
        row = conn.execute(f'SELECT MAX(position) FROM {table} WHERE study_id = ? AND {condition}', (study_id, *args)).fetchone()
    return (row[0] or 0) + 1


# ───────────────────────────────────────────────────────────── writing

class SafeguardIn(BaseModel):
    text: str = ''


class RecommendationFields(BaseModel):
    """What Grasim asks of a recommendation; empty until a person fills them (grasim/mapping.py sends placeholders)."""
    targetDate: Annotated[str, AfterValidator(lambda v: date.fromisoformat(v).isoformat())] | None = None
    responsibleUserId: int | None = Field(None, ge=1)
    residualSeverity: int | None = Field(None, ge=1, le=5)
    residualProbability: int | None = Field(None, ge=1, le=5)


class RecommendationIn(RecommendationFields):
    text: str = ''
    owner: str = ''
    status: RecommendationStatus = 'open'


class ConsequenceIn(BaseModel):
    text: str = ''
    severity: int | None = Field(None, ge=1, le=5)
    likelihood: int | None = Field(None, ge=1, le=5)
    safeguards: list[SafeguardIn] = []
    recommendations: list[RecommendationIn] = []


class NoteIn(BaseModel):
    """An "Information needed" or "Action to verify" item of a draft, shown on the row it refers to."""
    kind: Literal['information', 'action']
    item: str = ''
    blocks: str = ''
    decides: str = ''
    source: str = ''


class CauseIn(BaseModel):
    text: str = ''
    consequences: list[ConsequenceIn] = []
    notes: list[NoteIn] = []


class DeviationIn(BaseModel):
    nodeId: str = Field(min_length=1)
    nodeLabel: str = ''
    nodeUuid: str | None = None
    parameter: str = ''
    guideword: str = ''
    deviation: str = ''
    causes: list[CauseIn] = []
    notes: list[NoteIn] = []


class Patch(RecommendationFields):
    parameter: str | None = None
    guideword: str | None = None
    deviation: str | None = None
    nodeLabel: str | None = None
    text: str | None = None
    severity: int | None = Field(None, ge=1, le=5)
    likelihood: int | None = Field(None, ge=1, le=5)
    owner: str | None = None
    status: RecommendationStatus | None = None


COLUMN = {'nodeLabel': 'node_label', 'targetDate': 'target_date', 'responsibleUserId': 'responsible_user_id',
          'residualSeverity': 'residual_severity', 'residualProbability': 'residual_probability'}


def _recommendation_values(r: RecommendationIn):
    return {COLUMN.get(k, k): v for k, v in r.model_dump().items()}


def _insert(conn, kind, values, origin='person'):
    table = KINDS[kind][0]
    now = jobs.now_iso()
    values = {'id': uuid.uuid4().hex, **values, 'origin': origin, 'created_at': now, 'updated_at': now}
    cols = ', '.join(values)
    conn.execute(f'INSERT INTO {table} ({cols}) VALUES ({", ".join("?" * len(values))})', list(values.values()))
    return values['id']


def _insert_deviation(conn, study_id, d: DeviationIn, *, nodes=None, origin='person'):
    if nodes is None:
        nodes = _current_nodes(study_id)
    current = _unique_node(nodes, d.nodeId)
    node_uuid = current.get('nodeUuid')
    if d.nodeUuid and (d.nodeUuid != node_uuid or not current):
        raise HTTPException(409, 'The node changed while this worksheet was open. Reload the current node before saving.')
    if node_uuid and not d.nodeUuid:
        raise HTTPException(409, 'This worksheet requires its persistent node identity. Reload the current node before saving.')
    node_label = current.get('label') if node_uuid else d.nodeLabel
    dev_id = _insert(conn, 'deviations', {
        'study_id': study_id, 'node_id': d.nodeId, 'node_uuid': node_uuid, 'node_label': node_label, 'parameter': d.parameter,
        'guideword': d.guideword, 'deviation': d.deviation,
        'position': _next_position(conn, 'deviations', study_id=study_id, node_id=d.nodeId, node_uuid=node_uuid)}, origin)
    for i, c in enumerate(d.causes):
        _insert_cause(conn, dev_id, c, i + 1, origin)
    _insert_notes(conn, dev_id, None, d.notes)
    return dev_id


def _insert_notes(conn, deviation_id, cause_id, notes):
    for n in notes:
        conn.execute('INSERT INTO hazop_notes (id, deviation_id, cause_id, kind, item, blocks, decides, source, created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                     (uuid.uuid4().hex, deviation_id, cause_id, n.kind, n.item, n.blocks, n.decides, n.source, jobs.now_iso()))


def _insert_cause(conn, deviation_id, c: CauseIn, position, origin='person'):
    cause_id = _insert(conn, 'causes', {'deviation_id': deviation_id, 'text': c.text, 'position': position}, origin)
    for i, q in enumerate(c.consequences):
        _insert_consequence(conn, cause_id, q, i + 1, origin)
    _insert_notes(conn, deviation_id, cause_id, c.notes)
    return cause_id


def _insert_consequence(conn, cause_id, q: ConsequenceIn, position, origin='person'):
    cons_id = _insert(conn, 'consequences', {'cause_id': cause_id, 'text': q.text, 'severity': q.severity,
                                             'likelihood': q.likelihood, 'position': position}, origin)
    for i, s in enumerate(q.safeguards):
        _insert(conn, 'safeguards', {'consequence_id': cons_id, 'text': s.text, 'position': i + 1}, origin)
    for i, r in enumerate(q.recommendations):
        _insert(conn, 'recommendations', {'consequence_id': cons_id, **_recommendation_values(r), 'position': i + 1}, origin)
    return cons_id


def _mark_edited(conn, kind, item_id):
    """A person changed this row or added/removed something under it: it and every row above it count as edited,
    and the deviation's needs-review flag clears (the person has looked at it). Never called for Generate's own
    writes, bulk create or the re-keying of a merge/undo."""
    row = _get(conn, kind, item_id)
    while True:
        conn.execute(f'UPDATE {KINDS[kind][0]} SET edited = 1 WHERE id = ?', (row['id'],))
        if kind == 'deviations':
            break
        _, parent_col, parent_kind, _ = KINDS[kind]
        row, kind = _get(conn, parent_kind, row[parent_col]), parent_kind
    conn.execute('UPDATE hazop_deviations SET needs_review = NULL, needs_review_at = NULL WHERE id = ?', (row['id'],))


def _deviation_tree(conn, dev_id, *, nodes=None):
    row = _get(conn, 'deviations', dev_id)
    return _tree(conn, row['study_id'], nodes=nodes, deviation_id=dev_id)[0]


router = APIRouter(prefix='/agent/hazop')

# Plain `def` endpoints: FastAPI runs them in its threadpool, so the blocking
# sqlite calls never stall the event loop a pipeline run is streaming on.


@router.get('/studies/{study_id}/worksheet')
def get_worksheet(study_id: str, nodeId: str | None = None, nodeUuid: str | None = None):
    with closing(_connect()) as conn:
        return _tree(conn, study_id, nodeId if not nodeUuid else None, node_uuid=nodeUuid)


XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


@router.get('/xlsx-templates')
def get_xlsx_templates():
    return list_templates()


@router.get('/studies/{study_id}/worksheet.xlsx')
def get_worksheet_xlsx(study_id: str, nodeId: str | None = None, template: str = DEFAULT_TEMPLATE):
    with closing(_connect()) as conn:
        tree = _tree(conn, study_id, nodeId)
    out = io.BytesIO()
    try:
        build_xlsx(study_id, tree, out, template)
    except ValueError as e:  # unknown template, or nothing to export
        raise HTTPException(404 if 'no deviations' in str(e) else 400, str(e))
    return Response(out.getvalue(), media_type=XLSX, headers={'Content-Disposition': f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]+", "_", study_id)}-hazop.xlsx"'})


@router.get('/studies/{study_id}/worksheet/unassigned')
def get_unassigned_worksheet(study_id: str):
    """Legacy rows with no defensible persistent-node owner, for reconciliation."""
    with closing(_connect()) as conn:
        nodes = _current_nodes(study_id)
        if not any(n.get('nodeUuid') for n in nodes):  # no node has an identity, so no row is hidden by the lack of one
            return []
        return _tree(conn, study_id, nodes=nodes, unassigned_only=True)


class AttachIn(BaseModel):
    deviationIds: list[str] = Field(min_length=1)
    nodeUuid: str


@router.post('/studies/{study_id}/nodes/{node_id}/attach-legacy')
def attach_legacy_rows(study_id: str, node_id: str, body: AttachIn, user=Depends(signed_in)):
    """A person confirms that these rows with no node identity belong to this node: they take its UUID."""
    ids = list(dict.fromkeys(body.deviationIds))
    with closing(_connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        nodes = _current_nodes(study_id)
        owner = _unique_node(nodes, node_id).get('nodeUuid')
        if not owner or owner != body.nodeUuid:
            raise HTTPException(409, 'The node changed while this worksheet was open. Reload before attaching.')
        marks = ','.join('?' * len(ids))
        (found,) = conn.execute(f'SELECT COUNT(*) FROM hazop_deviations WHERE study_id = ? AND node_id = ? AND node_uuid IS NULL AND id IN ({marks})',
                                (study_id, node_id, *ids)).fetchone()
        if found != len(ids):
            raise HTTPException(409, 'Some rows are already attached, gone or belong to another node. Reload.')
        # shortcut: no detach route; undo = SET node_uuid = NULL for ids in hazop_owner_bindings. Add a route if the team needs it.
        conn.execute(f'UPDATE hazop_deviations SET node_uuid = ? WHERE id IN ({marks})', (owner, *ids))
        conn.executemany('INSERT INTO hazop_owner_bindings VALUES (?, ?, ?, ?, ?)',
                         [(i, owner, node_id, json.dumps({'id': user['id'], 'name': user['name']}), jobs.now_iso()) for i in ids])
        return _tree(conn, study_id, None, node_uuid=owner, nodes=nodes)


@router.get('/studies/{study_id}/summary')
def get_summary(study_id: str, needsReview: bool = False):
    """Deviations per node, for the "HAZOP worksheet (n)" buttons; with needsReview, only those flagged."""
    with closing(_connect()) as conn:
        nodes = _current_nodes(study_id)
        id_counts = Counter(node['id'] for node in nodes)
        current_ids = {node['nodeUuid']: node['id'] for node in nodes
                       if node.get('nodeUuid') and id_counts[node['id']] == 1}
        rows = conn.execute("SELECT node_id, node_uuid, COUNT(*) n FROM hazop_deviations WHERE study_id = ?"
                            + (" AND needs_review IS NOT NULL AND needs_review != ''" if needsReview else '') + ' GROUP BY node_id, node_uuid',
                            (study_id,))
        totals = Counter()
        for row in rows:
            if row['node_uuid']:
                key = current_ids.get(row['node_uuid'], row['node_uuid'])
            else:
                key = row['node_id'] if not current_ids else f"unassigned:{row['node_id']}"
            totals[key] += row['n']
        return dict(totals)


class ClearIn(BaseModel):
    nodeUuid: str | None = None
    seenAt: str | None = None  # none: only flags that have no date (set before dates were kept)


@router.post('/studies/{study_id}/nodes/{node_id}/needs-review/clear')
def clear_needs_review(study_id: str, node_id: str, body: ClearIn):
    """"Mark node reviewed": clears the flag on the node's rows flagged at or before `seenAt` (the time the person
    last loaded them), so a flag set since stays. Returns the node's deviations."""
    with closing(_connect()) as conn, conn:
        nodes = _current_nodes(study_id)
        owner = _unique_node(nodes, node_id).get('nodeUuid')
        if body.nodeUuid != owner:
            raise HTTPException(409, 'The node changed while this worksheet was open. Reload the current node before marking it reviewed.')
        condition, args = _owner_filter(None if owner else node_id, owner)
        conn.execute(f'UPDATE hazop_deviations SET needs_review = NULL, needs_review_at = NULL WHERE study_id = ? AND {condition} '
                     'AND needs_review IS NOT NULL AND (needs_review_at IS NULL OR needs_review_at <= ?)', (study_id, *args, body.seenAt or ''))
        return _tree(conn, study_id, None if owner else node_id, node_uuid=owner, nodes=nodes)


class NodeStatusIn(BaseModel):
    status: Literal['accepted', 'rejected', 'pending']


@router.put('/studies/{study_id}/nodes/{node_uuid}/status')
def set_node_status(study_id: str, node_uuid: str, body: NodeStatusIn):
    """'pending' takes the decision back. Returns the drawing's decisions."""
    if node_uuid not in {n.get('nodeUuid') for n in _current_nodes(study_id)}:
        raise HTTPException(409, 'The node changed while it was open. Reload the nodes.')
    with closing(_connect()) as conn, conn:
        if body.status == 'pending':
            conn.execute('DELETE FROM node_statuses WHERE study_id = ? AND node_uuid = ?', (study_id, node_uuid))
        else:
            conn.execute('INSERT OR REPLACE INTO node_statuses VALUES (?,?,?)', (study_id, node_uuid, body.status))
    return node_statuses(study_id)


@router.get('/studies/{study_id}/node-statuses')
def get_node_statuses(study_id: str):
    return node_statuses(study_id)


@router.post('/studies/{study_id}/deviations', status_code=201)
def create_deviation(study_id: str, d: DeviationIn):
    with closing(_connect()) as conn, conn:
        nodes = _current_nodes(study_id)
        return _deviation_tree(conn, _insert_deviation(conn, study_id, d, nodes=nodes), nodes=nodes)


@router.post('/studies/{study_id}/deviations/bulk', status_code=201)
def create_deviations(study_id: str, items: list[DeviationIn]):
    with closing(_connect()) as conn, conn:
        nodes = _current_nodes(study_id)
        ids = [_insert_deviation(conn, study_id, d, nodes=nodes) for d in items]
        return [_deviation_tree(conn, i, nodes=nodes) for i in ids]


class GenerateIn(BaseModel):
    replace: bool = False  # kept only so a client that sends it gets a 422, not a silent add
    nodeUuid: str | None = None


_SUFFIX = re.compile(r'\s*\(([^()]*)\)\s*$')


def _split(text):
    """(text without a trailing "(...)", lowercased; that suffix lowercased, '' for none or "All modes")."""
    text = (text or '').strip()
    m = _SUFFIX.search(text)
    # shortcut: a trailing "(...)" is read as an operating mode (to_drafts writes one), so a user-written deviation
    # ending in one is compared without it; at worst a row with another named mode is added as new.
    mode = m.group(1).strip().lower() if m else ''
    return (text[:m.start()] if m else text).lower(), '' if mode == 'all modes' else mode


def _norm(text):
    return ' '.join((text or '').lower().split())


def _dev_key(r):
    """Which deviation a row is: parameter, guide word, deviation text and mode ("All modes" and none are the same).
    Case and spacing do not matter."""
    text, mode = _split(r['deviation'])
    return '|'.join((r['parameter'].lower(), r['guideword'].upper(), _norm(text), mode))


def _exact_repeat(existing, row):
    """An existing row with the drafted row's deviation key that already holds every drafted cause as exact text."""
    causes = {_norm(c['text']) for c in row['causes']}
    return any(_dev_key(e) == _dev_key(row) and causes <= {_norm(c['text']) for c in e['causes']} for e in existing)


def _generation_nodes(study_id, node_id):
    # Match Step 4's breakdown precedence for callers that may have another view open.
    for base in ('step3-consolidated', 'step3'):
        nodes = _current_nodes(study_id, base)
        if any(node['id'] == node_id for node in nodes):
            return nodes
    return []


# Drafts in progress, by (organisation, study, node uuid or id): a second click or a retry waits for
# the draft already running instead of paying for another. The organisation is part of the
# key because two organisations can have the same study id (the same drawing).
_drafts = {}


def refuse_waiting_rows(study_id, node_id, node):
    """Before the paid call: Generate cannot see rows that wait for an owner."""
    if not node.get('nodeUuid'):
        return
    with closing(_connect()) as conn:
        (waiting,) = conn.execute('SELECT COUNT(*) FROM hazop_deviations WHERE study_id = ? AND node_uuid IS NULL AND node_id = ?',
                                  (study_id, node_id)).fetchone()
    if waiting:
        raise HTTPException(409, f'This node has {waiting} older worksheet row(s) not attached to it yet. '
                                 'Attach them from the note above the worksheet first, so Generate can see them.')


@router.post('/studies/{study_id}/nodes/{node_id}/generate', response_class=StreamingResponse, dependencies=[Depends(require('admin'))])
async def generate_node_worksheet(study_id: str, node_id: str, body: GenerateIn | None = None):
    """Step 4: drafts the node's worksheet (one model call, ~1-3 min) and adds it. Existing rows are never
    changed or deleted. A drafted row that exactly repeats an existing one is skipped. Every other drafted row
    goes, with all the node's existing rows, to one more model call that says whether an existing row covers
    it (skipped), covers it but lacks some causes (those are added under the existing row) or not (added as a
    new row). If that call fails, the rows are added as new and a warning says so. `replace` is refused while
    the node has rows.

    The response is JSON, preceded by a space every few seconds while the model works (proxies close a
    request that is silent for 60 s); a failure after the quick checks (a 409 while saving) comes as
    {"error": {"status", "detail"}} with status 200. The draft runs in the background: it is saved
    even if the client goes away, and a second request for the same node waits for it."""
    if body and body.replace:  # before the model call, so a refusal costs nothing
        raise HTTPException(422, 'replace is not supported: it would delete rows, including your edits. Generate again to add new deviations.')
    requested_uuid = body.nodeUuid if body else None
    initial_nodes = _generation_nodes(study_id, node_id)
    initial_node = _unique_node(initial_nodes, node_id)
    if not initial_node:
        raise HTTPException(404, f'no node {node_id}')
    if initial_node.get('nodeUuid') and requested_uuid != initial_node['nodeUuid']:
        raise HTTPException(409, 'The node changed while this worksheet was open. Reload before generating.')
    if requested_uuid and requested_uuid != initial_node.get('nodeUuid'):
        raise HTTPException(409, 'This node identity is no longer current. Reload before generating.')
    refuse_waiting_rows(study_id, node_id, initial_node)
    key = (tenancy.current_tenant_id(), study_id, initial_node.get('nodeUuid') or node_id)
    task = _drafts.get(key)
    if task is None:
        task = _drafts[key] = asyncio.create_task(_draft_locked(key, study_id, node_id, requested_uuid, initial_node))
        task.add_done_callback(lambda t: _drafts.pop(key, None) if _drafts.get(key) is t else None)
    return StreamingResponse(json_when_done(task), media_type='application/json', headers=STREAM_HEADERS)


async def _draft_locked(key, study_id, node_id, requested_uuid, initial_node):
    usage.begin('worksheet', study_id)  # its own task
    async with locks.node_lock((key[0], study_id), key[2]):  # also covers a Generate that is not on this route
        result = await _generate_locked(study_id, node_id, requested_uuid, initial_node)
    from .grasim import sync  # it imports this module
    await asyncio.to_thread(sync.start, study_id)  # here too: Generate finishes when the browser has gone
    return result


def _note_idxs(*items):
    """Indexes (see generate.note_items) of the notes carried by these drafted rows or causes."""
    return {n['idx'] for item in items for n in item.get('notes', []) if not n.get('partial')}  # a partial note stays in the banner


class _Memory:
    """What the team deleted or rejected on one node: Generate does not propose it again (exact text only)."""

    def __init__(self, conn, study_id, owner_key, condition, args):
        self.conn, self.study_id, self.owner_key, self.condition, self.args = conn, study_id, owner_key, condition, args

    def refused(self, change_type, key):
        dev_key, _, cause_key = key.partition('\x1f')
        deleted = (self.conn.execute("SELECT 1 FROM hazop_deleted WHERE study_id = ? AND owner = ? AND kind = 'cause' AND dev_key = ? AND cause_key = ?",
                                     (self.study_id, self.owner_key, dev_key, cause_key)) if cause_key else
                   self.conn.execute("SELECT 1 FROM hazop_deleted WHERE study_id = ? AND owner = ? AND kind = 'deviation' AND dev_key = ?",
                                     (self.study_id, self.owner_key, dev_key))).fetchone()
        rejected = self.conn.execute(f"SELECT 1 FROM hazop_proposals WHERE study_id = ? AND change_type = ? AND key = ? "
                                     f"AND status IN ('rejected', 'undone') AND {self.condition}", (self.study_id, change_type, key, *self.args)).fetchone()
        return bool(deleted or rejected)

    def deleted_causes(self, dev):
        return [r[0] for r in self.conn.execute("SELECT DISTINCT text FROM hazop_deleted WHERE study_id = ? AND owner = ? AND kind = 'cause' "
                                                "AND dev_key = ? ORDER BY created_at", (self.study_id, self.owner_key, _dev_key(dev)))]


async def _generate_locked(study_id, node_id, requested_uuid, initial_node):
    from .pipeline.step4.generate import generate, judge_repeats, notes_text
    try:
        result = await generate(study_id, node_id)
    except KeyError as err:
        raise HTTPException(404, str(err.args[0])) from err
    except FileNotFoundError as err:
        raise HTTPException(404, f'no pipeline results for {study_id}; run the pipeline first') from err

    def read():
        with closing(_connect()) as conn:
            nodes = _generation_nodes(study_id, node_id)
            current = _unique_node(nodes, node_id)
            if requested_uuid and current.get('nodeUuid') != requested_uuid:
                raise HTTPException(409, 'The node changed while generating its worksheet. Generate again for the current node.')
            generated = result['node']
            owner = current.get('nodeUuid')
            generated_uuid = generated.get('nodeUuid')
            if owner and generated_uuid != owner:
                raise HTTPException(409, 'The node changed while generating its worksheet. Generate again for the current node.')
            existing = _tree(conn, study_id, None if owner else node_id, node_uuid=owner, nodes=nodes)
            return nodes, owner, existing

    nodes, owner, existing = await asyncio.to_thread(read)
    asked = {i: row for i, row in enumerate(result['rows']) if not _exact_repeat(existing, row)}
    decisions, failed = {}, ''
    if existing and asked:
        try:
            decisions = await judge_repeats(existing, asked)
        except Exception as err:  # the draft stays in the artifact; save() adds the rows and says so
            failed = f'failed ({type(err).__name__}: {err})'

    harness = jobs.read_manifest(study_id).get('source') == 'harness'
    run_id = uuid.uuid4().hex

    def save():
        with closing(_connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            latest_nodes = _generation_nodes(study_id, node_id)  # read inside the write transaction, so a review change cannot slip in after
            latest_node = _unique_node(latest_nodes, node_id)
            latest_owner = latest_node.get('nodeUuid')
            if not latest_node or latest_owner != owner or (requested_uuid and latest_owner != requested_uuid):
                raise HTTPException(409, 'The node changed while generating its worksheet. Generate again for the current node.')
            changed = latest_node != initial_node  # same identity, other content: the draft was written for the old node
            added = skipped = causes_added = unchecked = proposed_rows = proposed_causes = suppressed = 0
            extended, new_ids, attached = set(), [], set()  # attached: indexes of the draft's notes now shown on a row or card
            condition, args = _owner_filter(None if owner else node_id, owner)
            memory = _Memory(conn, study_id, owner or node_id, condition, args)
            # Cards (instead of rows) on a harness job once the node has had any history: rows, deleted rows or cards.
            # Only the very first Generate on a node writes rows.
            proposing = harness and bool(existing or conn.execute('SELECT 1 FROM hazop_deleted WHERE study_id = ? AND owner = ?', (study_id, owner or node_id)).fetchone()
                                         or conn.execute(f'SELECT 1 FROM hazop_proposals WHERE study_id = ? AND {condition}', (study_id, *args)).fetchone())
            conn.execute(f"UPDATE hazop_proposals SET status = 'stale', stale_reason = 'superseded by a newer Generate' "
                         f"WHERE study_id = ? AND status = 'pending' AND {condition}", (study_id, *args))

            def propose(change_type, target, value, key, unchecked_row, nearby):
                conn.execute('INSERT INTO hazop_proposals (id, study_id, node_id, node_uuid, run_id, status, stale_reason, unchecked, created_at, '
                             'deleted_nearby, change_type, target, value, key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             (uuid.uuid4().hex, study_id, node_id, owner, run_id, 'stale' if changed else 'pending',
                              'node changed while generating' if changed else '', int(unchecked_row), jobs.now_iso(),
                              json.dumps(nearby), change_type, target, json.dumps(value), key))

            for i, row in enumerate(result['rows']):
                if i not in asked:
                    skipped += 1
                    continue
                verdict, target, picked = decisions.get(i) or (None, None, [])
                if existing and verdict is None:
                    unchecked += 1
                target_row = conn.execute(f'SELECT * FROM hazop_deviations WHERE id = ? AND study_id = ? AND {condition}',
                                          (target, study_id, *args)).fetchone() if verdict == 'same_adds' else None
                if verdict == 'same':
                    skipped += 1
                elif target_row is not None:
                    have = {_norm(r['text']) for r in conn.execute('SELECT text FROM hazop_causes WHERE deviation_id = ?', (target,))}
                    done = 0
                    for j in picked:
                        cause = row['causes'][j]
                        if _norm(cause['text']) in have:
                            continue
                        have.add(_norm(cause['text']))
                        if proposing:
                            key = f"{_dev_key(target_row)}\x1f{_norm(cause['text'])}"
                            if memory.refused('add_cause', key):
                                suppressed += 1
                                continue
                            propose('add_cause', target, CauseIn(**cause).model_dump(), key, verdict is None, memory.deleted_causes(target_row))
                            proposed_causes += 1
                        else:
                            _insert_cause(conn, target, CauseIn(**cause), _next_position(conn, 'causes', target), 'model')
                            causes_added += 1
                            extended.add(target)
                        attached |= _note_idxs(cause)
                        done += 1
                    if not done:
                        skipped += 1
                elif proposing:  # 'different', no valid answer, or a 'same_adds' whose row is gone
                    key = _dev_key(row)
                    if memory.refused('add_deviation', key):
                        suppressed += 1
                        continue
                    propose('add_deviation', None, DeviationIn(**row, nodeUuid=owner).model_dump(exclude={'nodeId', 'nodeLabel', 'nodeUuid'}),
                            key, verdict is None, memory.deleted_causes(row))
                    proposed_rows += 1
                    attached |= _note_idxs(row, *row['causes'])
                else:  # no existing rows, 'different', no valid answer, or a 'same_adds' whose row is gone
                    new_ids.append(_insert_deviation(conn, study_id, DeviationIn(**row, nodeUuid=owner), nodes=latest_nodes, origin='model'))
                    added += 1
                    attached |= _note_idxs(row, *row['causes'])
            if changed and (flagged := [*new_ids, *extended]):
                conn.execute(f"UPDATE hazop_deviations SET needs_review = 'changed while generating', needs_review_at = ? WHERE id IN ({','.join('?' * len(flagged))})",
                             (jobs.now_iso(), *flagged))
            warnings = list(result['warnings'])
            if unchecked:
                warnings.insert(0, f"Repeat check {failed or 'gave no answer for some rows'}: {unchecked} drafted row(s) "
                                   f"{'proposed' if proposing else 'added'} without a repeat "
                                   f"check; compare them with the existing rows. The full draft is kept in step4-worksheet-{node_id}.")
            return {'deviations': _tree(conn, study_id, node_id, nodes=nodes), 'added': added, 'skipped': skipped, 'causesAdded': causes_added,
                    'rowsExtended': len(extended), 'warnings': warnings, 'notes': notes_text(result['draft'], attached),
                    'proposedRows': proposed_rows, 'proposedCauses': proposed_causes, 'suppressed': suppressed,
                    'notesAttached': len(attached), 'runId': run_id}

    return await asyncio.to_thread(save)


def _card(r):
    """A proposal row as the viewer's card."""
    return {'id': r['id'], 'nodeId': r['node_id'], 'nodeUuid': r['node_uuid'], 'runId': r['run_id'], 'status': r['status'],
            'staleReason': r['stale_reason'], 'unchecked': bool(r['unchecked']),
            'decidedBy': json.loads(r['decided_by']) if r['decided_by'] else None, 'decidedAt': r['decided_at'], 'createdAt': r['created_at'],
            'appliedIds': json.loads(r['applied_ids']), 'deletedNearby': json.loads(r['deleted_nearby']),
            'change': {'type': r['change_type'], 'target': r['target'], 'value': json.loads(r['value'])}}


@router.get('/studies/{study_id}/proposals')
def list_proposals(study_id: str, nodeId: str | None = None, nodeUuid: str | None = None, status: str | None = None):
    """The cards Generate proposed, oldest first; optionally one node's and one status's."""
    q, args = 'SELECT * FROM hazop_proposals WHERE study_id = ?', [study_id]
    with closing(_connect()) as conn:
        if nodeId or nodeUuid:
            nodes = _current_nodes(study_id)
            owner = nodeUuid or _unique_node(nodes, nodeId).get('nodeUuid')
            if nodeId and not owner and any(node.get('nodeUuid') for node in nodes):
                return []
            condition, owner_args = _owner_filter(nodeId, owner)
            q, args = q + f' AND {condition}', [*args, *owner_args]
        if status:
            q, args = q + ' AND status = ?', [*args, status]
        return [_card(r) for r in conn.execute(q + ' ORDER BY created_at, rowid', args)]


def _subtree(conn, kind, row):
    """The row and every row under it, as (kind, row)."""
    yield kind, row
    for child, (table, parent_col, parent_kind, _) in KINDS.items():
        if parent_kind == kind:
            for r in conn.execute(f'SELECT * FROM {table} WHERE {parent_col} = ?', (row['id'],)).fetchall():
                yield from _subtree(conn, child, r)


def _go_stale(conn, proposal, reason):
    conn.execute("UPDATE hazop_proposals SET status = 'stale', stale_reason = ? WHERE id = ?", (reason, proposal['id']))
    return f'This proposal is out of date ({reason}). Generate again.'


def _apply(conn, r):
    """Writes an accepted card's rows. Returns None, or why it cannot apply (the card is then marked stale)."""
    nodes = _generation_nodes(r['study_id'], r['node_id'])
    node = _unique_node(nodes, r['node_id'])
    if not node or node.get('nodeUuid') != r['node_uuid']:
        return _go_stale(conn, r, 'node identity changed')
    value = json.loads(r['value'])
    if r['change_type'] == 'add_cause':
        condition, args = _owner_filter(None if r['node_uuid'] else r['node_id'], r['node_uuid'])
        if not conn.execute(f'SELECT 1 FROM hazop_deviations WHERE id = ? AND study_id = ? AND {condition}', (r['target'], r['study_id'], *args)).fetchone():
            return _go_stale(conn, r, 'target deviation was deleted')
        applied = _insert_cause(conn, r['target'], CauseIn(**value), _next_position(conn, 'causes', r['target']), 'model')
    else:
        applied = _insert_deviation(conn, r['study_id'], DeviationIn(nodeId=r['node_id'], nodeLabel=node.get('label', ''), nodeUuid=r['node_uuid'], **value),
                                    nodes=nodes, origin='model')
    conn.execute('UPDATE hazop_proposals SET applied_ids = ? WHERE id = ?', (json.dumps([applied]), r['id']))


def _revert(conn, r):
    """Deletes what an accepted card added, if nobody has touched it. Returns None, or why not."""
    kind = 'deviations' if r['change_type'] == 'add_deviation' else 'causes'
    rows = [row for row_id in json.loads(r['applied_ids']) if (row := conn.execute(f'SELECT * FROM {KINDS[kind][0]} WHERE id = ?', (row_id,)).fetchone())]
    if any(x['origin'] != 'model' or x['edited'] for row in rows for _, x in _subtree(conn, kind, row)):
        return 'A person edited or added to the rows this proposal created, so Undo would lose their work. Delete the rows yourself if you want them gone.'
    doomed = {x['id'] for row in rows for _, x in _subtree(conn, kind, row)}
    for other in conn.execute("SELECT * FROM hazop_proposals WHERE study_id = ? AND status = 'accepted' AND id != ?", (r['study_id'], r['id'])):
        if doomed & {*json.loads(other['applied_ids']), other['target']}:
            return 'Another accepted proposal added rows under the ones this proposal created, so Undo would delete its work. Undo that proposal first.'
    for row in rows:
        conn.execute(f'DELETE FROM {KINDS[kind][0]} WHERE id = ?', (row['id'],))  # children and notes go with it
    sweep_anchors(conn)


def _proposal_deviation(conn, r):
    """The deviation a decided card touched, refreshed, for the viewer to show (None for a card that changed nothing)."""
    applied = json.loads(r['applied_ids'])
    dev_id = r['target'] if r['change_type'] == 'add_cause' and r['status'] in ('accepted', 'undone') else (
        applied[0] if applied and r['status'] == 'accepted' else None)
    found = _tree(conn, r['study_id'], deviation_id=dev_id) if dev_id else []
    return found[0] if found else None


_DECISIONS = {'accept': ('pending', 'accepted'), 'reject': ('pending', 'rejected'), 'undo': ('accepted', 'undone')}


def _decide(proposal_id, action, user):
    needs, becomes = _DECISIONS[action]
    problem = None
    with closing(_connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')  # two clicks at once decide once
        r = conn.execute('SELECT * FROM hazop_proposals WHERE id = ?', (proposal_id,)).fetchone()
        if r is None:
            raise HTTPException(404, f'no proposal {proposal_id}')
        if r['status'] == becomes:  # deciding twice is the same answer
            return {'proposal': _card(r), 'deviation': _proposal_deviation(conn, r)}
        if r['status'] != needs:
            problem = f"This proposal is {r['status']}, so it cannot be {becomes}."
        elif action == 'accept':
            problem = _apply(conn, r)
        elif action == 'undo':
            problem = _revert(conn, r)
        if problem is None:
            # shortcut: an undo keeps the accepting person's decided_by/decided_at; who undid it needs a history table (Q5).
            by, at = (r['decided_by'], r['decided_at']) if action == 'undo' else (json.dumps({'id': user['id'], 'name': user['name']}), jobs.now_iso())
            conn.execute('UPDATE hazop_proposals SET status = ?, decided_by = ?, decided_at = ? WHERE id = ?', (becomes, by, at, proposal_id))
            r = conn.execute('SELECT * FROM hazop_proposals WHERE id = ?', (proposal_id,)).fetchone()
            return {'proposal': _card(r), 'deviation': _proposal_deviation(conn, r)}
    raise HTTPException(409, problem)  # after the with: a card marked stale stays marked


for _action in _DECISIONS:
    def _decision(proposal_id: str, user=Depends(signed_in), action=_action):
        return _decide(proposal_id, action, user)

    router.add_api_route(f'/proposals/{{proposal_id}}/{_action}', _decision, methods=['POST'])


@router.post('/deviations/{dev_id}/causes', status_code=201)
def create_cause(dev_id: str, c: CauseIn):
    with closing(_connect()) as conn, conn:
        _get(conn, 'deviations', dev_id)
        _insert_cause(conn, dev_id, c, _next_position(conn, 'causes', dev_id))
        _mark_edited(conn, 'deviations', dev_id)
        return _deviation_tree(conn, dev_id)


@router.post('/causes/{cause_id}/consequences', status_code=201)
def create_consequence(cause_id: str, q: ConsequenceIn):
    with closing(_connect()) as conn, conn:
        cause = _get(conn, 'causes', cause_id)
        _insert_consequence(conn, cause_id, q, _next_position(conn, 'consequences', cause_id))
        _mark_edited(conn, 'causes', cause_id)
        return _deviation_tree(conn, cause['deviation_id'])


def _deviation_of(conn, kind, item_id):
    """Walks up from any item to its deviation id."""
    row = _get(conn, kind, item_id)
    while kind != 'deviations':
        _, parent_col, parent_kind, _ = KINDS[kind]
        row, kind = _get(conn, parent_kind, row[parent_col]), parent_kind
    return row['id']


@router.post('/consequences/{cons_id}/safeguards', status_code=201)
def create_safeguard(cons_id: str, s: SafeguardIn):
    with closing(_connect()) as conn, conn:
        _get(conn, 'consequences', cons_id)
        _insert(conn, 'safeguards', {'consequence_id': cons_id, 'text': s.text, 'position': _next_position(conn, 'safeguards', cons_id)})
        _mark_edited(conn, 'consequences', cons_id)
        return _deviation_tree(conn, _deviation_of(conn, 'consequences', cons_id))


@router.post('/consequences/{cons_id}/recommendations', status_code=201)
def create_recommendation(cons_id: str, r: RecommendationIn):
    with closing(_connect()) as conn, conn:
        _get(conn, 'consequences', cons_id)
        _insert(conn, 'recommendations', {'consequence_id': cons_id, **_recommendation_values(r),
                                          'position': _next_position(conn, 'recommendations', cons_id)})
        _mark_edited(conn, 'consequences', cons_id)
        return _deviation_tree(conn, _deviation_of(conn, 'consequences', cons_id))


def _update(kind, item_id, patch: Patch):
    table, _, _, fields = KINDS[kind]
    nullable = {'severity', 'likelihood', *RecommendationFields.model_fields}
    sent = patch.model_dump(exclude_unset=True)
    unknown = [k for k in sent if COLUMN.get(k, k) not in fields]
    if unknown:
        raise HTTPException(422, f"{kind} have no field {', '.join(unknown)}")
    changes = {COLUMN.get(k, k): v for k, v in sent.items() if v is not None or k in nullable}
    with closing(_connect()) as conn, conn:
        row = _get(conn, kind, item_id)
        if changes:
            sets = ', '.join(f'{c} = ?' for c in changes)
            conn.execute(f'UPDATE {table} SET {sets}, updated_at = ? WHERE id = ?', (*changes.values(), jobs.now_iso(), item_id))
            if any(row[c] != v for c, v in changes.items() if c != 'node_label'):  # an unchanged save and a relabel are not edits
                _mark_edited(conn, kind, item_id)
        return _deviation_tree(conn, _deviation_of(conn, kind, item_id))


def _remember_deleted(conn, kind, row):
    """Exact-text memory of a deleted deviation or cause, so Generate does not propose it again."""
    dev = row if kind == 'deviations' else _get(conn, 'deviations', row['deviation_id'])
    conn.execute('INSERT INTO hazop_deleted (id, study_id, owner, kind, dev_key, cause_key, text, created_at) VALUES (?,?,?,?,?,?,?,?)',
                 (uuid.uuid4().hex, dev['study_id'], dev['node_uuid'] or dev['node_id'], kind[:-1], _dev_key(dev),
                  _norm(row['text']) if kind == 'causes' else None, row['text'] if kind == 'causes' else row['deviation'], jobs.now_iso()))


def _delete(kind, item_id):
    with closing(_connect()) as conn, conn:
        row = _get(conn, kind, item_id)
        if kind != 'deviations':
            _mark_edited(conn, KINDS[kind][2], row[KINDS[kind][1]])
        if kind in ('deviations', 'causes'):
            _remember_deleted(conn, kind, row)
        conn.execute(f'DELETE FROM {KINDS[kind][0]} WHERE id = ?', (item_id,))  # children go with it (ON DELETE CASCADE)
        sweep_anchors(conn)


@router.delete('/notes/{note_id}')
def dismiss_note(note_id: str):
    """A person dismisses a note: it counts as an edit of the row it was on. Returns the refreshed deviation."""
    with closing(_connect()) as conn, conn:
        note = conn.execute('SELECT * FROM hazop_notes WHERE id = ?', (note_id,)).fetchone()
        if note is None:
            raise HTTPException(404, f'no note {note_id}')
        conn.execute('DELETE FROM hazop_notes WHERE id = ?', (note_id,))
        _mark_edited(conn, 'causes' if note['cause_id'] else 'deviations', note['cause_id'] or note['deviation_id'])
        return _deviation_tree(conn, note['deviation_id'])


# One explicit route per kind (not /{kind}/{id}), so other /agent/hazop routes
# such as the study package's /documents/{id} are never shadowed.
for _kind in KINDS:
    def _patch(item_id: str, patch: Patch, kind=_kind):
        return _update(kind, item_id, patch)

    def _remove(item_id: str, kind=_kind):
        _delete(kind, item_id)

    router.add_api_route(f'/{_kind}/{{item_id}}', _patch, methods=['PATCH'])
    router.add_api_route(f'/{_kind}/{{item_id}}', _remove, methods=['DELETE'], status_code=204)
