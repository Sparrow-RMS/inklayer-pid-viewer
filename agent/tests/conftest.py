import shutil
from pathlib import Path

import pytest

AGENT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_ROOT.parent
SERVER_JOBS = REPO_ROOT / 'data' / 'jobs'  # the real jobs, for tests that replay them
FIXTURE_PDF = Path(__file__).parent / 'fixtures' / 'pid-sample.pdf'


@pytest.fixture
def jobs_dir(tmp_path, monkeypatch):
    """An isolated PIPELINE_JOBS_DIR, so tests never touch data/jobs."""
    d = tmp_path / 'jobs'
    d.mkdir()
    monkeypatch.setenv('PIPELINE_JOBS_DIR', str(d))
    return d


def copy_job(job_id, dest_root, extra=None):
    """Copies a real job from data/jobs into a test jobs dir."""
    src = SERVER_JOBS / job_id
    if not src.exists():
        pytest.skip(f'{job_id} not present in data/jobs')
    shutil.copytree(src, dest_root / job_id)
    for name, path in (extra or {}).items():
        shutil.copy(path, dest_root / job_id / name)
    return dest_root / job_id


TEST_TENANT = 'test-tenant'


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


@pytest.fixture(autouse=True)
def admin_user():
    """Every request is signed in as an admin, so tests of the routes don't each log in.
    test_roles.py swaps the role; test_auth.py overrides this fixture to test the real thing."""
    from hazop_agent.auth import current_user
    from hazop_agent.server import app
    app.dependency_overrides[current_user] = lambda: user_as('admin')
    yield
    app.dependency_overrides.pop(current_user, None)
