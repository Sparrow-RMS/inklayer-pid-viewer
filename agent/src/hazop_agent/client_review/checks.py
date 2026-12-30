"""Step 5: checks that need no judgement. Each finding names its evidence on the drawing and in the worksheet."""
import hashlib
import re
from collections import defaultdict

from ..pipeline.step3.rules import REQUIRED_GUIDEWORDS
from .core import LINE_RE, QUOTES, key, near_miss, parse_tags, same_shape
from .inventory import _cited, _codes, is_item
from .reading import _over
from .worksheet import GUIDE, PARAM

# What a node holds, by the words used for it or the usual tag letters -> parameters it must be studied for (node_rules.md, Step 6a).
HOLDS = [(r'\btank\b(?!\s*(farm|drain|area))|vessel|drum|receiver|sump|\bpit\b|storage|column|reactor', {'TK', 'T', 'V', 'D', 'PIT', 'C', 'R'}, ('level', 'pressure', 'temperature', 'composition')),
         (r'\bpumps?\b(?![\s-]*(house|room|station))|compressor|blower|transfer', {'P', 'PU', 'K'}, ('flow', 'pressure')),
         (r'exchanger|heater|cooler|condenser|reboiler', {'E', 'HE', 'H'}, ('temperature',)),
         (r'filter|strainer', {'F'}, ('flow', 'pressure'))]
VERDICT = [('not credited', r'not\s+credited|no\s+credit|not\s+claimed'), ('to be verified', r'credit\s+after|to\s+be\s+(verified|confirmed)|if\s+verified'), ('credited', r'\bcredited\b')]
NOTHING = re.compile(r'\W*(none|nil|n/?a|no(ne)?\s+(identified|shown|specific)?.*|tbd|-+)?\W*', re.I)
NOT_CREDIBLE = re.compile(r'\bnot\s+(credible|applicable|possible|considered)\b|\bno\s+(credible|new|further|additional|significant)\b|\bn/a\b', re.I)
HARMLESS = re.compile(r'\bno\s+(significant|safety|adverse|hazardous?|major|credible)\b|operab', re.I)
LEFTOVER = re.compile(r'\b[A-Z0-9]*\s?EDIT\b(?=\s\w+:)|\bTODO\b|\bTBC\b|\bXXX+\b(?!-)|\blorem\b|\bplaceholder\b|\bp\d+-(?:node|[a-z]{1,3})-\d+\b', re.I)
OVERALL = re.compile(r'\b(whole|overall|general|global|common|entire)\b', re.I)   # a node for the plant as a whole, not a place on the sheet
# In a drawing-number field: a date, or a revision, sheet or page with its value.
DATE = re.compile(r'(?<![\w-])(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[ .-](?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*[ .-]\d{2,4})(?![\w-])')
NOT_A_NUMBER = re.compile(r'(?<![\w/-])(?:REV(?:ISION)?|SH(?:EE)?T|PAGE|ISSUED?|DATED?)(?![A-Z])\.?\s*(?:NO\.?)?\s*[-:#]?\s*(?:(?:\d{1,3}[A-Z]?|[A-Z]\d?)(?![\w-]))?')
STUDY = re.compile(r'(?:HAZOP|HAZID|LOPA|MOC)(?![A-Z])')   # the number of a study, not of a drawing
FAILS = re.compile(r'\b(fail|fault|malfunction|error|stuck|reads?\s+(low|high|false|wrong)|defect|not\s+work)', re.I)


def norm(t):
    return re.sub(r'\W+', ' ', t.lower()).strip()


def nothing(items):
    return not [s for s in items if not NOTHING.fullmatch(s['text'])]


def verdict(t):
    return next((n for n, rx in VERDICT if re.search(rx, t, re.I)), None)


FILLER = set('of the to in from at on for and or by with is an than'.split())   # not 'a', which may name a train


def _alike(a, b, empty):
    """How far two texts name the same things, 0 to 1: the words every row has (guide words, parameters) don't count.
    `empty` is what two texts with nothing else in them are worth."""
    def content(t):
        for _, rx in GUIDE + PARAM:
            t = re.sub(rf'\b(?:{rx})\b', ' ', t, flags=re.I)
        return set(norm(t).split()) - FILLER
    a, b = content(a), content(b)
    named = lambda s: {w for w in s if len(w) == 1 or any(c.isdigit() for c in w)}
    if named(a) and named(b) and named(a) != named(b):   # line X against line Z, one vessel against another
        return 0
    if a == b:
        return 1 if a or empty else 0
    return len(a & b) / len(a | b)


def cited_at(entry, field):
    """Where the workbook gives this field of a node or a loose entry: it may be on another sheet than the node's first mention."""
    sheet, cell = (entry.get('cells') or {}).get(field) or (entry['sheet'], entry['cell'])
    return {'sheet': sheet, 'cell': cell}


def names(xs, limit=8):
    xs = list(dict.fromkeys(xs))
    more = f' and {len(xs) - limit} more' if len(xs) > limit else ''
    xs = xs[:limit]
    return (xs[0] if len(xs) == 1 else ', '.join(xs) if more else ', '.join(xs[:-1]) + ' and ' + xs[-1]) + more if xs else ''


ALONE = {'nodes': {}, 'deviations': [], 'loose': [], 'columns': {}}   # no worksheet: only what the drawing can show by itself is checked

# Checks that claim something about the drawing, so the second look can check them on it (judge.py).
ON_SHEET = {'marking-unclear', 'node-not-in-worksheet', 'drawing-number', 'tag-typo', 'tag-not-found', 'wrong-node', 'beside-never-mentioned', 'never-mentioned', 'studied-not-marked', 'duplicate-tag', 'marking-bridges-gap'}

# Every check a finding can come from, so an answer key can't name one that never fires.
CHECKS = ON_SHEET | {'worksheet-not-supplied', 'node-not-marked', 'marked-unlike', 'judged-two-ways', 'studied-twice', 'own-safeguard', 'copied-text', 'no-protection', 'nothing-credited',
                     'leftover', 'deviation-missing', 'empty-deviation', 'risk-wrong', 'not-rated', 'no-owner', 'judgement'}


def printed_as(t, places, picture):
    """The printed tags a worksheet tag can stand for: the same, with a train letter or area number, or alike on a picture."""
    k = t['key']
    if k in places:
        return [k]
    return [p for p in places if p.startswith(k) and len(p) == len(k) + 1 and p[-1].isalpha() or picture and same_shape(k, p) or t['kind'] == 'line' and (k in p or p in k)
            or len(p) >= 4 and len(k) >= 4 and (p.endswith(k) or k.endswith(p))]   # written without its area number


def _match(word, ref):
    """'right', 'part' (the printed number only holds it: the workbook shortened it) or None."""
    a, b = key(word), key(ref)
    if a == b:
        return 'right'
    short, long, raw = (a, b, ref.upper()) if len(a) < len(b) else (b, a, word)
    if len(short) < 6:
        return None
    breaks = {len(key(raw[:i])) for i, c in enumerate(raw) if not c.isalnum()}
    cut = lambda i: i in (0, len(long)) or i in breaks or not (long[i - 1].isdigit() and long[i].isdigit())   # -001 is not the start of -0018
    at = [i for i in range(len(long) - len(short) + 1) if long.startswith(short, i) and cut(i) and cut(i + len(short))]
    if not at:
        return None
    if at[-1] + len(short) == len(long) or len(a) > len(b) and at[0] == 0:
        return 'right'
    return 'part' if len(a) < len(b) else None


def numbers(text, refs, unjudged=None):
    """(right, part, wrong): the drawing numbers a worksheet field gives, against those printed on the drawing. What has
    digits but can't be judged (a vessel's tag, a study's number, a short '002A') is added to `unjudged`."""
    text = NOT_A_NUMBER.sub(' ', DATE.sub(' ', (text or '').upper().translate(QUOTES)))
    pipes = []

    def aside(m):   # a pipe number is taken out whole, before spaces and '1/2"' break it up; after a hyphen it is the tail of a longer code
        if m.string[:m.start()].endswith('-'):
            return m[0]
        pipes.append(m[0])
        return ' '
    text = LINE_RE.sub(aside, text)
    words = [w for w in (w.strip('."\'') for w in re.split(r'[\s,;:()&/]+', text)) if key(w)]
    longest = max((len(key(r)) for r in refs), default=0)
    right, part, wrong, left = [], [], [], pipes
    i, last = 0, None   # the number just before, which a shortened one after it shares its beginning with
    while i < len(words):
        end, size = i + 1, len(key(words[i]))
        while end < len(words) and size + len(key(words[end])) <= longest:   # no longer run can be a printed number
            size, end = size + len(key(words[end])), end + 1
        for j in range(end, i, -1):   # the longest run first: a number is often broken by a space
            run = '-'.join(words[i:j])
            if hit := {_match(run, r) for r in refs if j == i + 1 or len(key(run)) <= len(key(r))} - {None}:
                break
        else:
            run, j = words[i], i + 1
        other = not hit and bool(STUDY.match(run) or is_item(run))
        if not hit and (other or not (_codes(run) or _cited(run))):
            digits = sum(c.isdigit() for c in run)
            # a year or a pressure class after a number is not that number shortened
            if other or not (last and '-' in last and len(key(run)) < len(key(last)) and digits >= 3 and not re.search(r'#|^(19|20)\d\d$', run)):
                if digits >= 3:
                    left.append(run)
                i, last = j, None
                continue
            run = f"{last if last in part else last.rsplit('-', 1)[0]}-{run}"
            hit = {_match(run, r) for r in refs} - {None}
        (right if 'right' in hit else part if hit else wrong).append(run)
        i, last = j, run
    if right:   # beside a right one, other codes are only judged if they look like drawing numbers
        letters = lambda x: re.match('[A-Z]*', key(x))[0]
        kept = [x for x in wrong if x.count('-') >= 2 or letters(x) and letters(x) in {letters(r) for r in right}]
        left += [x for x in wrong if x not in kept]
        wrong = kept
    if unjudged is not None:
        unjudged += left
    return right, part, wrong


def cites(text, refs):
    """Whether a drawing number the worksheet gives is one printed on the drawing."""
    right, part, wrong = numbers(text, refs)
    return bool(right) or bool(part) and not wrong


def elsewhere(missing, wn, refs):
    """The unmarked nodes the judge may set aside: those that cite another drawing, or none. One that cites this drawing stays."""
    return [n for n in missing if not (key(wn[n]['drawing']) and cites(wn[n]['drawing'], refs))]


def run_checks(run, pages, nodes, unclear, items, sheet, refs, gaps, step):
    out, done, skipped = [], [], []
    alone = sheet is None
    sheet = ALONE if alone else sheet
    wn, devs = sheet['nodes'], sheet['deviations']
    picture = any(p['picture'] for p in pages)
    seen = set().union(*(p.get('seen', ()) for p in pages))   # read by either reader of a picture, so not missing
    not_read = [p for p in pages if p.get('unread')]
    skipped += [f"Page {p['no'] + 1}: {p['unread']}, so the text reader did not read it. What is printed only there may be missing from this report." for p in not_read]
    skipped += [f"Page {p['no'] + 1}: {n} small picture{'s' if n > 1 else ''} beside the drawing {'were' if n > 1 else 'was'} not read." for p in pages if (n := p.get('left_out'))]
    places = defaultdict(list)
    for t in items:
        places[t['key']].append(t)
    # what the text reader had where the model read something else: it can withhold a claim, never make one
    differ = [{**d, 'page': p['no']} for p in pages for d in p.get('differ', ())]
    heard = {**{d['key']: () for d in differ}, **places}
    spot = lambda t, label=None: {'page': t['page'], 'bbox': [round(v, 1) for v in t['bbox']], 'label': label or t.get('tag', '')}
    cell = lambda o, sh, text=None: {'sheet': sh, 'cell': o['cell'], 'text': (text or o['text'])[:300]}

    def add(check, group, severity, title, detail, node=None, draw=(), cells=(), nodes=None, of=(), cited=(), depends=None):
        if any(x.get('doubtful') for x in of):
            group, severity, detail = 'cannot verify', 'low', f'{detail} Only one of the two readers read this, so check it on the drawing.'
        if not_read and check in ('node-not-marked', 'drawing-number', 'tag-typo'):   # these claim something is nowhere on the drawing
            group, severity, detail = 'cannot verify', 'low', f'{detail} Part of the drawing was not read, so it may be there.'
        f = {'check': check, 'group': group, 'severity': severity, 'title': title, 'detail': detail, 'node': node, 'by': 'code', 'drawing': list(draw)[:12], 'worksheet': list(cells)[:30],
             'nodes': list(nodes) if nodes is not None else [node] if node else []}
        if cited:   # tags the finding says are not on the drawing
            f['cited'] = [{k: t[k] for k in ('tag', 'key', 'kind')} for t in cited]
        if depends:   # a question the finding waits on, for the second look
            f['depends'] = depends
        where = [str(f['drawing'])] if check in ('marking-unclear', 'marking-bridges-gap') else [cited[0]['key']] if check == 'drawing-number' else []   # one title can fit several places
        f['id'] = hashlib.sha1('|'.join([check, node or '', title, *where]).encode()).hexdigest()[:8]
        if f['id'] not in {o['id'] for o in out}:
            out.append(f)

    # ---- nodes on each side
    done += [] if alone else ['Nodes on the drawing against nodes in the worksheet']
    for u in unclear:
        add('marking-unclear', 'cannot verify', 'medium', f"Marking unclear: {u['why']}", f"This part of the marking could not be tied to one node{' (' + names(u['nodes']) + ')' if u['nodes'] else ''}.",
            u['nodes'][0] if len(u['nodes']) == 1 else None, [spot(u, 'marking')])
    doubtful = {n for u in unclear for n in u['nodes']}
    order = lambda s: (len(s), s)
    unstudied = sorted(set(nodes) - set(wn), key=order)
    if alone:
        skipped.append('Everything that needs a HAZOP worksheet: none was supplied, so nothing was compared or judged.')
    elif len(wn) == 1 and len(unstudied) > 0 and len(nodes) > 1:
        skipped.append(f"{names(unstudied)}: marked on the drawing, but the worksheet supplied covers only {next(iter(wn))}. Reported as not supplied, not as missing.")
        add('worksheet-not-supplied', 'cannot verify', 'low', f'No worksheet was supplied for {names(unstudied)}', f'The workbook covers {next(iter(wn))} only, so the other marked nodes could be checked on their markings alone.')
    else:
        for n in unstudied:
            shape = nodes[n]['shapes'][0]
            add('node-not-in-worksheet', 'missing', 'high', f'{n} is not in the worksheet', f'{n} is marked on the drawing, but the worksheet has no entry for it.', n, [{'page': shape['page'], 'bbox': [round(v, 1) for v in shape['bbox']], 'label': n}], of=[nodes[n]])
    maybe = {n for p in pages for n in p.get('maybe', ())}   # what a label may have said instead (marks.py)
    for n in sorted(set(wn) - set(nodes) - doubtful, key=order):
        if OVERALL.search(wn[n]['name']):
            skipped.append(f"{n} ({wn[n]['name']}) is studied for the plant as a whole, so no marking was expected.")
            continue
        add('node-not-marked', 'missing', 'high', f'{n} is not marked on the drawing', f"The worksheet studies {n}{' (' + wn[n]['name'] + ')' if wn[n]['name'] else ''}, but no marking with that label was found.", n, cells=[{'sheet': wn[n]['sheet'], 'cell': wn[n]['cell'], 'text': wn[n]['name']}], of=[{'doubtful': n in maybe}])

    # ---- drawing number
    long_refs = [(k, n['drawing'], n) for k, n in wn.items() if n['drawing']] + [(u.get('node'), u['text'], u) for u in sheet['loose'] if u['label'] == 'drawing']
    if long_refs and refs:
        unsure = {r for p in pages for r in p.get('unsure_refs', ())}
        certain = [r for r in refs if r not in unsure]
        other = lambda r: next((d['tag'] for d in differ if r in unsure and any(key(r) in key(a) for a in d['ai'])), None)
        shown = [f'{r} (or {o})' if (o := other(r)) else r for r in certain or refs]
        fields, read, unjudged = [], {}, defaultdict(dict)   # a text is read once, however many rows repeat it
        for nid, text, src in long_refs:
            if text not in read:
                left = []
                read[text] = numbers(text, refs, left), left
            where = cited_at(src, 'drawing')
            fields.append((nid, {**where, 'text': text}, read[text][0]))
            for x in read[text][1]:
                unjudged[x][f"{where['sheet']} {where['cell']}"] = None
        skipped += [f'Drawing number: "{x}" ({names(at)}) does not read as a drawing number that can be compared, so it was not checked.' for x, at in unjudged.items()]
        if any(any(found) for *_, found in fields):
            done.append('Drawing number in the worksheet against the drawing')
        else:
            skipped.append('Drawing number: the worksheet gives none that could be compared with the drawing.')
        pools = defaultdict(set)   # node (None: the cover) -> the right numbers its field and its rows give
        for nid, _, (right, _, _) in fields:
            pools[nid].update(right)
        wrong, weighed = {}, set()
        for nid, hit, (_, _, bad) in fields:
            for x in bad:
                w = wrong.setdefault(key(x), {'number': x, 'hits': [], 'sure': False})
                w['hits'].append((nid, hit))
                if (nid, key(x)) not in weighed:
                    weighed.add((nid, key(x)))
                    # beside a right number, another may be a sheet that was not supplied, unless it is a slip for a printed one nobody there cites
                    w['sure'] |= not pools[nid] or any(near_miss(key(x), key(r)) and not any(cites(y, [r]) for y in pools[nid]) for r in refs)
        for k, w in wrong.items():
            ns = {n for n, _ in w['hits']}
            group, severity, more = ('incorrect', 'high', '') if w['sure'] else ('cannot verify', 'low', ' It may be a sheet that was not supplied.')
            add('drawing-number', group, severity, 'The worksheet cites a different drawing', f'It gives "{w["number"]}". The drawing carries {names(shown, 4)}.{more}', next(iter(ns)) if len(ns) == 1 else None,
                cells=list({(c['sheet'], c['cell']): c for _, c in w['hits']}.values()), nodes=[] if None in ns else sorted(ns, key=order),
                of=() if certain else [{'doubtful': True}], cited=[{'tag': w['number'], 'key': k, 'kind': 'drawing'}])
    elif not alone:
        skipped.append('Drawing number: ' + ('the worksheet does not give one.' if not long_refs else 'none could be read on the drawing.'))

    # ---- tags
    done += [] if alone else ['Tags in the worksheet against tags on the drawing']
    used = defaultdict(lambda: defaultdict(list))   # node -> key -> [(tag, field, cell)]
    for d in devs:
        for c in d['causes']:
            texts = [('cause', c['text'], c)] + [('deviation', d['text'], d)]
            for q in c['consequences']:
                texts += [('consequence', q['text'], q)] + [('safeguard', s['text'], s) for s in q['safeguards']] + [('action', a['text'], a) for a in q['actions']]
            for field, text, o in texts:
                for t in parse_tags(text):
                    used[d['node']][t['key']].append((t, field, {'sheet': d['sheet'], 'cell': o['cell'], 'text': text[:300]}))
    for nid, n in wn.items():   # the equipment a node is said to hold must be on the drawing too
        for t in parse_tags(n['name'] + ' ' + n['scope']):
            used[nid][t['key']].append((t, 'equipment list', {**cited_at(n, 'scope'), 'text': (n['name'] + ' ' + n['scope'])[:300]}))
    unread, absent = {}, {}
    # line numbers without a size in front, as written in full: a shortened one reads like a tag
    written = [x['tag'].split('-') for tags in used.values() for hits in tags.values() for x, _, _ in hits if x['kind'] == 'line' and x['tag'][0].isalpha()]
    for nid, tags in used.items():
        for k, hits in tags.items():
            t = hits[0][0]
            if t['kind'] == 'tag' and any(w[:len(parts := t['tag'].split('-'))] == parts for w in written):
                t = {**t, 'kind': 'line'}
            if printed_as(t, heard, picture) or k in seen or all(f == 'action' for _, f, _ in hits) or any(k in key(p) for p in refs):
                continue
            cells = list({(c['sheet'], c['cell']): c for _, _, c in hits}.values())
            close = [p for p in places if near_miss(k, p)]
            guard = any(f == 'safeguard' for _, f, _ in hits)
            if close:
                c = min(close, key=lambda c: all(p.get('doubtful') for p in places[c]))   # one both readers read, if there is one
                o = min(places[c], key=lambda p: (p.get('doubtful', False), p['node'] != nid, not p['node']))   # a title strip prints it too
                add('tag-typo', 'incorrect', 'medium', f"{t['tag']} looks like a mistake for {o['tag']}", f"The drawing has no {t['tag']}, but it does have {o['tag']}.", nid, [spot(o)], cells, of=[o], cited=[t])
            elif picture:
                u = unread.setdefault(t['tag'], {'t': t, 'nodes': [], 'cells': []})
                u['nodes'].append(nid)
                u['cells'] += cells
            else:
                a = absent.setdefault(k, {'t': t, 'tag': t['tag'], 'guard': False, 'nodes': [], 'cells': []})
                a['guard'] |= guard
                a['nodes'].append(nid)
                a['cells'] += cells
    for a in absent.values():
        add('tag-not-found', 'incorrect', 'high' if a['guard'] else 'medium', f"{a['tag']} is not on the drawing", f"The worksheet {'lists it as a safeguard' if a['guard'] else 'refers to it'}{' in ' + names(a['nodes']) if len(a['nodes']) > 1 else ''}, but the drawing does not show it.", a['nodes'][0] if len(a['nodes']) == 1 else None, cells=a['cells'], nodes=a['nodes'], cited=[a['t']])

    missing = {f['node'] for f in out if f['check'] == 'node-not-marked'}
    other = set(elsewhere(missing, wn, refs))
    # listed apart: tags of nodes that can be set aside (0), so they go with them; of other unmarked nodes (1), which stay
    group = lambda u: 0 if set(u['nodes']) <= other else 1 if set(u['nodes']) <= missing else 2
    for g in (0, 1, 2):
        lump = {tag: u for tag, u in unread.items() if group(u) == g}
        if lump:
            theirs = sorted({n for u in lump.values() for n in u['nodes']}, key=order)
            add('tag-not-found', 'cannot verify', 'low', f"{len(lump)} tag{'s' if len(lump) > 1 else ''} {'studied only in ' + names(theirs) if g < 2 else 'in the worksheet'} could not be found on the drawing", f"{names(sorted(lump), 20)}. The drawing is a picture, so they may be there and not have been read.", cells=[c for u in lump.values() for c in u['cells'][:2]], nodes=theirs, cited=[u['t'] for u in lump.values()])
    done += [] if alone else ['Equipment the worksheet puts in a node against the marking']
    for nid, n in wn.items():
        if nid not in nodes:
            continue
        for t in n['tags']:
            sure = any(p['how'] == 'on the marking' for p in places.get(t['key'], ()))   # a name is often printed just outside the outline of its equipment
            where = {p['node'] for p in places.get(t['key'], ()) if p['how'] in ('on the marking', 'beside the marking')}
            if where and nid not in where and not any(nid in p['on'] for p in places[t['key']]) and t['key'] in {x['key'] for x in parse_tags(n['name'] + ' ' + n['scope'])}:
                o = min((p for p in places[t['key']] if p['node'] in where and p['how'] in ('on the marking', 'beside the marking')), key=lambda p: (p.get('doubtful', False), p['how'] != 'on the marking'))
                edge = any(nid in p.get('near', ()) for p in places[t['key']])
                add('wrong-node', 'cannot verify' if edge else 'incorrect', 'low' if edge else 'high' if sure else 'medium', f"{t['tag']} is {'at the edge of' if edge else 'marked in'} {names(sorted(where))}, not {nid}", f"The worksheet names it as part of {nid}." + (f' The {nid} marking comes close, so the boundary may run through it.' if edge else ''), nid, [spot(o)], [{**cited_at(n, 'scope'), 'text': (n['name'] + ' ' + n['scope'])[:300]}], of=[o, nodes[nid], *(nodes[w] for w in where if w in nodes)])
        said = set(used[nid]) | {t['key'] for t in n['tags']}
        # a doubtful item is studied if the other reading of that place is a tag the worksheet uses
        otherwise = lambda t: t.get('doubtful') and any(x['page'] == t['page'] and x['key'] in said and _over(x['bbox'], t['bbox']) for x in differ + [i for i in items if i.get('doubtful')])
        silent = [t for t in items if t['kind'] == 'tag' and not (picture and len(t['prefix']) < 2) and t['node'] == nid and t.get('alone') and not otherwise(t)
                  and t['key'] not in said and not any(s.endswith(t['key']) or t['key'].endswith(s) for s in said if len(s) >= 4)
                  and not any(s[1:] and s[-len(t['number']):] == t['number'] and s[0] == t['key'][0] and t.get('bubble') for s in said)]
        if silent and not picture:
            near = [t for t in silent if t['how'] != 'on the marking']
            if near:
                add('beside-never-mentioned', 'cannot verify', 'low', f"{nid}: {len({t['key'] for t in near})} unmarked item{'s' if len({t['key'] for t in near}) > 1 else ''} beside this node {'are' if len({t['key'] for t in near}) > 1 else 'is'} not studied", f"{names(sorted({t['tag'] for t in near}), 15)} sit nearest the {nid} marking, but they are not marked and no row refers to them.", nid, [spot(t) for t in near])
        silent = [t for t in silent if t['how'] == 'on the marking']
        certain = {t['key'] for t in silent if not t.get('doubtful')}
        for some, how in (([t for t in silent if t['key'] in certain], ''), ([t for t in silent if t['key'] not in certain], ' read by one reader only')):
            if some:
                many = len({t['key'] for t in some}) > 1
                add('never-mentioned', 'missing', 'medium', f"{nid}: {len({t['key'] for t in some})} marked item{'s' if many else ''}{how} {'are' if many else 'is'} never mentioned in the worksheet",
                    f"{names(sorted({t['tag'] for t in some}), 15)} lie on the {nid} marking, but no row refers to them.", nid, [spot(t) for t in some], of=[nodes[nid], *(some if how else ())])

        spoken = {k for d in devs if d['node'] == nid for c in d['causes'] for k in (t['key'] for t in parse_tags(c['text']) if t['kind'] != 'line')}
        outside = {}
        for k in sorted(spoken - {t['key'] for t in n['tags']}):   # the node's own vessel is often left unpainted; the paint follows its pipes
            ps = [p for p in places.get(k, ()) if p['node'] == nid]
            if ps and not any(nid in p['on'] or nid in p['on'] for p in places[k]) and all(p['gap'] > 1.6 for p in ps):
                outside[k] = ps[0]
        if outside and not picture:
            add('studied-not-marked', 'cannot verify', 'low', f"{nid}: {len(outside)} item{'s' if len(outside) > 1 else ''} studied but outside the marking", f"{names(sorted(p['tag'] for p in outside.values()), 15)}: the worksheet studies failures of these, but the {nid} marking does not reach them.", nid, [spot(p) for p in outside.values()])

    # ---- like nodes marked unlike each other
    kinds = {n: {t['prefix'] for t in items if t['node'] == n and t['kind'] == 'tag'} for n in nodes}
    like = lambda a, b: len(kinds[a]) >= 6 and len(kinds[a] & kinds[b]) / len(kinds[a] | kinds[b]) >= .75
    seen = set()
    for n in sorted(nodes, key=order):
        group = [m for m in sorted(nodes, key=order) if like(n, m)]
        if len(group) < 3 or picture or seen & set(group):
            continue
        seen |= set(group)
        done.append(f'Like nodes against each other ({names(group)})')
        on = {m: defaultdict(set) for m in group}
        for t in items:
            if t['kind'] == 'tag' and t['node'] in on and t.get('bubble') and t['gap'] <= .7:   # the marking reaches the bubble itself
                on[t['node']][t['prefix']].add(t['key'])
        odd = defaultdict(list)
        for pre in {p for m in group for p in on[m]}:
            counts = sorted(len(on[m][pre]) for m in group)
            usual = counts[len(counts) // 2]
            for m in group:
                if len(on[m][pre]) < usual:
                    left = sorted({t['tag'] for t in items if t['kind'] == 'tag' and t['node'] == m and t['prefix'] == pre and t['key'] not in on[m][pre] and t.get('bubble') and t['gap'] > 1.6})
                    if left:
                        odd[m].append(names(left))
        if odd:
            add('marked-unlike', 'incorrect', 'low', f"Like units are not marked alike ({names(sorted(odd, key=order))})", ' '.join(f"{m} leaves out {', '.join(sorted(v))}." for m, v in sorted(odd.items())) + ' The same items are marked on the other units.')

    # ---- the same printed tag in two nodes
    if not picture:
        done.append('Tags printed twice on the drawing')
        for k, ps in places.items():
            whole = [p for p in ps if p.get('alone') and not p.get('bubble') and p['kind'] == 'tag']
            on = {p['node'] for p in whole if p['how'] == 'on the marking'}
            if len(whole) == 2 and len(on) == 2:
                add('duplicate-tag', 'incorrect', 'medium', f"{whole[0]['tag']} is used for two items", f"It is printed in {names(sorted(on))}. Each item needs its own tag.", draw=[spot(p) for p in whole])

    # ---- paint against drawn lines
    if gaps is None:
        skipped.append('Markings against the drawn lines: the drawing is a picture, so its lines cannot be followed.')
    else:
        done.append('Markings against the drawn lines')
        for g in gaps:
            if g['touches']:
                add('marking-bridges-gap', 'incorrect', 'medium', f"The {g['node']} marking meets {names(g['touches'])} where no line is drawn", 'The marking runs past the end of the drawn line and joins the other node\'s marking, so two separate lines look connected.', g['node'], [spot(g, g['node'])])

    # ---- inside the worksheet
    done += [] if alone else ['Text copied between causes', 'Failed items used as their own safeguard', 'Safeguards judged two ways', 'Deviations studied twice', 'Consequences with no protection and no action', 'Risk ratings and owners', 'Leftover text', 'Required deviations']
    by_node = defaultdict(list)
    for d in devs:
        by_node[d['node']].append(d)
    all_acts = all_owned = 0
    rates = {}
    for nid, ds in by_node.items():
        copies, own, bare, weak, total, rated, acts, owned, left, empty = [], [], [], [], 0, 0, 0, 0, [], []
        judged = defaultdict(lambda: defaultdict(list))
        for d in ds:
            real = [c for c in d['causes'] if not NOT_CREDIBLE.search(c['text'])]
            for i, c in enumerate(real):
                mine = {t['key'] for t in parse_tags(c['text'])}
                text = lambda x: tuple((norm(q['text']), tuple(norm(s['text']) for s in q['safeguards'])) for q in x['consequences'])
                for e in real[:i]:
                    if text(c) and text(c) == text(e) and any(q['text'] or q['safeguards'] for q in c['consequences']):
                        shared = {t['key']: t['tag'] for q in c['consequences'] for s in [q['text'], *(s['text'] for s in q['safeguards'])] for t in parse_tags(s)}
                        theirs = {t['key'] for t in parse_tags(e['text'])}
                        wrong = [v for k, v in shared.items() if k in theirs - mine]
                        if wrong and mine != theirs:
                            copies.append((c, e, wrong, d))
                        break
                if FAILS.search(c['text']):
                    loop = defaultdict(list)   # (first letter, number) -> the instruments the cause says have failed
                    for t in parse_tags(c['text']):
                        if t['kind'] == 'tag' and len(t['prefix']) >= 2:
                            loop[t['prefix'][:1], t['number']].append(t)
                    for q in c['consequences']:
                        for s in q['safeguards']:
                            st = [t for t in parse_tags(s['text'].split(' — ')[0]) or parse_tags(s['text'])]
                            same = st and all(t['kind'] == 'tag' and (t['key'] in mine or len(t['prefix']) >= 2 and (t['prefix'][:1], t['number']) in loop) for t in st)
                            if same and verdict(s['text']) in (None, 'credited'):
                                own.append((c, s, st, loop, mine, d))
                for q in c['consequences']:
                    total += 1
                    rated += bool(q['severity'] and q['likelihood'] or q['risk'])
                    acts += len(q['actions'])
                    owned += sum(bool(a['owner']) for a in q['actions'])
                    if not HARMLESS.search(q['text']) and nothing(q['actions']):
                        if nothing(q['safeguards']):
                            bare.append((q, d))
                        elif all(verdict(s['text']) == 'not credited' for s in q['safeguards']):
                            weak.append((q, d))
                    for s in q['safeguards']:
                        if (v := verdict(s['text']) or ('credited' if any(verdict(x['text']) for y in ds for z in y['causes'] for w in z['consequences'] for x in w['safeguards']) else None)):
                            what = norm(re.split(r'\s[—–-]\s|\(', s['text'])[0])
                            st = {t['key'] for t in parse_tags(s['text'])}
                            if not st & mine:
                                judged[(what, tuple(sorted(mine & {t['key'] for t in parse_tags(c['text'])})) or norm(c['text'])[:40])][v].append({'sheet': d['sheet'], 'cell': s['cell'], 'text': s['text'][:300]})
            if not d['causes']:
                empty.append(d)
            for o, t in [(d, d['text'])] + [(c, c['text']) for c in d['causes']] + [(q, q['text']) for c in d['causes'] for q in c['consequences']] + [(x, x['text']) for c in d['causes'] for q in c['consequences'] for x in q['safeguards'] + q['actions']]:
                if (m := LEFTOVER.search(t)):
                    left.append((m.group().strip(), {'sheet': d['sheet'], 'cell': o['cell'], 'text': t[:300]}))
        if copies:
            add('copied-text', 'incorrect', 'high', f"{nid}: {len(copies)} cause{'s carry' if len(copies) > 1 else ' carries'} another cause's consequence and safeguards",
                f"The text is identical to an earlier cause's and names items the cause itself does not involve, for example {names(copies[0][2])} in {copies[0][0]['cell']}.", nid, cells=[cell(c, d['sheet']) for c, _, _, d in copies])
        for c, s, st, loop, mine, d in own:
            itself = [t for t in st if t['key'] in mine]   # the very item that failed, whatever else the cell names
            guards = [t for t in st if t['key'] not in mine]
            tag, who = (itself or guards)[0]['tag'], 'One of the causes in this cell' if len(c['items']) > 1 else 'The cause'
            sure, cells = 'medium' if len(c['items']) > 1 else 'high', [cell(c, d['sheet']), cell(s, d['sheet'])]
            if itself:
                add('own-safeguard', 'incorrect', sure, f"{tag} cannot protect against its own failure ({s['cell']})", f'{who} is this item failing, and the worksheet still counts it as a safeguard.', nid, [spot(places[key(tag)][0])] if key(tag) in places else (), cells)
                continue
            # sharing a loop number proves nothing, and what the letters mean differs between drawings: the second look decides (judge.py)
            failed = list({f['tag']: f for t in guards for f in loop[t['prefix'][:1], t['number']]}.values())
            claim = f"{who} is {names(f['tag'] for f in failed)} failing, and the worksheet counts {names(t['tag'] for t in guards)}, of the same loop number, as a safeguard."
            add('own-safeguard', 'cannot verify', 'low', f"{tag} is counted against a failure in its own loop ({s['cell']})", f'{claim} Whether it depends on what failed is to be seen on the drawing.', nid,
                [spot(places[t['key']][0]) for t in (*failed, *guards) if t['key'] in places], cells, depends={'failed': failed, 'guards': guards, 'claim': claim, 'severity': sure})
        clash = {k: v for k, v in judged.items() if len(v) > 1}
        if clash:
            add('judged-two-ways', 'incorrect', 'medium', f"{nid}: {len({k[0] for k in clash})} safeguard{'s are' if len({k[0] for k in clash}) > 1 else ' is'} judged differently for the same cause",
                f"For example \"{next(iter(clash))[0]}\" is " + ' in one row and '.join(f'"{v}"' for v in next(iter(clash.values()))) + ' in another.', nid, cells=[x for v in clash.values() for y in v.values() for x in y[:2]])
        twins = []
        for i, a in enumerate(ds):
            for b in ds[i + 1:]:
                if a['params'] and a['guides'] and (a['params'], a['guides']) == (b['params'], b['guides']) and b not in [t[1] for t in twins]:
                    ca, cb = ' '.join(c['text'] for c in a['causes']), ' '.join(c['text'] for c in b['causes'])
                    if _alike(a['text'], b['text'], True) >= .5 or _alike(ca, cb, False) >= .35:
                        twins.append((a, b))
                        break
        if twins:
            add('studied-twice', 'incorrect', 'medium', f"{nid}: {len(twins)} deviation{'s are' if len(twins) > 1 else ' is'} studied twice", f"For example \"{twins[0][0]['text'][:70]}\" and \"{twins[0][1]['text'][:70]}\". Two versions can give different answers.", nid, cells=[cell(x, x['sheet']) for t in twins for x in t])
        if bare:
            add('no-protection', 'missing', 'high' if len(bare) < total / 2 else 'medium', f"{nid}: {len(bare)} consequence{'s have' if len(bare) > 1 else ' has'} no safeguard and no action", 'Nothing is recorded against these consequences.', nid, cells=[cell(q, d['sheet']) for q, d in bare])
        if weak:
            add('nothing-credited', 'missing', 'medium', f"{nid}: {len(weak)} consequence{'s rely' if len(weak) > 1 else ' relies'} only on safeguards the worksheet itself rejects", 'Every safeguard listed is marked as not credited, and there is no action.', nid, cells=[cell(q, d['sheet']) for q, d in weak])
        rates[nid] = (rated, total)
        all_acts, all_owned = all_acts + acts, all_owned + owned
        if left:
            add('leftover', 'incorrect', 'low', f"{nid}: leftover or internal text in {len(left)} cell{'s' if len(left) > 1 else ''}", f"{names([x[0] for x in left])}.", nid, cells=[x[1] for x in left])
        if empty:
            add('empty-deviation', 'missing', 'medium', f"{nid}: {len(empty)} deviation{'s' if len(empty) > 1 else ''} listed but not worked through", 'They have no cause, consequence or reason for leaving them out.', nid, cells=[cell(d, d['sheet']) for d in empty])

        # The node's own name and equipment list say what it holds. Its intent also names what it only feeds or drains.
        about = (wn[nid]['name'] + ' ' + wn[nid]['scope'] if wn[nid]['name'] else wn[nid]['intent']).lower()
        if OVERALL.search(about):
            continue
        prefixes = {t['prefix'] for t in parse_tags(wn[nid]['name'] + ' ' + wn[nid]['scope']) if t['kind'] == 'tag'}
        need = {'flow'}
        for part in re.split(r',|&|/|;|\band\b|\bwith\b', about):   # 'Pit pumps to slop tank' holds pumps: the last item named before 'to'
            hits = [(m.end(), params) for rx, _, params in HOLDS for m in re.finditer(rx, re.split(r'\b(?:to|from|into)\b', part)[0])]
            need |= set(max(hits)[1]) if hits else set()
        for _, letters, params in HOLDS:
            if len(need) == 1 and prefixes & letters:
                need |= set(params)
        have = {(p, g) for d in ds for p in d['params'] for g in d['guides']}
        miss = defaultdict(list)
        for p in sorted(need):
            for g in REQUIRED_GUIDEWORDS.get(p, ()):
                opts = g if isinstance(g, tuple) else (g,)
                if not any((p, o) in have for o in opts):
                    miss[p].append('/'.join(opts))
        if miss:
            n = sum(map(len, miss.values()))
            add('deviation-missing', 'missing', 'medium', f"{nid}: {n} required deviation{'s are' if n > 1 else ' is'} missing", '; '.join(f"{p}: {', '.join(g)}" for p, g in miss.items()) + '. Each needs a row, even if only to say it is not credible.', nid, cells=[{'sheet': wn[nid]['sheet'], 'cell': wn[nid]['cell'], 'text': wn[nid]['name']}])
    scored = [(q, d) for d in devs for c in d['causes'] for q in c['consequences'] if q['severity'] and q['likelihood'] and q['risk']]
    number = lambda t: float(t) if re.fullmatch(r'\d+(\.\d+)?', t) else None
    product = lambda q: None not in (n := [number(q[k]) for k in ('severity', 'likelihood', 'risk')]) and n[0] * n[1] == n[2]
    if len(scored) >= 5 and sum(product(q) for q, _ in scored) >= .8 * len(scored):   # this worksheet multiplies
        off = [(q, d) for q, d in scored if not product(q)]
    else:   # any other matrix: one pair of ratings has one answer
        usual = defaultdict(list)
        for q, _ in scored:
            usual[q['severity'], q['likelihood']].append(q['risk'].lower())
        off = [(q, d) for q, d in scored if (u := usual[q['severity'], q['likelihood']]).count(q['risk'].lower()) * 3 <= len(u)]
    if off:
        q = off[0][0]
        add('risk-wrong', 'incorrect', 'medium', f"Risk does not follow from severity and likelihood in {len(off)} row{'s' if len(off) > 1 else ''}", f"For example {q['risk_cell']} gives {q['risk']} for severity {q['severity']} and likelihood {q['likelihood']}, unlike the rest of the worksheet.",
            off[0][1]['node'] if len({d['node'] for _, d in off}) == 1 else None, cells=[{'sheet': d['sheet'], 'cell': q['risk_cell'], 'text': f"S {q['severity']}, L {q['likelihood']}, risk {q['risk']}"} for q, d in off],
            nodes=list(dict.fromkeys(d['node'] for _, d in off)))
    if count := sum(v[1] for v in rates.values()):
        done_n = sum(v[0] for v in rates.values())
        has = {k for c in sheet['columns'].values() for k in c}
        if not has & {'severity', 'likelihood', 'risk'}:
            add('not-rated', 'cannot verify', 'low', 'The worksheet has no column for severity, likelihood or risk', 'If risk was rated somewhere else, that record was not supplied.')
        elif done_n < count:
            blank = [n for n, v in rates.items() if v[0] < v[1]]
            add('not-rated', 'missing', 'medium' if done_n < count * .9 else 'low', f'Risk is rated for {done_n} of {count} consequences', f'Severity and likelihood are blank for the rest ({names(blank)}).', blank[0] if len(blank) == 1 else None, nodes=blank)
    if all_acts and all_owned < all_acts:
        add('no-owner', 'missing', 'low', f"{all_acts - all_owned} of {all_acts} actions have no owner", 'Nobody is named to carry them out.' if any('owner' in c for c in sheet['columns'].values()) else 'The worksheet has no column for one.')
    step['result'] = f'{len(out)} findings from {len(done)} checks'
    return out, done, skipped
