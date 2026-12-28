import threading
import time
from functools import partial

import httpx
import pytest

from hazop_agent.grasim import accounts
from hazop_agent.grasim.client import Client, GrasimError, SignInNeeded


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.invalid/api')


def test_only_a_grasim_persons_own_token_reaches_grasim(server, monkeypatch):
    monkeypatch.setenv('GRASIM_TOKEN', 'plain')  # settings the service no longer reads
    monkeypatch.setenv('GRASIM_REFRESH_TOKEN', 'refresh-1')
    with pytest.raises(SignInNeeded):
        accounts.client_for('u1')
    with pytest.raises(SignInNeeded), accounts.client_for('grasim-5') as client:  # none held for them
        client.profile()


def test_a_token_rejected_part_way_is_replaced_by_a_newer_one_if_held(server, monkeypatch):
    used = []

    def handle(request):
        used.append(request.headers['authorization'])
        if used[-1] == 'Bearer old':
            accounts.remember('new', 'grasim-5', 'viewer')  # the person's next request arrives meanwhile
        return httpx.Response(200 if used[-1] == 'Bearer new' else 401, json={})
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(handle)))
    assert accounts.remember('old', 'grasim-5', 'viewer') and not accounts.remember('old', 'grasim-5', 'viewer')
    with accounts.client_for('grasim-5') as client:
        client.profile()
    assert used == ['Bearer old', 'Bearer new']
    accounts.remember('stale', 'grasim-5', 'viewer')
    with pytest.raises(SignInNeeded), accounts.client_for('grasim-5') as client:
        client.profile()
    assert used[2:] == ['Bearer stale'] and accounts.known('stale') is None


def test_the_owner_check_waits_ten_seconds_and_a_push_still_waits_long(server, monkeypatch):
    waits = {}

    def handle(request):
        waits[request.url.path] = request.extensions['timeout']['read']
        return httpx.Response(200, json=[])
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(handle)))
    accounts.remember('t', 'grasim-6', 'viewer')
    assert not accounts.owns('grasim-6', 7)
    with accounts.client_for('grasim-6') as client:
        client.detail(7)
    assert waits == {'/api/resources/7/assignments': 10, '/api/hazops/7/detail': 120}


@pytest.mark.parametrize('status', [200, 500])
def test_requests_arriving_together_ask_grasim_once_and_share_the_answer(server, monkeypatch, status):
    asked, release, got = [], threading.Event(), []

    def handle(request):
        asked.append(1)
        release.wait(5)
        return httpx.Response(status, json={'id': 5})
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(handle)))

    def ask():
        try:
            got.append(accounts.profile('tok'))
        except GrasimError as err:
            got.append(err.status)
    threads = [threading.Thread(target=ask) for _ in range(4)]
    for t in threads:
        t.start()
    time.sleep(0.3)  # all four are now waiting on the one call
    release.set()
    for t in threads:
        t.join()
    assert len(asked) == 1 and got == [{'id': 5} if status == 200 else 500] * 4
    ask()
    assert len(asked) == 2  # nothing is kept once the call has ended


def test_a_token_held_again_is_reported_so_a_stopped_push_restarts():
    accounts.remember('laptop', 'grasim-9', 'admin')
    accounts.remember('desktop', 'grasim-9', 'admin')
    accounts.forget('desktop')
    assert accounts.known('laptop') == ('grasim-9', 'admin', True)
    assert accounts.known('laptop') == ('grasim-9', 'admin', False)
