"""List the text items whose centre lies inside a box of the page.

    python kit/texts.py X0 Y0 X1 Y1

X0..Y1 are page fractions (0-1, top-left origin), the same space as input/text_items.json.
One line per item: id, text, x y width height.
"""
import json
import sys

x0, y0, x1, y1 = map(float, sys.argv[1:5])
items = json.load(open('input/text_items.json', encoding='utf-8'))
inside = [t for t in items
          if x0 <= t['bbox']['x'] + t['bbox']['width'] / 2 <= x1 and y0 <= t['bbox']['y'] + t['bbox']['height'] / 2 <= y1]
for t in inside:
    b = t['bbox']
    print(f"{t['id']}\t{t['str']!r}\t{b['x']:.4f} {b['y']:.4f} {b['width']:.4f} {b['height']:.4f}")
print(f'{len(inside)} text items in the box')
