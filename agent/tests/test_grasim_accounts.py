import pytest

from hazop_agent.grasim import accounts
from hazop_agent.grasim.client import SignInNeeded


def test_without_a_token_the_push_asks_for_sign_in(monkeypatch):
    monkeypatch.delenv('GRASIM_TOKEN', raising=False)
    with pytest.raises(SignInNeeded):
        accounts.client_for('u1')
