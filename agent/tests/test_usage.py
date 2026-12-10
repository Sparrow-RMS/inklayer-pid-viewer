"""Billing: every model call is recorded with its organisation, feature, drawing, tokens and cost
(usage.py), and operators see each organisation's cost per month (operators.py)."""
import contextvars
import csv
import io
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from hazop_agent import auth, plant3d, tenancy, usage
from hazop_agent.pipeline import llm
from hazop_agent.server import app

from .conftest import FIXTURE_PDF, TEST_TENANT
from .test_plant3d import PAGE, FakeStream

client = TestClient(app)
PASSWORD = 'correct horse battery'
OPERATOR = 'ops@sparrow.example'


def rows():
    with closing(sqlite3.connect(auth.accounts_db_path())) as conn:
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute('SELECT * FROM usage_records ORDER BY at')]
        except sqlite3.OperationalError:
            return []


# --- prices and cost ------------------------------------------------------------------------------

def test_a_claude_call_is_priced_per_million_tokens():
    # Opus 5.5: $4 in, $20 out, $0.20 cache read, $5 cache write.
    assert usage.cost('claude-opus-5-5', 1_000_000, 100_000, 2_000_000, 10_000) == pytest.approx(4 + 2 + 0.4 + 0.05)
    assert usage.cost('some-unknown-model', 1000, 1000) is None


def test_prices_can_be_added_or_changed_from_a_file(tmp_path, monkeypatch):
    path = tmp_path / 'prices.json'
    path.write_text(json.dumps({'gpt-5.6': {'input': 1.25, 'output': 10, 'cacheRead': 0.125}, 'claude-opus-5-5': {'input': 3}}))
    monkeypatch.setenv('MODEL_PRICES_FILE', str(path))
    assert usage.cost('gpt-5.6', 1_000_000, 0, 1_000_000) == pytest.approx(1.375)
    assert usage.cost('gpt-5.6-2026-01-15', 1_000_000) == pytest.approx(1.25)  # a dated id takes its base price
    assert usage.prices()['claude-opus-5-5'] == {'input': 3, 'output': 20.0, 'cacheRead': 0.20, 'cacheWrite': 5.0}


def test_a_bad_prices_file_falls_back_to_the_built_in_prices(tmp_path, monkeypatch):
    path = tmp_path / 'prices.json'
    path.write_text('not json')
    monkeypatch.setenv('MODEL_PRICES_FILE', str(path))
    assert usage.prices() == usage.BUILT_IN_PRICES


# --- recording -----------------------------------------------------------------------------------

def test_a_call_is_recorded_for_the_organisation_feature_and_drawing(jobs_dir):
    with usage.activity('worksheet', 'drawing-1'):
        usage.record_claude(NS(model='claude-opus-5-5', usage=NS(input_tokens=100, output_tokens=50,
                                                                 cache_read_input_tokens=1000, cache_creation_input_tokens=0)))
    (r,) = rows()
    assert (r['tenant_id'], r['feature'], r['job_id'], r['provider'], r['model']) == (TEST_TENANT, 'worksheet', 'drawing-1', 'anthropic', 'claude-opus-5-5')
    assert (r['input_tokens'], r['output_tokens'], r['cache_read_tokens']) == (100, 50, 1000)
    assert r['cost_usd'] == pytest.approx((100 * 4 + 50 * 20 + 1000 * 0.2) / 1e6)


def test_openai_and_chat_calls_count_cached_input_once(jobs_dir):
    usage.record_openai(NS(model='gpt-5.6', usage=NS(input_tokens=1000, output_tokens=10, input_tokens_details=NS(cached_tokens=600))), 'gpt-5.6')
    usage.record_langchain(NS(usage_metadata={'input_tokens': 500, 'output_tokens': 5, 'input_token_details': {'cache_read': 200}},
                              response_metadata={'model_name': 'gpt-5.6'}), 'gpt-5.6')
    a, b = rows()
    assert (a['input_tokens'], a['cache_read_tokens'], a['output_tokens'], a['cost_usd']) == (400, 600, 10, None)  # no price for it
    assert (b['input_tokens'], b['cache_read_tokens'], b['feature']) == (300, 200, 'other')


def test_a_call_for_no_organisation_is_not_recorded(data_dir):
    contextvars.Context().run(usage.record, 'anthropic', 'claude-opus-5-5', 10, 10)
    assert rows() == []


def test_recording_never_breaks_the_call(jobs_dir, monkeypatch):
    monkeypatch.setenv('ACCOUNTS_DB', '/nonexistent/dir/that/cannot/be/made/accounts.sqlite3')
    usage.record('anthropic', 'claude-opus-5-5', 10, 10)  # logged, not raised


async def test_the_pipeline_records_each_openai_call(jobs_dir, monkeypatch):
    async def create(**kwargs):
        return NS(output_text='{"ok": true}', model='gpt-5.6',
                  usage=NS(input_tokens=120, output_tokens=7, input_tokens_details=NS(cached_tokens=20)))
    monkeypatch.setattr(llm, 'get_client', lambda: NS(responses=NS(create=create)))
    monkeypatch.setenv('PIPELINE_PROVIDER', 'openai')
    with usage.activity('pipeline', 'drawing-9'):
        assert await llm.structured_call(system='s', content=[llm.text_part('x')], schema={}, schema_name='t') == {'ok': True}
    (r,) = rows()
    assert (r['feature'], r['job_id'], r['input_tokens'], r['cache_read_tokens']) == ('pipeline', 'drawing-9', 100, 20)


def test_a_3d_view_records_its_claude_call(jobs_dir, monkeypatch):
    monkeypatch.setattr(plant3d, '_get_client', lambda: NS(beta=NS(messages=NS(stream=lambda **kw: FakeStream(PAGE)))))
    r = client.post('/agent/plant3d', params={'fileName': 'pid-sample.pdf'}, content=FIXTURE_PDF.read_bytes())
    assert r.status_code == 200
    (rec,) = rows()
    assert (rec['tenant_id'], rec['feature'], rec['model'], rec['output_tokens']) == (TEST_TENANT, '3d-view', 'claude-opus-5-5', 20)
    assert rec['job_id'] and rec['cost_usd'] == pytest.approx((10 * 4 + 20 * 20) / 1e6)


# --- the operator's billing view ---------------------------------------------------------------

@pytest.fixture
def billing(data_dir, monkeypatch):
    monkeypatch.setenv('AGENT_SESSION_SECRET', 'test-secret-test-secret-test-secret-0123')
    app.dependency_overrides.clear()
    auth._failures.clear()
    auth.create_operator(OPERATOR, PASSWORD)
    acme = auth.create_tenant('Acme', OPERATOR, 'boss@acme.example', PASSWORD, seats=10)
    zenith = auth.create_tenant('Zenith', OPERATOR, 'boss@zenith.example', PASSWORD)
    auth.create_tenant('Quiet Co', OPERATOR, 'boss@quiet.example', PASSWORD)
    with closing(auth._connect()) as conn, conn:
        for i, (tenant, at, feature, job, model, inp, out, cost) in enumerate([
            (acme, '2026-11-03T10:00:00+00:00', 'pipeline', 'd1', 'claude-opus-5-5', 1000, 200, 0.008),
            (acme, '2026-11-03T10:01:00+00:00', 'pipeline', 'd1', 'claude-opus-5-5', 1000, 200, 0.008),
            (acme, '2026-11-20T09:00:00+00:00', '3d-view', 'd2', 'claude-opus-5-5', 5000, 9000, 0.2),
            (acme, '2026-11-21T09:00:00+00:00', 'chat', 'd1', 'gpt-5.6', 300, 20, None),
            (zenith, '2026-11-30T23:59:59+00:00', 'pipeline', 'd9', 'claude-opus-5-5', 100, 10, 0.0006),
            (zenith, '2026-12-01T00:00:00+00:00', 'worksheet', 'd9', 'claude-opus-5-5', 100, 10, 0.5),  # next month
        ]):
            conn.execute('INSERT INTO usage_records (id, tenant_id, at, feature, job_id, provider, model, input_tokens, output_tokens, cost_usd) '
                         'VALUES (?,?,?,?,?,?,?,?,?,?)', (f'u{i}', tenant, at, feature, job, 'x', model, inp, out, cost))
    r = client.post('/agent/operator/login', json={'email': OPERATOR, 'password': PASSWORD})
    yield {'Authorization': f"Bearer {r.json()['token']}"}, acme, zenith


def test_billing_adds_up_each_organisation_for_the_month(billing):
    op, acme, zenith = billing
    report = client.get('/agent/operator/billing', params={'month': '2026-11'}, headers=op).json()
    assert [t['name'] for t in report['tenants']] == ['Acme', 'Zenith', 'Quiet Co']  # most expensive first; no use still listed
    a, z, q = report['tenants']
    assert (a['calls'], a['cost'], a['unpricedCalls'], a['drawingsRun'], a['users'], a['seats']) == (4, pytest.approx(0.216), 1, 1, 1, 10)
    assert a['tokens'] == {'input': 7300, 'output': 9420, 'cacheRead': 0, 'cacheWrite': 0}
    assert a['byFeature'] == {'pipeline': {'calls': 2, 'cost': pytest.approx(0.016)}, '3d-view': {'calls': 1, 'cost': 0.2},
                              'chat': {'calls': 1, 'cost': 0}}
    assert (z['calls'], z['cost']) == (1, pytest.approx(0.0006))  # the call on 1 December is next month's
    assert (q['calls'], q['cost'], q['byFeature']) == (0, 0, {})
    assert report['total'] == {'calls': 5, 'cost': pytest.approx(0.2166), 'unpricedCalls': 1}
    assert report['unpricedModels'] == ['gpt-5.6'] and report['month'] == '2026-11'


def test_billing_exports_as_a_spreadsheet(billing):
    op, _, _ = billing
    r = client.get('/agent/operator/billing.csv', params={'month': '2026-11'}, headers=op)
    assert r.status_code == 200 and 'inklayer-billing-2026-11.csv' in r.headers['content-disposition']
    table = list(csv.DictReader(io.StringIO(r.text)))
    assert [(row['organisation'], row['cost (USD)'], row['3d-view (USD)']) for row in table][:2] == [('Acme', '0.2160', '0.2000'), ('Zenith', '0.0006', '0.0000')]


def test_one_organisation_month_by_month(billing, monkeypatch):
    op, acme, _ = billing
    r = client.get(f'/agent/operator/tenants/{acme}/billing', params={'months': 24}, headers=op).json()
    assert len(r['months']) == 24 and r['months'][-1]['month'] > '2026-11'
    november = next(m for m in r['months'] if m['month'] == '2026-11')
    assert november['cost'] == pytest.approx(0.216) and november['byFeature'] == {'pipeline': pytest.approx(0.016), '3d-view': 0.2, 'chat': 0}
    assert [(m['model'], m['calls'], m['cost']) for m in r['byModel']] == [('claude-opus-5-5', 3, pytest.approx(0.216)), ('gpt-5.6', 1, None)]


def test_prices_show_and_models_without_one_are_named(billing):
    op, _, _ = billing
    r = client.get('/agent/operator/prices', headers=op).json()
    assert r['prices']['claude-opus-5-5']['input'] == 4.0 and r['modelsWithoutPrice'] == ['gpt-5.6']


def test_only_operators_see_billing(billing):
    _, acme, _ = billing
    user = client.post('/agent/auth/login', json={'email': 'boss@acme.example', 'password': PASSWORD}).json()['token']
    for path in ('/agent/operator/billing', '/agent/operator/billing.csv', f'/agent/operator/tenants/{acme}/billing', '/agent/operator/prices'):
        assert client.get(path, headers={'Authorization': f'Bearer {user}'}).status_code == 401
    assert client.get('/agent/operator/billing', params={'month': '2026-13'}, headers=billing[0]).status_code == 422


def test_an_odd_usage_block_is_recorded_as_far_as_it_goes(jobs_dir):
    usage.record_claude(NS(model='claude-opus-5-5', usage=NS(output_tokens=7)))  # no input count
    usage.record_openai(NS(usage=NS(input_tokens=None, output_tokens='x')), 'gpt-5.6')
    a, b = rows()
    assert (a['input_tokens'], a['output_tokens']) == (0, 7) and (b['input_tokens'], b['output_tokens']) == (0, 0)
