"""What the survey agent sees: page images with a coordinate grid, zoomed
regions, and the PDF's text layer.

Every coordinate is a normalized, top-left-origin fraction of the visible page
(the pipeline's convention, see pipeline/geometry.py), so a region the agent
reads off a grid label is the region the viewer paints.

The grid is drawn with PyMuPDF alone: the rendered region is placed on a
scratch PDF page the size of the image, the grid and labels are drawn on it,
and that page is rendered again.
"""
import base64
import re

import pymupdf

from ..pipeline.pdf import extract_text_items, render_region

# Claude scales larger images down to about this on the long side anyway.
IMAGE_PX = 1568
GRID_COLOR = (0.05, 0.35, 0.95)
NICE_STEPS = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2)
NODE_COLORS = ((0.90, 0.10, 0.10), (0.00, 0.55, 0.20), (0.10, 0.30, 0.95), (0.85, 0.45, 0.00), (0.60, 0.10, 0.75),
               (0.00, 0.60, 0.65), (0.75, 0.55, 0.00), (0.85, 0.10, 0.55), (0.35, 0.35, 0.35), (0.45, 0.25, 0.05))


def clamp_region(region):
    x = min(max(float(region['x']), 0.0), 1.0)
    y = min(max(float(region['y']), 0.0), 1.0)
    width = min(max(float(region['width']), 0.0), 1.0 - x)
    height = min(max(float(region['height']), 0.0), 1.0 - y)
    return {'x': x, 'y': y, 'width': width, 'height': height}


def _grid_step(region):
    span = max(region['width'], region['height'])
    return next((s for s in NICE_STEPS if span / s <= 10), NICE_STEPS[-1])


def _label(value, step):
    digits = max(0, -int(f'{step:e}'.split('e')[1]))
    return f'{value:.{digits}f}'


def _annotate(png, region, *, grid=True, boxes=()):
    """Draws the coordinate grid and any node boxes over a rendered region."""
    src = pymupdf.open(stream=png, filetype='png')
    w, h = src[0].rect.width, src[0].rect.height
    doc = pymupdf.open()
    page = doc.new_page(width=w, height=h)
    page.insert_image(page.rect, stream=png)

    def px(x, y):
        return ((x - region['x']) / region['width'] * w, (y - region['y']) / region['height'] * h)

    font = max(9.0, min(w, h) / 70)
    for i, box in enumerate(boxes):
        color = NODE_COLORS[i % len(NODE_COLORS)] if box.get('color') is None else box['color']
        for k, r in enumerate(box['regions']):
            x0, y0 = px(r['x'], r['y'])
            x1, y1 = px(r['x'] + r['width'], r['y'] + r['height'])
            page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=color, fill=color, fill_opacity=0.12, width=3)
            # The full label once, on the node's first rectangle; its other rectangles get the short id.
            text = box['label'] if k == 0 else box['label'].split(' ')[0]
            size = font * 1.3
            tw = pymupdf.get_text_length(text, fontsize=size)
            page.draw_rect(pymupdf.Rect(x0, y0, x0 + tw + 8, y0 + size * 1.5), color=None, fill=(1, 1, 1), fill_opacity=0.85)
            page.insert_text((x0 + 4, y0 + size * 1.15), text, fontsize=size, color=color)

    if grid:
        step = _grid_step(region)
        for axis in ('x', 'y'):
            start, size = region[axis], region['width' if axis == 'x' else 'height']
            k = int(start / step) + 1
            while k * step < start + size - 1e-9:
                v = k * step
                if axis == 'x':
                    p, _ = px(v, region['y'])
                    page.draw_line((p, 0), (p, h), color=GRID_COLOR, width=0.8, stroke_opacity=0.45)
                    page.draw_rect(pymupdf.Rect(p + 1, 1, p + font * 3.2, font * 1.4), color=None, fill=(1, 1, 1), fill_opacity=0.85)
                    page.insert_text((p + 2, font * 1.1), _label(v, step), fontsize=font, color=GRID_COLOR)
                else:
                    _, p = px(region['x'], v)
                    page.draw_line((0, p), (w, p), color=GRID_COLOR, width=0.8, stroke_opacity=0.45)
                    page.draw_rect(pymupdf.Rect(1, p + 1, font * 3.2, p + font * 1.4), color=None, fill=(1, 1, 1), fill_opacity=0.85)
                    page.insert_text((2, p + font * 1.1), _label(v, step), fontsize=font, color=GRID_COLOR)
                k += 1
    return page.get_pixmap(alpha=False).tobytes('png')


class Drawing:
    """One PDF, opened once for the survey, with its text layer read lazily per page."""

    def __init__(self, pdf_path):
        self.doc = pymupdf.open(str(pdf_path))
        self._text = {}

    @property
    def page_count(self):
        return len(self.doc)

    def page(self, index):
        if not 0 <= index < len(self.doc):
            raise ValueError(f'page {index} does not exist; the drawing has pages 0 to {len(self.doc) - 1}')
        return self.doc[index]

    def text_items(self, index):
        if index not in self._text:
            self._text[index] = [t for t in extract_text_items(self.page(index), index) if t['str'].strip()]
        return self._text[index]

    def page_info(self, index):
        page = self.page(index)
        return {'pageIndex': index, 'widthPt': round(page.rect.width), 'heightPt': round(page.rect.height),
                'textItems': len(self.text_items(index))}

    def render(self, index, region=None, *, grid=True, boxes=()):
        region = clamp_region(region or {'x': 0, 'y': 0, 'width': 1, 'height': 1})
        if region['width'] < 0.005 or region['height'] < 0.005:
            raise ValueError('the region is too small: make width and height at least 0.005')
        raw = render_region(self.page(index), region, target_px=IMAGE_PX)['png']
        return _annotate(raw, region, grid=grid, boxes=boxes), region

    def text_in(self, index, region, limit=200):
        r = clamp_region(region)
        inside = []
        for t in self.text_items(index):
            b = t['bbox']
            cx, cy = b['x'] + b['width'] / 2, b['y'] + b['height'] / 2
            if r['x'] <= cx <= r['x'] + r['width'] and r['y'] <= cy <= r['y'] + r['height']:
                inside.append((cy, cx, t))
        inside.sort(key=lambda e: (round(e[0], 3), e[1]))
        return [_text_entry(t) for _, _, t in inside[:limit]], len(inside)

    def find(self, index, query, limit=40):
        q = query.strip().lower()
        qn = normalize_tag(query)
        hits = []
        for t in self.text_items(index):
            s = t['str'].lower()
            if q in s or (len(qn) >= 3 and qn in normalize_tag(t['str'])):
                hits.append(_text_entry(t))
        return hits[:limit], len(hits)

    def locate_tag(self, index, tag):
        """Centers of text items that ARE this tag (ignoring spaces, dashes and case)."""
        key = normalize_tag(tag)
        if len(key) < 3:
            return []
        out = []
        for t in self.text_items(index):
            if normalize_tag(t['str']) == key:
                b = t['bbox']
                out.append((b['x'] + b['width'] / 2, b['y'] + b['height'] / 2))
        return out


def normalize_tag(text):
    return re.sub(r'[^A-Z0-9]', '', text.upper())


def _text_entry(t):
    b = t['bbox']
    entry = {'text': t['str'], 'x': round(b['x'] + b['width'] / 2, 4), 'y': round(b['y'] + b['height'] / 2, 4)}
    if t.get('angle'):
        entry['angle'] = t['angle']
    return entry


def inside(point, regions, pad=0.004):
    x, y = point
    return any(r['x'] - pad <= x <= r['x'] + r['width'] + pad and r['y'] - pad <= y <= r['y'] + r['height'] + pad for r in regions)


def image_block(png):
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': base64.b64encode(png).decode('ascii')}}
