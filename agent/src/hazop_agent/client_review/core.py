"""Geometry, tags and the run log shared by every step."""
import hashlib
import json
import math
import re
import time
from contextlib import contextmanager
from pathlib import Path

from ..pipeline.jobs import write_json_atomic

QUOTES = str.maketrans({'”': '"', '“': '"', '″': '"', '–': '-', '—': '-', '’': "'", '\u00a0': ' '})
QUOTES[ord('°')] = '"'   # an inch mark is often read from a picture as a degree sign
# A line number: size, then at least two hyphenated parts. The size may be unknown (XX).
LINE_RE = re.compile(r'(?<![\w/])(?:(?:\d+(?:/\d+)?|[¼½¾]|XX?)\s?"\s?-\s?[A-Z]{1,5}-\d{2,6}[A-Z]?(?:-[A-Z0-9]{1,8})*|(?:\d{1,2}(?:/\d+)?|XX?)\s?-\s?[A-Z]{1,5}-\d{2,6}[A-Z]?(?:-[A-Z0-9]{1,8})+|[A-Z]{1,5}-\d{2,6}[A-Z]?-(?:NB|DN|NPS)\s?\d+(?:-[A-Z0-9]{1,8})*)(?![\w-])')   # metric sheets write the bore in the middle: 'WX-901-DN80-A1'. Otherwise, without an inch mark it needs a pipe class: '20-P-901' is a pump in area 20
# A nozzle: short letter-number name followed by its size, e.g. N3-4\" or N12/1\".
NOZZLE_RE = re.compile(r'(?<![\w"/-])([A-Z]{1,2})(\d{1,3}[A-Z]?)\s?[-/]\s?\d+(?:/\d+)?\s?"')
# 'P-01 to P-05': every number in between is meant.
RANGE_RE = re.compile(r'((?:\d+"\s?-\s?)?[A-Z]{1,5}-)(\d{2,6})\s*(?:to|through|thru)\s*(?:\1)?(\d{2,6})(?![\w"])')
# A tag: optional area number, letters, number, optional train letters (A/B or -A). With an area number the hyphen is required.
TAG_RE = re.compile(r'(?<![\w"/-])(?:(\d{2,4})-(?=[A-Z]{1,5}-))?([A-Z]{1,5})-?(\d{2,5})(-?[A-Z])?((?:\s?/\s?[A-Z](?![A-Z0-9]))*)(?![\w-]|\s?")')
# Codes and standards that read like tags. General engineering vocabulary, not drawing content.
NOT_TAGS = {'API', 'ASME', 'IEC', 'ISO', 'NFPA', 'OISD', 'BS', 'EN', 'IS', 'DIN', 'SIL', 'REV', 'NOTE', 'NODE', 'ROW', 'SHEET', 'UNIT', 'REC', 'DN', 'NB', 'NPS', 'SCH', 'PAGE', 'PID', 'PFD', 'DWG', 'DRG'}
NODE_RE = re.compile(r'^\W*(?:HAZOP\s+)?(?:NODE|N)\s*(?:NO\.?|NUMBER)?\s*[-#.:]?\s*0*(\d{1,3})([A-Z]?)(?![\d"/])', re.I)


# The only things said about a sandbox that failed (sandbox.py writes them, sheet.py accepts nothing else).
TOO_SLOW = 'The sandbox that reads pictures took too long.'
UNUSABLE = 'The sandbox that reads pictures could not be used.'
TOO_BIG = 'The pictures are too large to send to the sandbox that reads them.'
MAX_SENT = 100 * 1024 * 1024   # the upload is read into the server's memory


def fingerprint(pdf_path):
    return hashlib.sha256(pdf_path.read_bytes()).hexdigest()


def key(s):
    return re.sub(r'[^A-Z0-9]', '', (s or '').translate(QUOTES).upper())


def parse_tags(text):
    """[{tag, key, kind: line|tag, prefix, number, pos}] in the text, each once. P-901A/B gives both pumps."""
    text = (text or '').translate(QUOTES)
    out, seen = [], set()

    def add(tag, kind, prefix, number, pos):
        if key(tag) not in seen:
            seen.add(key(tag))
            out.append({'tag': tag, 'key': key(tag), 'kind': kind, 'prefix': prefix, 'number': number, 'pos': pos})
    for m in RANGE_RE.finditer(text):
        lo, hi = int(m[2]), int(m[3])
        if lo < hi <= lo + 60:
            text += ' ' + ' '.join(f'{m[1]}{n:0{len(m[2])}d}' for n in range(lo, hi + 1))
    for m in LINE_RE.finditer(text):
        add(re.sub(r'\s', '', m.group()), 'line', '', '', m.start())
    rest = LINE_RE.sub(lambda m: ' ' * len(m.group()), text)
    for m in NOZZLE_RE.finditer(rest):
        add(m[1] + m[2], 'nozzle', m[1], m[2], m.start())
    rest = NOZZLE_RE.sub(lambda m: ' ' * len(m.group()), rest)
    for m in TAG_RE.finditer(rest):
        area, prefix, number, suffix, more = m.groups()
        if prefix in NOT_TAGS:
            continue
        for s in [suffix or '', *re.findall(r'[A-Z]', more)]:
            add(f"{area + '-' if area else ''}{prefix}-{number}{s}", 'tag', prefix, number, m.start())
    return out


def node_id(text, bare=False):
    """'Node 01', 'N1', 'NODE-1: Surge drum' -> 'N1'. `bare` also reads a lone number, or '1 - Surge drum'."""
    s = str(text or '').strip()
    if bare and (m := re.fullmatch(r'0*(\d{1,3})(?:\.0)?([A-Z]?)(?:\s*[-:–—.)]\s*[^\d\s].*)?', s, re.S)):
        return f'N{m[1]}{m[2]}'
    m = NODE_RE.match(s)
    return f'N{m[1]}{m[2].upper()}' if m else None


LOOKS = str.maketrans('OQDILZSBG', '000112586')


def same_shape(a, b):
    """Equal once letters and digits that a picture reader confuses are folded together."""
    return key(a).translate(LOOKS) == key(b).translate(LOOKS)


def near_miss(a, b):
    """Same characters with two neighbours swapped, or one character different in the number."""
    if a == b or len(a) != len(b) or len(a) < 4:
        return False
    d = [i for i in range(len(a)) if a[i] != b[i]]
    return len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]


# ---------------------------------------------------------------- geometry (page points, displayed orientation)
def on_page(p, at):
    """Percent of the part of the page that holds the drawing -> a box on the page."""
    x0, y0, x1, y1 = p['view']
    return [x0 + at[0] / 100 * (x1 - x0), y0 + at[1] / 100 * (y1 - y0), x0 + at[2] / 100 * (x1 - x0), y0 + at[3] / 100 * (y1 - y0)]


def seg_point(px, py, s):
    x0, y0, x1, y1 = s
    dx, dy = x1 - x0, y1 - y0
    n = dx * dx + dy * dy
    t = 0 if n == 0 else max(0, min(1, ((px - x0) * dx + (py - y0) * dy) / n))
    return math.hypot(px - x0 - t * dx, py - y0 - t * dy)


def seg_box(s, b):
    """Distance from a segment to a box."""
    n = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / max(1.0, min(b[2] - b[0], b[3] - b[1]) / 2)))
    best = math.inf
    for i in range(n + 1):
        x, y = s[0] + (s[2] - s[0]) * i / n, s[1] + (s[3] - s[1]) * i / n
        best = min(best, math.hypot(max(b[0] - x, 0, x - b[2]), max(b[1] - y, 0, y - b[3])))
    return best


def box_gap(a, b):
    return math.hypot(max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0))


def union(boxes):
    boxes = list(boxes)
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def shape_dist(shape, box):
    """Distance from a painted shape (its segments, or its filled area) to a box."""
    if shape['area'] and box_gap(shape['bbox'], box) == 0:
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        if shape['bbox'][0] <= cx <= shape['bbox'][2] and shape['bbox'][1] <= cy <= shape['bbox'][3]:
            return 0.0
    if box_gap(shape['bbox'], box) > 40 * shape['h']:
        return box_gap(shape['bbox'], box)
    return max(0.0, min((seg_box(s, box) for s in shape['segs']), default=box_gap(shape['bbox'], box)) - shape['width'] / 2)


# ---------------------------------------------------------------- the run log
class Run:
    """A run folder: step results as JSON, and log.json with every issue met.

    An issue says what happened, what the pipeline did about it and where the fix belongs:
    fix = 'code' | 'prompt' | 'input' | 'none'. The report is built from it."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        f = self.dir / 'log.json'
        self.log = json.loads(f.read_text(encoding='utf-8')) if f.exists() else {'steps': [], 'issues': []}

    def save(self, name, data):
        p = self.dir / f'{name}.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(p, data)   # the status route reads log.json while this process writes it

    def load(self, name):
        return json.loads((self.dir / f'{name}.json').read_text(encoding='utf-8'))

    def has(self, name):
        return (self.dir / f'{name}.json').exists()

    def issue(self, step, what, did, fix='none', level='warning'):
        self.log['issues'].append({'step': step, 'level': level, 'what': what, 'did': did, 'fix': fix})

    @contextmanager
    def step(self, name):
        """Times a step, and replaces what an earlier run of the same step logged."""
        self.log['steps'] = [s for s in self.log['steps'] if s['name'] != name]
        self.log['issues'] = [i for i in self.log['issues'] if i['step'] != name]
        rec, t = {'name': name, 'status': 'ok', 'result': ''}, time.time()
        try:
            yield rec
        except Stop as err:
            rec.update(status='failed', result=str(err))
            self.issue(name, str(err), 'Stopped here. Later steps were not run.', err.fix, 'failed')
            raise
        except Exception as err:
            rec.update(status='failed', result=f'{type(err).__name__}: {err}')
            self.issue(name, f'{type(err).__name__}: {err}', 'Crashed.', 'code', 'failed')
            raise
        finally:
            rec['seconds'] = round(time.time() - t, 2)
            self.log['steps'].append(rec)
            self.save('log', self.log)


class Stop(Exception):
    """The step cannot give a trustworthy result. Failing is the right outcome."""

    def __init__(self, msg, fix='input'):
        super().__init__(msg)
        self.fix = fix
