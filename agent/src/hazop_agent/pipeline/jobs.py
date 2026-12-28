"""Job artifacts on disk.

Each pipeline stage writes its output as JSON under a per-document job
directory, so a later stage can be re-run — and re-tuned — without paying for
the earlier ones again.

The job id is derived from the PDF's CONTENT, not the time or the file name:
re-running the same drawing lands in the same directory and reuses what is
already there, while an edited drawing gets a fresh one.

Each organisation has its own folder, `tenants/<organisation id>/` under the data
directory (`data/jobs/` at the repo root by default; PIPELINE_JOBS_DIR moves it), and
jobs_root() is the folder of the organisation the current work is for (tenancy.py).
There is no shared or default folder: without an organisation set, jobs_root() raises.
Everything kept per drawing (artifacts, worksheets, chat, the study package) is under
it, so two organisations uploading the same drawing get two separate jobs.

Results depend on the model that produced them, so each provider has its own
place in the job: OpenAI's (the default) at the top of the job directory, as
before, and Claude's (PIPELINE_PROVIDER=anthropic) under `anthropic/` in it.
Both share the source PDF. Running a drawing on Claude therefore never replays
OpenAI's cached answers, and the two breakdowns sit side by side.
The id scheme and artifact names are the old JS pipeline's (now retired), so jobs it
wrote still read.
"""
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from .content_key import content_key

from .. import tenancy
from .llm import provider

# agent/src/hazop_agent/pipeline/jobs.py -> repo root
DEFAULT_JOBS_ROOT = Path(__file__).resolve().parents[4] / 'data' / 'jobs'


def data_root():
    """The top of the data directory, shared by every organisation: the accounts
    database (auth.py) lives here. Read at call time so tests and callers can redirect it."""
    return Path(os.environ.get('PIPELINE_JOBS_DIR') or DEFAULT_JOBS_ROOT)


TENANTS_DIR = 'tenants'

# A job, study or organisation id: one path segment, so it can't walk out of its folder
# (no slash, and starting with a letter or digit rules out '.' and '..').
_SAFE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,199}')


class BadId(ValueError):
    """An id that could not be a job, study or organisation id (server.py answers 404)."""


def safe_id(value, what='job'):
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        raise BadId(f'no such {what}')
    return value


def tenant_root(tenant_id):
    """One organisation's folder."""
    return data_root() / TENANTS_DIR / safe_id(tenant_id, 'organisation')


def jobs_root():
    """The folder of the organisation the current work is for; raises tenancy.NoTenant when none is set."""
    return tenant_root(tenancy.current_tenant_id())


def study_dir(study_id):
    """Where a study's own files (its package documents) live."""
    return jobs_root() / 'studies' / safe_id(study_id, 'study')


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _slug(name):
    stem = Path(name).stem.lower()
    s = re.sub(r'[^a-z0-9]+', '-', stem).strip('-')[:40]
    return s or 'document'


def job_id_for(file_name, data: bytes):
    return f'{_slug(file_name)}-{hashlib.sha256(data).hexdigest()[:12]}'


def job_dir(job_id):
    return jobs_root() / safe_id(job_id)


def is_job_id(job_id):
    """Job ids are <slug>-<12 hex>; a URL id that is anything else (`.`, `..`) could walk out of the jobs root."""
    return re.fullmatch(r'[a-z0-9-]+', job_id) is not None


def harness_dir(job_id):
    return job_dir(job_id) / 'harness'


# `{slug}-{sha12}-h{run}` (harness/import_job.py). shortcut: a file name that itself looks like this would match too
_HARNESS_ID = re.compile(r'-[0-9a-f]{12}-h[0-9a-z-]+$')


def results_dir(job_id, provider_name=None):
    """Where a provider's artifacts and manifest live (see the module docstring);
    the current provider's unless one is named. A harness job is not a provider's
    run: it always lives at the top of its directory."""
    name = provider_name or provider()
    return job_dir(job_id) if name == 'openai' or _HARNESS_ID.search(job_id) else job_dir(job_id) / name


def ensure_job(job_id, **meta):
    d = results_dir(job_id)
    d.mkdir(parents=True, exist_ok=True)
    existing = read_manifest(job_id)
    manifest = {'jobId': job_id, 'createdAt': existing.get('createdAt', now_iso()), **existing, **meta, 'updatedAt': now_iso()}
    write_json_atomic(d / 'job.json', manifest)
    return d


def read_manifest(job_id, provider_name=None):
    path = results_dir(job_id, provider_name) / 'job.json'
    return _read_json(path) if path.exists() else {}


def package_study(job_id):
    """The study whose supporting documents this job uses: a harness job shares its PDF job's."""
    return read_manifest(job_id).get('pdfJob', job_id)


def artifact_path(job_id, name):
    return results_dir(job_id) / f'{name}.json'


def has_artifact(job_id, name):
    return artifact_path(job_id, name).exists()


def write_json_atomic(path, data):
    """Writes JSON beside `path` and swaps it in, so a reader sees the old file or the new one, never half."""
    # shortcut: no fsync, power-loss durability not covered
    path = Path(path)
    tmp = None
    try:
        with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix=f'.{path.name}.',
                                suffix='.tmp', delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(data, stream, indent=2, ensure_ascii=False)
        for attempt in range(20):
            try:
                tmp.replace(path)
                break
            except PermissionError:  # Windows refuses to replace a file a reader has open
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write_artifact(job_id, name, data):
    results_dir(job_id).mkdir(parents=True, exist_ok=True)
    path = artifact_path(job_id, name)
    write_json_atomic(path, data)
    return path


def read_artifact(job_id, name):
    return _read_json(artifact_path(job_id, name))


REVIEWED = ('step1', 'step1-network', 'step1b-sheet', 'step3')


def read_effective(job_id, name):
    """The artifact with accepted review changes applied (`<name>-reviewed`) when there is one, else the original."""
    if name in REVIEWED and has_artifact(job_id, f'{name}-reviewed'):
        return read_artifact(job_id, f'{name}-reviewed')
    return read_artifact(job_id, name)


def _read_json(path):
    for attempt in range(20):
        try:
            text = path.read_bytes()
            break
        except PermissionError:  # Windows: the file is being swapped by write_json_atomic
            if attempt == 19:
                raise
            time.sleep(0.05)
    try:
        return json.loads(text.decode('utf-8-sig'))
    except UnicodeDecodeError:
        return json.loads(text.decode('cp1252'))


def source_path(job_id):
    return job_dir(job_id) / 'source.pdf'


def stash_source(job_id, data: bytes):
    """Keeps the source PDF beside its artifacts so a re-run needs only the job id."""
    path = source_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
        _store_content_key(job_id, _safe_content_key(data))
    return path


def _safe_content_key(data: bytes):
    try:
        return content_key(data)
    except Exception:  # noqa: BLE001  # reason: an unreadable PDF has no key, which never matches
        return None


def _store_content_key(job_id, key):
    manifest = read_manifest(job_id, 'openai')
    if manifest:  # not via ensure_job: looking a key up is not a change, so updatedAt stays
        write_json_atomic(job_dir(job_id) / 'job.json', {**manifest, 'contentKey': key})


def job_content_key(job_id):
    """The content key of a job's source PDF; older jobs get it computed once and cached in job.json."""
    manifest = read_manifest(job_id, 'openai')
    if 'contentKey' in manifest:
        return manifest['contentKey']
    if not manifest or not source_path(job_id).exists():
        return None
    key = _safe_content_key(source_path(job_id).read_bytes())
    _store_content_key(job_id, key)
    return key


def list_jobs():
    root = jobs_root()
    if not root.exists():
        return []
    jobs = []
    for d in root.iterdir():
        if not d.is_dir() or d.name == 'studies' or not _SAFE_ID.fullmatch(d.name):
            continue
        manifest = read_manifest(d.name) or {'jobId': d.name}
        artifacts = sorted(p.stem for p in results_dir(d.name).glob('*.json') if p.name != 'job.json')
        jobs.append({**manifest, 'artifacts': artifacts})
    return sorted(jobs, key=lambda j: str(j.get('updatedAt', '')), reverse=True)


def match_pdf(file_name, data: bytes):
    """Saved jobs for an opened PDF, newest first.

    exact / content: the newest harness job (the kind the viewer can open) made from a PDF with the same
    sha256 prefix, whatever its file name / the same content key. sameName: jobs of any kind made from a
    PDF with this file name's slug but a different hash; empty when any job, workflow or harness, has this
    file's hash (the file is not a changed one).
    """
    sha, slug = hashlib.sha256(data).hexdigest()[:12], _slug(file_name)
    exact, others, same, known = None, [], [], False
    for job in list_jobs():
        job_id = job['jobId']
        job_slug, _, job_sha = (job.get('pdfJob') or job_id).rpartition('-')  # a harness job is named after its PDF's job
        if not re.fullmatch(r'[0-9a-f]{12}', job_sha):  # e.g. the harness-runs folder
            continue
        harness = job.get('source') == 'harness'
        if job_sha == sha:
            known = True  # this very file has a job of its own (of either kind): it is not a changed file
            if harness and exact is None:
                exact = job_id
            continue
        if job_slug == slug:
            same.append({'jobId': job_id, 'fileName': job.get('fileName') or job_slug})
        if harness:
            others.append(job_id)
    content = None
    key = None if exact else _safe_content_key(data)
    if key:  # shortcut: older jobs are keyed on first lookup (about 0.5 s each, then cached)
        content = next((j for j in others if job_content_key(j) == key), None)
    return {'exact': exact, 'content': content, 'sameName': [] if known else same}
