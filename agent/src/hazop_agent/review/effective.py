"""The effective result: the job's base harness output with the reviewer-accepted changes applied.

Accepted changes are replayed in accept order on the base (`harness/output`), rebuilt into the four
`*-reviewed` artifacts (jobs.read_effective prefers them); the originals are never modified.
"""
import hashlib
import json
import shutil
from collections import Counter

from ..pipeline import edits, jobs
from .changes import apply_change, touched
from .ids import IdMap
from .rebuild import Rebuilt, materialize, rebuild
from . import store

KEYS = ('entities', 'interlocks', 'nodes')
ARTIFACTS = {'step1': 'step1', 'network': 'step1-network', 'sheet': 'step1b-sheet', 'step3': 'step3'}


def _base(job_id):
    out = jobs.harness_dir(job_id) / 'output'
    return {k: json.loads((out / f'{k}.json').read_text(encoding='utf-8')) for k in KEYS}


def fingerprint(outputs, change):
    """sha256 (12 hex) of the entities, nodes and interlock rows the change touches."""
    t = touched(change)
    rows = [[e for e in outputs['entities']['entities'] if e['id'] in t],
            [n for n in outputs['nodes']['nodes'] if n['localId'] in t],
            [r for r in outputs['interlocks']['interlocks'] if r.get('ref') in t]]
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:12]


def _uuid_local_id(job_id, outputs, node_uuid):
    """Resolve a card's immutable node target to the current harness address."""
    from ..node_identity import has_harness_node_aliases, resolve_harness_local_id
    has_aliases = has_harness_node_aliases(job_id)
    local_id = resolve_harness_local_id(job_id, 0, node_uuid)
    if local_id:
        counts = Counter(n.get('localId') for n in outputs['nodes']['nodes'])
        return local_id if counts[local_id] == 1 else None
    if not has_aliases and jobs.has_artifact(job_id, 'step3'):
        from ..node_identity import resolve_node_uuids
        published = resolve_node_uuids(job_id, jobs.read_artifact(job_id, 'step3'), allow_exact_record=True)
        candidates = [(node.get('hazop') or {}).get('localId') for page in published.get('pages', [])
                      for node in page.get('nodes') or [] if node.get('nodeUuid') == node_uuid]
        candidates = [local for local in candidates if local]
        if len(candidates) == 1:
            counts = Counter(n.get('localId') for n in outputs['nodes']['nodes'])
            return candidates[0] if counts[candidates[0]] == 1 else None
    return None


def _local_node_uuid(job_id, local_id):
    from ..node_identity import has_harness_node_aliases, resolve_harness_node_alias
    if has_harness_node_aliases(job_id):
        return resolve_harness_node_alias(job_id, 0, local_id)
    if jobs.has_artifact(job_id, 'step3'):
        from ..node_identity import resolve_node_uuids
        published = resolve_node_uuids(job_id, jobs.read_artifact(job_id, 'step3'), allow_exact_record=True)
        matches = [node.get('nodeUuid') for page in published.get('pages', []) for node in page.get('nodes') or []
                   if (node.get('hazop') or {}).get('localId') == local_id]
        matches = [value for value in matches if value]
        return matches[0] if len(matches) == 1 else None
    return None


def _card_change(job_id, outputs, card):
    """Rebase node-address fields from a review card's persistent UUID metadata.

    Legacy cards without UUID metadata keep their original immutable local IDs.
    A card with a resolved UUID must still address exactly one current node.
    """
    change = card['change']
    if card.get('nodeTargetsResolved') is False:
        return None
    if 'targetNodeUuids' not in card:
        return change
    targets = card.get('targetNodeUuids') or []
    if not targets:
        return None
    if len(targets) != 1:
        return None
    if targets[0] not in set(card.get('affectedNodeUuids') or []):
        return None
    local_id = _uuid_local_id(job_id, outputs, targets[0])
    if not local_id:
        return None
    change = json.loads(json.dumps(change))
    kind = change.get('type')
    if kind == 'move_to_node':
        moving = set((change.get('target') or {}).get('entities') or [])
        current_nodes = outputs['nodes']['nodes']
        source_ids = [node.get('localId') for node in current_nodes
                      if node.get('localId') != local_id and moving.intersection(node.get('entityIds') or [])]
        source_uuids = [_local_node_uuid(job_id, source_id) for source_id in source_ids]
        recorded = set(card.get('affectedNodeUuids') or [])
        actual = set(source_uuids) | {targets[0]}
        if any(not value for value in source_uuids) or actual != recorded:
            return None
        change['value']['node'] = local_id
    elif kind == 'set_node_value' or kind == 'set_node_interlocks' or (
        kind == 'add_flag' and 'entity' not in (change.get('target') or {})
    ):
        change['target']['node'] = local_id
    else:
        return None
    return change


def _walk(job_id, state, upto=None):
    """(outputs, stale ids): the base with each accepted change applied in order. A change whose
    fingerprint no longer matches is marked stale on its card and skipped. Stops before `upto`."""
    outputs, stale = _base(job_id), []
    for change in store.accepted_changes(state):
        if change['id'] == upto:
            break
        card = state['cards'][change['id']]
        applied = _card_change(job_id, outputs, card)
        if applied is None or card.get('fingerprint') not in (None, fingerprint(outputs, applied)):
            store.set_stale(state, card)
            stale.append(change['id'])
            continue
        outputs = apply_change(outputs, applied)
    return outputs, stale


def effective_outputs(job_id):
    return _walk(job_id, store.load(job_id))[0]


def record_fingerprint(job_id, change_id):
    """Call right after an accept: stores the fingerprint of what the change touched when accepted."""
    state = store.load(job_id)
    outputs, _ = _walk(job_id, state, upto=change_id)
    card = state['cards'][change_id]
    applied = _card_change(job_id, outputs, card)
    if applied is None:
        store.set_stale(state, card)
    else:
        card['fingerprint'] = fingerprint(outputs, applied)
    store.save(job_id, state)


def _rebuild(job_id, outputs, name) -> Rebuilt:
    work = jobs.job_dir(job_id) / 'review' / name
    shutil.rmtree(work, ignore_errors=True)
    rebuilt = rebuild(materialize(job_id, outputs, work), jobs.read_manifest(job_id).get('fileName') or 'drawing.pdf')
    if rebuilt['step3'] is None:  # raised before refresh writes anything
        raise ValueError('rebuild produced no nodes')
    # A review rebuild can move entity membership, so physical-membership
    # matching alone is not the source of identity here. Review changes retain
    # the immutable imported node IDs; project their already-published UUIDs
    # onto that same node in this read-only preview/rebuild.
    from collections import Counter
    from ..node_identity import resolve_harness_node_alias
    pages = []
    for page in rebuilt['step3'].get('pages', []):
        counts = Counter((node.get('hazop') or {}).get('localId') for node in page.get('nodes', []))
        nodes = []
        for node in page.get('nodes', []):
            local_id = (node.get('hazop') or {}).get('localId')
            if local_id and counts[local_id] == 1:
                node_uuid = resolve_harness_node_alias(job_id, page['pageIndex'], local_id)
                if node_uuid:
                    node = {**node, 'nodeUuid': node_uuid}
            nodes.append(node)
        pages.append({**page, 'nodes': nodes})
    rebuilt['step3'] = {**rebuilt['step3'], 'pages': pages}
    return rebuilt


def _nodes(step3):
    return {(n.get('nodeUuid') or f"legacy:{n['id']}"): json.dumps(n, sort_keys=True)
            for p in step3['pages'] for n in p['nodes']}


def refresh(job_id) -> dict:
    state = store.load(job_id)
    outputs, stale = _walk(job_id, state)
    rebuilt = _rebuild(job_id, outputs, 'effective')
    bases = [base for base in edits.BASES if jobs.has_artifact(job_id, base)]
    before = {base: _nodes(edits.current_document(job_id, base)) for base in bases}
    if any(c['status'] == 'accepted' for c in state['cards'].values()):
        for key, art in ARTIFACTS.items():
            jobs.write_artifact(job_id, f'{art}-reviewed', rebuilt[key])
    else:
        for art in jobs.REVIEWED:
            jobs.artifact_path(job_id, f'{art}-reviewed').unlink(missing_ok=True)
    if stale:
        store.save(job_id, state)
    changed_owners, changed_legacy = set(), set()
    for base in bases:
        after = _nodes(edits.current_document(job_id, base))
        changed = {identity for identity in before[base].keys() | after.keys()
                   if before[base].get(identity) != after.get(identity)}
        changed_owners.update(identity for identity in changed if not identity.startswith('legacy:'))
        changed_legacy.update(identity.removeprefix('legacy:') for identity in changed if identity.startswith('legacy:'))
    from ..worksheets import mark_needs_review
    mark_needs_review(job_id, sorted(changed_legacy), 'changed by review', node_uuids=sorted(changed_owners))
    return {**rebuilt, 'stale': stale}


def current_findings(job_id):
    """The finding texts of the current effective result: the baseline a preview is compared with."""
    return {f['text'] for f in _rebuild(job_id, effective_outputs(job_id), 'preview-current')['findings']}


def preview(job_id, changes, baseline=None):
    """(Rebuilt with the changes applied on the effective outputs, findings not in the current result).
    Pass `baseline` (from current_findings) to preview many changes against one rebuild of the current result."""
    outputs = effective_outputs(job_id)
    for item in changes:
        c = _card_change(job_id, outputs, item) if isinstance(item, dict) and 'change' in item else item
        if c is None:
            raise ValueError('a selected review card no longer resolves to its persistent node')
        outputs = apply_change(outputs, c)
    have = current_findings(job_id) if baseline is None else baseline
    rebuilt = _rebuild(job_id, outputs, 'preview')
    return rebuilt, [f for f in rebuilt['findings'] if f['text'] not in have]


def merge_warnings(job_id, change):
    """One warning per node-edits merge that holds a node whose entity set the change would alter."""
    now = effective_outputs(job_id)
    new = apply_change(now, change)
    sets = lambda o: {n['localId']: set(n['entityIds']) for n in o['nodes']['nodes']}  # noqa: E731
    a, b = sets(now), sets(new)
    changed = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    m = IdMap.from_step1(jobs.read_effective(job_id, 'step1'), jobs.read_effective(job_id, 'step3'))
    out = []
    for e in edits.load_edits(job_id, edits.view_base(job_id)):
        if e.get('type') != 'merge':
            continue
        labels = [m.node_to_local(i) or i for i in e['nodeIds']]
        if changed & set(labels):
            out.append(f"this will set aside your merge of {' + '.join(labels)}")
    return out
