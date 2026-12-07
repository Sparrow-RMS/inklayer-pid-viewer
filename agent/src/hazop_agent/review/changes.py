"""Typed review changes: check them against real ids, apply them to harness-shaped outputs.

All ids are agent-space (entity ids, node localIds, interlock refs). `outputs` is
{'entities': doc, 'interlocks': doc, 'nodes': doc}.
"""
import copy
import json
from typing import Any, TypedDict

from ..pipeline.step1.extract import normalize_tag

CHANGE_TYPES = ('set_connection', 'set_tag', 'set_field', 'add_flag', 'move_to_node',
                'set_node_value', 'set_interlock', 'add_interlock', 'set_node_interlocks',
                'unresolved', 'no_change')
READ_ONLY_TYPES = ('unresolved', 'no_change')

NODE_FIELDS = ('designIntent', 'designConditions.pressure', 'designConditions.temperature',
               'designConditions.material', 'boundaryFrom', 'boundaryTo', 'reliefSetPressure', 'levelSetpoints')
ENTITY_FIELDS = ('type', 'description', 'category', 'attribute')
INTERLOCK_FIELDS = ('kind', 'text', 'causeTags', 'finalElementTags')


class Change(TypedDict, total=False):
    id: str
    type: str
    itemId: str
    reason: str
    evidence: str
    drawingDisagrees: bool
    target: dict
    value: dict


class _Bad(Exception):
    def __init__(self, reason, needed='a valid target'):
        super().__init__(reason)
        self.reason, self.needed = reason, needed


def _entities(o):
    return o['entities']['entities']


def _entity(o, eid):
    for e in _entities(o):
        if e['id'] == eid:
            return e
    raise _Bad(f'entity {eid} does not exist', 'a real entity id')


def _node(o, lid):
    for n in o['nodes']['nodes']:
        if n['localId'] == lid:
            return n
    raise _Bad(f'node {lid} does not exist', 'a real node id')


def _drawn_ref(o, ref):
    """True when a drawn interlock_ref entity carries this ref (separators ignored)."""
    want = normalize_tag(ref)
    return any(e.get('category') == 'interlock_ref' and normalize_tag(e.get('tag')) == want
               for e in _entities(o))


def _row(o, ref):
    want = normalize_tag(ref)
    return next((r for r in o['interlocks']['interlocks'] if normalize_tag(r.get('ref')) == want), None)


def _strs(v, what):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise _Bad(f'{what} must be a list of strings', what)
    return v


def _setpoint_key(entry):
    return tuple(' '.join(entry[field].split()).casefold() for field in ('point', 'mode'))


def _validate_level_setpoints(entries):
    needed = 'level setpoints with point, value, unit, source and mode'
    if not isinstance(entries, list) or not entries:
        raise _Bad('levelSetpoints must be a nonempty array', needed)
    keys = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise _Bad(f'level setpoint {index} must be an object', needed)
        for field in ('point', 'value', 'unit', 'source', 'mode'):
            value = entry.get(field)
            if not isinstance(value, str) or (field != 'mode' and not value.strip()):
                requirement = 'a string' if field == 'mode' else 'a nonblank string'
                raise _Bad(f'level setpoint {index} needs {requirement} for {field}', needed)
        key = _setpoint_key(entry)
        if key in keys:
            raise _Bad(f"level setpoint {index} duplicates point {entry['point']!r} and mode {entry['mode']!r}",
                       'one entry per point and mode')
        keys.add(key)


def _validate(c, o):
    t, tg, v = c.get('type'), c.get('target', {}), c.get('value', {})
    if not isinstance(tg, dict) or not isinstance(v, dict):
        raise _Bad('target and value must be objects', 'object target and value')
    if t not in CHANGE_TYPES:
        raise _Bad(f'unknown change type {t}', 'a known change type')
    if t == 'unresolved':
        return
    if t == 'no_change':
        reason = v.get('reason')
        if tg or not isinstance(reason, str) or not reason.strip() or c.get('drawingDisagrees'):
            raise _Bad('no_change needs an empty target and a reason with no drawing conflict', 'a confirmed match')
        return
    if t in ('set_connection', 'set_tag', 'set_field') or (t == 'add_flag' and 'entity' in tg):
        _entity(o, tg.get('entity'))
    if t == 'set_connection':
        for i in _strs(v.get('add', []), 'add') + _strs(v.get('remove', []), 'remove'):
            _entity(o, i)
    elif t == 'set_tag':
        if not isinstance(v.get('tag'), str) or not v['tag']:
            raise _Bad('set_tag needs a tag', 'a tag')
    elif t == 'set_field':
        if v.get('field') not in ENTITY_FIELDS:
            raise _Bad(f"unknown field {v.get('field')} for set_field", 'a supported field')
        if not isinstance(v.get('value'), str):
            raise _Bad(f"set_field field {v['field']} needs a string value", 'a string value')
        if v['field'] == 'attribute' and not v.get('key'):
            raise _Bad('set_field attribute needs a key', 'an attribute key')
    elif t == 'add_flag':
        if 'entity' not in tg:
            _node(o, tg.get('node'))
        if not v.get('text'):
            raise _Bad('add_flag needs text', 'flag text')
    elif t == 'move_to_node':
        ents = _strs(tg.get('entities'), 'entities')
        for i in ents:
            _entity(o, i)
        _node(o, v.get('node'))
        moving = set(ents)
        for n in o['nodes']['nodes']:
            if n['localId'] != v['node'] and n['entityIds'] and not set(n['entityIds']) - moving:
                raise _Bad(f"moving these would leave node {n['localId']} empty", 'keep one entity per node')
    elif t == 'set_node_value':
        n = _node(o, tg.get('node'))
        f = v.get('field')
        if f not in NODE_FIELDS:
            raise _Bad(f'unknown field {f} for set_node_value', 'a supported field')
        if f == 'levelSetpoints':
            _validate_level_setpoints(v.get('value'))
            return
        if not isinstance(v.get('value'), str) or not v.get('source'):
            raise _Bad(f'set_node_value field {f} needs a string value and a source', 'a supported field')
        if f == 'reliefSetPressure' and not any(r.get('tag') == v.get('key') for r in n.get('reliefDevices', [])):
            raise _Bad(f"relief device {v.get('key')} is not in node {n['localId']}", 'a relief device tag')
        if f in ('boundaryFrom', 'boundaryTo') and v.get('key') and \
                not any(b.get('tag') == v['key'] for b in n.get(f, [])):
            raise _Bad(f"{f} has no item {v['key']}", 'an existing boundary tag')
    elif t in ('set_interlock', 'add_interlock'):
        ref = tg.get('ref')
        if not isinstance(ref, str) or not ref or not _drawn_ref(o, ref):
            raise _Bad(f'interlock {ref} is not drawn on the sheet', 'a drawn interlock ref')
        if t == 'add_interlock':
            if _row(o, ref):
                raise _Bad(f'interlock {ref} is already defined; use set_interlock', 'set_interlock')
            for k in ('causeTags', 'finalElementTags'):
                _strs(v.get(k, []), k)
        else:
            if not _row(o, ref):
                raise _Bad(f'interlock {ref} has no row to change; use add_interlock', 'add_interlock')
            if v.get('field') not in INTERLOCK_FIELDS:
                raise _Bad(f"unknown field {v.get('field')} for set_interlock", 'a supported field')
            if v['field'] in ('causeTags', 'finalElementTags'):
                _strs(v.get('value'), v['field'])
            elif not isinstance(v.get('value'), str):
                raise _Bad(f"set_interlock {v['field']} needs a string value", 'a string value')
    elif t == 'set_node_interlocks':
        _node(o, tg.get('node'))
        for r in _strs(v.get('add', []), 'add'):
            if not _drawn_ref(o, r) and not _row(o, r):
                raise _Bad(f'interlock {r} does not exist', 'a real interlock ref')
        _strs(v.get('remove', []), 'remove')


def check_change(change: dict, outputs: dict) -> Change:
    if not isinstance(change, dict):
        return {'id': '', 'itemId': '', 'type': 'unresolved', 'target': {},
                'value': {'reason': 'change is not an object', 'needed': 'a change object'}, 'invalid': True}
    try:
        _validate(change, outputs)
        return Change(**change)
    except _Bad as e:
        return {**change, 'type': 'unresolved', 'target': {},
                'value': {'reason': e.reason, 'needed': e.needed}, 'invalid': True}  # invalid: a validation failure, not the model's own unresolved


def _dedup(xs):
    return list(dict.fromkeys(xs))


def apply_change(outputs: dict, change: Change) -> dict:
    o = copy.deepcopy(outputs)
    t, tg, v = change['type'], change.get('target') or {}, change.get('value') or {}
    if t in READ_ONLY_TYPES:
        return o
    if t == 'set_connection':
        e = _entity(o, tg['entity'])
        keep = [x for x in e.get('connectsTo', []) if x not in v.get('remove', [])]
        e['connectsTo'] = _dedup(keep + v.get('add', []))
    elif t == 'set_tag':
        if v['tag'].lower() != 'as printed':
            _entity(o, tg['entity'])['tag'] = v['tag']
    elif t == 'set_field':
        e = _entity(o, tg['entity'])
        if v['field'] == 'attribute':
            attrs = e.setdefault('attributes', [])
            hit = next((a for a in attrs if a['key'] == v['key']), None)
            if hit:
                hit['value'] = v['value']
            else:
                attrs.append({'key': v['key'], 'value': v['value']})
        else:
            e[v['field']] = v['value']
    elif t == 'add_flag':
        if 'entity' in tg:
            _entity(o, tg['entity']).setdefault('attributes', []).append(
                {'key': 'reviewFlag', 'value': v['text']})
        else:
            n = _node(o, tg['node'])
            o['nodes'].setdefault('consistencyFindings', []).append(
                {'check': 'other', 'interlockRefs': [], 'tags': [], 'detail': v['text'], 'node': n['localId']})
    elif t == 'move_to_node':
        moving = set(tg['entities'])
        for n in o['nodes']['nodes']:
            n['entityIds'] = [i for i in n['entityIds'] if i not in moving]
        _node(o, v['node'])['entityIds'] += [i for i in tg['entities']]
    elif t == 'set_node_value':
        _apply_node_value(_node(o, tg['node']), v)
    elif t == 'add_interlock':
        o['interlocks']['interlocks'].append({
            'ref': tg['ref'], 'mode': None, 'kind': v.get('kind'), 'text': v.get('text'),
            'causeTags': v.get('causeTags', []), 'finalElementTags': v.get('finalElementTags', []),
            'requiredStates': [], 'markedRevised': False, 'unverified': False,
            'unverifiedReason': '', 'source': 'reviewer'})
    elif t == 'set_interlock':
        _row(o, tg['ref'])[v['field']] = v['value']
    elif t == 'set_node_interlocks':
        n = _node(o, tg['node'])
        n['interlockRefs'] = _dedup([r for r in n.get('interlockRefs', []) if r not in v.get('remove', [])]
                                    + v.get('add', []))
    return o


def _apply_node_value(n: dict, v: dict[str, Any]):
    f, val = v['field'], v['value']
    if f == 'levelSetpoints':
        by_key = {_setpoint_key(entry): entry for entry in n.get(f, [])}
        by_key.update((_setpoint_key(entry), copy.deepcopy(entry)) for entry in val)
        n[f] = list(by_key.values())
        return
    src = v['source']
    if f == 'designIntent':
        n[f] = val
    elif f.startswith('designConditions.'):
        name = f.split('.', 1)[1]
        dc = n.setdefault('designConditions', {})
        dc[name] = val
        dc['source'] = (dc.get('source') or '') + f'; {name}: {src}'
    elif f == 'reliefSetPressure':
        next(r for r in n['reliefDevices'] if r['tag'] == v['key'])['setPressure'] = val
    else:
        items = n.setdefault(f, [])
        old = next((b for b in items if b.get('tag') == v.get('key')), None) if v.get('key') else None
        if old:
            old.update(tag=val, note=src)
        else:
            items.append({'tag': val, 'kind': 'other', 'note': src})


def _canon(x):
    if isinstance(x, str):
        return x.strip().lower()
    if isinstance(x, dict):
        return {k: _canon(v) for k, v in x.items()}
    if isinstance(x, list):
        return sorted((_canon(i) for i in x), key=json.dumps)
    return x


def signature(change: dict) -> str:
    """What a proposal does, ignoring case, spacing, key and list order: two reworded asks for the same edit match."""
    value = None if change['type'] == 'add_flag' else _canon(change.get('value') or {})  # shortcut: a flag's text is not compared, so a reworded flag on the same target is a repeat; upgrade if a different flag on one target must pass
    return json.dumps([change['type'], _canon(change.get('target') or {}), value], sort_keys=True)


def touched(change: dict) -> set[str]:
    out: set[str] = set()
    for part in (change.get('target'), change.get('value')):
        for k, x in (part.items() if isinstance(part, dict) else ()):
            if k in ('entity', 'node', 'ref') and isinstance(x, str):
                out.add(x)
            elif k in ('entities', 'add', 'remove') and isinstance(x, list):
                out.update(i for i in x if isinstance(i, str))
    return out
