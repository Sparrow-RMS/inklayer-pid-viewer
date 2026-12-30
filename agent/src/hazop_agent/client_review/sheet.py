"""Step 1: read the page as text tokens and drawn shapes, without deciding what anything means.

A picture with almost no text in it is read by RapidOCR in a sandbox (sandbox.py): the first pass writes ocr/pages.pdf and
ocr/pages.json and stops, the next one finds ocr/reply.json. Without a sandbox, or when it failed, Tesseract reads here."""
import json
import math
import os
import shutil
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import pymupdf

from ..pipeline.jobs import write_json_atomic
from .core import MAX_SENT, TOO_BIG, TOO_SLOW, UNUSABLE, Stop, fingerprint

OCR_DPI, OCR_DPI_MAX = 300, 700
OCR_TILE = 2200   # pixels along a tile's side
MAX_WORDS, MAX_TEXT = 20_000, 200   # of the sandbox's answer: it opened a hostile file, so it is not trusted
MAX_PIXELS = 80_000_000   # of one page sent to the sandbox: an A1 scan at 300 dpi fits
DAMAGED = "The sandbox's answer was damaged."
UNFINISHED = 'The sandbox did not finish reading this page.'
COLOURED = 46   # channel spread (of 255) above which a pixel is coloured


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
        last = next((o for o in out[::-1][:40] if t.get('dir', (1, 0)) == (1, 0) == o['dir'] and abs((o['bbox'][1] + o['bbox'][3]) - (y0 + y1)) < h and -h * .3 <= x0 - o['bbox'][2] <= 1.2 * max(h, y1 - y0)), None)
        if last:
            last['text'] += ' ' + t['text']
            last['bbox'] = [min(last['bbox'][0], x0), min(last['bbox'][1], y0), max(last['bbox'][2], x1), max(last['bbox'][3], y1)]
        else:
            out.append({'text': t['text'], 'bbox': list(t['bbox']), 'dir': t.get('dir', (1, 0))})
    return out


def _painted(page, m):
    """Coloured strokes and areas in the page's own pictures, as shapes, and the usual width of a black line there.

    Pixels are split by hue, then into touching regions. A region is kept as a string of points about half a stroke
    apart, so distances to it work like distances to a drawn line, whatever its direction."""
    infos = [i for i in page.get_image_info(xrefs=True) if i['xref']]
    size = lambda i: pymupdf.Rect(i['bbox']).get_area()
    out, usual = [], []
    for info in infos:
        if size(info) < .25 * max(map(size, infos)):
            continue
        pix = pymupdf.Pixmap(page.parent, info['xref'])
        if pix.alpha or pix.colorspace is None or pix.colorspace.n != 3:
            if pix.colorspace is None:
                continue   # a stencil: black only
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(pix, 0) if pix.alpha else pix)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
        k = max(1, max(img.shape[:2]) / 5000)
        if k > 1:
            img = cv2.resize(img, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)
        H, W = img.shape[:2]
        to = pymupdf.Matrix(info['transform'])
        place = lambda x, y, to=to, W=W, H=H: pymupdf.Point(x / W, y / H) * to * m
        per_px = abs(place(1, 0) - place(0, 0))
        top, low = img.max(2), img.min(2)
        dark = (top < 128).astype(np.uint8)
        if dark.any():
            usual.append(2 * float(np.median(cv2.distanceTransform(dark, cv2.DIST_L2, 5)[dark > 0])) * per_px)
        coloured = top - low > COLOURED
        hue = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)[..., 0]
        hist = np.bincount(hue[coloured], minlength=180).astype(float)
        smooth = sum(np.roll(hist, d) for d in range(-4, 5))
        peaks = [h for h in range(180) if smooth[h] > .002 * max(1, hist.sum()) and smooth[h] == max(smooth[(h + d) % 180] for d in range(-8, 9))]
        if not peaks:
            continue
        # a table over the 180 hues: which peak each belongs to, or none
        gap = np.array([[min(abs(v - p), 180 - abs(v - p)) for p in peaks] for v in range(256)])
        belongs = np.where(gap.min(1) <= 12, gap.argmin(1), 255).astype(np.uint8)[hue]
        for i in range(len(peaks)):
            mask = (coloured & (belongs == i)).astype(np.uint8)
            n, lab, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
            for c in range(1, n):
                x, y, w, h, area = st[c]
                if area < 30 or max(w, h) < 8:
                    continue
                part = (lab[y:y + h, x:x + w] == c).astype(np.uint8)
                deep = cv2.distanceTransform(cv2.copyMakeBorder(part, 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 5)[1:-1, 1:-1]
                ridge = deep[(deep >= cv2.dilate(deep, np.ones((3, 3)))) & (part > 0)]
                thick = 2 * float(np.percentile(ridge, 75))
                step = max(2, int(thick / 2))
                if thick > 4:   # a thin line that touches the paint (a revision cloud, a frame) is not part of it
                    core = cv2.dilate((deep >= thick * .3).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(thick * .35) + 1,) * 2)) & part
                    keep = cv2.connectedComponentsWithStats(core, connectivity=8)
                    big = [q for q in range(1, keep[0]) if keep[2][q][4] >= .02 * core.sum()]
                    part = np.isin(keep[1], big).astype(np.uint8) if big else part
                    ys, xs = np.nonzero(part)
                    x, y, w, h = x + xs.min(), y + ys.min(), xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
                    part, deep, area = part[ys.min():ys.max() + 1, xs.min():xs.max() + 1], deep[ys.min():ys.max() + 1, xs.min():xs.max() + 1], int(part.sum())
                gy, gx = np.nonzero(part[step // 2::step, step // 2::step])
                pts = [place(x + step // 2 + a * step, y + step // 2 + b * step) for a, b in zip(gx, gy)]
                outer, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                hollow = cv2.contourArea(outer[0]) > .6 * w * h and area < .5 * w * h   # an outline round something
                solid = area > .8 * w * h and min(w, h) > 3 * step   # a filled patch
                a, b = place(x, y), place(x + w, y + h)
                rgb = tuple(round(float(v) / 255, 3) for v in np.median(img[y:y + h, x:x + w][(part > 0) & (deep >= thick / 4)], axis=0))
                out.append(_shape('picture', [(q.x, q.y, q.x, q.y) for q in pts] or [(a.x, a.y, b.x, b.y)], [min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)],
                                  rgb, rgb if solid else None, thick * per_px, 1, closed=bool(hollow or solid)))
    return out, statistics.median(usual) if usual else 0.0


def ink_colours(page, tokens):
    """Gives words read from a picture the colour they are printed in, when it is not black. Black lettering under a
    painted marking stays without one, because its own pixels are dark."""
    z = 200 / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csRGB, annots=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
    for t in tokens:
        x0, y0, x1, y1 = (int(v * z) for v in t['bbox'])
        spot = img[max(0, y0):y1 + 1, max(0, x0):x1 + 1].reshape(-1, 3)
        if not len(spot):
            continue
        top, low = spot.max(1), spot.min(1)
        coloured = top - low > COLOURED
        if coloured.mean() > .08 and (top < 110).sum() < .15 * coloured.sum():
            strong = spot[coloured][(top - low)[coloured] >= np.percentile((top - low)[coloured], 60)]
            t['colour'] = tuple(round(float(v) / 255, 3) for v in np.median(strong, axis=0))


def _letters_only(img, letter):
    """The picture without lines, circles and symbols: only marks about the size of a letter are kept."""
    ink = (cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 51, 15) > 0).astype(np.uint8)
    _, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    w, h, area = st[:, 2], st[:, 3], st[:, 4]
    keep = (np.maximum(w, h) <= 1.9 * letter) & (area >= max(4, letter * letter * .01))
    keep[0] = False
    return np.where(keep[lab], 0, 255).astype(np.uint8)


def _sharpness(page):
    """Pixels per point of the page's sharpest picture."""
    return max((i['width'] / max(1, i['bbox'][2] - i['bbox'][0]) for i in page.get_image_info()), default=2.0)


def _flat(page, scale, covers, clip=None):
    """The page as it shows, as pixels: hidden layers stay hidden, cover boxes are painted in, markup is left out."""
    z = pymupdf.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=z, clip=clip, colorspace=pymupdf.csRGB, annots=False)
    for box in covers:
        if not (r := (pymupdf.Rect(box) * z).irect & pix.irect).is_empty:
            pix.set_rect(r, (255, 255, 255))
    return pix


def _ocr(page, covers):
    """Words read from the picture by Tesseract, every reading of them. Used only when the sandbox can't be.

    The page is read in overlapping tiles at twice the picture's own sharpness, upright and turned (for lettering along
    risers). Colour is faded out of the later passes, so a
    marking painted over a pipe number does not hide it. A first pass gives the letter size; a second pass reads the page again with everything much larger than a
    letter removed, because a text reader skips lettering inside instrument bubbles and interlock diamonds."""
    native = _sharpness(page)
    k = min(max(native * 2, OCR_DPI / 72), OCR_DPI_MAX / 72)

    pix = _flat(page, k, covers)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
    full, faded = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), rgb.max(2)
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

    first = read(full, False)
    heights = [t['size'] for t in first if t['sure'] > 80 and len(t['text']) > 2]
    if not heights:
        return first
    letter = statistics.median(heights)
    bare = _letters_only(faded, letter * k)
    return first + read(full, True) + read(bare, False) + read(bare, True)


def _surest(found):
    """One reading per place."""
    kept = []
    for t in sorted(found, key=lambda t: -t['sure'] * len(t['text'])):   # one spot is read several times: keep the surest reading
        cx, cy = (t['bbox'][0] + t['bbox'][2]) / 2, (t['bbox'][1] + t['bbox'][3]) / 2
        if not any(o['bbox'][0] <= cx <= o['bbox'][2] and o['bbox'][1] <= cy <= o['bbox'][3] or t['bbox'][0] <= (o['bbox'][0] + o['bbox'][2]) / 2 <= t['bbox'][2] and t['bbox'][1] <= (o['bbox'][1] + o['bbox'][3]) / 2 <= t['bbox'][3] for o in kept):
            kept.append(t)
    return kept


def _reply(folder, pdf_path):
    """The sandbox's reading of this PDF as {page: words}, why there is none, or None if it has not been asked."""
    d = folder / 'ocr'
    if not (d / 'reply.json').exists():
        return None
    try:
        reply = json.loads((d / 'reply.json').read_text(encoding='utf-8'))
        if reply['pdf'] != (ours := fingerprint(pdf_path)):
            if not (d / 'pages.json').exists() or json.loads((d / 'pages.json').read_text(encoding='utf-8'))['pdf'] != ours:
                return None   # left over from another drawing
            return DAMAGED   # asked about this one: asking again would only loop
        if 'failed' in reply:
            return reply['failed'] if reply['failed'] in (TOO_SLOW, UNUSABLE, TOO_BIG) else UNUSABLE
        return {p['no']: list(p['words']) for p in reply['pages']}
    except (ValueError, KeyError, TypeError, RecursionError):
        return DAMAGED


def _sandbox_words(words, area):
    """The words of the sandbox's answer that can be words on this page, as tokens."""
    out = []
    for w in words[:MAX_WORDS]:
        try:
            text, conf, box = w['text'], float(w['conf']), [float(v) for v in w['bbox']]
            if not isinstance(text, str) or len(text) > MAX_TEXT or len(box) != 4 or not all(map(math.isfinite, (conf, *box))):
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        x0, y0, x1, y1 = box
        if not (area.x0 - 1 <= x0 < x1 <= area.x1 + 1 and area.y0 - 1 <= y0 < y1 <= area.y1 + 1):
            continue
        text = ' '.join(text.encode('utf-8', 'ignore').decode().split()).strip('|[]{}_~.,:;\'‘“')
        if text:
            wide, tall = x1 - x0, y1 - y0
            # .87: RapidOCR's boxes have a margin round the lettering
            out.append({'text': text, 'bbox': box, 'colour': None, 'source': 'ocr', 'dir': (0, -1) if tall >= 1.5 * wide and len(text) > 2 else (1, 0),
                        'size': .87 * min(wide, tall), 'sure': 100 * min(1.0, max(0.0, conf))})
    return out


def _pictures(page, least=.25):
    """The pictures that make up the drawing: every one at least `least` times the size of the largest, so no logo or stamp."""
    found = [(pymupdf.Rect(i['bbox']), i) for i in page.get_image_info()]
    found = [(r, i) for r, i in found if not ((r * page.rotation_matrix).normalize() & page.rect).is_empty]   # clipped away whole: it shows nothing
    largest = max((abs(r.get_area()) for r, _ in found), default=0)
    return [(r, i) for r, i in found if abs(r.get_area()) >= least * largest]


def _native(page):
    """Pixels per point of the drawing's sharpest picture, however it is turned."""
    return max((math.sqrt(i['width'] * i['height'] / max(1, abs(r.get_area()))) for r, i in _pictures(page)), default=2.0)


def _send(run, pdf_path, doc, wanted):
    """What the sandbox gets: each picture page as one flat picture, as sharp as its own, and where to look on it. Nothing
    else of the file goes: no markup, no hidden layer, nothing under a cover, and no picture twice. Lossless, unless that
    is too large to send."""
    d = run.dir / 'ocr'
    d.mkdir(exist_ok=True)
    (d / 'reply.json').unlink(missing_ok=True)

    def build(jpeg):
        out, asked = pymupdf.open(), []
        for no, view, native, covers in wanted:
            page = doc[no]
            scale = min(native, math.sqrt(MAX_PIXELS / abs(view.get_area())))
            pix = _flat(page, scale, covers, view)
            image = {'stream': pix.tobytes('jpeg', jpg_quality=90)} if jpeg else {'pixmap': pix}
            xref = out.new_page(width=page.rect.width, height=page.rect.height).insert_image(view, **image)
            out.xref_set_key(xref, 'Interpolate', 'true')   # enlarged in hard blocks, small lettering can't be read
            asked.append({'no': no, 'view': list(view), 'native': scale})
        out.save(d / 'pages.pdf', deflate=True)
        return asked

    asked = build(False)
    if (d / 'pages.pdf').stat().st_size > MAX_SENT:
        asked = build(True)
    write_json_atomic(d / 'pages.json', {'pdf': fingerprint(pdf_path), 'pages': asked})


def read(run, pdf_path, step, sandbox=False):
    """The pages, or None when picture pages have been written out for the sandbox to read first."""
    doc = pymupdf.open(pdf_path)
    if doc.needs_pass:
        raise Stop('The PDF is locked with a password.')
    pages, wanted, reply = [], [], _reply(run.dir, pdf_path)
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
        covered = sum(r.get_area() for r, _ in _pictures(page, 0))
        n, share = sum(t['source'] == 'text' for t in tokens), covered / page.rect.get_area()
        # a picture may be pasted on a much larger empty page
        picture = share > .5 or share > .05 and n < 40 and sum(s['kind'] == 'drawn' for s in shapes) < 50
        view, left = page.rect, 0
        if picture and share < .8:   # show the picture, not the empty paper round it
            boxes = [(r * m).normalize() for r, _ in _pictures(page, .02)]   # a title block is small, and is read
            view = pymupdf.Rect(min(r.x0 for r in boxes), min(r.y0 for r in boxes), max(r.x1 for r in boxes), max(r.y1 for r in boxes)) & page.rect
            if left := sum(not view.contains((r * m).normalize() & page.rect) for r, _ in _pictures(page, 0)):
                run.issue('read', f'Page {no + 1}: {left} picture(s) too small to be part of the drawing lie beside it.', 'Did not read them.', 'none', 'note')
        extra = {}
        if picture and n < 40:
            if reply is None and sandbox:
                wanted.append((no, view, _native(page), covers))
                continue
            if isinstance(reply, dict) and no in reply:
                extra = {'reader': 'RapidOCR'}
                every = _sandbox_words(reply[no], page.rect)
            else:
                why = None if reply is None else reply if isinstance(reply, str) else UNFINISHED
                short = 'the sandbox did not finish' if why == UNFINISHED else 'the sandbox could not be used' if why else 'no sandbox was used'
                if why:
                    run.issue('read', f'Page {no + 1}: {why}', 'Tried Tesseract instead.', 'code')
                if shutil.which('tesseract'):
                    extra, every = {'reader': 'Tesseract', 'fallback': short}, _ocr(page, covers)
                elif isinstance(reply, dict):   # other pages were finished, and are used
                    extra, every = {'unread': short}, []
                else:
                    raise Stop(f"This drawing is a picture. {why.rstrip('.')}, and Tesseract is not installed, so it can\'t be read." if why else
                               "This drawing is a picture. No sandbox key (E2B_API_KEY) is set and Tesseract is not installed, so it can\'t be read.", 'code')
            tokens += (found := _surest(every))
            ink_colours(page, found)
            extra |= {'read': True, 'ocr': every}
            run.issue('read', f'Page {no + 1} is a picture with almost no text in it ({n} words).',
                      'The text reader did not read it.' if 'unread' in extra else
                      f'Read {len(found)} words from the picture with {extra["reader"]} instead. Some tags will be missed or misread, so a tag that seems absent is reported as "can\'t verify".', 'input')
        painted, line = _painted(page, m) if picture else ([], 0.0)
        shapes += painted
        middle = lambda t: ((t['bbox'][0] + t['bbox'][2]) / 2, (t['bbox'][1] + t['bbox'][3]) / 2)
        covered_by = lambda t: any(b[0] <= middle(t)[0] <= b[2] and b[1] <= middle(t)[1] <= b[3] for b in covers)
        if 'ocr' in extra:
            extra['ocr'] = [t for t in extra['ocr'] if not covered_by(t)]
        hidden = [t for t in tokens if covered_by(t)]
        if hidden:   # the sender covered it on purpose: it must not reach a report or a prompt
            tokens = [t for t in tokens if t not in hidden]
            run.issue('read', f'Page {no + 1} has {len(hidden)} piece(s) of text under a cover box. The text is still in the PDF file.', 'Left it out. The sender should remove it, not cover it.', 'input')
        sizes = [t['size'] for t in tokens if t.get('size')]
        if not sizes and 'unread' not in extra:
            raise Stop(f'Page {no + 1} has no readable text at all.')
        pages.append({'no': no, 'width': page.rect.width, 'height': page.rect.height, 'view': list(view), 'picture': picture, 'line': line, 'h': round(statistics.median(sizes), 3) if sizes else None,
                      'shapes': shapes, 'tokens': tokens, **extra, **({'left_out': left} if left else {})})
    if wanted:
        _send(run, pdf_path, doc, wanted)
        step['result'] = 'This drawing is a picture. Its text is being read in a sandbox.'
        return None
    known = [p['h'] for p in pages if p['h']]
    if not known:
        raise Stop("This drawing is a picture. The sandbox did not finish reading it, and Tesseract is not installed, so it can\'t be read.", 'code')
    for p in pages:
        p['h'] = p['h'] or statistics.median(known)   # an unread page takes its letter size from the others
    step['result'] = ', '.join(f"page {p['no'] + 1}: {len(p['tokens'])} text items, {len(p['shapes'])} drawn shapes, text height {p['h']:g} pt" for p in pages)
    return pages
