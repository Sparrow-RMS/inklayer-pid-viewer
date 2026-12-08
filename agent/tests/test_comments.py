"""Worksheet comments: threads pinned to items, author-or-admin rules, anchor sweep."""
import pytest
from fastapi.testclient import TestClient

from hazop_agent import worksheets
from hazop_agent.auth import _connect as auth_connect
from hazop_agent.auth import current_user
from hazop_agent.pipeline import edits
from hazop_agent.server import app

from .conftest import user_as

client = TestClient(app)
STUDY = 'pid-sample-8c299cdeb0b7'
H = '/agent/hazop'


def sign_in(role, name=None):
    user = user_as(role)
    if name:
        user = {**user, 'id': f'test-{name}', 'name': name}
    with auth_connect() as conn:
        conn.execute("INSERT OR IGNORE INTO users (id, email, name, role, password_hash, created_at) VALUES (?,?,?,?,'x','now')",
                     (user['id'], user['email'] if not name else f'{name}@example.com', user['name'], role))
    app.dependency_overrides[current_user] = lambda: user


def deviation(node='n1', cause=True):
    body = {'nodeId': node, 'nodeLabel': 'N', 'deviation': 'No flow',
            'causes': [{'text': 'pump trip', 'consequences': [{'text': 'dry run', 'safeguards': [{'text': 'trip'}], 'recommendations': [{'text': 'add alarm'}]}]}] if cause else []}
    r = client.post(f'{H}/studies/{STUDY}/deviations', json=body)
    assert r.status_code == 201, r.text
    return r.json()


def comment(anchors, body='check this', expect=201):
    r = client.post(f'{H}/studies/{STUDY}/comments', json={'anchors': anchors, 'body': body})
    assert r.status_code == expect, r.text
    return r.json()


def threads(node=None):
    r = client.get(f'{H}/studies/{STUDY}/comments', params={'nodeId': node} if node else {})
    assert r.status_code == 200
    return r.json()['threads']


@pytest.fixture
def dev(jobs_dir):
    sign_in('admin')
    return deviation()


def a(kind, item, **extra):
    return {'kind': kind, 'itemId': item['id'], **extra}


def test_create_with_several_anchors_and_read_back(dev):
    cause = dev['causes'][0]
    sign_in('member')
    t = comment([a('deviations', dev, field='deviation', quote='flow', quoteStart=3, quoteEnd=7), a('causes', cause)])
    assert t['status'] == 'open' and t['kind'] == 'comment'
    assert t['createdBy'] == {'id': 'test-member', 'name': 'Member'}
    assert [(x['kind'], x['quote'], x['quoteStart']) for x in t['anchors']] == [('deviations', 'flow', 3), ('causes', None, None)]
    c = t['comments'][0]
    assert c['body'] == 'check this' and c['author'] == {'id': 'test-member', 'name': 'Member', 'role': 'member'} and c['editedAt'] is None
    assert threads() == [t]


def test_invalid_anchors_and_bodies_are_rejected(dev):
    other = deviation()
    assert comment([], expect=422)
    comment([a('deviations', dev), a('deviations', dev)], expect=422)  # same item twice
    comment([a('deviations', dev)] * 51, expect=422)
    comment([a('deviations', dev, quote='x' * 5001)], expect=422)
    comment([a('deviations', dev, field='f' * 51)], expect=422)
    comment([a('deviations', dev, quoteStart=-1)], expect=422)
    comment([a('deviations', dev, quoteStart=5, quoteEnd=2)], expect=422)
    comment([{'kind': 'deviations', 'itemId': 'i' * 101}], expect=422)
    comment([{'kind': 'causes', 'itemId': 'nope'}], expect=422)
    comment([{'kind': 'widgets', 'itemId': dev['id']}], expect=422)
    comment([a('deviations', dev)], body='   ', expect=422)
    comment([a('deviations', dev)], body='x' * 5001, expect=422)
    # an item of another study
    r = client.post(f'{H}/studies/other-study/comments', json={'anchors': [a('deviations', other)], 'body': 'hi'})
    assert r.status_code == 422
    assert threads() == []


def test_reply_edit_rules_and_edited_at(dev):
    sign_in('member', 'ann')
    t = comment([a('deviations', dev)])
    first = t['comments'][0]['id']
    r = client.post(f'{H}/comment-threads/{t["id"]}/replies', json={'body': 'reply'})
    assert r.status_code == 200 and len(r.json()['comments']) == 2
    sign_in('member', 'bob')
    assert client.patch(f'{H}/comments/{first}', json={'body': 'hijack'}).status_code == 403
    sign_in('member', 'ann')
    edited = client.patch(f'{H}/comments/{first}', json={'body': 'better'}).json()
    assert edited['comments'][0]['body'] == 'better' and edited['comments'][0]['editedAt']
    sign_in('admin')
    assert client.patch(f'{H}/comments/{first}', json={'body': 'admin edit'}).status_code == 200
    assert client.patch(f'{H}/comments/{first}', json={'body': ''}).status_code == 422
    assert client.patch(f'{H}/comments/nope', json={'body': 'x'}).status_code == 404


def test_delete_rules_reply_versus_first_comment(dev):
    sign_in('member', 'ann')
    t = comment([a('deviations', dev)])
    first = t['comments'][0]['id']
    sign_in('member', 'bob')
    reply = client.post(f'{H}/comment-threads/{t["id"]}/replies', json={'body': 'reply'}).json()['comments'][1]['id']
    sign_in('member', 'ann')
    assert client.delete(f'{H}/comments/{reply}').status_code == 403  # not hers
    sign_in('member', 'bob')
    left = client.delete(f'{H}/comments/{reply}')
    assert left.status_code == 200 and [c['id'] for c in left.json()['comments']] == [first]
    assert client.delete(f'{H}/comments/{first}').status_code == 403
    sign_in('member', 'ann')
    assert client.delete(f'{H}/comments/{first}').status_code == 204  # the opening comment takes the thread with it
    assert threads() == []
    t = comment([a('deviations', dev)])
    sign_in('member', 'bob')
    assert client.delete(f'{H}/comment-threads/{t["id"]}').status_code == 403
    sign_in('admin')
    assert client.delete(f'{H}/comment-threads/{t["id"]}').status_code == 204
    assert threads() == []


def test_resolve_and_reopen(dev):
    sign_in('member')
    t = comment([a('deviations', dev)])
    r = client.patch(f'{H}/comment-threads/{t["id"]}', json={'status': 'resolved'}).json()
    assert r['status'] == 'resolved' and r['resolvedBy'] == 'test-member' and r['resolvedAt']
    assert threads()[0]['status'] == 'resolved'
    assert client.patch(f'{H}/comment-threads/{t["id"]}', json={'status': 'open'}).json()['status'] == 'open'
    assert client.patch(f'{H}/comment-threads/{t["id"]}', json={'status': 'done'}).status_code == 422


def test_move_pin_keeps_the_quote_only_for_the_same_item(dev):
    cause = dev['causes'][0]
    sign_in('member', 'ann')
    t = comment([a('deviations', dev, quote='flow', quoteStart=3, quoteEnd=7)])
    same = client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': [a('deviations', dev, quote='flow', quoteStart=3, quoteEnd=7)]}).json()
    assert same['anchors'][0]['quote'] == 'flow'
    moved = client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': [a('causes', cause, quote='pump')]})
    assert moved.status_code == 200
    assert [(x['kind'], x['itemId'], x['quote']) for x in moved.json()['anchors']] == [('causes', cause['id'], None)]
    sign_in('member', 'bob')
    assert client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': [a('deviations', dev)]}).status_code == 403
    sign_in('admin')
    assert client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': [a('deviations', dev)]}).status_code == 200
    assert client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': []}).status_code == 422
    assert client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': [a('deviations', dev)] * 2}).status_code == 422
    assert client.patch(f'{H}/comment-threads/{t["id"]}/anchors', json={'anchors': [{'kind': 'causes', 'itemId': 'nope'}]}).status_code == 422


def test_node_filter_uses_the_items_in_the_nodes_tree(dev):
    other = deviation(node='n2')
    on_cause = comment([a('causes', dev['causes'][0])])
    second = comment([a('deviations', other)])
    both = comment([a('safeguards', dev['causes'][0]['consequences'][0]['safeguards'][0]), a('deviations', other)])
    assert {t['id'] for t in threads('n1')} == {on_cause['id'], both['id']}
    assert {t['id'] for t in threads('n2')} == {t['id'] for t in (both, second)}
    assert len(threads()) == 3
    assert threads('empty-node') == []


def test_viewer_reads_but_cannot_write(dev):
    t = comment([a('deviations', dev)])
    first = t['comments'][0]['id']
    sign_in('viewer')
    assert len(threads()) == 1
    assert client.post(f'{H}/studies/{STUDY}/comments', json={'anchors': [a('deviations', dev)], 'body': 'hi'}).status_code == 403
    assert client.post(f'{H}/comment-threads/{t["id"]}/replies', json={'body': 'hi'}).status_code == 403
    assert client.patch(f'{H}/comments/{first}', json={'body': 'x'}).status_code == 403
    assert client.delete(f'{H}/comments/{first}').status_code == 403
    assert client.patch(f'{H}/comment-threads/{t["id"]}', json={'status': 'resolved'}).status_code == 403
    assert client.delete(f'{H}/comment-threads/{t["id"]}').status_code == 403
    assert len(threads()) == 1


def test_deleting_an_ancestor_sweeps_descendant_anchors_and_orphan_threads(dev):
    cause = dev['causes'][0]
    cons = cause['consequences'][0]
    orphan = comment([a('safeguards', cons['safeguards'][0])])
    survivor = comment([a('recommendations', cons['recommendations'][0]), a('deviations', dev)])
    assert client.delete(f'{H}/causes/{cause["id"]}').status_code == 204
    left = {t['id']: t for t in threads()}
    assert orphan['id'] not in left
    assert [x['kind'] for x in left[survivor['id']]['anchors']] == ['deviations']
    assert client.delete(f'{H}/deviations/{dev["id"]}').status_code == 204
    assert threads() == []


def test_replacing_a_nodes_worksheet_sweeps_its_threads(dev, monkeypatch):
    keep = deviation(node='n2')
    comment([a('causes', dev['causes'][0])])
    kept = comment([a('causes', keep['causes'][0])])
    # what generate(replace=True) does in worksheets._draft_and_save, minus the model call
    async def fake(study_id, node_id):
        return {'rows': [], 'warnings': [], 'draft': {'notes': ''}}
    monkeypatch.setattr('hazop_agent.pipeline.step4.generate.generate', fake)
    import asyncio
    asyncio.run(worksheets._draft_and_save(STUDY, 'n1', True))
    assert [t['id'] for t in threads()] == [kept['id']]


def test_chat_merge_keeps_threads_visible_under_the_target_node(dev):
    t = comment([a('causes', dev['causes'][0])])
    edits._move_worksheets(STUDY, [([dev['id']], 'n9', 'merged')])
    assert [x['id'] for x in threads('n9')] == [t['id']]
    assert threads('n1') == []


def test_deleting_a_user_keeps_their_comments_as_removed_user(dev):
    sign_in('member', 'ann')
    t = comment([a('deviations', dev)])
    sign_in('admin')
    client.post(f'{H}/comment-threads/{t["id"]}/replies', json={'body': 'admin reply'})
    assert client.delete('/agent/users/test-ann').status_code == 204
    (kept,) = threads()
    assert kept['createdBy'] == {'id': None, 'name': 'Removed user'}
    assert kept['comments'][0]['author'] == {'id': None, 'name': 'Removed user', 'role': None}
    assert kept['comments'][1]['author']['name'] == 'Admin'
    first = kept['comments'][0]['id']
    sign_in('member', 'bob')
    assert client.patch(f'{H}/comments/{first}', json={'body': 'x'}).status_code == 403
    assert client.delete(f'{H}/comment-threads/{t["id"]}').status_code == 403
    sign_in('admin')
    assert client.patch(f'{H}/comments/{first}', json={'body': 'x'}).status_code == 200
    assert client.delete(f'{H}/comments/{first}').status_code == 204
