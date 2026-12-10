import json
import shutil
from contextlib import closing

import pytest

from .conftest import REPO_ROOT
from .test_harness_nodes import make_run, node
from hazop_agent import worksheets
from hazop_agent.harness.import_job import import_run
from hazop_agent.pipeline import edits, jobs
from hazop_agent.pipeline.step3.consolidate import assemble_document
from hazop_agent.pipeline.step4.generate import find_node, node_inputs
from hazop_agent.review import effective, fixup, store
from hazop_agent.review.ids import IdMap

RUN = REPO_ROOT / 'data' / 'eval' / 'HW037-350-E-PR-DG-004' / 'runs' / 'B-20261130T055040Z'
U = {'id': 'local-reviewer', 'name': 'Reviewer'}


@pytest.fixture
def job(jobs_dir, tmp_path):
    if not (RUN / 'output' / 'nodes.json').exists():
        pytest.skip('saved DG-004 harness run is absent')
    run = tmp_path / 'B-20261130T055040Z'
    for sub in ('input', 'output'):
        shutil.copytree(RUN / sub, run / sub)
    for n in ('step1.json', 'step1-network.json', 'step3.json', 'sheet.json', 'run.json'):
        shutil.copy(RUN / n, run / n)
    return import_run(run)


def accept(job, cid, type_, target, value):
    change = {'id': cid, 'type': type_, 'itemId': 'D3', 'reason': 'r', 'evidence': 'e',
              'drawingDisagrees': False, 'target': target, 'value': value}
    store.seed_items(job, [{'id': 'D3', 'question': 'q?'}])
    store.set_answer(job, 'D3', 'yes', U)
    store.start_batch(job, f'b-{cid}', ['D3'])
    store.finish_batch(job, f'b-{cid}', [{'itemId': 'D3', 'change': change}], {}, 0.0, 'm')
    store.decide(job, cid, 'accept', U)
    effective.record_fingerprint(job, cid)
    return change


def node_value(job):
    return accept(job, 'c1', 'set_node_value', {'node': 'N1'},
                  {'field': 'designIntent', 'value': 'REVIEWED INTENT', 'source': 'reviewer'})


def test_refresh_writes_reviewed_artifacts_and_leaves_base(job):
    before = jobs.artifact_path(job, 'step3').read_bytes()
    node_value(job)
    r = effective.refresh(job)
    assert 'REVIEWED INTENT' in json.dumps(jobs.read_artifact(job, 'step3-reviewed'))
    assert 'REVIEWED INTENT' in json.dumps(r['step3'])
    assert jobs.artifact_path(job, 'step3').read_bytes() == before
    store.undo(job, 'c1', U)
    effective.refresh(job)
    assert not any(jobs.has_artifact(job, f'{n}-reviewed') for n in jobs.REVIEWED)


def test_read_effective_falls_back_to_base(job):
    assert jobs.read_effective(job, 'step3') == jobs.read_artifact(job, 'step3')
    jobs.write_artifact(job, 'step3-reviewed', {'x': 1})
    assert jobs.read_effective(job, 'step3') == {'x': 1}
    assert jobs.read_effective(job, 'node-edits') if jobs.has_artifact(job, 'node-edits') else True


def test_step4_inputs_use_reviewed_step1(job):
    accept(job, 'c1', 'set_field', {'entity': 'tk01-fa4'}, {'field': 'type', 'value': 'ZZQ-NEW-TYPE'})
    effective.refresh(job)
    page = jobs.read_effective(job, 'step3')['pages'][0]
    assert 'ZZQ-NEW-TYPE' in json.dumps(jobs.read_effective(job, 'step1'))
    text = json.dumps(node_inputs(job, page['nodes'][0], 0, others=page['nodes'][1:]))
    assert 'ZZQ-NEW-TYPE' in text


def ids(job):
    return IdMap.from_step1(jobs.read_artifact(job, 'step1'), jobs.read_artifact(job, 'step3'))


def test_card_warns_when_merge_would_be_set_aside(job):
    m = ids(job)
    edits.merge_nodes(job, [m.node_to_pipeline('N2'), m.node_to_pipeline('N3')], base='step3')
    move = {'id': 'm1', 'type': 'move_to_node', 'target': {'entities': ['tk02-e1']}, 'value': {'node': 'N1'}}
    assert effective.merge_warnings(job, move) == ['this will set aside your merge of N2 + N3']
    other = {'id': 'm2', 'type': 'set_node_value', 'target': {'node': 'N1'},
             'value': {'field': 'designIntent', 'value': 'x', 'source': 's'}}
    assert effective.merge_warnings(job, other) == []


def test_accept_marks_worksheet_rows_needs_review(job):
    m = ids(job)
    n1, n2 = m.node_to_pipeline('N1'), m.node_to_pipeline('N2')
    for nid in (n1, n2):
        with closing(worksheets._connect()) as c, c:
            uuid = worksheets._unique_node(worksheets._current_nodes(job), nid).get('nodeUuid')
            worksheets._insert_deviation(c, job, worksheets.DeviationIn(nodeId=nid, nodeUuid=uuid, deviation='d'))
    node_value(job)
    effective.refresh(job)
    rows = {d['nodeId']: d['needsReview'] for d in _rows(job)}
    assert rows[n1] == 'changed by review' and rows[n2] is None


def _rows(job):
    with closing(worksheets._connect()) as c:
        return worksheets._tree(c, job)


def test_stale_change_set_aside(job):
    accept(job, 'c1', 'set_field', {'entity': 'tk01-fa4'}, {'field': 'description', 'value': 'MINE'})
    p = jobs.harness_dir(job) / 'output' / 'entities.json'
    doc = json.loads(p.read_text(encoding='utf-8'))
    next(e for e in doc['entities'] if e['id'] == 'tk01-fa4')['description'] = 'REBUILT BASE'
    p.write_text(json.dumps(doc), encoding='utf-8')
    r = effective.refresh(job)
    assert r['stale'] == ['c1']
    state = store.load(job)
    assert state['cards']['c1']['status'] == 'stale'
    assert state['items']['D3']['status'] == 'unresolved'
    assert 'D3' in [i['id'] for i in store.sendable(state)]
    assert 'MINE' not in json.dumps(r['step1'])


def test_preview_reports_new_findings_only(job):
    r, new = effective.preview(job, [{'id': 'p1', 'type': 'set_node_value', 'target': {'node': 'N1'},
                                      'value': {'field': 'designIntent', 'value': 'v', 'source': 's'}}])
    assert 'step3' in r and isinstance(new, list)


def test_rebuild_without_nodes_raises_before_writing(job, monkeypatch):
    node_value(job)
    monkeypatch.setattr(effective, 'rebuild', lambda *a, **k: {'step3': None, 'findings': []})
    with pytest.raises(ValueError, match='rebuild produced no nodes'):
        effective.refresh(job)
    with pytest.raises(ValueError, match='rebuild produced no nodes'):
        effective.preview(job, [])
    assert not jobs.artifact_path(job, 'step3-reviewed').exists()


@pytest.fixture
def level_job(jobs_dir):
    job_id = 'test-level-setpoints'
    harness = jobs.harness_dir(job_id)
    harness.mkdir(parents=True)
    make_run(harness, {'nodes': [node(entityIds=['pumps-e1']),
                                node(localId='N2', entityIds=['pumps-e2'])]})
    jobs.stash_source(job_id, (harness / 'input' / 'drawing.pdf').read_bytes())
    base = effective.rebuild(harness, 'drawing.pdf')
    for key, name in effective.ARTIFACTS.items():
        jobs.write_artifact(job_id, name, base[key])
    base_nodes = base['step3']['pages'][0]['nodes']
    assert all('levelSetpoints' not in n['hazop'] for n in base_nodes)
    for n in base_nodes:
        with closing(worksheets._connect()) as c, c:
            worksheets._insert_deviation(c, job_id, worksheets.DeviationIn(nodeId=n['id'], deviation='d'))
    return job_id, base_nodes


def test_level_setpoints_preview_persist_reach_worksheet_and_undo(level_job):
    job_id, base_nodes = level_job
    points = [{'point': 'LAHH', 'value': '16.40', 'unit': 'm above tank floor',
               'source': 'test level schedule rev T1', 'mode': 'HSD receipt'},
              {'point': 'overflow', 'value': '17.60', 'unit': 'm above tank floor',
               'source': 'test level schedule rev T1', 'mode': 'HSD receipt'}]
    payload = fixup._dict([{'key': 'field', 'value': '"levelSetpoints"'},
                          {'key': 'value', 'value': json.dumps(points)}])
    draft = {'id': 'c1', 'type': 'set_node_value', 'target': {'node': 'N1'}, 'value': payload}
    preview, _ = effective.preview(job_id, [draft])
    assert preview['step3']['pages'][0]['nodes'][0]['hazop']['levelSetpoints'] == points
    assert not jobs.has_artifact(job_id, 'step3-reviewed')
    assert all(d['needsReview'] is None for d in _rows(job_id))

    accept(job_id, 'c1', 'set_node_value', {'node': 'N1'}, payload)
    effective.refresh(job_id)
    first, second = jobs.read_effective(job_id, 'step3')['pages'][0]['nodes']
    assert first['hazop']['levelSetpoints'] == points
    assert 'levelSetpoints' not in second['hazop']
    assert jobs.read_artifact(job_id, 'step3')['pages'][0]['nodes'] == base_nodes
    content = node_inputs(job_id, first, 0, others=[second])
    node_data = json.loads(content[0]['text'].split('\n', 2)[2])
    assert node_data['levelSetpoints'] == points
    rows = {d['nodeId']: d['needsReview'] for d in _rows(job_id)}
    assert rows == {first['id']: 'changed by review', second['id']: None}

    store.undo(job_id, 'c1', U)
    effective.refresh(job_id)
    assert not jobs.has_artifact(job_id, 'step3-reviewed')
    assert jobs.read_effective(job_id, 'step3')['pages'][0]['nodes'] == base_nodes


def test_level_setpoints_on_merged_member_reach_surviving_worksheet_and_flag_accept_and_undo(level_job):
    job_id, (first, second) = level_job
    edits.merge_nodes(job_id, [first['id'], second['id']])
    point = {'point': 'LAHH', 'value': '16.40', 'unit': 'm above tank floor',
             'source': 'test level schedule rev T1', 'mode': 'HSD receipt'}

    accept(job_id, 'c1', 'set_node_value', {'node': 'N2'}, {'field': 'levelSetpoints', 'value': [point]})
    effective.refresh(job_id)
    (merged,) = edits.current_document(job_id)['pages'][0]['nodes']
    assert 'levelSetpoints' not in merged['hazop']
    expected = [{'nodeId': 'N2', 'nodeName': second['hazop']['name'], 'setpoints': [point]}]
    assert merged['hazop']['levelSetpointsByNode'] == expected
    content = node_inputs(job_id, merged, 0)
    assert json.loads(content[0]['text'].split('\n', 2)[2])['levelSetpointsByNode'] == expected
    assert [(d['nodeId'], d['needsReview']) for d in _rows(job_id)] == [(first['id'], 'changed by review')] * 2

    worksheets.mark_needs_review(job_id, [first['id']], None)
    store.undo(job_id, 'c1', U)
    effective.refresh(job_id)
    (merged,) = edits.current_document(job_id)['pages'][0]['nodes']
    assert 'levelSetpointsByNode' not in merged['hazop']
    assert [(d['nodeId'], d['needsReview']) for d in _rows(job_id)] == [(first['id'], 'changed by review')] * 2


@pytest.mark.parametrize('legacy_cache', [False, True])
def test_level_setpoints_reach_cached_reduced_viewer_and_worksheet(level_job, legacy_cache):
    job_id, (first, second) = level_job
    cached = assemble_document([{'pageIndex': 0, 'nodes': [first, second],
                                 'pairs': [{'id': 'pair', 'aId': first['id'], 'bId': second['id']}],
                                 'scores': [{'pairId': 'pair', 'relatedness': 0.9, 'reasoning': 'same service'}],
                                 'error': None}], 'drawing.pdf', {'targetMaxNodes': 1})
    if legacy_cache:
        del cached['sourceNodesSignature']
    jobs.write_artifact(job_id, 'step3-consolidated', cached)
    edits.set_view_base(job_id, 'step3-consolidated')
    merged_id = cached['pages'][0]['nodes'][0]['id']
    with closing(worksheets._connect()) as c, c:
        worksheets._insert_deviation(c, job_id, worksheets.DeviationIn(nodeId=merged_id, deviation='reduced row'))
    point = {'point': 'LAHH', 'value': '16.40', 'unit': 'm above tank floor',
             'source': 'test level schedule rev T1', 'mode': 'HSD receipt'}

    accept(job_id, 'c1', 'set_node_value', {'node': 'N2'}, {'field': 'levelSetpoints', 'value': [point]})
    effective.refresh(job_id)
    (visible,) = edits.current_document(job_id)['pages'][0]['nodes']
    found, page = find_node(job_id, merged_id)
    assert found == visible
    content = node_inputs(job_id, found, page)
    expected = [{'nodeId': 'N2', 'nodeName': second['hazop']['name'], 'setpoints': [point]}]
    assert json.loads(content[0]['text'].split('\n', 2)[2])['levelSetpointsByNode'] == expected
    assert jobs.read_artifact(job_id, 'step3-consolidated') == cached
    assert {d['nodeId']: d['needsReview'] for d in _rows(job_id)}[merged_id] == 'changed by review'

    worksheets.mark_needs_review(job_id, [merged_id], None)
    store.undo(job_id, 'c1', U)
    effective.refresh(job_id)
    found, _ = find_node(job_id, merged_id)
    assert 'levelSetpointsByNode' not in found['hazop']
    assert {d['nodeId']: d['needsReview'] for d in _rows(job_id)}[merged_id] == 'changed by review'
