"""The fix-up pass: one structured call turns a batch of answered questions and pinned comments into
typed change cards. The context is bounded (no whole sheet, no chat history). A batch id never reaches
the model twice."""
import asyncio
import hashlib
import itertools
import json
import logging
import os
import re
from collections import Counter
from pathlib import Path

from ..harness.prices import PRICES
from ..node_identity import has_node_identity_registry, resolve_harness_node_alias, resolve_node_uuids
from ..pipeline import jobs
from ..pipeline.llm import image_part, structured_call, text_part
from ..pipeline.pdf import load_pdf, render_region, to_data_url
from . import store
from .changes import CHANGE_TYPES, READ_ONLY_TYPES, check_change, signature, touched
from .effective import current_findings, effective_outputs, merge_warnings, preview
from .ids import IdMap
from .prompts import FIXUP_SYSTEM

log = logging.getLogger(__name__)
LEGEND = Path(__file__).parent.parent / 'docs' / 'nomenclature.md'
PAD, CROP_PX, CROP_TOKENS = 0.02, 1600, 1100
DEFAULT_MODEL = 'gpt-6.2-sol'

_PAIRS = {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                                     'required': ['key', 'value'],
                                     'properties': {'key': {'type': 'string'}, 'value': {'type': 'string'}}}}
FIXUP_SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['changes'],
    'properties': {'changes': {'type': 'array', 'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['itemId', 'type', 'reason', 'evidence', 'drawingDisagrees', 'target', 'value'],
        'properties': {'itemId': {'type': 'string'}, 'type': {'type': 'string', 'enum': list(CHANGE_TYPES)},
                       'reason': {'type': 'string'}, 'evidence': {'type': 'string'},
                       'drawingDisagrees': {'type': 'boolean'}, 'target': _PAIRS, 'value': _PAIRS}}}}}


def _model():
    return os.environ.get('REVIEW_MODEL') or DEFAULT_MODEL


def batch_key(items):
    rows = sorted([i['id'], i['answer'] or i['text'], sorted(i['entityIds'])] for i in items)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def _cost(model, usage):
    p = PRICES.get(model)
    if not p:
        return 0.0
    i, c, o = usage['input'], usage['cached'], usage['output']
    return ((i - c) * p['in'] + c * p['cached'] + o * p['out']) / 1e6


def _legend(tags):
    keys = {m.group(0).upper() for t in tags if (m := re.match(r'[A-Za-z]+', t or ''))}
    out = []
    for entry in re.split(r'[;\n]', LEGEND.read_text(encoding='utf-8')):
        m = re.match(r'\s*([A-Za-z0-9]+) =', entry) or re.search(r'\(([A-Za-z0-9]+)\)', entry)
        if m and m.group(1).upper() in keys:
            out.append(entry.strip())
    return out


def _boxes(job_id, items):
    """[(item, page index, box)] for items with located entities: union of their bboxes, padded, clamped."""
    located = {e['id']: e for p in jobs.read_effective(job_id, 'step1')['pages'] for e in p['entities'] if e.get('bbox')}
    out = []
    for it in items:
        es = [located[i] for i in it['entityIds'] if i in located]
        if not es:
            continue
        page = es[0].get('page', 0)
        es = [e for e in es if e.get('page', 0) == page]
        x0 = max(0.0, min(e['bbox']['x'] for e in es) - PAD)
        y0 = max(0.0, min(e['bbox']['y'] for e in es) - PAD)
        x1 = min(1.0, max(e['bbox']['x'] + e['bbox']['width'] for e in es) + PAD)
        y1 = min(1.0, max(e['bbox']['y'] + e['bbox']['height'] for e in es) + PAD)
        out.append((it, page, {'x': x0, 'y': y0, 'width': x1 - x0, 'height': y1 - y0}))
    return out


def _answer_scope(item, ids):
    scope = (item.get('reusedFrom') or {}).get('scope') or item.get('answerScope')
    if scope is None:
        return None
    targets = {'entities': [], 'nodes': [], 'interlocks': []}
    for entry in scope['targetIds']:
        kind, _, value = entry.partition(':')
        if kind == 'entity' and (entity := ids.entity_to_agent(value)):
            targets['entities'].append(entity)
        elif kind == 'node' and (node := ids.node_to_local(value)):
            targets['nodes'].append(node)
        elif kind == 'interlock':
            targets['interlocks'].append(value)
    return {'source': scope['source'], 'mode': scope['mode'], **targets}


def _within_scope(change, scope):
    if scope is None or change['type'] in READ_ONLY_TYPES:
        return True
    kind = change['type']
    target, value = change['target'], change['value']
    entities = set()
    nodes = set()
    interlocks = set()
    if kind == 'move_to_node':
        entities.update(target['entities'])
        nodes.add(value['node'])
    elif kind in ('set_connection', 'set_tag', 'set_field') or (kind == 'add_flag' and 'entity' in target):
        entities.add(target['entity'])
    elif kind in ('set_node_value', 'set_node_interlocks', 'add_flag'):
        nodes.add(target['node'])
    elif kind in ('add_interlock', 'set_interlock'):
        interlocks.add(target['ref'].casefold())
    if kind == 'set_connection':
        entities.update([*value.get('add', []), *value.get('remove', [])])
    if kind == 'set_node_interlocks':
        interlocks.update(ref.casefold() for ref in [*value.get('add', []), *value.get('remove', [])])
    if not (entities <= set(scope['entities']) and nodes <= set(scope['nodes'])
            and interlocks <= {ref.casefold() for ref in scope['interlocks']}):
        return False
    if kind == 'set_node_value' and value['field'] == 'levelSetpoints':
        return all(entry['source'].strip() == scope['source'] and entry['mode'].strip() == scope['mode']
                   for entry in value['value'])
    return True


def _texts(job_id, items):
    """Text context for the local changes and explicitly named equipment link targets."""
    out = effective_outputs(job_id)
    m = IdMap.from_step1(jobs.read_effective(job_id, 'step1'), jobs.read_effective(job_id, 'step3'))
    ents = {e['id']: e for e in out['entities']['entities']}
    pinned = {a for it in items for i in it['entityIds'] if (a := m.entity_to_agent(i)) in ents}
    near = set(pinned)
    for e in ents.values():
        if e['id'] in pinned:
            near.update(c for c in e.get('connectsTo', []) if c in ents)
        elif pinned & set(e.get('connectsTo', [])):
            near.add(e['id'])
    shown = [{k: e.get(k) for k in ('id', 'category', 'tag', 'type', 'description', 'attributes', 'connectsTo')}
             for e in ents.values() if e['id'] in near]
    link_targets = [{'id': e['id'], 'tag': e['tag'], 'type': e.get('type')} for e in ents.values()
                    if e['id'] not in near and e.get('category') == 'equipment' and e.get('tag')]
    named_nodes = {n for it in items for p in it['nodeIds'] if (n := m.node_to_local(p))}
    nodes = [{**{k: v for k, v in n.items() if k != 'entityIds'}, 'holds': [i for i in n['entityIds'] if i in near]}
             for n in out['nodes']['nodes'] if n['localId'] in named_nodes or near & set(n['entityIds'])]
    local_ids = {n['localId'] for n in nodes}
    answers = [it['text'] if it['kind'] == 'comment' else it['answer'] for it in items]
    move_targets = [{'id': n['localId'], 'name': n.get('name')} for n in out['nodes']['nodes']
                    if n['localId'] not in local_ids and any(
                        re.search(rf'\bnode\s+{re.escape(n["localId"])}\b', answer, re.IGNORECASE)
                        for answer in answers if answer)]
    tags = {e['tag'] for e in shown if e.get('tag')}
    rows = [r for r in out['interlocks']['interlocks']
            if tags & (set(r.get('causeTags') or []) | set(r.get('finalElementTags') or []) | {r.get('ref')})]
    asked = [{'itemId': i['id'], 'kind': i['kind'], 'question': i['text'] if i['kind'] == 'question' else None,
              'answer': i['answer'] or None, 'comment': i['text'] if i['kind'] == 'comment' else None,
              'entities': [a for p in i['entityIds'] if (a := m.entity_to_agent(p))],
              'nodes': [n for p in i['nodeIds'] if (n := m.node_to_local(p))],
              **({'confirmedAnswerScope': scope} if (scope := _answer_scope(i, m)) is not None else {})} for i in items]
    texts = [f'Reviewer items:\n{_j(asked)}', f'Entities (pinned and neighbours):\n{_j(shown)}',
            f'Tagged equipment elsewhere on the sheet (link targets only):\n{_j(link_targets)}',
            f'Nodes holding them:\n{_j(nodes)}', f'Related interlock rows:\n{_j(rows)}',
            'Legend lines:\n' + '\n'.join(_legend(tags))]
    if move_targets:
        texts.append(f'Other explicitly named nodes (move destinations only):\n{_j(move_targets)}')
    return texts


def _j(x):
    return json.dumps(x, ensure_ascii=False)


def _tokens(texts, crops):
    return sum(len(t) for t in texts) // 4 + CROP_TOKENS * crops


def estimate(job_id, items):
    tokens = _tokens(_texts(job_id, items), len(_boxes(job_id, items)))
    return {'tokens': tokens, 'usd': tokens * PRICES.get(_model(), {'in': 0})['in'] / 1e6}


def build_context(job_id, items):
    texts = _texts(job_id, items)
    parts, regions = [text_part(t) for t in texts], []
    boxes = _boxes(job_id, items)
    if boxes:
        pdf = load_pdf(jobs.source_path(job_id))
        for it, page, box in boxes:
            png = render_region(pdf[page], box, CROP_PX)['png']
            parts += [text_part(f"Crop for item {it['id']} (sheet page {page + 1}, region {box}):"),
                      image_part(to_data_url(png))]
            regions.append(box)
    return {'parts': parts, 'estTokens': _tokens(texts, len(regions)), 'crops': len(regions), 'regions': regions}


def _dict(pairs):
    """[{key, value}] with JSON-text values back to a dict."""
    if not isinstance(pairs, list):
        return pairs
    out = {}
    for p in pairs:
        v = p.get('value')
        try:
            v = json.loads(v)
        except (TypeError, ValueError):
            pass
        if isinstance(v, (bool, int, float)):  # check_change takes scalars as strings only
            v = json.dumps(v)
        out[p.get('key')] = v
    return out


async def _reply(key, ctx):
    """(reply, usage, model): a recorded reply, or the model's."""
    replay = os.environ.get('REVIEW_REPLAY_DIR')
    if replay:
        f = Path(replay) / f'{key}.json'
        if not f.exists():
            raise FileNotFoundError(f'no recorded reply for {key}')
        return json.loads(f.read_text(encoding='utf-8')), {'input': 0, 'cached': 0, 'output': 0}, 'replay'
    model = _model()
    reply, usage = await structured_call(system=FIXUP_SYSTEM, content=ctx['parts'], schema=FIXUP_SCHEMA,
                                         schema_name='review_fixup', model=model, with_usage=True)
    rec = os.environ.get('REVIEW_RECORD_DIR')
    if rec:
        Path(rec).mkdir(parents=True, exist_ok=True)
        (Path(rec) / f'{key}.json').write_text(json.dumps(reply, indent=2), encoding='utf-8')
    return reply, usage, model


def _code(finding):
    """The check code in a finding's text, e.g. V2-unassigned from 'ERROR [V2-unassigned] ...'."""
    m = re.search(r'\[([^\]]+)\]', finding['text'])
    return m.group(1) if m else finding['text']


def _cards(job_id, batch_id, reply, item_ids):
    """(cards, dropped). A proposal that fails validation, or names an unknown item, makes no card: it is dropped."""
    if not isinstance(reply, dict) or not isinstance(reply.get('changes'), list):
        raise ValueError('reply is not {changes: [...]}')
    out = effective_outputs(job_id)
    m = IdMap.from_step1(jobs.read_effective(job_id, 'step1'), jobs.read_effective(job_id, 'step3'))
    state = store.load(job_id)
    scopes = {i: _answer_scope(state['items'].get(i, {}), m) for i in item_ids}
    checked_changes, dropped = [], []
    item_counts = {}
    for n, raw in enumerate(reply['changes'], 1):
        if isinstance(raw, dict):
            raw = {**raw, 'target': _dict(raw.get('target', [])), 'value': _dict(raw.get('value', []))}
        checked = check_change(raw, out)
        item = checked.get('itemId')
        if isinstance(item, str) and item in item_ids:
            item_counts[item] = item_counts.get(item, 0) + 1
        proposed = raw.get('type') if isinstance(raw, dict) else None
        if checked.get('invalid') or not isinstance(item, str) or item not in item_ids:
            reason = checked['value']['reason'] if checked.get('invalid') else f"unknown item {checked.get('itemId')}"
            dropped.append({'itemId': checked.get('itemId'), 'type': proposed, 'reason': reason})
            continue
        if not _within_scope(checked, scopes[item]):
            dropped.append({'itemId': item, 'type': proposed, 'reason': 'Outside the confirmed answer scope'})
            continue
        checked_changes.append({**checked, 'id': f'{batch_id}-{n}'})
    # A confirmation is only final if it is the sole outcome for its item.
    cards = []
    baseline = current_findings(job_id) if any(c['type'] not in READ_ONLY_TYPES for c in checked_changes) else None
    rejected = {(c['itemId'], signature(c['change'])) for c in state['cards'].values()
                if c['status'] == 'rejected' and c['itemId'] in item_ids and c['change'].get('type') not in READ_ONLY_TYPES}
    for change in checked_changes:
        if change['type'] == 'no_change' and item_counts[change['itemId']] != 1:
            dropped.append({'itemId': change['itemId'], 'type': 'no_change',
                            'reason': 'No-change result conflicts with other outcomes for this answer'})
            continue
        if change['type'] not in READ_ONLY_TYPES and (change['itemId'], signature(change)) in rejected:
            dropped.append({'itemId': change['itemId'], 'type': change['type'],
                            'reason': 'Rejected earlier: not proposed again'})
            continue
        try:
            cards.append(make_card(job_id, change, m, baseline))
        except Exception as err:  # one bad preview must not sink the (paid) batch
            log.warning('preview for change %s failed, dropped: %s', change['id'], err)
            dropped.append({'itemId': change['itemId'], 'type': change['type'], 'reason': f'preview failed: {err}'})
    # An item's real cards are also previewed together. The group's findings are the answer as a whole, so every
    # card shows them. A sibling is a partner when previewing the pair removes one of the card's solo check codes
    # and adds no error text that neither card has alone (else "accept together" would recommend a conflict).
    for item in {c['itemId'] for c in cards}:
        real = [c for c in cards if c['itemId'] == item and c['change']['type'] not in READ_ONLY_TYPES]
        if len(real) < 2:
            continue
        try:
            group = preview(job_id, [c['change'] for c in real], baseline)[1]
        except Exception as err:  # optional step: never fail the (paid) batch for it
            log.warning('group preview for item %s failed, solo findings kept: %s', item, err)
            continue
        solo = {c['change']['id']: c['findings'] for c in real}
        for c in real:
            c['findings'] = group
        if len(real) > 6:  # shortcut: pairs only for items with <= 6 real cards; each pair is a full rebuild (~2-6 s on DG-004 under job_lock), upgrade if answers grow
            continue
        for a, b in itertools.combinations(real, 2):
            try:
                pair = group if len(real) == 2 else preview(job_id, [a['change'], b['change']], baseline)[1]
            except Exception as err:
                log.warning('pair preview %s + %s failed, no partner link: %s', a['change']['id'], b['change']['id'], err)
                continue
            # By text, not code: a pair that re-texts an error both cards share (e.g. a longer duplicate list) is new.
            own_errors = {f['text'] for x in (a, b) for f in solo[x['change']['id']] if f['severity'] == 'error'}
            if any(f['severity'] == 'error' and f['text'] not in own_errors for f in pair):
                continue
            have = {_code(f) for f in pair}
            for x, y in ((a, b), (b, a)):
                if any(_code(f) not in have for f in solo[x['change']['id']]):
                    x['needsCards'].append(y['change']['id'])
    return cards, dropped


def _node_uuid_metadata(job_id, change, outputs):
    kind = change['type']
    target = change.get('target') or {}
    if kind == 'move_to_node':
        target_id = change['value']['node']
    elif kind in ('set_node_value', 'set_node_interlocks') or (kind == 'add_flag' and 'entity' not in target):
        target_id = target['node']
    else:
        return {}

    nodes = (outputs if outputs is not None else effective_outputs(job_id))['nodes']['nodes']
    affected_ids = [target_id]
    if kind == 'move_to_node':
        moving = set(target['entities'])
        affected_ids.extend(node['localId'] for node in nodes if moving.intersection(node['entityIds']))

    counts = Counter(node['localId'] for node in nodes)
    if not has_node_identity_registry(job_id):
        # Pre-D9 jobs may use their imported local IDs only when every
        # referenced address is unique in the immutable raw review rows.
        if all(counts[local_id] == 1 for local_id in set(affected_ids)):
            return {}
        return {'targetNodeUuids': [], 'affectedNodeUuids': [], 'nodeTargetsResolved': False}
    local_ids = [local_id for local_id in dict.fromkeys(affected_ids) if counts[local_id] == 1]
    resolved = {}
    if local_ids:
        raw_nodes_path = jobs.harness_dir(job_id) / 'output' / 'nodes.json'
        if raw_nodes_path.exists() or jobs.read_manifest(job_id).get('source') == 'harness':
            # The review harness addresses the flat node file for page 0.
            resolved = {local_id: resolve_harness_node_alias(job_id, 0, local_id) for local_id in local_ids}
        elif jobs.has_artifact(job_id, 'step3'):
            published = resolve_node_uuids(job_id, jobs.read_artifact(job_id, 'step3'), allow_exact_record=True)
            published_nodes = [((node.get('hazop') or {}).get('localId'), node.get('nodeUuid'))
                               for page in published.get('pages', []) for node in page.get('nodes') or []]
            published_counts = Counter(local_id for local_id, _ in published_nodes)
            resolved = {local_id: node_uuid for local_id, node_uuid in published_nodes
                        if local_id in local_ids and published_counts[local_id] == 1}

    return {
        'targetNodeUuids': [node_uuid] if (node_uuid := resolved.get(target_id)) else [],
        'affectedNodeUuids': list(dict.fromkeys(resolved[i] for i in local_ids if resolved.get(i))),
        'nodeTargetsResolved': len(resolved) == len(set(affected_ids)) and all(resolved.get(i) for i in affected_ids),
    }


def make_card(job_id, change, m, baseline=None, *, outputs=None):
    """The card body for a checked change: warnings, new findings, pipeline ids of what it touches."""
    real = change['type'] not in READ_ONLY_TYPES
    warnings = merge_warnings(job_id, change) if real else []
    if change.get('drawingDisagrees'):
        warnings.append('drawing shows otherwise')
    return {'itemId': change.get('itemId'), 'change': change, 'warnings': warnings,
            'findings': preview(job_id, [change], baseline)[1] if real else [], 'needsCards': [],
            'pipelineIds': [p for a in sorted(touched(change)) if (p := m.entity_to_pipeline(a))],
            **_node_uuid_metadata(job_id, change, outputs)}


async def run_pass(job_id, batch_id, user):  # noqa: ARG001  # reason: the route stamps the reviewer, not the pass
    saved = store.load(job_id)['batches'].get(batch_id)
    if saved:
        return saved
    items = store.sendable(store.load(job_id))
    if not items:
        raise ValueError('nothing to send')
    batch, created = store.start_batch(job_id, batch_id, [i['id'] for i in items])
    if not created:
        return batch
    try:
        ctx = await asyncio.to_thread(build_context, job_id, items)  # renders crops: keep off the event loop
        reply, usage, model = await _reply(batch_key(items), ctx)
        cards, dropped = await asyncio.to_thread(_cards, job_id, batch_id, reply, {i['id'] for i in items})
        return store.finish_batch(job_id, batch_id, cards, usage, _cost(model, usage), model, dropped)
    except BaseException as err:  # incl. CancelledError: never leave a batch running with items stuck 'sent'
        store.fail_batch(job_id, batch_id, str(err))
        raise
