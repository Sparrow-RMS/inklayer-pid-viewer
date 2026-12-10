import json
import shutil

import pytest

from .conftest import REPO_ROOT
from hazop_agent.pipeline import jobs
from hazop_agent.review.rebuild import materialize, rebuild

RUN = REPO_ROOT / 'data' / 'eval' / 'HW037-350-E-PR-DG-004' / 'runs' / 'B-20261130T055040Z'


@pytest.fixture
def work(tmp_path):
    if not (RUN / 'output' / 'nodes.json').exists():
        pytest.skip('saved DG-004 harness run is absent')
    dest = tmp_path / 'work'
    shutil.copytree(RUN / 'input', dest / 'input')
    shutil.copytree(RUN / 'output', dest / 'output')
    return dest


def test_rebuild_matches_saved_run(work):
    saved = json.loads((RUN / 'step1.json').read_text(encoding='utf-8'))
    r = rebuild(work, 'HW037-350-E-PR-DG-004.pdf')
    assert r['step3']['totals']['nodes'] == 5
    assert r['step1']['totals']['entities'] == saved['totals']['entities']
    assert {'step1', 'network', 'sheet', 'step3', 'findings', 'errors'} <= set(r)


def test_rebuild_reports_new_error(work):
    p = work / 'output' / 'nodes.json'
    nodes = json.loads(p.read_text(encoding='utf-8'))
    nodes['nodes'][0]['entityIds'] = []
    p.write_text(json.dumps(nodes), encoding='utf-8')
    r = rebuild(work, 'HW037-350-E-PR-DG-004.pdf')
    assert r['errors'] > 0
    assert any(f['severity'] == 'error' and 'orphan' in f['text'] for f in r['findings'])


def test_materialize_copies_input_and_writes_outputs(jobs_dir, tmp_path):
    (jobs.harness_dir('j1') / 'input').mkdir(parents=True)
    (jobs.harness_dir('j1') / 'input' / 'drawing.pdf').write_bytes(b'pdf')
    dest = materialize('j1', {'entities': {'a': 1}, 'nodes': {'n': 2}}, tmp_path / 'out')
    assert (dest / 'input' / 'drawing.pdf').read_bytes() == b'pdf'
    assert json.loads((dest / 'output' / 'entities.json').read_text(encoding='utf-8')) == {'a': 1}
    assert json.loads((dest / 'output' / 'nodes.json').read_text(encoding='utf-8')) == {'n': 2}
