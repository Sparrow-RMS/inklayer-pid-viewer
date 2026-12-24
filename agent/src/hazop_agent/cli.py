"""Command line entry point for the HAZOP node agent.

Commands that work on drawings name the organisation they work for with --tenant (its
name, or its id from `list-tenants`); there is no default organisation:

    uv run hazop-agent run drawing.pdf --tenant "Sparrow (internal)"   # full pipeline, reusing cached steps
    uv run hazop-agent run <jobId> --tenant Acme --max-nodes 9         # add consolidation to an existing job
    uv run hazop-agent run <jobId> --tenant Acme --replay              # re-apply deterministic rules, no model calls
    uv run hazop-agent run <jobId> --tenant Acme --force-from step2    # redo step 2 onward
    uv run hazop-agent worksheet <jobId> p0-node-1 --tenant Acme       # step 4: draft a node's HAZOP worksheet (--save adds it)
    uv run hazop-agent list --tenant Acme                              # the organisation's jobs on disk
    uv run hazop-agent samples                         # build the reference library from docs/hazop_samples/
    uv run hazop-agent graph                           # print the graph as Mermaid
    uv run hazop-agent serve                           # HTTP endpoint for the viewer (AGENT_PORT, default 4002)

Platform operators (Sparrow's sales and ops) manage organisations; passwords are prompted for:

    uv run hazop-agent create-operator --email you@sparrow.example     # an operator (or reset its password)
    uv run hazop-agent create-tenant --name "Acme" --admin-email a@acme.example --operator you@sparrow.example [--seats 10 --region eu --contract-end 2027-12-31]
    uv run hazop-agent add-admin --tenant "Acme" --email b@acme.example  # another admin (or reset an admin's password)
    uv run hazop-agent set-tenant-status --tenant "Acme" --status suspended|active
    uv run hazop-agent list-tenants
    uv run hazop-agent map-grasim-organisation --org-id 1 --tenant "Grasim"   # where that Grasim organisation's people sign in

Artifacts live in data/jobs/tenants/<organisation id>/<jobId>/ at the repo root
(PIPELINE_JOBS_DIR moves data/jobs).
"""
import argparse
import asyncio
import getpass
import json
import os
from pathlib import Path

from contextlib import closing

from dotenv import load_dotenv

from .graph.builder import graph
from .graph.state import STEPS
from . import tenancy, tracing, usage
from .pipeline import jobs
from .pipeline.llm import PROVIDERS, model_name, provider as current_provider

_AGENT_ROOT = Path(__file__).resolve().parents[2]


def _new_password(label='Password'):
    password = getpass.getpass(f'{label}: ')
    if password != getpass.getpass(f'Repeat {label.lower()}: '):
        raise ValueError('The passwords differ.')
    return password


def _create_operator(args):
    from .auth import create_operator
    print(f'Operator {args.email}: {create_operator(args.email, _new_password())}.')
    return 0


def _create_tenant(args):
    from .auth import create_tenant
    password = _new_password(f'Password for {args.admin_email}')
    tenant_id = create_tenant(args.name, args.operator, args.admin_email, password, seats=args.seats,
                              region=args.region, tier=args.tier, contract_end=args.contract_end)
    print(f'Organisation {args.name!r} created ({tenant_id}), with admin {args.admin_email}.')
    return 0


def _add_admin(args):
    from .auth import add_admin
    print(f'Admin {args.email} in {args.tenant!r}: {add_admin(args.tenant, args.email, _new_password())}.')
    return 0


def _set_tenant_status(args):
    from .auth import set_tenant_status
    set_tenant_status(args.tenant, args.status)
    print(f'{args.tenant!r} is now {args.status}.')
    return 0


def _list_tenants(args):
    from .auth import list_tenants
    for t in list_tenants():
        seats = f"{t['users']}/{t['seat_limit']}" if t['seat_limit'] else str(t['users'])
        print(f"{t['name']:<32} {t['status']:<10} users {seats:<8} {t['tier']:<7} {t['region'] or '-':<8} contract end {t['contract_end'] or '-'}")
    return 0


def _map_grasim_organisation(args):
    from .auth import map_grasim_organisation
    map_grasim_organisation(args.org_id, args.tenant)
    print(f'Grasim organisation {args.org_id} signs in to {args.tenant!r}.')
    return 0


_ACCOUNT_COMMANDS = {'create-operator': _create_operator, 'create-tenant': _create_tenant, 'add-admin': _add_admin,
                     'set-tenant-status': _set_tenant_status, 'list-tenants': _list_tenants,
                     'map-grasim-organisation': _map_grasim_organisation}


def _load_env():
    load_dotenv(_AGENT_ROOT / '.env')


# Commands that read or write an organisation's drawings: they need --tenant.
_TENANT_COMMANDS = {'run', 'worksheet', 'list', 'compare', 'import-harness'}


def _resolve_tenant(value):
    """An organisation by its id or (any capitalisation of) its name."""
    from .auth import _connect
    with closing(_connect()) as conn:
        row = conn.execute('SELECT id, name, status FROM tenants WHERE id = ? OR name = ?', (value, value.strip())).fetchone()
    if row is None:
        raise ValueError(f'no organisation {value!r}; `hazop-agent list-tenants` shows them')
    return row


def _step_options(args):
    tiling = {k: v for k, v in (('cols', args.cols), ('rows', args.rows), ('overlap', args.overlap)) if v is not None}
    step1 = {'concurrency': args.concurrency, 'tilePx': args.tile_px, 'pagePx': args.page_px, 'includeVectors': not args.no_vectors, 'tiling': tiling}
    if args.pages:
        step1['pageIndexes'] = [int(p) for p in args.pages.split(',')]
    pairs = {'maxPairsPerCall': args.max_pairs_per_call, 'concurrency': min(args.concurrency, 3)}
    return {
        'step1': step1,
        'step2': {'pagePx': args.classify_page_px},
        'sheet': {'pagePx': args.classify_page_px},
        'step3': {'pagePx': args.classify_page_px, 'repair': not args.no_repair},
        'consolidate': pairs,
    }


FAILED_STEPS = {
    'step1': 'Step 1: some parts of the drawing could not be read',
    'step2': 'Step 2: some parts of the drawing could not be classified',
    'sheet': 'The C&E table could not be read',
    'step3': 'Step 3: some nodes could not be built',
    'consolidate': 'Some nodes could not be merged',
}


def describe_progress(event):
    """One human-readable line for a step's progress event, or None to skip it.
    Shared with the HTTP server, which streams the same lines to the viewer."""
    step, phase = event.get('step'), event.get('phase', '')
    if phase == 'page-start' and step == 'step1':
        return f"[step1] page {event['pageIndex']}: {event['tiles']} tiles, {event['textItems']} text items, {event['vectorSegments']} vector segments"
    if phase == 'tile-done':
        return f"  {event['tile']}: {event['entities']} entities"
    if phase == 'page-start' and step == 'step2':
        return f"[step2] page {event['pageIndex']}: classifying {event['classifiableEntities']} entities"
    if phase == 'page-done' and step == 'step2':
        return f"  -> {event['processes']} processes proposed"
    if phase == 'page-start' and step == 'sheet':
        return f"[sheet] page {event['pageIndex']}: reading the C&E table; {event['redSegments']} red strokes, {event['redText']} red text runs"
    if phase == 'page-done' and step == 'sheet':
        return f"  -> {event['interlocks']} C&E rows"
    if phase == 'page-start' and step == 'step3':
        return f"[step3] page {event['pageIndex']}: building nodes from {event['processes']} processes and {event['interlocks']} C&E rows"
    if phase == 'nodes-proposed':
        return f"  -> {event['nodes']} nodes proposed, {event['errors']} validation errors" + (' — repairing' if event['errors'] else '')
    if phase == 'nodes-repaired':
        return f"  -> {event['nodes']} nodes after repair"
    if phase in ('chunk-done', 'consolidate-chunk-done'):
        return f"  chunk {event['chunk']}: {event.get('verdicts', event.get('scores'))} answers"
    if phase == 'consolidate-start':
        return f"[consolidate] page {event['pageIndex']}: {event['nodes']} nodes -> scoring {event['pairs']} pairs"
    if phase == 'consolidate-skip':
        return f"[consolidate] page {event['pageIndex']}: already <= {event['targetMaxNodes']} nodes"
    if phase.endswith('failed'):  # the viewer reads this too: a customer-facing line, the detail is in the log
        return f"  ! {FAILED_STEPS.get(step, 'Part of the run could not be completed')}. {event.get('error')}"
    return None


async def _run(args):
    target = Path(args.target).expanduser()
    payload = {'pdf_path': str(target)} if target.suffix.lower() == '.pdf' or target.exists() else {'job_id': args.target}
    payload.update({'replay': args.replay, 'options': _step_options(args)})
    if args.max_nodes:
        payload['max_nodes'] = args.max_nodes
    if args.min_relatedness is not None:
        payload['min_relatedness'] = args.min_relatedness
    if args.force_from:
        payload['force_from'] = args.force_from

    # The drawing's thread (its job id), shared with the viewer's chat.
    thread_id = jobs.job_id_for(target.name, target.read_bytes()) if 'pdf_path' in payload else args.target
    config = tracing.run_config(thread_id, 'hazop-pipeline')

    final = {}
    usage.begin('pipeline', thread_id)
    async for mode, chunk in graph.astream(payload, config=config, stream_mode=['custom', 'updates', 'values']):
        if mode == 'custom':
            line = describe_progress(chunk)
            if line:
                print(f'  {line}')
        elif mode == 'updates':
            for node, update in chunk.items():
                status = (update or {}).get('step_status') or {}
                for step, how in status.items():
                    print(f'[{node}] {step}: {how}')
        else:
            final = chunk

    print(f"\njob {final.get('job_id')} — {final.get('file_name')}")
    print(f"model: {current_provider()} / {model_name()}")
    print(f"artifacts: {jobs.results_dir(final['job_id']) if final.get('job_id') else '—'}")
    print(json.dumps(final.get('summaries', {}), indent=2))
    for issue in final.get('issues', []):
        print(f"  ! {issue['step']} page {issue.get('page', '?')}: {issue['problem']}")
    if final.get('failure'):
        print(f"\nFAILED: {final['failure']}")
        return 1
    return 0


async def _worksheet(args):
    usage.begin('worksheet', args.job)
    if args.save:
        from fastapi import HTTPException

        from .worksheets import _generate_locked, _generation_nodes, _unique_node, refuse_waiting_rows
        node = _unique_node(_generation_nodes(args.job, args.node), args.node)
        try:
            refuse_waiting_rows(args.job, args.node, node)  # the route's check: --save must not add rows Generate cannot see
        except HTTPException as err:
            print(err.detail)
            return 1
        # The route now returns a stream, so call the draft-and-save step itself; a node with an identity needs it.
        out = await _generate_locked(args.job, args.node, node.get('nodeUuid'), node)
        deviations, warnings = out['deviations'], out['warnings']
        print(f"added {out['added']} deviations and {out['causesAdded']} causes to {out['rowsExtended']} existing rows, "
              f"skipped {out['skipped']} repeats of rows already in the worksheet; "
              f"proposed {out['proposedRows']} deviations and {out['proposedCauses']} causes for review in the viewer")
    else:
        from .pipeline.step4.generate import generate
        out = await generate(args.job, args.node)
        deviations, warnings = out['rows'], out['warnings']
    for i, d in enumerate(deviations, 1):
        print(f"{i}. {d['parameter']} | {d['guideword']} | {d['deviation']}")
        for j, c in enumerate(d['causes'], 1):
            print(f"   {i}.{j} {c['text']}")
            for k, q in enumerate(c['consequences'], 1):
                print(f"      {i}.{j}.{k} {q['text']}")
                for s in q['safeguards']:
                    print(f"         safeguard: {s['text']}")
                for r in q['recommendations']:
                    print(f"         recommendation: {r['text']}")
    for w in warnings:
        print(f"! {w}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hazop-agent', description='P&ID -> HAZOP nodes, as a LangGraph agent.')
    sub = parser.add_subparsers(dest='command', required=True)
    # Which model API the pipeline calls; overrides PIPELINE_PROVIDER in .env.
    provider = argparse.ArgumentParser(add_help=False)
    provider.add_argument('--provider', choices=PROVIDERS, help='model API for the pipeline (default: PIPELINE_PROVIDER, else openai)')
    # Which organisation's drawings a command works on.
    tenant_arg = argparse.ArgumentParser(add_help=False)
    tenant_arg.add_argument('--tenant', required=True, help="the organisation: its name or id (see list-tenants)")

    run = sub.add_parser('run', parents=[provider, tenant_arg], help='run the pipeline graph on a PDF or an existing job id')
    run.add_argument('target', help="path to a PDF, or one of the organisation's job ids")
    run.add_argument('--max-nodes', type=int, help='consolidate each page to at most this many nodes')
    run.add_argument('--min-relatedness', type=float, help='below this, a consolidation merge is flagged forced (default 0.3)')
    run.add_argument('--force-from', choices=STEPS, help='recompute this step and every step after it')
    run.add_argument('--replay', action='store_true', help='re-run the deterministic half of each step over cached model responses')
    run.add_argument('--pages', help='step 1: comma-separated page indexes (default all)')
    run.add_argument('--cols', type=int)
    run.add_argument('--rows', type=int)
    run.add_argument('--overlap', type=float)
    run.add_argument('--concurrency', type=int, default=4)
    run.add_argument('--tile-px', type=int, default=1600)
    run.add_argument('--page-px', type=int, default=2200, help='step 1 whole-sheet render size')
    run.add_argument('--classify-page-px', type=int, default=2400, help='step 2 whole-sheet render size')
    run.add_argument('--no-vectors', action='store_true')
    run.add_argument('--max-pairs-per-call', type=int, default=40)
    run.add_argument('--no-repair', action='store_true', help='step 3: skip the repair pass when validation finds errors')

    ws = sub.add_parser('worksheet', parents=[provider, tenant_arg], help="step 4: draft one node's HAZOP worksheet")
    ws.add_argument('job', help="one of the organisation's job ids")
    ws.add_argument('node', help='node id, e.g. p0-node-1')
    ws.add_argument('--save', action='store_true', help="add the draft to the node's worksheet (skips deviations already there)")

    imp = sub.add_parser('import-harness', parents=[tenant_arg], help='register a completed harness run for worksheet generation')
    imp.add_argument('run_dir', help='harness run directory')
    imp.add_argument('pdf', nargs='?', help='the original PDF (default: input/drawing.pdf in the run)')
    imp.add_argument('--artifacts-dir', help='directory with rebuilt step1, step1-network and step3 artifacts')

    samples = sub.add_parser('samples', help='build the reference library of accepted HAZOP worksheets from docs/hazop_samples/')
    samples.add_argument('--force', action='store_true', help='read every report again, not only new or changed ones')

    sub.add_parser('graph', help='print the graph as Mermaid')
    sub.add_parser('list', parents=[provider, tenant_arg], help="list the organisation's jobs on disk")
    cmp = sub.add_parser('compare', parents=[tenant_arg], help="compare OpenAI's and Claude's node breakdowns of one drawing")
    cmp.add_argument('job', help="one of the organisation's job ids, run on both providers")
    cmp.add_argument('--consolidated', action='store_true', help='compare the consolidated (max nodes) breakdowns')
    cmp.add_argument('--json', action='store_true', help='print the comparison as JSON')
    op = sub.add_parser('create-operator', help='create a platform operator (Sparrow sales/ops), or reset its password')
    op.add_argument('--email', required=True)
    tenant = sub.add_parser('create-tenant', help='create an organisation and its first admin')
    tenant.add_argument('--name', required=True)
    tenant.add_argument('--admin-email', required=True)
    tenant.add_argument('--operator', required=True, help="the operator's email, recorded as who created it")
    tenant.add_argument('--seats', type=int, help='most users the organisation may have (default: no limit)')
    tenant.add_argument('--region')
    tenant.add_argument('--tier', choices=['pooled', 'silo'], default='pooled')
    tenant.add_argument('--contract-end', help='YYYY-MM-DD; access stops after this day')
    admin = sub.add_parser('add-admin', help="add an admin to an organisation, or reset an admin's password")
    admin.add_argument('--tenant', required=True, help="the organisation's name")
    admin.add_argument('--email', required=True)
    status = sub.add_parser('set-tenant-status', help='suspend an organisation, or make it active again')
    status.add_argument('--tenant', required=True, help="the organisation's name")
    status.add_argument('--status', required=True, choices=['active', 'suspended'])
    sub.add_parser('list-tenants', help='list organisations')
    mapping = sub.add_parser('map-grasim-organisation', help="say which organisation a Grasim organisation's people sign in to")
    mapping.add_argument('--org-id', required=True, type=int, help="the organisation's id in Grasim")
    mapping.add_argument('--tenant', required=True, help="the organisation's name here")
    serve = sub.add_parser('serve', parents=[provider], help='serve the graph over HTTP for the viewer')
    # No defaults here: .env isn't loaded yet when the parser is built. Resolved below.
    serve.add_argument('--host', help='address to listen on (default: AGENT_HOST, else 127.0.0.1)')
    serve.add_argument('--port', type=int, help='port to listen on (default: AGENT_PORT, else 4002)')

    args = parser.parse_args(argv)
    _load_env()
    tracing.enable_by_default()
    if getattr(args, 'provider', None):
        os.environ['PIPELINE_PROVIDER'] = args.provider

    if args.command in _TENANT_COMMANDS:
        from .storage import move_shared_data
        move_shared_data()  # data from before each organisation had its own folder (storage.py)
        try:
            tenant = _resolve_tenant(args.tenant)
        except ValueError as err:
            print(err)
            return 1
        with tenancy.acting_for(tenant['id']):
            return _drawing_command(args)

    if args.command in _ACCOUNT_COMMANDS:
        try:
            return _ACCOUNT_COMMANDS[args.command](args)
        except ValueError as err:
            print(err)
            return 1
    if args.command == 'graph':
        print(graph.get_graph().draw_mermaid())
        return 0
    if args.command == 'serve':
        import uvicorn

        from .server import app
        # A flag wins, then AGENT_HOST / AGENT_PORT from the shell or agent/.env, then the defaults.
        host = args.host or os.environ.get('AGENT_HOST') or '127.0.0.1'
        port = args.port or int(os.environ.get('AGENT_PORT') or 4002)
        uvicorn.run(app, host=host, port=port)
        return 0
    if args.command == 'samples':
        from .pipeline.samples import LIBRARY, SAMPLES_DIR, build_library
        library = asyncio.run(build_library(args.force))
        rows = sum(len(f['rows']) for f in library['files'].values())
        print(f"{len(library['files'])} report(s), {rows} deviation rows -> {LIBRARY}")
        if not library['files']:
            print(f'Put past HAZOP reports (PDF, Excel, Word) in {SAMPLES_DIR} and run this again.')
        return 0
    raise AssertionError(f'unhandled command {args.command}')


def _drawing_command(args):
    """A command on one organisation's drawings, run inside tenancy.acting_for(...)."""
    if args.command == 'compare':
        from .pipeline.compare import compare, format_report
        report = compare(args.job, 'step3-consolidated' if args.consolidated else 'step3')
        print(json.dumps(report, indent=2) if args.json else format_report(report))
        return 1 if report.get('missing') else 0
    if args.command == 'worksheet':
        return asyncio.run(_worksheet(args))
    if args.command == 'import-harness':
        from .harness.import_job import import_run
        job_id = import_run(args.run_dir, args.pdf, args.artifacts_dir)
        print(f'Imported harness run as {job_id}')
        return 0
    if args.command == 'list':
        for job in jobs.list_jobs():
            print(f"{job['jobId']:<48} {','.join(job['artifacts']) or '—'}")
        return 0
    return asyncio.run(_run(args))


if __name__ == '__main__':
    raise SystemExit(main())
