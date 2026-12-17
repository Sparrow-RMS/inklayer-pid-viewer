"""Step 4: drafting one node's worksheet (the model call is replaced)."""
import logging

import pytest
from fastapi.testclient import TestClient

from hazop_agent.errors import AUTH
from hazop_agent.pipeline import jobs
from hazop_agent.pipeline.step4 import generate as step4
from hazop_agent.server import app

from .conftest import FIXTURE_PDF, TEST_TENANT, add_test_user, user_as
from .test_public_errors import assert_clean, assert_logged, provider_down

client = TestClient(app)
JOB = 'pid-sample-8c299cdeb0b7'
API = '/agent/hazop'


def _entity(eid, category, tag):
    return {'id': eid, 'category': category, 'tag': tag, 'type': category, 'description': '', 'attributes': [],
            'bbox': {'x': 0.2, 'y': 0.2, 'width': 0.05, 'height': 0.05}}


def _untagged_valve(eid):
    return {**_entity(eid, 'valve', None), 'type': 'gate valve', 'attributes': [{'key': 'size', 'value': '6"'}], 'connectsTo': ['l1']}


def make_job():
    jobs.stash_source(JOB, FIXTURE_PDF.read_bytes())
    jobs.write_artifact(JOB, 'step1', {'pages': [{'pageIndex': 0, 'drawingMeta': {'notes': [{'ref': '8', 'text': 'Earthing interlock on loading'}]},
        'entities': [
        _entity('e1', 'equipment', 'TK-01'), _entity('v1', 'valve', 'XV-001'), _entity('l1', 'line', '6"-HSD-054-A21A'),
        _entity('i1', 'instrument', 'LAHH-001'), _untagged_valve('g1'), _untagged_valve('g2'),
        _untagged_valve('g3'),  # in no node
        {**_entity('p2', 'equipment', 'P-99'), 'attributes': [{'key': 'capacity', 'value': '10 m3/h'}]}]}]})
    jobs.write_artifact(JOB, 'step1b-sheet', {'pages': [{'pageIndex': 0, 'revisedScope': {'entities': []},
        'interlockTable': {'title': 'C&E', 'modes': [], 'interlocks': [
            {'ref': 'I-02', 'mode': '', 'kind': 'trip', 'revised': False, 'unverified': False, 'text': 'LAHH-001 closes XV-001',
             'finalElementTags': ['XV-001']}]}}]})
    hazop = {'name': 'TK-01 receipt', 'designIntent': 'receive HSD', 'interlockRefs': ['I-02'],
             'keyDeviations': [{'guideword': 'NO', 'parameter': 'flow', 'detail': 'flow into TK-01', 'causes': []},
                               {'guideword': 'MORE', 'parameter': 'level', 'detail': 'level in TK-01', 'causes': []}]}
    jobs.write_artifact(JOB, 'step3', {'pages': [{'pageIndex': 0, 'nodes': [
        {'id': 'p0-node-1', 'label': 'N1 TK-01 receipt', 'entityIds': ['e1', 'v1', 'l1', 'i1', 'g1', 'g2'],
         'bbox': {'x': 0.1, 'y': 0.1, 'width': 0.3, 'height': 0.3}, 'routes': [], 'hazop': hazop}]}]})


def make_uuid_job():
    """make_job, with a persistent UUID on the node. Returns it."""
    from hazop_agent import node_identity, worksheets
    make_job()
    jobs.write_artifact(JOB, 'step3', node_identity.assign_node_uuids(JOB, jobs.read_artifact(JOB, 'step3'), step1=jobs.read_artifact(JOB, 'step1')))
    return worksheets._current_nodes(JOB)[0]['nodeUuid']


def _q(text, safeguards=(), recs=(), growth='linear', time='hours', basis='', to='', rate=''):
    return {'consequence': text, 'impact': 'environment', 'propagatesTo': to, 'growth': growth, 'rate': rate,
            'timeToConsequence': time, 'timeBasis': basis, 'safeguards': list(safeguards), 'recommendationRefs': list(recs)}


def _c(cid, text, tags, consequences=(), same_as=''):
    return {'id': cid, 'cause': text, 'tags': tags, 'origin': 'inside node', 'sameAs': same_as, 'consequences': list(consequences)}


def _d(ref, parameter, guideword, text, causes=(), mode='All modes', not_credible=''):
    return {'ref': ref, 'parameter': parameter, 'guideword': guideword, 'mode': mode, 'deviation': text,
            'credible': not not_credible, 'notCredibleReason': not_credible, 'causes': list(causes)}


LAHH = {'tag': 'LAHH-001 / C&E I-02', 'action': 'closes XV-001', 'credit': 'credited', 'reason': 'credited: independent switch'}
DRAFT = {'notes': '', 'actionsToVerify': [{'item': 'Earthing records', 'source': 'inspection', 'refines': ['D01']}],
         'informationNeeds': [{'item': 'PSV case', 'blocks': 'relief credit', 'decides': 'safeguard', 'neededFor': ['D01'],
                               'source': 'datasheet'}],
         'recommendations': [{'id': 'R01', 'action': 'Add flow indication', 'reason': 'D01/C01', 'type': 'instrument or trip'}],
         'deviations': [
    _d('D01', 'flow', 'NO', 'No receipt flow into TK-01', [
        _c('C01', 'XV-001 fails closed', ['XV-001', '6"-HSD-054-A21A'], [
            _q('Receipt backs up in the header; supplier trips', recs=['R01'], time='minutes')]),
        _c('C02', 'Line 6"-HSD-054-A21A isolated', ['6"-HSD-054-A21A'], same_as='C01')]),
    _d('D02', 'level', 'MORE', 'High level in TK-01', [
        _c('C03', 'Receipt continues after the tank is full', [], [
            _q('TK-01 overfills; HSD spill to the bund', [LAHH], growth='threshold')]),
        _c('C04', 'Supply from XV-999 stays open', ['XV-999'], same_as='C03')]),
]}


def fake_model(monkeypatch, seen=None, draft=DRAFT, repeats=None):
    """`repeats` is the reply to the repeat check, or an exception to raise. Tests assert on `seen`'s schema names."""
    async def call(**kwargs):
        if seen is not None:
            seen.append(kwargs)
        if kwargs['schema_name'] == 'hazop_repeats':
            if isinstance(repeats, Exception):
                raise repeats
            return repeats
        return draft
    monkeypatch.setattr(step4, 'structured_call', call)


def test_each_cause_is_its_own_row_with_its_tags_consequences_safeguards_and_recommendation(jobs_dir, monkeypatch):
    make_job()
    seen = []
    fake_model(monkeypatch, seen)
    r = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate')
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['added'] == 2 and body['skipped'] == 0
    no_flow = next(d for d in body['deviations'] if d['guideword'] == 'NO')
    assert [c['text'] for c in no_flow['causes']] == ['XV-001 fails closed (6"-HSD-054-A21A)', 'Line 6"-HSD-054-A21A isolated']
    q = no_flow['causes'][0]['consequences'][0]
    assert q['text'].startswith('Receipt backs up') and q['recommendations'][0]['text'] == 'Add flow indication'
    high = next(d for d in body['deviations'] if d['guideword'] == 'MORE')
    assert high['causes'][0]['consequences'][0]['safeguards'][0]['text'].startswith('LAHH-001')
    # the model saw the node, its required deviations, its C&E rows, the computed facts and an image of it
    content = seen[0]['content']
    text = '\n'.join(p.get('text', '') for p in content)
    assert 'N1 TK-01 receipt' in text and 'flow / NO' in text and 'I-02' in text
    assert 'Computed facts for this sheet' in text and 'Other nodes on this sheet' in text
    # v3 inputs: display names for untagged items, the sheet's notes, every data block (P-99 is in no node)
    assert 'name="6" gate valve on 6"-HSD-054-A21A"' in text and 'name="6" gate valve on 6"-HSD-054-A21A #2"' in text
    assert '- 8: Earthing interlock on loading' in text and 'P-99' in text and '10 m3/h' in text
    # untagged items outside the node are named too, numbered across the sheet so a name is the same in every node
    assert '- "6" gate valve on 6"-HSD-054-A21A #3" [valve]' in text
    assert any(p.get('type') == 'input_image' for p in content)
    # the draft is kept with the job, warnings included
    kept = jobs.read_artifact(JOB, 'step4-worksheet-p0-node-1')
    assert any('XV-999' in w for w in kept['warnings']) and any('name no valve' in w for w in kept['warnings'])


def test_generating_again_skips_what_is_there(jobs_dir, monkeypatch):
    make_job()
    seen = []
    fake_model(monkeypatch, seen)
    client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate')
    again = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate').json()
    assert (again['added'], again['skipped']) == (0, 2) and len(again['deviations']) == 2
    assert [k['schema_name'] for k in seen] == ['hazop_worksheet'] * 2  # nothing to ask: every drafted row is an exact repeat


def test_replace_is_refused_with_422_and_costs_nothing(jobs_dir, monkeypatch):
    make_job()
    seen = []
    fake_model(monkeypatch, seen)
    client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate')
    r = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate', json={'replace': True})
    assert r.status_code == 422 and 'replace' in r.json()['detail']
    assert len(seen) == 1 and len(client.get(f'{API}/studies/{JOB}/worksheet', params={'nodeId': 'p0-node-1'}).json()) == 2  # nothing deleted, no model call


def test_check_reports_missing_required_deviations(jobs_dir):
    make_job()
    node, page = step4.find_node(JOB, 'p0-node-1')
    only_flow = {**DRAFT, 'deviations': DRAFT['deviations'][:1]}
    assert any('MORE level' in w for w in step4.check(only_flow, node, JOB, page))


def test_check_reports_dangling_ids(jobs_dir):
    make_job()
    node, page = step4.find_node(JOB, 'p0-node-1')
    bad = {**DRAFT, 'recommendations': [], 'deviations': [
        _d('D01', 'flow', 'NO', 'No flow', [_c('C01', 'XV-001 fails closed', ['XV-001'], [_q('x', recs=['R01'])]),
                                             _c('C02', 'XV-001 stuck', ['XV-001'], same_as='C09')]),
        _d('D02', 'level', 'MORE', 'High level')]}
    warnings = step4.check(bad, node, JOB, page)
    assert any('R01 is not defined' in w for w in warnings)
    assert any('sameAs C09' in w for w in warnings)
    assert any('D02 is credible but has no cause' in w for w in warnings)


def test_check_accepts_display_names_and_flags_internal_ids(jobs_dir):
    make_job()
    node, page = step4.find_node(JOB, 'p0-node-1')
    draft = {**DRAFT, 'deviations': [
        _d('D01', 'flow', 'NO', 'No flow', [_c('C01', 'Gate valve left closed', ['6" gate valve on 6"-HSD-054-A21A #2', 'Note 8'],
                                               [_q('x', to='p0-node-2: no flow')])]),
        _d('D02', 'level', 'MORE', 'High level', [_c('C02', 'p0-vl-22 fails open', ['XV-001'], [_q('y')])])]}
    warnings = step4.check(draft, node, JOB, page)
    assert not any('Tags not found' in w for w in warnings)  # display names and drawing notes are known names
    assert [w for w in warnings if 'Internal ids' in w] == ['Internal ids written into the draft: p0-vl-22']  # node ids allowed


def test_a_safeguard_from_another_node_is_flagged_for_validation(jobs_dir):
    # DG-004: N1 (TK-01) credited LS-002/LSA-002 to TK-02, but they are TK-03's and sit in that node.
    make_job()
    step1 = jobs.read_artifact(JOB, 'step1')
    step1['pages'][0]['entities'] += [_entity('s2', 'instrument', 'LS-002'), _entity('s3', 'instrument', 'LSA-002')]
    jobs.write_artifact(JOB, 'step1', step1)
    step3 = jobs.read_artifact(JOB, 'step3')
    step3['pages'][0]['nodes'].append({'id': 'p0-node-3', 'label': 'N3 TK-03', 'entityIds': ['s2', 's3'],
                                       'bbox': {'x': 0.5, 'y': 0.1, 'width': 0.2, 'height': 0.2}, 'routes': [], 'hazop': {}})
    jobs.write_artifact(JOB, 'step3', step3)
    node, page = step4.find_node(JOB, 'p0-node-1')
    other = {'tag': 'LS-002/LSA-002 / I-02', 'action': 'isolates TK-02 on high-high level', 'credit': 'credit after verification',
             'reason': 'no C&E'}
    refused = {**other, 'credit': 'not credited'}  # a borrowed item that is not credited is not pointed out
    draft = {**DRAFT, 'deviations': [_d('D01', 'flow', 'NO', 'No flow', [
        _c('C01', 'XV-001 fails closed', ['XV-001'], [_q('x', [other, LAHH])]),
        _c('C02', 'XV-001 stuck', ['XV-001'], [_q('y', [other])]),
        _c('C03', 'XV-001 leaks', ['XV-001'], [_q('z', [refused])])]), *DRAFT['deviations'][1:]]}
    flagged = [w for w in step4.check(draft, node, JOB, page) if w.startswith('Needs validation')]
    assert flagged == ['Needs validation: D01/C01, D01/C02 credit LS-002, LSA-002, which belong to N3 TK-03, not this node; '
                       'confirm on the drawing which equipment they serve']


def test_the_inventory_keeps_every_attribute():
    # DG-004: alarmLevels was the 5th attribute and was cut, so LI-001 (HH/H/L/LL) read as "indication only".
    from hazop_agent.pipeline.step3.build_prompts import format_inventory
    li = {**_entity('i9', 'instrument', 'LI-001'), 'attributes': [{'key': k, 'value': v} for k, v in (
        ('isaFunction', 'LI'), ('loopNumber', '001'), ('measuredVariable', 'Level'), ('mounting', 'dcs'), ('alarmLevels', 'HH,H,L,LL'))]}
    assert 'alarmLevels=HH,H,L,LL' in format_inventory([li], set())


def test_check_flags_a_production_outcome_given_a_time(jobs_dir):
    make_job()
    node, page = step4.find_node(JOB, 'p0-node-1')
    lost = {**_q('Transfer stops', time='instantaneous'), 'impact': 'production'}
    fine = {**_q('Transfer delayed', growth='not applicable', time='not applicable'), 'impact': 'production'}
    draft = {**DRAFT, 'deviations': [_d('D01', 'flow', 'NO', 'No flow', [_c('C01', 'XV-001 fails closed', ['XV-001'], [lost, fine])]),
                                     *DRAFT['deviations'][1:]]}
    flagged = [w for w in step4.check(draft, node, JOB, page) if 'outcome given time' in w]
    assert flagged == ['D01/C01: production outcome given time "instantaneous"; it takes "not applicable"']


def test_draft_maps_onto_worksheet_rows():
    draft = {**DRAFT, 'deviations': [
        _d('D01', 'level', 'MORE', 'High level in TK-01', mode='Filling', causes=[
            _c('C01', 'LT-001 fails low', ['LT-001'], [_q('TK-01 overfills', [
                {'tag': 'LAH-001', 'action': 'alarm', 'credit': 'not credited', 'reason': 'not credited: uses LT-001'},
                {'tag': 'ES-09 / NOTE 8', 'action': 'stops loading', 'credit': 'credit after verification',
                 'reason': 'credit after verification: no C&E'}, LAHH],
                recs=['R01', 'R01', 'R99'], growth='threshold', basis='36 m3 / 30 m3/h = 1.2 h', to='p0-node-2: high flow',
                rate='30 m3/h rated (P-99)')]),
            _c('C02', 'LV-001 fails open', ['LV-001'], same_as='C01')]),
        _d('D02', 'temperature', 'MORE', 'High temperature', not_credible='no heat source')]}
    rows = step4.to_drafts(draft, {'id': 'p0-node-1', 'label': 'N1'})
    assert rows[0]['deviation'] == 'High level in TK-01 (Filling)'
    first, same = rows[0]['causes']
    q = first['consequences'][0]
    assert q['text'] == ('TK-01 overfills [threshold; rate 30 m3/h rated (P-99); hours: 36 m3 / 30 m3/h = 1.2 h] '
                         'Propagates to p0-node-2: high flow.')
    assert [s['text'] for s in q['safeguards']] == ['LAH-001 — alarm (NOT CREDITED: uses LT-001)',
                                                    'ES-09 / NOTE 8 — stops loading (CREDIT AFTER VERIFICATION: no C&E)',
                                                    'LAHH-001 / C&E I-02 — closes XV-001']
    assert q['recommendations'] == [{'text': 'Add flow indication'}]  # repeated and unknown ids dropped
    assert same['consequences'] == first['consequences']  # sameAs carries the earlier cause's chain
    assert rows[1]['causes'] == [{'text': 'Not credible: no heat source', 'consequences': []}]
    unknown_time = _q('Pit overflows', growth='threshold', time='UNVERIFIED', basis='UNVERIFIED: needs freeboard')
    assert step4._consequence_text(unknown_time) == 'Pit overflows [threshold; UNVERIFIED: needs freeboard]'
    assert step4._consequence_text(_q('Transfer delayed', growth='not applicable', time='not applicable')) == 'Transfer delayed'
    notes = step4.notes_text({**draft, 'notes': 'n', 'informationNeeds': [
        {'item': 'PSV case', 'blocks': 'relief credit', 'decides': 'safeguard', 'neededFor': ['D01'], 'source': 'datasheet'}],
        'actionsToVerify': [{'item': 'Earthing records', 'source': 'inspection', 'refines': ['D01']}]})
    assert notes.splitlines() == ['n', 'Information needed (safeguard): PSV case; blocks relief credit; for D01; source: datasheet',
                                  'Action to verify: Earthing records; source: inspection']


def test_notes_text_reads_old_drafts():
    old = {'notes': 'n', 'informationNeeds': [
        {'item': 'PSV case', 'blocks': 'relief credit', 'neededFor': ['D01'], 'source': 'datasheet'}]}
    assert step4.notes_text(old).splitlines() == ['n', 'Information needed: PSV case; blocks relief credit; for D01; source: datasheet']


def test_prompt_carries_the_parameter_rule():
    from hazop_agent.pipeline.step4.prompts import WORKSHEET_SYSTEM_PROMPT
    assert 'Flow: ask only for the maximum filling / emptying rate' in WORKSHEET_SYSTEM_PROMPT
    assert 'actionsToVerify' in WORKSHEET_SYSTEM_PROMPT
    assert 'are information needs when they decide' not in WORKSHEET_SYSTEM_PROMPT  # the old gate that made every time input a need
    assert 'safeguard credit (does a safeguard count?), or severity / time (how bad, how fast?)' in WORKSHEET_SYSTEM_PROMPT
    assert 'set-pressure records' in WORKSHEET_SYSTEM_PROMPT and 'sizing of a relief device' not in WORKSHEET_SYSTEM_PROMPT


def _shape_errors(value, schema, path='draft'):
    """Keys that differ from the strict schema (every property required, no extras)."""
    if schema.get('type') == 'object':
        errs = [f'{path}: keys {sorted(set(value) ^ set(schema["required"]))}'] if set(value) != set(schema['required']) else []
        return errs + [e for k, s in schema['properties'].items() if k in value for e in _shape_errors(value[k], s, f'{path}.{k}')]
    if schema.get('type') == 'array':
        return [e for i, v in enumerate(value) for e in _shape_errors(v, schema['items'], f'{path}[{i}]')]
    return [f'{path}: {value!r} not in enum'] if 'enum' in schema and value not in schema['enum'] else []


def test_the_fake_draft_has_the_shape_of_the_real_schema():
    # The fake model returns DRAFT, so a prompt schema change must show up here, not after a real model call.
    from hazop_agent.pipeline.step4.prompts import WORKSHEET_SCHEMA
    assert _shape_errors(DRAFT, WORKSHEET_SCHEMA) == []


def test_an_unknown_node_or_job_is_404(jobs_dir, monkeypatch):
    fake_model(monkeypatch)
    assert client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate').status_code == 404
    make_job()
    assert client.post(f'{API}/studies/{JOB}/nodes/p0-node-9/generate').status_code == 404


# A draft takes minutes: the response stays alive, survives the client, and is shared.

def slow_model(monkeypatch, gate, seen):
    async def call(**kwargs):
        seen.append(kwargs)
        await gate.wait()
        return DRAFT
    monkeypatch.setattr(step4, 'structured_call', call)


async def test_a_slow_draft_is_kept_alive_with_spaces_then_json(jobs_dir, monkeypatch):
    import asyncio
    import json

    import httpx

    make_job()
    gate, seen = asyncio.Event(), []
    slow_model(monkeypatch, gate, seen)
    monkeypatch.setenv('AGENT_HEARTBEAT_SECONDS', '0.05')

    async def open_gate():
        await asyncio.sleep(0.3)
        gate.set()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
        _, response = await asyncio.gather(open_gate(), http.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate'))

    assert response.status_code == 200 and response.headers['content-type'] == 'application/json'
    assert response.text.startswith(' ')  # the keep-alive
    assert json.loads(response.text)['added'] == 2  # still plain JSON to any client


async def test_a_second_request_for_the_node_waits_for_the_first_draft(jobs_dir, monkeypatch):
    import asyncio

    import httpx

    make_job()
    gate, seen = asyncio.Event(), []
    slow_model(monkeypatch, gate, seen)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
        url = f'{API}/studies/{JOB}/nodes/p0-node-1/generate'
        first = asyncio.create_task(http.post(url))
        while not seen:
            await asyncio.sleep(0.01)
        second = asyncio.create_task(http.post(url))
        await asyncio.sleep(0.05)
        gate.set()
        a, b = (await first).json(), (await second).json()

    assert len(seen) == 1  # one paid call
    assert a == b and a['added'] == 2  # both get the same draft, added once


async def test_a_draft_failure_comes_in_the_body_as_public_text(jobs_dir, monkeypatch, caplog):
    import httpx

    make_job()

    async def broken(**kwargs):
        raise provider_down()
    monkeypatch.setattr(step4, 'structured_call', broken)
    with caplog.at_level(logging.WARNING):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
            response = await http.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate')

    assert response.status_code == 200
    assert response.json() == {'error': {'status': 502, 'detail': AUTH}}
    assert_clean(response.text)
    assert_logged(caplog)


async def test_a_409_while_saving_the_draft_comes_in_the_body(jobs_dir, monkeypatch):
    import httpx

    from hazop_agent import worksheets

    node_uuid = make_uuid_job()

    async def draft_while_the_node_changes(**kwargs):
        real = worksheets._generation_nodes  # the node's identity changes during the model call
        monkeypatch.setattr(worksheets, '_generation_nodes', lambda s, n: [{**x, 'nodeUuid': 'other'} for x in real(s, n)])
        return DRAFT
    monkeypatch.setattr(step4, 'structured_call', draft_while_the_node_changes)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
        response = await http.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate', json={'nodeUuid': node_uuid})

    assert response.status_code == 200
    assert response.json() == {'error': {'status': 409, 'detail': 'The node changed while generating its worksheet. Generate again for the current node.'}}


async def test_the_draft_is_saved_even_if_the_client_goes_away(jobs_dir, monkeypatch):
    import asyncio

    from hazop_agent import worksheets

    make_job()
    gate, seen = asyncio.Event(), []
    slow_model(monkeypatch, gate, seen)

    response = await worksheets.generate_node_worksheet(JOB, 'p0-node-1')
    body = response.body_iterator
    task = worksheets._drafts[(TEST_TENANT, JOB, 'p0-node-1')]
    await body.aclose()  # the browser went away before the draft was ready
    gate.set()
    await task

    assert len(client.get(f'{API}/studies/{JOB}/worksheet', params={'nodeId': 'p0-node-1'}).json()) == 2


# Regenerating a node that already has rows (shapes taken from a real second Generate that added 17 near-duplicates).
def _row(parameter, guideword, text, *causes):
    return {'nodeId': 'p0-node-1', 'nodeLabel': 'N1 TK-01 receipt', 'parameter': parameter, 'guideword': guideword,
            'deviation': text, 'causes': [{'text': c} for c in causes]}


FLOW_NO_CAUSES = ['B2 EDIT cause: 4" gate valve on 6"-HSD-055-A21A closed in error during line-up',
                  'PID-005 supply delivers no HSD at the N8 boundary', 'XV-007 fails closed on 16"-HSD-073-A21A',
                  'XV-008 fails closed at N2', 'MOV-012 fails closed on 16"-HSD-031-A21A']
HOT_CAUSE = 'External fire heats 350-TK-02 and its vapour space'
EXISTING = [
    _row('Flow', 'NO', 'No receipt into or withdrawal from 350-TK-02', *FLOW_NO_CAUSES),
    _row('Level', 'MORE', '350-TK-02 overfills and releases product (Receipt)',
         'Receipt continues after 350-TK-02 reaches its planned fill level (6"-HSD-055-A21A)'),
    _row('Pressure', 'MORE', 'High tank vapour pressure or liquid-path overpressure',
         'FA-003 and FA-006 vent paths are obstructed during filling (350-TK-02)', HOT_CAUSE),
    _row('Pressure', 'LESS', 'Tank vacuum or low transfer pressure (Withdrawal)',
         'FA-003 and FA-006 vent paths are obstructed during withdrawal (350-TK-02)'),
    _row('Other', 'OTHER THAN', 'HSD vapour or released product is ignited',
         'FA-003 fails to prevent flame entry through its atmospheric vent (gooseneck vent termination at FA-003)',
         'An ignition source ignites HSD released around 350-TK-02'),
]
AGAIN = {**DRAFT, 'deviations': [
    _d('D01', 'flow', 'NO', 'No receipt or withdrawal flow', [
        _c('C01', '4" gate valve on 6"-HSD-055-A21A is closed during receipt', []),
        _c('C02', 'XV-007 fails closed on 16"-HSD-073-A21A', []), _c('C03', 'XV-009 fails closed on 4"-HSD-075-A21A', [])]),
    _d('D02', 'level', 'MORE', '350-TK-02 overfills and releases product', [
        _c('C04', 'PID-005 receipt continues after 350-TK-02 reaches its planned fill level (6"-HSD-055-A21A)', [])]),
    _d('D03', 'pressure', 'MORE', 'High vapor-space pressure or liquid-path overpressure', [
        _c('C05', 'FA-003 and FA-006 vent paths are obstructed during receipt (350-TK-02)', []),
        _c('C06', HOT_CAUSE, []), _c('C07', '16"-HSD-031-A21A is liquid-full and blocked while HSD warms (MOV-012)', [])]),
    _d('D04', 'other', 'AS WELL AS', 'Static charge accumulates during filling or temporary cleaning',
       [_c('C08', 'Flange bonding is ineffective during HSD filling through 6"-HSD-055-A21A', [])]),
    _d('D05', 'other', 'REVERSE', 'Flame enters 350-TK-02 through an atmospheric vent',
       [_c('C09', 'FA-003 is removed or bypassed during an external vapor fire', [])]),
    _d('D06', 'other', 'AS WELL AS', 'An ignition source is present near 350-TK-02',
       [_c('C10', 'Hot work ignites an HSD vapor release near 350-TK-02', [])]),
    _d('D07', 'temperature', 'MORE', 'Warmer bulk HSD or vapor due to external heating', [_c('C11', 'External fire exposes 350-TK-02', [])]),
    _d('D08', 'pressure', 'LESS', 'Tank vacuum or low transfer pressure', [_c('C12', 'Vent paths are blocked during receipt', [])],
       mode='Receipt'),
]}
# The check lists all five existing rows (E1 Flow NO, E2 Level MORE, E3 Pressure MORE, E4 Pressure LESS, E5 Other) and asks
# about all eight drafted rows: none is an exact repeat (N1's cause differs by "PID-005 ").
REPEAT_REPLY = {'rows': [
    {'row': 'N0', 'verdict': 'same_adds', 'existing': 'E1', 'newCauses': ['N0.C2', 'N0.C3']},  # C2 is already on the row
    {'row': 'N1', 'verdict': 'same', 'existing': 'E2', 'newCauses': []},
    {'row': 'N2', 'verdict': 'same', 'existing': 'E3', 'newCauses': []},
    {'row': 'N3', 'verdict': 'different', 'existing': '', 'newCauses': []},
    {'row': 'N4', 'verdict': 'different', 'existing': '', 'newCauses': []},
    {'row': 'N5', 'verdict': 'same', 'existing': 'E5', 'newCauses': []},
    {'row': 'N6', 'verdict': 'different', 'existing': '', 'newCauses': []},
    {'row': 'N7', 'verdict': 'different', 'existing': '', 'newCauses': []}]}  # another named mode than E4's


def _seed():
    return client.post(f'{API}/studies/{JOB}/deviations/bulk', json=EXISTING).json()


def _generate_again(monkeypatch, repeats):
    make_job()
    existing = _seed()
    seen = []
    fake_model(monkeypatch, seen, AGAIN, repeats)
    body = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate').json()
    return existing, body, [k for k in seen if k['schema_name'] == 'hazop_repeats']


def test_only_an_exact_repeat_is_skipped_without_asking(jobs_dir):
    from hazop_agent.worksheets import _exact_repeat
    existing = _seed()
    level = _row('Level', 'MORE', '350-TK-02  OVERFILLS and releases product (receipt)',
                 'receipt continues after 350-TK-02 reaches its planned fill level (6"-HSD-055-A21A)')
    assert _exact_repeat(existing, level)  # case and spacing do not matter
    assert _exact_repeat(existing, _row('Level', 'MORE', '350-TK-02 overfills and releases product (Receipt)'))  # no drafted causes to add
    assert not _exact_repeat(existing, _row('Level', 'MORE', '350-TK-02 overfills and releases product (Withdrawal)'))  # another named mode
    assert not _exact_repeat(existing, _row('Level', 'MORE', '350-TK-02 overfills and releases product'))  # E2 is limited to Receipt
    pressure = ('Pressure', 'MORE', 'High tank vapour pressure or liquid-path overpressure', 'FA-003 and FA-006 vent paths are obstructed during filling (350-TK-02)')
    assert _exact_repeat(existing, _row(*pressure))  # E3 has no mode
    assert _exact_repeat(existing, _row(*pressure[:2], pressure[2] + ' (All modes)', *pressure[3:]))  # "All modes" is no mode
    assert not _exact_repeat(existing, _row(*pressure[:2], pressure[2] + ' (Receipt)', *pressure[3:]))  # same text and causes, but one mode
    assert not _exact_repeat(existing, {**level, 'guideword': 'LESS'})
    assert not _exact_repeat(existing, {**level, 'parameter': 'Flow'})
    assert not _exact_repeat(existing, {**level, 'deviation': '350-TK-02 overfills'})
    assert not _exact_repeat(existing, {**level, 'causes': [*level['causes'], {'text': 'XV-009 fails closed'}]})  # one cause is not there
    rows = step4.to_drafts(AGAIN, {'id': 'p0-node-1', 'label': 'N1'})
    assert not any(_exact_repeat(existing, r) for r in rows)  # every B2 reworded row goes to the model


def test_generating_again_lists_every_existing_row_and_applies_the_verdicts(jobs_dir, monkeypatch):
    existing, body, calls = _generate_again(monkeypatch, REPEAT_REPLY)
    assert len(calls) == 1
    prompt = '\n'.join(p['text'] for p in calls[0]['content'])
    assert 'May repeat' not in prompt
    for k, d in enumerate(existing, 1):  # all rows of the node with their causes, not a candidate list
        assert f"E{k} [{d['parameter']} / {d['guideword']}] {d['deviation']}" in prompt
        assert all(f"- {c['text']}" in prompt for c in d['causes'])
    assert all(f'N{i} [' in prompt for i in range(8)) and 'N0.C3: XV-009 fails closed' in prompt
    assert (body['added'], body['skipped'], body['causesAdded'], body['rowsExtended']) == (4, 3, 1, 1)
    assert not any(w.startswith('Repeat check') for w in body['warnings'])
    after = {d['id']: d for d in body['deviations']}
    assert len(after) == 9
    assert all(after[d['id']]['deviation'] == d['deviation'] for d in existing)  # nothing changed or deleted
    texts = [c['text'] for c in after[existing[0]['id']]['causes']]
    assert texts == [*FLOW_NO_CAUSES, 'XV-009 fails closed on 4"-HSD-075-A21A']  # the B2 edit stays; XV-007 was already there; C3 once
    assert [d['deviation'] for d in body['deviations'][5:]] == [
        'Static charge accumulates during filling or temporary cleaning', 'Flame enters 350-TK-02 through an atmospheric vent',
        'Warmer bulk HSD or vapor due to external heating', 'Tank vacuum or low transfer pressure (Receipt)']


def test_a_same_adds_cause_already_under_the_row_is_not_inserted_twice(jobs_dir, monkeypatch):
    only_c2 = {'rows': [{**REPEAT_REPLY['rows'][0], 'newCauses': ['n0.c2 ']}, *REPEAT_REPLY['rows'][1:]]}
    existing, body, _ = _generate_again(monkeypatch, only_c2)
    assert (body['added'], body['skipped'], body['causesAdded'], body['rowsExtended']) == (4, 4, 0, 0)  # nothing to add: counted skipped
    assert [c['text'] for c in body['deviations'][0]['causes']] == FLOW_NO_CAUSES


def test_a_failed_repeat_check_adds_every_asked_row_and_says_so(jobs_dir, monkeypatch):
    existing, body, calls = _generate_again(monkeypatch, RuntimeError('boom'))
    assert len(calls) == 1
    assert (body['added'], body['skipped'], body['causesAdded'], body['rowsExtended']) == (8, 0, 0, 0)
    assert body['warnings'][0] == ('Repeat check failed (RuntimeError: boom): 8 drafted row(s) added without a repeat check; '
                                   'compare them with the existing rows. The full draft is kept in step4-worksheet-p0-node-1.')
    assert [len(d['causes']) for d in body['deviations'][:5]] == [len(d['causes']) for d in existing]


def test_a_repeat_answer_naming_a_row_it_was_not_shown_falls_back(jobs_dir, monkeypatch):
    reply = {'rows': [{'row': 'N0', 'verdict': 'same_adds', 'existing': 'E99', 'newCauses': ['N0.C3']},
                      {'row': 'N42', 'verdict': 'same', 'existing': 'E1', 'newCauses': []}, *REPEAT_REPLY['rows'][1:]]}  # N42 was not asked about
    _, body, _ = _generate_again(monkeypatch, reply)
    assert body['warnings'][0].startswith('Repeat check gave no answer for some rows: 1 drafted row(s) added without a repeat check')
    assert (body['causesAdded'], body['rowsExtended']) == (0, 0) and (body['added'], body['skipped']) == (5, 3)  # N0 is added as a new row


def test_a_row_named_by_any_listed_existing_id_is_accepted(jobs_dir, monkeypatch):
    # N4 (flame enters through a vent, Other) may be called a repeat of E5 (HSD ignited): the model sees every row, so it is not limited to a candidate list
    reply = {'rows': [*REPEAT_REPLY['rows'][:4], {'row': 'N4', 'verdict': 'same', 'existing': 'E5', 'newCauses': []}, *REPEAT_REPLY['rows'][5:]]}
    _, body, _ = _generate_again(monkeypatch, reply)
    assert (body['added'], body['skipped']) == (3, 4) and not any(w.startswith('Repeat check') for w in body['warnings'])


def test_a_drafted_row_id_is_matched_ignoring_case(jobs_dir, monkeypatch):
    reply = {'rows': [*REPEAT_REPLY['rows'][:3], {**REPEAT_REPLY['rows'][3], 'row': ' n3 '}, *REPEAT_REPLY['rows'][4:]]}
    _, body, _ = _generate_again(monkeypatch, reply)
    assert (body['added'], body['skipped']) == (4, 3) and not any(w.startswith('Repeat check') for w in body['warnings'])


def test_an_asked_row_the_reply_leaves_out_is_added_as_new_with_a_note(jobs_dir, monkeypatch):
    reply = {'rows': [r for r in REPEAT_REPLY['rows'] if r['row'] != 'N5']}  # N5 would have been skipped as a repeat of E5
    _, body, _ = _generate_again(monkeypatch, reply)
    assert body['warnings'][0].startswith('Repeat check gave no answer for some rows: 1 drafted row(s) added')
    assert (body['added'], body['skipped']) == (5, 2)
    assert 'An ignition source is present near 350-TK-02' in [d['deviation'] for d in body['deviations']]


def test_cause_ids_are_matched_ignoring_case_and_padding(jobs_dir, monkeypatch):
    reply = {'rows': [{**REPEAT_REPLY['rows'][0], 'newCauses': [' n0.c2 ', 'N0.c3\n']}, *REPEAT_REPLY['rows'][1:]]}
    _, body, _ = _generate_again(monkeypatch, reply)
    assert (body['added'], body['skipped'], body['causesAdded'], body['rowsExtended']) == (4, 3, 1, 1)
    assert not any(w.startswith('Repeat check') for w in body['warnings'])


@pytest.mark.parametrize('new_causes', [['N0.C3', 'N0.C9'], ['N0.C3', 'C3'], []])  # out of range, wrong form, none named
def test_a_same_adds_answer_with_a_bad_cause_list_is_no_answer(jobs_dir, monkeypatch, new_causes):
    reply = {'rows': [{**REPEAT_REPLY['rows'][0], 'newCauses': new_causes}, *REPEAT_REPLY['rows'][1:]]}
    _, body, _ = _generate_again(monkeypatch, reply)
    assert body['warnings'][0].startswith('Repeat check gave no answer for some rows: 1 drafted row(s) added')
    assert (body['added'], body['skipped'], body['causesAdded'], body['rowsExtended']) == (5, 3, 0, 0)  # N0 is added as a new row


def test_a_same_adds_answer_with_a_bad_cause_list_adds_the_row_with_a_note(jobs_dir, monkeypatch):
    bad = {'row': 'N2', 'verdict': 'same_adds', 'existing': 'E3', 'newCauses': ['N2.C4', 'N2.C5']}  # the row has 3 causes
    reply = {'rows': [REPEAT_REPLY['rows'][0], REPEAT_REPLY['rows'][1], bad, *REPEAT_REPLY['rows'][3:]]}
    _, body, _ = _generate_again(monkeypatch, reply)
    assert body['warnings'][0].startswith('Repeat check gave no answer for some rows: 1 drafted row(s) added')
    assert (body['added'], body['skipped'], body['causesAdded'], body['rowsExtended']) == (5, 2, 1, 1)  # N2 is added, not skipped


def test_the_fake_repeat_reply_has_the_shape_of_the_real_schema():
    from hazop_agent.pipeline.step4.prompts import REPEAT_SCHEMA
    assert _shape_errors(REPEAT_REPLY, REPEAT_SCHEMA) == []


def test_generated_rows_have_model_origin_and_are_not_edited(jobs_dir, monkeypatch):
    make_job()
    fake_model(monkeypatch)
    body = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate').json()
    rows = [r for d in body['deviations'] for r in _every_row(d)]
    assert len(rows) > 4 and all(r['origin'] == 'model' and r['edited'] == 0 for r in rows)


def _every_row(d):
    yield d
    for c in d['causes']:
        yield c
        for q in c['consequences']:
            yield q
            yield from q['safeguards']
            yield from q['recommendations']


def test_rows_drafted_from_a_node_that_changed_mid_call_are_flagged(jobs_dir, monkeypatch):
    make_job()

    async def call(**kwargs):
        step3 = jobs.read_artifact(JOB, 'step3')  # a review change lands while the model works
        step3['pages'][0]['nodes'][0]['hazop']['designIntent'] = 'receive HSD, then blend'
        jobs.write_artifact(JOB, 'step3', step3)
        return DRAFT
    monkeypatch.setattr(step4, 'structured_call', call)
    body = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate').json()
    assert body['added'] == 2 and {d['needsReview'] for d in body['deviations']} == {'changed while generating'}


def test_rows_drafted_from_an_unchanged_node_carry_no_flag(jobs_dir, monkeypatch):
    make_job()
    fake_model(monkeypatch)
    body = client.post(f'{API}/studies/{JOB}/nodes/p0-node-1/generate').json()
    assert {d['needsReview'] for d in body['deviations']} == {None}


def _notes_draft(*refs, deviations=None):
    """DRAFT with one information need per ref list given."""
    return {**DRAFT, 'actionsToVerify': [], 'informationNeeds': [
        {'item': f'need {i}', 'blocks': 'b', 'decides': 'safeguard', 'neededFor': list(r), 'source': 'src'} for i, r in enumerate(refs)],
        **({'deviations': deviations} if deviations else {})}


def _rows_with_notes(draft):
    rows = step4.to_drafts(draft, {'id': 'p0-node-1', 'label': 'N1'})
    return rows, lambda notes: [n['item'] for n in notes]


def test_notes_map_to_the_rows_their_refs_name():
    # DRAFT: D01 has C01, C02; D02 has C03, C04
    draft = _notes_draft(['D01'], ['D02/C04'], ['D01/C01', 'D02/C03'], ['D99', ''], [], ['D02/C09'])
    rows, items = _rows_with_notes(draft)
    d1, d2 = rows
    assert items(d1['notes']) == ['need 0']  # a deviation-only ref lands on the deviation
    assert items(d2['causes'][1]['notes']) == ['need 1']
    assert items(d1['causes'][0]['notes']) == ['need 2'] and items(d2['causes'][0]['notes']) == ['need 2']  # one note, two causes
    assert items(d2['notes']) == ['need 5']  # a cause that does not exist falls back to its deviation
    assert 'notes' not in d1['causes'][1]
    assert all('idx' in n for n in d1['notes'])


def test_notes_with_a_cause_range_reach_every_cause_in_it():
    deviations = [_d('D08', 'flow', 'NO', 'No flow', [_c(f'C{n}', f'cause {n}', ['XV-001'], [_q('x')]) for n in (20, 21, 22, 23)])]
    rows, items = _rows_with_notes(_notes_draft(['D08/C20-C22'], deviations=deviations))
    assert [items(c.get('notes', [])) for c in rows[0]['causes']] == [['need 0']] * 3 + [[]]
    assert 'notes' not in rows[0]


def test_notes_that_mapped_nowhere_stay_in_the_banner():
    draft = _notes_draft(['D01'], ['D99'], [])
    assert step4.notes_text(draft, attached={0}).splitlines() == [
        'Information needed (safeguard): need 1; blocks b; for D99; source: src', 'Information needed (safeguard): need 2; blocks b; for —; source: src']
    assert len(step4.notes_text(draft).splitlines()) == 3


def test_notes_with_comma_separated_refs_reach_only_the_causes_named():
    deviations = [_d('D08', 'flow', 'NO', 'No flow', [_c(f'C{n}', f'cause {n}', ['XV-001'], [_q('x')]) for n in (8, 20, 21, 22)])]
    rows, items = _rows_with_notes(_notes_draft(['D08/C20, D08/C21'], ['D08/C20; D08/C22'], deviations=deviations))
    assert [items(c.get('notes', [])) for c in rows[0]['causes']] == [[], ['need 0', 'need 1'], ['need 0'], ['need 1']]


def test_notes_with_an_en_dash_range_reach_every_cause_in_it():
    deviations = [_d('D08', 'flow', 'NO', 'No flow', [_c(f'C{n}', f'cause {n}', ['XV-001'], [_q('x')]) for n in (20, 21, 22, 23)])]
    rows, items = _rows_with_notes(_notes_draft(['D08/C20–C22'], deviations=deviations))
    assert [items(c.get('notes', [])) for c in rows[0]['causes']] == [['need 0']] * 3 + [[]]


def test_a_note_with_a_ref_that_names_nothing_stays_in_the_banner_as_well():
    draft = _notes_draft(['D01', 'D99'], ['D01'])
    rows, _ = _rows_with_notes(draft)
    assert [n['item'] for n in rows[0]['notes']] == ['need 0', 'need 1']  # still shown on the row it did reach
    attached = {n['idx'] for row in rows for n in row.get('notes', []) if not n.get('partial')}
    assert attached == {1} and 'need 0' in step4.notes_text(draft, attached)


def test_the_cli_save_refuses_a_node_with_unattached_rows_before_the_model_call(jobs_dir, monkeypatch, capsys):
    import sqlite3

    from hazop_agent import cli
    from hazop_agent.worksheets import db_path

    node_uuid = make_uuid_job()
    r = client.post(f'{API}/studies/{JOB}/deviations', json={'nodeId': 'p0-node-1', 'nodeUuid': node_uuid, 'parameter': 'Flow', 'guideword': 'NO', 'deviation': 'old'})
    assert r.status_code == 201, r.text
    row = r.json()['id']
    with sqlite3.connect(db_path()) as conn:
        conn.execute('UPDATE hazop_deviations SET node_uuid = NULL WHERE id = ?', (row,))

    async def never(**kwargs):
        raise AssertionError('the model must not be called')
    monkeypatch.setattr(step4, 'structured_call', never)

    add_test_user(user_as('admin'))
    assert cli.main(['worksheet', JOB, 'p0-node-1', '--save', '--tenant', TEST_TENANT]) == 1
    assert 'not attached to it yet' in capsys.readouterr().out
