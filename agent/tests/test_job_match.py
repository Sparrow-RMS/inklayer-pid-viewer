import pymupdf
from fastapi.testclient import TestClient

from hazop_agent.pipeline import jobs
from hazop_agent.pipeline.content_key import content_key
from hazop_agent.server import app

from .conftest import FIXTURE_PDF

client = TestClient(app)
BASE = FIXTURE_PDF.read_bytes()


def _edit(fn=None, **save):
    doc = pymupdf.open(stream=BASE, filetype='pdf')
    if fn:
        fn(doc[0])
    data = doc.tobytes(**save)
    doc.close()
    return data


def _scan(title):
    """The same scan (no text layer, identical geometry) with different bytes."""
    doc = pymupdf.open()
    doc.new_page().draw_rect((10, 10, 50, 50))
    doc.set_metadata({'title': title})
    return doc.tobytes()


def _job(name, data, harness=True):
    """A saved job as the importer / the workflow leaves it."""
    pdf_job = jobs.job_id_for(name, data)
    job_id = f'{pdf_job}-h2026' if harness else pdf_job
    jobs.ensure_job(job_id, fileName=name, source='harness' if harness else '/tmp/x.pdf', **({'pdfJob': pdf_job} if harness else {}))
    jobs.stash_source(job_id, data)
    return job_id


def _match(name, data):
    r = client.post('/agent/jobs/match', params={'fileName': name}, content=data)
    assert r.status_code == 200
    return r.json()


def test_renamed_copy_matches_exactly(jobs_dir):
    job = _job('Old Name.pdf', BASE)
    assert _match('new-name.pdf', BASE) == {'exact': job, 'content': None, 'sameName': []}


def test_resaved_file_matches_by_content(jobs_dir):
    job = _job('drawing.pdf', BASE)
    resaved = _edit(garbage=4, deflate=True)
    assert resaved != BASE
    assert _match('copy.pdf', resaved) == {'exact': None, 'content': job, 'sameName': []}


def test_same_name_changed_drawing_is_only_a_same_name_hit(jobs_dir):
    job = _job('drawing.pdf', BASE)
    changed = _edit(lambda p: p.draw_line((100, 100), (180, 100)))
    assert _match('drawing.pdf', changed) == {'exact': None, 'content': None, 'sameName': [{'jobId': job, 'fileName': 'drawing.pdf'}]}


def test_unrelated_drawing_matches_nothing(jobs_dir):
    _job('drawing.pdf', BASE)
    changed = _edit(lambda p: p.draw_line((100, 100), (180, 100)))
    assert _match('other.pdf', changed) == {'exact': None, 'content': None, 'sameName': []}


def test_a_scan_never_matches_by_content(jobs_dir):
    _job('scan.pdf', _scan('a'))
    assert _match('rescan.pdf', _scan('b')) == {'exact': None, 'content': None, 'sameName': []}


def test_a_file_that_has_a_workflow_job_is_not_a_changed_file(jobs_dir):
    _job('drawing.pdf', BASE, harness=False)
    _job('drawing.pdf', _edit(lambda p: p.draw_line((100, 100), (180, 100))), harness=False)
    assert _match('drawing.pdf', BASE) == {'exact': None, 'content': None, 'sameName': []}  # its own job exists
    assert _match('drawing.pdf', _edit(lambda p: p.draw_line((100, 100), (190, 100))))['sameName'] != []  # a third version: changed


def test_newest_harness_job_wins_and_workflow_jobs_are_not_opened(jobs_dir):
    workflow = _job('a.pdf', BASE, harness=False)
    first = _job('a.pdf', BASE)
    jobs.ensure_job('a-run2', fileName='a.pdf', source='harness', pdfJob=jobs.job_id_for('a.pdf', BASE))  # touched last
    assert _match('b.pdf', BASE)['exact'] == 'a-run2'
    assert workflow != first and workflow != 'a-run2'


def test_content_key_is_stored_with_the_source_and_cached_for_old_jobs(jobs_dir):
    job = _job('a.pdf', BASE)
    assert jobs.read_manifest(job)['contentKey'] == content_key(BASE)
    manifest = jobs.read_manifest(job)
    del manifest['contentKey']
    jobs.write_json_atomic(jobs.job_dir(job) / 'job.json', manifest)  # an older job
    assert jobs.job_content_key(job) == content_key(BASE)
    assert jobs.read_manifest(job) == {**manifest, 'contentKey': content_key(BASE)}  # updatedAt untouched


def test_body_must_be_a_pdf(jobs_dir):
    assert client.post('/agent/jobs/match', params={'fileName': 'a.pdf'}, content=b'nope').status_code == 400
