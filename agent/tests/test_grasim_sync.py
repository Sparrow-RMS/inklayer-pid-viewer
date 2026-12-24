"""The push to Grasim (grasim/sync.py) against an in-memory Grasim."""
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from hazop_agent import node_identity, worksheets
from hazop_agent.grasim import sync
from hazop_agent.grasim.client import GrasimError
from hazop_agent.pipeline import edits, jobs
from hazop_agent.server import app

from .fake_grasim import LOST, FakeGrasim, built
from .test_edits_and_chat import JOB, _node

client = TestClient(app)
H = '/agent/hazop'


STEP1 = {'pages': [{'pageIndex': 0, 'entities': [
    {'id': e, 'category': 'equipment', 'tag': e.upper(), 'bbox': {'x': 0.1 * i, 'y': 0.2, 'width': 0.05, 'height': 0.05}} for i, e in enumerate('abcd', 1)]}]}


def decide(node_uuid, status):
    worksheets.set_node_status(JOB, node_uuid, worksheets.NodeStatusIn(status=status))


def publish(*nodes, accept=True):
    """Saves these nodes as the Workflow does, each with a lasting identity; then a person accepts them."""
    jobs.write_artifact(JOB, 'step1', STEP1)
    node_identity.assign_node_uuids(JOB, {'pages': [{'pageIndex': 0, 'nodes': list(nodes)}]}, step1=STEP1,
                                    publish=lambda d: jobs.write_artifact(JOB, 'step3', d))
    if accept:
        for node in worksheets._current_nodes(JOB):
            decide(node['nodeUuid'], 'accepted')


@pytest.fixture
def grasim(jobs_dir):
    """A drawing with nodes N1 and N2, linked to Hazop 7; nothing pushed yet."""
    jobs.ensure_job(JOB, fileName='pid-sample.pdf')
    publish(_node(1, ['a']), _node(2, ['b']))
    with closing(sync._connect()) as conn, conn:
        conn.execute("INSERT INTO grasim_studies (study_id, hazop_id, revision_id) VALUES (?, 7, 70)", (JOB,))
    return FakeGrasim()


def push(fake):
    return sync.sync(JOB, fake)


def uuid_of(node_id):
    return next(n['nodeUuid'] for p in edits.current_document(JOB)['pages'] for n in p['nodes'] if n['id'] == node_id)


def deviation(node='p0-node-1', **fields):
    body = {'nodeId': node, 'nodeUuid': uuid_of(node), 'parameter': 'Flow', 'guideword': 'NO', 'deviation': f'no flow {node}', 'causes': [
        {'text': 'valve closed', 'consequences': [{'text': 'pump damage', 'severity': 4, 'likelihood': 3, 'recommendations': [{'text': 'add a trip'}]}]}], **fields}
    r = client.post(f'{H}/studies/{JOB}/deviations', json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_the_first_push_creates_everything_and_the_second_does_nothing(grasim):
    d = deviation()
    assert push(grasim) == []
    assert grasim.texts('node') == ['Tank 1', 'Tank 2']
    (dev,), (cause,), (rec,) = (list(grasim.rows[k].values()) for k in ('deviation', 'cause', 'recommendation'))
    assert (dev['deviation'], dev['hazopParameterId'], dev['hazopGuidewordId']) == ('no flow p0-node-1', 1, 11)
    assert (cause['consequences'], cause['severity'], cause['probability']) == ('1. pump damage', 4, 3)
    assert (rec['residualSeverity'], rec['residualProbability']) == (4, 3) and 'Placeholder' in rec['remarks']
    grasim.writes()
    assert push(grasim) == [] and grasim.writes() == []
    assert client.patch(f"{H}/causes/{d['causes'][0]['id']}", json={'text': 'valve stuck'}).status_code == 200
    push(grasim)
    assert grasim.writes() == [('update', 'cause')] and grasim.texts('cause') == ['valve stuck']


def test_a_rerun_with_the_same_nodes_updates_and_never_adds(grasim):
    push(grasim)
    grasim.writes()
    changed = _node(2, ['b'])
    changed['hazop']['designIntent'] = 'store more'
    publish(_node(1, ['a']), changed)
    push(grasim)
    assert grasim.writes() == [('update', 'node')] and len(grasim.rows['node']) == 2


def test_a_merge_moves_the_rows_before_the_old_node_is_deleted_and_undo_brings_it_back(grasim):
    deviation('p0-node-1')
    deviation('p0-node-2')
    push(grasim)
    grasim.writes()
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'], 'Both tanks')
    assert push(grasim) == []
    writes = grasim.writes()
    assert writes.index(('delete', 'node')) == len(writes) - 1 and writes.count(('delete', 'node')) == 1
    assert grasim.texts('node') == ['Both tanks'] and grasim.texts('deviation') == ['no flow p0-node-1', 'no flow p0-node-2']
    assert len(grasim.rows['recommendation']) == 2
    edits.undo_last(JOB)
    push(grasim)
    assert grasim.texts('node') == ['Tank 1', 'Tank 2'] and len(grasim.rows['deviation']) == 2
    assert len({r['_parent'] for r in grasim.rows['deviation'].values()}) == 2


def test_a_merge_whose_rows_grasim_refuses_does_not_delete_the_old_node(grasim):
    deviation('p0-node-2')
    push(grasim)
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    grasim.fail['create', 'deviation'] = GrasimError('Grasim answered 422: no', 422)
    held = push(grasim)
    assert [h['reason'] for h in held] == ['Grasim answered 422: no']
    assert len(grasim.rows['node']) == 2 and len(grasim.rows['deviation']) == 1
    del grasim.fail['create', 'deviation']
    assert push(grasim) == []
    assert len(grasim.rows['node']) == 1 and len(grasim.rows['deviation']) == 1


@pytest.mark.parametrize('kind', ['node', 'deviation', 'cause', 'recommendation'])
def test_a_create_whose_answer_was_lost_is_not_repeated(grasim, kind):
    deviation()
    grasim.add('node', description='Tank 1', designIntent='made by hand before we came')
    grasim.fail['create', kind] = LOST
    with pytest.raises(GrasimError):
        push(grasim)
    assert push(grasim) == []
    assert len(grasim.rows['node']) == 3 and len(grasim.rows[kind]) == (3 if kind == 'node' else 1)
    assert [r['designIntent'] for r in grasim.rows['node'].values()].count('made by hand before we came') == 1
    assert [r['deviation'] for r in grasim.rows['deviation'].values()] == ['no flow p0-node-1']


def test_an_outage_stops_the_push_and_the_next_one_continues(grasim):
    deviation()
    grasim.fail['create', 'cause'] = GrasimError('Grasim answered 503', 503)
    with pytest.raises(GrasimError):
        push(grasim)
    grasim.fail.clear()
    grasim.writes()
    push(grasim)
    assert ('create', 'node') not in grasim.writes() and len(grasim.rows['recommendation']) == 1


def test_a_held_row_already_in_grasim_stays_there(grasim):
    d = deviation()
    push(grasim)
    client.patch(f"{H}/deviations/{d['id']}", json={'parameter': 'Colour'})
    (held,) = push(grasim)
    assert held == {'kind': 'deviation', 'id': d['id'], 'label': 'no flow p0-node-1', 'reason': 'Grasim has no parameter "Colour"'}
    assert len(grasim.rows['deviation']) == 1 and len(grasim.rows['cause']) == 1


def test_rows_people_added_in_grasim_are_never_deleted(grasim):
    d = deviation()
    push(grasim)
    (dev,) = grasim.rows['deviation']
    grasim.add('node', description='theirs', designIntent='x')
    grasim.add('cause', dev, description='their cause')
    client.delete(f"{H}/deviations/{d['id']}")
    (held,) = push(grasim)
    # ours under it is gone, theirs and the deviation that holds it stay
    assert 'someone added rows under it' in held['reason']
    assert grasim.texts('cause') == ['their cause'] and len(grasim.rows['node']) == 3


def test_what_someone_corrected_in_grasim_is_not_reset(grasim):
    d = deviation()
    push(grasim)
    (cause,), (rec,) = grasim.rows['cause'].values(), grasim.rows['recommendation'].values()
    cause['consequences'] = 'edited in Grasim'
    rec.update(targetDate='2027-01-31T00:00:00', residualSeverity=1)
    q = d['causes'][0]['consequences'][0]
    client.patch(f"{H}/consequences/{q['id']}", json={'likelihood': 5})
    client.patch(f"{H}/recommendations/{q['recommendations'][0]['id']}", json={'text': 'add a trip and alarm'})
    push(grasim)
    assert (cause['probability'], cause['consequences']) == (5, 'edited in Grasim')
    assert (rec['description'], rec['targetDate'], rec['residualSeverity'], rec['residualProbability']) == ('add a trip and alarm', '2027-01-31T00:00:00', 1, 5)


def test_a_node_that_left_the_breakdown_with_its_worksheet_is_held_not_deleted(grasim, monkeypatch):
    deviation('p0-node-2')
    push(grasim)
    kept = [n for n in sync._nodes(JOB)[0] if n['id'] == 'p0-node-1']
    monkeypatch.setattr(sync, '_nodes', lambda study: (kept, True))
    (held,) = push(grasim)
    assert 'still has worksheet rows here' in held['reason'] and len(grasim.rows['node']) == 2
    monkeypatch.setattr(sync, '_nodes', lambda study: ([], False))
    assert len(push(grasim)) == 2 and len(grasim.rows['node']) == 2  # a failed page deletes nothing


def test_nodes_that_lose_their_identity_are_not_deleted(grasim, monkeypatch):
    push(grasim)
    document = edits.current_document(JOB)
    for node in document['pages'][0]['nodes']:
        del node['nodeUuid']
    monkeypatch.setattr(edits, 'current_document', lambda *a: document)
    push(grasim)
    assert len(grasim.rows['node']) == 2


def test_no_results_or_another_revision_changes_nothing(grasim, monkeypatch):
    push(grasim)
    grasim.writes()
    grasim.revision = {'id': 71, 'name': 'Rev-02', 'status': 'Draft'}
    with pytest.raises(GrasimError, match='another revision'):
        push(grasim)
    grasim.revision = {'id': 70, 'name': 'Rev-01', 'status': 'Published'}
    with pytest.raises(GrasimError, match='Published'):
        push(grasim)
    jobs.artifact_path(JOB, 'step3').unlink()
    assert push(grasim) == [] and grasim.writes() == []


def test_the_drawing_and_the_study_documents_are_attached_once(grasim):
    jobs.stash_source(JOB, b'%PDF-1')
    doc = client.post(f'{H}/studies/{JOB}/documents', params={'docType': 'pfd', 'fileName': 'pfd.pdf'}, content=b'pfd').json()
    push(grasim)
    push(grasim)
    assert sorted(grasim.files.values()) == [('pfd.pdf', b'pfd', 'ReferenceDocument'), ('pid-sample.pdf', b'%PDF-1', 'PidDrawing')]
    grasim.fail['create', 'file'] = GrasimError('Grasim answered 413', 413)
    client.post(f'{H}/studies/{JOB}/documents', params={'docType': 'layout', 'fileName': 'big.dwg'}, content=b'x')
    client.delete(f"{H}/documents/{doc['id']}")
    (held,) = push(grasim)
    assert (held['kind'], held['label']) == ('file', 'big.dwg') and [f[0] for f in grasim.files.values()] == ['pid-sample.pdf']


def node_of(grasim, name='Tank 1'):
    return next(g for g, r in grasim.rows['node'].items() if r['description'] == name)


def lose(grasim, kind, how=LOST):
    grasim.fail['create', kind] = how
    with pytest.raises(GrasimError):
        push(grasim)
    grasim.fail.clear()


def test_a_persons_row_with_the_same_text_is_not_taken_for_ours(grasim):
    push(grasim)
    d = deviation()
    lose(grasim, 'deviation', GrasimError('Grasim could not be reached. Try again.'))  # it was never made
    theirs = grasim.add('deviation', node_of(grasim), description='no flow p0-node-1', deviation='typed by a person')
    push(grasim)
    assert theirs['deviation'] == 'typed by a person' and len(grasim.rows['deviation']) == 2
    client.delete(f"{H}/deviations/{d['id']}")
    push(grasim)
    assert list(grasim.rows['deviation'].values()) == [theirs]


@pytest.mark.parametrize('adopted_first', [False, True])
def test_a_row_matched_only_by_its_contents_is_never_deleted(grasim, adopted_first):
    push(grasim)
    d = deviation()
    lose(grasim, 'deviation')
    if adopted_first:
        push(grasim)
    client.delete(f"{H}/deviations/{d['id']}")
    held = push(grasim)
    assert len(grasim.rows['deviation']) == 1 and any('matched' in h['reason'] for h in held)


def correct_in_grasim(grasim):
    """A person changes values of the one cause and recommendation in Grasim."""
    (cause,), (rec,) = grasim.rows['cause'].values(), grasim.rows['recommendation'].values()
    cause['consequences'] = 'corrected in Grasim'
    rec.update(targetDate='2027-01-15T00:00:00', responsibleUserId=5, residualSeverity=1)


def corrections(grasim):
    (cause,), (rec,) = grasim.rows['cause'].values(), grasim.rows['recommendation'].values()
    return cause['consequences'], rec['targetDate'], rec['responsibleUserId'], rec['residualSeverity']


@pytest.mark.parametrize('lost', [None, 'cause', 'recommendation'])
def test_a_moved_row_takes_what_was_set_in_grasim_with_it(grasim, lost):
    deviation('p0-node-2')
    push(grasim)
    correct_in_grasim(grasim)
    (grasim.rows['deviation'][next(iter(grasim.rows['deviation']))])['deviation'] = 'reworded in Grasim'
    set_in_grasim = corrections(grasim)

    def check():
        assert corrections(grasim) == set_in_grasim
        assert [r['deviation'] for r in grasim.rows['deviation'].values()] == ['reworded in Grasim']
        assert len(grasim.rows['node']) == len(sync._nodes(JOB)[0])

    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    if lost:
        lose(grasim, lost)
    assert push(grasim) == [] and push(grasim) == []
    check()
    edits.undo_last(JOB)
    held = push(grasim)
    push(grasim)
    if not lost:
        assert held == []
        check()
    else:  # the copy found after the lost create is never deleted: it stays, listed, beside the one moved back
        assert any('matched' in h['reason'] for h in held) and len(grasim.rows[lost]) == 2
        for field, value in (('consequences', 'corrected in Grasim'),) if lost == 'cause' else (('targetDate', '2027-01-15T00:00:00'), ('responsibleUserId', 5)):
            assert [r[field] for r in grasim.rows[lost].values()] == [value, value]


def test_a_row_grasim_tracks_something_on_is_not_moved(grasim):
    deviation('p0-node-2')
    push(grasim)
    (rec,) = grasim.rows['recommendation'].values()
    rec['capa'] = {'id': 1}
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    held = push(grasim)
    assert [(h['kind'], 'CAPA' in h['reason']) for h in held] == [('deviation', True)]
    assert [len(grasim.rows[k]) for k in sync.KINDS] == [2, 1, 1, 1] and next(iter(grasim.rows['recommendation'].values())) is rec


@pytest.mark.parametrize('change', [{'consequences': 'corrected in Grasim'}, {'isRiskUpdated': True}])
def test_a_row_changed_in_grasim_is_not_deleted(grasim, change):
    d = deviation()
    push(grasim)
    (cause,) = grasim.rows['cause'].values()
    cause.update(change)
    client.delete(f"{H}/causes/{d['causes'][0]['id']}")
    held = push(grasim)
    assert list(grasim.rows['cause'].values()) == [cause] and [h['kind'] for h in held] == ['cause']


def test_a_row_added_in_grasim_during_a_push_is_not_deleted_with_its_parent(grasim, monkeypatch):
    deviation('p0-node-2')
    push(grasim)
    (old,) = grasim.rows['deviation']
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    real, typed = grasim.create, []

    def create(ref, kind, parent, body):
        if not typed:
            typed.append(grasim.add('cause', old, description='typed during the push'))
        return real(ref, kind, parent, body)
    monkeypatch.setattr(grasim, 'create', create)
    push(grasim)
    assert typed[0] in grasim.rows['cause'].values()


def test_causes_stay_until_their_deviation_is_updated(grasim):
    d = deviation()
    push(grasim)
    client.patch(f"{H}/causes/{d['causes'][0]['id']}", json={'text': 'Not credible: no pump'})
    grasim.fail['update', 'deviation'] = GrasimError('Grasim answered 422: x', 422)
    held = push(grasim)
    assert len(grasim.rows['cause']) == 1 and len(grasim.rows['recommendation']) == 1
    assert [h['kind'] for h in held] == ['deviation', 'cause']
    grasim.fail.clear()
    push(grasim)
    assert grasim.rows['cause'] == {} and next(iter(grasim.rows['deviation'].values()))['isNfh'] is True


def test_switching_the_breakdown_view_deletes_no_node(grasim):
    push(grasim)
    grouped = {**_node(1, ['a', 'b']), 'id': 'p0-cnode-1', 'label': 'N1 Both tanks', 'subNodeIds': ['p0-node-1', 'p0-node-2']}
    node_identity.assign_reduced_node_uuids(JOB, {'pages': [{'pageIndex': 0, 'nodes': [grouped]}]}, base_document=jobs.read_artifact(JOB, 'step3'),
                                            step1=STEP1, publish=lambda d: jobs.write_artifact(JOB, 'step3-consolidated', d))
    edits.set_view_base(JOB, 'step3-consolidated')
    decide(uuid_of('p0-cnode-1'), 'accepted')
    held = push(grasim)
    assert grasim.texts('node') == ['Both tanks', 'Tank 1', 'Tank 2']
    assert [('view' in h['reason'], h['kind']) for h in held] == [(True, 'node'), (True, 'node')]
    edits.set_view_base(JOB, 'step3')
    for _ in range(2):
        (held,) = push(grasim)
        assert 'view' in held['reason'] and len(grasim.rows['node']) == 3


def test_a_cleared_responsible_user_does_not_block_later_changes(grasim):
    d = deviation()
    r = d['causes'][0]['consequences'][0]['recommendations'][0]['id']
    client.patch(f"{H}/recommendations/{r}", json={'responsibleUserId': 12})
    push(grasim)
    client.patch(f"{H}/recommendations/{r}", json={'responsibleUserId': None})
    client.patch(f"{H}/recommendations/{r}", json={'text': 'new text'})
    assert push(grasim) == []
    (row,) = grasim.rows['recommendation'].values()
    assert (row['description'], row['responsibleUserId']) == ('new text', 12)


def test_grasims_own_deviation_text_is_not_sent_back_after_a_new_guide_word(grasim):
    d = deviation(deviation='')
    push(grasim)
    client.patch(f"{H}/deviations/{d['id']}", json={'guideword': 'MORE'})
    grasim.patches.clear()
    assert push(grasim) == [] and grasim.patches == [('deviation', {'hazopGuidewordId': 12})]


def test_a_repeated_recommendation_with_differing_values_is_sent_and_listed(grasim):
    deviation(causes=[{'text': 'c', 'consequences': [{'text': q, 'recommendations': [{'text': 'trip', 'targetDate': day}]}
                                                    for q, day in (('q1', '2027-01-01'), ('q2', '2027-02-02'))]}])
    (held,) = push(grasim)
    assert held['kind'] == 'recommendation' and 'targetDate' in held['reason']
    assert [r['targetDate'] for r in grasim.rows['recommendation'].values()] == ['2027-01-01T00:00:00Z']


def test_a_refused_file_is_not_uploaded_again_until_it_changes(grasim):
    jobs.stash_source(JOB, b'%PDF-1')
    grasim.fail['create', 'file'] = GrasimError('Grasim answered 422', 422)
    for _ in range(3):
        (held,) = push(grasim)
        assert (held['kind'], held['reason']) == ('file', 'Grasim answered 422')
    assert grasim.writes().count(('create', 'file')) == 1
    jobs.source_path(JOB).write_bytes(b'%PDF-2')
    push(grasim)
    assert grasim.writes() == [('create', 'file')]


def test_a_failing_upload_does_not_stop_the_deletes(grasim):
    d = deviation()
    push(grasim)
    client.delete(f"{H}/deviations/{d['id']}")
    jobs.stash_source(JOB, b'%PDF-1')
    grasim.fail['create', 'file'] = GrasimError('Grasim answered 503', 503)
    with pytest.raises(GrasimError):
        push(grasim)
    assert grasim.rows['deviation'] == {}


def test_a_repeat_that_is_not_sent_is_not_listed_as_sent(grasim):
    deviation(parameter='Colour', causes=[{'text': 'c', 'consequences': [{'text': q, 'recommendations': [{'text': 'trip', 'targetDate': day}]}
                                                                        for q, day in (('q1', '2027-01-01'), ('q2', '2027-02-02'))]}])
    assert [h['kind'] for h in push(grasim)] == ['deviation']


def shown(grasim):
    (row,) = grasim.rows['deviation'].values()
    return row


@pytest.mark.parametrize('lost', [None, 'update', 'get'])
def test_a_text_grasim_rewrote_is_not_taken_for_someones_edit(grasim, lost):
    d = deviation(deviation='')
    push(grasim)
    client.patch(f"{H}/deviations/{d['id']}", json={'guideword': 'MORE'})
    if lost == 'update':  # the change happened, its answer did not arrive
        grasim.fail['update', 'deviation'] = LOST
        with pytest.raises(GrasimError):
            push(grasim)
    if lost == 'get':  # the change was answered, reading the new text back was not
        real = grasim.update

        def then_outage(*args):
            real(*args)
            grasim.fail['get', 'detail'] = GrasimError('Grasim answered 503', 503)
        grasim.update = then_outage
        with pytest.raises(GrasimError):
            push(grasim)
        grasim.update = real
        del grasim.fail['get', 'detail']
    assert push(grasim) == []
    assert shown(grasim)['hazopGuidewordId'] == 12 and shown(grasim)['deviation'] == built(shown(grasim))
    client.delete(f"{H}/deviations/{d['id']}")
    assert push(grasim) == [] and grasim.rows['deviation'] == {}


def test_clearing_a_deviations_text_makes_grasim_write_its_own(grasim):
    d = deviation()
    push(grasim)
    assert client.patch(f"{H}/deviations/{d['id']}", json={'deviation': ''}).status_code == 200
    assert push(grasim) == [] and shown(grasim)['deviation'] == built(shown(grasim))
    grasim.writes()
    assert push(grasim) == [] and grasim.writes() == []
    client.delete(f"{H}/deviations/{d['id']}")
    assert push(grasim) == [] and grasim.rows['deviation'] == {}


@pytest.mark.parametrize('change', [{'guideword': 'MORE'}, {'deviation': ''}])
def test_a_text_reworded_in_grasim_is_not_written_over(grasim, change):
    d = deviation(deviation='' if 'guideword' in change else 'no flow')
    push(grasim)
    shown(grasim)['deviation'] = 'reworded in Grasim'
    assert client.patch(f"{H}/deviations/{d['id']}", json=change).status_code == 200
    for _ in range(2):  # listed every time, not only once
        (held,) = push(grasim)
        assert held['kind'] == 'deviation' and 'changed in Grasim' in held['reason']
    assert shown(grasim)['deviation'] == 'reworded in Grasim'


def test_a_cleared_text_grasim_has_no_reason_to_rewrite_is_listed(grasim):
    d = deviation(causes=[{'text': 'Not credible: sealed'}])
    push(grasim)
    assert client.patch(f"{H}/deviations/{d['id']}", json={'deviation': ''}).status_code == 200
    for _ in range(2):
        (held,) = push(grasim)
        assert held['kind'] == 'deviation' and 'cleared' in held['reason']


# --- only accepted nodes are sent; only a rejection deletes one ---

def everything(grasim):
    return [len(grasim.rows[k]) for k in sync.KINDS]


def test_only_accepted_nodes_are_sent_and_the_others_are_not_listed(grasim):
    second = uuid_of('p0-node-2')
    decide(second, 'pending')
    deviation('p0-node-1')
    deviation('p0-node-2', parameter='Colour')  # would be held if its node were sent
    assert push(grasim) == [] and grasim.texts('node') == ['Tank 1'] and everything(grasim) == [1, 1, 1, 1]
    decide(second, 'accepted')
    assert [h['kind'] for h in push(grasim)] == ['deviation'] and grasim.texts('node') == ['Tank 1', 'Tank 2']


def test_a_node_in_grasim_without_a_decision_stays_and_keeps_updating(grasim):
    d = deviation()
    push(grasim)
    for node in ('p0-node-1', 'p0-node-2'):  # as sent before there were decisions; also an accept taken back
        decide(uuid_of(node), 'pending')
    changed = _node(2, ['b'])
    changed['hazop']['designIntent'] = 'store more'
    publish(_node(1, ['a']), changed, accept=False)
    client.patch(f"{H}/causes/{d['causes'][0]['id']}", json={'text': 'valve stuck'})
    grasim.writes()
    assert push(grasim) == [] and grasim.writes() == [('update', 'node'), ('update', 'cause')]
    assert everything(grasim) == [2, 1, 1, 1]


def reject_first(grasim):
    d = deviation()
    push(grasim)
    decide(uuid_of('p0-node-1'), 'rejected')
    grasim.writes()
    return d


def test_rejecting_a_sent_node_deletes_all_under_it_and_accepting_brings_it_back(grasim):
    deviation()
    push(grasim)
    (dev,) = grasim.rows['deviation']
    grasim.add('cause', dev, description='typed in Grasim')
    grasim.add('deviation', node_of(grasim), description='also typed there')
    grasim.rows['node'][node_of(grasim)]['designIntent'] = 'reworded in Grasim'
    decide(uuid_of('p0-node-1'), 'rejected')
    grasim.writes()
    assert push(grasim) == [] and grasim.writes() == [('delete', 'node')]
    assert grasim.texts('node') == ['Tank 2'] and everything(grasim) == [1, 0, 0, 0]
    assert len(client.get(f'{H}/studies/{JOB}/worksheet').json()) == 1  # ours stays
    assert push(grasim) == [] and grasim.writes() == []
    decide(uuid_of('p0-node-1'), 'accepted')
    assert push(grasim) == [] and grasim.texts('node') == ['Tank 1', 'Tank 2'] and everything(grasim) == [2, 1, 1, 1]
    grasim.writes()
    assert push(grasim) == [] and grasim.writes() == []


def test_a_delete_that_got_503_is_done_on_retry(grasim):
    reject_first(grasim)
    grasim.fail['delete', 'node'] = GrasimError('Grasim answered 503', 503)
    with pytest.raises(GrasimError):
        push(grasim)
    assert everything(grasim) == [2, 1, 1, 1]
    grasim.fail.clear()
    assert push(grasim) == [] and everything(grasim) == [1, 0, 0, 0]


def test_a_refused_delete_of_a_rejected_node_leaves_its_rows(grasim):
    reject_first(grasim)
    grasim.fail['delete', 'node'] = GrasimError('Grasim answered 409', 409)
    (held,) = push(grasim)
    assert (held['kind'], held['reason']) == ('node', 'Grasim answered 409')
    assert grasim.writes() == [('delete', 'node')] and everything(grasim) == [2, 1, 1, 1]


@pytest.mark.parametrize('adopted_first', [False, True])
def test_a_rejected_node_matched_only_by_its_contents_is_not_deleted(grasim, adopted_first):
    deviation()
    lose(grasim, 'node')
    if adopted_first:
        push(grasim)
    there = everything(grasim)
    decide(uuid_of('p0-node-1'), 'rejected')
    grasim.writes()
    held = push(grasim)
    assert [(h['kind'], 'matched' in h['reason']) for h in held] == [('node', True)]
    assert not [w for w in grasim.writes() if w[0] == 'delete']
    assert node_of(grasim) and all(now >= before for now, before in zip(everything(grasim), there))


def test_a_rejected_node_with_something_grasim_tracks_is_not_deleted(grasim):
    deviation()
    push(grasim)
    next(iter(grasim.rows['recommendation'].values()))['capa'] = {'id': 1}
    decide(uuid_of('p0-node-1'), 'rejected')
    grasim.writes()
    (held,) = push(grasim)
    assert held['kind'] == 'node' and 'CAPA' in held['reason']
    assert grasim.writes() == [] and everything(grasim) == [2, 1, 1, 1]


def test_rejecting_does_not_touch_a_node_made_by_hand(grasim):
    theirs = grasim.add('node', description='Tank 1', designIntent='made by hand')
    push(grasim)
    decide(uuid_of('p0-node-1'), 'rejected')
    push(grasim)
    assert theirs in grasim.rows['node'].values() and grasim.texts('node') == ['Tank 1', 'Tank 2']


def test_a_reject_taken_back_during_the_push_deletes_nothing(grasim, monkeypatch):
    reject_first(grasim)
    first, real = uuid_of('p0-node-1'), grasim.detail

    def detail(hazop_id):
        decide(first, 'accepted')
        return real(hazop_id)
    monkeypatch.setattr(grasim, 'detail', detail)
    assert push(grasim) == [] and grasim.writes() == [] and everything(grasim) == [2, 1, 1, 1]


def test_a_sent_node_merged_into_one_never_accepted_stays_until_the_merged_one_is(grasim):
    first, second = uuid_of('p0-node-1'), uuid_of('p0-node-2')
    decide(first, 'pending')
    push(grasim)
    deviation('p0-node-2')
    push(grasim)
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'], 'Both')  # node 2 was accepted; the merged node, under node 1's uuid, is not
    grasim.writes()
    held = push(grasim)
    assert [h['kind'] for h in held] == ['deviation', 'cause', 'recommendation', 'node']
    assert all('stays where it was' in h['reason'] for h in held[:3]) and (held[3]['id'], 'merged into' in held[3]['reason']) == (second, True)
    assert grasim.writes() == [] and grasim.texts('node') == ['Tank 2'] and everything(grasim) == [1, 1, 1, 1]
    decide(first, 'accepted')
    assert push(grasim) == [] and grasim.texts('node') == ['Both'] and everything(grasim) == [1, 1, 1, 1]
    assert push(grasim) == [] and everything(grasim) == [1, 1, 1, 1]


@pytest.mark.parametrize('verb', ['create', 'update'])
def test_a_merged_node_stays_while_grasim_refuses_the_node_it_went_into(grasim, verb):
    first, second = uuid_of('p0-node-1'), uuid_of('p0-node-2')
    if verb == 'create':
        decide(first, 'pending')
    push(grasim)
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'], 'Both')
    decide(first, 'accepted')
    there = grasim.texts('node')
    grasim.fail[verb, 'node'] = GrasimError('Grasim answered 422', 422)
    held = push(grasim)
    assert [(h['id'], 'merged into' in h['reason']) for h in held] == [(first, False), (second, True)]
    assert grasim.texts('node') == there
    grasim.fail.clear()
    assert push(grasim) == [] and grasim.texts('node') == ['Both']


def test_undoing_a_merge_brings_back_a_node_that_was_in_grasim_without_a_decision(grasim):
    first, second = uuid_of('p0-node-1'), uuid_of('p0-node-2')
    deviation('p0-node-1')
    deviation('p0-node-2')
    push(grasim)
    decide(first, 'pending')
    decide(second, 'pending')
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    assert push(grasim) == [] and worksheets.node_statuses(JOB) == {second: 'accepted'}  # it was in Grasim: so it comes back
    edits.undo_last(JOB)
    assert push(grasim) == [] and grasim.texts('node') == ['Tank 1', 'Tank 2']
    assert sorted((r['description'], grasim.rows['node'][r['_parent']]['description']) for r in grasim.rows['deviation'].values()) == [
        ('no flow p0-node-1', 'Tank 1'), ('no flow p0-node-2', 'Tank 2')]


@pytest.mark.parametrize('why', ['not accepted', 'refused'])
def test_a_rejected_node_with_another_nodes_rows_still_under_it_is_not_deleted(grasim, why):
    deviation('p0-node-1')
    deviation('p0-node-2')
    push(grasim)
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    push(grasim)
    edits.undo_last(JOB)
    decide(uuid_of('p0-node-1'), 'rejected')
    if why == 'refused':
        grasim.fail['create', 'deviation'] = GrasimError('Grasim answered 422', 422)
    else:
        decide(uuid_of('p0-node-2'), 'pending')
    grasim.writes()
    held = push(grasim)
    assert [h['kind'] for h in held if 'still under it' in h['reason']] == ['node']
    assert ('delete', 'node') not in grasim.writes() and 'no flow p0-node-2' in grasim.texts('deviation')
    assert any('stays where it was' in h['reason'] for h in held) == (why == 'not accepted')
    grasim.fail.clear()
    decide(uuid_of('p0-node-2'), 'accepted')
    assert push(grasim) == [] and grasim.texts('node') == ['Tank 2'] and grasim.texts('deviation') == ['no flow p0-node-2']


def test_a_rerun_with_a_new_identity_keeps_the_old_node_until_the_new_one_is_decided(grasim):
    push(grasim)
    before = uuid_of('p0-node-2')
    decide(before, 'pending')  # in Grasim from before there were decisions
    publish(_node(1, ['a']), _node(2, ['c', 'd']), accept=False)
    assert uuid_of('p0-node-2') != before
    grasim.writes()
    (held,) = push(grasim)
    assert (held['id'], 'not accepted' in held['reason']) == (before, True)
    assert grasim.writes() == [] and grasim.texts('node') == ['Tank 1', 'Tank 2']
    decide(uuid_of('p0-node-2'), 'accepted')
    assert push(grasim) == [] and grasim.writes() == [('create', 'node'), ('delete', 'node')]


def test_an_accepted_node_that_a_rerun_gave_a_new_identity_is_never_deleted(grasim):
    push(grasim)
    before = uuid_of('p0-node-2')
    publish(_node(1, ['a']), _node(2, ['c', 'd']))
    assert uuid_of('p0-node-2') != before
    for _ in range(2):
        (held,) = push(grasim)
        assert (held['id'], 'was accepted' in held['reason']) == (before, True)
        assert grasim.texts('node') == ['Tank 1', 'Tank 2', 'Tank 2']


def test_a_merge_of_a_merge_is_followed_to_the_node_that_is_there_now():
    node = {'nodeUuid': 'c', 'mergedFrom': [{'nodeUuid': 'c'}, {'nodeUuid': 'a'}]}
    applied = [{'type': 'merge', 'nodeUuids': ['a', 'b']}, {'type': 'merge', 'nodeUuids': ['c', 'a']}]
    into = sync._merged_into([node], applied)
    assert (into['a'], into['b'], into['c']) == ('c', 'c', 'c')


def test_an_accepted_node_removed_in_grasim_is_no_longer_listed(grasim):
    push(grasim)
    publish(_node(1, ['a']), _node(2, ['c', 'd']))  # a new identity for node 2
    push(grasim)
    gone = next(i for i, row in grasim.rows['node'].items() if row['description'] == 'Tank 2')
    del grasim.rows['node'][gone]
    assert push(grasim) == []
