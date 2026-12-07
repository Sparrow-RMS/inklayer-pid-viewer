"""Persisted review state for one job: tray items, batches, change cards, accept/undo log.

Pure state. Rebuilding outputs after decide/undo is the caller's job (effective.refresh).
"""
from uuid import uuid4

from ..pipeline import jobs
from . import reuse
from .changes import READ_ONLY_TYPES, touched

MAX_TRIES = 3
ART = 'review'


def load(job_id):
    if jobs.has_artifact(job_id, ART):
        state = jobs.read_artifact(job_id, ART)
        for item in state['items'].values():
            item.setdefault('dontKnow', False)
        for b in state['batches'].values():  # D11: records from before these fields read as empty
            b.setdefault('dropped', [])
        for c in state['cards'].values():
            c.setdefault('needsCards', [])
        return state
    return {'items': {}, 'batches': {}, 'cards': {}, 'log': []}


def save(job_id, state):
    jobs.write_artifact(job_id, ART, state)


def _item(state, item_id):
    if item_id not in state['items']:
        raise KeyError(f'no review item {item_id}')
    return state['items'][item_id]


def _stamp(item, user):
    item['updatedBy'], item['updatedAt'] = user, jobs.now_iso()


def _untouched(item):
    return (item['kind'] == 'question' and item['status'] == 'draft' and not item['answer']
            and not item['dontKnow'] and not item['tries'])


def _reuse_recipient(item):
    return _untouched(item) and not item.get('updatedAt')


def _refresh_reuse(state):
    for item in state['items'].values():
        if item.get('answerScope') and item.get('_answerScopeId') != item.get('_questionScope', {}).get('id'):
            item['reuseNeedsReview'] = True
        if provenance := item.get('reusedFrom'):
            donor = state['items'].get(provenance['fromQuestionId'])
            suggestion = reuse.candidate(donor, item) if donor else None
            if not suggestion or suggestion['version'] != provenance['version']:
                item['reuseNeedsReview'] = True
    affected = set()
    for card in state['cards'].values():
        if card['status'] == 'pending' and not card_scope_is_current(state, card):
            card['status'] = 'stale'
            affected.add(card['itemId'])
    for item_id in affected:
        _recompute(state, item_id)


def _answer_version(item):
    if item.get('reuseNeedsReview'):
        return None
    return (item.get('reusedFrom') or {}).get('version') or item.get('_answerScopeVersion')


def card_scope_is_current(state, card):
    sent = state['batches'].get(card['batchId'], {}).get('answerVersions', {}).get(card['itemId'])
    return sent is None or sent == _answer_version(state['items'].get(card['itemId'], {}))


def public_item(item, state=None):
    public = {key: value for key, value in item.items() if not key.startswith('_')}
    if state is not None and _reuse_recipient(item) and item.get('_questionScope', {}).get('source'):
        suggestions = [suggestion for donor in state['items'].values() if (suggestion := reuse.candidate(donor, item))]
        if suggestions and len({s['answer'] for s in suggestions}) == 1:
            public['reuseSuggestion'] = suggestions[0]
    return public


def seed_items(job_id, questions):
    """Items follow the current questions. An item the reviewer has touched (answered, sent) is kept
    as it is; an untouched one follows its question's current wording, or goes when it is no longer asked."""
    state = load(job_id)
    current = {q['id'] for q in questions}
    for iid in [i for i, item in state['items'].items() if _untouched(item) and i not in current]:
        del state['items'][iid]
    for iid, item in state['items'].items():
        if iid not in current:
            item.pop('_questionScope', None)
    for q in questions:
        if q['id'] in state['items']:
            item = state['items'][q['id']]
            if _untouched(item):
                item.update(text=q.get('question', ''), entityIds=list(q.get('entityIds') or []),
                            nodeIds=list(q.get('nodeIds') or []))
        else:
            item = state['items'][q['id']] = {
                'id': q['id'], 'kind': 'question', 'questionId': q['id'], 'text': q.get('question', ''),
                'answer': '', 'dontKnow': False, 'entityIds': list(q.get('entityIds') or []), 'nodeIds': list(q.get('nodeIds') or []),
                'area': None, 'tries': 0, 'status': 'draft', 'updatedBy': None, 'updatedAt': None}
        if scope := q.get('scope'):
            item['_questionScope'] = scope
        else:
            item.pop('_questionScope', None)
    _refresh_reuse(state)
    save(job_id, state)


def _clear_answer_scope(item):
    for key in ('answerScope', '_answerScopeId', '_answerScopeVersion'):
        item.pop(key, None)


def set_answer(job_id, item_id, text, user, dont_know=False, answer_scope=None):
    state = load(job_id)
    item = _item(state, item_id)
    unknown = dont_know and item['kind'] == 'question'
    text = '' if unknown else text
    question_scope = item.get('_questionScope')
    if answer_scope is not None:
        if item.get('reusedFrom'):
            raise ValueError('A reused answer cannot be a source for another question')
        attested = reuse.validate_answer_scope(question_scope, text, answer_scope)
        if attested != item.get('answerScope') or text != item['answer'] or item.get('reuseNeedsReview'):
            item.update(answerScope=attested, _answerScopeId=question_scope['id'], _answerScopeVersion=uuid4().hex)
        item.pop('reuseNeedsReview', None)
    elif text != item['answer'] or unknown != item['dontKnow']:
        _clear_answer_scope(item)
        item.pop('reusedFrom', None)
        item.pop('reuseNeedsReview', None)
    item.update(answer=text, dontKnow=unknown)
    _stamp(item, user)
    _refresh_reuse(state)
    save(job_id, state)
    return item


def confirm_reuse(job_id, item_id, from_question_id, version, user):
    state = load(job_id)
    item = _item(state, item_id)
    suggestion = public_item(item, state).get('reuseSuggestion')
    if (not suggestion or suggestion['fromQuestionId'] != from_question_id
            or suggestion['version'] != version):
        raise ValueError('The earlier answer or this question has changed. Check the current review before confirming.')
    item['answer'] = suggestion.pop('answer')
    item['reusedFrom'] = suggestion
    _stamp(item, user)
    save(job_id, state)
    return item


def add_comment(job_id, text, entity_ids, area, user):
    state = load(job_id)
    n = 1 + sum(1 for i in state['items'].values() if i['kind'] == 'comment')
    item = {'id': f'C{n}', 'kind': 'comment', 'questionId': None, 'text': text, 'answer': '', 'dontKnow': False,
            'entityIds': list(entity_ids or []), 'nodeIds': [], 'area': area, 'tries': 0,
            'status': 'draft'}
    _stamp(item, user)
    state['items'][item['id']] = item
    save(job_id, state)
    return item


def has_content(item):
    if item['kind'] == 'question':
        return not item.get('dontKnow', False) and bool(item['answer'].strip())
    return bool(item['text'].strip())


def sendable(state):
    return [i for i in state['items'].values()
            if has_content(i) and not i.get('reuseNeedsReview')
            and i['status'] in ('draft', 'unresolved') and i['tries'] < MAX_TRIES]


def start_batch(job_id, batch_id, item_ids):
    state = load(job_id)
    if batch_id in state['batches']:
        return state['batches'][batch_id], False
    item_ids = list(dict.fromkeys(item_ids))
    for iid in item_ids:
        it = _item(state, iid)
        if it['dontKnow'] or it.get('reuseNeedsReview'):
            raise ValueError(f'item {iid} has no answer to send')
        if it['status'] in ('locked', 'sent') or it['tries'] >= MAX_TRIES:
            raise ValueError(f'item {iid} cannot be sent again')
    for iid in item_ids:
        state['items'][iid]['tries'] += 1
        state['items'][iid]['status'] = 'sent'
    batch = {'id': batch_id, 'itemIds': list(item_ids), 'status': 'running', 'startedAt': jobs.now_iso(),
             'endedAt': None, 'model': None, 'usage': None, 'costUsd': None, 'error': None, 'cardIds': [], 'dropped': []}
    versions = {iid: version for iid in item_ids if (version := _answer_version(state['items'][iid]))}
    if versions:
        batch['answerVersions'] = versions
    state['batches'][batch_id] = batch
    save(job_id, state)
    return batch, True


def _recompute(state, item_id):
    item = state['items'][item_id]
    cards = [c for c in state['cards'].values() if c['itemId'] == item_id]
    real = [c for c in cards if c['change'].get('type') not in READ_ONLY_TYPES]
    if any(c['status'] == 'pending' for c in real):
        item['status'] = 'sent'
        return
    # An accepted edit from a partial reply does not settle the rest of the latest answer.
    latest = next((b for b in reversed(state['batches'].values())
                   if b['status'] == 'done' and item_id in b['itemIds']), None)
    still_open = latest is not None and any(
        c['batchId'] == latest['id'] and c['change'].get('type') == 'unresolved' for c in cards)
    if not still_open and (any(c['status'] == 'accepted' for c in real) or any(
            c['status'] == 'recorded' and c['change'].get('type') == 'no_change' for c in cards)):
        item['status'] = 'resolved'
    else:
        item['status'] = 'locked' if item['tries'] >= MAX_TRIES else 'unresolved'


def _card_node_metadata(card):
    return {key: card[key] for key in ('targetNodeUuids', 'affectedNodeUuids', 'nodeTargetsResolved') if key in card}


def finish_batch(job_id, batch_id, cards, usage, cost, model, dropped=()):
    state = load(job_id)
    batch = state['batches'][batch_id]
    if batch['status'] != 'running':
        return batch
    for c in cards:
        cid = c['change']['id']
        state['cards'][cid] = {
            'id': cid, 'batchId': batch_id, 'itemId': c.get('itemId') or c['change'].get('itemId'),
            'change': c['change'], 'status': 'recorded' if c['change']['type'] == 'no_change' else 'pending',
            'findings': c.get('findings', []),
            'warnings': c.get('warnings', []), 'pipelineIds': c.get('pipelineIds', []),
            'needsCards': c.get('needsCards', []), 'decidedBy': None, 'decidedAt': None,
            **_card_node_metadata(c)}
        batch['cardIds'].append(cid)
    batch.update(status='done', endedAt=jobs.now_iso(), usage=usage, costUsd=cost, model=model, dropped=list(dropped))
    for iid in batch['itemIds']:
        _recompute(state, iid)
    save(job_id, state)
    return batch


def add_card(job_id, card):
    """A manual card (batchId 'manual'): pending, not a try."""
    state = load(job_id)
    n = 1 + sum(1 for c in state['cards'].values() if c['batchId'] == 'manual')
    cid = f'manual-{n}'
    change = {**card['change'], 'id': cid}
    state['cards'][cid] = {
        'id': cid, 'batchId': 'manual', 'itemId': card['itemId'], 'change': change, 'status': 'pending',
        'findings': card['findings'], 'warnings': card['warnings'], 'pipelineIds': card['pipelineIds'],
        'needsCards': [], 'decidedBy': None, 'decidedAt': None,
        **_card_node_metadata(card)}
    _recompute(state, card['itemId'])
    save(job_id, state)
    return state['cards'][cid]


def fail_batch(job_id, batch_id, error):
    state = load(job_id)
    batch = state['batches'][batch_id]
    if batch['status'] != 'running':
        return batch
    for iid in batch['itemIds']:
        it = state['items'][iid]
        it['tries'] = max(0, it['tries'] - 1)
        if it['status'] == 'sent':
            it['status'] = 'draft'
    batch.update(status='failed', endedAt=jobs.now_iso(), error=error)
    save(job_id, state)
    return batch


def _log(state, change_id, action, user):
    # before/after/fingerprint are filled by Task 7.
    state['log'].append({'changeId': change_id, 'action': action, 'user': user, 'at': jobs.now_iso(),
                         'before': None, 'after': None, 'fingerprint': None})


def decide(job_id, change_id, action, user):
    if action not in ('accept', 'reject'):
        raise ValueError(f'bad action {action}')
    state = load(job_id)
    card = state['cards'][change_id]
    if card['status'] not in ('pending', 'accepted', 'rejected'):
        raise ValueError(f'{change_id} is {card["status"]} and cannot be decided')
    new = 'accepted' if action == 'accept' else 'rejected'
    if card['status'] == new:
        return card
    card.update(status=new, decidedBy=user, decidedAt=jobs.now_iso())
    _log(state, change_id, action, user)
    _recompute(state, card['itemId'])
    save(job_id, state)
    return card


def _accepted_order(state):
    seen = []
    for e in state['log']:  # a re-accepted card moves to its latest accept
        if e['action'] == 'accept':
            if e['changeId'] in seen:
                seen.remove(e['changeId'])
            seen.append(e['changeId'])
    return [c for c in seen if state['cards'][c]['status'] == 'accepted']


def undo(job_id, change_id, user):
    state = load(job_id)
    if state['cards'][change_id]['status'] != 'accepted':
        raise ValueError(f'{change_id} is not accepted')
    order = _accepted_order(state)
    def dependencies(card):
        nodes = {f"node-uuid:{node_uuid}" for key in ('targetNodeUuids', 'affectedNodeUuids')
                 for node_uuid in card.get(key, [])}
        return touched(card['change']) | nodes

    out, hit = [change_id], dependencies(state['cards'][change_id])
    # One pass in accept order is transitive: a card can only depend on earlier ones.
    for cid in order[order.index(change_id) + 1:]:
        t = dependencies(state['cards'][cid])
        if t & hit:
            out.append(cid)
            hit |= t
    for cid in out:
        state['cards'][cid].update(status='undone', decidedBy=user, decidedAt=jobs.now_iso())
        _log(state, cid, 'undo', user)
    for iid in {state['cards'][c]['itemId'] for c in out}:
        _recompute(state, iid)
    save(job_id, state)
    return out


def accepted_changes(state):
    return [state['cards'][c]['change'] for c in _accepted_order(state)]
