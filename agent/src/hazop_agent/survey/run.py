"""The survey: understand a P&ID the way an engineer does, then mark its HAZOP nodes.

    describe    -> survey/description.md   what the drawing represents (the agent zooms as it needs)
    operations  -> survey/operations.json  the operations it manages, and which are nodes
    nodes       -> survey/nodes.json       the node map: same shape as step3.json, so the viewer's
                                           "Load pipeline nodes" opens it; each node is drawn as
                                           the rectangles the agent marked
                   survey/nodes-preview.png the nodes drawn on each page

This runs beside the pipeline and changes nothing of it: it reads the job's
source PDF and writes only under <job results dir>/survey/. A finished stage
is reused on the next run unless forced (force_from).
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from langsmith import traceable

from ..pipeline import jobs
from . import agent, prompts
from .views import Drawing, clamp_region, image_block, inside

STAGES = ('describe', 'operations', 'nodes')
PATTERNS = ['receive-hold', 'hold-distribute', 'receive-process-distribute', 'transfer', 'utility', 'containment', 'pass-through']
VERDICTS = ['own-node', 'part-of-another', 'out-of-scope']

REGION = {
    'type': 'object',
    'properties': {
        'x': {'type': 'number', 'description': 'left edge, page fraction'},
        'y': {'type': 'number', 'description': 'top edge, page fraction'},
        'width': {'type': 'number'},
        'height': {'type': 'number'},
    },
    'required': ['x', 'y', 'width', 'height'],
}

OPERATIONS_SCHEMA = {
    'type': 'object',
    'properties': {
        'summary': {'type': 'string', 'description': 'How the sheet reads as operations (Step 0 patterns), in a few sentences.'},
        'operations': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'id': {'type': 'string', 'description': 'O1, O2, ...'},
                    'name': {'type': 'string'},
                    'page': {'type': 'integer'},
                    'pattern': {'type': 'string', 'enum': PATTERNS},
                    'designIntent': {'type': 'string', 'description': 'To <verb> <material> from <X> to <Y> at <conditions>'},
                    'equipment': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Tags or names as written on the drawing'},
                    'inlets': {'type': 'array', 'items': {'type': 'string'}},
                    'outlets': {'type': 'array', 'items': {'type': 'string'}},
                    'controlsAndSafeguards': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Loops, interlocks, relief devices, alarms shown'},
                    'verdict': {'type': 'string', 'enum': VERDICTS},
                    'partOf': {'type': ['string', 'null'], 'description': 'The operation id it belongs to, for part-of-another'},
                    'reason': {'type': 'string', 'description': 'Which rules decide the verdict, and why'},
                },
                'required': ['id', 'name', 'page', 'pattern', 'designIntent', 'equipment', 'inlets', 'outlets',
                             'controlsAndSafeguards', 'verdict', 'partOf', 'reason'],
            },
        },
    },
    'required': ['summary', 'operations'],
}

NODES_SCHEMA = {
    'type': 'object',
    'properties': {
        'nodes': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'id': {'type': 'string', 'description': 'N1, N2, ...'},
                    'page': {'type': 'integer'},
                    'name': {'type': 'string', 'description': 'Short and functional'},
                    'designIntent': {'type': 'string'},
                    'operationIds': {'type': 'array', 'items': {'type': 'string'}},
                    'equipmentTags': {'type': 'array', 'items': {'type': 'string'}},
                    'boundaryFrom': {'type': 'string'},
                    'boundaryTo': {'type': 'string'},
                    'regions': {'type': 'array', 'items': REGION, 'minItems': 1, 'maxItems': 4},
                    'typicalOf': {'type': ['string', 'null']},
                    'justification': {'type': 'string', 'description': 'Which rules made this node and set its boundaries'},
                },
                'required': ['id', 'page', 'name', 'designIntent', 'operationIds', 'equipmentTags', 'boundaryFrom',
                             'boundaryTo', 'regions', 'typicalOf', 'justification'],
            },
        },
        'outOfScope': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {'items': {'type': 'array', 'items': {'type': 'string'}}, 'reason': {'type': 'string'}},
                'required': ['items', 'reason'],
            },
        },
    },
    'required': ['nodes', 'outOfScope'],
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def survey_dir(job_id):
    return jobs.results_dir(job_id) / 'survey'


def resolve_job(target):
    """A job id, or a PDF path (stashed into its content-addressed job like the pipeline does)."""
    path = Path(target)
    if path.suffix.lower() == '.pdf' and path.exists():
        data = path.read_bytes()
        job_id = jobs.job_id_for(path.name, data)
        jobs.stash_source(job_id, data)
        return job_id, path.name
    if jobs.source_path(target).exists():
        return target, jobs.read_manifest(target).get('fileName') or 'source.pdf'
    raise FileNotFoundError(f'{target} is neither a PDF nor a job id with a source PDF')


# --- tools ------------------------------------------------------------------

def _drawing_tools(drawing):
    async def view_page(args):
        page = int(args.get('page', 0))
        png, _ = drawing.render(page)
        info = drawing.page_info(page)
        return [image_block(png), {'type': 'text', 'text': f"Page {page} of {drawing.page_count - 1} (0-based). {agent.as_json(info)}"}]

    async def zoom(args):
        page = int(args.get('page', 0))
        png, region = drawing.render(page, args)
        texts, total = drawing.text_in(page, region, limit=150)
        note = f' (first 150 of {total})' if total > 150 else ''
        return [image_block(png), {'type': 'text', 'text': f'Page {page}, region {agent.as_json({k: round(v, 4) for k, v in region.items()})}. '
                                                         f'Text in this region{note}: {agent.as_json(texts)}'}]

    async def find_text(args):
        page = int(args.get('page', 0))
        hits, total = drawing.find(page, args['query'])
        if not hits:
            return f"No text matching {args['query']!r} on page {page}" + (' (this page has no text layer)' if not drawing.text_items(page) else '') + '.'
        return f'{total} match(es) on page {page}' + (', first 40' if total > 40 else '') + f': {agent.as_json(hits)}'

    page_prop = {'page': {'type': 'integer', 'description': '0-based page index', 'default': 0}}
    return [
        agent.Tool('view_page', 'The whole page with a coordinate grid.', {'type': 'object', 'properties': page_prop}, view_page),
        agent.Tool('zoom', 'A rectangle of the page at high resolution, with the grid and the text inside it. '
                           'x, y = top-left corner; all values are page fractions 0..1.',
                   {'type': 'object', 'properties': {**page_prop, **REGION['properties']}, 'required': REGION['required']}, zoom),
        agent.Tool('find_text', "Where a tag or word appears in the page's text layer (case-insensitive).",
                   {'type': 'object', 'properties': {**page_prop, 'query': {'type': 'string'}}, 'required': ['query']}, find_text),
    ]


def _preview_tool(drawing):
    async def preview_nodes(args):
        page = int(args.get('page', 0))
        boxes = [{'label': n['label'], 'regions': [clamp_region(r) for r in n['regions']]} for n in args['nodes']]
        region = args.get('region')
        png, _ = drawing.render(page, region, boxes=boxes)
        return [image_block(png), {'type': 'text', 'text': 'Your rectangles drawn on the page.'}]

    schema = {
        'type': 'object',
        'properties': {
            'page': {'type': 'integer', 'default': 0},
            'nodes': {'type': 'array', 'items': {'type': 'object', 'properties': {
                'label': {'type': 'string'}, 'regions': {'type': 'array', 'items': REGION}}, 'required': ['label', 'regions']}},
            'region': {**REGION, 'description': 'Optional: show only this part of the page, to check boundaries closely.'},
        },
        'required': ['nodes'],
    }
    return agent.Tool('preview_nodes', 'Draws proposed node rectangles on the page (whole page, or one region of it) so you can check them.',
                      schema, preview_nodes)


# --- checks -----------------------------------------------------------------

def check_operations(drawing, value):
    problems = []
    ops = value.get('operations') or []
    ids = [o['id'] for o in ops]
    if not ops:
        problems.append('no operations were listed')
    if len(ids) != len(set(ids)):
        problems.append('operation ids are not unique')
    for o in ops:
        if not 0 <= o.get('page', 0) < drawing.page_count:
            problems.append(f"{o['id']}: page {o.get('page')} does not exist")
        if o.get('verdict') == 'part-of-another' and o.get('partOf') not in ids:
            problems.append(f"{o['id']} is part-of-another but partOf ({o.get('partOf')}) is not an operation id")
    if not any(o.get('verdict') == 'own-node' for o in ops):
        problems.append('no operation is a node of its own')
    return problems


def _overlap(a, b):
    w = min(a['x'] + a['width'], b['x'] + b['width']) - max(a['x'], b['x'])
    h = min(a['y'] + a['height'], b['y'] + b['height']) - max(a['y'], b['y'])
    return max(w, 0) * max(h, 0)


def check_nodes(drawing, operations, value):
    problems = []
    nodes = value.get('nodes') or []
    if not nodes:
        return ['no nodes were given']
    op_ids = {o['id'] for o in operations}
    own = {o['id'] for o in operations if o['verdict'] == 'own-node'}
    seen = {}
    for n in nodes:
        if not 0 <= n.get('page', 0) < drawing.page_count:
            problems.append(f"{n['id']}: page {n.get('page')} does not exist")
            continue
        for r in n['regions']:
            if r['width'] < 0.01 or r['height'] < 0.01 or r['x'] < 0 or r['y'] < 0 or r['x'] + r['width'] > 1.001 or r['y'] + r['height'] > 1.001:
                problems.append(f"{n['id']}: rectangle {r} is outside the page or smaller than 0.01")
        for op in n['operationIds']:
            if op not in op_ids:
                problems.append(f"{n['id']}: {op} is not an operation id")
            seen.setdefault(op, []).append(n['id'])
        for tag in n['equipmentTags']:
            spots = drawing.locate_tag(n['page'], tag)
            if spots and not any(inside(p, n['regions']) for p in spots):
                where = ', '.join(f'({x:.3f}, {y:.3f})' for x, y in spots[:3])
                problems.append(f"{n['id']}: {tag} is at {where}, outside the node's rectangles")
    for op in sorted(own):
        if op not in seen:
            problems.append(f'{op} is a node of its own but no node includes it')
    for op, where in seen.items():
        if len(where) > 1:
            problems.append(f"{op} is in more than one node: {', '.join(where)}")
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            if a['page'] != b['page']:
                continue
            for ra in a['regions']:
                for rb in b['regions']:
                    shared = _overlap(ra, rb)
                    smaller = min(ra['width'] * ra['height'], rb['width'] * rb['height'])
                    if smaller and shared / smaller > 0.5:
                        problems.append(f"{a['id']} and {b['id']} overlap heavily ({shared / smaller:.0%} of the smaller rectangle); keep each node to its own items")
    return problems


# --- output -----------------------------------------------------------------

def _union(regions):
    x0 = min(r['x'] for r in regions)
    y0 = min(r['y'] for r in regions)
    x1 = max(r['x'] + r['width'] for r in regions)
    y1 = max(r['y'] + r['height'] for r in regions)
    return {'x': x0, 'y': y0, 'width': x1 - x0, 'height': y1 - y0}


def _outline(node_id, i, r):
    x0, y0, x1, y1 = r['x'], r['y'], r['x'] + r['width'], r['y'] + r['height']
    points = [{'x': x0, 'y': y0}, {'x': x1, 'y': y0}, {'x': x1, 'y': y1}, {'x': x0, 'y': y1}, {'x': x0, 'y': y0}]
    return {'entityId': f'{node_id}-area{i + 1}', 'points': points, 'flow': False}


def node_document(file_name, drawing, operations, submission, problems):
    """The node map in step3.json's shape. A one-rectangle node has no routes, so the viewer
    shades its rectangle; a node with several is drawn as their outlines."""
    ops = {o['id']: o for o in operations}
    pages = []
    for index in range(drawing.page_count):
        nodes = []
        for n in (x for x in submission['nodes'] if x['page'] == index):
            regions = [clamp_region(r) for r in n['regions']]
            categories = sorted({ops[o]['pattern'] for o in n['operationIds'] if o in ops})
            nodes.append({
                'id': n['id'],
                'page': index,
                'label': f"{n['id']} {n['name']}",
                'description': n['designIntent'],
                'categories': categories,
                'processIds': n['operationIds'],
                'memberCount': len(n['operationIds']),
                'entityIds': [],
                'primaryEquipmentIds': [],
                'equipmentTags': n['equipmentTags'],
                'boundaryFrom': n['boundaryFrom'],
                'boundaryTo': n['boundaryTo'],
                'typicalOf': n['typicalOf'],
                'justification': n['justification'],
                'regions': regions,
                'bbox': _union(regions),
                'routes': [] if len(regions) == 1 else [_outline(n['id'], i, r) for i, r in enumerate(regions)],
            })
        pages.append({'pageIndex': index, 'nodes': nodes, 'outOfScope': submission.get('outOfScope', []) if index == 0 else []})
    return {
        'schemaVersion': 1,
        'step': 'survey',
        'fileName': file_name,
        'generatedAt': _now(),
        'pages': pages,
        'operations': operations,
        'openProblems': problems,
        'totals': {'nodes': len(submission['nodes']), 'operations': len(operations)},
    }


def write_preview(drawing, document, out_dir):
    paths = []
    for page in document['pages']:
        boxes = [{'label': n['label'][:48], 'regions': n['regions']} for n in page['nodes']]
        png, _ = drawing.render(page['pageIndex'], grid=False, boxes=boxes)
        name = 'nodes-preview.png' if drawing.page_count == 1 else f"nodes-preview-p{page['pageIndex']}.png"
        (out_dir / name).write_bytes(png)
        paths.append(out_dir / name)
    return paths


# --- stages -----------------------------------------------------------------

@traceable(name='survey-describe')
async def describe(drawing, on_event, max_turns):
    prompt = (f'The drawing has {drawing.page_count} page(s). Study it and write the description. '
              'Start with view_page.')
    outcome = await agent.run(system=prompts.DESCRIBE_SYSTEM, prompt=prompt, tools=_drawing_tools(drawing),
                              max_turns=max_turns, on_event=on_event)
    if not outcome.text:
        raise RuntimeError('the describe stage ended without a description')
    return outcome.text


@traceable(name='survey-operations')
async def find_operations(drawing, description, on_event, max_turns):
    submit = agent.Submit('submit_operations', 'Submit the operations of this drawing.', OPERATIONS_SCHEMA,
                          lambda v: check_operations(drawing, v))
    prompt = f'THE DRAWING DESCRIPTION\n\n{description}\n\nList the operations and call submit_operations.'
    outcome = await agent.run(system=prompts.OPERATIONS_SYSTEM, prompt=prompt, tools=_drawing_tools(drawing),
                              submit=submit, max_turns=max_turns, on_event=on_event)
    return {**outcome.submission, 'openProblems': outcome.problems}


@traceable(name='survey-nodes')
async def map_nodes(drawing, description, operations, on_event, max_turns):
    ops = operations['operations']
    submit = agent.Submit('submit_nodes', 'Submit the HAZOP nodes with their rectangles.', NODES_SCHEMA,
                          lambda v: check_nodes(drawing, ops, v), max_rejections=3)
    prompt = (f'THE DRAWING DESCRIPTION\n\n{description}\n\n'
              f"THE OPERATIONS\n\n{operations['summary']}\n\n{json.dumps(ops, indent=1, ensure_ascii=False)}\n\n"
              'Group them into HAZOP nodes, mark each node with rectangles, check them with preview_nodes, '
              'and call submit_nodes.')
    outcome = await agent.run(system=prompts.NODES_SYSTEM, prompt=prompt, tools=[*_drawing_tools(drawing), _preview_tool(drawing)],
                              submit=submit, max_turns=max_turns, on_event=on_event)
    return outcome.submission, outcome.problems


@traceable(name='pid-survey')
async def survey(target, *, force_from=None, on_event=None, max_turns=60):
    """Runs (or resumes) the survey of one drawing. Returns the paths it wrote."""
    emit = on_event or (lambda e: None)
    job_id, file_name = resolve_job(target)
    out = survey_dir(job_id)
    out.mkdir(parents=True, exist_ok=True)
    forced = set(STAGES[STAGES.index(force_from):]) if force_from else set()
    drawing = Drawing(jobs.source_path(job_id))
    emit({'type': 'job', 'jobId': job_id, 'fileName': file_name, 'dir': str(out)})

    log = (out / 'log.jsonl').open('a')

    def record(stage):
        def handle(event):
            event = {'stage': stage, **event}
            log.write(json.dumps({'at': _now(), **event}, ensure_ascii=False, default=str) + '\n')
            log.flush()
            emit(event)
        return handle

    try:
        description_path = out / 'description.md'
        if 'describe' in forced or not description_path.exists():
            emit({'type': 'stage', 'stage': 'describe', 'status': 'running'})
            description_path.write_text(await describe(drawing, record('describe'), max_turns))
        emit({'type': 'stage', 'stage': 'describe', 'status': 'done', 'path': str(description_path)})
        description = description_path.read_text()

        operations_path = out / 'operations.json'
        if forced & {'describe', 'operations'} or not operations_path.exists():
            emit({'type': 'stage', 'stage': 'operations', 'status': 'running'})
            operations = await find_operations(drawing, description, record('operations'), max_turns)
            operations_path.write_text(json.dumps(operations, indent=2, ensure_ascii=False))
        emit({'type': 'stage', 'stage': 'operations', 'status': 'done', 'path': str(operations_path)})
        operations = json.loads(operations_path.read_text())

        nodes_path = out / 'nodes.json'
        if forced or not nodes_path.exists():
            emit({'type': 'stage', 'stage': 'nodes', 'status': 'running'})
            submission, problems = await map_nodes(drawing, description, operations, record('nodes'), max_turns)
            document = node_document(file_name, drawing, operations['operations'], submission, problems)
            nodes_path.write_text(json.dumps(document, indent=2, ensure_ascii=False))
        document = json.loads(nodes_path.read_text())
        previews = write_preview(drawing, document, out)
        emit({'type': 'stage', 'stage': 'nodes', 'status': 'done', 'path': str(nodes_path)})
    finally:
        log.close()

    return {'jobId': job_id, 'dir': out, 'description': description_path, 'operations': operations_path,
            'nodes': nodes_path, 'previews': previews, 'openProblems': document.get('openProblems', [])}
