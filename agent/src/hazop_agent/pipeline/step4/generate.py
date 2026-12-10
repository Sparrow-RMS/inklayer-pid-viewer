"""Step 4 — draft one node's HAZOP worksheet, on demand.

Runs after step 3 and never changes it: the node, its boundaries and its
required deviations are taken as fixed. One model call per node writes the
deviations, each with its causes (one per item, naming the valve, line or
equipment tag where it happens), each cause with its consequences, each
consequence with its safeguards and, where protection is missing, a
recommendation. Severity and likelihood are left to the team.

Inputs, all from the job's artifacts: the node's step 3 fields, its own
inventory items, the pipe links traced through them, the C&E table, the
study-package documents and an image cropped to the node; plus, when the
reference library has been built (pipeline/samples.py), its style guide and
the accepted rows for the same deviations, so the draft is written the way
accepted reports are. Code then checks
the draft (`check`) and turns it into worksheet rows (`to_drafts`).
"""
import json
import re

from .. import jobs
from ..documents import format_documents, study_documents
from ..llm import image_part, structured_call, text_part
from ..network import format_links
from ..pdf import load_pdf, render_region, to_data_url
from ..samples import prompt_section as style_reference
from ..step1.extract import normalize_tag
from ..step3 import rules
from ..step3.build_prompts import format_equipment_data, format_facts, format_interlocks, format_inventory
from .prompts import REPEAT_SCHEMA, REPEAT_SYSTEM_PROMPT, WORKSHEET_SCHEMA, WORKSHEET_SYSTEM_PROMPT

# Node fields from step 3 the model is given, as they are.
NODE_FIELDS = ('name', 'designIntent', 'boundaryFrom', 'boundaryTo', 'equipmentTags', 'designConditions', 'controlLoops',
               'interlockRefs', 'reliefDevices', 'parameters', 'vacuumProtection', 'operatingModes', 'utilitiesAsSafeguards',
               'typicalOfName', 'differencesFromTypical', 'revisedScope', 'unverified', 'levelSetpoints',
               'levelSetpointsByNode')
CROP_MARGIN = 0.03  # page fractions around the node's extent
CROP_PX = 2000
INTERNAL_ID = re.compile(r'\bp\d+-(?!node-)[a-z]+-\d+\b')  # step 1 entity ids (p0-vl-22), not node ids (p0-node-2)


def _locate(job_id, node_id):
    """(node, its page) from the node breakdown the viewer shows, with the
    reviewer's edits (merges, renames) applied: the consolidated one when it
    holds this id, else step 3's."""
    from ..edits import current_document
    for name in ('step3-consolidated', 'step3'):
        if jobs.has_artifact(job_id, name):
            for page in current_document(job_id, name)['pages']:
                for node in page['nodes']:
                    if node['id'] == node_id:
                        return node, page
    raise KeyError(f'no node {node_id} in job {job_id}; run the pipeline first')


def find_node(job_id, node_id):
    """(node, page index); see _locate."""
    node, page = _locate(job_id, node_id)
    return node, page['pageIndex']


def _page(doc, page_index):
    return next(p for p in doc['pages'] if p['pageIndex'] == page_index)


def required_deviations(node):
    """(parameter, guideword, detail) step 3 listed for the node (Step 6a)."""
    return [(d['parameter'], d['guideword'].upper(), d.get('detail') or d['parameter']) for d in (node.get('hazop') or {}).get('keyDeviations') or []]


def display_names(entities, by_id):
    """{id: name} for untagged items, e.g. '4" gate valve on 4"-OWS-011-A25A', so the model can
    cite them without internal ids. Given the whole sheet, so a name (and its " #2", " #3" for
    repeats) is the same in every node's worksheet."""
    by_tag = {e['tag']: e for e in by_id.values() if e.get('tag')}
    names, count = {}, {}
    for e in entities:
        if e.get('tag'):
            continue
        size = next((a['value'] for a in e.get('attributes') or [] if a['key'] == 'size'), '')
        name = f"{size} {e['type']}".strip()
        tagged = [n for c in e.get('connectsTo') or [] if (n := by_id.get(c) or by_tag.get(c)) and n.get('tag')]
        line = next((n for n in tagged if n['category'] == 'line'), None)
        if line or tagged:
            name += f" {'on' if line else 'at'} {(line or tagged[0])['tag']}"
        count[name] = count.get(name, 0) + 1
        names[e['id']] = name if count[name] == 1 else f'{name} #{count[name]}'
    return names


def _sheet_names(entities):
    return display_names(entities, {e['id']: e for e in entities})


def _network_page(job_id, page_index):
    """The page's traced network, or None: a page the tracer could not handle has none (network.trace_document)."""
    if not jobs.has_artifact(job_id, 'step1-network'):
        return None
    return next((p for p in jobs.read_effective(job_id, 'step1-network')['pages'] if p['pageIndex'] == page_index), None)


def _links(job_id, page_index, mine):
    """Traced pipe links that pass through the node."""
    network = _network_page(job_id, page_index)
    return [link for link in network['links'] if {link['from'], link['to'], *link['via']} & mine] if network else []


def _notes(step1_page):
    notes = (step1_page.get('drawingMeta') or {}).get('notes') or []
    return '\n'.join(f"- {n['ref']}: {n['text']}" for n in notes) or '(none)'


def node_inputs(job_id, node, page_index, pdf=None, others=()):
    """The model's input; `others` are the sheet's other nodes, named for "propagatesTo"."""
    step1 = _page(jobs.read_effective(job_id, 'step1'), page_index)
    sheet = _page(jobs.read_effective(job_id, 'step1b-sheet'), page_index)
    entities = step1['entities']
    mine = set(node['entityIds'])
    revised = {r['entityId'] for r in sheet['revisedScope']['entities']}
    hazop = node.get('hazop') or {}
    by_id = {e['id']: e for e in entities}
    own = [e for e in entities if e['id'] in mine]
    names = _sheet_names(entities)
    links = _links(job_id, page_index, mine)
    # format_inventory writes one line per entity, in order; the display name goes on the end of each untagged one.
    inventory = '\n'.join(line + (f' name="{names[e["id"]]}"' if e['id'] in names else '')
                          for e, line in zip(own, format_inventory(own, revised).split('\n'))) if own else '(no entities)'
    # Every other untagged item too: a cause or safeguard often sits in another node, and without
    # its name the model invents one ("Collection Pit", "discharge check valves").
    elsewhere = '\n'.join(f'- "{names[e["id"]]}" [{e["category"]}]'
                          for e in entities if e['id'] in names and e['id'] not in mine) or '(none)'
    parts = [
        text_part(f"The node:\n{node['label']}\n" + json.dumps({k: hazop[k] for k in NODE_FIELDS if k in hazop}, indent=1)),
        text_part('Required deviations (parameter / guide word: what step 3 noted):\n'
                  + ('\n'.join(f'- {p} / {g}: {d}' for p, g, d in required_deviations(node)) or '(none listed; use Step 6a)')),
        *([text_part(style)] if (style := style_reference(node, required_deviations(node))) else []),
        text_part('Entity inventory of this node (id [category] "tag" @x,y — type (attributes) connectsTo=[...] name="display name"). '
                  'The ids are internal: cite an item by its tag, or by its display name when it has no tag.\n' + inventory),
        text_part('Untagged items elsewhere on the sheet; cite them by these names:\n' + elsewhere),
        text_part('Equipment data blocks of the whole sheet, other nodes included:\n' + format_equipment_data(entities)),
        text_part('Drawing notes, as printed on the sheet (cite them by their ref):\n' + _notes(step1)),
        text_part('C&E / interlock table (rows assigned to this node: '
                  + (', '.join(hazop.get('interlockRefs') or []) or 'none') + '):\n' + format_interlocks(sheet['interlockTable'])),
        text_part('Computed facts for this sheet:\n' + format_facts(
            rules.control_loops(entities), rules.relief_devices(entities), rules.connectors(entities),
            rules.duplicate_trains(entities), by_id, rules.pressure_ratings(entities))),
        text_part('Other nodes on this sheet (use the id in "propagatesTo"):\n'
                  + ('\n'.join(f"- {n['id']}: {n['label']}" for n in others) or '(none)')),
    ]
    if _network_page(job_id, page_index):
        parts.append(text_part('Pipe links traced from the drawing through this node (-> is the flow direction where drawn):\n'
                               + format_links({'links': links}, entities)))
    documents = format_documents(study_documents(job_id))
    if documents:
        parts.append(text_part(documents))
    pdf = pdf or load_pdf(jobs.source_path(job_id))
    b = node['bbox']
    region = {'x': max(0.0, b['x'] - CROP_MARGIN), 'y': max(0.0, b['y'] - CROP_MARGIN)}
    region['width'] = min(1.0, b['x'] + b['width'] + CROP_MARGIN) - region['x']
    region['height'] = min(1.0, b['y'] + b['height'] + CROP_MARGIN) - region['y']
    parts.append(image_part(to_data_url(render_region(pdf[page_index], region, target_px=CROP_PX)['png'])))
    return parts


def check(draft, node, job_id, page_index):
    """Warnings on a draft: causes naming no tag, tags not on the drawing,
    required deviations left out, references to ids that do not exist,
    internal ids written into the text, production or quality outcomes given a time."""
    step1 = _page(jobs.read_effective(job_id, 'step1'), page_index)
    sheet = _page(jobs.read_effective(job_id, 'step1b-sheet'), page_index)
    known = {normalize_tag(e['tag']) for e in step1['entities'] if e.get('tag')}
    known |= {normalize_tag(r['ref']) for r in sheet['interlockTable']['interlocks']}
    known |= {normalize_tag(n) for n in _sheet_names(step1['entities']).values()}
    notes = (step1.get('drawingMeta') or {}).get('notes') or []
    known |= {normalize_tag(t) for n in notes for t in (n['ref'], f"Note {n['ref']}")}  # "GENERAL 4", "Note 9"
    recs = {r['id'] for r in draft['recommendations']}
    # Which nodes hold each tag, so a safeguard borrowed from another node (another tank's switch) is pointed out.
    _, page = _locate(job_id, node['id'])
    tag_of = {e['id']: normalize_tag(e['tag']) for e in step1['entities'] if e.get('tag')}
    nodes_of, label_of = {}, {n['id']: n['label'] for n in page['nodes']}
    for n in page['nodes']:
        for i in n['entityIds']:
            if i in tag_of:
                nodes_of.setdefault(tag_of[i], set()).add(n['id'])
    untagged, unknown, refs, seen, borrowed = [], [], [], set(), {}
    for d in draft['deviations']:
        if d['credible'] and not d['causes']:
            refs.append(f"{d['ref']} is credible but has no cause")
        for c in d['causes']:
            if not c['tags']:
                untagged.append(f"{d['guideword']} {d['deviation']}: {c['cause'][:70]}")
            unknown += [t for t in c['tags'] if normalize_tag(t) not in known]
            if c['sameAs'] and c['sameAs'] not in seen:
                refs.append(f"{d['ref']}/{c['id']}: sameAs {c['sameAs']} is not an earlier cause")
            seen.add(c['id'])
            refs += [f"{d['ref']}/{c['id']}: recommendation {r} is not defined"
                     for q in c['consequences'] for r in q['recommendationRefs'] if r not in recs]
            refs += [f"{d['ref']}/{c['id']}: {q['impact']} outcome given time \"{q['timeToConsequence']}\"; it takes \"not applicable\""
                     for q in c['consequences'] if q['impact'] in ('production', 'quality') and q['timeToConsequence'] != 'not applicable']
            for q in c['consequences']:
                for s in q['safeguards']:
                    if s['credit'] == 'not credited':
                        continue  # only a protection given credit matters here
                    foreign = tuple(t for t in re.split(r'\s*[/,]\s*', s['tag']) if t.strip()
                                    and (owners := nodes_of.get(normalize_tag(t))) and node['id'] not in owners)
                    if foreign:
                        borrowed.setdefault(foreign, []).append(f"{d['ref']}/{c['id']}")
    out = []
    if untagged:
        out.append(f"{len(untagged)} cause(s) name no valve, line or equipment tag: " + '; '.join(untagged[:6]) + (' …' if len(untagged) > 6 else ''))
    if unknown:
        out.append('Tags not found on the drawing: ' + ', '.join(dict.fromkeys(unknown)))
    have = {(d['parameter'], d['guideword']) for d in draft['deviations']}
    missing = [f'{g} {p}' for p, g, _ in required_deviations(node) if (p, g) not in have]
    if missing:
        out.append('Required deviations not drafted: ' + ', '.join(dict.fromkeys(missing)))
    internal = sorted(set(INTERNAL_ID.findall(json.dumps(draft))))
    if internal:
        out.append('Internal ids written into the draft: ' + ', '.join(internal))
    for tags, where_used in borrowed.items():
        owners = ', '.join(sorted({label_of[o] for t in tags for o in nodes_of[normalize_tag(t)]}))
        refs.append(f"Needs validation: {', '.join(dict.fromkeys(where_used))} credit {', '.join(tags)}, which belong to {owners}, "
                    f"not this node; confirm on the drawing which equipment they serve")
    return out + refs


def _cause_text(cause, tags):
    """The cause, with any of its tags the sentence does not already name."""
    text = cause.strip()
    extra = [t for t in tags if t.strip() and t.strip().lower() not in text.lower()]
    return f"{text} ({', '.join(extra)})" if extra else text


def _consequence_text(q):
    """The consequence with its growth, rate, time and basis, and where it propagates.
    "not applicable" growth and time (production and quality outcomes) are left out."""
    basis, time, rate = q['timeBasis'].strip(), q['timeToConsequence'], q['rate'].strip()
    timing = basis if basis.upper().startswith(time.upper()) else time + (f': {basis}' if basis else '')  # no "UNVERIFIED: UNVERIFIED: needs ..."
    bits = ([q['growth']] if q['growth'] != 'not applicable' else []) + ([f'rate {rate}'] if rate else []) \
        + ([timing] if time != 'not applicable' else [])
    text = q['consequence'].strip() + (f" [{'; '.join(bits)}]" if bits else '')
    return text + (f" Propagates to {q['propagatesTo'].strip()}." if q['propagatesTo'].strip() else '')


def _safeguard_text(s):
    """"<tag> — <action>", with the verdict and reason unless it is credited."""
    text = f"{s['tag'].strip()} — {s['action'].strip()}"
    if s['credit'] == 'credited':
        return text
    reason = re.sub(r'^\s*(not credited|credit after verification)\s*:\s*', '', s['reason'].strip(), flags=re.I)
    return f"{text} ({s['credit'].upper()}: {reason})"


def to_drafts(draft, node):
    """Worksheet rows (the bulk-create shape) from a draft. The rows hold text
    only, so the structure is written into it: growth, rate and time on the
    consequence, the credit verdict on the safeguard, recommendations resolved
    from their ids, and a "sameAs" cause given the consequences it points to.
    The structured draft itself is kept in the step 4 artifact."""
    recs = {r['id']: r['action'].strip() for r in draft['recommendations']}
    consequences_of = {}  # cause id -> its consequences, for later "sameAs" causes

    def consequences(c):
        own = c['consequences'] or consequences_of.get(c['sameAs'], [])
        consequences_of[c['id']] = own
        return [{
            'text': _consequence_text(q),
            'safeguards': [{'text': _safeguard_text(s)} for s in q['safeguards'] if s['tag'].strip()],
            'recommendations': [{'text': recs[r]} for r in dict.fromkeys(q['recommendationRefs']) if recs.get(r)],
        } for q in own]

    row_causes = {}  # (deviation number, cause number) -> the row's cause, for the notes

    def causes(d):
        if not d['credible']:
            return [{'text': f"Not credible: {d['notCredibleReason'].strip()}", 'consequences': []}]
        out = []
        for c in d['causes']:
            if c['cause'].strip():
                row_causes[_number(d['ref']), _number(c['id'])] = cause = {'text': _cause_text(c['cause'], c['tags']), 'consequences': consequences(c)}
                out.append(cause)
        return out

    def deviation(d):
        mode = d['mode'].strip()
        # Mode kept in the text: v2 may draft one deviation per mode, and rows are matched by guideword + text.
        return d['deviation'].strip() + (f' ({mode})' if mode and mode.lower() != 'all modes' else '')

    rows = [{
        'nodeId': node['id'],
        'nodeLabel': node['label'],
        'parameter': d['parameter'].title(),
        'guideword': d['guideword'].upper(),
        'deviation': deviation(d),
        'causes': causes(d),
    } for d in draft['deviations']]
    by_deviation = {_number(d['ref']): row for d, row in zip(draft['deviations'], rows)}
    for idx, (note, refs) in enumerate(note_items(draft)):
        targets, complete = _note_targets(refs, by_deviation, row_causes)
        for target in {id(t): t for t in targets}.values():
            # idx: which note of the draft, for the banner; partial: a ref of it named nothing, so the banner keeps it too
            target.setdefault('notes', []).append({**note, 'idx': idx, **({} if complete else {'partial': True})})
    return rows


def _number(ref):
    return int(re.sub(r'\D', '', ref) or -1)


def _note_targets(refs, by_deviation, row_causes):
    """(rows and causes a note's refs name, whether every ref named a deviation of the draft). A ref is "D06", "D06/C07",
    "D08/C20-C22" (also with an en dash) or several of them joined by "," or ";" ("D08/C20, C21" keeps D08). A ref whose
    cause is not a row's cause names its deviation."""
    out, complete, dev = [], True, None
    for part in (p for ref in refs for p in re.split(r'[,;]', ref) if p.strip()):
        m = re.fullmatch(r'\s*(D\d+)\s*(?:/(.*))?', part, re.I)
        if m:
            dev, spec = _number(m[1]), m[2]
        elif dev is not None and re.fullmatch(r'\s*C?\d+.*', part, re.I):
            spec = part
        else:
            dev, spec = None, None
        row = by_deviation.get(dev)
        if row is None:
            complete = False
            continue
        numbers = set()
        for a, b in re.findall(r'C?(\d+)(?:\s*[-–]\s*C?(\d+))?', spec or '', re.I):
            numbers.update(range(int(a), min(int(b or a), int(a) + 200) + 1))
        out += [row_causes[k] for n in sorted(numbers) if (k := (dev, n)) in row_causes] or [row]
    return out, complete


def note_items(draft):
    """[(note, refs)] for the draft's information needs, then its actions to verify; `note` has the worksheet note's fields."""
    return [({'kind': 'information', 'item': i['item'], 'blocks': i['blocks'], 'decides': i.get('decides', ''), 'source': i['source']},
             i['neededFor']) for i in draft['informationNeeds']] + \
           [({'kind': 'action', 'item': a['item'], 'blocks': '', 'decides': '', 'source': a['source']}, a.get('refines', []))
            for a in draft.get('actionsToVerify', [])]


def notes_text(draft, attached=()):
    """The draft's notes, with its information needs and actions to verify, for the reviewer. `attached` are the
    indexes (see note_items) already shown on a row; those are left out."""
    lines = [draft['notes'].strip()] if draft['notes'].strip() else []
    for idx, (n, refs) in enumerate(note_items(draft)):
        if idx in attached:
            continue
        lines.append(f"Information needed{' (' + n['decides'] + ')' if n['decides'] else ''}: {n['item']}; blocks {n['blocks']}; "
                     f"for {', '.join(refs) or '—'}; source: {n['source']}" if n['kind'] == 'information'
                     else f"Action to verify: {n['item']}; source: {n['source']}")
    return '\n'.join(lines)


async def generate(job_id, node_id, model=None):
    """Drafts one node's worksheet. Returns {node, draft, warnings, notes, rows}
    and keeps the draft as the job artifact `step4-worksheet-<node id>`."""
    node, page = _locate(job_id, node_id)
    page_index = page['pageIndex']
    others = [n for n in page['nodes'] if n['id'] != node_id]
    draft = await structured_call(system=WORKSHEET_SYSTEM_PROMPT, schema=WORKSHEET_SCHEMA, schema_name='hazop_worksheet',
                                  content=node_inputs(job_id, node, page_index, others=others), model=model)
    warnings = check(draft, node, job_id, page_index)
    jobs.write_artifact(job_id, f'step4-worksheet-{node_id}', {
        'step': 'step4-worksheet', 'nodeId': node_id, 'nodeLabel': node['label'], 'generatedAt': jobs.now_iso(),
        'draft': draft, 'warnings': warnings})
    return {'node': node, 'draft': draft, 'warnings': warnings, 'notes': notes_text(draft), 'rows': to_drafts(draft, node)}


async def judge_repeats(existing, asked, model=None):
    """One model call: which drafted rows repeat a row already on the node. `existing` is the node's worksheet rows
    (with causes), `asked` is {i: drafted row}. Both are listed in full. Returns {i: (verdict, existing deviation id
    or None, [indexes of the drafted causes to add])}; a row the model did not answer validly is left out.
    The model returns ids only."""
    # shortcut: every existing row is sent (a node has ~15-40); past ~60 rows, pick candidates with embeddings
    # (text-embedding-3-small) first.
    eids = {f'E{k}': e['id'] for k, e in enumerate(existing, 1)}
    lines = ['Existing rows:']
    for k, e in enumerate(existing, 1):
        lines += [f"E{k} [{e['parameter']} / {e['guideword']}] {e['deviation']}", *(f"    - {c['text']}" for c in e['causes'])]
    lines += ['', 'Drafted rows:']
    for i, row in asked.items():
        lines += [f"N{i} [{row['parameter']} / {row['guideword']}] {row['deviation']}",
                  *(f"    N{i}.C{j}: {c['text']}" for j, c in enumerate(row['causes'], 1))]
    reply = await structured_call(system=REPEAT_SYSTEM_PROMPT, schema=REPEAT_SCHEMA, schema_name='hazop_repeats',
                                  content=[text_part('\n'.join(lines))], model=model)
    out = {}
    for r in reply['rows']:
        m = re.fullmatch(r'N(\d+)', r['row'].strip().upper())
        i = int(m[1]) if m else None
        if i not in asked or i in out:
            continue  # not a row we asked about, or already answered
        if r['verdict'] == 'different':
            out[i] = ('different', None, [])
            continue
        target = eids.get(r['existing'].strip().upper())
        if target is None:
            continue  # named a row it was not shown
        if r['verdict'] != 'same_adds':
            out[i] = ('same', target, [])
            continue
        index = {f'N{i}.C{j + 1}': j for j in range(len(asked[i]['causes']))}
        named = [x.strip().upper() for x in r['newCauses']]
        if not named or any(x not in index for x in named):
            continue  # no causes, or one that is not this row's: no answer, so save() adds the row and says so
        out[i] = ('same_adds', target, sorted({index[x] for x in named}))
    return out
