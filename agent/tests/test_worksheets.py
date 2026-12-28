"""The HAZOP worksheet: deviation -> cause -> consequence -> safeguards / recommendations."""
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from hazop_agent import worksheets
from hazop_agent.server import app

client = TestClient(app)
STUDY = 'pid-sample-8c299cdeb0b7'
API = '/agent/hazop'


def deviation(node='p0-node-1', **fields):
    body = {'nodeId': node, 'nodeLabel': 'N1 tank', 'parameter': 'Flow', 'guideword': 'NO/LESS', 'deviation': 'No/less flow to REA-V215', **fields}
    r = client.post(f'{API}/studies/{STUDY}/deviations', json=body)
    assert r.status_code == 201, r.text
    return r.json()


def worksheet(node=None):
    return client.get(f'{API}/studies/{STUDY}/worksheet', params={'nodeId': node} if node else {}).json()


def test_the_whole_hierarchy_is_built_and_read_back_in_order(jobs_dir):
    d = deviation()
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': 'XV1 stuck closed'}).json()
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': 'Line choked'}).json()
    cause = d['causes'][0]
    d = client.post(f"{API}/causes/{cause['id']}/consequences", json={'text': 'Batch stopped', 'severity': 1, 'likelihood': 3}).json()
    d = client.post(f"{API}/causes/{cause['id']}/consequences", json={'text': 'High pump discharge pressure', 'severity': 2, 'likelihood': 3}).json()
    cons = d['causes'][0]['consequences'][1]
    d = client.post(f"{API}/consequences/{cons['id']}/safeguards", json={'text': 'PAH 1258003'}).json()
    d = client.post(f"{API}/consequences/{cons['id']}/safeguards", json={'text': 'PG 1258007'}).json()
    d = client.post(f"{API}/consequences/{cons['id']}/recommendations", json={'text': 'Add PSV', 'owner': 'Process'}).json()

    (tree,) = worksheet('p0-node-1')
    assert [c['text'] for c in tree['causes']] == ['XV1 stuck closed', 'Line choked']
    first = tree['causes'][0]
    assert [q['text'] for q in first['consequences']] == ['Batch stopped', 'High pump discharge pressure']
    second = first['consequences'][1]
    assert (second['severity'], second['likelihood']) == (2, 3)
    assert [s['text'] for s in second['safeguards']] == ['PAH 1258003', 'PG 1258007']
    assert second['recommendations'][0]['owner'] == 'Process' and second['recommendations'][0]['status'] == 'open'
    assert first['consequences'][0]['safeguards'] == []


def test_items_are_edited_and_deleting_one_removes_everything_under_it(jobs_dir):
    d = deviation()
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': 'c', 'consequences': [
        {'text': 'q', 'severity': 3, 'likelihood': 2, 'safeguards': [{'text': 's'}], 'recommendations': [{'text': 'r'}]}]}).json()
    cons = d['causes'][0]['consequences'][0]
    rec = cons['recommendations'][0]

    edited = client.patch(f"{API}/consequences/{cons['id']}", json={'severity': None, 'text': 'q2'}).json()
    q = edited['causes'][0]['consequences'][0]
    assert q['severity'] is None and q['likelihood'] == 2 and q['text'] == 'q2'
    closed = client.patch(f"{API}/recommendations/{rec['id']}", json={'status': 'closed', 'owner': 'Ops'}).json()
    assert closed['causes'][0]['consequences'][0]['recommendations'][0]['status'] == 'closed'
    assert client.patch(f"{API}/causes/{d['causes'][0]['id']}", json={'severity': 3}).status_code == 422  # causes have no rating

    assert client.delete(f"{API}/causes/{d['causes'][0]['id']}").status_code == 204
    (tree,) = worksheet('p0-node-1')
    assert tree['causes'] == []
    with sqlite3.connect(worksheets.db_path()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM hazop_safeguards').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM hazop_recommendations').fetchone()[0] == 0


def test_bulk_adds_whole_deviations_and_the_summary_counts_them_per_node(jobs_dir):
    body = [{'nodeId': 'p0-node-1', 'parameter': 'Level', 'guideword': 'MORE', 'deviation': 'High level',
             'causes': [{'text': 'Inlet valve fails open', 'consequences': [{'safeguards': [{'text': 'LSHH-1'}, {'text': 'LAH-2'}]}]}]},
            {'nodeId': 'p0-node-2', 'parameter': 'Flow', 'guideword': 'REVERSE', 'deviation': 'Reverse flow'}]
    r = client.post(f'{API}/studies/{STUDY}/deviations/bulk', json=body)
    assert r.status_code == 201
    assert [s['text'] for s in r.json()[0]['causes'][0]['consequences'][0]['safeguards']] == ['LSHH-1', 'LAH-2']
    assert client.get(f'{API}/studies/{STUDY}/summary').json() == {'p0-node-1': 1, 'p0-node-2': 1}


def test_ratings_and_status_are_validated_and_unknown_items_are_404(jobs_dir):
    d = deviation()
    assert client.post(f"{API}/deviations/{d['id']}/causes", json={'consequences': [{'severity': 6}]}).status_code == 422
    assert client.post(f'{API}/studies/{STUDY}/deviations', json={'nodeId': ''}).status_code == 422
    assert client.patch(f'{API}/deviations/nope', json={'deviation': 'x'}).status_code == 404
    assert client.delete(f'{API}/safeguards/nope').status_code == 404
    assert client.post(f'{API}/causes/nope/consequences', json={}).status_code == 404


def test_the_study_package_routes_are_not_shadowed(jobs_dir):
    r = client.post(f'{API}/studies/{STUDY}/documents', params={'docType': 'pfd', 'fileName': 'p.pdf'}, content=b'%PDF')
    assert client.patch(f"{API}/documents/{r.json()['id']}", json={'note': 'n'}).json()['note'] == 'n'


def test_rows_in_the_old_flat_format_are_migrated_once(jobs_dir):
    path = worksheets.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE hazop_rows (id TEXT, study_id TEXT, node_id TEXT, node_label TEXT, guideword TEXT, parameter TEXT,
            cause TEXT, consequence TEXT, safeguards TEXT, severity INTEGER, likelihood INTEGER, recommendation TEXT, owner TEXT,
            status TEXT, created_at TEXT, updated_at TEXT)""")
        conn.execute("INSERT INTO hazop_rows VALUES ('r1', ?, 'p0-node-1', 'N1', 'MORE', 'ST-V303 inventory', 'continued receipt', "
                     "'overfill', 'LSHH-1\nnone shown\nLAH-2', 4, 2, 'add trip', 'Ops', 'in progress', '2026-01-01', '2026-01-01')", (STUDY,))
        conn.execute("INSERT INTO hazop_rows VALUES ('r2', ?, 'p0-node-1', 'N1', 'NO', 'flow into ST-V303', 'closed valve', "
                     "'', 'none shown', NULL, NULL, '', '', 'open', '2026-01-02', '2026-01-02')", (STUDY,))

    first, second = worksheet('p0-node-1')
    assert (first['parameter'], first['guideword'], first['deviation']) == ('Level', 'MORE', 'MORE ST-V303 inventory')
    q = first['causes'][0]['consequences'][0]
    assert q['text'] == 'overfill' and (q['severity'], q['likelihood']) == (4, 2)
    assert [s['text'] for s in q['safeguards']] == ['LSHH-1', 'LAH-2']  # "none shown" is not a safeguard
    assert q['recommendations'][0] == {**q['recommendations'][0], 'text': 'add trip', 'owner': 'Ops', 'status': 'in progress'}
    assert second['parameter'] == 'Flow' and second['causes'][0]['text'] == 'closed valve'
    assert second['causes'][0]['consequences'] == []  # nothing beyond the cause to carry over
    assert len(worksheet()) == 2  # migrated once, not again on the next read
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'hazop_rows_legacy'").fetchone()


def _columns(conn, table):
    return {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}


def _pre_q4_database(path):
    """A worksheet database as the code before Q4 left it: no origin/edited columns, the Q4 tables absent."""
    with sqlite3.connect(path) as conn:
        conn.executescript(worksheets._SCHEMA)
        for table in ('hazop_deleted', 'hazop_proposals', 'hazop_notes'):
            conn.execute(f'DROP TABLE IF EXISTS {table}')
        for table, cols in worksheets._COLUMNS.items():
            for col in cols:
                if col in ('needs_review', 'node_uuid'):
                    conn.execute(f'ALTER TABLE {table} ADD COLUMN {col} TEXT')
        conn.execute("INSERT INTO hazop_deviations (id, study_id, node_id, position, created_at, updated_at) "
                     "VALUES ('d1', 's', 'n', 1, '2026-01-01', '2026-01-01'), ('d2', 's', 'n', 2, '2026-01-01', '2026-01-05')")
        conn.execute("INSERT INTO hazop_causes VALUES ('c1', 'd2', 'x', 1, '2026-01-01', '2026-01-01')")


def test_q4_columns_and_tables_are_added_to_an_old_database_once(jobs_dir):
    path = worksheets.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _pre_q4_database(path)
    with closing(worksheets._connect()) as conn:
        for table, cols in worksheets._COLUMNS.items():
            assert set(cols) <= _columns(conn, table), table
        assert {'origin', 'edited'} <= _columns(conn, 'hazop_causes')
        assert {'needs_review_at'} <= _columns(conn, 'hazop_deviations')
        assert dict(conn.execute('SELECT id, edited FROM hazop_deviations').fetchall()) == {'d1': 0, 'd2': 1}  # backfilled from updated_at
        assert [r[0] for r in conn.execute('SELECT origin FROM hazop_deviations')] == [None, None]  # unknown legacy
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {'hazop_deleted', 'hazop_proposals', 'hazop_notes'} <= names
        conn.execute("UPDATE hazop_deviations SET edited = 0 WHERE id = 'd2'")
        conn.commit()
    with closing(worksheets._connect()) as conn:  # second start: nothing runs again
        assert conn.execute("SELECT edited FROM hazop_deviations WHERE id = 'd2'").fetchone()[0] == 0


def test_a_failed_q4_migration_changes_nothing(jobs_dir, monkeypatch):
    path = worksheets.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _pre_q4_database(path)
    monkeypatch.setattr(worksheets, '_backfill_node_uuids', lambda conn: (_ for _ in ()).throw(RuntimeError('boom')))
    with sqlite3.connect(path) as conn:  # force the last step of the migration to run
        conn.execute('CREATE TABLE hazop_rows (id TEXT, study_id TEXT, node_id TEXT, node_label TEXT, guideword TEXT, parameter TEXT, '
                     'cause TEXT, consequence TEXT, safeguards TEXT, severity INTEGER, likelihood INTEGER, recommendation TEXT, owner TEXT, '
                     'status TEXT, created_at TEXT, updated_at TEXT)')
    with pytest.raises(RuntimeError):
        worksheets._connect()
    with sqlite3.connect(path) as conn:
        assert 'origin' not in _columns(conn, 'hazop_deviations')


def _every_row(d):
    yield d
    for c in d['causes']:
        yield c
        for q in c['consequences']:
            yield q
            yield from q['safeguards']
            yield from q['recommendations']


def test_rows_made_through_the_routes_have_person_origin_and_are_not_edited(jobs_dir):
    d = deviation()
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': 'c'}).json()
    d = client.post(f"{API}/causes/{d['causes'][0]['id']}/consequences", json={'text': 'q'}).json()
    cons = d['causes'][0]['consequences'][0]['id']
    client.post(f'{API}/consequences/{cons}/safeguards', json={'text': 's'})
    d = client.post(f'{API}/consequences/{cons}/recommendations', json={'text': 'r'}).json()
    rows = list(_every_row(d))
    assert len(rows) == 5 and all(r['origin'] == 'person' for r in rows)
    bulk = client.post(f'{API}/studies/{STUDY}/deviations/bulk', json=[{'nodeId': 'p0-node-1', 'causes': [{'text': 'c', 'consequences': [{'text': 'q'}]}]}]).json()
    assert all(r['origin'] == 'person' for r in _every_row(bulk[0]))


def _flagged_pair():
    first, second = deviation(), deviation(deviation='Reverse flow', guideword='REVERSE')
    worksheets.mark_needs_review(STUDY, ['p0-node-1'], 'changed by review')
    return first, second


def _by_id(tree, dev_id):
    return next(d for d in tree if d['id'] == dev_id)


def test_a_real_change_marks_the_row_edited_and_clears_only_its_flag(jobs_dir):
    first, second = _flagged_pair()
    assert _by_id(worksheet('p0-node-1'), first['id'])['needsReview'] == 'changed by review'
    same = client.patch(f"{API}/deviations/{first['id']}", json={'deviation': first['deviation']}).json()
    assert same['edited'] == 0 and same['needsReview'] == 'changed by review'  # an unchanged save is not an edit
    label = client.patch(f"{API}/deviations/{first['id']}", json={'nodeLabel': 'N1 renamed'}).json()
    assert label['edited'] == 0 and label['needsReview'] == 'changed by review'  # the label is not the person's edit
    changed = client.patch(f"{API}/deviations/{first['id']}", json={'deviation': 'No flow at all'}).json()
    assert (changed['edited'], changed['needsReview'], changed['needsReviewAt']) == (1, None, None)
    tree = worksheet('p0-node-1')
    assert _by_id(tree, second['id'])['needsReview'] == 'changed by review' and _by_id(tree, second['id'])['edited'] == 0


def test_a_change_under_a_row_counts_as_an_edit_of_every_row_above_it(jobs_dir):
    (d,) = client.post(f'{API}/studies/{STUDY}/deviations/bulk', json=[{'nodeId': 'p0-node-1', 'causes': [
        {'text': 'c', 'consequences': [{'text': 'q', 'safeguards': [{'text': 's'}]}]}]}]).json()
    assert not any(r['edited'] for r in _every_row(d))  # bulk create is not an edit
    worksheets.mark_needs_review(STUDY, ['p0-node-1'], 'changed by review')
    safeguard = d['causes'][0]['consequences'][0]['safeguards'][0]
    d = client.patch(f"{API}/safeguards/{safeguard['id']}", json={'text': 's2'}).json()
    assert (d['edited'], d['needsReview']) == (1, None)
    assert [r['edited'] for r in _every_row(d)] == [1, 1, 1, 1]
    # adding and deleting under a row count too; the ratings of the person are theirs
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': 'c2'}).json()
    assert d['edited'] == 1
    worksheets.mark_needs_review(STUDY, ['p0-node-1'], 'changed by review')
    assert client.delete(f"{API}/causes/{d['causes'][1]['id']}").status_code == 204
    (tree,) = worksheet('p0-node-1')
    assert tree['needsReview'] is None and tree['edited'] == 1


def test_creating_a_row_under_a_flagged_deviation_clears_its_flag(jobs_dir):
    d = deviation()
    worksheets.mark_needs_review(STUDY, ['p0-node-1'], 'changed by review')
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': 'c'}).json()
    assert (d['edited'], d['needsReview']) == (1, None)


def test_moving_a_worksheet_to_another_node_is_not_an_edit(jobs_dir):
    from hazop_agent.pipeline import edits
    d = deviation()
    edits._move_worksheets(STUDY, [([d['id']], 'p0-node-2', 'N2', None)])
    (moved,) = worksheet('p0-node-2')
    assert moved['edited'] == 0


def test_deleting_a_deviation_or_a_cause_is_remembered_by_owner_and_normalized_text(jobs_dir):
    d = deviation(deviation='No/less flow to REA-V215 (Filling)')
    d = client.post(f"{API}/deviations/{d['id']}/causes", json={'text': '  XV1   Stuck CLOSED '}).json()
    q = client.post(f"{API}/causes/{d['causes'][0]['id']}/consequences", json={'text': 'q'}).json()
    cons = q['causes'][0]['consequences'][0]['id']
    assert client.delete(f'{API}/consequences/{cons}').status_code == 204  # not remembered: only deviations and causes are
    assert client.delete(f"{API}/causes/{d['causes'][0]['id']}").status_code == 204
    assert client.delete(f"{API}/deviations/{d['id']}").status_code == 204
    with sqlite3.connect(worksheets.db_path()) as conn:
        rows = conn.execute('SELECT study_id, owner, kind, dev_key, cause_key, text FROM hazop_deleted ORDER BY created_at, rowid').fetchall()
    key = 'flow|NO/LESS|no/less flow to rea-v215|filling'
    assert rows == [(STUDY, 'p0-node-1', 'cause', key, 'xv1 stuck closed', '  XV1   Stuck CLOSED '), (STUDY, 'p0-node-1', 'deviation', key, None, 'No/less flow to REA-V215 (Filling)')]
