"""Step 1: read the page as text tokens and drawn shapes, without deciding what anything means."""
import os
import shutil
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import pymupdf

from .core import Stop

OCR_DPI, OCR_DPI_MAX = 300, 700
OCR_TILE = 2200   # pixels along a tile's side


def _colour(c):
    if c is None:
        return None
    if isinstance(c, (int, float)):
        c = (c, c, c)
    if len(c) == 4:   # CMYK
        c = tuple((1 - v) * (1 - c[3]) for v in c[:3])
    return tuple(round(float(v), 3) for v in c[:3]) if len(c) >= 3 else (float(c[0]),) * 3


def chroma(c):
    return max(c) - min(c) if c else 0.0


def _shape(kind, segs, bbox, stroke, fill, width, opacity, text='', closed=False):
    return {'kind': kind, 'segs': segs, 'bbox': bbox, 'stroke': stroke, 'fill': fill, 'width': width, 'opacity': opacity, 'text': text, 'closed': closed}


def _poly(pts, closed):
    pts = [(p[0], p[1]) for p in pts]
    pairs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
    return [(*a, *b) for a, b in pairs]


def _drawn(page, m):
    out = []
    if page.first_annot:   # PyMuPDF returns annotations among the drawings; read a copy without them, or each would count twice
        bare = pymupdf.open('pdf', page.parent.tobytes())
        page = bare[page.number]
        while page.first_annot:
            page.delete_annot(page.first_annot)
    for d in page.get_drawings():
        segs = []
        for it in d['items']:
            if it[0] == 'l':
                a, b = it[1] * m, it[2] * m
                segs.append((a.x, a.y, b.x, b.y))
            elif it[0] == 'c':
                pts = [p * m for p in it[1:5]]
                bez = [tuple(sum(k * getattr(p, ax) for k, p in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), pts)) for ax in 'xy') for t in (0, .25, .5, .75, 1)]
                segs += _poly(bez, False)
            elif it[0] in ('re', 'qu'):
                q = (it[1].quad if it[0] == 're' else it[1]) * m
                segs += _poly([q.ul, q.ur, q.lr, q.ll], True)
        if not segs:
            continue
        r = (d['rect'] * m).normalize()
        out.append(_shape('drawn', segs, [r.x0, r.y0, r.x1, r.y1], _colour(d.get('color')), _colour(d.get('fill')), d.get('width') or 0,
                          min(d.get('stroke_opacity') or 1, d.get('fill_opacity') or 1), closed=bool(d.get('closePath')) or bool(d.get('fill')) or any(i[0] in ('re', 'qu') for i in d['items'])))
    return out


def _annotations(page, m):
    """Mark-up annotations as shapes; notes that only carry the text of stroked lettering as text tokens."""
    shapes, tokens, covers = [], [], []
    for a in page.annots() or []:
        info, kind = a.info, a.type[1]
        text = (info.get('content') or '').strip()
        r = (a.rect * m).normalize()
        box = [r.x0, r.y0, r.x1, r.y1]
        stroke, fill = _colour(a.colors.get('stroke') or None), _colour(a.colors.get('fill') or None)
        if fill and chroma(fill) < .1 and a.opacity in (-1, 1) and kind in ('Square', 'Circle', 'Polygon', 'Redact'):
            covers.append(box)   # an opaque plain box covers something up; it marks nothing
            continue
        if not stroke and not fill and kind != 'FreeText':
            if text:   # e.g. the searchable copy a CAD plot leaves over lettering drawn as lines
                tokens.append({'text': text, 'bbox': box, 'colour': None, 'source': 'note'})
            continue
        v, segs, closed = a.vertices, [], False
        if kind == 'Ink' and v:
            for s in v:
                segs += _poly(s, False)
        elif kind == 'Highlight' and v:
            for i in range(0, len(v) - 3, 4):
                segs += _poly([v[i], v[i + 1], v[i + 3], v[i + 2]], True)
            closed = True
        elif kind in ('Line', 'PolyLine') and v:
            segs = _poly(v, False)
        elif kind == 'Polygon' and v:
            segs, closed = _poly(v, True), True
        elif kind in ('Square', 'Circle'):
            segs, closed = _poly([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)], True), True
        if kind != 'Square' and kind != 'Circle' and segs:
            segs = [(*(pymupdf.Point(s[0], s[1]) * m), *(pymupdf.Point(s[2], s[3]) * m)) for s in segs]
        if kind == 'FreeText' or not segs:
            if text:
                tokens.append({'text': text, 'bbox': box, 'colour': stroke or fill, 'source': 'comment'})
            continue
        shapes.append(_shape('annotation', segs, box, stroke, fill if kind != 'Highlight' else stroke, (a.border or {}).get('width') or 1,
                             a.opacity if a.opacity >= 0 else 1, text, closed))
    return shapes, tokens, covers


def lines(page):
    """Neighbouring words joined into the lines a reader sees. Text read from a picture arrives word by word."""
    h, out = page['h'], []
    for t in sorted((t for t in page['tokens'] if t['source'] != 'note'), key=lambda t: (t.get('dir', (1, 0)), round(t['bbox'][1] / (h * .7)), t['bbox'][0])):
        x0, y0, x1, y1 = t['bbox']
        last = next((o for o in out[::-1][:40] if t.get('dir', (1, 0)) == (1, 0) == o['dir'] and abs((o['bbox'][1] + o['bbox'][3]) - (y0 + y1)) < h and -h * .3 <= x0 - o['bbox'][2] <= h * 1.2), None)
        if last:
            last['text'] += ' ' + t['text']
            last['bbox'] = [min(last['bbox'][0], x0), min(last['bbox'][1], y0), max(last['bbox'][2], x1), max(last['bbox'][3], y1)]
        else:
            out.append({'text': t['text'], 'bbox': list(t['bbox']), 'dir': t.get('dir', (1, 0))})
    return out


def _letters_only(img, letter):
    """The picture without lines, circles and symbols: only marks about the size of a letter are kept."""
    ink = (cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 51, 15) > 0).astype(np.uint8)
    _, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    w, h, area = st[:, 2], st[:, 3], st[:, 4]
    keep = (np.maximum(w, h) <= 1.9 * letter) & (area >= max(4, letter * letter * .01))
    keep[0] = False
    return np.where(keep[lab], 0, 255).astype(np.uint8)


def _ocr(page):
    """Words read from the picture. Used only when the PDF has no usable text layer.

    The page is read in overlapping tiles at twice the picture's own sharpness, upright and turned (for lettering along
    risers). A first pass gives the letter size; a second pass reads the page again with everything much larger than a
    letter removed, because a text reader skips lettering inside instrument bubbles and interlock diamonds."""
    native = max((i['width'] / max(1, i['bbox'][2] - i['bbox'][0]) for i in page.get_image_info()), default=2.0)   # pixels per point
    k = min(max(native * 2, OCR_DPI / 72), OCR_DPI_MAX / 72)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), colorspace=pymupdf.csGRAY, annots=False)
    full = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()
    H, W = full.shape

    def read(img, turned):
        src = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE) if turned else img
        h, w = src.shape
        nx, ny, m = max(1, round(w / OCR_TILE)), max(1, round(h / OCR_TILE)), OCR_TILE // 16
        tiles = [(max(0, i * w // nx - m), max(0, j * h // ny - m), min(w, (i + 1) * w // nx + m), min(h, (j + 1) * h // ny + m)) for i in range(nx) for j in range(ny)]

        def one(t):
            png = cv2.imencode('.png', src[t[1]:t[3], t[0]:t[2]])[1].tobytes()
            tsv = subprocess.run(['tesseract', '-', '-', '--psm', '11', '--dpi', str(round(k * 72)), 'tsv'], input=png, capture_output=True, timeout=600, env={**os.environ, 'OMP_THREAD_LIMIT': '1'}).stdout.decode('utf-8', 'replace')
            out = []
            for line in tsv.splitlines()[1:]:
                c = line.split('\t')
                if len(c) < 12 or not c[11].strip() or float(c[10]) < 30:
                    continue
                x, y, bw, bh = (float(v) for v in c[6:10])
                text = c[11].strip().strip('|[]{}_~.,:;\'‘“')
                if not text or turned and (len(text) < 5 or bw < bh):
                    continue
                x, y = x + t[0], y + t[1]
                box = [y, H - x - bw, y + bh, H - x] if turned else [x, y, x + bw, y + bh]
                out.append({'text': text, 'bbox': [v / k for v in box], 'colour': None, 'source': 'ocr', 'dir': (0, -1) if turned else (1, 0), 'size': bh / k, 'sure': float(c[10])})
            return out
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as pool:
            return [t for part in pool.map(one, tiles) for t in part]

    if not shutil.which('tesseract'):
        raise Stop('This drawing is a picture, and no text reader (tesseract) is installed to read it.', 'code')
    first = read(full, False)
    heights = [t['size'] for t in first if t['sure'] > 80 and len(t['text']) > 2]
    if not heights:
        return first
    bare = _letters_only(full, statistics.median(heights) * k)
    found = first + read(full, True) + read(bare, False) + read(bare, True)
    kept = []
    for t in sorted(found, key=lambda t: -t['sure'] * len(t['text'])):   # one spot is read several times: keep the surest reading
        cx, cy = (t['bbox'][0] + t['bbox'][2]) / 2, (t['bbox'][1] + t['bbox'][3]) / 2
        if not any(o['bbox'][0] <= cx <= o['bbox'][2] and o['bbox'][1] <= cy <= o['bbox'][3] or t['bbox'][0] <= (o['bbox'][0] + o['bbox'][2]) / 2 <= t['bbox'][2] and t['bbox'][1] <= (o['bbox'][1] + o['bbox'][3]) / 2 <= t['bbox'][3] for o in kept):
            kept.append(t)
    return kept


def read(run, pdf_path, step):
    doc = pymupdf.open(pdf_path)
    if doc.needs_pass:
        raise Stop('The PDF is locked with a password.')
    pages = []
    for no, page in enumerate(doc):
        m = page.rotation_matrix
        shapes, tokens, covers = _annotations(page, m)
        for b in page.get_text('dict')['blocks']:
            for ln in b.get('lines', []):
                turn = (round(ln['dir'][0] * m.a + ln['dir'][1] * m.c), round(ln['dir'][0] * m.b + ln['dir'][1] * m.d))
                for sp in ln['spans']:
                    if sp['text'].strip():
                        r = (pymupdf.Rect(sp['bbox']) * m).normalize()
                        c = sp['color']
                        tokens.append({'text': sp['text'].strip(), 'bbox': [r.x0, r.y0, r.x1, r.y1], 'source': 'text', 'size': sp['size'], 'dir': turn if turn in ((1, 0), (0, 1), (-1, 0), (0, -1)) else (1, 0),
                                       'colour': (round((c >> 16 & 255) / 255, 3), round((c >> 8 & 255) / 255, 3), round((c & 255) / 255, 3))})
        shapes += _drawn(page, m)
        covered = sum(pymupdf.Rect(i['bbox']).get_area() for i in page.get_image_info())
        picture = covered > page.rect.get_area() / 2
        n = sum(t['source'] == 'text' for t in tokens)
        if picture and n < 40:
            tokens += (found := _ocr(page))
            run.issue('read', f'Page {no + 1} is a picture with almost no text in it ({n} words).',
                      f'Read {len(found)} words from the picture instead. Some tags will be missed or misread, so a tag that seems absent is reported as "can\'t verify".', 'input')
        middle = lambda t: ((t['bbox'][0] + t['bbox'][2]) / 2, (t['bbox'][1] + t['bbox'][3]) / 2)
        hidden = [t for t in tokens if any(b[0] <= middle(t)[0] <= b[2] and b[1] <= middle(t)[1] <= b[3] for b in covers)]
        if hidden:   # the sender covered it on purpose: it must not reach a report or a prompt
            tokens = [t for t in tokens if t not in hidden]
            run.issue('read', f'Page {no + 1} has {len(hidden)} piece(s) of text under a cover box. The text is still in the PDF file.', 'Left it out. The sender should remove it, not cover it.', 'input')
        sizes = [t['size'] for t in tokens if t.get('size')]
        if not sizes:
            raise Stop(f'Page {no + 1} has no readable text at all.')
        pages.append({'no': no, 'width': page.rect.width, 'height': page.rect.height, 'picture': picture, 'h': round(statistics.median(sizes), 3),
                      'shapes': shapes, 'tokens': tokens})
    step['result'] = ', '.join(f"page {p['no'] + 1}: {len(p['tokens'])} text items, {len(p['shapes'])} drawn shapes, text height {p['h']:g} pt" for p in pages)
    return pages
