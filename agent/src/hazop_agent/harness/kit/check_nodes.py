"""Checks output/nodes.json and output/interlocks.json against the HAZOP node rules (Step 7)
and lists what to fix. Exit code 1 when there are errors.

    python kit/check_nodes.py

The checks are the pipeline's own; they run in the harness's Python, which this folder's
environment does not have, so this only hands the run folder over to it.
"""
import subprocess
import sys
from pathlib import Path

HOST_PYTHON = r'{host_python}'  # filled in by the harness when it prepares the run folder
sys.exit(subprocess.call([HOST_PYTHON, '-m', 'hazop_agent.harness.check_nodes', str(Path(__file__).resolve().parent.parent)]))
