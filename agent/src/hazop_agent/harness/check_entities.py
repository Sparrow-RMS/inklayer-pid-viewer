"""Checks a harness run's output/entities.json and lists what to fix. Exit code 1 when there are errors.

    python -m hazop_agent.harness.check_entities <run_dir>

The agent runs it through kit/check.py. Tags are compared with step 1's own rules
(normalize_tag, TAG_PATTERN, LINE_NUMBER_PATTERN), so a connection the check accepts is one
step 1 can resolve when it assembles the answer.
"""
import json
import sys
from pathlib import Path

from ..pipeline.step1.extract import looks_like_tag, normalize_tag

CATEGORIES = {'equipment', 'instrument', 'valve', 'line', 'fitting', 'connector', 'note', 'label',
              'equipment_list_row', 'interlock_ref'}
FIELDS = ('id', 'category', 'tag', 'type', 'description', 'attributes', 'textAnchorIds', 'symbolBbox',
          'routes', 'connectsTo', 'confidence')


def check(out, text_items):
    """(summary line, errors, warnings) for one entities.json document. Pure."""
    errors, warnings = [], []
    texts = {t['id']: t for t in text_items}
    if not isinstance(out.get('drawingMeta'), dict):
        errors.append('drawingMeta missing')
    entities = out.get('entities')
    if not isinstance(entities, list) or not entities:
        return 'entities missing or empty', ['entities missing or empty'], []

    ids, tags, claimed = set(), {}, {}
    for e in entities:
        eid = e.get('id')
        missing = [f for f in FIELDS if f not in e]
        if missing:
            errors.append(f'{eid}: missing fields {missing}')
        if eid in ids:
            errors.append(f'{eid}: duplicate id')
        ids.add(eid)
        if e.get('category') not in CATEGORIES:
            errors.append(f'{eid}: category {e.get("category")!r} not one of {sorted(CATEGORIES)}')
        b = e.get('symbolBbox') or {}
        if not all(isinstance(b.get(k), (int, float)) and 0 <= b[k] <= 1 for k in ('x', 'y', 'width', 'height')):
            errors.append(f'{eid}: symbolBbox must have x, y, width, height as page fractions')
        for t in e.get('textAnchorIds') or []:
            if t not in texts:
                errors.append(f'{eid}: textAnchorId {t} does not exist')
            elif t in claimed:
                errors.append(f'{eid}: text {t} ({texts[t]["str"]!r}) already anchored by {claimed[t]}')
            else:
                claimed[t] = eid
        if e.get('tag'):
            tags.setdefault(normalize_tag(str(e['tag'])), []).append(eid)
        if e.get('category') == 'line':
            points = {(round(p.get('x', 0), 3), round(p.get('y', 0), 3)) for r in e.get('routes') or [] for p in r if isinstance(p, dict)}
            if len(points) < 2:
                errors.append(f'{eid} {e.get("tag") or ""}: line needs a route of at least two distinct points along the pipe')
            if not e.get('connectsTo'):
                errors.append(f'{eid} {e.get("tag") or ""}: line connects to nothing; say what is at each end')
        elif e.get('category') in ('equipment', 'valve', 'fitting') and not e.get('connectsTo'):
            warnings.append(f'{eid} {e.get("tag") or e.get("type")}: {e.get("category")} connects to nothing')

    for e in entities:
        for ref in e.get('connectsTo') or []:
            if ref not in ids and normalize_tag(str(ref)) not in tags:
                warnings.append(f'{e.get("id")}: connectsTo {ref!r} matches no entity id or tag (use the id; it will be dropped)')
    for key, owners in tags.items():
        if len(owners) > 1:
            warnings.append(f'tag {key} used by {owners} (fine for repeated interlock numbers, otherwise a duplicate)')

    unclaimed = [t for t in texts.values() if t['id'] not in claimed and looks_like_tag(t['str'])]
    for t in unclaimed:
        warnings.append(f'tag-like text {t["id"]} {t["str"]!r} at ({t["bbox"]["x"]:.3f}, {t["bbox"]["y"]:.3f}) is not anchored by any entity')

    untagged = sum(1 for e in entities if not e.get('tag') and e.get('category') in ('valve', 'fitting', 'interlock_ref', 'equipment'))
    summary = (f'{len(entities)} entities, {len(claimed)} text items anchored, {len(unclaimed)} tag-like texts unanchored, '
               f'{sum(1 for e in entities if e.get("connectsTo"))} with connections, {untagged} untagged symbols')
    return summary, errors, warnings


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.exit('usage: python -m hazop_agent.harness.check_entities <run_dir>')
    run_dir = Path(argv[0])
    try:
        out = json.loads((run_dir / 'output' / 'entities.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as err:
        sys.exit(f'ERROR output/entities.json unreadable: {err}')
    text_items = json.loads((run_dir / 'input' / 'text_items.json').read_text(encoding='utf-8'))
    summary, errors, warnings = check(out, text_items)
    print(summary)
    for m in errors:
        print('ERROR', m)
    for m in warnings:
        print('WARN ', m)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
