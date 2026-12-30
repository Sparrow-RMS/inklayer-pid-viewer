"""Client review over HTTP: a client's node-marked P&ID, and their HAZOP workbook if there is one.

    POST   /agent/client-review?fileName=marked.pdf         raw PDF body -> 201, the new review
    PUT    /agent/client-review/{id}/worksheet?fileName=    raw .xlsx body
    POST   /agent/client-review/{id}/run?mode=compare       202; mode=drawing only lists what the drawing shows.
                                                            &judge=false leaves the model out (code checks only)
    GET    /agent/client-review                             the organisation's reviews, newest first
    GET    /agent/client-review/{id}                        status, steps so far, then findings or the extraction;
                                                            setAside: findings the judge set aside, each with its reason
    GET    /agent/client-review/{id}/files/{name}           report.html, extraction.xlsx or marked.pdf
    DELETE /agent/client-review/{id}

A compare without a workbook is refused rather than turned into a drawing-only run: a forgotten upload must not look
like a clean result.

A review lives in <organisation's folder>/.client-reviews/<id>/ and is not a drawing of the library: the marked PDF is
the client's evidence, not a study of ours. The client's files are read by a child process (this package's own command
line) with a time limit and without the server's keys, so a hostile or broken file can't stop the server or reach them.
Only the model calls and the sandbox run here, where usage and tracing know the organisation.

With E2B_API_KEY set, the pages of a drawing that is only a picture are read by RapidOCR in a cloud sandbox
(sandbox.py): the child writes them out and stops, the server moves them there and back, and the child runs again.
"""
import asyncio
import json
import logging
import os
import re
import shutil
import sys
import time
import uuid
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from .. import tenancy, usage
from ..errors import OTHER, public_error
from ..pipeline import jobs, llm
from . import ask, sandbox

log = logging.getLogger(__name__)
router = APIRouter(prefix='/agent/client-review')

FOLDER = '.client-reviews'   # starts with a dot, so it is never listed as a drawing
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_XLSX_BYTES = 20 * 1024 * 1024
MAX_XLSX_UNPACKED = 300 * 1024 * 1024
FILES = {'report.html': 'text/html', 'marked.pdf': 'application/pdf', 'extraction.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
_PDF_BODY = {'requestBody': {'required': True, 'content': {'application/pdf': {'schema': {'type': 'string', 'format': 'binary'}}}}}
_XLSX_BODY = {'requestBody': {'required': True, 'content': {FILES['extraction.xlsx']: {'schema': {'type': 'string', 'format': 'binary'}}}}}
_CHILD_ENV = ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR', 'TEMP', 'TMP', 'SYSTEMROOT', 'PYTHONPATH', 'TESSDATA_PREFIX')

_running: dict[tuple[str, str], asyncio.Task] = {}
_slots: asyncio.Semaphore | None = None
_slots_loop = None


class Stopped(Exception):
    """The pipeline refused to give a result, and said why in words meant for the user."""


def _slot():
    """CLIENT_REVIEW_CONCURRENCY (default 1) reviews read files at once. Made per event loop, as asyncio requires."""
    global _slots, _slots_loop
    loop = asyncio.get_running_loop()
    if _slots is None or _slots_loop is not loop:
        _slots, _slots_loop = asyncio.Semaphore(max(1, int(os.environ.get('CLIENT_REVIEW_CONCURRENCY') or 1))), loop
    return _slots


def _root():
    return jobs.jobs_root() / FOLDER


def _dir(review_id):
    if not re.fullmatch(r'[0-9a-f]{32}', review_id) or not (d := _root() / review_id).is_dir():
        raise HTTPException(404, 'no such review')
    return d


def _retry(action, *errors):
    """Windows refuses a file that another process is swapping, or one still being read; it is free again in a moment."""
    for _ in range(50):
        try:
            return action()
        except errors:
            time.sleep(.02)
    return action()


def _read(path, default=None):
    def once():
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return default
    return _retry(once, PermissionError)


def _update(d, **changes):
    review = {**_read(d / 'review.json', {}), **changes, 'updatedAt': jobs.now_iso()}
    jobs.write_json_atomic(d / 'review.json', review)
    return review


def _key(review_id):
    return tenancy.current_tenant_id(), review_id


def _review(d):
    review = _read(d / 'review.json', {})
    if review.get('status') == 'running' and _key(d.name) not in _running:
        review.update(status='failed', reason='The server restarted during this run. Please run it again.')
    return review


def _not_running(review_id):
    if _key(review_id) in _running:
        raise HTTPException(409, 'this review is running')


def _name(value, extension):
    name = re.sub(r'[\x00-\x1f]', '', Path(value.replace('\\', '/')).name)[:150] or 'document'
    return name if name.lower().endswith(extension) else name + extension


@router.post('', status_code=201, openapi_extra=_PDF_BODY)
async def create(request: Request, fileName: str = Query('marked.pdf')):
    data = await request.body()
    if not data.startswith(b'%PDF'):
        raise HTTPException(400, 'request body must be a PDF')
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, f'the PDF is larger than {MAX_PDF_BYTES // 1024 ** 2} MB')
    name = _name(fileName, '.pdf')
    d = _root() / uuid.uuid4().hex
    d.mkdir(parents=True)
    (d / 'marked.pdf').write_bytes(data)
    return _update(d, id=d.name, drawing=name, jobId=jobs.job_id_for(name, data), worksheet=None, status='uploaded', createdAt=jobs.now_iso())


@router.put('/{review_id}/worksheet', openapi_extra=_XLSX_BODY)
async def add_worksheet(review_id: str, request: Request, fileName: str = Query('worksheet.xlsx')):
    d = _dir(review_id)
    data = await request.body()
    if len(data) > MAX_XLSX_BYTES:
        raise HTTPException(413, f'the workbook is larger than {MAX_XLSX_BYTES // 1024 ** 2} MB')
    _not_running(review_id)
    upload = d / 'upload.xlsx'
    part = d / f'.{uuid.uuid4().hex}.part'
    part.write_bytes(data)
    try:
        with zipfile.ZipFile(part) as z:
            if 'xl/workbook.xml' not in z.namelist():
                raise zipfile.BadZipFile
            if sum(i.file_size for i in z.infolist()) > MAX_XLSX_UNPACKED:
                raise HTTPException(413, 'the workbook is too large once unpacked')
        part.replace(upload)
    except zipfile.BadZipFile:
        raise HTTPException(400, 'request body must be an .xlsx workbook') from None
    finally:
        part.unlink(missing_ok=True)
    return _update(d, worksheet=_name(fileName, '.xlsx'), status='uploaded', reason=None)


@router.post('/{review_id}/run', status_code=202)
async def start(review_id: str, mode: Literal['compare', 'drawing'] = Query('compare'), judge: bool = Query(True)):
    d = _dir(review_id)
    _not_running(review_id)
    if mode == 'compare' and not (d / 'upload.xlsx').exists():
        raise HTTPException(409, 'this review has no workbook. Add one, or use mode=drawing to only list what the drawing shows')
    review = _update(d, status='running', mode=mode, reason=None, judged=None)
    # The task copies this request's context, so it carries the organisation (tenancy.py).
    _running[_key(review_id)] = asyncio.create_task(_run(_key(review_id), d, review, judge))
    return review


@router.get('')
def list_reviews():
    root = _root()
    found = [_review(d) for d in root.iterdir() if (d / 'review.json').exists()] if root.is_dir() else []
    return sorted(found, key=lambda r: r['createdAt'], reverse=True)


@router.get('/{review_id}')
def get_review(review_id: str):
    d = _dir(review_id)
    review, run_log = _review(d), _read(d / 'run/log.json', {})
    out = {**review, 'steps': run_log.get('steps', []) if review['status'] != 'uploaded' else [], 'issues': []}
    if review['status'] == 'done':
        out |= {'issues': run_log.get('issues', []), 'coverage': _read(d / 'run/coverage.json'), 'findings': _read(d / 'run/findings.json') if review['mode'] == 'compare' else _read(d / 'run/code_findings.json'),
                'extraction': _read(d / 'run/extraction.json'), 'setAside': _read(d / 'run/set_aside.json', [])}
        out['files'] = [f'/agent/client-review/{review_id}/files/{n}' for n in FILES if _file(d, n).exists()]
    return out


def _file(d, name):
    return d / name if name == 'marked.pdf' else d / 'run' / name


@router.get('/{review_id}/files/{name}')
def get_file(review_id: str, name: str):
    d = _dir(review_id)
    if name not in FILES or not _file(d, name).exists() or name != 'marked.pdf' and _review(d)['status'] != 'done':
        raise HTTPException(404, 'no such file')
    headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
    if name == 'report.html':   # it quotes the client's files, so it gets no scripts, no network and not the app's origin
        headers['Content-Security-Policy'] = "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'"
    return FileResponse(_file(d, name), media_type=FILES[name], headers=headers)


@router.delete('/{review_id}', status_code=204)
def delete_review(review_id: str):
    d = _dir(review_id)
    _not_running(review_id)
    shutil.rmtree(d)


async def _pipeline(*args, cwd):
    """One command of the pipeline in its own process. Raises Stopped with the pipeline's own reason when it refuses."""
    env = {k: os.environ[k] for k in _CHILD_ENV if k in os.environ}
    p = await asyncio.create_subprocess_exec(sys.executable, '-m', 'hazop_agent.client_review', *map(str, args), cwd=cwd, env=env,
                                             stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(p.communicate(), float(os.environ.get('CLIENT_REVIEW_TIMEOUT') or 600))
    except TimeoutError:
        raise Stopped('Reading these files took too long. Try a PDF with real text, not a scan.') from None
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()
    if p.returncode:
        lines = err.decode('utf-8', 'replace').strip().splitlines()
        if lines and lines[-1].startswith('STOPPED: '):
            raise Stopped(lines[-1].removeprefix('STOPPED: '))
        raise RuntimeError(f'client review {args[0]} exited {p.returncode}: ' + ' | '.join(lines[-5:]))


async def _prepare(folder, judge, *args, cwd):
    """The code steps. A picture is read in the sandbox and by the model, and the steps run again with what each read."""
    if os.environ.get('E2B_API_KEY'):
        args = (*args, '--sandbox')

    async def steps():
        async with _slot():
            await _pipeline('prepare', *args, cwd=cwd)

    async def go():
        await steps()
        if (folder / 'ocr/pages.json').exists() and not (folder / 'ocr/reply.json').exists():
            await sandbox.read(folder)   # not holding a slot: nothing runs here meanwhile
            await steps()
    stopped = None
    try:
        await go()
    except Stopped as err:   # perhaps only because the node label could not be read
        stopped = err
    if judge and llm.has_api_key() and (folder / 'read/TASK.md').exists():
        try:
            jobs.write_json_atomic(folder / 'read/reply.json', await ask.read(folder))
        except Exception as err:  # noqa: BLE001 — the text reader's words are still there, and the report says how poor they are
            public_error(err, 'client review reading')
        else:
            try:
                return await go()
            except Stopped as err:
                if stopped:
                    raise
                log.warning('the model\'s reading stopped the run, so the first result is kept: %s', err)
                (folder / 'read/reply.json').unlink()
                return await go()
    if stopped:
        raise stopped


async def _judge(folder):
    """The two model calls. The report is still made without them, and says that nothing was judged."""
    if not llm.has_api_key():
        return 'skipped', 'No model key is set on this server.'
    try:
        jobs.write_json_atomic(folder / 'judge/reply.json', await ask.judge(folder))
        async with _slot():
            await _pipeline('verify', '--run', folder, cwd=folder)
        jobs.write_json_atomic(folder / 'look/reply.json', await ask.look(folder))
        return 'done', None
    except Exception as err:  # noqa: BLE001 — the code findings stand on their own
        (folder / 'judged.json').unlink(missing_ok=True)   # findings nobody took a second look at are not shown
        return 'failed', public_error(err, 'client review judgement')


async def _steps(folder, pdf, xlsx, judge, title, cwd, key=None):
    """One review in a fresh `folder` -> (judged, reason). measure.py runs this too, so what it measures is what the server does."""
    def fresh():
        shutil.rmtree(folder, ignore_errors=True)   # nothing of an earlier run may show in this one's result
        folder.mkdir()
    _retry(fresh, FileExistsError, PermissionError)
    title = ('--title=' + title,)
    await _prepare(folder, judge, pdf, *([xlsx] if xlsx else []), '--run', folder, *title, cwd=cwd)
    if not xlsx:
        return 'not needed', None
    state, why = await _judge(folder) if judge else ('skipped', 'The run was started without the judging step.')
    async with _slot():
        await _pipeline('report', '--run', folder, *title, *(['--key', key] if key else []), cwd=cwd)
    return state, why


async def _run(key, d, review, judge):
    d = d.resolve()   # the pipeline runs in another working directory
    folder = d / 'run'
    usage.begin('client-review', review['jobId'])
    try:
        state, why = await _steps(folder, d / 'marked.pdf', d / 'upload.xlsx' if review['mode'] == 'compare' else None, judge, review['drawing'], d)
        _update(d, status='done', judged=state, judgedReason=why)
    except Stopped as err:
        _update(d, status='failed', reason=str(err))
    except Exception:  # noqa: BLE001 — a crash is logged; the client reads a fixed sentence
        log.exception('client review %s failed (organisation %s)', key[1], key[0])
        _update(d, status='failed', reason=OTHER)
    except asyncio.CancelledError:
        _update(d, status='failed', reason='The run was interrupted. Please run it again.')
        raise
    finally:
        _running.pop(key, None)
