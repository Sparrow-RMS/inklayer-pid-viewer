"""Agentic extraction harness: a LangChain Deep Agent reads one P&ID and writes the step 1 inventory,
the interlock table and the HAZOP node breakdown in one run.

    uv run python -m hazop_agent.harness <drawing.pdf> --variant B [--model gpt-6-luna]
        [--minutes 10] [--max-usd 2] [--offline] [--packages opencv-python-headless,numpy]

The agent gets Deep Agents' file tools (rooted at the run folder), a shell whose
commands run in a sandbox (harness/sandbox.py: Codex's Windows sandbox, or bubblewrap on Linux; or, with
HARNESS_SANDBOX=e2b, an E2B cloud VM: harness/e2b_shell.py), its to-do list,
and sub-agents. Variant B gets the drawing, its text layer and the legend; A also
gets the drawn vector strokes and the pipeline's traced pipe network. Each run gets
its own folder, <pdf dir>/runs/<variant>-<UTC stamp>/, which is both the agent's
workspace and the full record of the run:

    trace/events.jsonl    every graph update (messages, tool calls, tool results), stamped
    trace/timeline.md     the same, readable: reasoning, messages, tool calls with results
    trace/packages.txt    packages the agent installed on top of the base set
    scratch/              every script and image the agent made; scratch/commands/ holds every shell command
    output/entities.json  its inventory; step1.json and step1-network.json are assembled from it
    output/interlocks.json, output/nodes.json
                          its C&E table and nodes; sheet.json and step3.json are assembled from them
                          (harness/check_nodes.py, which also checks them during the run)
    run.json              settings, timings, token usage, cost, why it stopped, LangSmith status

With LANGSMITH_TRACING=true in agent/.env the run is traced to LangSmith by
LangGraph itself, and read back afterwards to confirm it arrived.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import cli
from ..pipeline import network
from ..pipeline.pdf import extract_text_items, extract_vector_segments, load_pdf, page_geometry
from ..pipeline.sheet.revisions import cloud_regions, red_text_ids, scan_page
from .check_nodes import build_nodes, load_step1
from .e2b_shell import E2B_BASIS, E2B_CREDIT_USD, E2BShell, ledger_append, ledger_spent
from .langsmith_hide import hide_images_in_langsmith
from .prices import PRICES

HERE = Path(__file__).parent
LEGEND = HERE.parent / 'docs' / 'nomenclature.md'
NODE_RULES = HERE.parent / 'pipeline' / 'step3' / 'node_rules.md'
BASE_PACKAGES = ['pymupdf']
VARIANT_INPUTS = {
    'A': ('- `/input/vectors.json`: every straight stroke drawn on the page (page fractions), from the PDF itself.\n'
          '- `/input/network.json`: the pipe network a deterministic tracer built from those strokes (runs, junctions,\n'
          '  flow arrows, line numbers beside pipes). It can be wrong at symbols and crossings; check it against the image.'),
    'B': '',
}
SYSTEM = ('You are a meticulous P&ID reader working in a sandboxed folder. Follow /TASK.md exactly. Look at the drawing '
          'by rendering regions and reading the PNGs; do not rely on the text layer alone. Stop as soon as kit\\check.py '
          'passes, kit\\check_nodes.py reports no errors and every warning is answered. The time limit is a cap, not a target.')


# In an E2B VM the shell's `/` is the VM's root, not the run folder (the file tools' `/`), and the shell starts in the run folder.
E2B_PATHS = ('File tools take paths like `/scratch/x`, but shell commands, and the scripts you write, run inside the run folder: '
             'use relative paths there (`scratch/x`, `kit/render.py`, `input/page.json`), never a leading slash.')


def for_platform(text, bash=None, e2b=False):
    """The prompts are written for Windows PowerShell and `kit\\x.py` paths; with bash (the default on Linux, and in an E2B VM) paths use /."""
    if bash is None:
        bash = e2b or os.name != 'nt'
    if not bash:
        return text
    text = text.replace('**Windows PowerShell** command', '**bash** command')
    shell_note = '(a plain bash shell: run one command at a time)'
    text = text.replace('(not bash: no heredocs, no `&&`)', f'{shell_note} {E2B_PATHS}' if e2b else shell_note)
    return re.sub(r'\b(kit|scratch)\\', r'\1/', text)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m hazop_agent.harness')
    ap.add_argument('pdf', type=Path)
    ap.add_argument('--variant', choices=sorted(VARIANT_INPUTS), required=True)
    ap.add_argument('--model', default='gpt-6-luna', choices=sorted(PRICES))  # the cost cap needs a known price
    ap.add_argument('--effort', default='medium')
    ap.add_argument('--minutes', type=float, default=10)
    ap.add_argument('--max-usd', type=float, default=2.0)
    ap.add_argument('--offline', action='store_true', help='no network inside the sandbox')
    ap.add_argument('--packages', default='', help='extra packages to preinstall, comma separated')
    args = ap.parse_args(argv)
    cli._load_env()
    if not os.environ.get('OPENAI_API_KEY'):
        sys.exit('OPENAI_API_KEY is not set (agent/.env)')
    mode = os.environ.get('HARNESS_SANDBOX') or 'local'
    if mode not in ('local', 'e2b'):
        sys.exit(f'HARNESS_SANDBOX must be local or e2b, not {mode!r}')
    e2b = mode == 'e2b'
    if e2b and args.minutes > 50:  # the free tier caps a VM's life at 1 hour, and setup and a margin take 10 minutes of it
        sys.exit(f'--minutes {args.minutes:g} is too long for an E2B sandbox: at most 50')
    if e2b and args.offline and not os.environ.get('HARNESS_E2B_TEMPLATE'):
        sys.exit('--offline with E2B needs HARNESS_E2B_TEMPLATE, a template that already has pymupdf: pymupdf cannot be installed offline')

    began = time.time()
    run_dir = args.pdf.resolve().parent / 'runs' / f"{args.variant}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    packages = BASE_PACKAGES + [p.strip() for p in args.packages.split(',') if p.strip()]
    print(f'run folder: {run_dir}', flush=True)
    prepare(run_dir, args.pdf, args.variant, args.minutes, packages, e2b)
    shell = None
    if e2b:
        shell = E2BShell(run_dir, network=not args.offline, minutes=args.minutes, packages=packages)  # prints `e2b sandbox: <id>`
    record, ledger = {}, os.environ.get('HARNESS_LEDGER')  # the app names the credit ledger; a run from the command line has none
    try:
        before = shell.freeze() if shell else freeze(run_dir)
        started = time.time()
        record = run_agent(run_dir, args, shell)
        record['wallSeconds'] = round(time.time() - started, 1)
        after = shell.freeze() if shell else freeze(run_dir)
    finally:
        if shell:
            shell.close()  # the last pull into run_dir, then the VM is killed; before the timeline and assembly read run_dir
            if ledger:  # in finally: a run that failed also used the VM
                used = shell.summary()
                ledger_append(ledger, {'ts': _iso(time.time()), 'run': run_dir.name, 'runId': record.get('runId'), 'sandboxId': shell.id,
                                       'sandboxSeconds': used['sandboxSeconds'], 'e2bUsd': used['e2bUsd'], 'modelUsd': record.get('costUsd') or 0})

    added = sorted(set(after) - set(before))
    (run_dir / 'trace' / 'packages.txt').write_text('\n'.join(added) + '\n', encoding='utf-8')
    write_timeline(run_dir)
    record['timing'], record['cost'] = timing_and_cost(record, shell, began, started, time.time(), ledger)
    record['sandbox'] = ({'kind': 'e2b', 'id': shell.id, 'finalPull': 'ok' if shell.final_pull_ok else 'failed',
                          'freeze': 'failed' if shell.freeze_failed else 'ok'} if shell else {'kind': 'local'})
    record.update(settings={k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
                  prices=PRICES[args.model], basePackages=packages, installedPackages=added, output=assemble(run_dir, args))
    record['langsmith'] = check_langsmith(record.get('runId'))
    (run_dir / 'run.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    print(json.dumps({k: record.get(k) for k in ('stopReason', 'error', 'wallSeconds', 'usage', 'costUsd', 'timing', 'cost', 'output', 'langsmith')}, indent=2))


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec='seconds')


def timing_and_cost(record, shell, began, agent_started, ended, ledger=None):
    """run.json's `timing` and `cost`. The E2B part is an estimate (see e2b_shell.E2B_BASIS); a local run costs the model only."""
    box = shell.summary() if shell else {}
    timing = {'startedAt': _iso(began), 'endedAt': _iso(ended), 'wallSeconds': round(ended - began, 1), 'setupSeconds': round(agent_started - began, 1),
              'agentSeconds': record.get('wallSeconds'), **{k: box.get(k) for k in ('sandboxSeconds', 'sandboxSetupSeconds', 'e2bCallsMs', 'commands', 'fileToolCalls', 'pulls')}}
    model, e2b = record.get('costUsd') or 0, box.get('e2bUsd', 0)
    cost = {'modelUsd': model, 'e2bUsd': e2b, 'totalUsd': round(model + e2b, 4), 'e2bBasis': E2B_BASIS, 'e2bSpentUsdTotal': None, 'e2bCreditRemainingEstimateUsd': None}
    if shell and ledger:  # the ledger holds every E2B run of this organisation, this one included
        cost['e2bSpentUsdTotal'] = ledger_spent(ledger)
        cost['e2bCreditRemainingEstimateUsd'] = round(E2B_CREDIT_USD - cost['e2bSpentUsdTotal'], 4)  # an estimate: the dashboard has the real balance
    return timing, cost


# In an E2B run the agent's kit/check*.py are not run in the VM (it has no pipeline code); the shell runs them on the host.
E2B_STUB = 'import sys\nprint("run `python kit/{name}` as a command on its own (no pipes or &&)")\nsys.exit(2)\n'


def prepare(run_dir, pdf, variant, minutes, packages, e2b=False):
    for sub in ('input', 'kit', 'scratch', 'output', 'trace'):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    shutil.copy(pdf, run_dir / 'input' / 'drawing.pdf')
    page = load_pdf(pdf)[0]
    text_items = extract_text_items(page, 0)
    _dump(run_dir / 'input' / 'page.json', page_geometry(page, 0))
    _dump(run_dir / 'input' / 'text_items.json', text_items)
    shutil.copy(LEGEND, run_dir / 'input' / 'legend.md')
    shutil.copy(NODE_RULES, run_dir / 'input' / 'node_rules.md')
    marks = scan_page(page, 0)
    _dump(run_dir / 'input' / 'revised.json', {'redTextIds': red_text_ids(marks, text_items),
                                               'revisionClouds': cloud_regions(marks['segments']),
                                               'redSegments': len(marks['segments'])})
    if variant == 'A':
        _dump(run_dir / 'input' / 'vectors.json', extract_vector_segments(page, 0))
        _dump(run_dir / 'input' / 'network.json', network.trace_page(page, 0, [], text_items))
    for f in (HERE / 'kit').glob('*.py'):
        # check_nodes.py runs the pipeline's checks in this (host) Python; the sandbox venv lacks the package.
        text = E2B_STUB.format(name=f.name) if e2b and f.name in ('check.py', 'check_nodes.py') else f.read_text(encoding='utf-8').replace('{host_python}', sys.executable)
        (run_dir / 'kit' / f.name).write_text(text, encoding='utf-8')
    task = (HERE / 'TASK.md').read_text(encoding='utf-8')
    (run_dir / 'TASK.md').write_text(for_platform(task, e2b=e2b).replace('{minutes}', f'{minutes:g}').replace('{variant_inputs}', VARIANT_INPUTS[variant]),
                                     encoding='utf-8')
    # The region sub-agents' system prompt, kept in the run folder as the record of what they saw.
    region = (HERE / 'REGION.md').read_text(encoding='utf-8')
    (run_dir / 'REGION.md').write_text(for_platform(region, e2b=e2b).replace('{variant_inputs}', VARIANT_INPUTS[variant])
                                       .replace('{legend}', LEGEND.read_text(encoding='utf-8')), encoding='utf-8')
    if e2b:  # the VM makes its own venv
        return
    uv = os.environ.get('UV') or shutil.which('uv')
    subprocess.run([uv, 'venv', str(run_dir / '.venv'), '--python', sys.executable, '--quiet'], check=True)
    subprocess.run([uv, 'pip', 'install', '--python', str(run_dir / '.venv'), '--quiet', *packages], check=True)


def freeze(run_dir):
    uv = os.environ.get('UV') or shutil.which('uv')
    out = subprocess.run([uv, 'pip', 'freeze', '--python', str(run_dir / '.venv')], capture_output=True, text=True, check=True)
    return [line for line in out.stdout.splitlines() if line.strip()]


def run_agent(run_dir, args, shell=None):
    """Streams the agent, writing every update to trace/events.jsonl, and stops it at the time or cost limit.
    `shell` is the E2B shell when the run uses one; otherwise the commands run in the local sandbox."""
    from deepagents import create_deep_agent
    from langchain_openai import ChatOpenAI

    hide_images_in_langsmith()  # only if tracing is on: LangSmith refuses a trace over 20 MB, and the PNGs the agent reads are most of it

    from .sandbox import SandboxedShell

    # A hung or rate-limited call fails within minutes instead of blocking past the run's own time and cost caps.
    model = ChatOpenAI(model=args.model, use_responses_api=True, reasoning={'effort': args.effort, 'summary': 'auto'},
                       timeout=180, max_retries=2)
    # One fixed prompt for every region sub-agent: they start working at once, and the shared prefix is cached.
    region = {'name': 'region', 'system_prompt': (run_dir / 'REGION.md').read_text(encoding='utf-8'),
              'description': 'Inventories one region of the drawing (give its name, box, neighbours and the shared '
                             'pipes it owns) and writes scratch/regions/<region>.json.'}
    agent = create_deep_agent(model=model, backend=shell or SandboxedShell(run_dir, network=not args.offline),
                              system_prompt=for_platform(SYSTEM + (' ' + E2B_PATHS if shell else ''), e2b=bool(shell)), name='pid-extractor', subagents=[region])
    run_id = uuid.uuid4()
    config = {'run_id': run_id, 'run_name': f'harness {args.variant} {run_dir.name}', 'recursion_limit': 1000,
              'tags': ['harness', f'variant-{args.variant}'],
              'metadata': {'variant': args.variant, 'model': args.model, 'runDir': str(run_dir), 'drawing': args.pdf.name}}
    task = (run_dir / 'TASK.md').read_text(encoding='utf-8')
    deadline, usage, reason, error = time.time() + args.minutes * 60, {}, None, None
    with open(run_dir / 'trace' / 'events.jsonl', 'w', encoding='utf-8') as out:
        try:
            # subgraphs=True: sub-agents started by the `task` tool stream their own steps, so their
            # tokens count toward the limits and their steps land in the trace; namespace () is the main agent.
            for namespace, update in agent.stream({'messages': [{'role': 'user', 'content': task}]}, config,
                                                  stream_mode='updates', subgraphs=True):
                for node, change in (update or {}).items():
                    for msg in _messages(change):
                        _add_usage(usage, getattr(msg, 'usage_metadata', None))
                        out.write(json.dumps({'t': time.time(), 'namespace': list(namespace), 'node': node,
                                              'message': _plain(msg)}) + '\n')
                    out.flush()
                cost = cost_usd(usage, PRICES[args.model])
                if time.time() > deadline:
                    reason = f'time limit ({args.minutes:g} min)'
                elif cost > args.max_usd:
                    reason = f'cost limit (${args.max_usd:g})'
                if reason:
                    break  # closing the stream stops the graph after the current step
        except Exception as err:  # noqa: BLE001  # reason: a model or tool failure must still leave a full local record
            error = f'{type(err).__name__}: {err}'
    return {'runId': str(run_id), 'stopReason': reason or ('error' if error else 'finished'), 'error': error,
            'usage': usage, 'costUsd': round(cost_usd(usage, PRICES[args.model]), 4)}


def _messages(change):
    if isinstance(change, dict):
        msgs = change.get('messages') or []
        return msgs.value if hasattr(msgs, 'value') else msgs
    return []


def _plain(msg):
    """A JSON-safe copy of a message; image data is replaced by its size (the PNG stays in scratch/)."""
    from langchain_core.messages import message_to_dict

    def strip(v):
        if isinstance(v, dict):
            return {k: (f'<{len(x)} chars of base64>' if k in ('base64', 'data', 'image_url') and isinstance(x, str) and len(x) > 500
                        else strip(x)) for k, x in v.items()}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    try:
        return strip(message_to_dict(msg))
    except Exception:  # noqa: BLE001  # reason: an unknown message type is still recorded, as text
        return {'type': type(msg).__name__, 'repr': repr(msg)[:4000]}


def _add_usage(total, u):
    if not u:
        return
    details = u.get('input_token_details') or {}
    for k, v in (('input_tokens', u.get('input_tokens')), ('output_tokens', u.get('output_tokens')),
                 ('cache_read', details.get('cache_read')), ('cache_creation', details.get('cache_creation')),
                 ('reasoning', (u.get('output_token_details') or {}).get('reasoning'))):
        total[k] = total.get(k, 0) + (v or 0)


def cost_usd(u, p):
    cached, written = u.get('cache_read', 0), u.get('cache_creation', 0)
    fresh = u.get('input_tokens', 0) - cached - written
    return (fresh * p['in'] + cached * p['cached'] + written * p['cache_write'] + u.get('output_tokens', 0) * p['out']) / 1e6


def write_timeline(run_dir):
    """trace/timeline.md: the run as a person would read it."""
    events = _jsonl(run_dir / 'trace' / 'events.jsonl')
    t0 = events[0]['t'] if events else 0
    lines = [f'# Timeline of {run_dir.name}', '']
    for e in events:
        m = e['message'].get('data') or {}
        stamp = f"[{e['t'] - t0:6.0f}s]" + (f" (sub-agent {e['namespace'][0][-6:]})" if e.get('namespace') else '')
        kind = e['message'].get('type')
        if kind == 'ai':
            for block in m.get('content') if isinstance(m.get('content'), list) else [{'type': 'text', 'text': m.get('content')}]:
                if block.get('type') == 'reasoning':
                    text = ' '.join(s.get('text', '') for s in block.get('summary') or []) or block.get('reasoning', '')
                    if text:
                        lines += [f'{stamp} *reasoning:* {text}', '']
                elif block.get('type') == 'text' and block.get('text'):
                    lines += [f'{stamp} **agent:** {block["text"]}', '']
            for call in m.get('tool_calls') or []:
                lines += [f"{stamp} **{call['name']}** `{json.dumps(call['args'])[:1500]}`", '']
        elif kind == 'tool':
            content = m.get('content')
            text = content if isinstance(content, str) else json.dumps(content)
            if len(text) > 2500:
                text = text[:2500] + f' ... ({len(text) - 2500} more characters in events.jsonl)'
            lines += [f"{stamp} result of {m.get('name')}:", '```', text, '```', '']
    (run_dir / 'trace' / 'timeline.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def assemble(run_dir, args):
    """The agent's output -> step1.json, step1-network.json, sheet.json and step3.json, like a pipeline run."""
    if not (run_dir / 'output' / 'entities.json').exists():
        return {'status': 'no output'}
    try:
        doc, step1, network_doc = load_step1(run_dir, args.pdf.name, {'variant': args.variant, 'model': args.model, 'runDir': str(run_dir)})
    except ValueError as err:
        return {'status': f'unreadable output: {err}'}
    _dump(run_dir / 'step1.json', step1)
    _dump(run_dir / 'step1-network.json', network_doc)
    page = step1['pages'][0]
    entities = page['entities']
    out = {'status': 'assembled', 'entities': len(entities), 'anchored': sum(e['anchored'] for e in entities),
           'withConnections': sum(bool(e['resolvedConnections']) for e in entities),
           'invalidAnchors': page['diagnostics']['invalidAnchors']}
    try:
        built = build_nodes(run_dir, doc, step1, network_doc)
    except ValueError as err:
        return {**out, 'nodes': f'unreadable output: {err}'}
    _dump(run_dir / 'sheet.json', built['sheet'])
    out['interlocks'] = built['sheet']['totals']['interlocks']
    if built['step3']:
        _dump(run_dir / 'step3.json', built['step3'])
        out.update(nodes=built['step3']['totals']['nodes'], nodeErrors=built['step3']['totals']['errors'],
                   nodeWarnings=built['step3']['totals']['warnings'])
    if built['problems']:
        out['nodeProblems'] = built['problems']
    return out


def check_langsmith(run_id):
    """Confirms the run reached LangSmith (LangGraph traces it when LANGSMITH_TRACING=true)."""
    from langsmith.utils import tracing_is_enabled
    if not tracing_is_enabled():
        return {'status': 'off (no LangSmith tracing variable set); local trace only'}
    try:
        from langchain_core.tracers.langchain import wait_for_all_tracers
        from langsmith import Client
        wait_for_all_tracers()
        client = Client()
        stored = client.read_run(run_id)
        return {'status': 'sent and read back', 'runId': run_id, 'url': client.get_run_url(run=stored)}
    except Exception as err:  # noqa: BLE001  # reason: report why the upload can't be confirmed; the local trace is complete
        return {'status': f'not confirmed: {type(err).__name__}: {str(err)[:300]}'}


def _dump(path, data):
    path.write_text(json.dumps(data, indent=1), encoding='utf-8')


def _jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


if __name__ == '__main__':
    main()
