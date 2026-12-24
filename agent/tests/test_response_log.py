from fastapi.testclient import TestClient

from hazop_agent.server import app


def test_out_log_has_responses_but_no_sign_in_bodies(tmp_path, monkeypatch):
    out = tmp_path / 'out.log'
    monkeypatch.setenv('AGENT_OUT_LOG', str(out))
    client = TestClient(app)
    client.get('/agent/health')
    client.post('/agent/auth/login', json={'email': 'a@b.test', 'password': 'sekret-value'})
    log = out.read_text(encoding='utf-8')
    assert 'GET /agent/health -> 200' in log and '"ok":true' in log
    assert 'POST /agent/auth/login -> ' in log
    assert 'sekret-value' not in log and 'POST /agent/auth/login body' not in log
