"""Stand-in for the harness with a small SYNTHETIC trace (invented text, no client content), then exit 1.

    fake_trace_harness.py <pdf> [real flags]
"""
import json
import os
import sys
import time
from pathlib import Path

run = Path(sys.argv[1]).parent / 'runs' / 'B-synthetic'
(run / 'trace').mkdir(parents=True)
(run / 'scratch').mkdir()
(run / 'scratch' / 'a.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * 20)
print(f'run folder: {run}', flush=True)
if os.environ.get('FAKE_HARNESS_SANDBOX'):
    print('e2b sandbox: sbx-test', flush=True)
    print(f"ledger: {os.environ.get('HARNESS_LEDGER')}", flush=True)


def line(t, node, data, ns=()):
    return json.dumps({'t': t, 'namespace': list(ns), 'node': node, 'message': {'type': 'ai' if node == 'model' else 'tool', 'data': data}}) + '\n'


lines = [
    line(1.0, 'model', {'content': [], 'tool_calls': [{'name': 'task', 'id': 'c1', 'args': {'description': 'Region aa box [0,0,0.5,0.5]. Invented.'}}]}),
    line(2.0, 'model', {'content': [{'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': '**Checking the header**\n\nInvented body.'}]}],
                        'tool_calls': [{'name': 'execute', 'id': 'c2', 'args': {'command': 'python kit/render.py 0.1 0.1 0.2 0.2 --out scratch/a.png'}}]}, ns=['tools:u1']),
    line(3.0, 'tools', {'content': 'scratch/a.png: 10x10px at 33 dpi\n\n[Command succeeded with exit code 0]', 'tool_call_id': 'c2'}, ns=['tools:u1']),
]
with open(run / 'trace' / 'events.jsonl', 'w', encoding='utf-8') as out:
    for i, ln in enumerate(lines):
        out.write(ln)
        out.flush()
        time.sleep(0.3 if i < 2 else 0)  # let the watcher poll between lines
if os.environ.get('FAKE_HARNESS_CHILD_PID_FILE'):  # a grandchild, like codex's shells: it must die with the harness
    import subprocess
    subprocess.Popen([sys.executable, '-c', 'import os,sys,time; open(sys.argv[1],"w").write(str(os.getpid())); time.sleep(120)',
                      os.environ['FAKE_HARNESS_CHILD_PID_FILE']])
if os.environ.get('FAKE_HARNESS_HANG'):  # slow variant: never finishes, so a test can cancel it mid-run
    time.sleep(120)
sys.exit(1)
