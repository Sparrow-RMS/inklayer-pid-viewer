"""The app's own tools a Bot can be granted: what it can read of the drawing and
the study, and the few things it can change.

Every tool takes the drawing from the run's thread (the job id), like the chat
assistant's, so a Bot only ever works on the drawing it was run for. The chat's
node tools are reused as they are; the rest read what step 4 gives the model.
"""
import json

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from .. import chat
from ..pipeline import edits, jobs
from ..pipeline.documents import format_documents, study_documents
from ..pipeline.network import format_links
from ..pipeline.step3.build_prompts import format_interlocks, format_inventory
from ..pipeline.step4.generate import find_node

MAX_CHARS = 12000


def _job(config: RunnableConfig):
    return config['configurable']['thread_id']


def _pages(job_id, name):
    return jobs.read_artifact(job_id, name)['pages'] if jobs.has_artifact(job_id, name) else []


def _page(job_id, name, page_index):
    return next((p for p in _pages(job_id, name) if p['pageIndex'] == page_index), None)


def _node_or_reason(job_id, node_id):
    try:
        return find_node(job_id, node_id), None
    except KeyError:
        return None, f'No node {node_id}. Call list_nodes for the ids.'


@tool
def node_inventory(node_id: str, config: RunnableConfig) -> str:
    """Every item of one node as read from the drawing: equipment, valves, instruments and lines, each with
    its tag, type, attributes and what it connects to. Items on new or modified scope are marked [REVISED]."""
    job_id = _job(config)
    found, reason = _node_or_reason(job_id, node_id)
    if reason:
        return reason
    node, page_index = found
    step1 = _page(job_id, 'step1', page_index)
    if not step1:
        return 'The drawing has not been read yet.'
    sheet = _page(job_id, 'step1b-sheet', page_index)
    revised = {r['entityId'] for r in sheet['revisedScope']['entities']} if sheet else set()
    mine = set(node['entityIds'])
    return format_inventory([e for e in step1['entities'] if e['id'] in mine], revised)[:MAX_CHARS]


@tool
def interlock_table(config: RunnableConfig) -> str:
    """The cause-and-effect / interlock table printed on the drawing, row by row: each trip or permissive,
    its mode and the final elements it acts on."""
    pages = _pages(_job(config), 'step1b-sheet')
    if not pages:
        return 'The drawing has not been read yet.'
    return '\n\n'.join(f"Page {p['pageIndex'] + 1}:\n{format_interlocks(p['interlockTable'])}" for p in pages)[:MAX_CHARS]


@tool
def pipe_links(node_id: str, config: RunnableConfig) -> str:
    """The pipe connections traced on the drawing through one node: what connects to what, through which
    valves, with line numbers and the flow direction where it is drawn."""
    job_id = _job(config)
    found, reason = _node_or_reason(job_id, node_id)
    if reason:
        return reason
    node, page_index = found
    network = _page(job_id, 'step1-network', page_index)
    step1 = _page(job_id, 'step1', page_index)
    if not network or not step1:
        return 'No pipe links have been traced on this drawing.'
    mine = set(node['entityIds'])
    links = [link for link in network['links'] if {link['from'], link['to'], *link['via']} & mine]
    return format_links({'links': links}, step1['entities'])[:MAX_CHARS]


@tool
def study_package(config: RunnableConfig) -> str:
    """The text of the study's supporting documents: process description, C&E matrix, set values, data
    sheets. Empty when none are attached."""
    return format_documents(study_documents(_job(config)))[:MAX_CHARS] or 'No readable documents are attached to this study.'


@tool
def read_worksheet(node_id: str, config: RunnableConfig) -> str:
    """The HAZOP worksheet saved for one node so far: deviations, causes, consequences, safeguards and
    recommendations, numbered as the worksheet shows them."""
    from ..worksheets import get_worksheet
    rows = get_worksheet(_job(config), node_id)
    if not rows:
        return 'No worksheet rows for this node yet.'
    lines = []
    for i, d in enumerate(rows, 1):
        lines.append(f"{i}. {d['guideword']} {d['parameter']}: {d['deviation']}")
        for j, c in enumerate(d['causes'], 1):
            lines.append(f'  {i}.{j} cause: {c["text"]}')
            for k, q in enumerate(c['consequences'], 1):
                lines.append(f'    {i}.{j}.{k} consequence: {q["text"]}')
                lines += [f'      safeguard: {s["text"]}' for s in q['safeguards']]
                lines += [f'      recommendation: {r["text"]}' for r in q['recommendations']]
    return '\n'.join(lines)[:MAX_CHARS]


def _info(t, group, writes=False):
    return {'tool': t, 'group': group, 'writes': writes}


# Name -> the tool and what the viewer says about it. `writes` marks a tool that
# changes the study, so it is never granted by accident.
CATALOGUE = {
    'list_nodes': _info(chat.list_nodes, 'Nodes'),
    'show_node': _info(chat.show_node, 'Nodes'),
    'validation_report': _info(chat.validation_report, 'Nodes'),
    'list_edits': _info(chat.list_edits, 'Nodes'),
    'merge_nodes': _info(chat.merge_nodes, 'Nodes', writes=True),
    'rename_node': _info(chat.rename_node, 'Nodes', writes=True),
    'undo_last_edit': _info(chat.undo_last_edit, 'Nodes', writes=True),
    'node_inventory': _info(node_inventory, 'Drawing'),
    'interlock_table': _info(interlock_table, 'Drawing'),
    'pipe_links': _info(pipe_links, 'Drawing'),
    'study_package': _info(study_package, 'Documents'),
    'read_worksheet': _info(read_worksheet, 'Worksheet'),
}
READ_TOOLS = [name for name, info in CATALOGUE.items() if not info['writes']]
# Tools whose effect the viewer has to repaint for.
REPAINTS = set(chat.EDIT_TOOLS)


def describe():
    """The catalogue as the viewer lists it."""
    return [{'name': name, 'description': info['tool'].description.split('\n')[0], 'group': info['group'], 'writes': info['writes']}
            for name, info in CATALOGUE.items()]


def granted(names):
    return [CATALOGUE[n]['tool'] for n in names if n in CATALOGUE]


def drawing_context(job_id):
    """What every Bot is told about the drawing it is run on."""
    manifest = jobs.read_manifest(job_id) if jobs.job_dir(job_id).exists() else {}
    return f"Drawing: {manifest.get('fileName') or job_id} (study {job_id}).\n\nCurrent nodes:\n{chat.nodes_summary(job_id)}"


def repaint(job_id):
    return {'type': 'nodes', 'document': edits.current_document(job_id)}


def as_ag_ui(t):
    """A tool as AG-UI offers it to a remote agent: name, description, JSON-schema parameters.
    The injected `config` is ours, not the agent's, so it is left out."""
    schema = t.tool_call_schema.model_json_schema()
    schema.pop('title', None)
    return {'name': t.name, 'description': t.description, 'parameters': json.loads(json.dumps(schema))}
