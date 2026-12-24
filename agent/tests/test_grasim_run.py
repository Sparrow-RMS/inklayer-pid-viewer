"""POST /agent/run?hazopId=: the run links the drawing, so its result is pushed with no other call."""
import pytest
from fastapi.testclient import TestClient

from hazop_agent import auth, node_identity, server, worksheets
from hazop_agent.grasim import accounts, sync
from hazop_agent.grasim.client import GrasimError, SignInNeeded
from hazop_agent.pipeline import jobs

from .conftest import TEST_TENANT
from .fake_grasim import FakeGrasim
from .test_edits_and_chat import _node
from .test_grasim_sync import STEP1
from .test_run_queue import _rows, fresh_queue, lines, pdf  # noqa: F401 (fresh_queue is autouse)

client = TestClient(server.app)
JOB = jobs.job_id_for('a1.pdf', pdf('a1'))
G = f'/agent/grasim/studies/{JOB}'


class Graph:
    """Saves two nodes like a real run, unless told to fail; remembers what the status said while it ran."""
    def __init__(self):
        self.runs, self.seen, self.fails = [], [], False

    async def astream(self, payload, config, stream_mode):
        job_id = config['configurable']['thread_id']
        self.runs.append(job_id)
        self.seen.append(sync.status(job_id))
        if self.fails:
            yield 'values', {'failure': 'no model'}
            return
        jobs.ensure_job(job_id, fileName='a1.pdf')
        jobs.stash_source(job_id, pdf('a1'))  # as the real graph does: the P&ID is attached when the run ends
        jobs.write_artifact(job_id, 'step1', STEP1)
        node_identity.assign_node_uuids(job_id, {'pages': [{'pageIndex': 0, 'nodes': [_node(1, ['a']), _node(2, ['b'])]}]}, step1=STEP1,
                                        publish=lambda d: jobs.write_artifact(job_id, 'step3', d))
        yield 'values', {'job_id': job_id, 'file_name': 'a1.pdf', 'step3': {'pages': []}, 'issues': []}


@pytest.fixture
def graph(fresh_queue, monkeypatch):
    fake = Graph()
    monkeypatch.setattr(server, 'graph', fake)
    return fake


@pytest.fixture
def fake(jobs_dir, monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.example/api')
    grasim = FakeGrasim()
    monkeypatch.setattr(accounts, 'client_for', lambda user_id: grasim)
    monkeypatch.setattr(sync._pool, 'submit', lambda run, *args: run(*args))  # at once, in this thread
    return grasim


def run(hazop=7, name='a1'):
    return client.post('/agent/run', params={'fileName': f'{name}.pdf', **({'hazopId': hazop} if hazop else {})}, content=pdf(name))


def accept_all():
    nodes = f'/agent/hazop/studies/{JOB}/nodes'
    for node in worksheets._current_nodes(JOB):
        assert client.put(f"{nodes}/{node['nodeUuid']}/status", json={'status': 'accepted'}).status_code == 200


def test_a_run_with_a_hazop_is_linked_at_once_and_pushed_when_it_ends(fake, graph):
    assert lines(run())[-1]['type'] == 'result'
    (during,) = graph.seen
    assert (during['linked'], during['state'], during['hazop']['id']) == (True, 'waiting', 7)
    status = client.get(G).json()
    assert (status['state'], status['hazop']['id']) == ('synced', 7) and fake.rows['node'] == {}  # none accepted yet
    accept_all()
    assert len(fake.rows['node']) == 2


def test_a_linked_drawing_without_results_yet_is_waiting_and_can_be_linked_again(fake, graph):
    graph.fails = True
    assert lines(run())[-1]['type'] == 'error'
    assert jobs.read_manifest(JOB) == {} and client.get(G).json()['state'] == 'waiting'
    for hazop in (7, 8):  # nothing was sent, so a wrong choice can still be changed
        r = client.put(f'{G}/link', json={'hazopId': hazop})
        assert r.status_code == 200 and (r.json()['state'], r.json()['hazop']['id']) == ('waiting', hazop)
    assert client.post(f'{G}/sync').json()['state'] == 'waiting' and fake.rows['node'] == {}


@pytest.mark.parametrize('why, code', [('published', 409), ('no revision', 409), ('taken', 409), ('moved', 409), ('sign-in', 502)])
def test_a_refused_hazop_stops_the_run_before_any_work(fake, graph, why, code):
    if why == 'published':
        fake.revision['status'] = 'Published'
    if why == 'no revision':
        fake.detail = lambda hazop_id: {'id': hazop_id, 'currentRevisionDetail': None}
    if why == 'taken':
        lines(run(name='other'))
    if why == 'moved':
        lines(run(hazop=8))
    if why == 'sign-in':
        fake.fail['get', 'detail'] = SignInNeeded()
    before, linked = list(graph.runs), client.get(G).json()
    assert run().status_code == code
    assert graph.runs == before and _rows() == [] and client.get(G).json() == linked


def test_a_replay_is_pushed_even_if_the_browser_leaves_at_once(fake, graph, monkeypatch):
    lines(run(hazop=None))
    assert client.get(G).json()['state'] == 'unlinked'

    async def gone(*args):
        return
        yield
    monkeypatch.setattr(server, '_replay', gone)
    assert run().status_code == 200
    assert client.get(G).json()['state'] == 'synced' and fake.rows['node'] == {}
    accept_all()
    assert len(fake.rows['node']) == 2


def test_a_run_refused_at_the_run_limit_leaves_no_link(fake, graph):
    with auth._connect() as conn:
        conn.execute("INSERT INTO tenants (id, name, created_at, run_limit) VALUES (?, 'Test Org', '2026-01-01', 0)", (TEST_TENANT,))
    assert run().status_code == 429
    assert client.get(G).json()['state'] == 'unlinked'


def test_with_grasim_off_the_hazop_is_ignored(fake, graph, monkeypatch):
    monkeypatch.delenv('GRASIM_BASE_URL')
    fake.fail['get', 'detail'] = GrasimError('never asked')
    assert lines(run())[-1]['type'] == 'result'
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.example/api')
    assert client.get(G).json()['state'] == 'unlinked'
