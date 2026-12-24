"""Reviewer edits to a job's node breakdown: merge and rename nodes.

Edits are kept beside the pipeline's own results (the `node-edits` artifact),
never written into them, and applied on top whenever the nodes are shown, so
a replay or a re-run keeps them. Each edit records a fingerprint of the
nodes it was made on (their entity sets); if a re-run of step 3 changes those
nodes, the edit is skipped and reported as stale rather than merging the
wrong things.

Edits are kept per breakdown ("base"): the rules-based `step3` and the
reduced `step3-consolidated` have different node ids. The base the viewer
last showed is recorded in the job manifest by the server.

A merge keeps the first node's id and number, so its worksheet stays where it
is; the worksheet rows of the other nodes are moved onto it (and moved back on
undo). Numbers are never reassigned: after merging N2 and N3 the drawing has
N1, N2, N4, so a number means the same node all through a conversation.
"""
import hashlib
import json
import sqlite3
import uuid
from contextlib import closing

from ..errors import scrub
from . import jobs
from .step3.consolidate import _build_consolidated_node, overlay_level_setpoints

ARTIFACT = 'node-edits'
BASES = ('step3', 'step3-consolidated')


def fingerprint(node):
    return hashlib.sha256(json.dumps(sorted(node['entityIds'])).encode()).hexdigest()[:12]


def view_base(job_id):
    """The breakdown the viewer last showed for this job."""
    base = jobs.read_manifest(job_id).get('viewBase')
    return base if base in BASES and jobs.has_artifact(job_id, base) else 'step3'


def set_view_base(job_id, base):
    jobs.ensure_job(job_id, viewBase=base)


def load_edits(job_id, base):
    data = jobs.read_artifact(job_id, ARTIFACT) if jobs.has_artifact(job_id, ARTIFACT) else {}
    return data.get(base, [])


def _save_edits(job_id, base, edits):
    data = jobs.read_artifact(job_id, ARTIFACT) if jobs.has_artifact(job_id, ARTIFACT) else {}
    data[base] = edits
    jobs.write_artifact(job_id, ARTIFACT, data)


def _split_label(label):
    """("N3", "350-TK-02 HSD …") for "N3 350-TK-02 HSD …"; ("", label) without a number."""
    head, _, rest = label.partition(' ')
    return (head, rest) if head[:1] == 'N' and head[1:].isdigit() else ('', label)


def _label_name(node):
    """A node's label without its "N3 " number."""
    return _split_label(node['label'])[1]


def _relabel(node, name):
    """The node's label with a new name, keeping its number: a node keeps its
    number through every edit, so "node 3" means the same node all along."""
    number = _split_label(node['label'])[0]
    return f'{number} {name}' if number else name


def _merge(page, edit):
    by_id = {n['id']: n for n in page['nodes']}
    members = [by_id[i] for i in edit['nodeIds']]
    merged = _build_consolidated_node(edit['nodeIds'], by_id)
    name = edit.get('name') or ' + '.join(_label_name(n) for n in members)
    merged = {**merged, 'id': members[0]['id'], 'page': members[0].get('page', page['pageIndex']), 'label': _relabel(members[0], name),
              **({'nodeUuid': members[0]['nodeUuid']} if members[0].get('nodeUuid') else {}),
              'mergedFrom': [{'id': n['id'], 'label': n['label'], **({'nodeUuid': n['nodeUuid']} if n.get('nodeUuid') else {})}
                             for n in members]}
    if 'hazop' in merged:
        h = merged['hazop']
        reason = f"Merged by the reviewer: {', '.join(n['label'] for n in members)}" + (f" ({edit['reason']})" if edit.get('reason') else '')
        merged['hazop'] = {**h, 'name': name, 'justification': [*[j for j in h['justification'] if not j['reason'].startswith('Reduced option')],
                                                                  {'rule': 'S', 'reason': reason}]}
    gone = set(edit['nodeIds'][1:])
    out = []
    for n in page['nodes']:
        if n['id'] == members[0]['id']:
            out.append(merged)
        elif n['id'] not in gone:
            h = n.get('hazop')
            if h and h.get('typicalOf') in gone:  # typical of a node that was merged away: of the merged node now
                n = {**n, 'hazop': {**h, 'typicalOf': members[0]['id'], 'typicalOfName': name}}
            out.append(n)
    return {**page, 'nodes': out}


def apply_edits(document, edits):
    """The document with the edits applied, and the edits that no longer fit
    (nodes changed or gone since they were made)."""
    if not edits:
        return document, []
    pages = [dict(p) for p in document['pages']]
    stale = []
    for edit in edits:
        identity_uuids = edit.get('nodeUuids') or ([edit['nodeUuid']] if edit.get('nodeUuid') else [])
        ids = edit['nodeIds'] if edit['type'] == 'merge' else [edit['nodeId']]
        if identity_uuids:
            page = next((p for p in pages if {n.get('nodeUuid') for n in p['nodes']} >= set(identity_uuids)), None)
            nodes = {n.get('nodeUuid'): n for n in page['nodes']} if page else {}
            keys = identity_uuids
            resolved_ids = [nodes[key]['id'] for key in identity_uuids if key in nodes]
        else:
            page = next((p for p in pages if {n['id'] for n in p['nodes']} >= set(ids)), None)
            nodes = {n['id']: n for n in page['nodes']} if page else {}
            keys, resolved_ids = ids, ids
        if not page or any(key not in nodes or fingerprint(nodes[key]) != edit['fingerprints'].get(key) for key in keys):
            stale.append(edit)
            continue
        i = pages.index(page)
        if edit['type'] == 'merge':
            pages[i] = _merge(page, {**edit, 'nodeIds': resolved_ids})
        elif edit['type'] == 'rename':
            rename_id = resolved_ids[0]
            pages[i] = {**page, 'nodes': [{**n, 'label': _relabel(n, edit['name']), **({'hazop': {**n['hazop'], 'name': edit['name']}} if n.get('hazop') else {})}
                                          if n['id'] == rename_id else n for n in page['nodes']]}
    return {**document, 'pages': pages, 'edits': [e for e in edits if e not in stale]}, stale


def apply_saved_edits(job_id, base, document):
    """Apply accepted setpoint evidence and the saved edits to a breakdown."""
    if base == 'step3-consolidated' and jobs.has_artifact(job_id, 'step3-reviewed'):
        document = overlay_level_setpoints(document, jobs.read_artifact(job_id, 'step3'), jobs.read_effective(job_id, 'step3'))
    return apply_edits(document, load_edits(job_id, base))


def current_document(job_id, base=None):
    """The node breakdown as the viewer shows it: the base with the edits applied."""
    base = base or view_base(job_id)
    document = scrub(jobs.read_effective(job_id, base))  # an old run's raw model errors never go out
    if base == 'step3-consolidated' and jobs.has_artifact(job_id, 'step3'):
        from ..node_identity import resolve_reduced_node_uuids
        document = resolve_reduced_node_uuids(
            job_id, document, base_document=jobs.read_effective(job_id, 'step3'),
            step1=jobs.read_artifact(job_id, 'step1') if jobs.has_artifact(job_id, 'step1') else None,
        )
    elif base == 'step3' and not jobs.has_artifact(job_id, 'step3-reviewed'):
        from ..node_identity import resolve_node_uuids
        document = resolve_node_uuids(
            job_id, document,
            step1=jobs.read_artifact(job_id, 'step1') if jobs.has_artifact(job_id, 'step1') else None,
            allow_exact_record=document.get('nodeIdentityJobId') == job_id,
        )
    document, _ = apply_saved_edits(job_id, base, document)
    return document


def _find(document, node_id):
    for p in document['pages']:
        for n in p['nodes']:
            if n['id'] == node_id:
                return n
    return None


def _move_worksheets(study_id, moves):
    """Moves worksheet deviations: [(ids, node id, label, UUID)]."""
    from ..worksheets import _connect, db_path
    path = db_path()
    if not path.exists():
        return
    with closing(_connect()) as conn, conn:
        for dev_ids, node_id, label, node_uuid in moves:
            conn.executemany('UPDATE hazop_deviations SET node_id = ?, node_label = ?, node_uuid = ? WHERE id = ?',
                             [(node_id, label, node_uuid, d) for d in dev_ids])


def _deviations_of(study_id, nodes):
    from ..worksheets import _connect, db_path
    path = db_path()
    if not path.exists():
        return {}
    node_by_uuid = {n['nodeUuid']: n for n in nodes if n.get('nodeUuid')}
    ids = [n['id'] for n in nodes]
    clauses, args = [], [study_id]
    if node_by_uuid:
        clauses.append(f"node_uuid IN ({','.join('?' * len(node_by_uuid))})")
        args.extend(node_by_uuid)
    if ids:  # legacy rows with no uuid follow their node id, as before nodes had identities
        clauses.append(f"(node_uuid IS NULL AND node_id IN ({','.join('?' * len(ids))}))")
        args.extend(ids)
    if not clauses:
        return {}
    with closing(_connect()) as conn:
        rows = conn.execute(f"SELECT id, node_id, node_label, node_uuid FROM hazop_deviations WHERE study_id = ? AND ({' OR '.join(clauses)})",
                            args).fetchall()
    out = {}
    for dev_id, node_id, label, node_uuid in rows:
        owner = node_by_uuid.get(node_uuid) if node_uuid else None
        current_id = owner['id'] if owner else node_id
        out.setdefault(current_id, []).append({'id': dev_id,
            'nodeId': owner['id'] if owner else node_id,
            'nodeLabel': owner['label'] if owner else label,
            'nodeUuid': owner.get('nodeUuid') if owner else None})
    return out


def merge_nodes(job_id, node_ids, name='', reason='', base=None):
    """Merges nodes (first id survives). Returns (edit, document)."""
    base = base or view_base(job_id)
    document = current_document(job_id, base)
    node_ids = list(dict.fromkeys(node_ids))
    if len(node_ids) < 2:
        raise ValueError('name at least two different nodes to merge')
    missing = [i for i in node_ids if not _find(document, i)]
    if missing:
        raise ValueError(f"no node {', '.join(missing)} in this drawing's breakdown")
    pages = {next(p['pageIndex'] for p in document['pages'] if _find({'pages': [p]}, i)) for i in node_ids}
    if len(pages) > 1:
        raise ValueError('nodes on different pages cannot be merged')
    nodes = [_find(document, i) for i in node_ids]
    from ..worksheets import node_statuses
    statuses = node_statuses(job_id)
    if rejected := [n['label'] for n in nodes if statuses.get(n.get('nodeUuid')) == 'rejected']:
        raise ValueError(f"a rejected node cannot be merged: {', '.join(rejected)}")
    edit = {'id': uuid.uuid4().hex[:8], 'type': 'merge', 'nodeIds': node_ids, 'name': name.strip(), 'reason': reason.strip(),
            'fingerprints': {n['id']: fingerprint(n) for n in nodes}, 'at': jobs.now_iso(),
            'labels': [n['label'] for n in nodes]}
    if all(n.get('nodeUuid') for n in nodes):
        edit['nodeUuids'] = [n['nodeUuid'] for n in nodes]
        edit['fingerprints'] = {n['nodeUuid']: fingerprint(n) for n in nodes}
    moved = _deviations_of(job_id, nodes[1:])
    edit['movedDeviations'] = {node_id: [row['id'] for row in rows] for node_id, rows in moved.items()}
    edit['movedDeviationOwners'] = {row['id']: {key: row[key] for key in ('nodeId', 'nodeLabel', 'nodeUuid')}
                                    for rows in moved.values() for row in rows}
    previous_edits = load_edits(job_id, base)
    edits = [*previous_edits, edit]
    _save_edits(job_id, base, edits)
    document = current_document(job_id, base)
    target = _find(document, node_ids[0])
    try:
        # A legacy row (no uuid) moves to the survivor's node id but stays unattached: a person confirms its owner.
        _move_worksheets(job_id, [([row['id']], node_ids[0], target['label'], target.get('nodeUuid') if row['nodeUuid'] else None)
                                  for rows in moved.values() for row in rows])
    except BaseException:
        _save_edits(job_id, base, previous_edits)
        raise
    return edit, document


def rename_node(job_id, node_id, name, base=None):
    base = base or view_base(job_id)
    document = current_document(job_id, base)
    node = _find(document, node_id)
    if not node:
        raise ValueError(f'no node {node_id}')
    edit = {'id': uuid.uuid4().hex[:8], 'type': 'rename', 'nodeId': node_id, 'name': name.strip(),
            'fingerprints': {node_id: fingerprint(node)}, 'at': jobs.now_iso(), 'labels': [node['label']]}
    if node.get('nodeUuid'):
        edit['nodeUuid'] = node['nodeUuid']
        edit['fingerprints'] = {node['nodeUuid']: fingerprint(node)}
    _save_edits(job_id, base, [*load_edits(job_id, base), edit])
    return edit, current_document(job_id, base)


def undo_last(job_id, base=None):
    """Removes the latest edit (moving merged worksheet rows back). Returns (edit or None, document)."""
    base = base or view_base(job_id)
    edits = load_edits(job_id, base)
    if not edits:
        return None, current_document(job_id, base)
    edit = edits[-1]
    document = current_document(job_id, base)
    if edit['type'] == 'merge':
        owners = edit.get('movedDeviationOwners', {})
        original_labels = {node_id: label for node_id, label in zip(edit.get('nodeIds', []), edit.get('labels', []))}
        moves = []
        for node_id, ids in edit.get('movedDeviations', {}).items():
            for dev_id in ids:
                owner = owners.get(dev_id, {})
                moves.append(([dev_id], owner.get('nodeId', node_id),
                              owner.get('nodeLabel', original_labels.get(node_id, '')), owner.get('nodeUuid')))
        if moves:
            _move_worksheets(job_id, moves)
    # Persist the undo only after its worksheet owner changes have succeeded.
    # If JSON publication fails, repeating undo safely reapplies the same row IDs.
    _save_edits(job_id, base, edits[:-1])
    return edit, current_document(job_id, base)
