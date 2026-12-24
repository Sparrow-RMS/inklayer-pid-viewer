"""Reviewer edits to the node breakdown, and the chat assistant that makes them."""
import json
import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from hazop_agent import chat
from hazop_agent.errors import AUTH
from hazop_agent.pipeline import edits, jobs
from hazop_agent.server import app
from hazop_agent.worksheets import db_path

from .test_public_errors import assert_logged, provider_down

client = TestClient(app)
JOB = 'pid-sample-8c299cdeb0b7'


def _node(i, entity_ids, typical_of=None, revised=False):
    hazop = {'localId': f'N{i}', 'name': f'Tank {i}', 'boundaryFrom': [], 'boundaryTo': [], 'equipmentTags': [f'TK-0{i}'],
             'designIntent': f'store in TK-0{i}', 'designConditions': {'pressure': 'ATM', 'temperature': 'AMB', 'material': 'CS', 'source': ''},
             'controlLoops': [], 'interlockRefs': [f'I-0{i}'], 'reliefDevices': [], 'parameters': [], 'vacuumProtection': None,
             'keyDeviations': [], 'operatingModes': [], 'utilitiesAsSafeguards': [], 'typicalOf': typical_of,
             'typicalOfName': 'Tank 1' if typical_of else None, 'differencesFromTypical': [], 'revisedScope': revised,
             'justification': [{'rule': 'O1', 'reason': 'holding entity'}], 'unverified': []}
    return {'id': f'p0-node-{i}', 'page': 0, 'label': f'N{i} Tank {i}', 'description': '', 'categories': ['storage'],
            'processIds': [f'pr{i}'], 'memberCount': 1, 'entityIds': entity_ids, 'primaryEquipmentIds': entity_ids[:1],
            'bbox': {'x': 0.1 * i, 'y': 0.1, 'width': 0.1, 'height': 0.1},
            'routes': [{'entityId': f's{i}', 'points': [{'x': 0.1 * i, 'y': 0.1}, {'x': 0.1 * i + 0.05, 'y': 0.1}], 'flow': True}],
            'hazop': hazop}


def make_job():
    jobs.ensure_job(JOB, fileName='pid-sample.pdf')
    jobs.write_artifact(JOB, 'step3', {'pages': [{'pageIndex': 0, 'nodes': [
        _node(1, ['a', 'b']), _node(2, ['c', 'd'], typical_of='p0-node-1'), _node(3, ['e'], typical_of='p0-node-2')]}]})


def worksheet_row(node_id):
    r = client.post(f'/agent/hazop/studies/{JOB}/deviations', json={'nodeId': node_id, 'nodeLabel': 'x', 'parameter': 'Flow',
                                                                       'guideword': 'NO', 'deviation': f'no flow {node_id}'})
    return r.json()['id']


def nodes_of(document):
    return [(n['id'], n['label']) for p in document['pages'] for n in p['nodes']]


def test_a_merge_combines_the_nodes_renumbers_them_and_moves_worksheet_rows(jobs_dir):
    make_job()
    row = worksheet_row('p0-node-2')
    edit, doc = edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'], 'HSD tanks receipt', 'same process')
    assert nodes_of(doc) == [('p0-node-1', 'N1 HSD tanks receipt'), ('p0-node-3', 'N3 Tank 3')]  # numbers stay
    merged = doc['pages'][0]['nodes'][0]
    assert merged['entityIds'] == ['a', 'b', 'c', 'd'] and len(merged['routes']) == 2
    assert merged['hazop']['interlockRefs'] == ['I-01', 'I-02'] and merged['hazop']['typicalOf'] is None
    assert merged['hazop']['justification'][-1]['reason'].startswith('Merged by the reviewer: N1 Tank 1, N2 Tank 2 (same process)')
    # a node typical of a merged-away node is typical of the merged one now
    assert doc['pages'][0]['nodes'][1]['hazop']['typicalOf'] == 'p0-node-1'
    with sqlite3.connect(db_path()) as conn:
        assert conn.execute('SELECT node_id, node_label FROM hazop_deviations WHERE id = ?', (row,)).fetchone() == (
            'p0-node-1', 'N1 HSD tanks receipt')
    # kept with the job, on top of the untouched pipeline result
    assert edits.current_document(JOB) == doc and len(jobs.read_artifact(JOB, 'step3')['pages'][0]['nodes']) == 3
    # undo brings back both nodes and the worksheet row
    edits.undo_last(JOB)
    assert len(nodes_of(edits.current_document(JOB))) == 3
    with sqlite3.connect(db_path()) as conn:
        assert conn.execute('SELECT node_id FROM hazop_deviations WHERE id = ?', (row,)).fetchone() == ('p0-node-2',)


def test_an_edit_whose_nodes_changed_in_a_rerun_is_not_applied(jobs_dir):
    make_job()
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    doc = jobs.read_artifact(JOB, 'step3')
    doc['pages'][0]['nodes'][1]['entityIds'] = ['c', 'z']  # step 3 re-run: node 2 is something else now
    jobs.write_artifact(JOB, 'step3', doc)
    applied, stale = edits.apply_edits(doc, edits.load_edits(JOB, 'step3'))
    assert len(stale) == 1 and len(nodes_of(applied)) == 3


def test_rename_and_bad_merges(jobs_dir):
    make_job()
    _, doc = edits.rename_node(JOB, 'p0-node-3', 'MS tank')
    assert ('p0-node-3', 'N3 MS tank') in nodes_of(doc)
    for ids in (['p0-node-1'], ['p0-node-1', 'p0-node-9']):
        try:
            edits.merge_nodes(JOB, ids)
            raise AssertionError('should not merge')
        except ValueError:
            pass


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def scripted(monkeypatch, *replies):
    chat._agents.clear()
    monkeypatch.setattr(chat, 'ChatOpenAI', lambda **kwargs: ScriptedModel(messages=iter(replies)))


def stream(message):
    r = client.post('/agent/chat', json={'threadId': JOB, 'message': message})
    assert r.status_code == 200, r.text
    return [json.loads(line) for line in r.text.splitlines() if line.strip()]


def test_the_chat_merges_on_the_drawings_thread_and_keeps_the_conversation(jobs_dir, monkeypatch):
    make_job()
    scripted(monkeypatch,
             AIMessage('', tool_calls=[{'name': 'merge_nodes', 'id': 'c1',
                                        'args': {'node_ids': ['p0-node-1', 'p0-node-2'], 'new_name': '', 'reason': 'same process'}}]),
             AIMessage('Merged N1 and N2 into one node; the drawing now has 2 nodes.'))
    events = stream('node 1 and node 2 are the same process, make them one node')
    assert [e['type'] for e in events] == ['tool', 'nodes', 'message']
    assert len(events[1]['document']['pages'][0]['nodes']) == 2
    assert events[2]['text'].startswith('Merged N1 and N2')
    # the thread is the drawing: the conversation comes back for it, and only for it
    history = client.get(f'/agent/chat/{JOB}').json()['messages']
    assert [m['role'] for m in history] == ['user', 'assistant']
    assert client.get('/agent/chat/another-drawing-000000000000').json()['messages'] == []
    # the system prompt carried the drawing's current nodes
    assert 'N1 Tank 1 + Tank 2' in chat.nodes_summary(JOB)


def test_a_failing_provider_reaches_the_chat_as_public_text(jobs_dir, monkeypatch, caplog):
    async def broken(*args, **kwargs):
        raise provider_down()
        yield
    monkeypatch.setattr(chat, 'chat', broken)

    with caplog.at_level(logging.WARNING):
        assert stream('hi') == [{'type': 'error', 'message': AUTH}]
    assert_logged(caplog)


def test_the_chat_needs_a_thread_and_a_message(jobs_dir):
    assert client.post('/agent/chat', json={'message': 'hi'}).status_code == 422


def test_a_worksheet_comment_keeps_its_display_line_beside_the_full_message(jobs_dir, monkeypatch):
    make_job()
    scripted(monkeypatch, AIMessage('Noted.'))
    r = client.post('/agent/chat', json={'threadId': JOB, 'message': 'FULL ROW JSON', 'display': '  Comment on 1.1 cause  '})
    assert r.status_code == 200, r.text
    history = client.get(f'/agent/chat/{JOB}').json()['messages']
    assert history[0] == {'role': 'user', 'text': 'FULL ROW JSON', 'display': 'Comment on 1.1 cause'}
    assert history[1]['role'] == 'assistant'


def test_a_long_display_is_cut_and_a_non_string_one_ignored(jobs_dir, monkeypatch):
    make_job()
    scripted(monkeypatch, AIMessage('a'), AIMessage('b'))
    client.post('/agent/chat', json={'threadId': JOB, 'message': 'one', 'display': 'x' * 500})
    client.post('/agent/chat', json={'threadId': JOB, 'message': 'two', 'display': {'a': 1}})
    users = [m for m in client.get(f'/agent/chat/{JOB}').json()['messages'] if m['role'] == 'user']
    assert users[0]['display'] == 'x' * 300 and users[1]['display'] is None


def test_a_message_over_20000_characters_is_refused(jobs_dir, monkeypatch):
    scripted(monkeypatch)
    r = client.post('/agent/chat', json={'threadId': JOB, 'message': 'x' * 20001})
    assert r.status_code == 422
    assert client.get(f'/agent/chat/{JOB}').json()['messages'] == []


def test_a_turn_saved_before_display_existed_still_loads(jobs_dir, monkeypatch):
    make_job()
    scripted(monkeypatch, AIMessage('Noted.'))
    stream('plain old message')  # no display key at all
    history = client.get(f'/agent/chat/{JOB}').json()['messages']
    assert history[0]['text'] == 'plain old message' and not history[0]['display']


def test_only_the_newest_three_worksheet_comments_keep_their_row_data_in_the_prompt(monkeypatch):
    from langchain_core.messages import HumanMessage
    msgs = [HumanMessage('plain question', id='p')]
    msgs += [HumanMessage(f'ROW DATA {i}', additional_kwargs={'display': f'short {i}'}, id=f'm{i}') for i in range(5)]
    msgs.append(AIMessage('reply'))
    # _prompt needs the drawing's manifest; the compaction is all that is under test
    monkeypatch.setattr(chat.jobs, 'read_manifest', lambda job_id: {})
    monkeypatch.setattr(chat, 'nodes_summary', lambda job_id: '')
    out = chat._prompt({'messages': msgs}, {'configurable': {'thread_id': JOB}})
    assert [m.content for m in out[1:]] == ['plain question', 'short 0', 'short 1', 'ROW DATA 2', 'ROW DATA 3', 'ROW DATA 4', 'reply']
    assert msgs[1].content == 'ROW DATA 0'  # the stored thread is untouched


def test_the_display_line_is_not_sent_to_the_model_api():
    from langchain_core.messages import HumanMessage
    from langchain_openai.chat_models.base import _convert_message_to_dict
    m = HumanMessage('row data', additional_kwargs={'display': 'Comment on 1.1 cause'})
    assert 'display' not in _convert_message_to_dict(m)


def test_a_merge_moves_legacy_rows_with_no_uuid_with_the_node_id_and_undo_returns_them(jobs_dir):
    from hazop_agent import node_identity
    jobs.ensure_job(JOB, fileName='pid-sample.pdf')
    step1 = {'pages': [{'pageIndex': 0, 'entities': [
        {'id': e, 'category': 'equipment', 'tag': e.upper(), 'type': 'tank', 'attributes': [], 'bbox': {'x': x, 'y': .1, 'width': .1, 'height': .1}}
        for e, x in (('e1', .1), ('e2', .5))]}]}
    jobs.write_artifact(JOB, 'step1', step1)
    jobs.write_artifact(JOB, 'step3', {'pages': [{'pageIndex': 0, 'nodes': [
        {**_node(1, ['e1']), 'bbox': {'x': .1, 'y': .1, 'width': .1, 'height': .1}},
        {**_node(2, ['e2']), 'bbox': {'x': .5, 'y': .1, 'width': .1, 'height': .1}}]}]})
    legacy = worksheet_row('p0-node-2')  # written before the nodes had identities: node_uuid is NULL
    jobs.write_artifact(JOB, 'step3', node_identity.assign_node_uuids(JOB, jobs.read_artifact(JOB, 'step3'), step1=step1))

    _, doc = edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'], 'merged')
    target = doc['pages'][0]['nodes'][0]
    with sqlite3.connect(db_path()) as conn:  # moved by node id as before, but still unattached: a person confirms ownership
        assert conn.execute('SELECT node_id, node_label, node_uuid FROM hazop_deviations WHERE id = ?', (legacy,)).fetchone() == (
            'p0-node-1', target['label'], None)
    r = client.post(f'/agent/hazop/studies/{JOB}/nodes/p0-node-1/attach-legacy', json={'deviationIds': [legacy], 'nodeUuid': target['nodeUuid']})
    assert r.status_code == 200

    edits.undo_last(JOB)  # back to the node they came from, as they were then (unattached)
    with sqlite3.connect(db_path()) as conn:
        assert conn.execute('SELECT node_id, node_uuid FROM hazop_deviations WHERE id = ?', (legacy,)).fetchone() == ('p0-node-2', None)


def test_chat_uses_its_own_model_setting(monkeypatch):
    from hazop_agent.pipeline import llm

    for name in ('CHAT_MODEL', 'PIPELINE_MODEL', 'OPENAI_MODEL'):
        monkeypatch.delenv(name, raising=False)
    assert llm.chat_model_name() == 'gpt-6.1-terra'
    monkeypatch.setenv('PIPELINE_MODEL', 'gpt-pipeline')  # the pipeline's setting doesn't move the chat
    assert llm.chat_model_name() == 'gpt-6.1-terra'
    monkeypatch.setenv('CHAT_MODEL', 'gpt-other')
    assert llm.chat_model_name() == 'gpt-other'


def test_a_rejected_node_is_not_merged(jobs_dir):
    from hazop_agent import node_identity, worksheets
    make_job()
    step1 = {'pages': [{'pageIndex': 0, 'entities': [
        {'id': e, 'category': 'equipment', 'tag': e.upper(), 'bbox': {'x': 0.1 * i, 'y': 0.2, 'width': 0.05, 'height': 0.05}} for i, e in enumerate('abcde', 1)]}]}
    jobs.write_artifact(JOB, 'step1', step1)
    node_identity.assign_node_uuids(JOB, jobs.read_artifact(JOB, 'step3'), step1=step1, publish=lambda d: jobs.write_artifact(JOB, 'step3', d))
    second = edits.current_document(JOB)['pages'][0]['nodes'][1]['nodeUuid']
    worksheets.set_node_status(JOB, second, worksheets.NodeStatusIn(status='rejected'))
    for ids in (['p0-node-1', 'p0-node-2'], ['p0-node-2', 'p0-node-3']):
        with pytest.raises(ValueError, match='rejected'):
            edits.merge_nodes(JOB, ids)
    assert len(nodes_of(edits.current_document(JOB))) == 3
    worksheets.set_node_status(JOB, second, worksheets.NodeStatusIn(status='pending'))
    edits.merge_nodes(JOB, ['p0-node-1', 'p0-node-2'])
    assert len(nodes_of(edits.current_document(JOB))) == 2
