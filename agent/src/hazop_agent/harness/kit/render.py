"""Render part of input/drawing.pdf to a PNG.

    python kit/render.py X0 Y0 X1 Y1 [--dpi 200] --out scratch/name.png

X0..Y1 are page fractions (0-1, top-left origin), the same space as text_items.json.
"""
import argparse

import pymupdf

ap = argparse.ArgumentParser()
for name in ('x0', 'y0', 'x1', 'y1'):
    ap.add_argument(name, type=float)
ap.add_argument('--dpi', type=int, default=200)
ap.add_argument('--out', required=True)
a = ap.parse_args()
MAX_PX = 1600  # images reach the model at most this size on the long side (harness/e2b_shell.py)

page = pymupdf.open('input/drawing.pdf')[0]
r = page.rect
clip = pymupdf.Rect(r.x0 + a.x0 * r.width, r.y0 + a.y0 * r.height, r.x0 + a.x1 * r.width, r.y0 + a.y1 * r.height)
zoom = min(a.dpi / 72, MAX_PX / max(clip.width, clip.height))
pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip)
pix.save(a.out)
note = '' if zoom * 72 >= a.dpi - 0.5 else f' (capped at {MAX_PX}px; render a smaller box for more detail)'
print(f'{a.out}: {pix.width}x{pix.height}px at {zoom * 72:.0f} dpi{note}')
