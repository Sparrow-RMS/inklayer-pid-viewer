"""Phase 2 of the multi-tenant rollout: each organisation's drawings, worksheets, comments,
study package, chat and 3D views are kept apart (design doc §13), the shared data from
before moves into Sparrow (internal), and model calls are labelled with the organisation."""
import asyncio
import contextvars
import json
import os
import sqlite3
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi.testclient import TestClient
from langsmith.run_helpers import get_tracing_context

from hazop_agent import auth, cli, plant3d, storage, tenancy, tracing
from hazop_agent.auth import current_user
from hazop_agent.chat import thread_config
from hazop_agent.pipeline import jobs
from hazop_agent.server import app

from .conftest import FIXTURE_PDF, user_as
from .test_plant3d import PAGE, GatedStream

client = TestClient(app)
ACME, ZENITH = 'acme-id', 'zenith-id'
JOB = 'pid-sample-8c299cdeb0b7'


def act_as(tenant_id, role='admin'):
    """The next requests are signed in as an admin of this organisation."""
    app.dependency_overrides[current_user] = lambda: user_as(role, tenant_id=tenant_id)


def seed_job(tenant_id, job_id=JOB):
    """A drawing with its source PDF in an organisation's folder."""
    with tenancy.acting_for(tenant_id):
        jobs.ensure_job(job_id, fileName='pid-sample.pdf')
        jobs.stash_source(job_id, FIXTURE_PDF.read_bytes())
        jobs.write_artifact(job_id, 'step3', {'pages': [{'pageIndex': 0, 'nodes': [{'id': 'p0-node-1', 'label': 'Node 1'}]}]})


@pytest.fixture
def orgs(data_dir):
    seed_job(ACME)
    yield
    app.dependency_overrides.pop(current_user, None)


# --- each organisation sees only its own ------------------------------------------------------

def test_drawings_are_listed_and_served_only_to_their_organisation(orgs):
    act_as(ACME)
    assert [d['jobId'] for d in client.get('/agent/jobs').json()] == [JOB]
    assert client.get(f'/agent/jobs/{JOB}/source.pdf').status_code == 200
    act_as(ZENITH)
    assert client.get('/agent/jobs').json() == []
    assert client.get(f'/agent/jobs/{JOB}/source.pdf').status_code == 404


def test_the_same_drawing_in_two_organisations_is_two_jobs(orgs, data_dir):
    seed_job(ZENITH)
    acme, zenith = (data_dir / 'tenants' / t / JOB for t in (ACME, ZENITH))
    assert acme.is_dir() and zenith.is_dir() and acme != zenith
    with tenancy.acting_for(ZENITH):
        jobs.write_artifact(JOB, 'step3-consolidated', {'pages': []})
    with tenancy.acting_for(ACME):
        assert not jobs.has_artifact(JOB, 'step3-consolidated')


def test_worksheets_are_kept_apart(orgs):
    act_as(ACME)
    r = client.post(f'/agent/hazop/studies/{JOB}/deviations', json={'nodeId': 'p0-node-1', 'deviation': 'No flow'})
    assert r.status_code == 201
    (deviation,) = client.get(f'/agent/hazop/studies/{JOB}/worksheet').json()
    act_as(ZENITH)
    assert client.get(f'/agent/hazop/studies/{JOB}/worksheet').json() == []
    # Another organisation's item ids are unknown, not editable.
    dev_id = deviation['id']
    act_as(ZENITH)
    assert client.patch(f'/agent/hazop/deviations/{dev_id}', json={'deviation': 'taken over'}).status_code == 404
    assert client.delete(f'/agent/hazop/deviations/{dev_id}').status_code == 404
    act_as(ACME)  # the routes exist: the owner can still edit it
    assert client.patch(f'/agent/hazop/deviations/{dev_id}', json={'deviation': 'No flow at all'}).status_code == 200


def test_study_documents_are_kept_apart(orgs):
    act_as(ACME)
    r = client.post(f'/agent/hazop/studies/{JOB}/documents', params={'docType': 'pha', 'fileName': 'notes.txt'}, content=b'Acme only')
    if r.status_code == 422:  # the type list may differ; any accepted type will do
        doc_type = client.get(f'/agent/hazop/studies/{JOB}/package').json()['documentTypes'][0]['id']
        r = client.post(f'/agent/hazop/studies/{JOB}/documents', params={'docType': doc_type, 'fileName': 'notes.txt'}, content=b'Acme only')
    assert r.status_code == 201, r.text
    doc_id = r.json()['id']
    assert client.get(f'/agent/hazop/documents/{doc_id}/file').content == b'Acme only'
    act_as(ZENITH)
    assert client.get(f'/agent/hazop/studies/{JOB}/package').json()['documents'] == []
    assert client.get(f'/agent/hazop/documents/{doc_id}/file').status_code == 404


def test_an_id_that_could_leave_the_folder_is_refused(orgs):
    with tenancy.acting_for(ZENITH):
        for bad in ('..', '../acme-id', f'../{ACME}/{JOB}', 'a/b', '.hidden', ''):
            with pytest.raises(jobs.BadId):
                jobs.job_dir(bad)
            with pytest.raises(jobs.BadId):
                jobs.study_dir(bad)
    with pytest.raises(jobs.BadId):
        jobs.tenant_root('../elsewhere')


def test_nothing_is_stored_without_an_organisation(data_dir):
    def outside_any_request():
        for call in (jobs.jobs_root, lambda: jobs.job_dir(JOB), jobs.list_jobs):
            with pytest.raises(tenancy.NoTenant):
                call()
    contextvars.Context().run(outside_any_request)


# --- work in the background keeps its organisation --------------------------------------------

async def test_a_3d_view_in_progress_is_not_joined_by_another_organisation(orgs, monkeypatch):
    gate, calls = asyncio.Event(), []

    def stream(**kwargs):
        calls.append(kwargs)
        return GatedStream(PAGE, gate)
    monkeypatch.setattr(plant3d, '_get_client', lambda: NS(beta=NS(messages=NS(stream=stream))))

    async def post(http):
        response = await http.post('/agent/plant3d', params={'fileName': 'pid-sample.pdf'}, content=FIXTURE_PDF.read_bytes())
        return [json.loads(line) for line in response.text.splitlines() if line]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as http:
        act_as(ACME)
        first = asyncio.create_task(post(http))
        while not plant3d._generations:
            await asyncio.sleep(0.01)
        act_as(ZENITH)
        second = asyncio.create_task(post(http))
        while len(calls) < 2:
            await asyncio.sleep(0.01)
        gate.set()
        a, b = await first, await second
    # The same drawing, but each organisation's own generation, paid for and stored separately.
    assert a[0]['joined'] is False and b[0]['joined'] is False
    assert set(plant3d._generations) == set()
    with tenancy.acting_for(ACME):
        assert plant3d.page_path(JOB).exists()
    with tenancy.acting_for(ZENITH):
        assert plant3d.page_path(JOB).exists()


# --- the move of the shared data ----------------------------------------------------------------

def test_shared_data_moves_into_sparrow_internal_once(data_dir):
    (data_dir / JOB).mkdir()
    (data_dir / JOB / 'step3.json').write_text('{}')
    sqlite3.connect(data_dir / 'hazop.sqlite3').close()  # an empty database, as before any account existed
    for name in ('chat.sqlite3', 'chat.sqlite3-wal', '.bots-secret.key'):
        (data_dir / name).write_text(name)
    (data_dir / 'studies' / JOB).mkdir(parents=True)
    os.environ['ACCOUNTS_DB'] = str(data_dir / 'accounts.sqlite3')  # the default place, beside the data
    assert sorted(storage.move_shared_data()) == sorted([JOB, 'hazop.sqlite3', 'chat.sqlite3', 'chat.sqlite3-wal', '.bots-secret.key', 'studies'])
    (sparrow,) = auth.list_tenants()
    assert sparrow['name'] == auth.FIRST_TENANT
    dest = data_dir / 'tenants' / sparrow['id']
    assert (dest / JOB / 'step3.json').read_text() == '{}' and (dest / 'chat.sqlite3-wal').exists()
    assert sorted(p.name for p in data_dir.iterdir()) == ['accounts.sqlite3', 'tenants']
    assert storage.move_shared_data() == []  # nothing left: a second start does nothing


def test_the_move_never_overwrites(data_dir):
    with closing_tenant() as sparrow_id:
        dest = data_dir / 'tenants' / sparrow_id
        dest.mkdir(parents=True)
    (data_dir / 'notes.txt').write_text('left behind')
    (dest / 'notes.txt').write_text('already there')
    assert storage.move_shared_data() == []
    assert (dest / 'notes.txt').read_text() == 'already there'
    assert (data_dir / 'notes.txt').read_text() == 'left behind'


def test_a_fresh_install_has_nothing_to_move(data_dir):
    assert storage.move_shared_data() == []
    assert auth.list_tenants() == []


class closing_tenant:
    def __enter__(self):
        with auth._connect() as conn:
            return auth._first_tenant(conn)

    def __exit__(self, *exc):
        return False


# --- the CLI names its organisation ----------------------------------------------------------------

def test_cli_drawing_commands_need_an_organisation(data_dir, capsys):
    with pytest.raises(SystemExit):
        cli.main(['list'])
    assert 'required: --tenant' in capsys.readouterr().err
    assert cli.main(['list', '--tenant', 'Nobody']) == 1
    assert 'no organisation' in capsys.readouterr().out


def test_cli_works_in_the_named_organisations_folder(data_dir, capsys):
    auth.create_operator('ops@sparrow.example', 'correct horse battery')
    acme = auth.create_tenant('Acme', 'ops@sparrow.example', 'boss@acme.example', 'correct horse battery')
    seed_job(acme)
    assert cli.main(['list', '--tenant', 'ACME']) == 0  # the name, any capitalisation
    assert JOB in capsys.readouterr().out
    auth.create_tenant('Zenith', 'ops@sparrow.example', 'boss@zenith.example', 'correct horse battery')
    assert cli.main(['list', '--tenant', 'Zenith']) == 0
    assert JOB not in capsys.readouterr().out


# --- tracing is labelled with the organisation ----------------------------------------------

def test_runs_carry_the_organisation(data_dir):
    with tenancy.acting_for(ACME):
        config = thread_config(JOB, 'hazop-chat')
        with tracing.for_tenant():
            context = get_tracing_context()
    assert config['configurable'] == {'thread_id': JOB}  # the chat database is the organisation's own
    assert config['metadata'] == {'thread_id': f'{ACME}:{JOB}', 'tenant_id': ACME}
    assert config['tags'] == [f'tenant:{ACME}'] and config['run_name'] == 'hazop-chat'
    assert context['metadata']['tenant_id'] == ACME and f'tenant:{ACME}' in context['tags']


def test_a_claude_answer_is_traced_with_its_tokens():
    message = NS(content=[NS(type='text', text='{"ok": true}')], stop_reason='end_turn', model='claude-opus-5-5',
                 usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=50, cache_creation_input_tokens=0))
    out = tracing.claude_output(message)
    assert out['content'] == '{"ok": true}'
    assert out['usage_metadata']['input_tokens'] == 150 and out['usage_metadata']['total_tokens'] == 170
    assert tracing._strip_base64({'source': {'type': 'base64', 'data': 'x' * 10}}) == {'source': {'type': 'base64', 'data': '<10 base64 characters>'}}


@pytest.mark.parametrize('env, expected', [
    ({'LANGSMITH_API_KEY': 'k'}, 'true'),
    ({'LANGSMITH_API_KEY': 'k', 'LANGSMITH_TRACING': 'false'}, 'false'),
    ({}, None),
])
def test_tracing_is_on_by_default_when_langsmith_is_set_up(monkeypatch, env, expected):
    for name in ('LANGSMITH_API_KEY', 'LANGCHAIN_API_KEY', *tracing._SWITCHES):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    tracing.enable_by_default()
    assert os.environ.get('LANGSMITH_TRACING') == expected
