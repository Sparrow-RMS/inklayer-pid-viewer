"""A harness run's output -> the pipeline's step 1, sheet and step 3 artifacts, and the node checks.

    python -m hazop_agent.harness.check_nodes <run_dir>    # prints facts and findings; exit 1 on errors

The agent writes three files:
- output/entities.json: the step 1 inventory (assemble.py);
- output/interlocks.json: the C&E / interlock table, in sheet/schema.py INTERLOCK_TABLE_SCHEMA shape;
- output/nodes.json: the node breakdown, in step3/build_schema.py NODE_BUILD_SCHEMA shape, with
  `processIds` empty and `entityIds` in the agent's own ids.

They are assembled by the pipeline's own free halves (sheet `assemble_page`,
step 3 `assemble_page`), so the findings are exactly the pipeline's Step 7
checks. The agent's shell runs this on the host through kit/check_nodes.py, and the
harness runs it again at the end to write the artifacts.
"""
import json
import re
import sys
from pathlib import Path

from ..pipeline import network
from ..pipeline.pdf import extract_vector_segments, load_pdf, page_geometry
from ..pipeline.sheet import extract as sheet
from ..pipeline.sheet.revisions import scan_page
from ..pipeline.step3 import build as step3
from ..pipeline.step3 import rules
from ..pipeline.step3.build_prompts import format_facts
from ..pipeline.step3.build_schema import NODE_BUILD_SCHEMA
from .assemble import assemble_document, assemble_page

NODE_FIELDS = NODE_BUILD_SCHEMA['properties']['nodes']['items']['required']
NO_TABLE = {'tablePresent': False, 'tableTitle': '', 'modes': [], 'interlocks': [], 'notes': ''}


def load_step1(run_dir, file_name, diagnostics):
    """output/entities.json -> (pdf, step1 document, traced network). Raises ValueError on unreadable output."""
    output = _read(run_dir / 'output' / 'entities.json')
    doc = load_pdf(run_dir / 'input' / 'drawing.pdf')
    page = doc[0]
    text_items = _read(run_dir / 'input' / 'text_items.json')
    step1 = assemble_document(assemble_page(output, page_geometry(page, 0), text_items, extract_vector_segments(page, 0), diagnostics),
                              file_name)
    return doc, step1, network.trace_document(doc, step1)


def build_nodes(run_dir, doc, step1, network_doc):
    """output/interlocks.json + output/nodes.json -> {'sheet', 'step3', 'problems'}.
    `step3` is None when nodes.json is missing or malformed; `problems` says why."""
    file_name = step1['fileName']
    interlocks_path = run_dir / 'output' / 'interlocks.json'
    raw_table = _read(interlocks_path) if interlocks_path.exists() else NO_TABLE
    table_problems = [] if interlocks_path.exists() else ['output/interlocks.json missing: checked as a sheet with no C&E table']
    sheet_doc = sheet.assemble_document([{'pageIndex': 0, 'marks': scan_page(doc[0], 0), 'raw': {**NO_TABLE, **raw_table}, 'error': None}],
                                        file_name, step1)
    nodes_path = run_dir / 'output' / 'nodes.json'
    if not nodes_path.exists():
        return {'sheet': sheet_doc, 'step3': None, 'problems': [*table_problems, 'output/nodes.json missing']}
    response, problems = _to_pipeline_ids(_read(nodes_path), step1['pages'][0]['entities'])
    if problems:
        return {'sheet': sheet_doc, 'step3': None, 'problems': [*table_problems, *problems]}
    collected = {'pageIndex': 0, 'processes': [], 'responses': [response], 'initialFindings': [], 'error': None}
    step3_doc = step3.assemble_document([collected], file_name, step1, sheet_doc, network_doc)
    return {'sheet': sheet_doc, 'step3': step3_doc, 'problems': table_problems}


def _to_pipeline_ids(response, entities):
    """The agent's node breakdown with its entity ids mapped to the step 1 ids, plus
    shape problems. The agent's output is untrusted: a missing field is reported, not guessed."""
    if not isinstance(response, dict) or not isinstance(response.get('nodes'), list):
        return None, ['output/nodes.json must be an object with a "nodes" list']
    problems = []
    for i, n in enumerate(response['nodes']):
        missing = [f for f in NODE_FIELDS if f not in n] if isinstance(n, dict) else NODE_FIELDS
        if missing:
            problems.append(f"node {i + 1} ({n.get('localId') if isinstance(n, dict) else n!r}): missing fields {missing}")
    if problems:
        return None, problems
    ours = {e['agentId']: e['id'] for e in entities if e.get('agentId')}
    mapped = {
        'sheetPatterns': response.get('sheetPatterns') or [],
        'consistencyFindings': response.get('consistencyFindings') or [],
        'notes': response.get('notes') or '',
        # Ids that match nothing pass through unmapped; step 3 reports them as invalid.
        'outOfScope': [{**o, 'entityIds': [ours.get(e, e) for e in o.get('entityIds') or []]} for o in response.get('outOfScope') or []],
        'nodes': [{**n, 'processIds': [], 'entityIds': [ours.get(e, e) for e in n['entityIds']]} for n in response['nodes']],
    }
    return mapped, []


def report(step1, built):
    """The checker's printout, in the agent's own entity ids. Returns (text, error count)."""
    entities = step1['pages'][0]['entities']
    theirs = {e['id']: e['agentId'] for e in entities if e.get('agentId')}
    by_id = {e['id']: e for e in entities}
    lines = ['Computed facts (exact, from your entities):',
             format_facts(rules.control_loops(entities), rules.relief_devices(entities), rules.connectors(entities),
                          rules.duplicate_trains(entities), by_id, rules.pressure_ratings(entities))]
    sheet_page = built['sheet']['pages'][0]
    revised = sheet_page['revisedScope']['entities']
    lines.append(f"Red (new / modified) scope: {len(revised)} entities"
                 + (': ' + ', '.join(f"{r['tag'] or r['entityId']} ({'; '.join(r['reasons'])})" for r in revised) if revised else ''))
    lines.append(f"Interlocks read: {len(sheet_page['interlockTable']['interlocks'])}")
    errors = len(built['problems'])
    lines += [f'ERROR {p}' for p in built['problems']]
    if built['step3']:
        page = built['step3']['pages'][0]
        lines.append(f"{len(page['nodes'])} nodes:")
        lines += [f"  {n['hazop']['localId']} {n['hazop']['name']}: {len(n['entityIds'])} entities, interlocks {n['hazop']['interlockRefs'] or 'none'}"
                  for n in page['nodes']]
        d = page['diagnostics']
        for label, ids in (('entity ids that match none of your entities', d['invalidEntityIds']),
                           ('nodes dropped because they hold no entities', d['droppedEmptyNodes'])):
            if ids:
                errors += 1
                lines.append(f"ERROR {label}: {', '.join(ids)}")
        for f in page['validation']['findings']:
            if f['severity'] == 'error':
                errors += 1
            lines.append(f"{f['severity'].upper():7} [{f['check']}] {f['detail']}")
    text = '\n'.join(lines)
    # Findings name step 1 ids (p0-h12); show the agent the ids it wrote.
    return re.sub(r'\bp0-h\d+\b', lambda m: theirs.get(m.group(), m.group()), text), errors


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.exit('usage: python -m hazop_agent.harness.check_nodes <run_dir>')
    run_dir = Path(argv[0]).resolve()
    try:
        doc, step1, network_doc = load_step1(run_dir, 'drawing.pdf', {})
        built = build_nodes(run_dir, doc, step1, network_doc)
    except (OSError, ValueError) as err:
        sys.exit(f'ERROR cannot read the output: {err}')
    text, errors = report(step1, built)
    print(text)
    print(f'{errors} error(s)' if errors else 'No errors. Answer every warning in a node justification or in nodes.json "notes".')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
