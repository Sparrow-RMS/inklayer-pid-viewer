import json
from types import SimpleNamespace

import pytest

from hazop_agent.pipeline import jobs
from hazop_agent.review import fixup, store
from hazop_agent.review.changes import signature

U = {'id': 'local-reviewer', 'name': 'Reviewer'}


def q(i):
    return {'id': i, 'question': 'q?', 'entityIds': ['e1'], 'nodeIds': ['n1']}


def card(cid, item, entity='tk01-fa4'):
    return {'itemId': item, 'change': {'id': cid, 'type': 'set_field', 'itemId': item,
                                       'target': {'entity': entity}, 'value': {}},
            'findings': [], 'warnings': [], 'pipelineIds': []}


@pytest.fixture
def job(jobs_dir):
    jobs.ensure_job('j', fileName='x.pdf')
    store.seed_items('j', [q('D3'), q('H1')])
    store.set_answer('j', 'D3', 'yes', U)
    return 'j'


def send(job, bid, ids, cards=None):
    store.start_batch(job, bid, ids)
    store.finish_batch(job, bid, cards or [], {}, 0.0, 'm')


def test_seed_drops_untouched_items_whose_question_is_gone(job):
    store.add_comment(job, 'a pinned note', ['e2'], None, U)
    store.seed_items(job, [{**q('H1'), 'question': 'reworded?'}, q('H2')])  # D3 and the old H1 text are gone
    items = store.load(job)['items']
    assert 'D3' in items and items['D3']['answer'] == 'yes'  # answered: kept, the reviewer's work is not lost
    assert items['H1']['text'] == 'reworded?'  # untouched: follows the current question
    assert 'H2' in items
    assert any(i['kind'] == 'comment' for i in items.values())  # comments are never pruned
    store.seed_items(job, [q('H2')])
    assert 'H1' not in store.load(job)['items']  # untouched and no longer asked: dropped


def test_unknown_answer_stays_open_through_reseeding_and_can_be_replaced(job):
    state = jobs.read_artifact(job, store.ART)
    state['items']['H1'].pop('dontKnow', None)
    store.save(job, state)
    assert store.load(job)['items']['H1']['dontKnow'] is False

    store.set_answer(job, 'H1', 'previous answer', U)
    store.set_answer(job, 'H1', 'previous answer', U, dont_know=True)
    store.seed_items(job, [q('D3')])
    state = store.load(job)
    item = state['items']['H1']
    assert (item['dontKnow'], item['answer'], item['status'], item['tries']) == (True, '', 'draft', 0)
    assert [i['id'] for i in store.sendable(state)] == ['D3']
    with pytest.raises(ValueError, match='H1'):
        store.start_batch(job, 'b1', ['H1'])

    store.set_answer(job, 'H1', 'custom answer', U)
    assert [i['id'] for i in store.sendable(store.load(job))] == ['D3', 'H1']
    store.set_answer(job, 'H1', '', U, dont_know=True)
    store.set_answer(job, 'H1', '', U)
    assert store.load(job)['items']['H1']['dontKnow'] is False
    store.seed_items(job, [q('D3')])
    assert 'H1' not in store.load(job)['items']


def test_start_batch_counts_one_try_per_item(job):
    b, created = store.start_batch(job, 'b1', ['D3'])
    s = store.load(job)
    assert created and b['status'] == 'running'
    assert s['items']['D3']['tries'] == 1 and s['items']['D3']['status'] == 'sent'


def test_start_batch_same_id_is_idempotent(job):
    store.start_batch(job, 'b1', ['D3'])
    b, created = store.start_batch(job, 'b1', ['D3'])
    assert not created and store.load(job)['items']['D3']['tries'] == 1


def test_fourth_send_refused_item_locked(job):
    for n in range(3):
        send(job, f'b{n}', ['D3'], [card(f'c{n}', 'D3')])
        store.decide(job, f'c{n}', 'reject', U)
    s = store.load(job)
    assert s['items']['D3']['status'] == 'locked'
    assert store.sendable(s) == []
    with pytest.raises(ValueError):
        store.start_batch(job, 'b9', ['D3'])


def test_resolved_when_any_card_accepted(job):
    send(job, 'b1', ['D3'], [card('c1', 'D3'), card('c2', 'D3', 'x')])
    store.decide(job, 'c1', 'reject', U)
    assert store.load(job)['items']['D3']['status'] == 'sent'
    store.decide(job, 'c2', 'accept', U)
    assert store.load(job)['items']['D3']['status'] == 'resolved'


def test_no_change_resolves_without_a_decision(job):
    reason = 'Both records already match the drawing'
    outcome = {'id': 'c1', 'type': 'no_change', 'itemId': 'D3',
               'target': {}, 'value': {'reason': reason}}
    send(job, 'b1', ['D3'], [{'itemId': 'D3', 'change': outcome}])
    s = store.load(job)
    assert s['items']['D3']['status'] == 'resolved'
    assert s['items']['D3']['answer'] == 'yes'
    assert s['cards']['c1']['status'] == 'recorded'
    assert s['cards']['c1']['change']['value']['reason'] == reason
    assert store.sendable(s) == []
    assert store.accepted_changes(s) == []
    assert s['log'] == []
    for action in ('accept', 'reject'):
        with pytest.raises(ValueError, match='cannot be decided'):
            store.decide(job, 'c1', action, U)


def test_accepting_scoped_change_leaves_latest_missing_evidence_open(job):
    missing = {'itemId': 'D3', 'change': {'id': 'missing', 'type': 'unresolved', 'itemId': 'D3',
                                         'target': {}, 'value': {'needed': 'the other tanks'}}}
    send(job, 'b1', ['D3'], [card('c1', 'D3'), missing])
    store.decide(job, 'c1', 'accept', U)
    state = store.load(job)
    assert state['items']['D3']['status'] == 'unresolved'
    assert [change['id'] for change in store.accepted_changes(state)] == ['c1']
    send(job, 'b2', ['D3'], [{'itemId': 'D3', 'change': {
        'id': 'match', 'type': 'no_change', 'itemId': 'D3', 'target': {},
        'value': {'reason': 'The remaining items already match'},
    }}])
    assert store.load(job)['items']['D3']['status'] == 'resolved'


def test_unresolved_when_rejected_with_tries_left(job):
    send(job, 'b1', ['D3'], [card('c1', 'D3')])
    store.decide(job, 'c1', 'reject', U)
    s = store.load(job)
    assert s['items']['D3']['status'] == 'unresolved' and store.sendable(s)[0]['id'] == 'D3'


def test_fail_batch_gives_tries_back(job):
    store.start_batch(job, 'b1', ['D3'])
    store.fail_batch(job, 'b1', 'boom')
    s = store.load(job)
    assert s['items']['D3']['tries'] == 0 and s['items']['D3']['status'] == 'draft'
    assert s['batches']['b1']['status'] == 'failed' and s['batches']['b1']['error'] == 'boom'


def test_undo_takes_dependent_changes_with_it(job):
    send(job, 'b1', ['D3'], [card('A', 'D3'), card('B', 'D3'), card('C', 'D3', 'other')])
    for c in 'ABC':
        store.decide(job, c, 'accept', U)
    assert [x['id'] for x in store.accepted_changes(store.load(job))] == ['A', 'B', 'C']
    assert store.undo(job, 'A', U) == ['A', 'B']
    s = store.load(job)
    assert [s['cards'][c]['status'] for c in 'ABC'] == ['undone', 'undone', 'accepted']
    undo = [e for e in s['log'] if e['action'] == 'undo']
    assert len(undo) == 2 and all(e['user'] == U for e in undo)


def test_decide_is_idempotent(job):
    send(job, 'b1', ['D3'], [card('A', 'D3')])
    store.decide(job, 'A', 'accept', U)
    assert store.decide(job, 'A', 'accept', U)['status'] == 'accepted'
    assert len(store.load(job)['log']) == 1


def test_seed_is_idempotent_and_comment(job):
    store.seed_items('j', [q('D3')])
    assert store.load(job)['items']['D3']['answer'] == 'yes'
    c = store.add_comment(job, 'note', ['e1'], None, U)
    assert c['id'] == 'C1' and store.add_comment(job, 'n2', [], None, U)['id'] == 'C2'
    assert {i['id'] for i in store.sendable(store.load(job))} == {'D3', 'C1', 'C2'}


def test_undo_recomputes_item_status(job):
    send(job, 'b1', ['D3'], [card('A', 'D3')])
    store.decide(job, 'A', 'accept', U)
    assert store.load(job)['items']['D3']['status'] == 'resolved'
    store.undo(job, 'A', U)
    assert store.load(job)['items']['D3']['status'] == 'unresolved'


def test_decide_refused_on_undone_card(job):
    send(job, 'b1', ['D3'], [card('A', 'D3')])
    store.decide(job, 'A', 'accept', U)
    store.undo(job, 'A', U)
    with pytest.raises(ValueError):
        store.decide(job, 'A', 'accept', U)
    assert store.load(job)['cards']['A']['status'] == 'undone'


def test_start_batch_refuses_sent_item(job):
    store.start_batch(job, 'b1', ['D3'])
    with pytest.raises(ValueError):
        store.start_batch(job, 'b2', ['D3'])
    assert store.load(job)['items']['D3']['tries'] == 1


def test_duplicate_item_ids_count_once(job):
    b, _ = store.start_batch(job, 'b1', ['D3', 'D3'])
    assert b['itemIds'] == ['D3'] and store.load(job)['items']['D3']['tries'] == 1


def test_fail_batch_after_done_changes_nothing(job):
    send(job, 'b1', ['D3'], [card('A', 'D3')])
    b = store.fail_batch(job, 'b1', 'late')
    s = store.load(job)
    assert b['status'] == 'done' and s['items']['D3']['tries'] == 1 and s['batches']['b1']['error'] is None


def test_finish_batch_twice_keeps_decided_cards(job):
    send(job, 'b1', ['D3'], [card('A', 'D3')])
    store.decide(job, 'A', 'accept', U)
    store.finish_batch(job, 'b1', [card('A', 'D3')], {}, 0.0, 'm')
    s = store.load(job)
    assert s['cards']['A']['status'] == 'accepted' and s['batches']['b1']['cardIds'] == ['A']


def test_load_fills_defaults_in_old_records(jobs_dir):
    jobs.ensure_job('old')
    jobs.write_artifact('old', 'review', {
        'items': {}, 'log': [],
        'batches': {'b': {'id': 'b', 'itemIds': [], 'status': 'done', 'cardIds': ['c']}},
        'cards': {'c': {'id': 'c', 'batchId': 'b', 'itemId': 'D1', 'change': {'type': 'unresolved'}, 'status': 'pending',
                        'findings': [], 'warnings': [], 'pipelineIds': []}}})
    s = store.load('old')
    assert s['batches']['b']['dropped'] == [] and s['cards']['c']['needsCards'] == []


# --- fixup._cards: one bad preview must not sink the batch, a rejected proposal must not come back ---

OUT = {'entities': {'entities': [{'id': 'e1'}, {'id': 'e2'}]}, 'nodes': {'nodes': []}, 'interlocks': {'interlocks': []}}


def flag(item, entity, text='check this'):
    return {'itemId': item, 'type': 'add_flag', 'reason': 'r', 'evidence': 'e', 'drawingDisagrees': False,
            'target': [{'key': 'entity', 'value': json.dumps(entity)}], 'value': [{'key': 'text', 'value': json.dumps(text)}]}


@pytest.fixture
def cards_env(job, monkeypatch):
    """_cards with the heavy rebuild/preview parts stubbed; make_card just wraps the change."""
    monkeypatch.setattr(fixup, 'effective_outputs', lambda j: OUT)
    monkeypatch.setattr(fixup.jobs, 'read_effective', lambda *a: {})
    monkeypatch.setattr(fixup, 'IdMap', SimpleNamespace(from_step1=lambda *a: None))
    monkeypatch.setattr(fixup, 'current_findings', lambda j: [])
    monkeypatch.setattr(fixup, 'make_card', lambda j, c, m, baseline=None: {'itemId': c['itemId'], 'change': c})
    return job


def test_one_failed_preview_drops_that_change_and_keeps_the_rest(cards_env, monkeypatch):
    def make(job_id, change, m, baseline=None):
        if change['itemId'] == 'D3':
            raise RuntimeError('rebuild produced no nodes')
        return {'itemId': change['itemId'], 'change': change}
    monkeypatch.setattr(fixup, 'make_card', make)
    reply = {'changes': [flag('D3', 'e1'), flag('H1', 'e2')]}
    cards, dropped = fixup._cards(cards_env, 'b1', reply, {'D3', 'H1'})
    assert [c['itemId'] for c in cards] == ['H1']
    assert dropped == [{'itemId': 'D3', 'type': 'add_flag',
                        'reason': 'preview failed: rebuild produced no nodes'}]
    assert store.load(cards_env)['cards'] == {}  # nothing applied or stored


def reject_flag(job, text='check this', entity='e1'):
    change = {**fixup.check_change({**flag('D3', entity, text), 'target': {'entity': entity}, 'value': {'text': text}},
                                   OUT), 'id': 'old'}
    c = store.add_card(job, {'itemId': 'D3', 'change': change, 'findings': [], 'warnings': [], 'pipelineIds': []})
    store.decide(job, c['id'], 'reject', U)


def test_rejected_proposal_is_not_proposed_again_even_reworded(cards_env):
    reject_flag(cards_env, 'check this')
    cards, dropped = fixup._cards(cards_env, 'b2', {'changes': [flag('D3', 'e1', '  CHECK it again ')]}, {'D3'})
    assert cards == [] and dropped == [{'itemId': 'D3', 'type': 'add_flag',
                                        'reason': 'Rejected earlier: not proposed again'}]


def test_different_target_after_a_rejection_still_makes_a_card(cards_env):
    reject_flag(cards_env, 'check this', 'e1')
    cards, dropped = fixup._cards(cards_env, 'b2', {'changes': [flag('D3', 'e2', 'check this')]}, {'D3'})
    assert [c['itemId'] for c in cards] == ['D3'] and dropped == []


def test_signature_ignores_case_spacing_key_and_list_order_but_not_target_or_value():
    a = {'type': 'set_connection', 'target': {'entity': ' E1 '}, 'value': {'add': ['b', 'a'], 'remove': []}}
    b = {'type': 'set_connection', 'target': {'entity': 'e1'}, 'value': {'remove': [], 'add': ['A', 'b']}}
    assert signature(a) == signature(b)
    assert signature(a) != signature({**b, 'target': {'entity': 'e2'}})
    assert signature(a) != signature({**b, 'value': {'add': ['a'], 'remove': []}})
    f = {'type': 'add_flag', 'target': {'entity': 'e1'}, 'value': {'text': 'one'}}
    assert signature(f) == signature({**f, 'value': {'text': 'two'}})  # the flag text is not part of it
    assert signature(f) != signature({**f, 'target': {'node': 'n1'}})
