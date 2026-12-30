"""The client review routes: the real pipeline in its child process, with the model faked."""
import asyncio
import io
import json
import re
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from e2b import TimeoutException
from fastapi.testclient import TestClient

from hazop_agent.auth import current_user
from hazop_agent.client_review import api, ask, core, measure, sandbox
from hazop_agent.errors import AUTH, OTHER
from hazop_agent.pipeline import llm
from hazop_agent.server import app

from .conftest import FIXTURE_PDF, user_as
from .test_client_review import SHEETS, as_picture, words_of

URL = '/agent/client-review'
PDF, XLSX = (SHEETS / 'comments.pdf').read_bytes(), (SHEETS / 'comments.xlsx').read_bytes()
GOOD = {'title': 'The low level alarm does not stop the pump', 'detail': 'd', 'group': 'incorrect', 'severity': 'high', 'node': 'N1',
        'worksheet': [], 'drawing': [{'tag': 'LIC-101', 'claim': 'an indicator with no trip', 'at': None}], 'question': ''}


@pytest.fixture(autouse=True)
def no_live_sandbox(monkeypatch):
    monkeypatch.delenv('E2B_API_KEY', raising=False)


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
            if schema_name == 'client_review_read':
                return {'tiles': []}
            if schema_name == 'client_review_judge':
                return {'findings': judged, 'trouble': []}
            ids = re.findall(r'^## (\S+)', '\n'.join(p.get('text', '') for p in content), re.M)
            return {'verdicts': [{'id': i, 'verdict': verdict(i) if callable(verdict) else verdict, 'seen': 's'} for i in ids]}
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
    assert calls[0][0] == 'client_review_judge' and {c[0] for c in calls[1:]} == {'client_review_look'}
    assert got['setAside'] == []
    assert any('PAHH-210' in p.get('text', '') for p in calls[0][1]) and any(p['type'] == 'input_image' for p in calls[0][1])
    report = client.get(f'{URL}/{review}/files/report.html')
    assert 'client.pdf' in report.text and 'sandbox' in report.headers['content-security-policy']
    assert client.get(URL).json()[0]['id'] == review


def test_a_rejected_second_look_drops_the_finding(client, model):
    model([GOOD], verdict='wrong')
    assert GOOD['title'] not in [f['title'] for f in finish(client, new(client))['findings']]


def test_a_code_finding_the_second_look_rejects_is_set_aside(client, model, monkeypatch):
    model([], verdict='wrong')
    got = finish(client, review := new(client))
    assert got['setAside'] and all(f['by'] == 'code' and f['reason'] == 's' for f in got['setAside'])
    assert not {f['id'] for f in got['setAside']} & {f['id'] for f in got['findings']}
    assert finish(client, review, '?judge=false')['setAside'] == []
    model(RuntimeError('boom'), verdict='wrong')
    assert finish(client, review)['setAside'] == []
    monkeypatch.setattr(llm, 'has_api_key', lambda: False)
    assert finish(client, review)['setAside'] == []


def test_a_failed_look_at_the_code_findings_keeps_the_judged_ones(client, model):
    def verdict(i):
        if not i.startswith('j'):
            raise RuntimeError('boom')
        return 'confirmed'
    model([GOOD], verdict=verdict)
    got = finish(client, new(client))
    assert (got['status'], got['judged'], got['setAside']) == ('done', 'done', [])
    assert GOOD['title'] in [f['title'] for f in got['findings']]


async def test_the_second_look_batches_whole_questions(tmp_path, monkeypatch):
    q = lambda i, kind, *pictures, text='': {'id': i, 'kind': kind, 'text': f'## {i}\n{text}', 'pictures': list(pictures)}
    asked = [q(f'j{i}', 'judged', f'j{i}.png') for i in range(3)] + [q(f'N{i}', 'node', f'N{i}_1.png', 'sheet.png') for i in range(30)] + [q(f'c{i}', 'code', 'c.png') for i in range(45)]
    over = [q('many', 'code', *(f'm{i}.png' for i in range(ask.MAX_IMAGES + 1))), q('long', 'code', 'c.png', text='x' * ask.MAX_TEXT)]
    (tmp_path / 'look').mkdir()
    for name in {p for x in asked + over for p in x['pictures']}:
        (tmp_path / 'look' / name).write_bytes(b'png')
    (tmp_path / 'look/questions.json').write_text(json.dumps({'questions': asked + over}))
    calls = []

    async def call(*, content, **_):
        texts = [p['text'] for p in content if p['type'] == 'input_text']
        calls.append((re.findall(r'^## (\S+)', texts[0], re.M), [t.removeprefix('Picture ').removesuffix(':') for t in texts[1:]]))
        return {'verdicts': [{'id': i, 'verdict': 'confirmed', 'seen': 's'} for i in [*calls[-1][0], 'unasked']]}
    monkeypatch.setattr(llm, 'structured_call', call)
    got = await ask.look(tmp_path)
    assert sorted(v['id'] for v in got['verdicts']) == sorted(x['id'] for x in asked)
    assert sorted(i for ids, _ in calls for i in ids) == sorted(x['id'] for x in asked)
    for ids, pictures in calls:
        assert len(ids) <= ask.MAX_IMAGES and len(pictures) == len(set(pictures)) <= ask.MAX_IMAGES
        assert all(p in pictures for x in asked if x['id'] in ids for p in x['pictures'])
        assert len({i.startswith('j') for i in ids}) == 1
    assert max(sum(i.startswith('N') for i in ids) for ids, _ in calls) == ask.MAX_IMAGES - 1   # the shared sheet picture counts once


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
    monkeypatch.setenv('E2B_API_KEY', 'e2b-secret')
    seen = {}
    real = api.asyncio.create_subprocess_exec

    async def spy(*args, env, **kwargs):
        seen.update(env)
        return await real(*args, env=env, **kwargs)
    monkeypatch.setattr(api.asyncio, 'create_subprocess_exec', spy)
    finish(client, new(client, workbook=False), '?mode=drawing')
    assert seen and not [k for k in seen if re_secret(k)] and not {'sk-secret', 'e2b-secret'} & set(seen.values())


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




def test_tiny_lettering_is_read_by_the_model_first(client, monkeypatch, tmp_path):
    asked = []

    async def call(*, content, schema_name, **_):
        asked.append(schema_name)
        return {'tiles': [{'tile': 'tile_1.png', 'items': [{'text': 'x', 'at': [1, 2], 'bubble': False, 'turned': False}]}, {'tile': '../judge', 'items': []}]}
    monkeypatch.setattr(llm, 'has_api_key', lambda: True)
    monkeypatch.setattr(llm, 'structured_call', call)
    sent = sandboxed(monkeypatch)
    review = client.post(URL, content=as_picture(tmp_path / 'p.pdf', 60, margin=300, name='comments').read_bytes()).json()['id']
    got = finish(client, review, '?mode=drawing')
    assert got['status'] == 'done' and set(asked) == {'client_review_read'} and 'reading' in [s['name'] for s in got['steps']]
    asked.clear()
    assert finish(client, review, '?mode=drawing&judge=false')['status'] == 'done' and not asked
    assert len(sent) == 2   # the sandbox is not a model: it reads with judge=false too


def sandboxed(monkeypatch, **reply):
    """A sandbox that answers with the words of the comments sheet (the picture's original), or with `reply`."""
    sent = []

    async def read(folder):
        sent.append(folder)
        asked = json.loads((folder / 'ocr/pages.json').read_text())
        words = words_of(SHEETS / 'comments.pdf', asked['pages'][0]['view'])
        (folder / 'ocr/reply.json').write_text(json.dumps({'pdf': asked['pdf'], **(reply or {'pages': [{'no': 0, 'words': words}]})}))
    monkeypatch.setenv('E2B_API_KEY', 'e2b-test')
    monkeypatch.setattr(sandbox, 'read', read)
    return sent


def a_picture(client, tmp_path):
    return client.post(URL, content=as_picture(tmp_path / 'p.pdf', 200, name='comments').read_bytes()).json()['id']


def test_a_picture_is_sent_to_the_sandbox_once(client, model, monkeypatch, tmp_path):
    calls = model([])
    sent = sandboxed(monkeypatch)
    got = finish(client, a_picture(client, tmp_path), '?mode=drawing')
    assert (got['status'], len(sent)) == ('done', 1) and [n['node'] for n in got['extraction']['nodes']] == ['N1', 'N2', 'N3']
    assert 'client_review_read' in [c[0] for c in calls]   # a sharp picture is read by the model too
    calls.clear()
    assert finish(client, new(client), '?judge=false')['status'] == 'done' and len(sent) == 1 and not calls   # a drawing with text stays here


def test_without_a_sandbox_key_the_reason_is_shown(client, monkeypatch, tmp_path):
    sent = sandboxed(monkeypatch)
    monkeypatch.delenv('E2B_API_KEY')
    monkeypatch.setenv('PATH', str(tmp_path))   # no Tesseract either
    got = finish(client, a_picture(client, tmp_path), '?mode=drawing')
    assert (got['status'], sent) == ('failed', []) and 'No sandbox key (E2B_API_KEY)' in got['reason']


def test_a_failed_sandbox_without_tesseract_stops_with_the_reason(client, monkeypatch, tmp_path):
    sandboxed(monkeypatch, failed=core.TOO_SLOW)
    monkeypatch.setenv('PATH', str(tmp_path))
    got = finish(client, a_picture(client, tmp_path), '?mode=drawing')
    assert got['status'] == 'failed' and 'took too long, and Tesseract is not installed' in got['reason']


def box_that(monkeypatch, words=b'{"pdf": "abc", "pages": []}', error=None, size=None):
    """A fake AsyncSandbox; returns what was done to it."""
    log = {'uploads': [], 'killed': 0}

    async def write(path, data, **kwargs):
        log['uploads'].append(path)
        log.setdefault('write', []).append(kwargs)

    async def get_info(path):
        if words is None:
            raise FileNotFoundError(path)
        return SimpleNamespace(size=size or len(words))

    async def read(path, format):
        return bytearray(words)

    async def run(command, **kwargs):
        log['run'] = command, kwargs
        if error:
            raise error

    async def kill():
        log['killed'] += 1

    async def create(**kwargs):
        log['create'] = kwargs
        return SimpleNamespace(files=SimpleNamespace(write=write, get_info=get_info, read=read), commands=SimpleNamespace(run=run), kill=kill)
    monkeypatch.setattr(sandbox.AsyncSandbox, 'create', create)
    return log


def to_send(tmp_path):
    (tmp_path / 'ocr').mkdir()
    (tmp_path / 'ocr/pages.pdf').write_bytes(b'%PDF-')
    (tmp_path / 'ocr/pages.json').write_text(json.dumps({'pdf': 'abc', 'pages': [{'no': 0}, {'no': 1}]}))
    (tmp_path / 'worksheet.xlsx').write_bytes(b'secret')
    return tmp_path


async def test_the_sandbox_gets_the_pages_and_nothing_else(tmp_path, monkeypatch):
    log = box_that(monkeypatch)
    await sandbox.read(to_send(tmp_path))
    assert [Path(p).name for p in log['uploads']] == ['pages.pdf', 'pages.json', 'vm_ocr.py']
    assert log['create']['allow_internet_access'] is False and 'envs' not in log['create'] and log['create']['metadata'] == {'run': 'client-review'}
    assert log['run'] == ('python3 vm_ocr.py', {'cwd': '/home/user', 'timeout': 600}) and log['create']['timeout'] == 1200 and log['killed'] == 1
    assert log['write'] == [{'request_timeout': 300}] * 3   # the default of 60 s is too short for a large upload
    assert json.loads((tmp_path / 'ocr/reply.json').read_text()) == {'pdf': 'abc', 'pages': []}


@pytest.mark.parametrize('how,says', [({'error': RuntimeError('sk-secret'), 'words': None}, 'UNUSABLE'), ({'error': TimeoutException('sk-secret'), 'words': None}, 'TOO_SLOW'),
                                      ({'size': 21 * 1024 * 1024}, 'UNUSABLE')], ids=['error', 'timeout', 'oversized'])
async def test_a_sandbox_that_fails_says_so_and_is_killed(tmp_path, monkeypatch, how, says):
    log = box_that(monkeypatch, **how)
    await sandbox.read(to_send(tmp_path))
    assert json.loads((tmp_path / 'ocr/reply.json').read_text()) == {'pdf': 'abc', 'failed': getattr(core, says)} and log['killed'] == 1


async def test_the_pages_finished_before_a_timeout_are_used(tmp_path, monkeypatch):
    log = box_that(monkeypatch, words=b'{"pdf": "abc", "pages": [{"no": 0, "words": []}]}', error=TimeoutException('slow'))
    await sandbox.read(to_send(tmp_path))
    assert json.loads((tmp_path / 'ocr/reply.json').read_text())['pages'] == [{'no': 0, 'words': []}] and log['killed'] == 1


async def test_pictures_too_large_to_send_are_not_read_into_the_server(tmp_path, monkeypatch):
    log = box_that(monkeypatch)
    monkeypatch.setattr(sandbox, 'MAX_SENT', 3)
    await sandbox.read(to_send(tmp_path))
    assert json.loads((tmp_path / 'ocr/reply.json').read_text()) == {'pdf': 'abc', 'failed': core.TOO_BIG} and 'create' not in log


def test_a_second_pass_that_stops_keeps_the_first_result(client, model, monkeypatch, tmp_path):
    calls = model([])
    sandboxed(monkeypatch)
    real = api._pipeline

    async def pipeline(*args, cwd):
        if args[0] == 'prepare' and (cwd / 'run/read/reply.json').exists():
            raise api.Stopped('the model misled the markings')
        await real(*args, cwd=cwd)
    monkeypatch.setattr(api, '_pipeline', pipeline)
    got = finish(client, a_picture(client, tmp_path), '?mode=drawing')
    assert got['status'] == 'done' and [n['node'] for n in got['extraction']['nodes']] == ['N1', 'N2', 'N3']
    assert 'client_review_read' in [c[0] for c in calls]


async def test_a_cancelled_run_kills_its_sandbox(tmp_path, monkeypatch):
    log = box_that(monkeypatch, error=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await sandbox.read(to_send(tmp_path))
    assert log['killed'] == 1 and not (tmp_path / 'ocr/reply.json').exists()


def test_measure_counts_a_failed_sandbox_as_invalid(tmp_path):
    (tmp_path / 'ocr').mkdir()
    (tmp_path / 'ocr/pages.json').write_text(json.dumps({'pdf': 'abc', 'pages': [{'no': 0}]}))
    (tmp_path / 'ocr/reply.json').write_text(json.dumps({'pdf': 'abc', 'failed': core.UNUSABLE}))
    for judge, state in ((True, 'done'), (False, 'skipped')):
        assert 'sandbox' in measure._unfinished(tmp_path, judge, state, None)
    (tmp_path / 'ocr/reply.json').write_text('{"pdf": ')
    assert 'sandbox' in measure._unfinished(tmp_path, False, 'skipped', None)
    (tmp_path / 'ocr/reply.json').write_text(json.dumps({'pdf': 'abc', 'pages': []}))   # a page it did not finish
    assert 'sandbox' in measure._unfinished(tmp_path, False, 'skipped', None)
    (tmp_path / 'ocr/reply.json').write_text(json.dumps({'pdf': 'abc', 'pages': [{'no': 0, 'words': []}]}))
    assert measure._unfinished(tmp_path, False, 'skipped', 'why') is None


def test_a_file_held_for_a_moment_is_read_again(tmp_path, monkeypatch):
    (tmp_path / 'log.json').write_text('{"a": 1}')
    real, fails = Path.read_text, [PermissionError, PermissionError]

    def held(self, *args, **kwargs):
        if fails:
            raise fails.pop()
        return real(self, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', held)
    assert api._read(tmp_path / 'log.json') == {'a': 1}
    fails.append(FileNotFoundError)   # removed by a rerun between looking and reading
    assert api._read(tmp_path / 'log.json', {}) == {}


def test_a_rerun_waits_for_a_reader_to_let_go(client, monkeypatch):
    review = new(client, workbook=False)
    finish(client, review, '?mode=drawing')
    real, held = api.shutil.rmtree, [True]   # a file that is being read stays, so the folder does too
    monkeypatch.setattr(api.shutil, 'rmtree', lambda *args, **kwargs: None if held and held.pop() else real(*args, **kwargs))
    assert finish(client, review, '?mode=drawing')['status'] == 'done'


def test_measure_runs_the_servers_steps_and_scores_them(tmp_path, model, monkeypatch, capsys):
    model([GOOD])
    monkeypatch.setattr(measure, 'load_dotenv', lambda *_: None)
    case = tmp_path / 'cases/one'
    case.mkdir(parents=True)
    (case / 'marked.pdf').write_bytes(PDF)
    (case / 'worksheet.xlsx').write_bytes(XLSX)
    (case / 'key.json').write_text(json.dumps({'source': 's', 'expected': [{'what': 'judged', 'check': ['judgement'], 'tags': ['LIC-101']}, {'what': 'code', 'check': ['tag-not-found'], 'tags': ['PAHH-210']}]}))
    scores = lambda label: json.loads((tmp_path / f'cases/_results/{label}/scores.json').read_text())['cases']['one']
    measure.main([str(tmp_path / 'cases'), '--label', 'base'])
    [got] = scores('base')
    assert (got['valid'], got['judged'], got['found'], got['missed']) == (True, 'done', 2, 0) and got['unjudged']
    assert (tmp_path / 'cases/_results/base/one/1/run/report.html').exists()
    model(RuntimeError('boom'))
    capsys.readouterr()
    measure.main([str(tmp_path / 'cases'), '--label', 'again', '--times', '2'])
    assert [x['valid'] for x in scores('again')] == [False, False]
    out = capsys.readouterr().out
    assert 'base' in out and 'again' in out and 'invalid' in out
    measure.main([str(tmp_path / 'cases'), '--label', 'code', '--no-judge'])
    assert [(x['valid'], x['found']) for x in scores('code')] == [(True, 1)]


def a_case(tmp_path, monkeypatch):
    monkeypatch.setattr(measure, 'load_dotenv', lambda *_: None)
    case = tmp_path / 'cases/one'
    case.mkdir(parents=True)
    (case / 'marked.pdf').write_bytes(PDF)
    (case / 'worksheet.xlsx').write_bytes(XLSX)
    (case / 'key.json').write_text(json.dumps({'expected': []}))
    return lambda: measure.main([str(tmp_path / 'cases'), '--label', 'l']) or json.loads((tmp_path / 'cases/_results/l/scores.json').read_text())['cases']['one'][0]


def test_measure_counts_a_failed_second_look_as_invalid(tmp_path, model, monkeypatch):
    def verdict(i):
        if not i.startswith('j'):
            raise RuntimeError('boom')
        return 'confirmed'
    model([GOOD], verdict=verdict)
    got = a_case(tmp_path, monkeypatch)()
    assert (got['valid'], got['judged']) == (False, 'done') and 'second look' in got['why']


@pytest.mark.parametrize('answered', [False, True])
def test_measure_counts_a_failed_reading_of_the_drawing_as_invalid(tmp_path, monkeypatch, answered):
    async def steps(folder, *_):   # the real reading needs a picture and its text reader
        (folder / 'read').mkdir(parents=True)
        (folder / 'read/TASK.md').write_text('t')
        if answered:
            (folder / 'read/reply.json').write_text('{}')
        (folder / 'score.json').write_text(json.dumps({'items': [], 'right': [], 'wrong': [], 'unjudged': []}))
        return 'done', None
    monkeypatch.setattr(api, '_steps', steps)
    got = a_case(tmp_path, monkeypatch)()
    assert got['valid'] is answered and (answered or 'read' in got['why'])
