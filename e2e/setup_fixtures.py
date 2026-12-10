"""Builds the e2e fixtures under the tmp root: imported DG-004 jobs, recorded fix-up replies, manifest.

    setup_fixtures.py <tmp root> <saved run dir>

Run by e2e/global-setup.ts with the agent server's environment (PIPELINE_JOBS_DIR, HAZOP_DB, ...).
Reads the saved run; writes only under the tmp root. Exit 3: the saved run is absent (suite skips).
agent/tests/test_review_scoring.py imports the scripted changes from here (scenario1_changes, scenario3_changes).
"""
import json
import os
import shutil
import sys
from pathlib import Path

from hazop_agent.harness.import_job import import_run
from hazop_agent.pipeline import jobs
from hazop_agent.review import fixup, store
from hazop_agent.review.ids import IdMap
from hazop_agent.review.questions import open_questions
from hazop_agent.worksheets import db_path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = json.loads((REPO / 'e2e' / 'script.json').read_text(encoding='utf-8'))
RUN_FILES = ('step1.json', 'step1-network.json', 'step3.json', 'sheet.json', 'run.json')


# --- recorded replies: the fix-up schema's shape, {key, value} pairs with JSON-text values ---
def pairs(d):
    return [{'key': k, 'value': json.dumps(v)} for k, v in d.items()]


def change(item, type_, reason, target, value):
    return {'itemId': item, 'type': type_, 'reason': reason, 'evidence': 'reviewer answer', 'drawingDisagrees': False,
            'target': pairs(target), 'value': pairs(value)}


def scenario1_changes(s1=SCRIPT['scenario1']):
    return [
        change('D1', 'add_interlock', 'The reviewer defines I-01 as a high-level trip; XV-101 is drawn as XV-001 on TK-01.',
               {'ref': 'I-01'}, {'kind': 'trip', 'text': s1['answers']['D1'], 'causeTags': ['LI-001', 'LI-002'],
                                 'finalElementTags': ['XV-001']}),
        change('C1', 'add_flag', 'The reviewer says FA-004 is tagged on two tanks.', {'entity': 'tk01-fa4'},
               {'text': 'FA-004 is also tagged on TK-05; confirm the tag'}),
    ]


def _fa004_flag(item):
    return change(item, 'add_flag', 'The reviewer says the TK-05 FA-004 is mislabelled.', {'entity': 'tk05-e44'},
                  {'text': 'Mislabelled: FA-004 belongs to TK-01'})


def scenario3_changes(s3=SCRIPT['scenario3']):
    """Two real cards: the reviewer accepts one and rejects the other (script.json acceptItem/rejectItem)."""
    return [
        _fa004_flag(s3['rejectItem']),
        change(s3['acceptItem'], 'set_node_value', 'The reviewer gives the design transfer rate.', {'node': 'N1'},
               {'field': 'designIntent', 'value': s3['newIntent'], 'source': f"reviewer answer to {s3['acceptItem']}"}),
    ]


def scenario5_changes(n, s5=SCRIPT['scenario5']):
    return [change(s5['item'], 'unresolved', 'The answer does not say which drawn item carries the tag.', {},
                   {'reason': f'try {n}: the answer names no drawn item', 'needed': 'the entity that carries FA-005'})]


# --- "Comment on selection" rectangle (mirror of src/lib/selection.ts entitiesInRect) ---
def _overlaps(a, b):
    return a['x'] <= b['x'] + b['width'] and b['x'] <= a['x'] + a['width'] and \
        a['y'] <= b['y'] + b['height'] and b['y'] <= a['y'] + a['height']


def _seg_hits(p, q, r):
    dx, dy, t0, t1 = q['x'] - p['x'], q['y'] - p['y'], 0.0, 1.0
    for d, e in ((-dx, p['x'] - r['x']), (dx, r['x'] + r['width'] - p['x']),
                 (-dy, p['y'] - r['y']), (dy, r['y'] + r['height'] - p['y'])):
        if d == 0:
            if e < 0:
                return False
            continue
        t = e / d
        if d < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def in_rect(entities, r):
    return sorted(e['id'] for e in entities
                  if (e.get('bbox') and _overlaps(e['bbox'], r))
                  or any(_seg_hits(p, route[i + 1] if i + 1 < len(route) else p, r)
                         for route in (e.get('routes') or []) for i, p in enumerate(route)))


def grow(r, d):
    return {'x': r['x'] - d, 'y': r['y'] - d, 'width': r['width'] + 2 * d, 'height': r['height'] + 2 * d}


def comment_rect(job, agent_ids):
    """A rectangle around these entities whose hit set doesn't change when the drawn box is a few px off."""
    step1 = jobs.read_effective(job, 'step1')
    ents = step1['pages'][0]['entities']
    m = IdMap.from_step1(step1, jobs.read_effective(job, 'step3'))
    boxes = [e['bbox'] for e in ents if e['id'] in {m.entity_to_pipeline(a) for a in agent_ids}]
    x0, y0 = min(b['x'] for b in boxes), min(b['y'] for b in boxes)
    x1, y1 = max(b['x'] + b['width'] for b in boxes), max(b['y'] + b['height'] for b in boxes)
    base = {'x': x0, 'y': y0, 'width': x1 - x0, 'height': y1 - y0}
    for pad in (0.002, 0.004, 0.006, 0.008, 0.01, 0.012, 0.015, 0.02):
        r = grow(base, pad)
        hits = in_rect(ents, r)
        if in_rect(ents, grow(r, 0.004)) == hits == in_rect(ents, grow(r, -0.004)):
            return r, hits
    raise SystemExit(f'no stable selection rectangle around {agent_ids}')


def main(tmp, saved):
    if not (saved / 'output' / 'nodes.json').exists():
        print(f'saved DG-004 harness run is absent: {saved}')
        sys.exit(3)

    # Safety proof: what the agent server (same environment) resolves, and that none of it is in data/.
    data = (REPO / 'data').resolve()
    for name, p in (('jobs_root()', jobs.jobs_root()), ('db_path()', db_path()),
                    ('REVIEW_REPLAY_DIR', Path(os.environ['REVIEW_REPLAY_DIR']))):
        p = p.resolve()
        print(f'{name} = {p}')
        assert p.is_relative_to(tmp) and not p.is_relative_to(data), f'{name} {p} is not under {tmp}'
    print(f"OPENAI_API_KEY set and empty: {os.environ.get('OPENAI_API_KEY') == ''}")
    print(f"HARNESS_COMMAND = {os.environ.get('HARNESS_COMMAND')}")

    def copy_run(stamp):
        run = tmp / 'run' / f'B-{stamp}'
        for sub in ('input', 'output', 'trace'):
            shutil.copytree(saved / sub, run / sub)
        for n in RUN_FILES:
            shutil.copy(saved / n, run / n)
        return run

    def seeded(job):
        store.seed_items(job, open_questions(job))
        return store.load(job)['items']

    def reply(items, changes, what):
        k = fixup.batch_key(items)
        (tmp / 'replies' / f'{k}.json').write_text(json.dumps({'changes': changes}, indent=1), encoding='utf-8')
        print(f'reply {k}.json: {what}')

    def answered(item, answer):
        return {**item, 'answer': answer}

    job_a = import_run(copy_run('20261130T055040Z'))  # scenarios 1, 4, 5; this folder is also HARNESS_COMMAND's saved run
    job_b = import_run(copy_run('20261130T000001Z'))  # scenario 3: a fresh review of its own
    job_done = import_run(copy_run('20261130T000000Z'))  # scenario 2
    pdf = tmp / 'run' / 'B-20261130T055040Z' / 'input' / 'drawing.pdf'
    pdf_study_id = jobs.job_id_for('drawing.pdf', pdf.read_bytes())
    for j in (job_a, job_b, job_done):
        assert j.startswith(f'{pdf_study_id}-h'), j
        print(f'imported {j}')

    seeded(job_done)
    state = store.load(job_done)
    for item in state['items'].values():
        item['status'] = 'resolved'
    store.save(job_done, state)
    print(f"{job_done}: {len(state['items'])} items, all resolved")

    # Scenario 1: D1's answer + a pinned comment (C1) on the TK-01 vents.
    s1 = SCRIPT['scenario1']
    items = seeded(job_a)
    rect, hits = comment_rect(job_a, s1['commentAround'])
    batch = [answered(items[i], a) for i, a in s1['answers'].items()]
    batch.append({'id': 'C1', 'answer': '', 'text': s1['comment'], 'entityIds': hits})
    reply(batch, scenario1_changes(), 'scenario 1 (D1 + C1)')

    # Scenario 3: every question answered.
    s3 = SCRIPT['scenario3']
    batch = [answered(i, s3['answers'].get(i['id'], s3['defaultAnswer'])) for i in seeded(job_b).values()]
    reply(batch, scenario3_changes(), f'scenario 3 ({len(batch)} items)')

    # Scenario 4: one answer on job A (scenario 1's items are 'sent' by then, so not in the batch).
    s4 = SCRIPT['scenario4']['answers']
    batch = [answered(items[i], a) for i, a in s4.items()]
    reply(batch, [_fa004_flag(i) for i in s4], f'scenario 4 ({", ".join(s4)})')

    # Scenario 5: three tries on one item, each reply unresolved.
    s5 = SCRIPT['scenario5']
    for n, answer in enumerate(s5['tries'], 1):
        reply([answered(items[s5['item']], answer)], scenario5_changes(n), f'scenario 5 try {n}')

    (tmp / 'manifest.json').write_text(json.dumps({
        'jobA': job_a, 'jobB': job_b, 'jobDone': job_done, 'pdfPath': str(pdf), 'pdfStudyId': pdf_study_id,
        'commentEntityIds': hits, 'commentRect': rect}, indent=1), encoding='utf-8')
    print(f'comment rectangle {rect} selects {len(hits)} entities')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
