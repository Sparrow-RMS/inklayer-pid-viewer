"""Pipe tracing from drawn geometry (pipeline/network.py), on small synthetic sheets."""
import pymupdf
import pytest

from hazop_agent.pipeline.network import build_network, trace_page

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
    arrow = {'pts': [(600, 500), (590, 496), (590, 504)], 'filled': True}  # points +x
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
    top = ent('b', 'connector', 380, 0, 420, 80)
    net = trace([h(500, 81, 400), v(400, 81, 500), h(500, 400, 900)], [left, top])
    out = next(sp for sp in net['spans'] if max(p['x'] for p in sp['points']) > 0.8)
    assert out['flowSource'] == 'inferred'
    # flows away from the junction at x = 400
    start_x = out['points'][0]['x'] if out['flow'] == 'forward' else out['points'][-1]['x']
    assert abs(start_x - 0.4) < 1e-3


def test_links_join_equipment_through_valves_with_their_direction():
    tank = ent('tk', 'equipment', 50, 450, 100, 550, tag='T-1')
    filt = ent('fl', 'equipment', 800, 450, 850, 550, tag='F-1')
    valve = ent('vl', 'valve', 480, 490, 520, 510)
    arrow = {'pts': [(300, 500), (290, 496), (290, 504)], 'filled': True}
    net = trace([h(500, 104, 482), h(500, 518, 796)], [tank, filt, valve],
                diagonals=[(490, 495, 4), (510, 505, 14)], triangles=[arrow])
    (link,) = net['links']
    assert {link['from'], link['to']} == {'tk', 'fl'} and link['via'] == ['vl']
    assert link['flow'] == ('from->to' if link['from'] == 'tk' else 'to->from')



def test_a_hairline_only_sheet_traces_its_hairlines_as_pipe():
    net = trace([h(500, 100, 900, w=0.0)])
    assert len(net['spans']) == 1


def test_hairlines_are_not_pipe_on_a_sheet_that_draws_pipes_heavier():
    net = trace([h(500, 100, 900, w=0.0), h(300, 100, 900)])
    assert len(net['spans']) == 1
    assert net['spans'][0]['points'][0]['y'] == 0.3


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
    assert result['failedPages'] == [{'pageIndex': 1, 'error': 'IndexError: list index out of range'}]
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
        stroke('V', 948.16, 265.48, 268.48),
        stroke('V', 946.72, 276.16, 280.72),
        stroke('H', 279.16, 948.52, 950.80),
    ]
    triangles = [{'pts': [(946.60, 597.64), (943.84, 597.64), (945.16, 605.80)], 'filled': True}]
    box = {'x': 0.5682, 'y': 0.19712, 'width': 0.0615867, 'height': 0.0336}
    tank = {'id': 'eq-1', 'category': 'equipment', 'tag': 'T-1113', 'type': 'dosing tank', 'bbox': box, 'symbolBbox': box, 'attributes': []}

    net = build_network(0, W, H, straight, [], triangles, [tank], [], [])
    assert net['spans']  # traced, with the stub as a span of its own
