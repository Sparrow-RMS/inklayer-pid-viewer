"""The review's HTTP routes for the viewer. Every write runs under the job's lock, so a rebuild
(effective.refresh) never races a decision.

Roles, per route: reads and the cost estimate/preview = any signed-in user; answering, reusing, comments,
Accept/Reject/Undo and manual changes = admin or member (or the drawing's Grasim Owner, auth.may_edit); Send (the paid pass) = admin. The acting user
is the session's user; a `user` in a request body is ignored."""
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ..auth import require, signed_in
from ..locks import job_lock
from ..pipeline import edits, jobs, llm
from ..pipeline.pdf import load_pdf, render_region
from ..streaming import STREAM_HEADERS, with_heartbeat
from . import effective, fixup, store
from .changes import READ_ONLY_TYPES, apply_change, check_change, touched
from .ids import IdMap
from .questions import open_questions


def _known(job: str):
    if not jobs.is_job_id(job) or not jobs.job_dir(job).is_dir():
        raise HTTPException(404, f'no job {job}')


router = APIRouter(prefix='/agent/jobs', dependencies=[Depends(signed_in), Depends(_known)])
MEMBER = Depends(require('admin', 'member'))
ADMIN = Depends(require('admin'))
_TASKS: dict[tuple, asyncio.Task] = {}  # running passes; a dropped client must not cancel them


class AnswerScope(BaseModel):
    source: str
    mode: str
    targetIds: list[str]


class AnswerBody(BaseModel):
    answer: str
    dontKnow: bool = False
    answerScope: AnswerScope | None = None


class ReuseBody(BaseModel):
    fromQuestionId: str
    version: str


class CommentBody(BaseModel):
    text: str
    entityIds: list[str] = []
    area: dict | None = None


class SendBody(BaseModel):
    batchId: str


class PreviewBody(BaseModel):
    changeIds: list[str] = Field(min_length=1)


class ManualBody(BaseModel):
    itemId: str
    change: dict


def _who(user):
    return {'id': user['id'], 'name': user['name']}


def _item_or_404(state, item_id):
    if item_id not in state['items']:
        raise HTTPException(404, f'no review item {item_id}')
    return state['items'][item_id]


async def _seed_questions(job):
    questions = await asyncio.to_thread(open_questions, job)
    store.seed_items(job, [q for q in questions if q['purpose'] != 'record'])
    return questions


@router.get('/{job}/entities')
async def entities(job: str):
    return [{**{k: e.get(k) for k in ('id', 'agentId', 'tag', 'category', 'type', 'bbox', 'routes')},
             'pageIndex': p.get('pageIndex', 0)}
            for p in jobs.read_effective(job, 'step1')['pages'] for e in p['entities']]


@router.get('/{job}/review')
async def review(job: str):
    lock = job_lock(job)
    if not lock.locked():  # shortcut: while a pass runs, skip seeding (items were seeded before a send could start)
        async with lock:
            questions = await _seed_questions(job)
    else:
        questions = await asyncio.to_thread(open_questions, job)
    state = store.load(job)
    items = [store.public_item(item, state) for item in state['items'].values()]
    answered = sum(1 for i in items if store.has_content(i))
    return {'questions': questions, 'items': items, 'batches': list(state['batches'].values()),
            'cards': list(state['cards'].values()), 'log': state['log'],
            'effectiveNodes': await asyncio.to_thread(edits.current_document, job),
            'nodeIds': {n['id']: (n.get('hazop') or {}).get('localId') for p in jobs.read_effective(job, 'step3').get('pages', []) for n in p.get('nodes', [])},
            'openCount': sum(1 for i in items if i['status'] != 'resolved'), 'answeredCount': answered,
            'recordedCount': sum(1 for q in questions if q['purpose'] == 'record')}


@router.put('/{job}/review/items/{item}')
async def put_answer(job: str, item: str, body: AnswerBody, user=MEMBER):
    async with job_lock(job):
        if body.answerScope is not None:
            await _seed_questions(job)
        if _item_or_404(store.load(job), item)['status'] == 'locked':
            raise HTTPException(409, f'item {item} is locked')
        try:
            updated = store.set_answer(job, item, body.answer, _who(user), dont_know=body.dontKnow,
                                       answer_scope=body.answerScope.model_dump() if body.answerScope is not None else None)
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        return store.public_item(updated)


@router.post('/{job}/review/items/{item}/reuse')
async def confirm_reuse(job: str, item: str, body: ReuseBody, user=MEMBER):
    async with job_lock(job):
        await _seed_questions(job)
        _item_or_404(store.load(job), item)
        try:
            updated = store.confirm_reuse(job, item, body.fromQuestionId, body.version, _who(user))
        except ValueError as err:
            raise HTTPException(409, str(err)) from err
        return store.public_item(updated)


@router.post('/{job}/review/items')
async def add_comment(job: str, body: CommentBody, user=MEMBER):
    async with job_lock(job):
        return store.add_comment(job, body.text, body.entityIds, body.area, _who(user))


def _has_scoped_answers(state):
    return any(i.get('reusedFrom') or i.get('answerScope') for i in state['items'].values())


async def _state_for_send(job):
    state = store.load(job)
    lock = job_lock(job)
    if _has_scoped_answers(state) and not lock.locked():
        async with lock:
            await _seed_questions(job)
            return store.load(job)
    return state


def _openai_only():
    if llm.provider() != 'openai':  # the review prompt, model and prices are OpenAI's (plan decision 7)
        raise HTTPException(409, 'The review loop runs on the OpenAI provider for now.')


@router.post('/{job}/review/estimate')
async def estimate(job: str):
    _openai_only()
    items = store.sendable(await _state_for_send(job))
    est = await asyncio.to_thread(fixup.estimate, job, items) if items else {'tokens': 0, 'usd': 0.0}
    return {**est, 'items': [i['id'] for i in items]}


async def _pass(job, batch_id, user):
    async with job_lock(job):
        if _has_scoped_answers(store.load(job)):
            await _seed_questions(job)
        return await fixup.run_pass(job, batch_id, user)


def _line(event):
    return json.dumps(event) + '\n'


@router.post('/{job}/review/send')
async def send(job: str, body: SendBody, user=ADMIN):
    _openai_only()
    state = await _state_for_send(job)
    saved = state['batches'].get(body.batchId)
    ids = saved['itemIds'] if saved else [i['id'] for i in store.sendable(state)]
    if not ids:
        raise HTTPException(409, 'nothing to send')
    key = (job, body.batchId)
    task = _TASKS.get(key)
    if not task or task.done():
        task = _TASKS[key] = asyncio.create_task(_pass(job, body.batchId, _who(user)))
        # Retrieve the exception so an abandoned (disconnected) send doesn't log "never retrieved".
        task.add_done_callback(lambda t: (_TASKS.pop(key, None) if _TASKS.get(key) is t else None, t.cancelled() or t.exception()))

    async def stream():
        yield _line({'type': 'started', 'batchId': body.batchId, 'items': ids})
        try:
            batch = await asyncio.shield(task)
        except Exception as err:  # noqa: BLE001  # reason: reported to the viewer as an error event
            yield _line({'type': 'error', 'message': str(err) or type(err).__name__})
            return
        cards = [c for c in store.load(job)['cards'].values() if c['batchId'] == body.batchId]
        yield _line({'type': 'done', 'batch': batch, 'cards': cards})

    return StreamingResponse(with_heartbeat(stream()), media_type='application/x-ndjson', headers=STREAM_HEADERS)


def _decide(job, change_id, action, user):
    state = store.load(job)
    card = state['cards'].get(change_id)
    if card is None:
        raise HTTPException(404, f'no card {change_id}')
    if card['change'].get('type') == 'no_change':
        raise HTTPException(409, 'No change needed is a recorded outcome')
    if action == 'accept':
        if card['status'] == 'accepted':
            return {'cards': [card], 'effectiveNodes': edits.current_document(job), 'stale': []}
        if card['itemId'] not in state['items']:
            raise HTTPException(409, 'unknown item')
        if card['status'] != 'accepted' and not store.card_scope_is_current(state, card):
            raise HTTPException(409, 'The scoped answer changed. Send a current answer before accepting a proposal.')
        if card['change'].get('type') == 'unresolved':
            raise HTTPException(409, 'nothing to apply')
        outputs, _ = effective._walk(job, state, upto=change_id)
        proposal = effective._card_change(job, outputs, card)
        if proposal is None:
            raise HTTPException(409, 'change no longer applies: its persistent node target is unresolved')
        checked = check_change(proposal, outputs)
        if checked['type'] == 'unresolved':
            raise HTTPException(409, f"change no longer applies: {checked['value']['reason']}")
    try:
        if action == 'undo':
            affected = store.undo(job, change_id, user)
        else:
            store.decide(job, change_id, action, user)
            affected = [change_id]
            if action == 'accept':
                effective.record_fingerprint(job, change_id)
    except ValueError as err:
        raise HTTPException(409, str(err)) from err
    try:
        stale = effective.refresh(job)['stale']
    except ValueError as err:  # refresh raises before writing artifacts, so restoring the state undoes the decision
        store.save(job, state)
        raise HTTPException(409, f'rebuild failed: {err}; nothing was changed') from err
    cards = store.load(job)['cards']
    return {'cards': [cards[c] for c in affected], 'effectiveNodes': edits.current_document(job), 'stale': stale}


def _route(action):
    async def handler(job: str, change: str, user=MEMBER):
        async with job_lock(job):
            if action == 'accept' and _has_scoped_answers(store.load(job)):
                await _seed_questions(job)
            return await asyncio.to_thread(_decide, job, change, action, _who(user))
    router.post(f'/{{job}}/review/cards/{{change}}/{action}')(handler)


for _action in ('accept', 'reject', 'undo'):
    _route(_action)


def _manual(job, body):
    _item_or_404(store.load(job), body.itemId)
    outputs = effective.effective_outputs(job)
    change = check_change({**body.change, 'itemId': body.itemId}, outputs)
    if change['type'] == 'no_change':
        raise HTTPException(422, 'No change needed is a recorded outcome')
    if change['type'] == 'unresolved':
        raise HTTPException(422, change['value'].get('reason', 'invalid change'))
    m = IdMap.from_step1(jobs.read_effective(job, 'step1'), jobs.read_effective(job, 'step3'))
    return store.add_card(job, fixup.make_card(job, change, m, outputs=outputs))


def _node_route_changes(job, change, node_ids, before_outputs, after_outputs):
    def routes(document):
        return {(page['pageIndex'], route['entityId'], tuple((p['x'], p['y']) for p in route['points'])):
                {'id': route['entityId'], 'pageIndex': page['pageIndex'], 'nodeId': node['hazop']['localId'],
                 'points': route['points'], 'flow': route.get('flow', True)}
                for page in document['pages'] for node in page['nodes'] if node.get('hazop')
                and node['hazop']['localId'] in node_ids for route in node.get('routes', [])}

    before = routes(effective._rebuild(job, before_outputs, 'preview-card-before')['step3'])
    after = routes(effective._rebuild(job, after_outputs, 'preview-card-after')['step3'])
    changes = [(previous, after[key]) for key, previous in before.items() if key in after
               and previous['nodeId'] != after[key]['nodeId']]
    return {'before': [old for old, _ in changes], 'after': [new for _, new in changes]}


@router.get('/{job}/review/cards/{change}/preview')
async def card_preview(job: str, change: str):
    async with job_lock(job):
        state = store.load(job)
        card = state['cards'].get(change)
        if card is None:
            raise HTTPException(404, f'no card {change}')
        if card['status'] == 'accepted':
            before, _ = effective._walk(job, state, upto=change)
        else:
            before = effective.effective_outputs(job)
        proposal = effective._card_change(job, before, card)
        if proposal is None:
            raise HTTPException(409, 'preview no longer applies: its persistent node target is unresolved')
        if proposal.get('type') == 'no_change':
            raise HTTPException(409, 'No change needed has no edit to preview')
        try:
            checked = check_change(proposal, before)
            if checked['type'] == 'unresolved' and proposal['type'] != 'unresolved':
                raise HTTPException(409, f"change no longer applies: {checked['value']['reason']}")
            after = apply_change(before, checked)
        except (KeyError, ValueError, StopIteration) as err:
            raise HTTPException(409, f'preview no longer applies: {err}') from err
        ids = touched(proposal)
        node_routes = None
        if proposal['type'] == 'move_to_node':
            moved = set(checked['target']['entities'])
            ids.update(n['localId'] for n in before['nodes']['nodes'] if moved.intersection(n['entityIds']))
            if jobs.has_artifact(job, 'step3'):
                try:
                    node_routes = await asyncio.to_thread(_node_route_changes, job, checked, ids, before, after)
                except ValueError as err:
                    raise HTTPException(409, f'Node route preview failed: {err}') from err
        def rows(outputs):
            return {
                'entities': [e for e in outputs['entities']['entities'] if e['id'] in ids],
                'nodes': [n for n in outputs['nodes']['nodes'] if n['localId'] in ids],
                'interlocks': [r for r in outputs['interlocks']['interlocks'] if r.get('ref') in ids],
            }
        result = {'before': rows(before), 'after': rows(after)}
        if node_routes is not None:
            result['nodeRoutes'] = node_routes
        return result


def _preview_selection(job, ids):
    ids = list(dict.fromkeys(ids))  # a repeated id would apply the same change twice
    cards = store.load(job)['cards']
    if missing := [i for i in ids if i not in cards]:
        raise HTTPException(404, f'no card {missing[0]}')
    if bad := [i for i in ids if cards[i]['status'] != 'pending' or cards[i]['change'].get('type') in READ_ONLY_TYPES]:
        raise HTTPException(409, f'card {bad[0]} is not a pending change')
    try:
        return {'findings': effective.preview(job, [cards[i] for i in ids])[1]}
    except Exception as err:  # noqa: BLE001  # reason: a selection that no longer applies or rebuilds is reported, not a 500
        raise HTTPException(409, f'preview failed: {err}') from err


@router.post('/{job}/review/preview')
async def preview_selection(job: str, body: PreviewBody):
    async with job_lock(job):
        if _has_scoped_answers(store.load(job)):
            await _seed_questions(job)
        return await asyncio.to_thread(_preview_selection, job, body.changeIds)


@router.post('/{job}/review/manual')
async def manual(job: str, body: ManualBody, user=MEMBER):
    async with job_lock(job):
        return await asyncio.to_thread(_manual, job, body)


@router.get('/{job}/crop')
async def crop(job: str, x: float = Query(ge=0, le=1), y: float = Query(ge=0, le=1),
               w: float = Query(gt=0, le=1), h: float = Query(gt=0, le=1)):
    def render():
        page = load_pdf(jobs.source_path(job))[0]
        return render_region(page, {'x': x, 'y': y, 'width': w, 'height': h}, 1200)['png']
    return Response(await asyncio.to_thread(render), media_type='image/png')
