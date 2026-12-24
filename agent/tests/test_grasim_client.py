"""The HTTP calls to Grasim (grasim/client.py) against a mock transport."""
import json

import httpx
import pytest

from hazop_agent.grasim.client import Client, GrasimError, SignInNeeded

BASE = 'https://grasim.invalid/api'


@pytest.fixture(autouse=True)
def base(monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', BASE + '/')  # the trailing slash is dropped


def client(handler, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(request)
        return handler(request)
    return Client(lambda: 'tok', httpx.MockTransport(handle))


def test_paths_headers_and_bodies():
    seen = []
    with client(lambda r: httpx.Response(204), seen) as c:
        c.update((7, 70), 'cause', 3, 5, {'description': 'd'})
        c.delete((7, 70), 'recommendation', 3, 5)
        c.detach(7, 4)
        c.create((7, 70), 'node', 0, {'description': 'n'})
        c.create((7, 70), 'deviation', 2, {})
        c.profile()
        c.detail(7)
        c.hazops(2, 50)
    assert [(r.method, str(r.url).removeprefix(BASE)) for r in seen] == [
        ('PATCH', '/hazops/7/revisions/70/deviations/3/causes/5'),
        ('DELETE', '/hazops/7/revisions/70/causes/3/recommendations/5'),
        ('DELETE', '/hazops/7/attachments'),
        ('POST', '/hazops/7/revisions/70/nodes'),
        ('POST', '/hazops/7/revisions/70/nodes/2/deviations'),
        ('GET', '/profile'),
        ('GET', '/hazops/7/detail'),
        ('GET', '/hazops?Page=2&PageSize=50')]
    assert {r.headers['authorization'] for r in seen} == {'Bearer tok'}
    assert seen[0].headers['content-type'] == 'application/merge-patch+json'
    assert json.loads(seen[0].content) == {'description': 'd'}
    assert json.loads(seen[2].content) == [4]


def test_a_file_is_uploaded_and_then_attached():
    seen = []

    def handler(r):
        if r.url.path.endswith('/files'):
            return httpx.Response(201, json={'id': 9})
        return httpx.Response(201, json=[{'id': 4}])
    with client(handler, seen) as c:
        assert c.attach(7, 'a.pdf', b'%PDF', 'application/pdf', 'PidDrawing') == {'id': 4}
    upload, attach = seen
    assert upload.headers['content-type'].startswith('multipart/form-data')
    assert b'name="file"; filename="a.pdf"' in upload.content and b'%PDF' in upload.content
    assert attach.url.path == '/api/hazops/7/attachments' and json.loads(attach.content) == [{'fileId': 9, 'category': 'PidDrawing'}]


def test_the_parameters_are_the_data_of_one_page():
    with client(lambda r: httpx.Response(200, json={'count': 0, 'data': None})) as c:
        assert c.parameters() == []


def error(response):
    def handler(request):
        if response is None:
            raise httpx.ConnectError('secret', request=request)
        if isinstance(response, type):
            raise response('secret', request=request)
        return response
    with client(handler) as c, pytest.raises(GrasimError) as raised:
        c.detail(7)
    return raised.value


def test_errors_are_mapped():
    e = error(None)
    assert (str(e), e.status, e.refused, e.__cause__) == ('Grasim could not be reached. Try again.', None, False, None)
    assert e.not_made  # never connected, so nothing was created
    for response, not_made in ((httpx.ReadTimeout, False), (httpx.Response(503), False), (httpx.Response(403), True), (httpx.Response(429), True)):
        assert error(response).not_made is not_made
    e = error(httpx.Response(401))
    assert isinstance(e, SignInNeeded) and str(e) == 'Sign in again to reach Grasim.'
    e = error(httpx.Response(422, json={'errors': {'designIntent': ['required']}}))
    assert (str(e), e.refused) == ('Grasim answered 422: required', True)
    assert str(error(httpx.Response(403, json={'title': 'Forbidden'}))) == 'Grasim answered 403: Forbidden'
    e = error(httpx.Response(500, text='<html>'))
    assert (str(e), e.refused) == ('Grasim answered 500', False)
    assert str(error(httpx.Response(200, text='<html>'))) == 'Grasim sent an answer we could not read.'


@pytest.mark.parametrize('paged', [False, True])
def test_the_owners_of_a_hazop(paged):
    rows = [{'workflowRole': 'Owner', 'appUser': {'id': 5}}, {'workflowRole': 'Owner', 'appUser': None},
            {'workflowRole': 'Member', 'appUser': {'id': 6}}]
    seen = []
    with client(lambda r: httpx.Response(200, json={'data': rows} if paged else rows), seen) as c:
        assert c.owners(7) == {5}
    assert seen[0].url.path == '/api/resources/7/assignments'
    assert dict(seen[0].url.params) == {'resourceType': 'Hazop', 'Filter': 'workflowRole=Owner'}
