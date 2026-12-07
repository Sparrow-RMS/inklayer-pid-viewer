"""Persistent identities for a job's Step 3 nodes.

Call assign_node_uuids when publishing a breakdown and save the enriched
artifact. Use resolve_node_uuids for reads and previews. Each breakdown has
its own history, including when a reduced breakdown passes nodes through.
"""
from collections import Counter
from contextlib import closing
import hashlib
import json
from math import isfinite
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from .pipeline import jobs


_SCHEMA = """
CREATE TABLE IF NOT EXISTS node_identities (
    node_uuid TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    breakdown TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    legacy_id TEXT,
    fingerprint TEXT,
    record_hash TEXT NOT NULL,
    active INTEGER NOT NULL
)
"""

_HARNESS_ALIAS_SCHEMA = """
CREATE TABLE IF NOT EXISTS harness_node_aliases (
    job_id TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    local_id TEXT NOT NULL,
    node_uuid TEXT NOT NULL,
    PRIMARY KEY (job_id, page_index, local_id, node_uuid)
)
"""

_PUBLICATION_JOB = 'nodeIdentityJobId'


def _registry_path(job_id):
    return jobs.job_dir(job_id) / 'node-identities.sqlite3'


def _read_only_uri(path):
    return f'{path.resolve().as_uri()}?mode=ro'


def write_artifact_atomic(job_id, name, document):
    """Publish JSON in the job artifact format with an atomic replacement."""
    path = jobs.artifact_path(job_id, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                prefix=f'.{path.name}.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, indent=2, ensure_ascii=False)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def record_harness_node_aliases(job_id, aliases):
    """Record import-time aliases with page_index, local_id and node_uuid keys.

    A repeated binding has no effect. Conflicting bindings are kept so a
    local ID that was assigned to multiple UUIDs remains ambiguous.
    """
    rows = [(job_id, a['page_index'], a['local_id'], a['node_uuid']) for a in aliases]
    if not rows:
        return
    path = _registry_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(_HARNESS_ALIAS_SCHEMA)
        conn.executemany('''INSERT INTO harness_node_aliases (job_id, page_index, local_id, node_uuid)
                         VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING''', rows)


def resolve_harness_node_alias(job_id, page_index, local_id):
    """Return the unique import-time UUID for this harness-local node ID."""
    path = _registry_path(job_id)
    if not path.exists():
        return None
    with closing(sqlite3.connect(_read_only_uri(path), uri=True)) as conn, conn:
        conn.execute('BEGIN')
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'harness_node_aliases'").fetchone():
            return None
        rows = conn.execute('''SELECT node_uuid FROM harness_node_aliases
                            WHERE job_id = ? AND page_index = ? AND local_id = ? LIMIT 2''',
                            (job_id, page_index, local_id)).fetchall()
        if len(rows) != 1:
            return None
        reverse = conn.execute('''SELECT local_id FROM harness_node_aliases
                               WHERE job_id = ? AND page_index = ? AND node_uuid = ? LIMIT 2''',
                               (job_id, page_index, rows[0][0])).fetchall()
        return rows[0][0] if len(reverse) == 1 and reverse[0][0] == local_id else None


def has_harness_node_aliases(job_id):
    path = _registry_path(job_id)
    if not path.exists():
        return False
    with closing(sqlite3.connect(_read_only_uri(path), uri=True)) as conn, conn:
        conn.execute('BEGIN')
        return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'harness_node_aliases'").fetchone())


def has_node_identity_registry(job_id):
    path = _registry_path(job_id)
    if not path.exists():
        return False
    with closing(sqlite3.connect(_read_only_uri(path), uri=True)) as conn, conn:
        conn.execute('BEGIN')
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return bool(tables & {'node_identities', 'harness_node_aliases'})


def resolve_harness_local_id(job_id, page_index, node_uuid):
    """Return the unique immutable harness-local ID for a registered node UUID."""
    path = _registry_path(job_id)
    if not path.exists():
        return None
    with closing(sqlite3.connect(_read_only_uri(path), uri=True)) as conn, conn:
        conn.execute('BEGIN')
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'harness_node_aliases'").fetchone():
            return None
        rows = conn.execute('''SELECT local_id FROM harness_node_aliases
                            WHERE job_id = ? AND page_index = ? AND node_uuid = ? LIMIT 2''',
                            (job_id, page_index, node_uuid)).fetchall()
        if len(rows) != 1:
            return None
        reverse = conn.execute('''SELECT node_uuid FROM harness_node_aliases
                                WHERE job_id = ? AND page_index = ? AND local_id = ? LIMIT 2''',
                                (job_id, page_index, rows[0][0])).fetchall()
        return rows[0][0] if len(reverse) == 1 and reverse[0][0] == node_uuid else None


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _box(entity):
    for field in ('symbolBbox', 'tagBbox', 'bbox'):
        box = entity.get(field) or {}
        coords = tuple(box.get(key) for key in ('x', 'y', 'width', 'height'))
        if all(isinstance(n, (int, float)) and isfinite(n) for n in coords) and max(coords[2:]) > 0:
            return tuple(float(coord) for coord in coords)
    return ()


def _entity_evidence(entities):
    evidence = {}
    for entity in entities:
        anchors = tuple(sorted(set(entity.get('textAnchorIds') or [])))
        box = _box(entity)
        if anchors or box:
            routes = []
            for polyline in entity.get('routes') or []:
                points = tuple((float(point['x']), float(point['y'])) for point in polyline)
                routes.append(min(points, points[::-1]))
            evidence[entity['id']] = (entity.get('category'), anchors, box, tuple(sorted(set(routes))))
    counts = Counter(evidence.values())
    return {eid: _hash(key) for eid, key in evidence.items() if counts[key] == 1}


def _fingerprint(node, evidence, breakdown='base'):
    # Step 1 entity IDs and Step 3 process IDs can be renumbered on rebuild.
    # Compare exact membership using the entities' physical provenance.
    member_uuids = list(dict.fromkeys(node.get('memberNodeUuids') or []))
    if breakdown == 'reduced' and len(member_uuids) > 1:
        return _hash(['reduced-members', sorted(member_uuids)])
    members = set(node.get('entityIds') or [])
    if members and members <= evidence.keys():
        return _hash(sorted(evidence[eid] for eid in members))
    return None


def _saved_page(conn, job_id, breakdown, page_index):
    return {node_uuid: (fingerprint, record_hash) for node_uuid, fingerprint, record_hash in conn.execute(
        '''SELECT node_uuid, fingerprint, record_hash FROM node_identities
           WHERE job_id = ? AND breakdown = ? AND page_index = ? AND active = 1''',
        (job_id, breakdown, page_index),
    )}


def _unregistered_uuid(conn, claimed):
    try:
        parsed = UUID(claimed)
    except ValueError:
        return False
    return parsed.version == 4 and str(parsed) == claimed and conn.execute(
        'SELECT 1 FROM node_identities WHERE node_uuid = ?', (claimed,),
    ).fetchone() is None


def _page_identities(conn, job_id, breakdown, page, entities, claims, *, write, allow_exact_record,
                     recover_claims):
    index = page['pageIndex']
    nodes = page.get('nodes')
    diagnostics = page.get('diagnostics') or {}
    skipped = page.get('skipped') or diagnostics.get('skipped') or diagnostics.get('modelError')
    if nodes is None or (not nodes and skipped):
        return page

    saved = _saved_page(conn, job_id, breakdown, index) if conn is not None else {}
    evidence = _entity_evidence(entities or [])
    fingerprints = [_fingerprint(node, evidence, breakdown) for node in nodes]
    old_counts = Counter(fingerprint for fingerprint, _ in saved.values())
    new_counts = Counter(fingerprints)
    saved_by_fingerprint = {fingerprint: node_uuid for node_uuid, (fingerprint, _) in saved.items()
                            if fingerprint and old_counts[fingerprint] == 1}
    records = [{key: value for key, value in node.items() if key != 'nodeUuid'} for node in nodes]
    record_hashes = [_hash(record) for record in records]
    saved_by_hash = {}
    if allow_exact_record:
        physical_matches = {saved_by_fingerprint[fingerprint] for fingerprint in new_counts
                            if new_counts[fingerprint] == 1 and fingerprint in saved_by_fingerprint}
        old_hash_counts = Counter(record_hash for _, record_hash in saved.values())
        new_hash_counts = Counter(record_hashes)
        saved_by_hash = {record_hash: node_uuid for node_uuid, (_, record_hash) in saved.items()
                         if old_hash_counts[record_hash] == new_hash_counts[record_hash] == 1
                         and node_uuid not in physical_matches}
    enriched, rows = [], []
    for node, record, fingerprint, record_hash in zip(nodes, records, fingerprints, record_hashes, strict=True):
        claimed = node.get('nodeUuid')
        matched = saved_by_fingerprint.get(fingerprint) if new_counts[fingerprint] == 1 else None
        if isinstance(claimed, str) and claims[claimed] == 1 and claimed in saved:
            old_fingerprint, old_record_hash = saved[claimed]
            if record_hash == old_record_hash and (
                fingerprint == old_fingerprint or (not write and entities is None)
            ):
                # When provenance is ambiguous or unavailable, accept explicit
                # identity only for a record that was previously published.
                matched = claimed
        if (matched is None and recover_claims and isinstance(claimed, str)
                and claims[claimed] == 1 and _unregistered_uuid(conn, claimed)):
            # Artifact replacement can finish before SQLite commits. A caller
            # recovering that published artifact can restore its embedded UUID.
            matched = claimed
        if matched is None:
            exact = saved_by_hash.get(record_hash)
            if exact:
                old_fingerprint, _ = saved[exact]
                # An exact replay can recover an identity when provenance is
                # unavailable or ambiguous. Conflicting physical evidence wins.
                if not fingerprint or not old_fingerprint or fingerprint == old_fingerprint:
                    matched = exact
        if write:
            if fingerprint is None and matched in saved:
                fingerprint = saved[matched][0]
            matched = matched or str(uuid4())
            rows.append((matched, job_id, breakdown, index, node.get('id'), fingerprint, record_hash, 1))
        if matched:
            record['nodeUuid'] = matched
        enriched.append(record)

    if write and saved != {row[0]: (row[5], row[6]) for row in rows}:
        conn.execute(
            'UPDATE node_identities SET active = 0 WHERE job_id = ? AND breakdown = ? AND page_index = ? AND active = 1',
            (job_id, breakdown, index),
        )
        conn.executemany('''INSERT INTO node_identities VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                         ON CONFLICT (node_uuid) DO UPDATE SET legacy_id = excluded.legacy_id,
                         fingerprint = excluded.fingerprint, record_hash = excluded.record_hash, active = 1''', rows)
    return {**page, 'nodes': enriched}


def _decorate(conn, job_id, document, step1, breakdown, *, write, allow_exact_record):
    recover_claims = write and allow_exact_record and document.get(_PUBLICATION_JOB) == job_id
    result = {**document, _PUBLICATION_JOB: job_id} if write else document
    pages = document.get('pages')
    if not pages:
        return result
    entities = {page['pageIndex']: page.get('entities', []) for page in (step1 or {}).get('pages', [])}
    if len({page['pageIndex'] for page in pages}) != len(pages):
        raise ValueError('Step 3 breakdown repeats a page index')
    claims = Counter(node.get('nodeUuid') for page in pages for node in (page.get('nodes') or [])
                     if isinstance(node.get('nodeUuid'), str))
    return {**result, 'pages': [
        _page_identities(conn, job_id, breakdown, page, entities.get(page['pageIndex']), claims, write=write,
                         allow_exact_record=allow_exact_record, recover_claims=recover_claims)
        for page in pages
    ]}


def assign_node_uuids(job_id, document, *, step1, breakdown='base', allow_exact_record=False, publish=None):
    """Commit an authoritative breakdown and return it with nodeUuid fields.

    job_id is the concrete study/job ID. Use breakdown='reduced' for Step 3
    consolidation. Omitted pages and skipped or failed empty pages keep their
    previous identities. Nodes with new or ambiguous provenance get new IDs.

    Enable allow_exact_record only when recovering a known published artifact.
    In an artifact published by this job, recovery can restore an embedded
    UUID when replacement finished before the registry transaction committed.
    If supplied, publish receives the enriched document before commit, while
    the registry still serializes publications for this job.
    """
    if not document.get('pages') and publish is None:
        return {**document, _PUBLICATION_JOB: job_id}
    path = _registry_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(_SCHEMA)
        enriched = _decorate(conn, job_id, document, step1, breakdown, write=True,
                             allow_exact_record=allow_exact_record)
        if publish is not None:
            publish(enriched)
        return enriched


def resolve_node_uuids(job_id, document, *, step1=None, breakdown='base', allow_exact_record=False):
    """Decorate a breakdown with registered UUIDs using a read-only snapshot.

    Nodes without a unique match retain their legacy fields. This call can
    resolve an already enriched artifact without Step 1 when its records match
    the published copies in the registry. Use allow_exact_record to recover a
    known published artifact whose records lack embedded UUIDs.
    """
    path = _registry_path(job_id)
    if not path.exists():
        return _decorate(None, job_id, document, step1, breakdown, write=False,
                         allow_exact_record=allow_exact_record)
    with closing(sqlite3.connect(_read_only_uri(path), uri=True)) as conn, conn:
        conn.execute('BEGIN')
        initialized = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'node_identities'").fetchone()
        return _decorate(conn if initialized else None, job_id, document, step1, breakdown, write=False,
                         allow_exact_record=allow_exact_record)


def _reduced_identity_inputs(document, base_document):
    """Carry base identities through pass-through nodes and prepare grouped nodes."""
    base_pages = {page['pageIndex']: page for page in (base_document or {}).get('pages', [])}
    prepared_pages, grouped_pages = [], []
    for page in document.get('pages', []):
        base_nodes = base_pages.get(page['pageIndex'], {}).get('nodes', [])
        counts = Counter(node.get('id') for node in base_nodes)
        base_by_id = {node['id']: node for node in base_nodes
                      if node.get('id') and counts[node['id']] == 1 and node.get('nodeUuid')}
        prepared, grouped = [], []
        skipped = bool((page.get('diagnostics') or {}).get('skipped'))
        for node in page.get('nodes', []):
            member_ids = node.get('subNodeIds')
            if not member_ids and skipped:
                member_ids = [node.get('id')]
            member_ids = list(member_ids or [])
            members = [base_by_id.get(member_id) for member_id in member_ids]
            valid = (member_ids and len(set(member_ids)) == len(member_ids)
                     and all(members) and all(member.get('nodeUuid') for member in members))
            if valid and len(members) == 1:
                prepared.append({**node, 'nodeUuid': members[0]['nodeUuid']})
            elif valid and len(members) > 1:
                resolved = {**node, 'memberNodeUuids': [member['nodeUuid'] for member in members]}
                prepared.append(resolved)
                grouped.append(resolved)
            else:
                # Do not keep an old UUID when the current base membership no
                # longer proves which node this reduced row represents.
                prepared.append({key: value for key, value in node.items()
                                 if key not in ('nodeUuid', 'memberNodeUuids')})
        prepared_pages.append({**page, 'nodes': prepared})
        grouped_pages.append({**page, 'nodes': grouped})
    return {**document, 'pages': prepared_pages}, grouped_pages


def _with_reduced_groups(document, groups_document):
    assigned = {(page['pageIndex'], node['id']): node
                for page in (groups_document or {}).get('pages', []) for node in page.get('nodes', [])}
    pages = []
    for page in document.get('pages', []):
        nodes = []
        for node in page.get('nodes', []):
            nodes.append(assigned.get((page['pageIndex'], node.get('id')), node))
        pages.append({**page, 'nodes': nodes})
    return {**document, _PUBLICATION_JOB: groups_document.get(_PUBLICATION_JOB)
            if groups_document else document.get(_PUBLICATION_JOB), 'pages': pages}


def assign_reduced_node_uuids(job_id, document, *, base_document, step1,
                              allow_exact_record=False, publish=None):
    """Give reduced groups an identity and preserve base IDs for pass-through nodes.

    Multi-node groups get their own reduced UUID and list their base member UUIDs.
    Singleton and skipped nodes keep the corresponding base UUID. Publication
    runs under the reduced registry transaction whenever groups were assigned.
    """
    prepared, grouped_pages = _reduced_identity_inputs(document, base_document)
    prepared[_PUBLICATION_JOB] = job_id
    groups = {_PUBLICATION_JOB: document.get(_PUBLICATION_JOB) or job_id, 'pages': grouped_pages}

    def publish_groups(assigned):
        if publish is not None:
            publish(_with_reduced_groups(prepared, assigned))

    assigned = assign_node_uuids(job_id, groups, step1=step1, breakdown='reduced',
                                 allow_exact_record=allow_exact_record, publish=publish_groups)
    return _with_reduced_groups(prepared, assigned)


def resolve_reduced_node_uuids(job_id, document, *, base_document, step1=None):
    """Resolve reduced groups read-only; pass-through nodes inherit base UUIDs."""
    base_uuids = {node.get('nodeUuid') for page in (base_document or {}).get('pages', [])
                  for node in page.get('nodes', []) if node.get('nodeUuid')}
    prepared_pages, grouped_pages = [], []
    for page in document.get('pages', []):
        nodes, grouped = [], []
        for node in page.get('nodes', []):
            members = list(dict.fromkeys(node.get('memberNodeUuids') or []))
            if len(members) > 1 and all(member in base_uuids for member in members):
                candidate = {**node, 'memberNodeUuids': members}
                nodes.append(candidate)
                grouped.append(candidate)
            elif node.get('nodeUuid') in base_uuids:
                nodes.append(node)
            else:
                # Never reconstruct an established reduced identity from an
                # ordinal subNodeId after a base renumbering.
                nodes.append({key: value for key, value in node.items()
                              if key not in ('nodeUuid', 'memberNodeUuids')})
        prepared_pages.append({**page, 'nodes': nodes})
        if grouped:
            grouped_pages.append({'pageIndex': page['pageIndex'], 'nodes': grouped})
    prepared = {**document, 'pages': prepared_pages, _PUBLICATION_JOB: job_id}
    if not grouped_pages:
        return prepared
    groups = {_PUBLICATION_JOB: document.get(_PUBLICATION_JOB) or job_id, 'pages': grouped_pages}
    resolved = resolve_node_uuids(job_id, groups, step1=step1, breakdown='reduced')
    return _with_reduced_groups(prepared, resolved)
