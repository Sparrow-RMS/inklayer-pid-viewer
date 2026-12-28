"""Content key of a PDF: same drawing, different bytes or file name -> same key.

Hashes page count/size, the words with their rounded positions, and the rounded
vector geometry with its style (dashes, width, colours). Any real change to a tag,
its place, or a line gives a new key. Returns None for a PDF without a text layer
or with a page mostly covered by an image (a scan), which must never match anything.
"""
import hashlib
import json

import pymupdf

MIN_WORDS = 20  # shortcut: fixed floor for "has a text layer", tune on real scans


def _round(v):
    try:
        return [_round(x) for x in v]  # Point, Rect, Quad
    except TypeError:
        return round(v)


def _scale(color):
    return [c * 255 for c in color] if color else []  # 0..1 floats, so they survive rounding


def _scanned(page):
    area = page.rect.width * page.rect.height
    return any(pymupdf.Rect(img['bbox']).get_area() > area / 2 for img in page.get_image_info())


def content_key(data: bytes):
    pages, words_total = [], 0
    with pymupdf.open(stream=data, filetype='pdf') as doc:
        for page in doc:
            if _scanned(page):
                return None
            words = sorted([w[4].strip(), round(w[0]), round(w[1])] for w in page.get_text('words') if w[4].strip())
            words_total += len(words)
            paths = sorted(json.dumps([[it[0], *map(_round, it[1:])] for it in d['items']]
                                      + [d.get('dashes'), round((d.get('width') or 0) * 10), _round(_scale(d.get('color'))), _round(_scale(d.get('fill')))])
                           for d in page.get_drawings())
            r = page.rect
            pages.append([round(r.width), round(r.height), page.rotation, words, paths])
    if words_total < MIN_WORDS:
        return None
    return hashlib.sha256(json.dumps(pages).encode()).hexdigest()[:16]
