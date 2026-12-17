"""Who may call what (auth.py wired in server.py): the role matrix, and no route left unguarded."""
import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from hazop_agent.auth import current_user
from hazop_agent.operators import current_operator
from hazop_agent.pipeline import jobs
from hazop_agent.server import app

from .conftest import user_as

client = TestClient(app)
ALL = ('admin', 'member', 'viewer')
ADMIN = ('admin',)
WORKSHEET = ('admin', 'member')
H = '/agent/hazop'

# (method, path, roles allowed). Allowed means "got past the role check": the
# bodies are empty, so an allowed call answers 400/404/422 instead of doing work.
MATRIX = [
    ('GET', f'{H}/studies/s/worksheet', ALL),
    ('GET', f'{H}/studies/s/summary', ALL),
    ('POST', f'{H}/studies/s/deviations', WORKSHEET),
    ('POST', f'{H}/studies/s/deviations/bulk', WORKSHEET),
    ('POST', f'{H}/deviations/x/causes', WORKSHEET),
    ('PATCH', f'{H}/causes/x', WORKSHEET),
    ('DELETE', f'{H}/causes/x', WORKSHEET),
    ('GET', f'{H}/studies/s/comments', ALL),
    ('POST', f'{H}/studies/s/comments', WORKSHEET),
    ('POST', f'{H}/comment-threads/x/replies', WORKSHEET),
    ('PATCH', f'{H}/comment-threads/x', WORKSHEET),
    ('PATCH', f'{H}/comment-threads/x/anchors', WORKSHEET),
    ('DELETE', f'{H}/comment-threads/x', WORKSHEET),
    ('PATCH', f'{H}/comments/x', WORKSHEET),
    ('DELETE', f'{H}/comments/x', WORKSHEET),
    ('POST', f'{H}/studies/s/nodes/n/generate', ADMIN),
    ('GET', f'{H}/studies/s/package', ALL),
    ('POST', f'{H}/studies/s/documents', ADMIN),
    ('PATCH', f'{H}/documents/x', ADMIN),
    ('DELETE', f'{H}/documents/x', ADMIN),
    ('GET', f'{H}/documents/x/file', ALL),
    ('GET', '/agent/plant3d/j', ALL),
    ('POST', '/agent/plant3d', ADMIN),
    ('GET', '/agent/plant-scene/j', ALL),
    ('POST', '/agent/plant-scene/j', ADMIN),
    ('GET', '/agent/jobs', ALL),
    ('GET', '/agent/jobs/j/nodes', ALL),
    # Bots and MCP servers are parked and not mounted (test_tenants.py checks they answer 404).
    ('POST', '/agent/run', ADMIN),
    ('POST', '/agent/chat', ADMIN),
    ('GET', '/agent/chat/t', ALL),
    ('GET', '/agent/auth/me', ALL),
    ('GET', '/agent/users', ADMIN),
    ('PATCH', '/agent/users/x', ADMIN),
    ('DELETE', '/agent/users/x', ADMIN),
    ('GET', '/agent/invitations', ADMIN),
    ('POST', '/agent/invitations', ADMIN),
    ('DELETE', '/agent/invitations/x', ADMIN),
]


# The review loop and the harness: reads for all, answers and decisions for admin + member, Send and harness runs for admin.
# A job that exists comes first: the review router answers 404 for an unknown job before it checks the role.
REVIEW = [
    ('GET', '/agent/jobs/{job}/review/cards/c/preview', ALL),
    ('POST', '/agent/jobs/{job}/review/estimate', ALL),
    ('GET', '/agent/harness/runs/x', ALL),
    ('PUT', '/agent/jobs/{job}/review/items/i', WORKSHEET),
    ('POST', '/agent/jobs/{job}/review/cards/c/accept', WORKSHEET),
    ('POST', '/agent/jobs/{job}/review/cards/c/undo', WORKSHEET),
    ('POST', '/agent/jobs/{job}/review/manual', WORKSHEET),
    ('POST', '/agent/jobs/{job}/review/send', ADMIN),
    ('POST', '/agent/harness/run', ADMIN),
]


@pytest.mark.parametrize('role', ALL)
@pytest.mark.parametrize('method,path,allowed', REVIEW)
def test_review_and_harness_roles(jobs_dir, role, method, path, allowed):
    jobs.ensure_job('j')
    app.dependency_overrides[current_user] = lambda: user_as(role)
    status = client.request(method, path.format(job='j'), json={}).status_code
    assert (status == 403) == (role not in allowed), f'{role} {method} {path} -> {status}'


@pytest.mark.parametrize('role', ALL)
@pytest.mark.parametrize('method,path,allowed', MATRIX)
def test_the_role_matrix(jobs_dir, role, method, path, allowed, monkeypatch):
    async def no_history(thread_id):  # the real one builds the chat model, which needs an API key
        return []
    monkeypatch.setattr('hazop_agent.chat.history', no_history)
    app.dependency_overrides[current_user] = lambda: user_as(role)
    status = client.request(method, path).status_code
    if role in allowed:
        assert status not in (401, 403), f'{role} {method} {path} -> {status}'
    else:
        assert status == 403, f'{role} {method} {path} -> {status}'


@pytest.mark.parametrize('method,path,allowed', MATRIX)
def test_nobody_signed_in_gets_401(jobs_dir, method, path, allowed):
    app.dependency_overrides.pop(current_user)
    assert client.request(method, path).status_code == 401


def test_health_docs_and_sign_in_stay_open(jobs_dir):
    app.dependency_overrides.pop(current_user)
    assert client.get('/agent/health').status_code == 200
    assert client.get('/agent/openapi.json').status_code == 200
    assert client.post('/agent/auth/login', json={'email': 'a@b.co', 'password': 'x'}).status_code == 401
    assert client.post('/agent/invitations/check', json={'token': 'nope'}).status_code == 404
    assert client.post('/agent/auth/signup', json={'token': 'nope', 'name': 'A', 'password': 'long-enough-1'}).status_code == 404


# (method, path) of routes that need no signed-in user. Everything else under /agent must depend on current_user.
OPEN_ROUTES = {
    ('GET', '/agent/health'),
    ('POST', '/agent/auth/login'),
    ('POST', '/agent/auth/signup'),
    ('POST', '/agent/invitations/check'),
    ('POST', '/agent/operator/login'),
}


def _depends_on_current_user(dependant, gate=current_user):
    return any(d.call is gate or _depends_on_current_user(d, gate) for d in dependant.dependencies)


def test_every_agent_route_needs_a_signed_in_user_unless_allowlisted():
    unguarded = []
    for ctx in iter_route_contexts(app.routes):
        if not ctx.path.startswith('/agent'):
            continue
        dependant = getattr(ctx, 'dependant', None)
        if dependant is None:  # the docs and openapi.json pages
            assert ctx.path in {'/agent/docs', '/agent/docs/oauth2-redirect', '/agent/openapi.json'}, ctx.path
            continue
        for method in ctx.methods - {'HEAD', 'OPTIONS'}:
            # The operator console's routes need a signed-in operator instead (operators.py).
            gate = current_operator if ctx.path.startswith('/agent/operator/') else current_user
            if (method, ctx.path) not in OPEN_ROUTES and not _depends_on_current_user(dependant, gate):
                unguarded.append((method, ctx.path))
    assert not unguarded, f'routes without an auth dependency: {unguarded}'
