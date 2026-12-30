"""Runs inside the sandbox (sandbox.py), never on the server: RapidOCR reads the pages of pages.pdf where pages.json says,
and words.json holds what it read, written again after every page so a run that stops keeps them. It needs only what the template has (ocr_template.py), and nothing of this package."""
import json
import math
import re
import time
from pathlib import Path

import numpy as np
import pymupdf

FACTORS = (3, 6)   # times the picture's own sharpness
# shortcut: the longest side in pixels at each factor, so a sharp A1 scan stays near a hundred tiles; chosen without such a scan to measure
LONG = {3: 6000, 6: 12000}
TILE = (1250, 1050)   # pixels
WIDER = .025   # of the view, on every side of a tile, so no word is only ever cut


def grid(view, native, factor):
    """(pixels per point, the tiles of the view)"""
    scale = min(factor * native, LONG[factor] / max(view.width, view.height))
    nx, ny = math.ceil(view.width * scale / TILE[0]), math.ceil(view.height * scale / TILE[1])
    w, h, dx, dy = view.width / nx, view.height / ny, view.width * WIDER, view.height * WIDER
    return scale, [pymupdf.Rect(view.x0 + i * w - dx, view.y0 + j * h - dy, view.x0 + (i + 1) * w + dx, view.y0 + (j + 1) * h + dy) & view for i in range(nx) for j in range(ny)]


def _image(page, scale, clip):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, colorspace=pymupdf.csRGB)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)[:, :, ::-1].copy()


def _word(text, conf, x0, y0, x1, y1):
    return {'text': text, 'conf': round(float(conf), 3), 'bbox': [round(float(v), 2) for v in (x0, y0, x1, y1)]}


def read_page(page, view, native, ocr):
    """[{text, conf, bbox}] in the page's points as displayed."""
    view, words, numbers = pymupdf.Rect(view), [], []
    for factor in FACTORS:
        scale, tiles = grid(view, native, factor)
        for clip in tiles:
            img = _image(page, scale, clip)
            for faded in (False, True):   # fading the colour out shows lettering under a painted marking
                found, _ = ocr(np.repeat(img.max(2)[:, :, None], 3, 2) if faded else img)
                for box, text, conf in found or []:
                    xs, ys = [p[0] for p in box], [p[1] for p in box]
                    words.append(_word(text, conf, clip.x0 + min(xs) / scale, clip.y0 + min(ys) / scale, clip.x0 + max(xs) / scale, clip.y0 + max(ys) / scale))
                    if faded and text.strip(',.').isdigit():
                        numbers.append(words[-1]['bbox'])
    # An instrument's letters stand above its number and are often too small to be found: read that band without looking for text in it.
    for x0, y0, x1, y1 in numbers:
        h = y1 - y0
        clip = pymupdf.Rect(x0 - .4 * h, y0 - 1.25 * h, x1 + .4 * h, y0 + .1 * h) & view
        if clip.is_empty:
            continue
        found, _ = ocr(_image(page, 12 * native, clip), use_det=False, use_cls=False, use_rec=True)
        if found and re.fullmatch(r'[A-Z]{1,5}', found[0][0]) and float(found[0][1]) >= .5:
            words.append(_word(found[0][0], found[0][1], clip.x0, clip.y0, clip.x1, y0))
    return words


def main():
    import resource   # only in the VM, which runs Linux

    from rapidocr_onnxruntime import RapidOCR
    started, ocr = time.time(), RapidOCR()
    asked = json.loads(Path('pages.json').read_text(encoding='utf-8'))
    doc = pymupdf.open('pages.pdf')
    pages, part = [], Path('words.part')
    for i, p in enumerate(asked['pages']):
        pages.append({'no': p['no'], 'words': read_page(doc[i], p['view'], p['native'], ocr)})
        part.write_text(json.dumps({'pdf': asked['pdf'], 'pages': pages, 'seconds': round(time.time() - started, 1),
                                    'peakMb': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}), encoding='utf-8')
        part.replace('words.json')


if __name__ == '__main__':
    main()
