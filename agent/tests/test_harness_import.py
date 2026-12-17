import json

import pytest

from hazop_agent.harness.import_job import import_run
from hazop_agent.pipeline import jobs
from .conftest import FIXTURE_PDF


def test_import_links_harness_artifacts_to_worksheet_job(jobs_dir, tmp_path):
    run = tmp_path / 'run'
    (run / 'input').mkdir(parents=True)
    pdf = tmp_path / 'drawing.pdf'
    pdf.write_bytes(FIXTURE_PDF.read_bytes())
    (run / 'input' / 'drawing.pdf').write_bytes(pdf.read_bytes())
    for name in ('step1', 'step1-network', 'sheet', 'step3'):
        (run / f'{name}.json').write_text(json.dumps({'pages': []}), encoding='utf-8')
    job_id = import_run(run, pdf)
    assert job_id == f'{jobs.job_id_for(pdf.name, pdf.read_bytes())}-hrun'
    assert jobs.source_path(job_id).read_bytes() == pdf.read_bytes()
    assert jobs.read_artifact(job_id, 'step1b-sheet') == {'pages': []}
    assert jobs.has_artifact(job_id, 'step3')
    with pytest.raises(FileExistsError):
        import_run(run, pdf)


def _make_run(root, name, pdf_bytes, outputs=('entities',)):
    run = root / name
    (run / 'input').mkdir(parents=True)
    (run / 'output').mkdir()
    (run / 'input' / 'drawing.pdf').write_bytes(pdf_bytes)
    (run / 'input' / 'text_items.json').write_text('[]', encoding='utf-8')
    for n in ('step1', 'step1-network', 'sheet', 'step3'):
        (run / f'{n}.json').write_text(json.dumps({'pages': []}), encoding='utf-8')
    for n in outputs:
        (run / 'output' / f'{n}.json').write_text(json.dumps({'n': n}), encoding='utf-8')
    return run


def test_each_run_gets_its_own_job(jobs_dir, tmp_path):
    data = FIXTURE_PDF.read_bytes()
    pdf = tmp_path / 'drawing.pdf'
    pdf.write_bytes(data)
    a = import_run(_make_run(tmp_path, 'B-20261130T010101Z', data), pdf)
    b = import_run(_make_run(tmp_path, 'B-20261130T020202Z', data), pdf)
    assert a != b
    assert a.endswith('-h20261130t010101z') and b.endswith('-h20261130t020202z')
    assert jobs.job_id_for(pdf.name, data) not in (a, b)


def test_reimport_same_run_raises(jobs_dir, tmp_path):
    data = FIXTURE_PDF.read_bytes()
    run = _make_run(tmp_path, 'B-20261130T010101Z', data)
    import_run(run)
    with pytest.raises(FileExistsError):
        import_run(run)


def test_import_copies_harness_inputs_and_outputs(jobs_dir, tmp_path):
    run = _make_run(tmp_path, 'B-20261130T010101Z', FIXTURE_PDF.read_bytes())
    job = import_run(run)
    h = jobs.harness_dir(job)
    assert (h / 'output' / 'entities.json').read_bytes() == (run / 'output' / 'entities.json').read_bytes()
    assert (h / 'input' / 'drawing.pdf').exists() and (h / 'input' / 'text_items.json').exists()
    assert not (h / 'output' / 'questions.json').exists()
    m = jobs.read_manifest(job)
    assert m['source'] == 'harness' and m['harnessRun'] == str(run.resolve())


def test_import_never_touches_existing_pipeline_job(jobs_dir, tmp_path):
    data = FIXTURE_PDF.read_bytes()
    pdf = tmp_path / 'drawing.pdf'
    pdf.write_bytes(data)
    old = jobs.job_id_for(pdf.name, data)
    jobs.ensure_job(old, fileName=pdf.name)
    jobs.write_artifact(old, 'step1', {'x': 1})
    snap = lambda: {p.name: p.read_bytes() for p in jobs.job_dir(old).iterdir()}
    before = snap()
    import_run(_make_run(tmp_path, 'B-20261130T010101Z', data), pdf)
    assert snap() == before


def test_import_rejects_wrong_drawing_before_writing(jobs_dir, tmp_path):
    run = tmp_path / 'run'
    (run / 'input').mkdir(parents=True)
    (run / 'input' / 'drawing.pdf').write_bytes(b'another drawing')
    pdf = tmp_path / 'drawing.pdf'
    pdf.write_bytes(FIXTURE_PDF.read_bytes())
    with pytest.raises(ValueError, match='does not match'):
        import_run(run, pdf)
    assert not list(jobs_dir.iterdir())


def test_job_artifacts_read_utf8_and_legacy_cp1252(jobs_dir):
    jobs.write_artifact('utf8', 'step1', {'label': 'flow → tank'})
    assert jobs.read_artifact('utf8', 'step1')['label'] == 'flow → tank'
    path = jobs.artifact_path('utf8', 'legacy')
    path.write_bytes('{"label": "caf\u00e9"}'.encode('cp1252'))
    assert jobs.read_artifact('utf8', 'legacy')['label'] == 'caf\u00e9'


def test_cli_import_harness_without_pdf(jobs_dir, tmp_path, monkeypatch, capsys):
    from hazop_agent import cli
    from hazop_agent.harness import import_job
    seen = []
    monkeypatch.setattr(import_job, 'import_run', lambda *a: seen.append(a) or 'job-x')
    from .conftest import TEST_TENANT, add_test_user, user_as
    add_test_user(user_as('admin'))
    assert cli.main(['import-harness', str(tmp_path), '--tenant', TEST_TENANT]) == 0
    assert seen == [(str(tmp_path), None, None)]
    assert 'job-x' in capsys.readouterr().out


def test_harness_job_shares_its_pdf_jobs_documents(jobs_dir, tmp_path):
    from fastapi.testclient import TestClient
    from hazop_agent.pipeline.documents import study_documents
    from hazop_agent.server import app
    data = FIXTURE_PDF.read_bytes()
    pdf = tmp_path / 'drawing.pdf'
    pdf.write_bytes(data)
    pdf_job = jobs.job_id_for(pdf.name, data)
    job = import_run(_make_run(tmp_path, 'B-20261130T010101Z', data), pdf)
    assert jobs.read_manifest(job)['pdfJob'] == pdf_job
    client = TestClient(app)
    up = client.post(f'/agent/hazop/studies/{pdf_job}/documents', params={'docType': 'process_description', 'fileName': 'p.txt'}, content=b'text')
    assert up.status_code == 201
    assert [d['fileName'] for d in study_documents(job)] == ['p.txt']
    assert [d['fileName'] for d in client.get(f'/agent/hazop/studies/{job}/package').json()['documents']] == ['p.txt']


def test_upload_to_harness_job_lands_under_pdf_job_and_coverage_uses_harness_job(jobs_dir, tmp_path):
    import sqlite3
    from fastapi.testclient import TestClient
    from hazop_agent.server import app
    from hazop_agent.worksheets import db_path
    data = FIXTURE_PDF.read_bytes()
    pdf = tmp_path / 'drawing.pdf'
    pdf.write_bytes(data)
    pdf_job = jobs.job_id_for(pdf.name, data)
    job = import_run(_make_run(tmp_path, 'B-20261130T010101Z', data), pdf)
    client = TestClient(app)
    up = client.post(f'/agent/hazop/studies/{job}/documents', params={'docType': 'process_description', 'fileName': 'p.txt'}, content=b'text')
    assert up.status_code == 201
    doc_id = up.json()['id']
    assert up.json()['studyId'] == pdf_job
    assert (jobs.jobs_root() / 'studies' / pdf_job / 'documents' / doc_id / 'p.txt').exists()
    assert not (jobs.jobs_root() / 'studies' / job).exists()
    with sqlite3.connect(db_path()) as conn:
        assert conn.execute('SELECT study_id FROM study_documents WHERE id = ?', (doc_id,)).fetchone()[0] == pdf_job
    # the PDF job has no source or artifacts; the harness job does, so only its package credits the drawing
    pid = lambda study: next(i for i in client.get(f'/agent/hazop/studies/{study}/package').json()['checklist']['items'] if i['id'] == 'pid')
    assert pid(job)['fromDrawing'] and pid(pdf_job)['fromDrawing'] is None
