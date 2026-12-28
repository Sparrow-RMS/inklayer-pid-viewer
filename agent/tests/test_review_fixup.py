import shutil

import pytest

from .conftest import REPO_ROOT
from hazop_agent.harness.import_job import import_run
from hazop_agent.pipeline import jobs
from hazop_agent.review import fixup, store
from hazop_agent.review.ids import IdMap

RUN = REPO_ROOT / 'data' / 'eval' / 'HW037-350-E-PR-DG-004' / 'runs' / 'B-20261130T055040Z'
REPLIES = __import__('pathlib').Path(__file__).parent / 'fixtures' / 'review' / 'replies'
U = {'id': 'local-reviewer', 'name': 'Reviewer'}
pytestmark = pytest.mark.slow  # every test rebuilds the full DG-004 network (27-72 s each)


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


def pin(job, *agent_ids, text='FA-004 is wrong'):
    m = IdMap.from_step1(jobs.read_artifact(job, 'step1'), jobs.read_artifact(job, 'step3'))
    return store.add_comment(job, text, [m.entity_to_pipeline(a) for a in agent_ids], None, U)


def sendable(job):
    return store.sendable(store.load(job))


def use_reply(job, monkeypatch, tmp_path, name):
    key = fixup.batch_key(sendable(job))
    d = tmp_path / 'replay'
    d.mkdir(exist_ok=True)
    shutil.copy(REPLIES / f'{name}.json', d / f'{key}.json')
    monkeypatch.setenv('REVIEW_REPLAY_DIR', str(d))


def test_batch_key_is_stable_and_order_free():
    a = {'id': 'A', 'answer': 'x', 'text': 't', 'entityIds': ['p1', 'p2']}
    b = {'id': 'B', 'answer': '', 'text': 'u', 'entityIds': []}
    assert fixup.batch_key([a, b]) == fixup.batch_key([b, {**a, 'entityIds': ['p2', 'p1']}])
    assert fixup.batch_key([a]) != fixup.batch_key([{**a, 'answer': 'y'}])
    assert len(fixup.batch_key([a])) == 16


async def test_replay_reply_produces_cards(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4', 'tk05-e44')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    batch = await fixup.run_pass(job, 'b1', U)
    assert batch['status'] == 'done' and batch['costUsd'] == 0
    cards = [store.load(job)['cards'][c] for c in batch['cardIds']]
    assert [c['status'] for c in cards] == ['pending', 'pending']
    assert cards[0]['pipelineIds'][0] == 'p0-h34'
    assert cards[0]['change']['value'] == {'add': ['tk01-gv8'], 'remove': []}
    assert cards[1]['change']['type'] == 'add_flag' and cards[1]['id'] == 'b1-2'


async def test_batch_rebuilds_the_baseline_once(job, monkeypatch, tmp_path):
    from hazop_agent.review import effective
    real, calls = effective._rebuild, []
    monkeypatch.setattr(effective, '_rebuild', lambda *a: calls.append(a[2]) or real(*a))
    pin(job, 'tk01-fa4', 'tk05-e44')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    batch = await fixup.run_pass(job, 'b1', U)
    assert len(batch['cardIds']) == 2
    assert calls.count('preview-current') == 1 and calls.count('preview') == 3  # baseline once, one per card, one group for the item


async def test_resend_same_batch_id_returns_saved_result_without_model_call(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4', 'tk05-e44')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    first = await fixup.run_pass(job, 'b1', U)

    async def boom(**_):
        raise AssertionError('model called')
    monkeypatch.delenv('REVIEW_REPLAY_DIR')
    monkeypatch.setattr(fixup, 'structured_call', boom)
    second = await fixup.run_pass(job, 'b1', U)
    assert second['cardIds'] == first['cardIds']


async def test_malformed_reply_marks_batch_failed_and_returns_tries(job, monkeypatch, tmp_path):
    item = pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'malformed')
    with pytest.raises(ValueError):
        await fixup.run_pass(job, 'b1', U)
    s = store.load(job)
    assert s['batches']['b1']['status'] == 'failed' and s['items'][item['id']]['tries'] == 0


async def test_missing_recorded_reply_fails_batch(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    monkeypatch.setenv('REVIEW_REPLAY_DIR', str(tmp_path))
    with pytest.raises(FileNotFoundError):
        await fixup.run_pass(job, 'b1', U)
    assert 'no recorded reply for' in store.load(job)['batches']['b1']['error']


def test_context_has_no_whole_sheet(job):
    pin(job, 'tk01-fa4')
    ctx = fixup.build_context(job, sendable(job))
    assert ctx['crops'] == 1 and ctx['regions']
    assert all(r['width'] * r['height'] < 0.25 for r in ctx['regions'])
    assert fixup.estimate(job, sendable(job))['tokens'] >= 1100


async def test_drawing_disagrees_flag_kept_on_card(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'disagree')
    batch = await fixup.run_pass(job, 'b1', U)
    card = store.load(job)['cards'][batch['cardIds'][0]]
    assert 'drawing shows otherwise' in card['warnings'] and card['change']['drawingDisagrees'] is True


async def test_numeric_json_value_becomes_string_not_unresolved(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'pressure')
    batch = await fixup.run_pass(job, 'b1', U)
    change = store.load(job)['cards'][batch['cardIds'][0]]['change']
    assert change['type'] == 'set_node_value' and change['value']['value'] == '10'


async def test_cancelled_pass_fails_the_batch_and_refunds_tries(job, monkeypatch):
    import asyncio
    item = pin(job, 'tk01-fa4')
    monkeypatch.delenv('REVIEW_REPLAY_DIR', raising=False)

    async def slow(**_):
        await asyncio.sleep(60)
    monkeypatch.setattr(fixup, 'structured_call', slow)
    task = asyncio.create_task(fixup.run_pass(job, 'b1', U))
    await asyncio.sleep(1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    s = store.load(job)
    assert s['batches']['b1']['status'] == 'failed' and s['items'][item['id']]['tries'] == 0
    assert s['items'][item['id']]['status'] == 'draft'


async def test_group_preview_hides_findings_fixed_by_sibling_cards(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'interlock_pair')
    batch = await fixup.run_pass(job, 'b1', U)
    add, node = [store.load(job)['cards'][c] for c in batch['cardIds']]
    assert add['change']['type'] == 'add_interlock' and node['change']['type'] == 'set_node_interlocks'
    for c in (add, node):
        assert not [f for f in c['findings'] if '[V2-unassigned]' in f['text'] or '[V2-unknown]' in f['text']], c['findings']
    assert add['needsCards'] == [node['id']]  # the node card alone has no finding the group removes


async def test_invalid_proposal_is_dropped_not_carded(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'invalid_and_valid')
    batch = await fixup.run_pass(job, 'b1', U)
    assert batch['cardIds'] == ['b1-1']
    assert batch['dropped'] == [{'itemId': 'C1', 'type': 'set_field',
                                 'reason': 'unknown field attributes for set_field'}]
    assert store.load(job)['batches']['b1']['dropped'] == batch['dropped']


async def test_unknown_item_is_dropped(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    f = next((tmp_path / 'replay').glob('*.json'))
    f.write_text(f.read_text().replace('"C1"', '"Z9"'))
    batch = await fixup.run_pass(job, 'b1', U)
    assert batch['cardIds'] == [] and [d['itemId'] for d in batch['dropped']] == ['Z9', 'Z9']


async def test_model_unresolved_still_makes_a_card(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'model_unresolved')
    batch = await fixup.run_pass(job, 'b1', U)
    card = store.load(job)['cards'][batch['cardIds'][0]]
    assert card['change']['type'] == 'unresolved' and batch['dropped'] == [] and card['needsCards'] == []


def test_old_records_read_with_defaults(job):
    s = store.load(job)
    s['batches']['old'] = {'id': 'old', 'itemIds': [], 'status': 'done', 'cardIds': ['old-1']}
    s['cards']['old-1'] = {'id': 'old-1', 'batchId': 'old', 'itemId': 'C1', 'change': {'type': 'unresolved'},
                           'status': 'pending', 'findings': [], 'warnings': [], 'pipelineIds': []}
    store.save(job, s)
    s = store.load(job)
    assert s['batches']['old']['dropped'] == [] and s['cards']['old-1']['needsCards'] == []


def codes(findings):
    return {f['text'].split('[', 1)[1].split(']')[0] for f in findings}


def fake_preview(monkeypatch, solo, group):
    """preview without rebuilds: `solo` for one change, `group` for several; records the call sizes."""
    calls = []

    def fake(job_id, changes, baseline=None):
        calls.append(len(changes))
        return None, list(solo if len(changes) == 1 else group)
    monkeypatch.setattr(fixup, 'preview', fake)
    return calls


async def test_two_rows_in_one_item_keep_the_group_error(job, monkeypatch, tmp_path):
    # C1 of the review: two add_interlock (I-01, I-03), neither in a node. The group has one aggregated
    # "[V2-unassigned] ... I-01, I-03" line; both cards must show it and neither needs the other.
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'two_rows')
    batch = await fixup.run_pass(job, 'b1', U)
    cards = [store.load(job)['cards'][c] for c in batch['cardIds']]
    assert [c['change']['target']['ref'] for c in cards] == ['I-01', 'I-03']
    for c in cards:
        assert any('[V2-unassigned]' in f['text'] and 'I-01, I-03' in f['text'] for f in c['findings']), c['findings']
        assert c['needsCards'] == []


async def test_group_only_finding_shows_on_every_real_card(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    only = {'severity': 'WARNING', 'text': 'WARNING [G-only] appears only with both changes'}
    fake_preview(monkeypatch, solo=[], group=[only])
    batch = await fixup.run_pass(job, 'b1', U)
    for c in [store.load(job)['cards'][i] for i in batch['cardIds']]:
        assert c['findings'] == [only] and c['needsCards'] == []


async def test_node_card_needs_the_add_card_once_a_row_exists(job, monkeypatch, tmp_path):
    # Real-run case: the C&E table already has a row (accepted earlier), then one item adds I-01 and cites it in N1.
    # Alone, the add card has V2-unassigned and the node card V2-unknown; together neither remains.
    from hazop_agent.review import effective
    out = effective.effective_outputs(job)
    pin(job, 'tk01-fa4')
    c2 = pin(job, 'tk01-fa4', text='other')
    m = IdMap.from_step1(jobs.read_artifact(job, 'step1'), jobs.read_artifact(job, 'step3'))
    row = {'itemId': c2['id'], 'type': 'add_interlock', 'reason': 'r', 'evidence': 'e', 'drawingDisagrees': False,
           'target': {'ref': 'I-02'}, 'value': {'kind': 'trip', 'text': 't', 'causeTags': [], 'finalElementTags': []}}
    card = store.add_card(job, fixup.make_card(job, {**fixup.check_change(row, out), 'id': 'x'}, m))
    store.decide(job, card['id'], 'accept', U)
    effective.record_fingerprint(job, card['id'])
    effective.refresh(job)
    solo = {}
    real = fixup.make_card

    def spy(job_id, change, m, baseline=None):
        c = real(job_id, change, m, baseline)
        solo[change['type']] = codes(c['findings'])
        return c
    monkeypatch.setattr(fixup, 'make_card', spy)
    use_reply(job, monkeypatch, tmp_path, 'interlock_pair')
    batch = await fixup.run_pass(job, 'b1', U)
    add, node = [store.load(job)['cards'][c] for c in batch['cardIds']]
    assert 'V2-unassigned' in solo['add_interlock'] and 'V2-unknown' in solo['set_node_interlocks']
    for c in (add, node):
        assert not codes(c['findings']) & {'V2-unassigned', 'V2-unknown'}
    assert add['needsCards'] == [node['id']] and node['needsCards'] == [add['id']]


async def test_conflicting_sibling_is_not_a_partner(job, monkeypatch, tmp_path):
    # add I-01 + N1 add I-01 + N2 add I-01: N1 and N2 each pair with the add card only; together they are [V2-duplicate].
    from hazop_agent.review import effective
    out = effective.effective_outputs(job)
    pin(job, 'tk01-fa4')
    c2 = pin(job, 'tk01-fa4', text='other')
    m = IdMap.from_step1(jobs.read_artifact(job, 'step1'), jobs.read_artifact(job, 'step3'))
    row = {'itemId': c2['id'], 'type': 'add_interlock', 'reason': 'r', 'evidence': 'e', 'drawingDisagrees': False,
           'target': {'ref': 'I-02'}, 'value': {'kind': 'trip', 'text': 't', 'causeTags': [], 'finalElementTags': []}}
    card = store.add_card(job, fixup.make_card(job, {**fixup.check_change(row, out), 'id': 'x'}, m))
    store.decide(job, card['id'], 'accept', U)
    effective.record_fingerprint(job, card['id'])
    effective.refresh(job)
    use_reply(job, monkeypatch, tmp_path, 'interlock_conflict')
    batch = await fixup.run_pass(job, 'b1', U)
    add, n1, n2 = [store.load(job)['cards'][c] for c in batch['cardIds']]
    assert (add['change']['type'], n1['change']['target']['node'], n2['change']['target']['node']) == \
        ('add_interlock', 'N1', 'N2')
    assert n1['needsCards'] == [add['id']] and n2['needsCards'] == [add['id']]
    assert add['needsCards'] == [n1['id'], n2['id']]


async def test_pair_that_retexts_an_existing_error_is_not_a_partner(job, monkeypatch, tmp_path):
    # Same code [V2-x] alone and together, but the pair's text names more rows, and [W-fixed] disappears:
    # by code this would look like a fix; by text the pair adds a new error, so no partner link.
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    solo = [{'severity': 'error', 'text': 'ERROR [V2-x] I-01'}, {'severity': 'WARNING', 'text': 'WARNING [W-fixed] w'}]
    group = [{'severity': 'error', 'text': 'ERROR [V2-x] I-01, I-03'}]
    fake_preview(monkeypatch, solo=solo, group=group)
    batch = await fixup.run_pass(job, 'b1', U)
    cards = [store.load(job)['cards'][i] for i in batch['cardIds']]
    assert len(cards) == 2 and all(c['findings'] == group and c['needsCards'] == [] for c in cards)


async def test_failing_group_preview_falls_back_to_solo(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    solo = {'severity': 'WARNING', 'text': 'WARNING [S-1] alone'}

    def fake(job_id, changes, baseline=None):
        if len(changes) > 1:
            raise ValueError('rebuild produced no nodes')
        return None, [solo]
    monkeypatch.setattr(fixup, 'preview', fake)
    batch = await fixup.run_pass(job, 'b1', U)
    assert batch['status'] == 'done'
    for c in [store.load(job)['cards'][i] for i in batch['cardIds']]:
        assert c['findings'] == [solo] and c['needsCards'] == []


async def test_any_group_preview_error_falls_back_to_solo(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'fa004_c1')
    solo = {'severity': 'WARNING', 'text': 'WARNING [S-1] alone'}

    def fake(job_id, changes, baseline=None):
        if len(changes) > 1:
            raise RuntimeError('not one of the usual three')
        return None, [solo]
    monkeypatch.setattr(fixup, 'preview', fake)
    batch = await fixup.run_pass(job, 'b1', U)
    assert batch['status'] == 'done'
    for c in [store.load(job)['cards'][i] for i in batch['cardIds']]:
        assert c['findings'] == [solo] and c['needsCards'] == []


async def test_single_card_item_keeps_solo_findings_and_skips_the_group(job, monkeypatch, tmp_path):
    pin(job, 'tk01-fa4')
    use_reply(job, monkeypatch, tmp_path, 'pressure')
    solo = {'severity': 'WARNING', 'text': 'WARNING [S-1] alone'}
    calls = fake_preview(monkeypatch, solo=[solo], group=[])
    batch = await fixup.run_pass(job, 'b1', U)
    card = store.load(job)['cards'][batch['cardIds'][0]]
    assert card['findings'] == [solo] and card['needsCards'] == [] and calls == [1]
