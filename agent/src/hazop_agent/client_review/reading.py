"""Reading a picture twice: the text reader (sheet.py) and a model, which reads enlarged tiles and says where each piece of
text is. Code keeps a piece only if there is lettering at that place, so nothing can be read out of blank paper.

A tag either reader saw counts as printed. Only what both read at the same place is certain, and only that can support an
"incorrect" finding (compare, agreed)."""
import json
import math
import re

import cv2
import numpy as np
import pymupdf

from . import inventory
from .core import box_gap, fingerprint, key
from .sheet import ink_colours

LETTER = 24     # pixels: how tall lettering is made in a tile
TILE = 1500     # pixels along a tile's side
OVERLAP = .12

PROMPT = """# Read the lettering on a drawing

Each `tile_*.png` is an enlarged part of one P&ID that is only a picture. List every tag, pipe number, note and label exactly as printed.
- An instrument circle or an interlock diamond is one item: join its letters and number with a hyphen (`FT-101`) and set `bubble` to true.
- `at` is the box round the text, in percent of that tile: [left, top, right, bottom]. For a circle, the box round its lettering.
- `turned` is true when the text runs up or down the page.
- Copy what is printed, also when it looks like a mistake. Leave out anything you can't read; never complete or guess a tag.
- The tiles overlap. Text cut off at an edge is whole in the next tile: list it only there.

## Answer: `reply.json`
{"tiles": [{"tile": "tile_1", "items": [{"text": "...", "at": [10.0, 20.5, 18.0, 22.0], "bubble": false, "turned": false}]}]}
"""


def write_task(run, pdf_path, pages):
    """Tiles of the picture pages. Nothing is written when there are none."""
    d, tiles = run.dir / 'read', []
    pictures = [p for p in pages if p.get('read')]
    if not pictures:
        return
    d.mkdir(exist_ok=True)
    doc = pymupdf.open(pdf_path)
    for p in pictures:
        r, z = pymupdf.Rect(p['view']), LETTER / p['h']
        nx, ny = max(1, math.ceil(r.width * z / TILE)), max(1, math.ceil(r.height * z / TILE))
        w, h = r.width / nx, r.height / ny
        for j in range(ny):
            for i in range(nx):
                box = pymupdf.Rect(r.x0 + i * w - w * OVERLAP, r.y0 + j * h - h * OVERLAP, r.x0 + (i + 1) * w + w * OVERLAP, r.y0 + (j + 1) * h + h * OVERLAP) & r
                pix = doc[p['no']].get_pixmap(matrix=pymupdf.Matrix(z, z), clip=box, colorspace=pymupdf.csRGB)
                if np.frombuffer(pix.samples, np.uint8).std() < 4:
                    continue   # blank
                tiles.append({'tile': f'tile_{len(tiles) + 1}', 'page': p['no'], 'box': list(box)})
                pix.save(d / f"{tiles[-1]['tile']}.png")
    (d / 'TASK.md').write_text(PROMPT, encoding='utf-8')
    (d / 'tiles.json').write_text(json.dumps({'pdf': fingerprint(pdf_path), 'tiles': tiles}), encoding='utf-8')


def merge(run, pdf_path, pages, step):
    """Puts what the model read in place of the text reader's words at the same places."""
    d = run.dir / 'read'
    if not (d / 'reply.json').exists():
        return
    asked = json.loads((d / 'tiles.json').read_text(encoding='utf-8'))
    if asked['pdf'] != fingerprint(pdf_path):
        run.issue('reading', 'The reading in this folder is of another PDF.', 'Ignored it.', 'none')
        return
    where, doc, new, blank = {t['tile']: t for t in asked['tiles']}, pymupdf.open(pdf_path), [], []
    ink = {}
    for part in json.loads((d / 'reply.json').read_text(encoding='utf-8'))['tiles']:
        tile = where.get(part['tile'])
        for it in part['items'] if tile else []:
            page = next(p for p in pages if p['no'] == tile['page'])
            x0, y0, x1, y1 = tile['box']
            a = it['at']
            box = [x0 + (x1 - x0) * a[0] / 100, y0 + (y1 - y0) * a[1] / 100, x0 + (x1 - x0) * a[2] / 100, y0 + (y1 - y0) * a[3] / 100]
            if page['no'] not in ink:
                z = 12 / page['h']
                pix = doc[page['no']].get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csRGB)
                img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
                ink[page['no']] = (z, (img.max(2) < 190).astype(np.uint8))
            z, dark = ink[page['no']]
            spot = dark[max(0, int(box[1] * z)):math.ceil(box[3] * z), max(0, int(box[0] * z)):math.ceil(box[2] * z)]
            if not it['text'].strip() or not spot.size or spot.mean() < .04 or spot.mean() > .8:
                blank.append(it['text'])
                continue
            if any(o['page'] == page['no'] and o['text'] == it['text'] and _over(o['bbox'], box) for o in new):
                continue   # read in two overlapping tiles
            new.append({'page': page['no'], 'text': it['text'].strip(), 'bbox': box, 'colour': None, 'source': 'model', 'bubble': bool(it.get('bubble')),
                        'dir': (0, -1) if it.get('turned') else (1, 0), 'size': min(box[2] - box[0], box[3] - box[1])})
    for p in pages:
        mine = [t for t in new if t['page'] == p['no']]
        if mine:
            ink_colours(doc[p['no']], mine)
            covered = lambda t: t['source'] == 'ocr' and any(_over(o['bbox'], t['bbox']) for o in mine)
            p['replaced'] = [t for t in p['tokens'] if covered(t)]   # marks still looks for node labels in these
            p['tokens'] = [t for t in p['tokens'] if not covered(t)] + mine
    if blank:
        run.issue('reading', f"{len(blank)} piece(s) of text were read where there is no lettering: {', '.join(blank[:8])}.", 'Left them out.', 'prompt')
    step['result'] = f'{len(new)} pieces of text read by the model, {len(blank)} refused'


def runs(text):
    """The keys of every run of neighbouring words, so hyphens and spaces don't count, but nothing matches inside a longer code."""
    parts = [x for x in re.split(r'[\s,;()]+', text or '') if x]
    return {key(''.join(parts[i:j])) for i in range(len(parts)) for j in range(i + 1, min(i + 6, len(parts)) + 1)} - {''}


def compare(page):
    """What each reader saw on a picture page: page['readers'] = {reader: [(key, box)]}, page['seen'] = the keys of either,
    page['differ'] = the tags and numbers only the text reader had where the model read something else."""
    page['readers'] = {}
    for who, tokens in (('ocr', page['ocr']), ('model', [t for t in page['tokens'] if t['source'] == 'model'])):
        found = [(k, t['bbox']) for t in tokens for k in runs(t['text'])]
        found += [(g['key'], g['bbox']) for g in inventory._tokens_to_tags({**page, 'tokens': tokens, 'labels': []})]   # an instrument's letters over its number
        page['readers'][who] = found
    page['seen'] = {k for found in page['readers'].values() for k, _ in found}
    replaced = page.get('replaced', [])
    theirs = inventory._tokens_to_tags({**page, 'tokens': replaced, 'labels': []})
    theirs += [{'tag': w, 'key': key(w), 'kind': 'drawing', 'bbox': t['bbox']} for t in replaced for w in inventory._cited(t['text'])]
    differ = {}
    for g in theirs:
        if not any(k == g['key'] and box_gap(b, g['bbox']) <= 4 * page['h'] for k, b in page['readers']['model']):
            ai = [t['text'] for t in page['tokens'] if t['source'] == 'model' and _over(t['bbox'], g['bbox'])]
            differ.setdefault((g['key'], *g['bbox']), {**{x: g[x] for x in ('tag', 'key', 'kind', 'bbox')}, 'ai': ai})
    page['differ'] = list(differ.values())


def agreed(page, k, box, within=False):
    """Whether both readers read `k` near `box` (`within`: perhaps as the end of a longer code). True where there is one way to read."""
    return 'readers' not in page or all(any((x == k or within and x.endswith(k)) and box_gap(b, box) <= 4 * page['h'] for x, b in found) for found in page['readers'].values())


def read_by(pages):
    """One sentence on who read the picture pages, for the reports and coverage.json; None when no page was read from a picture."""
    read = [p for p in pages if p.get('read')]
    if not read:
        return None
    missed = ''.join(f' Page {p["no"] + 1} was not read by the text reader, because {p["unread"]}.' for p in read if p.get('unread'))
    who = ' and '.join(sorted({p['reader'] for p in read if not p.get('unread')}))
    if not who:
        return missed.strip()
    fallback = next((f' ({p["fallback"]})' for p in read if p.get('fallback')), '')
    if any(p.get('readers', {}).get('model') for p in read):
        return f'Read by {who}{fallback} and by the AI.{missed}'
    return f'Read by {who} only{fallback}, so nothing read from the picture is reported as incorrect.{missed}'


def _over(a, b):
    """Whether the middle of either box lies in the other."""
    mid = lambda r: ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
    inside = lambda p, r: r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]
    return inside(mid(a), b) or inside(mid(b), a)
