"""The client review routes: the real pipeline in its child process, with the model faked."""
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from hazop_agent.auth import current_user
from hazop_agent.client_review import api, ask
from hazop_agent.errors import AUTH, OTHER
from hazop_agent.pipeline import llm
from hazop_agent.server import app

from .conftest import FIXTURE_PDF, user_as
from .test_client_review import SHEETS

URL = '/agent/client-review'
PDF, XLSX = (SHEETS / 'comments.pdf').read_bytes(), (SHEETS / 'comments.xlsx').read_bytes()
GOOD = {'title': 'The low level alarm does not stop the pump', 'detail': 'd', 'group': 'incorrect', 'severity': 'high', 'node': 'N1',
        'worksheet': [], 'drawing': [{'tag': 'LIC-101', 'claim': 'an indicator with no trip', 'at': None}], 'question': ''}


@pytest.fixture
def client(data_dir):
    with TestClient(app) as c:   # one event loop for the whole test, so a run goes on between requests
        yield c


@pytest.fixture
def model(monkeypatch):
    calls = []

    def install(judged, verdict='confirmed'):
        async def call(*, system, content, schema, schema_name, **_):
            calls.append((schema_name, content))
            if isinstance(judged, Exception):
                raise judged
            if schema_name == 'client_review_judge':
                return {'findings': judged, 'trouble': []}
            names = [p['text'].removeprefix('Picture ').removesuffix('.png:') for p in content if p.get('text', '').startswith('Picture ')]
            return {'verdicts': [{'id': n, 'verdict': verdict, 'seen': 's'} for n in names]}
        monkeypatch.setattr(llm, 'has_api_key', lambda: True)
        monkeypatch.setattr(llm, 'structured_call', call)
        return calls
    return install


def new(client, workbook=True):
    r = client.post(f'{URL}?fileName=client.pdf', content=PDF)
    assert r.status_code == 201, r.text
    review = r.json()['id']
    if workbook:
        assert client.put(f'{URL}/{review}/worksheet?fileName=study.xlsx', content=XLSX).status_code == 200
    return review


def finish(client, review, query=''):
    r = client.post(f'{URL}/{review}/run{query}')
    assert r.status_code == 202, r.text
    for _ in range(600):
        got = client.get(f'{URL}/{review}').json()
        if got['status'] != 'running':
            return got
        time.sleep(.1)
    raise AssertionError('still running')


def test_compare_with_the_model(client, model):
    calls = model([GOOD, {**GOOD, 'title': 'Invented', 'drawing': [{'tag': 'XV-999', 'claim': '', 'at': None}]}])
    got = finish(client, review := new(client))
    assert (got['status'], got['judged']) == ('done', 'done')
    titles = [f['title'] for f in got['findings']]
    assert GOOD['title'] in titles and 'Invented' not in titles
    assert any('PAHH-210' in t for t in titles)   # a code finding
    assert [c[0] for c in calls] == ['client_review_judge', 'client_review_look']
    assert any('PAHH-210' in p.get('text', '') for p in calls[0][1]) and any(p['type'] == 'input_image' for p in calls[0][1])
    report = client.get(f'{URL}/{review}/files/report.html')
    assert 'client.pdf' in report.text and 'sandbox' in report.headers['content-security-policy']
    assert client.get(URL).json()[0]['id'] == review


def test_a_rejected_second_look_drops_the_finding(client, model):
    model([GOOD], verdict='wrong')
    assert GOOD['title'] not in [f['title'] for f in finish(client, new(client))['findings']]


def test_a_failed_model_leaves_the_code_findings(client, model):
    model(RuntimeError('Error code: 401 invalid_api_key sk-secret'))
    got = finish(client, new(client))
    assert (got['status'], got['judged'], got['judgedReason']) == ('done', 'failed', AUTH)
    assert got['findings'] and 'sk-secret' not in json.dumps(got)


def test_without_a_key_nothing_is_judged(client, monkeypatch):
    monkeypatch.setattr(llm, 'has_api_key', lambda: False)
    got = finish(client, new(client))
    assert (got['status'], got['judged']) == ('done', 'skipped') and got['findings']


def test_drawing_only_never_calls_the_model(client, model):
    calls = model([GOOD])
    got = finish(client, review := new(client, workbook=False), '?mode=drawing')
    assert (got['status'], got['judged'], calls) == ('done', 'not needed', [])
    assert [n['node'] for n in got['extraction']['nodes']] == ['N1', 'N2', 'N3']
    assert client.get(f'{URL}/{review}/files/extraction.xlsx').content.startswith(b'PK')


def test_a_forgotten_workbook_is_not_a_drawing_only_run(client):
    r = client.post(f'{URL}/{new(client, workbook=False)}/run')
    assert r.status_code == 409 and 'no workbook' in r.json()['detail']


def test_a_second_run_shows_nothing_of_the_first(client, model):
    model([GOOD])
    review = new(client)
    finish(client, review)
    got = finish(client, review, '?mode=drawing')
    assert got['extraction'] and got['findings'] == []
    got = finish(client, review, '?judge=false')
    assert got['extraction'] is None and GOOD['title'] not in [f['title'] for f in got['findings']]


def test_an_unmarked_drawing_says_why_it_stopped(client):
    review = client.post(URL, content=FIXTURE_PDF.read_bytes()).json()['id']
    client.put(f'{URL}/{review}/worksheet', content=XLSX)
    got = finish(client, review)
    assert got['status'] == 'failed' and got['reason'].startswith('No node markings were found')
    assert 'findings' not in got and client.get(f'{URL}/{review}/files/report.html').status_code == 404


def test_a_broken_pdf_fails_without_details(client):
    review = client.post(URL, content=b'%PDF-1.7 broken').json()['id']
    got = finish(client, review, '?mode=drawing')
    assert (got['status'], got['reason']) == ('failed', OTHER)


def test_the_child_process_gets_no_secrets(client, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-secret')
    seen = {}
    real = api.asyncio.create_subprocess_exec

    async def spy(*args, env, **kwargs):
        seen.update(env)
        return await real(*args, env=env, **kwargs)
    monkeypatch.setattr(api.asyncio, 'create_subprocess_exec', spy)
    finish(client, new(client, workbook=False), '?mode=drawing')
    assert seen and not [k for k in seen if re_secret(k)] and 'sk-secret' not in seen.values()


def re_secret(name):
    return any(w in name.upper() for w in ('KEY', 'TOKEN', 'SECRET', 'PASSWORD'))


def test_another_organisation_sees_nothing(client):
    review = new(client, workbook=False)
    app.dependency_overrides[current_user] = lambda: user_as('admin', 'other-tenant')
    assert client.get(URL).json() == []
    for r in (client.get(f'{URL}/{review}'), client.get(f'{URL}/{review}/files/marked.pdf'), client.post(f'{URL}/{review}/run'), client.delete(f'{URL}/{review}')):
        assert r.status_code == 404


def test_members_may_read_but_not_run(client):
    review = new(client)
    app.dependency_overrides[current_user] = lambda: user_as('member')
    assert client.get(f'{URL}/{review}').status_code == 200
    assert client.post(f'{URL}/{review}/run').status_code == 403
    assert client.post(URL, content=PDF).status_code == 403


def test_uploads_are_checked(client):
    assert client.post(URL, content=b'hello').status_code == 400
    review = new(client, workbook=False)
    assert client.put(f'{URL}/{review}/worksheet', content=b'hello').status_code == 400
    other = io.BytesIO()
    with zipfile.ZipFile(other, 'w') as z:
        z.writestr('readme.txt', 'x')
    assert client.put(f'{URL}/{review}/worksheet', content=other.getvalue()).status_code == 400
    for bad in ('../../etc', 'a' * 31, 'A' * 32):
        assert client.get(f'{URL}/{bad}').status_code == 404
    assert client.get(f'{URL}/{review}/files/review.json').status_code == 404


def test_delete_and_restart(client):
    review = new(client, workbook=False)
    d = next((api.jobs.data_root()).glob(f'tenants/*/{api.FOLDER}/{review}'))
    (d / 'review.json').write_text(json.dumps({**json.loads((d / 'review.json').read_text()), 'status': 'running'}))
    assert client.get(f'{URL}/{review}').json()['status'] == 'failed'   # nothing is running it any more
    assert client.delete(f'{URL}/{review}').status_code == 204 and not d.exists()
    assert client.get('/agent/jobs').json() == []


async def test_too_much_text_is_refused_not_cut(tmp_path):
    (tmp_path / 'judge').mkdir()
    (tmp_path / 'judge/worksheet.txt').write_text('x' * (ask.MAX_TEXT + 1))
    with pytest.raises(ValueError, match='too long'):
        await ask.judge(tmp_path)


