"""Checks output/entities.json and lists what to fix. Exit code 1 when there are errors.

    python kit/check.py

The check uses the pipeline's own tag rules, so it runs in the harness's Python, which this
folder's environment does not have; this only hands the run folder over to it.
"""
import subprocess
import sys
from pathlib import Path

HOST_PYTHON = r'{host_python}'  # filled in by the harness when it prepares the run folder
sys.exit(subprocess.call([HOST_PYTHON, '-m', 'hazop_agent.harness.check_entities', str(Path(__file__).resolve().parent.parent)]))
