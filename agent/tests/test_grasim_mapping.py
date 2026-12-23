"""Our nodes and worksheet -> Grasim's fields (grasim/mapping.py)."""
from datetime import date

from hazop_agent.grasim import mapping

TODAY = date(2026, 12, 23)
KNOWN = mapping.catalogue([{'id': 1, 'name': 'Flow', 'hazopGuidewords': [{'id': 11, 'name': 'No'}]}])
NODE = {'id': 'p0-node-3', 'nodeUuid': 'u1', 'label': 'N3 HSD receipt', 'hazop': {'designIntent': 'receive HSD'}}


def rec(i='r1', text='add a trip', **over):
    return {'id': i, 'text': text, 'owner': '', 'targetDate': None, 'responsibleUserId': None, 'residualSeverity': None, 'residualProbability': None, **over}


def cons(text, s=None, p=None, safeguards=(), recs=()):
    return {'text': text, 'severity': s, 'likelihood': p, 'safeguards': [{'text': t} for t in safeguards], 'recommendations': list(recs)}


def dev(*causes, **over):
    return {'id': 'd1', 'nodeUuid': 'u1', 'parameter': 'flow ', 'guideword': 'NO', 'deviation': 'No flow',
            'causes': [{'id': f'c{i}', 'text': t, 'consequences': q} for i, (t, q) in enumerate(causes, 1)], **over}


def rows(nodes=(NODE,), tree=(), sent=None):
    return mapping.rows(list(nodes), list(tree), KNOWN, sent or {}, TODAY)


def test_a_node():
    (row,) = rows()
    assert (row.kind, row.our_id, row.body) == ('node', 'u1', {'nodeNumber': 'N3', 'description': 'HSD receipt', 'designIntent': 'receive HSD'})


def test_consequences_are_numbered_on_one_line_each_and_the_highest_risk_is_sent():
    _, d, c = rows(tree=[dev(('valve closed', [cons('pump\ndamage', 5, 1, ['PAH-1', 'PG-2']), cons('spill', 3, 3, ['bund']), cons('unrated', 5)]))])
    assert d.body == {'hazopParameterId': 1, 'hazopGuidewordId': 11, 'description': 'No flow', 'isNfh': False, 'deviation': 'No flow'}
    assert c.parent == 'd1' and c.body == {
        'description': 'valve closed', 'consequences': '1. pump damage\n2. spill\n3. unrated',
        'existingSafeguards': '1.1 PAH-1\n1.2 PG-2\n2.1 bund', 'severity': 3, 'probability': 3}


def test_not_credible_sets_the_flag_and_keeps_the_reason():
    _, d = rows(tree=[dev(('Not credible: no pump here', []))])
    assert (d.body['isNfh'], d.body['description'], d.body['deviation']) == (True, 'Not credible: no pump here', 'No flow')
    assert len(rows(tree=[dev(('Not credible: x', []), ('valve closed', []))])) == 4  # a real cause too: no flag, both sent


def test_what_grasim_would_refuse_is_held_with_the_reason():
    def reason(**over):
        return next(r for r in rows(tree=[dev(('c', []), **over)]) if r.kind == 'deviation').held
    assert reason(parameter='Colour') == 'Grasim has no parameter "Colour"'
    assert reason(guideword='REVERSE') == 'Grasim has no guide word "REVERSE" for flow '
    assert reason(nodeUuid=None) == 'the row is not attached to a node'
    assert reason(nodeUuid='gone') == 'its node is not in the current breakdown'
    assert reason(deviation='x' * 2048) == '' and 'longer than 2048' in reason(deviation='x' * 2049)
    assert rows([{**NODE, 'hazop': {'designIntent': ' '}}])[0].held == 'designIntent is empty'
    assert [r.held for r in rows([{**NODE, 'nodeUuid': None}])] == ['the node has no lasting identity; run the Workflow again']
    assert [r.kind for r in rows(tree=[dev(('c', []), parameter='Colour')])] == ['node', 'deviation', 'cause']  # nothing is left out


def test_recommendation_placeholders_and_entered_values():
    def one(r, sent=None, rating=(4, 3)):
        return rows(tree=[dev(('c', [cons('q', *rating, recs=[r])]))], sent=sent)[-1]
    r = one(rec(owner='Ops'))
    assert r.body == {'description': 'add a trip', 'targetDate': '2027-03-23T00:00:00Z', 'residualSeverity': 4, 'residualProbability': 3,
                      'remarks': 'Action by (as typed): Ops. Placeholder values, not entered by a person: targetDate, residualSeverity, residualProbability.'}
    assert r.soft == {'targetDate', 'residualSeverity', 'residualProbability', 'remarks'}
    assert set(one(rec(), rating=(None, None)).body) == {'description', 'targetDate', 'remarks'}
    # the first push's date is kept on every later one
    assert one(rec(), sent={('recommendation', 'r1'): {'targetDate': '2026-10-01T00:00:00Z'}}).body['targetDate'] == '2026-10-01T00:00:00Z'
    r = one(rec(targetDate='2027-06-30', responsibleUserId=9, residualSeverity=2, residualProbability=1))
    assert r.body == {'description': 'add a trip', 'targetDate': '2027-06-30T00:00:00Z', 'residualSeverity': 2, 'residualProbability': 1, 'responsibleUserId': 9}


def test_a_recommendation_repeated_under_several_consequences_is_sent_once_per_cause():
    tree = [dev(('c', [cons('a', recs=[rec('r1')]), cons('b', recs=[rec('r2', 'Add a  trip'), rec('r3', 'other')])]))]
    assert [r.our_id for r in rows(tree=tree) if r.kind == 'recommendation'] == ['r1', 'r3']


def test_a_blank_recommendation_is_held_and_not_taken_for_a_repeat():
    tree = [dev(('c', [cons('a', recs=[rec('r1', ''), rec('r2', ' ')])]))]
    assert [(r.our_id, r.held) for r in rows(tree=tree) if r.kind == 'recommendation'] == [('r1', 'description is empty'), ('r2', 'description is empty')]


def test_what_was_cleared_after_it_was_sent_is_cleared_in_grasim_where_it_takes_null():
    sent = {('recommendation', 'r1'): {'remarks': 'Action by (as typed): Ops.', 'responsibleUserId': 9}}
    r = rows(tree=[dev(('c', [cons('q', recs=[rec(targetDate='2027-06-30', residualSeverity=2, residualProbability=1)])]))], sent=sent)[-1]
    assert r.body['remarks'] is None and 'responsibleUserId' not in r.body  # Grasim's update takes no null user


def test_values_entered_on_a_repeat_go_with_the_one_sent_and_differences_are_listed():
    tree = [dev(('c', [cons('a', recs=[rec('r1')]), cons('b', recs=[rec('r2', targetDate='2027-06-30', responsibleUserId=9, owner='Ops')]),
                       cons('d', recs=[rec('r3', targetDate='2027-07-01', residualSeverity=2, owner=' Ops ')])]))]
    (r,) = [r for r in rows(tree=tree) if r.kind == 'recommendation']
    assert (r.our_id, r.body['targetDate'], r.body['responsibleUserId'], r.body['residualSeverity']) == ('r1', '2027-06-30T00:00:00Z', 9, 2)
    assert r.body['remarks'] == 'Action by (as typed): Ops.'
    assert not r.held and r.note.endswith('different targetDate; the first one entered is sent')


def test_more_and_less_go_as_high_and_low_only_where_grasim_has_no_more_or_less():
    known = mapping.catalogue([{'id': 2, 'name': 'Pressure', 'hazopGuidewords': [{'id': 21, 'name': 'High'}, {'id': 22, 'name': 'Low'}]},
                               {'id': 1, 'name': 'Flow', 'hazopGuidewords': [{'id': 12, 'name': 'More'}, {'id': 13, 'name': 'High'}]}])
    sent = [mapping.rows([NODE], [dev(parameter=p, guideword=g)], known, {}, TODAY)[1].body['hazopGuidewordId']
            for p, g in (('Pressure', 'MORE'), ('Pressure', 'LESS'), ('Flow', 'MORE'))]
    assert sent == [21, 22, 12]
