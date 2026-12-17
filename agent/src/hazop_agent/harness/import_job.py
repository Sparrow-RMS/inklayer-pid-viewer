"""Register a completed harness run for the existing worksheet workflow."""
import json
import shutil
from collections import Counter
from pathlib import Path

from ..pipeline import jobs


def import_run(run_dir, pdf=None, artifacts_dir=None):
    """Copy a run into a new pipeline job; never overwrite an existing study."""
    run_dir = Path(run_dir)
    pdf = Path(pdf) if pdf else run_dir / 'input' / 'drawing.pdf'
    artifacts_dir = Path(artifacts_dir) if artifacts_dir else run_dir
    data = pdf.read_bytes()
    if (run_dir / 'input' / 'drawing.pdf').read_bytes() != data:
        raise ValueError('PDF does not match the drawing used by the harness run')
    sources = {'step1': artifacts_dir / 'step1.json',
               'step1-network': artifacts_dir / 'step1-network.json',
               'step1b-sheet': run_dir / 'sheet.json',
               'step3': artifacts_dir / 'step3.json'}
    artifacts = {name: json.loads(path.read_text(encoding='utf-8')) for name, path in sources.items()}
    run_json = run_dir / 'run.json'
    record = json.loads(run_json.read_text(encoding='utf-8')) if run_json.exists() else {}
    # the harness records the PDF it was given under settings.pdf
    name = Path(record.get('pdf') or (record.get('settings') or {}).get('pdf') or pdf.name).name
    # each run is its own job, so a run never collides with the pipeline job of the same PDF
    job_id = f"{jobs.job_id_for(name, data)}-h{run_dir.name.split('-', 1)[-1].lower()}"
    if jobs.job_dir(job_id).exists():
        raise FileExistsError(f'Job {job_id} already exists; existing study was not changed')
    jobs.ensure_job(job_id, fileName=name, source='harness', pdfJob=jobs.job_id_for(name, data),
                    harnessRun=str(run_dir.resolve()), lastStep='step3')
    jobs.stash_source(job_id, data)
    # Each harness run is a separate study even when it points at the same
    # pdfJob. Persist identities on the converted Step 3 artifact, never in
    # raw harness/output/nodes.json (review fingerprints cover those rows).
    from ..node_identity import assign_node_uuids, record_harness_node_aliases, write_artifact_atomic
    artifacts['step3'] = assign_node_uuids(
        job_id, artifacts['step3'], step1=artifacts['step1'],
        publish=lambda step3: write_artifact_atomic(job_id, 'step3', step3),
    )
    raw_nodes_path = run_dir / 'output' / 'nodes.json'
    if raw_nodes_path.exists():
        raw_doc = json.loads(raw_nodes_path.read_text(encoding='utf-8'))
        raw_pages = raw_doc.get('pages') if isinstance(raw_doc.get('pages'), list) else [
            {'pageIndex': 0, 'nodes': raw_doc.get('nodes') or []}
        ]
        raw_counts = Counter((page.get('pageIndex', i), n.get('localId'))
                             for i, page in enumerate(raw_pages) for n in page.get('nodes') or []
                             if isinstance(n, dict) and n.get('localId'))
        converted = {}
        for page in artifacts['step3'].get('pages', []):
            counts = Counter((node.get('hazop') or {}).get('localId') for node in page.get('nodes', []))
            for node in page.get('nodes', []):
                local_id = (node.get('hazop') or {}).get('localId')
                if local_id and node.get('nodeUuid') and counts[local_id] == 1:
                    converted[(page['pageIndex'], local_id)] = node['nodeUuid']
        aliases = [{'page_index': page_index, 'local_id': local_id, 'node_uuid': converted[(page_index, local_id)]}
                   for (page_index, local_id), count in raw_counts.items()
                   if count == 1 and (page_index, local_id) in converted]
        if aliases:
            record_harness_node_aliases(job_id, aliases)
    for art, artifact in artifacts.items():
        if art != 'step3':
            jobs.write_artifact(job_id, art, artifact)
    h = jobs.harness_dir(job_id)
    for sub, names in (('input', ('drawing.pdf', 'text_items.json', 'page.json', 'revised.json')),
                       ('output', ('entities.json', 'interlocks.json', 'nodes.json', 'questions.json'))):
        (h / sub).mkdir(parents=True, exist_ok=True)
        for n in names:
            if (run_dir / sub / n).exists():
                shutil.copyfile(run_dir / sub / n, h / sub / n)
    return job_id
