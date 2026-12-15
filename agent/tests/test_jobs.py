import contextvars
import json
import threading
import time

import pytest

from hazop_agent.pipeline import jobs
from hazop_agent.review import store

JOB = 'doc-000000000000'


def test_read_artifact_accepts_a_utf8_bom(jobs_dir):
    jobs.job_dir(JOB).mkdir()
    jobs.artifact_path(JOB, 'step1').write_bytes(b'\xef\xbb\xbf' + json.dumps({'a': 'é'}).encode('utf-8'))
    assert jobs.read_artifact(JOB, 'step1') == {'a': 'é'}


def test_readers_never_see_a_half_written_artifact(jobs_dir):
    docs = [{'k': 'A' * 1_000_000}, {'k': 'B' * 1_000_000}]
    jobs.write_artifact(JOB, 'big', docs[0])
    stop = threading.Event()
    errors = []

    def write():
        i = 0
        while not stop.is_set():
            try:
                jobs.write_artifact(JOB, 'big', docs[i % 2])
            except Exception as e:  # a writer that cannot replace is also a failure
                errors.append(e)
                return
            i += 1

    writer = threading.Thread(target=contextvars.copy_context().run, args=(write,))  # the thread needs the test's organisation
    writer.start()
    try:
        end = time.time() + 1.5
        while time.time() < end:
            assert jobs.read_artifact(JOB, 'big') in docs
    finally:
        stop.set()
        writer.join()
    assert not errors


def test_no_temp_files_are_left_behind(jobs_dir):
    jobs.write_artifact(JOB, 'step1', {'a': 1})
    jobs.ensure_job(JOB, title='x')
    assert sorted(p.name for p in jobs.job_dir(JOB).iterdir()) == ['job.json', 'step1.json']
    with pytest.raises(TypeError):
        jobs.write_artifact(JOB, 'bad', {'a': object()})
    assert sorted(p.name for p in jobs.job_dir(JOB).iterdir()) == ['job.json', 'step1.json']


def test_a_damaged_review_file_is_never_overwritten(jobs_dir):
    jobs.job_dir(JOB).mkdir()
    path = jobs.artifact_path(JOB, 'review')
    path.write_bytes(b'')
    with pytest.raises(ValueError):
        store.seed_items(JOB, [{'id': 'Q1', 'question': 'q'}])
    assert path.read_bytes() == b''
