"""Has the pages of a picture drawing read by RapidOCR in an E2B cloud VM (vm_ocr.py), so no OCR model runs on this server.

The VM gets those pages and nothing else: no workbook, no keys, no internet. It is killed after the run, and ends by
its own lifetime if the server dies first. What it answers is checked by the child process (sheet.py)."""
import json
import logging
from pathlib import Path

from e2b import AsyncSandbox, TimeoutException

from ..pipeline.jobs import write_json_atomic
from .core import MAX_SENT, TOO_BIG, TOO_SLOW, UNUSABLE

log = logging.getLogger(__name__)

TEMPLATE = 'client-review-ocr'   # built by ocr_template.py
HOME = '/home/user'
MAX_REPLY = 20 * 1024 * 1024


async def _fetch(box, d):
    """words.json -> ocr/reply.json: all the pages, or those finished before a run stopped."""
    if (await box.files.get_info(f'{HOME}/words.json')).size > MAX_REPLY:
        raise ValueError('the answer is too large')
    part = d / 'reply.part'
    part.write_bytes(bytes(await box.files.read(f'{HOME}/words.json', format='bytes')))
    part.replace(d / 'reply.json')


async def read(folder):
    """Sends folder/ocr's pages to a VM. Always leaves ocr/reply.json: the words, or why there are none."""
    d, box, pdf = Path(folder) / 'ocr', None, None
    try:
        asked = json.loads((d / 'pages.json').read_text(encoding='utf-8'))
        pdf = asked['pdf']
        limit = min(3000, 120 + 240 * len(asked['pages']))
        if (d / 'pages.pdf').stat().st_size > MAX_SENT:
            write_json_atomic(d / 'reply.json', {'pdf': pdf, 'failed': TOO_BIG})
            return
        # the VM outlives the upload and the command, so the pages it finished can still be fetched
        box = await AsyncSandbox.create(template=TEMPLATE, allow_internet_access=False, timeout=limit + 600, metadata={'run': 'client-review'})
        for path in (d / 'pages.pdf', d / 'pages.json', Path(__file__).with_name('vm_ocr.py')):
            await box.files.write(f'{HOME}/{path.name}', path.read_bytes(), request_timeout=300)
        await box.commands.run('python3 vm_ocr.py', cwd=HOME, timeout=limit)
        await _fetch(box, d)
    except Exception as err:  # noqa: BLE001 — the child falls back to Tesseract, or stops and says why
        log.exception('the client review sandbox failed')
        try:
            await _fetch(box, d)
        except Exception:  # noqa: BLE001 — there is no VM, or it finished no page
            write_json_atomic(d / 'reply.json', {'pdf': pdf, 'failed': TOO_SLOW if isinstance(err, (TimeoutException, TimeoutError)) else UNUSABLE})
    finally:
        if box:
            try:
                await box.kill()
            except Exception:  # noqa: BLE001 — already gone, or unreachable: its own lifetime ends it
                log.warning('the client review sandbox could not be killed', exc_info=True)
