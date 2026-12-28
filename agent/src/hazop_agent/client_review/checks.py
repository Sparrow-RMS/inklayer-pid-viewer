"""Step 5: checks that need no judgement. Each finding names its evidence on the drawing and in the worksheet."""
import hashlib
import re
from collections import defaultdict

from ..pipeline.step3.rules import REQUIRED_GUIDEWORDS
from .core import key, near_miss, parse_tags, same_shape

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
FAILS = re.compile(r'\b(fail|fault|malfunction|error|stuck|reads?\s+(low|high|false|wrong)|defect|not\s+work)', re.I)


def norm(t):
    return re.sub(r'\W+', ' ', t.lower()).strip()


def nothing(items):
    return not [s for s in items if not NOTHING.fullmatch(s['text'])]


def verdict(t):
    return next((n for n, rx in VERDICT if re.search(rx, t, re.I)), None)


def _overlap(a, b):
    a, b = set(norm(a).split()), set(norm(b).split())
    return len(a & b) / max(1, len(a | b))


def names(xs, limit=8):
    xs = list(dict.fromkeys(xs))
    more = f' and {len(xs) - limit} more' if len(xs) > limit else ''
    xs = xs[:limit]
    return (xs[0] if len(xs) == 1 else ', '.join(xs) if more else ', '.join(xs[:-1]) + ' and ' + xs[-1]) + more if xs else ''


ALONE = {'nodes': {}, 'deviations': [], 'loose': [], 'columns': {}}   # no worksheet: only what the drawing can show by itself is checked


def run_checks(run, pages, nodes, unclear, items, sheet, refs, gaps, step):
    out, done, skipped = [], [], []
    alone = sheet is None
    sheet = ALONE if alone else sheet
    wn, devs = sheet['nodes'], sheet['deviations']
    picture = any(p['picture'] for p in pages)
    places = defaultdict(list)
    for t in items:
        places[t['key']].append(t)
    spot = lambda t, label=None: {'page': t['page'], 'bbox': [round(v, 1) for v in t['bbox']], 'label': label or t.get('tag', '')}
    cell = lambda o, sh, text=None: {'sheet': sh, 'cell': o['cell'], 'text': (text or o['text'])[:300]}

    def add(check, group, severity, title, detail, node=None, draw=(), cells=()):
        f = {'check': check, 'group': group, 'severity': severity, 'title': title, 'detail': detail, 'node': node, 'by': 'code', 'drawing': list(draw)[:12], 'worksheet': list(cells)[:30]}
        f['id'] = hashlib.sha1('|'.join([check, node or '', title]).encode()).hexdigest()[:8]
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
            add('node-not-in-worksheet', 'missing', 'high', f'{n} is not in the worksheet', f'{n} is marked on the drawing, but the worksheet has no entry for it.', n, [{'page': shape['page'], 'bbox': [round(v, 1) for v in shape['bbox']], 'label': n}])
    for n in sorted(set(wn) - set(nodes) - doubtful, key=order):
        if OVERALL.search(wn[n]['name']):
            skipped.append(f"{n} ({wn[n]['name']}) is studied for the plant as a whole, so no marking was expected.")
            continue
        add('node-not-marked', 'missing', 'high', f'{n} is not marked on the drawing', f"The worksheet studies {n}{' (' + wn[n]['name'] + ')' if wn[n]['name'] else ''}, but no marking with that label was found.", n, cells=[{'sheet': wn[n]['sheet'], 'cell': wn[n]['cell'], 'text': wn[n]['name']}])

    # ---- drawing number
    long_refs = [(k, n['drawing'], n) for k, n in wn.items() if n['drawing']] + [(None, u['text'], u) for u in sheet['loose'] if u['label'] == 'drawing']
    if long_refs and refs:
        done.append('Drawing number in the worksheet against the drawing')
        wrong = {}
        for nid, text, src in long_refs:
            if not any(key(r) in key(text) or key(text) in key(r) for r in refs):
                wrong.setdefault(text, []).append((nid, {'sheet': src['sheet'], 'cell': (src.get('cells') or {}).get('drawing', src['cell']), 'text': text}))
        for text, hits in wrong.items():
            add('drawing-number', 'incorrect', 'high', 'The worksheet cites a different drawing', f'It gives "{text}". The drawing carries {names(refs, 4)}.', hits[0][0] if len(hits) == 1 else None, cells=[c for _, c in hits])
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
            used[nid][t['key']].append((t, 'equipment list', {'sheet': n['sheet'], 'cell': n['cells'].get('scope', n['cell']), 'text': (n['name'] + ' ' + n['scope'])[:300]}))
    unread, absent = {}, {}
    for nid, tags in used.items():
        for k, hits in tags.items():
            t = hits[0][0]
            if k in places or any(p.startswith(k) and len(p) == len(k) + 1 and p[-1].isalpha() for p in places) or picture and any(same_shape(k, p) for p in places) or t['kind'] == 'line' and any(k in p or p in k for p in places) or all(f == 'action' for _, f, _ in hits):
                continue
            if any(k in key(p) for p in refs) or any(p.endswith(k) or k.endswith(p) for p in places if len(p) >= 4 and len(k) >= 4):
                continue   # written without its area number
            cells = list({(c['sheet'], c['cell']): c for _, _, c in hits}.values())
            close = [p for p in places if near_miss(k, p)]
            guard = any(f == 'safeguard' for _, f, _ in hits)
            if close:
                o = places[close[0]][0]
                add('tag-typo', 'incorrect', 'medium', f"{t['tag']} looks like a mistake for {o['tag']}", f"The drawing has no {t['tag']}, but it does have {o['tag']}.", nid, [spot(o)], cells)
            elif picture:
                unread.setdefault(t['tag'], []).extend(cells)
            else:
                a = absent.setdefault(k, {'tag': t['tag'], 'guard': False, 'nodes': [], 'cells': []})
                a['guard'] |= guard
                a['nodes'].append(nid)
                a['cells'] += cells
    for a in absent.values():
        add('tag-not-found', 'incorrect', 'high' if a['guard'] else 'medium', f"{a['tag']} is not on the drawing", f"The worksheet {'lists it as a safeguard' if a['guard'] else 'refers to it'}{' in ' + names(a['nodes']) if len(a['nodes']) > 1 else ''}, but the drawing does not show it.", a['nodes'][0] if len(a['nodes']) == 1 else None, cells=a['cells'])

    if unread:
        add('tag-not-found', 'cannot verify', 'low', f"{len(unread)} tag{'s' if len(unread) > 1 else ''} in the worksheet could not be found on the drawing", f"{names(sorted(unread), 20)}. The drawing is a picture, so they may be there and not have been read.", cells=[c for v in unread.values() for c in v[:2]])
    done += [] if alone else ['Equipment the worksheet puts in a node against the marking']
    for nid, n in wn.items():
        if nid not in nodes:
            continue
        for t in n['tags']:
            sure = any(p['how'] == 'on the marking' for p in places.get(t['key'], ()))   # a name is often printed just outside the outline of its equipment
            where = {p['node'] for p in places.get(t['key'], ()) if p['how'] in ('on the marking', 'beside the marking')}
            if where and nid not in where and not any(nid in p['on'] for p in places[t['key']]) and t['key'] in {x['key'] for x in parse_tags(n['name'] + ' ' + n['scope'])}:
                o = places[t['key']][0]
                edge = any(nid in p.get('near', ()) for p in places[t['key']])
                add('wrong-node', 'cannot verify' if edge else 'incorrect', 'low' if edge else 'high' if sure else 'medium', f"{t['tag']} is {'at the edge of' if edge else 'marked in'} {names(sorted(where))}, not {nid}", f"The worksheet names it as part of {nid}." + (f' The {nid} marking comes close, so the boundary may run through it.' if edge else ''), nid, [spot(o)], [{'sheet': n['sheet'], 'cell': n['cells'].get('scope', n['cell']), 'text': (n['name'] + ' ' + n['scope'])[:300]}])
        said = set(used[nid]) | {t['key'] for t in n['tags']}
        silent = [t for t in items if t['kind'] == 'tag' and not (picture and len(t['prefix']) < 2) and t['node'] == nid and t.get('alone')
                  and t['key'] not in said and not any(s.endswith(t['key']) or t['key'].endswith(s) for s in said if len(s) >= 4)
                  and not any(s[1:] and s[-len(t['number']):] == t['number'] and s[0] == t['key'][0] and t.get('bubble') for s in said)]
        if silent and not picture:
            near = [t for t in silent if t['how'] != 'on the marking']
            if near:
                add('beside-never-mentioned', 'cannot verify', 'low', f"{nid}: {len({t['key'] for t in near})} unmarked item{'s' if len({t['key'] for t in near}) > 1 else ''} beside this node {'are' if len({t['key'] for t in near}) > 1 else 'is'} not studied", f"{names(sorted({t['tag'] for t in near}), 15)} sit nearest the {nid} marking, but they are not marked and no row refers to them.", nid, [spot(t) for t in near])
        silent = [t for t in silent if t['how'] == 'on the marking']
        if silent:
            add('never-mentioned', 'missing', 'medium', f"{nid}: {len({t['key'] for t in silent})} marked item{'s are' if len({t['key'] for t in silent}) > 1 else ' is'} never mentioned in the worksheet",
                f"{names(sorted({t['tag'] for t in silent}), 15)} lie on the {nid} marking, but no row refers to them.", nid, [spot(t) for t in silent])

        spoken = {k for d in devs if d['node'] == nid for c in d['causes'] for k in (t['key'] for t in parse_tags(c['text']) if t['kind'] != 'line')}
        outside = {}
        for k in spoken - {t['key'] for t in n['tags']}:   # the node's own vessel is often left unpainted; the paint follows its pipes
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
                    for q in c['consequences']:
                        for s in q['safeguards']:
                            st = [t for t in parse_tags(s['text'].split(' — ')[0]) or parse_tags(s['text'])]
                            loop = {(t['prefix'][:1], t['number']) for t in parse_tags(c['text']) if t['kind'] == 'tag' and len(t['prefix']) >= 2 and not t['prefix'].endswith('V')}
                            same = st and all(t['kind'] == 'tag' and (t['key'] in mine or len(t['prefix']) >= 2 and (t['prefix'][:1], t['number']) in loop) for t in st)
                            if same and verdict(s['text']) in (None, 'credited'):
                                own.append((c, s, st[0]['tag'], d))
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
        for c, s, tag, d in own:
            add('own-safeguard', 'incorrect', 'medium' if len(c['items']) > 1 else 'high', f"{tag} cannot protect against its own failure ({s['cell']})", ('One of the causes in this cell' if len(c['items']) > 1 else 'The cause') + ' is this item, or its own loop, failing, and the worksheet still counts it as a safeguard.', nid, [spot(places[key(tag)][0])] if key(tag) in places else (), [cell(c, d['sheet']), cell(s, d['sheet'])])
        clash = {k: v for k, v in judged.items() if len(v) > 1}
        if clash:
            add('judged-two-ways', 'incorrect', 'medium', f"{nid}: {len({k[0] for k in clash})} safeguard{'s are' if len({k[0] for k in clash}) > 1 else ' is'} judged differently for the same cause",
                f"For example \"{next(iter(clash))[0]}\" is " + ' in one row and '.join(f'"{v}"' for v in next(iter(clash.values()))) + ' in another.', nid, cells=[x for v in clash.values() for y in v.values() for x in y[:2]])
        twins = []
        for i, a in enumerate(ds):
            for b in ds[i + 1:]:
                if a['params'] and a['guides'] and (a['params'], a['guides']) == (b['params'], b['guides']) and b not in [t[1] for t in twins]:
                    ca, cb = ' '.join(c['text'] for c in a['causes']), ' '.join(c['text'] for c in b['causes'])
                    if _overlap(a['text'], b['text']) >= .5 or _overlap(ca, cb) >= .35:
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
    if count := sum(v[1] for v in rates.values()):
        done_n = sum(v[0] for v in rates.values())
        has = {k for c in sheet['columns'].values() for k in c}
        if not has & {'severity', 'likelihood', 'risk'}:
            add('not-rated', 'cannot verify', 'low', 'The worksheet has no column for severity, likelihood or risk', 'If risk was rated somewhere else, that record was not supplied.')
        elif done_n < count:
            blank = [n for n, v in rates.items() if v[0] < v[1]]
            add('not-rated', 'missing', 'medium' if done_n < count * .9 else 'low', f'Risk is rated for {done_n} of {count} consequences', f'Severity and likelihood are blank for the rest ({names(blank)}).', blank[0] if len(blank) == 1 else None)
    if all_acts and all_owned < all_acts:
        add('no-owner', 'missing', 'low', f"{all_acts - all_owned} of {all_acts} actions have no owner", 'Nobody is named to carry them out.' if any('owner' in c for c in sheet['columns'].values()) else 'The worksheet has no column for one.')
    step['result'] = f'{len(out)} findings from {len(done)} checks'
    return out, done, skipped
