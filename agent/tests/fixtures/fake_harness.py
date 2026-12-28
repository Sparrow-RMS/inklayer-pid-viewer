"""Stand-in for `python -m hazop_agent.harness`: replays a saved run. Never calls a model.

    fake_harness.py <saved_run_dir> <exit_code> <pdf> [--variant V] [other real flags]
"""
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

saved, code, args = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
pdf = Path(args[0])
variant = args[args.index('--variant') + 1] if '--variant' in args else 'B'
run = pdf.parent / 'runs' / f"{variant}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
(run / 'trace').mkdir(parents=True)
print(f'run folder: {run}', flush=True)
print(f"OPENAI_LOG={os.environ.get('OPENAI_LOG')}", flush=True)
for sub in ('input', 'output', 'scratch'):
    if (saved / sub).exists():  # scratch only when the saved run kept its crops
        shutil.copytree(saved / sub, run / sub)
for n in ('step1.json', 'step1-network.json', 'step3.json', 'sheet.json'):
    shutil.copy(saved / n, run / n)
with open(saved / 'trace' / 'events.jsonl', encoding='utf-8') as src, open(run / 'trace' / 'events.jsonl', 'w', encoding='utf-8') as out:
    for i, line in enumerate(src):
        out.write(line)
        out.flush()
        if i < 30:  # long enough for the watcher to see progress, short enough for a test
            time.sleep(0.05)
record = json.loads((saved / 'run.json').read_text(encoding='utf-8'))
record.setdefault('settings', {})['pdf'] = str(pdf)  # as the real harness records the PDF it was given
(run / 'run.json').write_text(json.dumps(record), encoding='utf-8')
sys.exit(code)
