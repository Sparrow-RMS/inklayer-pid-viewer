"""Rebuilds the pipeline artifacts (step 1, network, sheet, step 3) and the check findings from a
harness-shaped work folder (input/ + output/entities.json, interlocks.json, nodes.json)."""
import json
import shutil
from pathlib import Path
from typing import TypedDict

from ..harness.check_entities import check
from ..harness.check_nodes import build_nodes, load_step1, report
from ..pipeline import jobs


class Rebuilt(TypedDict):
    step1: dict
    network: dict
    sheet: dict
    step3: dict | None
    findings: list[dict]  # {severity: 'error'|'warning', text}
    errors: int


def rebuild(work_dir: Path, file_name: str) -> Rebuilt:
    doc, step1, network_doc = load_step1(work_dir, file_name, {'source': 'review'})
    built = build_nodes(work_dir, doc, step1, network_doc)
    read = lambda name: json.loads((work_dir / name).read_text(encoding='utf-8'))  # noqa: E731
    _, errs, warns = check(read('output/entities.json'), read('input/text_items.json'))
    findings = [{'severity': 'error', 'text': t} for t in errs] + [{'severity': 'warning', 'text': t} for t in warns]
    for line in report(step1, built)[0].splitlines():
        for sev in ('error', 'warning'):
            if line.upper().startswith(sev.upper()):
                findings.append({'severity': sev, 'text': line.strip()})
    return {'step1': step1, 'network': network_doc, 'sheet': built['sheet'], 'step3': built['step3'],
            'findings': findings, 'errors': sum(f['severity'] == 'error' for f in findings)}


def materialize(job_id, outputs: dict[str, dict], dest: Path) -> Path:
    """A harness-shaped folder: the job's harness/input plus `outputs` as dest/output/<key>.json."""
    shutil.copytree(jobs.harness_dir(job_id) / 'input', dest / 'input', dirs_exist_ok=True)
    (dest / 'output').mkdir(parents=True, exist_ok=True)
    for key, doc in outputs.items():
        (dest / 'output' / f'{key}.json').write_text(json.dumps(doc, indent=1), encoding='utf-8')
    return dest
