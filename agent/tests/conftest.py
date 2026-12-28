import shutil
from pathlib import Path

import pytest

AGENT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_ROOT.parent
SERVER_JOBS = REPO_ROOT / 'data' / 'jobs'  # the real jobs, for tests that replay them
FIXTURE_PDF = Path(__file__).parent / 'fixtures' / 'pid-sample.pdf'


TEST_TENANT = 'test-tenant'


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """An isolated PIPELINE_JOBS_DIR (the data directory), so tests never touch data/jobs."""
    d = tmp_path / 'data'
    d.mkdir()
    monkeypatch.setenv('PIPELINE_JOBS_DIR', str(d))
    monkeypatch.delenv('HAZOP_DB', raising=False)  # never touch the team's worksheet database
    return d


@pytest.fixture
def jobs_dir(data_dir):
    """The test organisation's folder (what jobs.jobs_root() returns), with that organisation
    set for the test, as signing in sets it for a request."""
    from hazop_agent import tenancy
    d = data_dir / 'tenants' / TEST_TENANT
    d.mkdir(parents=True)
    with tenancy.acting_for(TEST_TENANT):
        yield d


def _real_job(job_id):
    """A real job in data/jobs: at the top (before organisations had folders) or in an organisation's folder."""
    for src in (SERVER_JOBS / job_id, *sorted(SERVER_JOBS.glob(f'tenants/*/{job_id}'))):
        if src.is_dir():
            return src
    return None


def copy_job(job_id, dest_root, extra=None):
    """Copies a real job from data/jobs into a test jobs dir."""
    src = _real_job(job_id)
    if src is None:
        pytest.skip(f'{job_id} not present in data/jobs')
    shutil.copytree(src, dest_root / job_id)
    for name, path in (extra or {}).items():
        shutil.copy(path, dest_root / job_id / name)
    return dest_root / job_id


def user_as(role, tenant_id=TEST_TENANT):
    return {'id': f'test-{role}', 'tenant_id': tenant_id, 'tenant_name': 'Test Org', 'email': f'{role}@example.com', 'name': role.title(), 'role': role}


def add_test_user(user):
    """Puts a user_as(...) user (and its organisation) in the accounts database, for routes that look users up."""
    from hazop_agent.auth import _connect
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO tenants (id, name, created_at) VALUES (?, ?, 'now')", (user['tenant_id'], user['tenant_name']))
        conn.execute("INSERT OR IGNORE INTO users (id, tenant_id, email, name, role, password_hash, created_at) VALUES (?,?,?,?,?,'x','now')",
                     (user['id'], user['tenant_id'], user['email'], user['name'], user['role']))


@pytest.fixture(autouse=True)
def accounts_db(tmp_path, monkeypatch):
    """Every test gets its own accounts database, so none ever writes data/jobs/accounts.sqlite3."""
    monkeypatch.setenv('ACCOUNTS_DB', str(tmp_path / 'accounts.sqlite3'))
    # Never push a test's data to the client. Set, not removed: the CLI's load of agent/.env would fill in a missing one.
    monkeypatch.setenv('GRASIM_BASE_URL', '')


@pytest.fixture(autouse=True)
def no_grasim_people():
    """What grasim/accounts.py keeps in memory about Grasim people never carries over between tests."""
    from hazop_agent.grasim import accounts
    for cache in (accounts._checked, accounts._tokens, accounts._owners):
        cache.clear()


@pytest.fixture(autouse=True)
def admin_user():
    """Every request is signed in as an admin, so tests of the routes don't each log in.
    test_roles.py swaps the role; test_auth.py overrides this fixture to test the real thing."""
    from hazop_agent.auth import current_user
    from hazop_agent.server import app
    app.dependency_overrides[current_user] = lambda: user_as('admin')
    yield
    app.dependency_overrides.pop(current_user, None)
