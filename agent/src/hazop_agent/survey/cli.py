"""hazop-survey: understand a P&ID like an engineer, then map its HAZOP nodes.

    uv run hazop-survey drawing.pdf --tenant Acme                    # all three stages
    uv run hazop-survey <jobId> --tenant Acme                        # a drawing already uploaded to the viewer
    uv run hazop-survey <jobId> --tenant Acme --force-from nodes     # redo the node map only
    uv run hazop-survey <jobId> --tenant Acme --force-from describe  # start over

--tenant names the organisation whose drawing it is (its name or id). Writes under
that organisation's job, <jobId>/<provider>/survey/, and leaves the pipeline's results alone.
Runs on Claude (ANTHROPIC_API_KEY in agent/.env).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from .run import STAGES, survey

_AGENT_ROOT = Path(__file__).resolve().parents[3]


def _short(args):
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 140 else text[:137] + '...'


def _print(event):
    kind = event.get('type')
    stage = event.get('stage', '')
    if kind == 'job':
        print(f"job {event['jobId']}  ({event['fileName']})\noutput: {event['dir']}")
    elif kind == 'stage':
        print(f"[{stage}] {event['status']}" + (f"  -> {event['path']}" if event.get('path') else ''))
    elif kind == 'tool':
        args = {k: v for k, v in event['args'].items() if k != 'nodes'} if event['name'] != 'preview_nodes' else {'nodes': len(event['args'].get('nodes', []))}
        print(f"[{stage}]   {event['name']} {_short(args) if event['name'] not in ('submit_operations', 'submit_nodes') else ''}")
    elif kind == 'thought':
        line = event['text'].strip().splitlines()[0]
        print(f"[{stage}]   · {line[:160]}")
    elif kind == 'rejected':
        print(f"[{stage}]   submission sent back ({len(event['problems'])} problem(s)):")
        for p in event['problems'][:12]:
            print(f'[{stage}]     - {p}')
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hazop-survey', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('target', help='a PDF path or a job id')
    parser.add_argument('--force-from', choices=STAGES, help='redo this stage and the ones after it')
    parser.add_argument('--max-turns', type=int, default=60, help='model turns allowed per stage (default 60)')
    parser.add_argument('--tenant', required=True, help="the organisation: its name or id (see hazop-agent list-tenants)")
    args = parser.parse_args(argv)

    load_dotenv(_AGENT_ROOT / '.env')
    import os
    os.environ['PIPELINE_PROVIDER'] = 'anthropic'

    from .. import tenancy, tracing
    from ..cli import _resolve_tenant
    from ..storage import move_shared_data
    tracing.enable_by_default()
    move_shared_data()
    try:
        tenant = _resolve_tenant(args.tenant)
    except ValueError as err:
        print(err)
        return 1
    from .. import usage
    with tenancy.acting_for(tenant['id']), tracing.for_tenant(), usage.activity('survey', args.target if '/' not in args.target else None):
        result = asyncio.run(survey(args.target, force_from=args.force_from, on_event=_print, max_turns=args.max_turns))
    print('\ndone')
    for key in ('description', 'operations', 'nodes'):
        print(f'  {key}: {result[key]}')
    for p in result['previews']:
        print(f'  preview: {p}')
    if result['openProblems']:
        print('  open problems the agent did not resolve:')
        for p in result['openProblems']:
            print(f'    - {p}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
