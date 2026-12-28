import { expect, test } from '@playwright/test'
import { fuzzyRank } from '../src/lib/fuzzy'

const recs = ['Add low-flow alarm on P-0305 discharge', 'Install low flow trip on feed pump', 'Fit flow switch on TK-01 outlet', 'Check SIL rating of HV-0207']
const rank = (q: string) => fuzzyRank(q, recs, (r) => r)

test('fuzzy: typos, partial words and order', () => {
  expect(rank('low flow alrm')[0]).toBe(recs[0]) // typo in "alarm"
  expect(rank('sil')).toEqual([recs[3]])
  expect(rank('flow')).toHaveLength(3)
  expect(rank('pump')[0]).toBe(recs[1])
  expect(rank('zzz')).toEqual([])
  expect(rank('  ')).toEqual([])
})
