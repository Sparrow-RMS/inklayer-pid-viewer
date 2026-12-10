"""Open questions for the reviewer: written by the harness agent, or derived from the drawing."""
import json
import re
from collections import defaultdict
from typing import NotRequired, TypedDict

from ..pipeline import jobs
from ..pipeline.step1.extract import normalize_tag
from .ids import IdMap
from .reuse import scope_fields, version

KINDS = ('identity', 'connection', 'interlock', 'data', 'boundary', 'node')
PURPOSES = ('needed', 'clarify', 'record')  # set by the model for its own questions; code never checks it
_TAGGED = {'equipment', 'instrument', 'valve', 'fitting'}
# A real equipment or instrument tag: FA-004, XV-001, 350-TK-01. D/V marks, notes, GD-XXX are not.
_ISA = re.compile(r'^(\d+-)?[A-Z]{2,5}-?\d{2,4}[A-Z]?$')
# Nozzle and manway numbers (N9, N22A/B, M1/M2, CS1, PM): drawn once per typical tank, so only a repeat inside one node is odd.
_NOZZLE = re.compile(r'^(?:[NM]\d+[A-Z]?(?:/[A-Z0-9]+)*|CS\d+|PM)$')


class Question(TypedDict):
    id: str
    source: str
    kind: str
    question: str
    whyItMatters: str
    assumedMeanwhile: str
    entityIds: list
    nodeIds: list
    interlockRefs: list
    located: bool
    purpose: str  # one of PURPOSES
    effect: str  # what the answer would change; '' when unknown
    choices: list[str]
    scope: NotRequired[dict]


def _q(source, kind, question, why, assumed, entity_ids, node_ids, refs, purpose, effect='', choices=None):
    return Question(id='', source=source, kind=kind, question=question, whyItMatters=why,
                    assumedMeanwhile=assumed, entityIds=entity_ids, nodeIds=node_ids,
                    interlockRefs=refs, located=bool(entity_ids or node_ids), purpose=purpose, effect=effect,
                    choices=['One item', 'Different items'] if kind == 'identity' else _choices(choices))


def _strs(v):
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _choices(raw):
    seen = {'', 'other', "i don't know"}
    choices = []
    for value in _strs(raw):
        choice = ' '.join(value.split())
        key = choice.casefold().replace('’', "'")
        if key not in seen:
            seen.add(key)
            choices.append(choice)
    return choices[:4] if len(choices) >= 2 else []


def _scope(raw, entity_targets, node_targets, interlock_targets):
    fields = scope_fields(raw.get('scope'))
    if fields is None:
        return None
    targets = {}
    for key, known, prefix in (('entityIds', entity_targets, 'entity'),
                               ('nodeIds', node_targets, 'node'),
                               ('interlockRefs', interlock_targets, 'interlock')):
        refs = raw.get(key)
        if not isinstance(refs, list):
            return None
        for ref in refs:
            if not isinstance(ref, str):
                return None
            target = known.get(normalize_tag(ref) if prefix == 'interlock' else ref)
            if target is None:
                return None
            target_id, label = target
            targets[f'{prefix}:{target_id}'] = label
    if not targets:
        return None
    return {**fields, 'id': version(raw['question'], fields, sorted(targets)),
            'targets': [{'id': key, 'label': label} for key, label in targets.items()]}


def _unique_targets(reverse, labels):
    targets, duplicates = {}, set()
    for pipeline_id, harness_id in reverse.items():
        if harness_id in targets:
            duplicates.add(harness_id)
        targets[harness_id] = (pipeline_id, labels.get(pipeline_id) or harness_id)
    return {key: value for key, value in targets.items() if key not in duplicates}


def load_harness_questions(raw, ids: IdMap, *, entity_labels=None, node_labels=None, interlock_refs=()):
    items = raw.get('questions') if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []
    entity_targets = _unique_targets(ids._e2a, entity_labels or {})
    node_targets = _unique_targets(ids._n2l, node_labels or {})
    interlock_targets = {normalize_tag(ref): (ref, ref) for ref in interlock_refs}
    out = []
    for r in items:
        if not isinstance(r, dict) or r.get('kind') not in KINDS or not isinstance(r.get('question'), str):
            continue
        ents = [p for p in map(ids.entity_to_pipeline, _strs(r.get('entityIds'))) if p]
        nodes = [p for p in map(ids.node_to_pipeline, _strs(r.get('nodeIds'))) if p]
        why = str(r.get('whyItMatters') or '')
        q = _q('harness', r['kind'], r['question'], why, str(r.get('assumedMeanwhile') or ''), ents, nodes,
               _strs(r.get('interlockRefs')), r['purpose'] if r.get('purpose') in PURPOSES else 'needed',
               str(r.get('effect') or ''), choices=r.get('choices'))
        q['id'] = f'H{len(out) + 1}'
        if q['purpose'] != 'record' and (scope := _scope(r, entity_targets, node_targets, interlock_targets)):
            q['scope'] = scope
        out.append(q)
    return out


def derive_questions(step1, sheet, step3, interlocks_raw):
    out = []
    entities = [e for p in step1.get('pages', []) for e in p.get('entities', [])]

    defined = set()
    for rows in ([r for p in sheet.get('pages', []) for r in (p.get('interlockTable') or {}).get('interlocks', [])],
                 (interlocks_raw or {}).get('interlocks') or []):
        defined |= {normalize_tag(r.get('ref')) for r in rows if isinstance(r, dict) and r.get('ref')}
    refs = defaultdict(list)  # normalized tag -> entity ids
    spelling = {}  # normalized tag -> raw spelling for the text, hyphenated form preferred
    for e in entities:
        if e.get('category') == 'interlock_ref' and e.get('tag'):
            k = normalize_tag(e['tag'])
            refs[k].append(e['id'])
            if k not in spelling or '-' in e['tag']:
                spelling[k] = e['tag'].strip()
    missing = sorted(k for k in refs if k not in defined)
    if missing:  # one question: the same C&E answers every undefined interlock
        names = [spelling[k] for k in missing]
        out.append(_q('derived', 'interlock', f"What do interlocks {', '.join(names)} do? No cause or action is defined for them on the sheet.",
                      'Their causes and final elements are needed to judge the safeguards they are credited for.',
                      'They are treated as references with no known action.', [i for k in missing for i in refs[k]], [], names, 'needed', 'safeguard credit'))

    node_of = defaultdict(set)
    for p in step3.get('pages', []):
        for n in p.get('nodes', []):
            for eid in n.get('entityIds') or []:
                node_of[eid].add(n['id'])
    by_tag = defaultdict(list)
    for e in entities:
        if e.get('category') in _TAGGED and e.get('tag'):
            by_tag[normalize_tag(e['tag'])].append(e)
    for group in by_tag.values():
        tag = group[0]['tag'].strip().upper()
        if _NOZZLE.match(tag):  # a repeat across tanks is the typical: keep only the largest repeat inside one node
            in_node = defaultdict(list)
            for e in group:
                for n in node_of[e['id']]:
                    in_node[n].append(e)
            group = max(in_node.values(), key=len, default=[])
        elif not _ISA.match(tag):
            continue
        if len(group) < 2:
            continue
        ids_ = {e['id'] for e in group}
        if any(ids_ & set(e.get('connectsTo') or []) - {e['id']} for e in group):
            continue
        out.append(_q('derived', 'identity', f"Tag {group[0]['tag']} is on {len(group)} separate items. Are they one item or different ones?",
                      'Two items with one tag cannot both be that item, so one tag may be misread.',
                      'They are treated as different items that share a tag.', [e['id'] for e in group], [], [], 'clarify'))

    unverified = defaultdict(list)
    for p in step3.get('pages', []):
        for n in p.get('nodes', []):
            for u in (n.get('hazop') or {}).get('unverified') or []:
                key = re.sub(r'^\s*UNVERIFIED\s*:\s*', '', u, flags=re.I).split(':')[0].strip()
                unverified[key].append((n['id'], u))
    for key, hits in unverified.items():
        # Task 3's rule: an entry names the test it affects. Unnamed entries (older runs) stay clarify.
        tests = [t for t in ('credibility', 'safeguard', 'severity') if any(t in u.lower() for _, u in hits)]
        out.append(_q('derived', 'data', f'Unverified in the worksheet: {key}. What is the actual value?', 'The node worksheet marks it UNVERIFIED.',
                      'It stays UNVERIFIED in the worksheet.', [], list(dict.fromkeys(n for n, _ in hits)), [],
                      'needed' if tests else 'clarify', ', '.join(tests)))

    for i, q in enumerate(out, 1):
        q['id'] = f'D{i}'
    return out


def open_questions(job_id):
    step1, sheet, step3 = (jobs.read_artifact(job_id, n) for n in ('step1', 'step1b-sheet', 'step3'))
    out_dir = jobs.harness_dir(job_id) / 'output'

    def read(name):
        try:
            return json.loads((out_dir / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    interlocks = read('interlocks.json')
    if not isinstance(interlocks, dict):
        interlocks = {}
    entities = [e for p in step1.get('pages', []) for e in p.get('entities', [])]
    nodes = [n for p in step3.get('pages', []) for n in p.get('nodes', [])]
    refs = {e['tag'] for e in entities if e.get('category') == 'interlock_ref' and e.get('tag')}
    refs.update(r['ref'] for p in sheet.get('pages', []) for r in (p.get('interlockTable') or {}).get('interlocks', [])
                if r.get('ref'))
    refs.update(r['ref'] for r in interlocks.get('interlocks') or []
                if isinstance(r, dict) and isinstance(r.get('ref'), str) and r['ref'])
    harness = load_harness_questions(read('questions.json'), IdMap.from_step1(step1, step3),
                                     entity_labels={e['id']: e.get('tag') or e.get('type') for e in entities},
                                     node_labels={n['id']: n.get('label') for n in nodes}, interlock_refs=sorted(refs))

    asking = [h for h in harness if h['purpose'] != 'record']  # a record question asks the reviewer for nothing

    def covered(d):
        """A harness question of the same kind already asks about all of this one's items or interlocks."""
        if asking and d['kind'] == 'data':  # the harness turns its own UNVERIFIED values into questions
            return True
        return any(h['kind'] == d['kind'] and (
            (d['entityIds'] and set(d['entityIds']) <= set(h['entityIds'])) or
            (d['interlockRefs'] and set(d['interlockRefs']) <= set(h['interlockRefs']))) for h in asking)

    derived = [q for q in derive_questions(step1, sheet, step3, interlocks) if not covered(q)]
    for i, q in enumerate(derived, 1):
        q['id'] = f'D{i}'
    return harness + derived
