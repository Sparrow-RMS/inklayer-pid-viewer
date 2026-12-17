"""Persistent node identities: stable across re-assignment, new when membership changes."""
from uuid import UUID

from hazop_agent import node_identity
from hazop_agent.graph.nodes import _stable

JOB = 'pid-identity-test'


def _entity(eid, x):
    # Distinct bbox per entity, so each node has unique physical provenance.
    return {'id': eid, 'category': 'equipment', 'tag': eid.upper(),
            'bbox': {'x': x, 'y': 0.2, 'width': 0.05, 'height': 0.05}}


def _step1(n):
    return {'pages': [{'pageIndex': 0, 'entities': [_entity(f'e{i}', 0.1 * i) for i in range(1, n + 1)]}]}


def _step3(n, *, entity_ids=None):
    entity_ids = entity_ids or {i: [f'e{i}'] for i in range(1, n + 1)}
    return {'pages': [{'pageIndex': 0, 'nodes': [
        {'id': f'p0-node-{i}', 'label': f'N{i}', 'entityIds': entity_ids[i]} for i in range(1, n + 1)]}]}


def _uuids(document):
    return [n['nodeUuid'] for n in document['pages'][0]['nodes']]


def test_every_node_gets_a_v4_uuid_and_resolve_returns_the_same(jobs_dir):
    step1, step3 = _step1(2), _step3(2)

    assigned = node_identity.assign_node_uuids(JOB, step3, step1=step1)

    uuids = _uuids(assigned)
    assert len(set(uuids)) == 2 and all(UUID(u).version == 4 for u in uuids)
    assert _uuids(node_identity.resolve_node_uuids(JOB, step3, step1=step1)) == uuids


def test_reassigning_keeps_uuids(jobs_dir):
    step1, step3 = _step1(2), _step3(2)
    first = node_identity.assign_node_uuids(JOB, step3, step1=step1)

    again = node_identity.assign_node_uuids(JOB, first, step1=step1, allow_exact_record=True)

    assert _uuids(again) == _uuids(first)


def test_changing_one_nodes_entities_keeps_the_other_uuid(jobs_dir):
    step1 = _step1(3)
    first = node_identity.assign_node_uuids(JOB, _step3(2), step1=step1)

    changed = node_identity.assign_node_uuids(JOB, _step3(2, entity_ids={1: ['e1'], 2: ['e2', 'e3']}), step1=step1)

    assert _uuids(changed)[0] == _uuids(first)[0]
    assert _uuids(changed)[1] != _uuids(first)[1]


def test_reduced_nodes_pass_singletons_through_and_group_the_rest(jobs_dir):
    step1 = _step1(3)
    base = node_identity.assign_node_uuids(JOB, _step3(3), step1=step1)
    base_uuids = _uuids(base)
    reduced = {'pages': [{'pageIndex': 0, 'nodes': [
        {'id': 'p0-node-1', 'subNodeIds': ['p0-node-1']},
        {'id': 'p0-node-2', 'subNodeIds': ['p0-node-2', 'p0-node-3']}]}]}

    result = node_identity.assign_reduced_node_uuids(JOB, reduced, base_document=base, step1=step1)

    single, group = result['pages'][0]['nodes']
    assert single['nodeUuid'] == base_uuids[0]
    assert group['nodeUuid'] not in base_uuids and UUID(group['nodeUuid']).version == 4
    assert group['memberNodeUuids'] == base_uuids[1:]


def test_stable_ignores_identity_fields():
    plain = {'pages': [{'nodes': [{'id': 'n1'}]}]}
    decorated = {'nodeIdentityJobId': 'j', 'generatedAt': 'now', 'pages': [{'nodes': [
        {'id': 'n1', 'nodeUuid': 'u', 'memberNodeUuids': ['a', 'b']}]}]}

    assert _stable(decorated) == _stable(plain)
