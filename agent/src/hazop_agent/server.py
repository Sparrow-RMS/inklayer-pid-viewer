"""HTTP front door for the viewer: upload a PDF, get HAZOP nodes back.

    uv run hazop-agent serve            # http://127.0.0.1:4002

POST /agent/run?fileName=drawing.pdf&maxNodes=9 with the raw PDF as the body; &hazopId=7 also links
the drawing to that Grasim Hazop (grasim/routes.py) before the run, so its result is pushed there.
Interactive API docs: /agent/docs (OpenAPI at /agent/openapi.json). Access
(API keys, allowed browser origins) is set in access.py.
The response is newline-delimited JSON, one event per line, so a run that
takes minutes shows progress as it goes:

    {"type": "queued", "runId": ..., "jobId": ..., "ahead": 1}   a fresh run waits its turn (run_queue.py);
                                                     ahead = the organisation's own runs before it
    {"type": "started", "runId": ...}                its turn came
    {"type": "run", "jobId": ..., "cached": true}    cached = the nodes are already on disk (a replay,
                                                     which skips the queue and starts here)
    {"type": "progress", "message": "[step1] page 0: 6 tiles, ..."}
    {"type": "step", "step": "step1", "status": "computed"}
    {"type": "result", "jobId": ..., "document": <step3 or step3-consolidated>, ...}
    {"type": "error", "message": ...}

While a step is quiet, an empty line is sent every 15 seconds (streaming.py)
so proxies don't close the connection as idle; skip empty lines.

`document` has the same shape as the step3.json / step3-consolidated.json the
viewer's file loader reads. Runs go through the same content-addressed job
directory as the CLI, so uploading a drawing again reuses its cached steps.

A fresh run belongs to the queue, not to the request: closing the response doesn't stop it.

    GET    /agent/runs                     the organisation's queued and running runs
    GET    /agent/runs/{runId}/events      follow one again: its events so far, then the rest
    DELETE /agent/runs/{runId}             take a queued run out (admin); a started run can't be

The HAZOP worksheet routes live in worksheets.py, the study package (supporting
documents and readiness checklist) in study_package.py; both under /agent/hazop/.
The 3D plant view (Claude draws the P&ID as a Three.js page) is in plant3d.py,
under /agent/plant3d. The 3D nodes view (the pipeline's own entities and
pipes in 3D, so nodes map onto it) is in plant_scene.py, under /agent/plant-scene.
The client review (a client's node-marked P&ID checked against their own HAZOP workbook) is in
client_review/api.py, under /agent/client-review.
Bots and MCP servers (bots/routes.py) are under /agent/bots and /agent/mcp-servers; their store and
secret key are per organisation (worksheets.db_path, jobs_root).
The review loop (review/api.py, /agent/jobs/{job}/review) and the extraction harness
(harness_runner.py, /agent/harness) are mounted below; POST /agent/jobs/match says which
saved jobs an opened PDF belongs to.
The push to the client's backend, Grasim (grasim/, /agent/grasim), is off unless GRASIM_BASE_URL is set;
with it set, a Grasim access token also signs its person in (auth.py).

Threads: a drawing's job id is its thread id. A pipeline run and the chat
assistant (chat.py) run under the same thread, so they share one
conversation, and one thread in LangSmith:

    POST /agent/chat {"threadId": <job id>, "message": "..."}   newline-delimited events:
        {"type": "tool", "name": ..., "args": ...}   the assistant is using a tool
        {"type": "nodes", "document": ...}          the node breakdown changed (merge, rename, undo)
        {"type": "message", "text": ...}            the reply
        {"type": "error", "message": ...}
    GET  /agent/chat/{threadId}                     the conversation so far

The run result's document has the reviewer's saved edits applied (pipeline/edits.py).
"""
import asyncio
import json
import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from . import access, grasim, run_queue, storage, tenancy, tracing, usage
from . import chat as chat_agent
from .auth import require, signed_in, writes_need
from .auth import router as auth_router
from .bots.routes import router as bots_router
from .client_review.api import router as client_review_router
from .comments import router as comments_router
from .errors import OTHER, public_error
from .graph.builder import graph
from .grasim import sync as grasim_sync
from .grasim.routes import forget_link, record_link
from .grasim.routes import router as grasim_router
from .harness_runner import router as harness_router
from .library import router as library_router
from .locks import RUN_LOCK
from .pipeline import edits, jobs, llm
from .plant3d import router as plant3d_router
from .operators import router as operators_router
from .plant_scene import router as plant_scene_router
from .review.api import router as review_router
from .streaming import STREAM_HEADERS, with_heartbeat
from .study_package import router as study_package_router
from .worksheets import router as worksheets_router

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    tracing.enable_by_default()
    # Data from before each organisation had its own folder moves into Sparrow (internal)'s (storage.py).
    storage.move_shared_data()
    # Fresh pipeline runs wait their turn in a queue, shared fairly between organisations (run_queue.py).
    run_queue.ensure_worker()
    yield
    await run_queue.stop_worker()


app = FastAPI(
    lifespan=lifespan,
    title='hazop-agent',
    description='P&ID to HAZOP nodes, worksheets, study package, chat and 3D plant views. '
                'Send the app API key as `X-API-Key` when the server has AGENT_API_KEYS set, and sign in (POST /agent/auth/login) for the `Authorization: Bearer` session token.',
    # Under /agent, like every route, so one proxy rule serves the docs too.
    docs_url='/agent/docs',
    openapi_url='/agent/openapi.json',
    redoc_url=None,
)
access.install(app)


@app.exception_handler(jobs.BadId)
async def _bad_id(request, err):
    # An id that can't be one (e.g. one with a slash, which could reach another organisation's folder).
    return JSONResponse({'detail': str(err)}, status_code=404)


# Sign-in, invitations and users (auth.py) check their own roles; the rest need a signed-in user:
# reads for anyone, writes for the roles listed (worksheet edits: members too, and a Hazop's Owner on its drawing). Every check goes
# through auth.signed_in, which sets the user's organisation for the request (tenancy.py).
app.include_router(auth_router)
# The operator console (operators.py): its own sign-in and token, for Sparrow's operators only, never a user's.
app.include_router(operators_router)
app.include_router(worksheets_router, dependencies=[Depends(writes_need('admin', 'member')), Depends(grasim_sync.after_write)])
app.include_router(grasim_router, dependencies=[Depends(writes_need('admin', 'member'))])
app.include_router(comments_router, dependencies=[Depends(writes_need('admin', 'member'))])
# One run at a time (locks.RUN_LOCK): the harness is admin-only. The review's routes name their own roles (mixed).
app.include_router(harness_router, dependencies=[Depends(writes_need('admin'))])
app.include_router(review_router)
app.include_router(study_package_router, dependencies=[Depends(writes_need('admin')), Depends(grasim_sync.after_write)])
for _router in (plant3d_router, plant_scene_router, library_router, bots_router, client_review_router):
    app.include_router(_router, dependencies=[Depends(writes_need('admin'))])


@app.get('/agent/health')
async def health():
    return {'ok': True, 'hasApiKey': llm.has_api_key(), 'provider': llm.provider(), 'model': llm.model_name(),
            'busy': run_queue.running_count() > 0 or RUN_LOCK.locked(), 'grasim': grasim.enabled()}


# The raw PDF is the body; described here because FastAPI can't infer it from Request.
@app.post('/agent/run', openapi_extra={'requestBody': {'required': True, 'content': {'application/pdf': {'schema': {'type': 'string', 'format': 'binary'}}}}})
async def run(request: Request, fileName: str = Query('document.pdf'), maxNodes: int | None = Query(None, ge=1),
              hazopId: int | None = Query(None, ge=1), user=Depends(require('admin'))):
    data = await request.body()
    if not data.startswith(b'%PDF'):
        raise HTTPException(400, 'request body must be a PDF')
    # The job id hashes the file name as well as the bytes, so keep the
    # viewer's name (minus any directory part).
    name = Path(fileName).name or 'document.pdf'
    if not name.lower().endswith('.pdf'):
        name += '.pdf'
    job_id = jobs.job_id_for(name, data)
    new_link = None
    if hazopId and grasim.enabled():
        # Before any model work, so a refused Hazop costs nothing. The run's end pushes (pipeline_events).
        new_link = await asyncio.to_thread(record_link, job_id, hazopId, user)
    if jobs.has_artifact(job_id, run_queue.artifact_for(maxNodes)):
        if new_link is not None:  # there are results already: pushed now, whether or not the browser stays for the replay
            edits.set_view_base(job_id, run_queue.artifact_for(maxNodes))
            grasim_sync.start(job_id)
        # Already run: its saved steps replay in seconds with no model calls, so it skips the queue.
        return StreamingResponse(with_heartbeat(_lines(_replay(data, name, maxNodes))), media_type='application/x-ndjson', headers=STREAM_HEADERS)
    # A fresh run waits its turn in the queue (run_queue.py), holding a slot of the organisation's
    # run limit (runs.py); this response follows it. Closing it doesn't stop the run.
    run_queue.ensure_worker()
    try:
        run_id = await run_queue.enqueue(tenancy.current_tenant_id(), user.get('id'), job_id, name, data, maxNodes)
    except Exception:  # e.g. no runs left: a refused request leaves no link behind
        if new_link:
            forget_link(job_id)
        raise
    return StreamingResponse(with_heartbeat(_lines(run_queue.follow(run_id))), media_type='application/x-ndjson', headers=STREAM_HEADERS)


@app.get('/agent/runs')
async def queued_runs(user=Depends(signed_in)):
    """This organisation's queued and running pipeline runs, oldest first (to follow one again after a reload)."""
    return run_queue.active(user['tenant_id'])


@app.get('/agent/runs/{run_id}/events')
async def run_events(run_id: str, user=Depends(signed_in)):
    """Follows a queued or running run again: what it has said so far, then the rest as it comes."""
    if run_queue.log_for(run_id, user['tenant_id']) is None:
        raise HTTPException(404, 'no such run, or it ended a while ago')
    return StreamingResponse(with_heartbeat(_lines(run_queue.follow(run_id))), media_type='application/x-ndjson', headers=STREAM_HEADERS)


@app.delete('/agent/runs/{run_id}', status_code=204)
async def cancel_run(run_id: str, user=Depends(require('admin'))):
    """Takes a queued run out of the queue (its run-limit slot is given back). A started run can't be cancelled."""
    if not await run_queue.cancel(run_id, user['tenant_id']):
        raise HTTPException(404, 'no queued run with this id; a run that has started runs to its end')


@app.post('/agent/jobs/match', dependencies=[Depends(signed_in)])
async def match_jobs(request: Request, fileName: str = Query('document.pdf')):
    """Which saved jobs an opened PDF belongs to (see jobs.match_pdf). Body: the raw PDF."""
    data = await request.body()
    if not data.startswith(b'%PDF'):
        raise HTTPException(400, 'request body must be a PDF')
    return await asyncio.to_thread(jobs.match_pdf, Path(fileName).name or 'document.pdf', data)


def _line(event):
    return json.dumps(event) + '\n'


async def _lines(events):
    async for event in events:
        yield _line(event)


async def _replay(data, name, max_nodes):
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / name
        pdf_path.write_bytes(data)
        usage.begin('pipeline', jobs.job_id_for(name, data))  # the stream runs in its own task (streaming.with_heartbeat)
        async for event in pipeline_events(pdf_path, max_nodes):
            yield event


async def pipeline_events(pdf_path, max_nodes):
    """Runs the graph on a PDF and yields the run's events (see the top of this file), for
    the current organisation. Used by the queue (a fresh run) and by a replay."""
    # Imported here so the CLI module can import this one for `serve`.
    from .cli import describe_progress

    payload = {'pdf_path': str(pdf_path)}
    if max_nodes:
        payload['max_nodes'] = max_nodes
    # The drawing's thread: the same id the viewer and the chat use.
    pdf_path = Path(pdf_path)
    thread_id = jobs.job_id_for(pdf_path.name, pdf_path.read_bytes())
    config = chat_agent.thread_config(thread_id, 'hazop-pipeline')
    # Lets the viewer tell a fresh run (minutes of model calls) from a replay of
    # this drawing's saved nodes before any step reports.
    yield {'type': 'run', 'jobId': thread_id, 'cached': jobs.has_artifact(thread_id, run_queue.artifact_for(max_nodes))}

    final = {}
    failed_steps, last_error = set(), None
    try:
        async for mode, chunk in graph.astream(payload, config=config, stream_mode=['custom', 'updates', 'values']):
            if mode == 'custom':
                if chunk.get('phase', '').endswith('failed'):  # one line per step, not one per tile
                    last_error = chunk.get('error') or last_error
                    if chunk.get('step') in failed_steps:
                        continue
                    failed_steps.add(chunk.get('step'))
                message = describe_progress(chunk)
                if message:
                    yield {'type': 'progress', 'message': message}
            elif mode == 'updates':
                for update in chunk.values():
                    for step, status in ((update or {}).get('step_status') or {}).items():
                        yield {'type': 'step', 'step': step, 'status': status}
            else:
                final = chunk
    except Exception as err:  # noqa: BLE001 — reported to the viewer instead of a dropped stream
        yield {'type': 'error', 'message': public_error(err, 'pipeline run')}
        return

    if final.get('failure'):
        # What failed went to the log (public_error, above, for the model calls); the customer gets the cause if a model call had one.
        log.warning('pipeline run stopped: %s', final['failure'])
        yield {'type': 'error', 'message': last_error or OTHER}
        return
    document = final.get('consolidated') if max_nodes else None
    base = 'step3-consolidated' if document is not None else 'step3'
    job_id = final.get('job_id')
    issues = list(final.get('issues', []))
    document = document or final.get('step3')
    if job_id:
        # The reviewer's merges and renames, kept across runs.
        edits.set_view_base(job_id, base)
        document, stale = edits.apply_saved_edits(job_id, base, jobs.read_effective(job_id, base))
        issues += [{'step': 'edits', 'problem': f"your {e['type']} of {', '.join(e['labels'])} no longer fits the nodes and was not applied"}
                   for e in stale]
        await asyncio.to_thread(grasim_sync.start, job_id)
    yield {
        'type': 'result',
        'jobId': job_id,
        'threadId': job_id,
        'fileName': final.get('file_name'),
        'consolidated': base == 'step3-consolidated',
        'document': document,
        # Step 7 validation of the rules-based breakdown, per page (the reduced
        # option is built from these nodes, so its report is this one).
        'validation': [{'pageIndex': p['pageIndex'], **p['validation']} for p in (final.get('step3') or {}).get('pages', [])],
        'summaries': final.get('summaries', {}),
        'issues': issues,
    }


@app.post('/agent/chat', dependencies=[Depends(require('admin'))])
async def chat(body: dict):
    thread_id = (body or {}).get('threadId')
    message = ((body or {}).get('message') or '').strip()
    if not thread_id or not message:
        raise HTTPException(422, 'threadId and message are required')
    if len(message) > 20000:
        raise HTTPException(422, 'message is too long (20000 characters at most)')
    display = body.get('display')
    display = display.strip()[:300] or None if isinstance(display, str) else None

    async def stream():
        try:
            async for event in chat_agent.chat(thread_id, message, display):
                yield _line(event)
        except Exception as err:  # noqa: BLE001 — reported to the viewer instead of a dropped stream
            yield _line({'type': 'error', 'message': public_error(err, 'chat')})

    return StreamingResponse(with_heartbeat(stream()), media_type='application/x-ndjson', headers=STREAM_HEADERS)


@app.get('/agent/chat/{thread_id}', dependencies=[Depends(signed_in)])
async def chat_history(thread_id: str):
    return {'threadId': thread_id, 'messages': await chat_agent.history(thread_id)}
