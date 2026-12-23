"""Our nodes and worksheet tree -> the rows Grasim should hold. Pure: no database, no HTTP."""
from dataclasses import dataclass, field
from datetime import timedelta

from ..pipeline.edits import _split_label
from .assumptions import GUIDEWORD_ALIASES, PLACEHOLDER_DAYS, TEXT_LIMIT

NOT_CREDIBLE = 'not credible:'
# What a person can enter on a recommendation beside its text.
ENTERED = ('owner', 'targetDate', 'responsibleUserId', 'residualSeverity', 'residualProbability')


@dataclass
class Row:
    kind: str
    our_id: str
    parent: str | None  # our_id of the row it sits under; None for a node
    label: str
    body: dict | None = None
    held: str = ''      # why Grasim cannot take it; then body is None
    soft: frozenset = field(default_factory=frozenset)  # placeholders: never overwrite what someone put there in Grasim
    note: str = ''      # to list although the row is sent


def _clean(text):
    return ' '.join((text or '').split())


def _row(kind, our_id, parent, label, body, required=(), soft=()):
    for name in required:
        if not body.get(name):
            return Row(kind, our_id, parent, label, held=f'{name} is empty')
    for name in ('description', 'designIntent', 'deviation', 'remarks'):
        if len(body.get(name) or '') > TEXT_LIMIT:
            return Row(kind, our_id, parent, label, held=f'{name} is longer than {TEXT_LIMIT} characters')
    return Row(kind, our_id, parent, label, body, soft=frozenset(soft))


def catalogue(parameters):
    """GET /hazop/parameters -> {name: (id, {guide word: id})}, names casefolded."""
    return {_clean(p['name']).casefold(): (p['id'], {_clean(g['name']).casefold(): g['id'] for g in p.get('hazopGuidewords') or []})
            for p in parameters}


def rows(nodes, tree, known, sent, today):
    """Parents before children. known: catalogue(). sent: {(kind, our_id): the body last sent}."""
    out = []
    uuids = {n.get('nodeUuid') for n in nodes} - {None}
    for n in nodes:
        number, name = _split_label(n['label'])
        if not n.get('nodeUuid'):
            out.append(Row('node', n['id'], None, n['label'], held='the node has no lasting identity; run the Workflow again'))
            continue
        out.append(_row('node', n['nodeUuid'], None, n['label'], {
            'nodeNumber': number or None, 'description': name.strip(), 'designIntent': ((n.get('hazop') or {}).get('designIntent') or '').strip()},
            required=('description', 'designIntent')))
    for d in tree:
        out += _deviation(d, uuids, known, sent, today)
    return out


def _deviation(d, uuids, known, sent, today):
    text, owner = d['deviation'].strip(), d['nodeUuid']
    label = text or f"{d['guideword']} {d['parameter']}".strip()
    reasons = [c['text'].strip() for c in d['causes']]
    nfh = bool(reasons) and all(r.lower().startswith(NOT_CREDIBLE) for r in reasons)
    # Also under a held deviation: a row missing from this list counts as deleted.
    below = [] if nfh else [row for c in d['causes'] for row in _cause(c, d['id'], sent, today)]

    def held(why):
        return [Row('deviation', d['id'], owner, label, held=why), *below]
    if not owner:
        return held('the row is not attached to a node')
    if owner not in uuids and ('node', owner) not in sent:
        return held('its node is not in the current breakdown')
    parameter_id, guidewords = known.get(_clean(d['parameter']).casefold(), (None, {}))
    if parameter_id is None:
        return held(f'Grasim has no parameter "{d["parameter"]}"')
    guideword = _clean(d['guideword']).casefold()
    if guideword not in guidewords:
        guideword = GUIDEWORD_ALIASES.get(guideword, guideword)
    if guideword and guideword not in guidewords:
        return held(f'Grasim has no guide word "{d["guideword"]}" for {d["parameter"]}')
    body = {'hazopParameterId': parameter_id, 'hazopGuidewordId': guidewords.get(guideword),
            'description': '\n'.join(reasons) if nfh else text or None, 'isNfh': nfh}
    if text:
        body['deviation'] = text
    return [_row('deviation', d['id'], owner, label, body), *below]


def _cause(c, deviation_id, sent, today):
    consequences, safeguards, rated, recommendations, seen = [], [], [], [], {}
    for i, q in enumerate(c['consequences'], 1):
        if _clean(q['text']):
            consequences.append(f"{i}. {_clean(q['text'])}")
        safeguards += [f"{i}.{j} {_clean(s['text'])}" for j, s in enumerate(q['safeguards'], 1) if _clean(s['text'])]
        if q['severity'] and q['likelihood']:
            rated.append((q['severity'] * q['likelihood'], q['severity'], q['likelihood']))
        for r in q['recommendations']:
            r, key = {**r, 'owner': r['owner'].strip()}, _clean(r['text']).casefold()
            # The draft repeats one under each consequence; each would raise its own CAPA, so one is sent, with what was
            # entered on any copy. A blank one is held, not merged: dropped means deleted.
            if key not in seen:
                differ = set()
                recommendations.append((r, differ))
                if key:
                    seen[key] = r, differ
                continue
            first, differ = seen[key]
            for name in ENTERED:
                if r[name] and not first[name]:
                    first[name] = r[name]
                elif r[name] and r[name] != first[name]:
                    differ.add(name)
    _, severity, likelihood = max(rated, default=(0, None, None))
    body = {'description': c['text'].strip(), 'consequences': '\n'.join(consequences) or None,
            'existingSafeguards': '\n'.join(safeguards) or None, 'severity': severity, 'probability': likelihood}
    rows_ = [_row('cause', c['id'], deviation_id, c['text'][:80], body, required=('description',))]
    for r, differ in recommendations:
        rows_.append(_recommendation(r, c['id'], severity, likelihood, sent, today))
        if differ:
            rows_[-1].note = f"it is repeated under its cause with different {', '.join(sorted(differ))}; the first one entered is sent"
    return rows_


def _recommendation(r, cause_id, severity, likelihood, sent, today):
    before = sent.get(('recommendation', r['id']), {})
    placeholders, body = {}, {'description': r['text'].strip()}
    if r['targetDate']:
        body['targetDate'] = f"{r['targetDate']}T00:00:00Z"
    else:  # the date of the first push is kept, or every sync would move it
        placeholders['targetDate'] = body['targetDate'] = before.get('targetDate') or f'{today + timedelta(days=PLACEHOLDER_DAYS)}T00:00:00Z'
    for name, entered, current in (('residualSeverity', r['residualSeverity'], severity), ('residualProbability', r['residualProbability'], likelihood)):
        if entered or current:
            body[name] = entered or current
            if not entered:
                placeholders[name] = current
    if r['responsibleUserId']:
        body['responsibleUserId'] = r['responsibleUserId']
    remarks = [f"Action by (as typed): {r['owner']}."] if r['owner'] else []
    if placeholders:
        remarks.append(f"Placeholder values, not entered by a person: {', '.join(placeholders)}.")
    if remarks:
        body['remarks'] = ' '.join(remarks)
    if before.get('remarks') and 'remarks' not in body:  # sent before and gone now: clear it in Grasim too
        body['remarks'] = None  # a responsible user cannot be cleared: Grasim's update takes no null there
    return _row('recommendation', r['id'], cause_id, r['text'][:80], body, required=('description',), soft=(*placeholders, 'remarks'))
