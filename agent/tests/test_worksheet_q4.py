"""Q4 worksheets: review flags, notes, proposals (the model call is replaced, as in test_step4_worksheet)."""
import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from hazop_agent import worksheets
from hazop_agent.pipeline.step4 import generate as step4
from hazop_agent.server import app

from .test_comments import sign_in
from .test_step4_worksheet import API, DRAFT, JOB, fake_model, make_job, make_uuid_job

client = TestClient(app)
URL = f'{API}/studies/{JOB}'


def bulk(node, *texts):
    body = [{'nodeId': node, 'parameter': 'Flow', 'guideword': 'NO', 'deviation': t, 'causes': [{'text': 'c'}]} for t in texts]
    return client.post(f'{URL}/deviations/bulk', json=body).json()


def generate(node='p0-node-1', **body):
    r = client.post(f'{URL}/nodes/{node}/generate', json=body)
    assert r.status_code == 200, r.text
    return r.json()


def tree(node='p0-node-1'):
    return client.get(f'{URL}/worksheet', params={'nodeId': node}).json()


# ── step 7: dated flags, the flagged summary and the clear route

def test_the_flag_is_dated_and_the_flagged_summary_counts_only_flagged_deviations(jobs_dir):
    bulk('p0-node-1', 'a', 'b')
    bulk('p0-node-2', 'c')
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'changed by review')
    first, second = tree('p0-node-1')
    assert first['needsReview'] == 'changed by review' and first['needsReviewAt'].endswith('Z')
    assert client.get(f'{URL}/summary').json() == {'p0-node-1': 2, 'p0-node-2': 1}
    assert client.get(f'{URL}/summary', params={'needsReview': 'true'}).json() == {'p0-node-1': 2}
    client.patch(f"{API}/deviations/{first['id']}", json={'deviation': 'a2'})  # a person's edit clears that row's flag
    assert client.get(f'{URL}/summary', params={'needsReview': 'true'}).json() == {'p0-node-1': 1}


def test_clearing_a_node_clears_only_rows_flagged_at_or_before_what_was_seen(jobs_dir, monkeypatch):
    uuid = make_uuid_job()
    fake_model(monkeypatch)
    generate(nodeUuid=uuid)
    worksheets.mark_needs_review(JOB, [], 'changed by review', node_uuids=[uuid])
    first, second = tree()
    with sqlite3.connect(worksheets.db_path()) as conn:  # the second row was flagged after the person opened the worksheet
        conn.execute("UPDATE hazop_deviations SET needs_review_at = '2999-01-01T00:00:00.000Z' WHERE id = ?", (second['id'],))
    clear = f'{URL}/nodes/p0-node-1/needs-review/clear'
    assert client.post(clear, json={'nodeUuid': 'another-node', 'seenAt': first['needsReviewAt']}).status_code == 409
    assert client.post(clear, json={'seenAt': first['needsReviewAt']}).status_code == 409  # a node with an identity needs it
    r = client.post(clear, json={'nodeUuid': uuid, 'seenAt': first['needsReviewAt']})
    assert r.status_code == 200
    after = {d['id']: d for d in r.json()}  # the node's deviations come back
    assert after[first['id']]['needsReview'] is None and after[first['id']]['needsReviewAt'] is None and after[first['id']]['edited'] == 0
    assert after[second['id']]['needsReview'] == 'changed by review'


def test_clearing_a_node_without_an_identity_uses_its_id(jobs_dir):
    bulk('p0-node-1', 'a')
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'changed by review')
    r = client.post(f'{URL}/nodes/p0-node-1/needs-review/clear', json={'seenAt': tree()[0]['needsReviewAt']})
    assert r.status_code == 200 and r.json()[0]['needsReview'] is None


def test_clearing_without_seen_at_clears_only_flags_that_have_no_date(jobs_dir):
    bulk('p0-node-1', 'a', 'b')  # flagged before the migration: needs_review set, needs_review_at NULL
    first, second = tree()
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'changed by review')
    with sqlite3.connect(worksheets.db_path()) as conn:
        conn.execute('UPDATE hazop_deviations SET needs_review_at = NULL WHERE id = ?', (first['id'],))
    r = client.post(f'{URL}/nodes/p0-node-1/needs-review/clear', json={})
    assert r.status_code == 200
    after = {d['id']: d for d in r.json()}
    assert after[first['id']]['needsReview'] is None and after[second['id']]['needsReview'] == 'changed by review'


def test_clearing_with_seen_at_also_clears_undated_flags(jobs_dir):
    bulk('p0-node-1', 'a', 'b')
    first, second = tree()
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'changed by review')
    with sqlite3.connect(worksheets.db_path()) as conn:
        conn.execute('UPDATE hazop_deviations SET needs_review_at = NULL WHERE id = ?', (first['id'],))
    seen = tree()[1]['needsReviewAt']
    r = client.post(f'{URL}/nodes/p0-node-1/needs-review/clear', json={'seenAt': seen})
    assert {d['needsReview'] for d in r.json()} == {None}


# ── step 8: notes on rows

NOTE = {'kind': 'information', 'item': 'PSV case', 'blocks': 'relief credit', 'decides': 'safeguard', 'source': 'datasheet'}
ACTION = {'kind': 'action', 'item': 'Earthing records', 'source': 'inspection'}


def test_notes_are_stored_on_the_deviation_or_cause_and_leave_with_them(jobs_dir):
    body = [{'nodeId': 'p0-node-1', 'deviation': 'd', 'notes': [NOTE], 'causes': [{'text': 'c1', 'notes': [ACTION]}, {'text': 'c2'}]}]
    (d,) = client.post(f'{URL}/deviations/bulk', json=body).json()
    assert [(n['kind'], n['item'], n['blocks'], n['decides'], n['source']) for n in d['notes']] == [('information', 'PSV case', 'relief credit', 'safeguard', 'datasheet')]
    assert d['notes'][0]['id'] and d['notes'][0]['createdAt']
    first, second = d['causes']
    assert [(n['kind'], n['item'], n['blocks'], n['decides']) for n in first['notes']] == [('action', 'Earthing records', '', '')]
    assert second['notes'] == []
    assert client.post(f'{URL}/deviations/bulk', json=[{'nodeId': 'p0-node-1', 'notes': [{'kind': 'other', 'item': 'x'}]}]).status_code == 422
    assert client.delete(f"{API}/causes/{first['id']}").status_code == 204
    with sqlite3.connect(worksheets.db_path()) as conn:
        assert [r[0] for r in conn.execute('SELECT item FROM hazop_notes')] == ['PSV case']


# ── step 10: Generate proposes changes on a harness job whose node already has rows

from hazop_agent.pipeline import jobs  # noqa: E402

from .test_step4_worksheet import AGAIN, DRAFT, EXISTING, REPEAT_REPLY  # noqa: E402


def harness_node(monkeypatch, repeats=REPEAT_REPLY, draft=AGAIN, seed=True, uuid=False):
    """A harness job whose node has the five EXISTING rows; the model drafts AGAIN. Returns the node UUID (or None)."""
    node_uuid = make_uuid_job() if uuid else None
    if not uuid:
        make_job()
    jobs.ensure_job(JOB, source='harness')
    if seed:
        client.post(f'{URL}/deviations/bulk', json=[{**r, 'nodeUuid': node_uuid} for r in EXISTING])
    fake_model(monkeypatch, None, draft, repeats)
    return node_uuid


def cards(**params):
    return client.get(f'{URL}/proposals', params=params).json()


def test_a_first_generate_on_an_empty_harness_node_still_writes_rows(jobs_dir, monkeypatch):
    harness_node(monkeypatch, seed=False, draft=DRAFT)
    body = generate()
    assert body['added'] == 2 and body['proposedRows'] == body['proposedCauses'] == body['suppressed'] == 0
    assert cards() == [] and {d['origin'] for d in body['deviations']} == {'model'}


def test_a_later_generate_on_a_harness_node_proposes_cards_and_changes_no_row(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    before = tree()
    body = generate()
    assert (body['added'], body['causesAdded'], body['rowsExtended'], body['skipped']) == (0, 0, 0, 3)
    assert (body['proposedRows'], body['proposedCauses'], body['suppressed']) == (4, 1, 0) and body['runId']
    assert tree() == before and body['deviations'] == before  # nothing written
    found = cards()
    assert [c['change']['type'] for c in found] == ['add_cause', 'add_deviation', 'add_deviation', 'add_deviation', 'add_deviation']
    cause, *rows = found
    assert (cause['status'], cause['staleReason'], cause['unchecked'], cause['decidedBy'], cause['decidedAt'], cause['appliedIds']) == ('pending', '', False, None, None, [])
    assert cause['runId'] == body['runId'] and cause['nodeId'] == 'p0-node-1' and cause['deletedNearby'] == []
    assert cause['change']['target'] == before[0]['id']
    assert cause['change']['value']['text'] == 'XV-009 fails closed on 4"-HSD-075-A21A'
    assert rows[0]['change']['target'] is None
    assert rows[0]['change']['value']['deviation'] == 'Static charge accumulates during filling or temporary cleaning'
    assert [c['text'] for c in rows[0]['change']['value']['causes']] == ['Flange bonding is ineffective during HSD filling through 6"-HSD-055-A21A']
    assert cards(status='stale') == [] and len(cards(status='pending')) == 5 and len(cards(nodeId='p0-node-1')) == 5 and cards(nodeId='p0-node-2') == []


def test_a_node_whose_rows_were_all_deleted_gets_cards_not_rows_and_delete_memory_applies(jobs_dir, monkeypatch):
    harness_node(monkeypatch, seed=False, draft=DRAFT)
    generate()
    for d in tree():
        client.delete(f"{API}/deviations/{d['id']}")
    assert tree() == []
    body = generate()
    assert (body['added'], body['proposedRows'], body['suppressed']) == (0, 0, 2) and tree() == [] and cards() == []


def test_a_node_with_only_old_cards_and_no_rows_still_proposes_and_stales_the_old_cards(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    old = {c['id'] for c in cards()}
    with sqlite3.connect(worksheets.db_path()) as conn:  # rows gone without delete memory (e.g. an older database)
        conn.execute('DELETE FROM hazop_deviations')
    body = generate()
    assert body['added'] == 0 and body['proposedRows'] > 0 and tree() == []
    assert {c['id'] for c in cards(status='stale')} == old


def test_cards_waiting_from_an_earlier_run_go_out_of_date_when_a_direct_generate_runs(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    waiting = {c['id'] for c in cards()}
    jobs.ensure_job(JOB, source='upload')  # a workflow job adds rows directly
    body = generate()
    assert body['added'] > 0 and body['proposedRows'] == 0
    assert {c['id'] for c in cards(status='stale')} == waiting and cards(status='pending') == []


def test_a_workflow_job_keeps_adding_rows_directly(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    jobs.ensure_job(JOB, source='upload')
    body = generate()
    assert (body['added'], body['causesAdded'], body['proposedRows']) == (4, 1, 0) and cards() == []


def test_generating_again_marks_the_waiting_cards_out_of_date(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    first = {c['id'] for c in cards()}
    generate()
    assert {c['id'] for c in cards(status='stale')} == first
    assert {c['staleReason'] for c in cards(status='stale')} == {'superseded by a newer Generate'}
    assert len(cards(status='pending')) == 5 and not first & {c['id'] for c in cards(status='pending')}


def test_a_failed_repeat_check_proposes_every_asked_row_as_unchecked(jobs_dir, monkeypatch):
    harness_node(monkeypatch, repeats=RuntimeError('boom'))
    body = generate()
    assert (body['proposedRows'], body['proposedCauses']) == (8, 0) and all(c['unchecked'] for c in cards())
    assert body['warnings'][0].startswith('Repeat check failed (RuntimeError: boom): 8 drafted row(s) proposed without a repeat check')


def test_deleted_deviations_and_causes_are_not_proposed_again_and_cards_name_deleted_causes_nearby(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    existing = tree()
    xv9 = 'XV-009 fails closed on 4"-HSD-075-A21A'
    gone = client.post(f"{API}/deviations/{existing[0]['id']}/causes", json={'text': 'Old cause'}).json()['causes'][-1]
    client.delete(f"{API}/causes/{gone['id']}")
    (static,) = bulk('p0-node-1', 'Static charge accumulates during filling or temporary cleaning')
    client.patch(f"{API}/deviations/{static['id']}", json={'parameter': 'Other', 'guideword': 'AS WELL AS'})
    client.delete(f"{API}/deviations/{static['id']}")
    body = generate()
    assert body['suppressed'] == 1 and body['proposedRows'] == 3  # the deleted deviation (N3) is not proposed
    cause = cards()[0]
    assert cause['change']['value']['text'] == xv9 and cause['deletedNearby'] == ['Old cause']


def test_notes_ride_on_the_rows_written_and_the_banner_keeps_the_rest(jobs_dir, monkeypatch):
    harness_node(monkeypatch, seed=False, draft=DRAFT)
    body = generate()
    d01 = next(d for d in body['deviations'] if d['guideword'] == 'NO')
    assert sorted(n['item'] for n in d01['notes']) == ['Earthing records', 'PSV case'] and body['notesAttached'] == 2
    assert body['notes'] == ''  # both notes are on the row, so the banner has nothing left


def test_a_card_carries_its_notes_and_a_note_on_a_merged_row_stays_in_the_banner(jobs_dir, monkeypatch):
    need = {'blocks': 'b', 'decides': 'safeguard', 'source': 'src'}
    draft = {**AGAIN, 'actionsToVerify': [], 'informationNeeds': [{'item': 'PSV case', 'neededFor': ['D01/C03'], **need},
                                                                  {'item': 'Orphan', 'neededFor': ['D01'], **need}]}
    harness_node(monkeypatch, draft=draft)
    body = generate()
    cause_card = cards()[0]
    assert cause_card['change']['type'] == 'add_cause' and [n['item'] for n in cause_card['change']['value']['notes']] == ['PSV case']
    assert 'idx' not in cause_card['change']['value']['notes'][0] and body['notesAttached'] == 1
    assert 'PSV case' not in body['notes'] and 'Orphan' in body['notes']  # D01 was merged into an existing row: its own note is not shown


def test_cards_for_a_node_that_changed_mid_call_are_out_of_date_at_once(jobs_dir, monkeypatch):
    harness_node(monkeypatch)

    async def call(**kwargs):
        if kwargs['schema_name'] == 'hazop_repeats':
            return REPEAT_REPLY
        step3 = jobs.read_artifact(JOB, 'step3')  # a review change lands while the model works
        step3['pages'][0]['nodes'][0]['hazop']['designIntent'] = 'receive HSD, then blend'
        jobs.write_artifact(JOB, 'step3', step3)
        return AGAIN
    monkeypatch.setattr(step4, 'structured_call', call)
    generate()
    assert {c['status'] for c in cards()} == {'stale'} and {c['staleReason'] for c in cards()} == {'node changed while generating'}


# ── step 11: accept, reject, undo

USER = {'user': {'id': 'u1', 'name': 'Asha'}}


def decide(card, action, **body):
    return client.post(f"{API}/proposals/{card['id']}/{action}", json=body or USER)


def n_rows(node='p0-node-1'):
    return len(tree(node))


def card_of(kind, text=None):
    return next(c for c in cards() if c['change']['type'] == kind and (text is None or text in str(c['change']['value'])))


def test_accepting_a_new_deviation_writes_it_with_model_origin_and_twice_changes_nothing_more(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_deviation', 'Static charge')
    r = decide(card, 'accept')
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body['proposal']['status'], body['proposal']['decidedBy'], body['proposal']['decidedAt'].endswith('Z')) == ('accepted', {'id': 'test-admin', 'name': 'Admin'}, True)  # the signed-in user, not the `user` the client sent
    dev = body['deviation']
    assert body['proposal']['appliedIds'] == [dev['id']] and dev['deviation'] == 'Static charge accumulates during filling or temporary cleaning'
    assert dev['origin'] == 'model' and dev['edited'] == 0 and [c['origin'] for c in dev['causes']] == ['model'] and n_rows() == 6
    again = decide(card, 'accept')
    assert again.status_code == 200 and again.json() == body and n_rows() == 6  # the same answer, no second copy


def test_accepting_a_new_cause_adds_it_under_the_existing_deviation(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_cause')
    body = decide(card, 'accept').json()
    dev = body['deviation']
    assert dev['id'] == card['change']['target'] and dev['causes'][-1]['text'] == 'XV-009 fails closed on 4"-HSD-075-A21A'
    assert body['proposal']['appliedIds'] == [dev['causes'][-1]['id']] and dev['causes'][-1]['origin'] == 'model' and dev['edited'] == 0


def test_a_proposal_that_cannot_apply_goes_stale_and_is_refused(jobs_dir, monkeypatch):
    harness_node(monkeypatch, uuid=True)
    generate(nodeUuid=tree()[0]['nodeUuid'])
    cause, other, *_ = cards()
    client.delete(f"{API}/deviations/{cause['change']['target']}")  # the row the new cause was for is gone
    r = decide(cause, 'accept')
    assert r.status_code == 409
    stale = next(c for c in cards() if c['id'] == cause['id'])
    assert (stale['status'], stale['staleReason']) == ('stale', 'target deviation was deleted')
    with sqlite3.connect(worksheets.db_path()) as conn:  # the node's identity is not the one the card was made for
        conn.execute('UPDATE hazop_proposals SET node_uuid = ? WHERE id = ?', ('another-node', other['id']))
    assert decide(other, 'accept').status_code == 409
    assert next(c for c in cards() if c['id'] == other['id'])['staleReason'] == 'node identity changed' and n_rows() == 4  # nothing was written
    assert decide(other, 'accept').status_code == 409 and decide(other, 'reject').status_code == 409  # stale cards are final


def test_reject_is_final_and_the_card_is_not_proposed_again(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card, other, *_ = cards()
    r = decide(card, 'reject')
    assert r.status_code == 200 and r.json()['deviation'] is None and r.json()['proposal']['status'] == 'rejected'
    assert decide(card, 'reject').json() == r.json()
    assert decide(card, 'accept').status_code == 409 and decide(card, 'undo').status_code == 409
    again = generate()
    assert again['suppressed'] == 1 and again['proposedCauses'] == 0 and again['proposedRows'] == 4  # the rejected cause card only
    assert decide({'id': 'nope'}, 'accept').status_code == 404


def test_undo_removes_what_an_accept_added_and_is_remembered(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_deviation', 'Static charge')
    assert decide(card, 'undo').status_code == 409  # not accepted yet
    decide(card, 'accept')
    assert n_rows() == 6
    r = decide(card, 'undo', **USER)
    assert r.status_code == 200 and r.json()['proposal']['status'] == 'undone' and r.json()['deviation'] is None and n_rows() == 5
    assert decide(card, 'undo').json() == r.json() and n_rows() == 5
    with sqlite3.connect(worksheets.db_path()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM hazop_causes').fetchone()[0] == sum(len(e['causes']) for e in EXISTING)  # its cause went too
    assert generate()['suppressed'] == 1


def test_undo_sweeps_the_comment_threads_of_the_rows_it_removed(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_deviation', 'Static charge')
    dev = decide(card, 'accept').json()['deviation']
    sign_in('admin')  # the author must be a stored user
    r = client.post(f'{API}/studies/{JOB}/comments', json={'anchors': [{'kind': 'deviations', 'itemId': dev['id']}], 'body': 'check'})
    assert r.status_code == 201, r.text
    assert decide(card, 'undo').status_code == 200
    assert client.get(f'{API}/studies/{JOB}/comments').json()['threads'] == []


def test_undo_of_a_cause_leaves_the_deviation_and_returns_it(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_cause')
    decide(card, 'accept')
    r = decide(card, 'undo').json()
    assert r['deviation']['id'] == card['change']['target'] and 'XV-009' not in str(r['deviation']['causes'])


def test_undo_is_refused_when_a_person_edited_or_extended_what_was_added(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_deviation', 'Static charge')
    dev = decide(card, 'accept').json()['deviation']
    cause = dev['causes'][0]
    client.patch(f"{API}/causes/{cause['id']}", json={'text': 'Bonding bypassed'})  # an edit
    r = decide(card, 'undo')
    assert r.status_code == 409 and n_rows() == 6 and next(c for c in cards() if c['id'] == card['id'])['status'] == 'accepted'
    other = card_of('add_deviation', 'Flame enters')
    dev2 = decide(other, 'accept').json()['deviation']
    client.post(f"{API}/causes/{dev2['causes'][0]['id']}/consequences", json={'text': 'by a person'})  # a row added under it
    assert decide(other, 'undo').status_code == 409


def test_undo_is_refused_when_another_accepted_card_lives_under_the_rows_it_would_delete(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_deviation', 'Static charge')
    dev = decide(card, 'accept').json()['deviation']
    with closing(worksheets._connect()) as conn, conn:  # card B: a cause accepted under the deviation card A added
        added = worksheets._insert_cause(conn, dev['id'], worksheets.CauseIn(text='B cause'), 99, 'model')
        conn.execute("INSERT INTO hazop_proposals (id, study_id, node_id, run_id, status, created_at, applied_ids, change_type, target, value, key) "
                     "VALUES ('b', ?, 'p0-node-1', 'r', 'accepted', 'x', ?, 'add_cause', ?, '{}', 'k')", (JOB, f'["{added}"]', dev['id']))
    r = decide(card, 'undo')
    assert r.status_code == 409 and 'another accepted proposal' in r.json()['detail'].lower()
    assert n_rows() == 6 and any(c['text'] == 'B cause' for c in tree()[-1]['causes'])


def test_undo_keeps_who_accepted_the_card(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    card = card_of('add_deviation', 'Static charge')
    accepted = decide(card, 'accept').json()['proposal']
    undone = decide(card, 'undo', user={'id': 'u2', 'name': 'Ben'}).json()['proposal']
    assert undone['status'] == 'undone' and (undone['decidedBy'], undone['decidedAt']) == (accepted['decidedBy'], accepted['decidedAt'])


# ── step 12: a review change makes waiting cards out of date; dismissing a note

def test_a_review_change_makes_that_nodes_waiting_cards_out_of_date_only(jobs_dir, monkeypatch):
    uuid = harness_node(monkeypatch, uuid=True)
    generate(nodeUuid=uuid)
    accepted = card_of('add_deviation', 'Static charge')
    decide(accepted, 'accept')
    worksheets.mark_needs_review(JOB, [], 'changed by review', node_uuids=['some-other-node'])
    assert len(cards(status='pending')) == 4  # another node: nothing happens
    worksheets.mark_needs_review(JOB, [], 'changed by review', node_uuids=[uuid])
    assert {c['id'] for c in cards(status='accepted')} == {accepted['id']}
    assert len(cards(status='stale')) == 4 and {c['staleReason'] for c in cards(status='stale')} == {'node changed by review'}


def test_a_review_change_found_by_node_id_stales_cards_of_a_node_without_identity(jobs_dir, monkeypatch):
    harness_node(monkeypatch)
    generate()
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'changed by review')
    assert len(cards(status='stale')) == 5


def test_dismissing_a_note_counts_as_an_edit_of_its_row(jobs_dir):
    body = [{'nodeId': 'p0-node-1', 'deviation': 'd', 'notes': [NOTE], 'causes': [{'text': 'c1', 'notes': [ACTION]}]}]
    (d,) = client.post(f'{URL}/deviations/bulk', json=body).json()
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'changed by review')
    r = client.delete(f"{API}/notes/{d['causes'][0]['notes'][0]['id']}")
    assert r.status_code == 200
    dev = r.json()
    assert dev['causes'][0]['notes'] == [] and len(dev['notes']) == 1  # the other note stays
    assert (dev['edited'], dev['causes'][0]['edited'], dev['needsReview']) == (1, 1, None)
    assert client.delete(f"{API}/notes/nope").status_code == 404


async def test_cli_worksheet_save_sends_the_node_identity(jobs_dir, monkeypatch, capsys):
    import argparse

    from hazop_agent import cli
    make_uuid_job()
    fake_model(monkeypatch)
    assert await cli._worksheet(argparse.Namespace(job=JOB, node='p0-node-1', save=True)) == 0
    assert len(tree()) == 2 and 'added 2 deviations' in capsys.readouterr().out


# ── B2: legacy rows (no node_uuid) next to a job whose nodes have identities

def unassigned():
    return client.get(f'{URL}/worksheet/unassigned').json()


def test_legacy_rows_are_not_unassigned_while_no_node_has_an_identity(jobs_dir):
    make_job()
    bulk('p0-node-1', 'a')
    assert unassigned() == []
    assert 'identityWarning' not in tree()[0]


def test_generate_waits_for_legacy_rows_then_sees_them_once_attached(jobs_dir, monkeypatch):
    make_job()
    bulk('p0-node-1', 'a')  # written before the node had an identity
    uuid = make_uuid_job()
    seen = []
    fake_model(monkeypatch, seen, repeats=RuntimeError('no check'))
    attach = f'{URL}/nodes/p0-node-1/attach-legacy'
    assert client.get(f'{URL}/worksheet', params={'nodeUuid': uuid}).json() == []
    (legacy,) = unassigned()
    assert client.post(f'{URL}/nodes/p0-node-1/generate', json={'nodeUuid': uuid}).status_code == 409
    assert seen == []  # refused before the model call
    body = {'deviationIds': [legacy['id']], 'nodeUuid': uuid, 'user': USER['user']}
    assert client.post(attach, json={**body, 'nodeUuid': 'another-node'}).status_code == 409
    r = client.post(attach, json=body)
    assert r.status_code == 200 and [d['id'] for d in r.json()] == [legacy['id']]
    assert unassigned() == [] and client.get(f'{URL}/summary').json() == {'p0-node-1': 1}
    assert client.post(attach, json=body).status_code == 409  # already attached
    out = generate(nodeUuid=uuid)
    assert legacy['id'] in {d['id'] for d in out['deviations']}
    assert 'hazop_repeats' in {call['schema_name'] for call in seen}


def test_attach_refuses_legacy_rows_that_belong_to_another_node(jobs_dir):
    make_job()
    bulk('p0-node-2', 'a')
    uuid = make_uuid_job()
    (legacy,) = unassigned()
    body = {'deviationIds': [legacy['id']], 'nodeUuid': uuid, 'user': USER['user']}
    assert client.post(f'{URL}/nodes/p0-node-1/attach-legacy', json=body).status_code == 409
    with closing(worksheets._connect()) as conn:
        assert [r['node_uuid'] for r in conn.execute('SELECT node_uuid FROM hazop_deviations')] == [None]


def test_mark_needs_review_flags_legacy_rows_next_to_identified_nodes(jobs_dir):
    make_job()
    bulk('p0-node-1', 'a')
    uuid = make_uuid_job()
    worksheets.mark_needs_review(JOB, ['p0-node-1'], 'x', node_uuids=[uuid])
    with closing(worksheets._connect()) as conn:
        assert [r['needs_review'] for r in conn.execute('SELECT needs_review FROM hazop_deviations')] == ['x']


def test_the_xlsx_has_one_sheet_per_node_identity_labelled_with_its_current_label(jobs_dir):
    import io

    from openpyxl import load_workbook

    from hazop_agent.worksheet_xlsx import build_xlsx
    dev = {'position': 1, 'parameter': 'flow', 'guideword': 'NO', 'deviation': 'No flow', 'causes': []}
    rows = [{**dev, 'nodeId': 'p0-node-1', 'nodeLabel': 'Old name', 'nodeUuid': 'u1', 'currentNodeLabel': 'New name'},
            {**dev, 'nodeId': 'p0-node-1', 'nodeLabel': 'Old name', 'nodeUuid': 'u2'},  # same id, another node, no current label
            {**dev, 'nodeId': 'p0-node-1', 'nodeLabel': 'Old name', 'nodeUuid': 'u1', 'currentNodeLabel': 'New name'}]
    out = io.BytesIO()
    build_xlsx(JOB, rows, out)
    assert load_workbook(io.BytesIO(out.getvalue())).sheetnames == ['New name', 'Old name']

