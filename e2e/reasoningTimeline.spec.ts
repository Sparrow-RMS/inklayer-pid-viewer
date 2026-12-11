import { expect, test } from '@playwright/test'
import { addReasoningItem, buildTimeline, toReasoningItem, type ReasoningItem, type StepItem, type ZoomItem } from '../src/lib/reasoningTimeline'

// buildTimeline is pure: these run without a browser. Synthetic events only.
const st = (id: string, order: number, heading: string, extra: Partial<StepItem> = {}) =>
  ({ type: 'step', id, order, heading, text: '', agentKey: 'main', parentId: null, ...extra }) as ReasoningItem
const zm = (id: string, order: number, extra: Partial<ZoomItem> = {}) =>
  ({ type: 'zoom', id, order, region: null, label: id, page: 0, bbox: [0, 0, 1, 1], agentKey: 'main', parentId: null, ...extra }) as ReasoningItem
/** The rows as short strings: indent for nested, "n. heading" for steps, "[label: ids]" for zoom groups. */
const show = (items: ReasoningItem[]) => buildTimeline(items).map((r) => ' '.repeat(r.depth * 2) + (r.kind === 'step' ? `${r.n}. ${r.heading}` : `[${r.label}: ${r.zooms.map((z) => z.id).join(',')}]`))
const sub = (key: string, parentId: string | null, extra: object = {}) => ({ agentKey: key, parentId, ...extra })

test('interleaved sub-agents nest under their own start rows, in order, whatever order they arrived in', () => {
  const items = [
    st('s1', 1, 'Region loading started.', { regionName: 'loading' }),
    st('s2', 2, 'Region transfer started.', { regionName: 'transfer' }),
    st('s3', 3, 'Region storage started.', { regionName: 'storage' }),
    zm('z1', 4, sub('a2', 's2')),
    zm('z2', 5, sub('a1', 's1')),
    st('w3', 6, 'Wrote storage.', sub('a3', 's3')),
    zm('z3', 7, sub('a2', 's2')),
    st('w1', 8, 'Wrote loading.', sub('a1', 's1')),
    zm('z4', 9, sub('a3', 's3')),
    zm('z5', 10, sub('a2', 's2')),
  ]
  const expected = [
    '1. Region loading started.',
    '  [Sub-agent 1 · loading · 1 zoom point: z2]',
    '  2. Wrote loading.',
    '3. Region transfer started.',
    '  [Sub-agent 2 · transfer · 3 zoom points: z1,z3,z5]',
    '4. Region storage started.',
    '  5. Wrote storage.',
    '  [Sub-agent 3 · storage · 1 zoom point: z4]',
  ]
  expect(show(items)).toEqual(expected)
  expect(show([...items].reverse())).toEqual(expected) // arrival order does not matter, `order` does
})

test('the latest non-null parentId names the owner', () => {
  const items = [st('s1', 1, 'One started', { regionName: 'one' }), st('s2', 2, 'Two started', { regionName: 'two' }), zm('z1', 3, sub('a1', null)), zm('z2', 4, sub('a1', 's1')), zm('z3', 5, sub('a1', 's2')), zm('z4', 6, sub('a1', null))]
  expect(show(items)).toEqual(['1. One started', '2. Two started', '  [Sub-agent 1 · two · 4 zoom points: z1,z2,z3,z4]'])
})

test('a sub-agent with no owner gets a Sub-agent N row where its first event happened', () => {
  const items = [st('s1', 1, 'Start'), zm('z1', 2, sub('a2', null)), st('s2', 3, 'Middle'), st('w1', 4, 'Wrote', sub('a2', 'gone')), zm('z2', 5, sub('a3', null, { agentName: 'meta' }))]
  expect(show(items)).toEqual(['1. Start', '2. Sub-agent 2', '  [Sub-agent 2 · 1 zoom point: z1]', '  3. Wrote', '4. Middle', '5. Sub-agent 3', '  [Sub-agent 3 · meta · 1 zoom point: z2]'])
})

test('main-agent zooms form a group after the step that preceded them, or at the top', () => {
  const items = [zm('z1', 1), zm('z2', 2), st('s1', 3, 'Step'), zm('z3', 4), st('w', 5, 'Wrote', sub('a1', 's1')), zm('z4', 6)]
  expect(show(items)).toEqual(['[Main agent · 2 zoom points: z1,z2]', '1. Step', '  2. Wrote', '[Main agent · 2 zoom points: z3,z4]'])
})

test('a zoom group is named after agentName, else the owner row\'s region, else nothing', () => {
  const items = [st('s1', 1, 'Region a started', { regionName: 'alpha' }), zm('z1', 2, sub('a1', 's1', { agentName: 'resolved' })), zm('z2', 3, sub('a2', 's1')), st('s2', 4, 'Plain'), zm('z3', 5, sub('a3', 's2'))]
  expect(show(items)).toEqual([
    '1. Region a started', '  [Sub-agent 1 · resolved · 1 zoom point: z1]', '  [Sub-agent 2 · alpha · 1 zoom point: z2]',
    '2. Plain', '  [Sub-agent 3 · 1 zoom point: z3]',
  ])
})

test('consecutive identical rows with no children merge; rows with children never do', () => {
  const started = (from: number, n: number) => Array.from({ length: n }, (_, i) => st(`t${from + i}`, from + i, 'Sub-agent started.'))
  expect(show([...started(1, 6), st('x', 7, 'Done')])).toEqual(['1. 6 sub-agents started', '2. Done'])
  expect(show([...started(1, 1), st('x', 2, 'Done')])).toEqual(['1. Sub-agent started.', '2. Done'])
  expect(show([st('a', 1, 'Checking'), st('b', 2, 'Checking'), st('c', 3, 'Checking'), st('d', 4, 'Other'), st('e', 5, 'Checking')])).toEqual(['1. Checking ×3', '2. Other', '3. Checking'])
  const owners = [st('s1', 1, 'Region started'), st('s2', 2, 'Region started'), zm('z1', 3, sub('a1', 's1')), zm('z2', 4, sub('a2', 's2'))]
  expect(show(owners)).toEqual(['1. Region started', '  [Sub-agent 1 · 1 zoom point: z1]', '2. Region started', '  [Sub-agent 2 · 1 zoom point: z2]'])
})

test('a merged row drops its text; a lone row keeps it unless it only repeats the heading', () => {
  const rows = buildTimeline([st('a', 1, 'Same', { text: 'one' }), st('b', 2, 'Same', { text: 'two' }), st('c', 3, 'Other', { text: 'Other.' }), st('d', 4, 'Third', { text: ' detail ' })])
  expect(rows.map((r) => (r.kind === 'step' ? r.text : null))).toEqual(['', '', 'detail'])
})

test('traces without the sub-agent fields keep the flat behaviour: one group per consecutive run of zooms in a region', () => {
  const old = (e: ReasoningItem) => ({ ...e, agentKey: undefined, parentId: undefined }) as ReasoningItem
  const items = [st('s1', 1, 'First'), zm('z1', 2, { region: 'inlet' }), zm('z2', 3, { region: 'inlet' }), zm('z3', 4, { region: 'outlet' }), zm('z4', 5, { region: null })].map(old)
  expect(show(items)).toEqual(['1. First', '[Zoomed into inlet: z1,z2]', '[Zoomed into outlet: z3]', '[Zoomed into the drawing: z4]'])
})

test('toReasoningItem keeps the new fields and addReasoningItem keeps `order`', () => {
  const item = toReasoningItem({ type: 'step', id: 's1', order: 2, seq: 2, heading: 'H', text: 'T', source: 'region', agent: 'main', notable: false, elapsedS: 1, agentKey: 'a1', parentId: 'p', agentName: 'n', regionName: 'r' })
  expect(item).toMatchObject({ agentKey: 'a1', parentId: 'p', agentName: 'n', regionName: 'r', order: 2 })
  expect(addReasoningItem([st('s2', 3, 'later')], item).map((i) => i.order)).toEqual([2, 3])
})
