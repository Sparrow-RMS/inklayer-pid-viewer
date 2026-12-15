"""A run must not be lost because the model wrote a character the platform's default text encoding can't hold."""
import pathlib

from hazop_agent.pipeline import jobs

JOB = 'encoding-test-0123456789ab'


def test_artifact_with_characters_outside_cp1252_is_saved_and_read_back(monkeypatch, jobs_dir):
    real = pathlib.Path.write_text
    # Windows: write_text() with no encoding uses cp1252, which has no arrow or minus sign.
    monkeypatch.setattr(pathlib.Path, 'write_text', lambda self, data, encoding=None, **kw: real(self, data, encoding=encoding or 'cp1252', **kw))
    data = {'note': 'flow A → B, − 5 °C ≥ limit'}
    jobs.write_artifact(JOB, 'step3', data)
    assert jobs.read_artifact(JOB, 'step3') == data
    jobs.ensure_job(JOB, title='P&ID → test')
    assert jobs.read_manifest(JOB)['title'] == 'P&ID → test'
