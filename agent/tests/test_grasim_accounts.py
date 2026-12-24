import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import partial

import httpx
import pytest

from hazop_agent.grasim import accounts
from hazop_agent.grasim.client import Client, GrasimError, SignInNeeded


def test_without_a_token_the_push_asks_for_sign_in(monkeypatch):
    monkeypatch.delenv('GRASIM_TOKEN', raising=False)
    monkeypatch.delenv('GRASIM_REFRESH_TOKEN', raising=False)
    with pytest.raises(SignInNeeded):
        accounts.client_for('u1')


class Server:
    """Grasim's refresh call, and any other call, which records the token it was given."""
    def __init__(self):
        self.refreshes, self.used, self.lasts, self.answer, self.replacement, self.slow = [], [], timedelta(hours=1), None, None, 0
        self.rejected = set()  # access tokens Grasim no longer takes, whatever their expiry said

    def handle(self, request):
        if request.url.path != '/api/auth/refresh':
            self.used.append(request.headers['authorization'])
            return httpx.Response(401 if self.used[-1].removeprefix('Bearer ') in self.rejected else 200, json={})
        assert request.method == 'POST' and request.url.params['useCookies'] == 'false' and 'authorization' not in request.headers
        self.refreshes.append(json.loads(request.content)['refreshToken'])
        time.sleep(self.slow)
        if self.answer is httpx.ConnectError:
            raise httpx.ConnectError('down', request=request)
        if self.answer:
            return httpx.Response(self.answer, json={'detail': f'no: {self.refreshes[-1]}'})
        body = {'token': f'access-{len(self.refreshes)}', 'tokenType': 'Bearer',
                'expiresAt': (datetime.now(timezone.utc) + self.lasts).strftime('%Y-%m-%dT%H:%M:%S.%f0Z')}  # seven decimals, as .NET writes
        if self.replacement:
            body['refreshToken'] = {'token': self.replacement}
        return httpx.Response(200, json=body)


@pytest.fixture
def server(data_dir, monkeypatch):
    monkeypatch.setenv('GRASIM_BASE_URL', 'https://grasim.invalid/api')
    monkeypatch.delenv('GRASIM_TOKEN', raising=False)
    monkeypatch.setenv('GRASIM_REFRESH_TOKEN', 'refresh-1')
    server = Server()
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(server.handle)))
    monkeypatch.setattr(accounts, '_access', None, raising=False)
    return server


def call():
    with accounts.client_for('u1') as client:
        client.profile()


def test_the_access_token_is_renewed_once_and_kept_until_it_is_about_to_end(server):
    call()
    call()
    assert server.refreshes == ['refresh-1'] and server.used == ['Bearer access-1'] * 2
    accounts._access = None
    server.lasts = timedelta(seconds=30)
    call()
    call()
    assert len(server.refreshes) == 3 and server.used[-1] == 'Bearer access-3'


def test_calls_at_the_same_time_renew_once(server):
    server.slow = 0.2
    threads = [threading.Thread(target=call) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert server.refreshes == ['refresh-1'] and server.used == ['Bearer access-1'] * 3


def test_a_replaced_refresh_token_survives_a_restart_until_a_new_one_is_set(server, data_dir, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    server.replacement = 'refresh-2'
    call()
    server.replacement, accounts._access = None, None  # a restart
    call()
    assert server.refreshes == ['refresh-1', 'refresh-2']
    monkeypatch.setenv('GRASIM_REFRESH_TOKEN', 'set-anew')
    call()
    assert server.refreshes[-1] == 'set-anew'
    assert 'refresh-2' in (data_dir / 'grasim-token.json').read_text() and 'refresh-2' not in caplog.text and 'access-1' not in caplog.text


@pytest.mark.parametrize('answer', [400, 401, 422])
def test_a_refused_refresh_asks_for_sign_in(server, answer):
    server.answer = answer
    with pytest.raises(SignInNeeded) as raised:
        call()
    assert server.refreshes == ['refresh-1'] and server.used == []
    assert raised.value.not_made and 'refresh-1' not in str(raised.value)


@pytest.mark.parametrize('answer', [404, 503, httpx.ConnectError])
def test_an_outage_while_renewing_is_not_a_refusal(server, answer):
    server.answer = answer
    with pytest.raises(GrasimError) as raised:
        call()
    error = raised.value
    # the call that wanted the token was never made, and no row is to blame for it
    assert not isinstance(error, SignInNeeded) and error.not_made and not error.refused and 'refresh-1' not in str(error)


def test_a_plain_access_token_still_works(server, monkeypatch):
    monkeypatch.delenv('GRASIM_REFRESH_TOKEN')
    monkeypatch.setenv('GRASIM_TOKEN', 'plain')
    call()
    assert server.used == ['Bearer plain'] and server.refreshes == []


def test_a_rejected_access_token_is_renewed_and_the_call_sent_once_more(server):
    call()
    server.rejected = {'access-1'}
    call()
    assert server.used == ['Bearer access-1', 'Bearer access-1', 'Bearer access-2'] and len(server.refreshes) == 2
    server.rejected = {'access-2', 'access-3'}
    with pytest.raises(SignInNeeded):
        call()
    assert server.used[-2:] == ['Bearer access-2', 'Bearer access-3'] and len(server.refreshes) == 3


def test_a_rejected_plain_access_token_is_not_retried(server, monkeypatch):
    monkeypatch.delenv('GRASIM_REFRESH_TOKEN')
    monkeypatch.setenv('GRASIM_TOKEN', 'plain')
    server.rejected = {'plain'}
    with pytest.raises(SignInNeeded):
        call()
    assert server.used == ['Bearer plain'] and server.refreshes == []


def test_a_grasim_person_never_uses_the_server_tokens(server, monkeypatch):
    monkeypatch.setenv('GRASIM_TOKEN', 'plain')
    with pytest.raises(SignInNeeded), accounts.client_for('grasim-5') as client:
        client.profile()
    assert server.used == [] and server.refreshes == []


def test_a_token_rejected_part_way_is_replaced_by_a_newer_one_if_held(server, monkeypatch):
    used = []

    def handle(request):
        used.append(request.headers['authorization'])
        if used[-1] == 'Bearer old':
            accounts.remember('new', 'grasim-5')  # the person's next request arrives meanwhile
        return httpx.Response(200 if used[-1] == 'Bearer new' else 401, json={})
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(handle)))
    assert accounts.remember('old', 'grasim-5') and not accounts.remember('old', 'grasim-5')
    with accounts.client_for('grasim-5') as client:
        client.profile()
    assert used == ['Bearer old', 'Bearer new']
    accounts.remember('stale', 'grasim-5')
    with pytest.raises(SignInNeeded), accounts.client_for('grasim-5') as client:
        client.profile()
    assert used[2:] == ['Bearer stale'] and accounts.known('stale') is None


def test_the_owner_check_waits_ten_seconds_and_a_push_still_waits_long(server, monkeypatch):
    waits = {}

    def handle(request):
        waits[request.url.path] = request.extensions['timeout']['read']
        return httpx.Response(200, json=[])
    monkeypatch.setattr(accounts, 'Client', partial(Client, transport=httpx.MockTransport(handle)))
    accounts.remember('t', 'grasim-6')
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
    accounts.remember('laptop', 'grasim-9')
    accounts.remember('desktop', 'grasim-9')
    accounts.forget('desktop')
    assert accounts.known('laptop') == ('grasim-9', True)
    assert accounts.known('laptop') == ('grasim-9', False)
