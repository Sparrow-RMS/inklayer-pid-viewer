"""Builds the sandbox image that reads picture drawings (sandbox.py, vm_ocr.py), with E2B_API_KEY from agent/.env.

    python -m hazop_agent.client_review.ocr_template

The template belongs to the E2B team of that key, so the server's key must be of the same team.
"""
from pathlib import Path

from dotenv import load_dotenv
from e2b import Template

from .sandbox import TEMPLATE

# shortcut: versions unpinned, so a rebuild may take newer ones; pin them from `pip freeze` in the built template before the next rebuild
SETUP = ('pip install rapidocr-onnxruntime pymupdf && pip uninstall -y opencv-python '
         '&& pip install --force-reinstall --no-deps opencv-python-headless')   # the VM has no screen libraries


def main():
    load_dotenv(Path(__file__).parents[3] / '.env')
    image = Template().from_python_image('3.12').run_cmd(SETUP, user='root')
    print(Template.build(image, TEMPLATE, cpu_count=2, memory_mb=4096))


if __name__ == '__main__':
    main()
