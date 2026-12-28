"""Pipe tracing from drawn geometry (pipeline/network.py), on small synthetic sheets."""
import pymupdf
import pytest

from hazop_agent.pipeline.network import build_network, lane_tolerance, node_routes, trace_page

W = H = 1000.0


def h(y, x0, x1, **kw):
    return {'o': 'H', 'c': y, 'lo': x0, 'hi': x1, 'w': 0.48, 'red': False, 'symbol': False, 'path': kw.pop('path', None), **kw}


def v(x, y0, y1, **kw):
    return {'o': 'V', 'c': x, 'lo': y0, 'hi': y1, 'w': 0.48, 'red': False, 'symbol': False, 'path': kw.pop('path', None), **kw}


def ent(eid, category, x0, y0, x1, y1, tag=None):
    box = {'x': x0 / W, 'y': y0 / H, 'width': (x1 - x0) / W, 'height': (y1 - y0) / H}
    return {'id': eid, 'category': category, 'tag': tag or eid, 'type': category, 'bbox': box, 'symbolBbox': box, 'attributes': []}


def trace(straight, entities=(), diagonals=(), triangles=(), text=(), outlines=()):
    return build_network(0, W, H, list(straight), list(diagonals), list(triangles), list(entities), list(text), list(outlines))


def ends(net):
    return sorted(tuple(e['kind'] for e in sp['ends']) for sp in net['spans'])


def test_a_pipe_broken_at_a_crossing_is_one_pipe_and_the_crossing_is_not_a_junction():
    # The horizontal is drawn with a gap where the vertical crosses it.
    net = trace([h(500, 100, 395), h(500, 405, 900), v(400, 100, 900)])
    assert len(net['spans']) == 2
    assert ends(net) == [('end', 'end'), ('end', 'end')]


def test_a_run_ending_on_another_runs_middle_is_a_junction():
    net = trace([h(500, 100, 900), v(400, 500, 900)])
    assert len(net['spans']) == 3  # the horizontal is split at the junction
    assert sum(e['kind'] == 'junction' for sp in net['spans'] for e in sp['ends']) == 3


def test_a_gap_holding_valve_strokes_is_bridged_and_the_valve_is_on_the_pipe():
    valve = ent('vl', 'valve', 480, 490, 520, 510)
    marks = [(490, 495, 4), (510, 505, 14)]  # bowtie diagonals in the gap
    net = trace([h(500, 100, 482), h(500, 518, 900)], [valve], diagonals=marks)
    assert len(net['spans']) == 1
    assert net['spans'][0]['through'] == ['vl']


def test_a_wide_gap_with_nothing_in_it_is_not_bridged():
    net = trace([h(500, 100, 450), h(500, 480, 900)])
    assert len(net['spans']) == 2


def test_dash_dot_boundaries_are_not_pipes():
    dashes = [h(300, x, x + 12) for x in range(100, 600, 15)]
    net = trace(dashes)
    assert net['spans'] == [] and net['diagnostics']['rejectedRuns']['dashed'] == 1


def test_small_closed_symbol_outlines_are_not_pipes():
    box = [h(300, 100, 160, symbol=True), h(320, 100, 160, symbol=True), v(100, 300, 320, symbol=True), v(160, 300, 320, symbol=True)]
    assert trace(box)['spans'] == []


def test_a_drawn_vessel_shell_is_not_pipe_and_a_pipe_on_its_nozzle_connects_to_it():
    tank = ent('tk', 'equipment', 210, 210, 290, 290, tag='T-1')  # the model's box is smaller than the shell
    shell = [h(200, 200, 300, path=7), h(300, 200, 300, path=7), v(200, 200, 300, path=7), v(300, 200, 300, path=7)]
    net = trace([*shell, h(250, 304, 700)], [tank], outlines=[{'path': 7, 'box': (200, 200, 300, 300), 'thin': False}])
    assert len(net['spans']) == 1
    assert net['spans'][0]['ends'][0]['entityId'] == 'tk'


def test_an_arrowhead_on_the_pipe_gives_its_direction():
    # Arrowheads here are slender like the drawn ones (sides about twice the base).
    arrow = {'pts': [(600, 500), (590, 497.5), (590, 502.5)], 'filled': True}  # points +x
    net = trace([h(500, 100, 900)], triangles=[arrow])
    sp = net['spans'][0]
    first, last = sp['points'][0]['x'], sp['points'][-1]['x']
    assert sp['flowSource'] == 'arrow'
    assert (sp['flow'] == 'forward') == (last > first)


def test_a_mark_beside_the_pipe_is_not_a_flow_arrow():
    drain = {'pts': [(600, 500), (596, 490), (604, 490)], 'filled': False}  # touches with its tip only
    net = trace([h(500, 100, 900)], triangles=[drain])
    assert net['spans'][0]['flow'] is None


def test_a_pipe_at_the_point_of_a_connector_is_an_inlet():
    connector = ent('cn', 'connector', 20, 490, 100, 510, tag='4001')
    net = trace([h(500, 101, 600)], [connector])
    sp = net['spans'][0]
    k = [e['entityId'] for e in sp['ends']].index('cn')
    assert sp['ends'][k]['connectorRole'] == 'inlet'
    # flow runs away from the connector
    assert sp['flow'] == ('forward' if k == 0 else 'reverse')


def test_direction_is_inferred_at_a_junction_where_every_other_branch_flows_in():
    left = ent('a', 'connector', 0, 490, 80, 510)
    down = {'pts': [(400, 300), (397.5, 290), (402.5, 290)], 'filled': True}  # the branch from above flows in (+y)
    net = trace([h(500, 81, 400), v(400, 81, 500), h(500, 400, 900)], [left], triangles=[down])
    out = next(sp for sp in net['spans'] if max(p['x'] for p in sp['points']) > 0.8)
    assert out['flowSource'] == 'inferred'
    # flows away from the junction at x = 400
    start_x = out['points'][0]['x'] if out['flow'] == 'forward' else out['points'][-1]['x']
    assert abs(start_x - 0.4) < 1e-3


def test_links_join_equipment_through_valves_with_their_direction():
    tank = ent('tk', 'equipment', 50, 450, 100, 550, tag='T-1')
    filt = ent('fl', 'equipment', 800, 450, 850, 550, tag='F-1')
    valve = ent('vl', 'valve', 480, 490, 520, 510)
    arrow = {'pts': [(300, 500), (290, 497.5), (290, 502.5)], 'filled': True}
    net = trace([h(500, 104, 482), h(500, 518, 796)], [tank, filt, valve],
                diagonals=[(490, 495, 4), (510, 505, 14)], triangles=[arrow])
    (link,) = net['links']
    assert {link['from'], link['to']} == {'tk', 'fl'} and link['via'] == ['vl']
    assert link['flow'] == ('from->to' if link['from'] == 'tk' else 'to->from')


# ── node routes: what the viewer paints, one arrow per route

def node_of(*entity_ids):
    return [{'localId': 'N1', 'entityIds': list(entity_ids)}]


def line_along(eid, *xy):
    """The model's own line item for the pipe, which is what votes the spans into the node."""
    return {'id': eid, 'category': 'line', 'tag': None, 'type': 'line', 'bbox': {'x': 0, 'y': 0, 'width': 0, 'height': 0},
            'routes': [[{'x': x / W, 'y': y / H} for x, y in xy]], 'attributes': []}


def test_a_node_pipe_through_a_tee_is_one_arrow_and_the_branch_another():
    inlet = ent('cn', 'connector', 20, 490, 100, 510)
    header = line_along('l1', (101, 500), (900, 500))
    branch = line_along('l2', (400, 500), (400, 900))
    net = trace([h(500, 101, 900), v(400, 500, 900)], [inlet])
    assert len(net['spans']) == 3  # left of the tee, right of it, the branch
    routes = node_routes(node_of('cn', 'l1', 'l2'), net, [inlet, header, branch])['N1']
    assert len(routes) == 2
    main = max(routes, key=lambda r: abs(r['points'][-1]['x'] - r['points'][0]['x']))
    # straight through the tee, drawn with the flow from the inlet
    assert abs(main['points'][0]['x'] - 0.101) < 0.002 and abs(main['points'][-1]['x'] - 0.9) < 0.002
    assert main['flow'] is True


def test_a_direction_known_on_one_side_of_a_valve_carries_through_it():
    valve = ent('vl', 'valve', 480, 490, 520, 510)
    pipe = line_along('l1', (100, 500), (900, 500))
    arrow = {'pts': [(300, 500), (290, 497.5), (290, 502.5)], 'filled': True}  # +x, left of the valve only
    net = trace([h(500, 100, 481), h(500, 519, 900)], [valve], triangles=[arrow])
    assert len(net['spans']) == 2
    (route,) = node_routes(node_of('vl', 'l1'), net, [valve, pipe])['N1']
    assert route['flow'] is True
    assert route['points'][0]['x'] < route['points'][-1]['x']
    assert {route['points'][0]['x'], route['points'][-1]['x']} == {0.1, 0.9}


def test_pipes_drawn_flowing_against_each_other_stay_two_arrows():
    valve = ent('vl', 'valve', 480, 490, 520, 510)
    pipe = line_along('l1', (100, 500), (900, 500))
    into_valve = [{'pts': [(300, 500), (290, 497.5), (290, 502.5)], 'filled': True},   # +x on the left
                  {'pts': [(700, 500), (710, 497.5), (710, 502.5)], 'filled': True}]   # -x on the right
    net = trace([h(500, 100, 481), h(500, 519, 900)], [valve], triangles=into_valve)
    routes = node_routes(node_of('vl', 'l1'), net, [valve, pipe])['N1']
    assert len(routes) == 2 and all(r['flow'] for r in routes)


def test_strokes_on_a_rotated_page_are_traced_where_the_page_shows_them():
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    page.draw_line((100, 100), (400, 100), width=0.48)  # unrotated space
    page.set_rotation(270)
    net = trace_page(page, 0, [], [])
    a, b = (pymupdf.Point(100, 100) * page.rotation_matrix, pymupdf.Point(400, 100) * page.rotation_matrix)
    W_, H_ = page.rect.width, page.rect.height
    (sp,) = net['spans']
    got = sorted((round(p['x'] * W_), round(p['y'] * H_)) for p in sp['points'])
    assert got == sorted([(round(a.x), round(a.y)), (round(b.x), round(b.y))])


def test_a_stroke_inside_one_valve_symbol_is_not_painted_as_its_own_route():
    valve = ent('vl', 'valve', 480, 490, 520, 510)
    pipe = line_along('l1', (100, 500), (900, 500))

    def span(sid, pts, ends, verts):
        return {'id': sid, 'points': [{'x': x / W, 'y': y / H} for x, y in pts], 'flow': None, 'red': False, 'through': [],
                'ends': [{'entityId': e, 'kind': 'valve' if e else 'end'} for e in ends], 'vertices': verts, 'lengthPt': 0}
    net = {'spans': [span('s1', [(100, 500), (481, 500)], [None, 'vl'], ['v1', 'v2']),
                     span('s2', [(519, 500), (900, 500)], ['vl', None], ['v3', 'v4']),
                     {**span('s3', [(500, 492), (500, 495)], ['vl', 'vl'], ['v5', 'v6']), 'lengthPt': 3.0}]}  # the valve's stem
    (route,) = node_routes(node_of('vl', 'l1'), net, [valve, pipe])['N1']
    assert route['spanIds'] == ['s1', 's2']


def word(s, x, y):
    return {'str': s, 'bbox': {'x': x / W, 'y': y / H, 'width': 20 / W, 'height': 8 / H}}


def test_title_block_rules_are_not_pipes_but_a_labelled_pipe_ladder_is():
    table = [h(y, 600, 980) for y in (800, 830, 860, 890)] + [v(600, 800, 890), v(980, 800, 890)]
    titled = trace([*table, h(500, 100, 900)], text=[word('REV. NO.', 620, 840), word('DATE', 900, 840)])
    assert len(titled['spans']) == 1  # only the pipe
    ladder = trace(table, text=[word('SERVICE WATER', 620, 840)])  # one title word is just a line label
    assert len(ladder['spans']) > 1


def test_lettering_drawn_as_strokes_is_not_joined_into_a_pipe():
    # From 5977-UA-FS: the feet of stroked letters on a text baseline, 1-3 pt pieces up to
    # 40 pt apart, with the other letter strokes in the gaps looking like a valve's marks.
    feet = [h(358.9, 823.2, 824.5), h(358.9, 831.0, 831.8), h(358.3, 871.8, 874.6)]
    letters = [(x, 356.0, 4) for x in range(835, 870, 6)]
    assert trace(feet, diagonals=letters)['spans'] == []


def test_two_lines_into_one_nozzle_are_not_folded_into_a_u_turn():
    nozzle = ent('nz', 'fitting', 395, 795, 425, 810)

    def span(sid, pts, ends, verts):
        return {'id': sid, 'points': [{'x': x / W, 'y': y / H} for x, y in pts], 'flow': None, 'red': False, 'through': [],
                'ends': [{'entityId': e, 'kind': 'fitting' if e else 'end'} for e in ends], 'vertices': verts, 'lengthPt': 300}
    net = {'spans': [span('a', [(400, 500), (400, 800)], [None, 'nz'], ['v1', 'v2']),
                     span('b', [(420, 800), (420, 500)], ['nz', None], ['v3', 'v4'])]}
    routes = node_routes(node_of('nz', 'l1'), net, [nozzle, line_along('l1', (400, 500), (400, 800), (420, 800), (420, 500))])['N1']
    assert len(routes) == 2


def test_a_vertical_pipe_at_a_connector_gets_no_guessed_direction():
    # The inlet / outlet rule reads a pentagon pointing left-to-right; a pipe leaving it vertically says nothing.
    connector = ent('cn', 'connector', 380, 20, 420, 100, tag='4001')
    net = trace([v(400, 101, 600)], [connector])
    assert net['spans'][0]['flow'] is None


def test_a_stroked_letter_a_on_a_pipe_is_not_an_arrowhead():
    # From 5977-UA-FS: the A of "CONDENSATE" drawn in strokes across a vertical pipe.
    letter_a = {'pts': [(399.2, 502.0), (400.0, 500.0), (400.8, 502.0)], 'filled': False}
    net = trace([v(400, 100, 900)], triangles=[letter_a])
    assert net['spans'][0]['flow'] is None


def test_a_hairline_only_sheet_traces_its_hairlines_as_pipe():
    net = trace([h(500, 100, 900, w=0.0)])
    assert len(net['spans']) == 1


def test_stroke_width_does_not_decide_what_is_pipe():
    # Pipe is told from detail by shape and position: a hairline, a 0.375 pt plot line
    # and a 0.48 pt pipe on one sheet are all traced.
    net = trace([h(300, 100, 900), h(500, 100, 900, w=0.0), h(700, 100, 900, w=0.375)])
    assert sorted(sp['points'][0]['y'] for sp in net['spans']) == [0.3, 0.5, 0.7]


def _outline(page, pts):
    """A line drawn as its own thin filled outline, the way plot drivers write strokes."""
    shape = page.new_shape()
    shape.draw_polyline(pts + pts[:1])
    shape.finish(fill=(0, 0, 0), color=None, closePath=True)
    shape.commit()


def test_lines_drawn_as_filled_outlines_are_traced_as_pipe():
    # From PID NAPHTHA-2: every pipe is a 0.12-0.24 pt wide filled shape, a bent one a single L outline.
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    _outline(page, [(100, 100), (400, 100), (400, 100.24), (100, 100.24)])
    _outline(page, [(100, 300), (300, 300), (300, 200), (300.24, 200), (300.24, 300.24), (100, 300.24)])
    net = trace_page(page, 0, [], [])
    # The straight line, and the L as one span round its corner (200 pt along, 100 pt up).
    assert sorted((round(sp['lengthPt']), len(sp['points'])) for sp in net['spans']) == [(300, 2), (300, 3)]


def test_a_filled_symbol_body_is_not_pipe():
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    _outline(page, [(100, 100), (110, 105), (100, 110)])  # a filled arrowhead / valve half
    _outline(page, [(200, 100), (220, 100), (220, 104), (200, 104)])  # a filled block, 4 pt thick
    assert trace_page(page, 0, [], [])['spans'] == []


def test_a_sheet_printed_in_a_band_across_a_portrait_page_keeps_its_notes_column_out():
    # From PID NAPHTHA-2: a landscape sheet on a Letter page, framed from y 190 to 600 of 792,
    # with its notes / title column ruled off at x 500.
    W_, H_ = 612.0, 792.0
    frame = [{'o': 'H', 'c': y, 'lo': 10, 'hi': 600, 'w': 0.24, 'red': False, 'symbol': False, 'path': None} for y in (190, 600)]
    frame += [{'o': 'V', 'c': x, 'lo': 190, 'hi': 600, 'w': 0.24, 'red': False, 'symbol': False, 'path': None} for x in (10, 500, 600)]
    pipe = {'o': 'H', 'c': 400, 'lo': 100, 'hi': 300, 'w': 0.24, 'red': False, 'symbol': False, 'path': None}
    note_rule = {'o': 'H', 'c': 300, 'lo': 520, 'hi': 590, 'w': 0.24, 'red': False, 'symbol': False, 'path': None}
    net = build_network(0, W_, H_, frame + [pipe, note_rule], [], [], [], [])
    assert [round(sp['points'][0]['y'] * H_) for sp in net['spans']] == [400]
    x0, y0, x1, y1 = net['diagnostics']['frame']
    assert round(y0 * H_) == 191 and round(y1 * H_) == 599 and round(x1 * W_) == 499


def test_lettering_slanted_every_which_way_beside_a_pipe_is_not_hatching():
    # A line number written along a pipe: its slanted strokes are at many angles, hatching at one.
    lettering = [(150 + 3 * i, 490, (i * 7) % 18) for i in range(200)]
    assert len(trace([h(500, 100, 900)], diagonals=lettering)['spans']) == 1
    hatching = [(150 + 3 * i, 490, 4) for i in range(200)]
    assert trace([h(500, 100, 900)], diagonals=hatching)['spans'] == []


def test_the_lane_band_follows_the_drawings_own_pipe_line_weight():
    # Twice the length-weighted line weight of the pieces long enough to be pipe, capped at 1 pt.
    assert lane_tolerance([h(300, 100, 900, w=0.24), h(310, 100, 102, w=0.9)]) == pytest.approx(0.48)
    assert lane_tolerance([h(300, 100, 900, w=0.72)]) == 1.0  # a heavier sheet keeps the 1 pt band
    assert lane_tolerance([h(300, 100, 900, w=0.0)]) == 1.0  # a hairline says nothing about the sheet
    assert lane_tolerance([h(300, 100, 900, w=0.1)]) == 0.3  # never narrower than 0.3 pt


def test_a_pipe_beside_a_connector_edge_stays_on_its_own_line():
    # From PID NAPHTHA-2 (0.24 pt lines): the pipe at y 387.12 runs into an off-page connector
    # whose lower outline edge sits at 388.80, with lettering pieces elsewhere at 388.0 and 389.6.
    # A fixed 1 pt band chained them all into one lane, step by step, and painted the pipe at
    # their average (388.38), in the blank paper beside it.
    pipe = h(387.12, 391.8, 461.76, w=0.24)
    others = [h(388.80, 459.96, 469.92, w=0.24), h(388.0, 150, 154, w=0.24), h(389.6, 200, 204, w=0.24)]
    net = trace([pipe, *others])
    ys = sorted(round(p['y'] * H, 2) for sp in net['spans'] for p in sp['points'] if sp['lengthPt'] > 50)
    assert ys and all(y == 387.12 for y in ys)


def test_a_run_sits_on_its_own_pieces_not_on_every_line_in_its_band():
    # Two pipes far apart along x, 0.4 pt apart across: each run keeps its own position.
    net = trace([h(500.0, 100, 300), h(500.4, 600, 900)])
    assert sorted(round(sp['points'][0]['y'] * H, 1) for sp in net['spans']) == [500.0, 500.4]


def test_a_table_ruled_as_a_grid_is_not_pipe_even_without_title_words():
    # An equipment list: rows with the same ends, closed at both sides and split into columns.
    rows = [h(y, 600, 980) for y in (100, 130, 160, 190, 220)]
    grid = rows + [v(600, 100, 220), v(700, 100, 220), v(980, 100, 220)]
    assert len(trace([*grid, h(500, 100, 900)])['spans']) == 1


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_trace_page_reads_strokes_in_the_visible_page(rotation):
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    page.draw_line((100, 200), (500, 200), width=0.48)
    page.set_rotation(rotation)
    net = trace_page(page, 0, [], [])
    assert len(net['spans']) == 1
    # Where the drawn line appears on the visible page, as page fractions.
    a, b = (pymupdf.Point(100, 200) * page.rotation_matrix, pymupdf.Point(500, 200) * page.rotation_matrix)
    W2, H2 = page.rect.width, page.rect.height
    want = sorted([(round(a.x / W2, 3), round(a.y / H2, 3)), (round(b.x / W2, 3), round(b.y / H2, 3))])
    got = sorted((round(p['x'], 3), round(p['y'], 3)) for p in net['spans'][0]['points'])
    assert got == want


def test_trace_page_skips_autocad_shx_lettering():
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    page.draw_line((100, 200), (500, 200), width=0.48)
    page.draw_line((100, 100), (300, 100), width=0.48)  # a stroke of plotted text
    annot = page.add_rect_annot(pymupdf.Rect(90, 90, 310, 110))
    annot.set_info(title='AutoCAD SHX Text')
    annot.update()
    net = trace_page(page, 0, [], [])
    assert len(net['spans']) == 1
    assert net['spans'][0]['points'][0]['y'] == 0.5


def test_a_page_the_tracer_cannot_handle_is_skipped_not_fatal(monkeypatch):
    from hazop_agent.errors import OTHER
    from hazop_agent.pipeline import network

    def fake_trace(page, index, entities, text_items):
        if index == 1:
            raise IndexError('list index out of range')
        return {'pageIndex': index, 'links': [], 'spans': [], 'pipes': [], 'contacts': [],
                'diagnostics': {'spans': 2, 'pipes': 1, 'spansWithFlow': 1}}

    monkeypatch.setattr(network, 'trace_page', fake_trace)
    step1 = {'fileName': 'x.pdf', 'pages': [{'pageIndex': i, 'entities': [], 'textItems': []} for i in range(3)]}
    result = network.trace_document([None, None, None], step1)
    assert [p['pageIndex'] for p in result['pages']] == [0, 2]
    assert result['failedPages'] == [{'pageIndex': 1, 'error': OTHER}]  # public text; the original is logged
    assert result['totals'] == {'spans': 4, 'pipes': 2, 'spansWithFlow': 2}


def test_a_stub_shorter_than_the_snap_distance_is_a_dead_end_not_a_crash():
    # Cut down from a real sheet (page 7 of a merged P&ID) that crashed with IndexError.
    # The 2.3 pt horizontal stub at y 279 is kept because it reaches the tank's box, but
    # both its ends snap to ONE vertex, so that vertex's two entries are the same piece.
    W, H = 1684.0, 1191.0

    def stroke(o, c, lo, hi):
        return {'o': o, 'c': c, 'lo': lo, 'hi': hi, 'w': 0.72, 'red': False, 'symbol': False, 'path': None}

    straight = [
        stroke('V', 945.76, 390.52, 391.72),
        stroke('V', 945.76, 392.92, 394.12),
        stroke('V', 947.56, 1064.56, 1069.36),
        # The pipe the stub meets. The cut-out had it at 948.16 and 946.72, which only a lane
        # chained piece by piece ever joined: 1.4 pt apart on a 0.72 pt sheet is two lines.
        stroke('V', 946.72, 265.48, 268.48),
        stroke('V', 946.72, 276.16, 280.72),
        stroke('H', 279.16, 948.52, 950.80),
    ]
    triangles = [{'pts': [(946.60, 597.64), (943.84, 597.64), (945.16, 605.80)], 'filled': True}]
    box = {'x': 0.5682, 'y': 0.19712, 'width': 0.0615867, 'height': 0.0336}
    tank = {'id': 'eq-1', 'category': 'equipment', 'tag': 'T-1113', 'type': 'dosing tank', 'bbox': box, 'symbolBbox': box, 'attributes': []}

    net = build_network(0, W, H, straight, [], triangles, [tank], [], [])
    assert net['spans']  # traced, with the stub as a span of its own


def test_a_short_stroke_on_a_vessel_with_other_short_marks_close_by_is_lettering_not_a_stub():
    # The sheet of the test above, plus two more short strokes within 10 pt of the stub: now it is
    # lettering or a dash line, which PIECE_MIN drops even though it reaches the tank's box.
    W, H = 1684.0, 1191.0

    def stroke(o, c, lo, hi):
        return {'o': o, 'c': c, 'lo': lo, 'hi': hi, 'w': 0.72, 'red': False, 'symbol': False, 'path': None}

    straight = [
        stroke('V', 945.76, 390.52, 391.72),
        stroke('V', 945.76, 392.92, 394.12),
        stroke('V', 947.56, 1064.56, 1069.36),
        stroke('V', 948.16, 265.48, 268.48),
        stroke('V', 946.72, 276.16, 280.72),
        stroke('H', 279.16, 948.52, 950.80),
        stroke('H', 281.0, 951.5, 953.8),
        stroke('V', 955.0, 277.0, 279.3),
    ]
    triangles = [{'pts': [(946.60, 597.64), (943.84, 597.64), (945.16, 605.80)], 'filled': True}]
    box = {'x': 0.5682, 'y': 0.19712, 'width': 0.0615867, 'height': 0.0336}
    tank = {'id': 'eq-1', 'category': 'equipment', 'tag': 'T-1113', 'type': 'dosing tank', 'bbox': box, 'symbolBbox': box, 'attributes': []}

    net = build_network(0, W, H, straight, [], triangles, [tank], [], [])
    assert not net['spans']


def test_a_hairline_sheet_of_20000_short_strokes_does_not_take_quadratic_time():
    import random
    import time
    random.seed(1)
    W_, H_ = 2384.0, 1684.0
    boxes = [{'id': f'eq{i}', 'category': 'equipment', 'tag': f'TK-{i}', 'type': 'tank', 'attributes': [],
              'bbox': {'x': 0.05 + 0.18 * (i % 5), 'y': 0.1 + 0.4 * (i // 5), 'width': 0.12, 'height': 0.3}} for i in range(10)]
    strokes = []
    for _ in range(20000):  # stroked lettering spread over the sheet, many of it inside the equipment boxes
        x, y, n, o = random.uniform(50, W_ - 50), random.uniform(50, H_ - 50), random.uniform(0.5, 2.9), random.choice('HV')
        strokes.append({'o': o, 'c': y if o == 'H' else x, 'lo': x if o == 'H' else y, 'hi': (x if o == 'H' else y) + n,
                        'w': 0.0, 'red': False, 'symbol': False, 'path': None})
    strokes += [h(10, 10, W_ - 10, w=0.0), h(H_ - 10, 10, W_ - 10, w=0.0)]  # a sheet border, hairline like the rest
    started = time.perf_counter()
    build_network(0, W_, H_, strokes, [], [], boxes, [])
    assert time.perf_counter() - started < 10  # was about 28 s
