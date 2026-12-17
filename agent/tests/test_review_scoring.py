"""The e2e suite's scripted accepted changes (scenarios 1 and 3) must not make DG-004 score worse
against the hand-checked answer key in data/eval/ (read-only; skipped when absent)."""
import copy
import importlib.util
import shutil
import sys

import pytest

from .conftest import REPO_ROOT
from hazop_agent.harness.import_job import import_run
from hazop_agent.pipeline import jobs
from hazop_agent.review import effective, fixup, store
from hazop_agent.review.changes import check_change
from hazop_agent.review.ids import IdMap
from hazop_agent.review.questions import open_questions

EVAL = REPO_ROOT / 'data' / 'eval'
KEY = EVAL / 'HW037-350-E-PR-DG-004'
RUN = KEY / 'runs' / 'B-20261130T055040Z'
U = {'id': 'local-reviewer', 'name': 'Reviewer'}


def _load(name, path):
    if not path.exists():
        pytest.skip(f'{path} is absent')  # reason: data/eval is team data, not in git; constraints say skip, never fail
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def scorers(monkeypatch):
    monkeypatch.syspath_prepend(str(EVAL))  # score_nodes imports score_step1 by name
    yield _load('score_step1', EVAL / 'score_step1.py'), EVAL
    sys.modules.pop('score_step1', None)


@pytest.fixture
def job(jobs_dir, tmp_path):
    if not (RUN / 'output' / 'nodes.json').exists() or not (KEY / 'lines.csv').exists():
        pytest.skip('saved DG-004 harness run or its answer key is absent')  # reason: data/ is not in git
    run = tmp_path / RUN.name
    for sub in ('input', 'output'):
        shutil.copytree(RUN / sub, run / sub)
    for n in ('step1.json', 'step1-network.json', 'step3.json', 'sheet.json', 'run.json'):
        shutil.copy(RUN / n, run / n)
    return import_run(run)


def accept_scripted(job):
    """Accepts scenario 1's and scenario 3's recorded changes through the review store, then refreshes."""
    fixtures = _load('setup_fixtures', REPO_ROOT / 'e2e' / 'setup_fixtures.py')
    questions = open_questions(job)
    store.seed_items(job, questions)
    text = {q['id']: q['question'] for q in questions}
    s3 = fixtures.SCRIPT['scenario3']  # script.json ids must still name the same questions the e2e scenarios mean
    assert 'transfer rate' in text[s3['acceptItem']] and 'FA-004' in text[s3['rejectItem']], text
    store.add_comment(job, fixtures.SCRIPT['scenario1']['comment'], [], None, U)  # C1
    accepted = fixtures.scenario1_changes() + [c for c in fixtures.scenario3_changes()
                                               if c['itemId'] == fixtures.SCRIPT['scenario3']['acceptItem']]
    m = IdMap.from_step1(jobs.read_effective(job, 'step1'), jobs.read_effective(job, 'step3'))
    for raw in accepted:
        raw = {**raw, 'target': fixup._dict(raw['target']), 'value': fixup._dict(raw['value'])}
        checked = check_change(raw, effective.effective_outputs(job))
        assert checked['type'] != 'unresolved', checked['value']
        card = store.add_card(job, fixup.make_card(job, checked, m))
        store.decide(job, card['id'], 'accept', U)
        effective.record_fingerprint(job, card['id'])
    effective.refresh(job)
    return len(accepted)


def headline(report):
    """Per category found/precision/recall, plus line ends that reach the right item."""
    out = {f'{cat}.{k}': c[k] for cat, c in report['categories'].items() for k in ('found', 'precision', 'recall')}
    out['connections.endsFound'] = report['connections']['endsFound']
    return out


def test_scripted_changes_do_not_lower_step1_score(job, scorers):
    score_step1, _ = scorers
    base = headline(score_step1.score(copy.deepcopy(jobs.read_effective(job, 'step1')), KEY))
    assert accept_scripted(job) == 3
    assert jobs.has_artifact(job, 'step1-reviewed')
    after = headline(score_step1.score(copy.deepcopy(jobs.read_effective(job, 'step1')), KEY))
    worse = {k: (base[k], after[k]) for k in base if (after[k] or 0) < (base[k] or 0)}
    assert not worse, f'scores fell (base, after): {worse}'


def test_scripted_changes_do_not_lower_node_score(job, scorers):
    if not (KEY / 'nodes.csv').exists():
        pytest.skip('DG-004 has no node answer key (data/eval/HW037-350-E-PR-DG-004/nodes.csv), so score_nodes cannot run')  # reason: ruling 4, no nodes key for DG-004
    score_nodes = _load('score_nodes', EVAL / 'score_nodes.py')
    base = score_nodes.score_nodes(jobs.read_effective(job, 'step1'), jobs.read_effective(job, 'step3'), KEY)
    accept_scripted(job)
    after = score_nodes.score_nodes(jobs.read_effective(job, 'step1'), jobs.read_effective(job, 'step3'), KEY)
    assert after >= base
