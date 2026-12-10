import { test, expect, type Page } from '@playwright/test'
import { dev, openJob, type Dev } from './ui/fixture'

// Q4 viewer checks in bots' shell: the node worksheet is an overlay opened from the node card in the Chat tab.
// Every /agent call is answered in memory by e2e/ui/fixture.ts (worksheet, summary, proposal and Generate routes),
// so no agent server and no file in data/ is needed.
const note = (id: string, over: Record<string, unknown> = {}) => ({ id, deviationId: 'd1', causeId: null, kind: 'information', item: 'Vent set pressure', blocks: '', decides: '', source: '', createdAt: '2026-12-08T09:00:00Z', ...over })
const flagged = (id: string, at: string | null = '2026-12-08T10:00:00Z') => dev(id, { needsReview: 'a review change touched this node', needsReviewAt: at })
const legacyFlagged = (id: string) => flagged(id, null) // flagged before needs_review_at existed

/** Opens the viewer on a harness job whose only node is "Feed line", with no review questions: the sidebar starts on the Chat tab, where the node card is. */
const open = (page: Page, devs: Dev[]) => openJob(page, { devs, questions: 0 })

const worksheetButton = (page: Page) => page.getByRole('button', { name: /HAZOP worksheet/ })
const sheet = (page: Page) => page.getByRole('dialog', { name: /HAZOP worksheet for Feed line/ })
const needsReview = (page: Page) => sheet(page).getByText('Needs review', { exact: true })
const moreActions = (page: Page) => sheet(page).getByRole('button', { name: 'More worksheet actions' })
const markReviewed = async (page: Page, n: number) => {
  await moreActions(page).click()
  return sheet(page).getByRole('menuitem', { name: 'Mark node reviewed (' + n + ')' })
}

test('a flagged row shows its badge, and the node card in the sidebar shows the count', async ({ page }) => {
  await open(page, [flagged('d1'), dev('d2')])
  await expect(worksheetButton(page)).toContainText('1 needs review')
  await worksheetButton(page).click()
  await expect(needsReview(page)).toHaveCount(1)
  await expect(needsReview(page)).toHaveAttribute('title', 'a review change touched this node')
  await expect(sheet(page).getByText(/· 1 need review/)).toBeVisible() // the summary line
  await expect(await markReviewed(page, 1)).toBeVisible()
})

test('editing a row clears that row only', async ({ page }) => {
  await open(page, [flagged('d1'), flagged('d2')])
  await expect(worksheetButton(page)).toContainText('2 need review')
  await worksheetButton(page).click()
  await expect(needsReview(page)).toHaveCount(2)
  await sheet(page).getByText('Deviation d1').click()
  await sheet(page).getByLabel('Describe the deviation').fill('Edited by a person')
  await page.keyboard.press('Control+Enter')
  await expect(needsReview(page)).toHaveCount(1)
  await expect(sheet(page).getByText('Deviation d2')).toBeVisible()
  await expect(worksheetButton(page)).toContainText('1 needs review') // the sidebar follows without a reload
})

test('Mark node reviewed clears the whole node', async ({ page }) => {
  const server = await open(page, [flagged('d1'), flagged('d2', '2026-12-08T11:00:00Z')])
  await worksheetButton(page).click()
  page.once('dialog', (d) => void d.accept())
  await (await markReviewed(page, 2)).click()
  await expect(needsReview(page)).toHaveCount(0)
  await expect(moreActions(page)).toHaveCount(0)
  await expect(worksheetButton(page)).not.toContainText('need')
  expect(server.calls).toContain('POST /agent/hazop/studies/ws-job/nodes/N1/needs-review/clear')
})

test('origin pills and notes render under the row they name', async ({ page }) => {
  await open(page, [
    dev('d1', { origin: 'model', edited: 1, notes: [note('n1', { blocks: 'relief sizing', source: 'P&ID legend', decides: 'vent size' })] }),
    dev('d2', { origin: 'person', causes: [{ id: 'd2c1', text: 'Cause of d2', consequences: [], origin: 'model', edited: 0, notes: [note('n2', { deviationId: 'd2', causeId: 'd2c1', kind: 'action', item: 'Confirm relief sizing' })] }] }),
    dev('d3', { origin: null, causes: [] }),
  ])
  await worksheetButton(page).click()
  await expect(sheet(page).getByText('Edited', { exact: true })).toHaveCount(1) // d1: a model row a person edited
  await expect(sheet(page).getByText('Team', { exact: true })).toHaveCount(1) // d2: made by a person
  await expect(sheet(page).getByText(/Model/)).toHaveCount(0) // model-made rows (the causes of d1 and d2) and the legacy row d3 show no pill
  await expect(sheet(page).locator('td', { hasText: 'Deviation d1' }).getByText('Information needed (decides): Vent set pressure')).toBeVisible()
  await expect(sheet(page).locator('td', { hasText: 'Deviation d1' })).toContainText('blocks: relief sizing · source: P&ID legend')
  await expect(sheet(page).locator('td', { hasText: 'Cause of d2' }).getByText('Action to verify: Confirm relief sizing')).toBeVisible()
})

test('dismissing a note removes it and clears the flag on its row', async ({ page }) => {
  const server = await open(page, [{ ...flagged('d1'), notes: [note('n1'), note('n3', { kind: 'action', item: 'Check the drain' })] }, flagged('d2')])
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: /^Dismiss Information needed: Vent set pressure/ }).click()
  await expect(sheet(page).getByText('Vent set pressure')).toHaveCount(0)
  await expect(sheet(page).getByText('Check the drain')).toBeVisible() // the other note stays
  await expect(needsReview(page)).toHaveCount(1) // d1 cleared, d2 still flagged
  expect(server.calls).toContain('DELETE /agent/hazop/notes/n1')
})

test('an undone proposal sits in Decided, and stale and unchecked cards say why', async ({ page }) => {
  const server = await open(page, [dev('d1')])
  const card = (id: string, status: string, over: Record<string, unknown>) => ({
    id, nodeId: 'N1', nodeUuid: 'u1', status, staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
    change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: `Card ${id}`, causes: [] } }, ...over,
  })
  server.proposals = [
    card('p1', 'pending', { unchecked: true }),
    card('p2', 'undone', { decidedBy: { id: 'u', name: 'Asha' } }),
    card('p3', 'stale', { staleReason: 'node changed by review' }),
  ]
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: '1 proposal waiting' }).click()
  await expect(sheet(page).getByRole('heading', { name: 'Proposed by Generate (1)' })).toBeVisible()
  await expect(sheet(page).getByRole('article', { name: /Card p1/ })).toContainText('Not checked against existing rows')
  await sheet(page).getByText('Decided (2)').click()
  await expect(sheet(page).getByRole('article', { name: /Card p2/ })).toContainText('Undone')
  await expect(sheet(page).getByRole('article', { name: /Card p2/ })).toContainText('by Asha')
  await expect(sheet(page).getByRole('article', { name: /Card p3/ })).toContainText('Out of date: node changed by review')
})

test('Generate proposes, then a proposal is accepted and its row appears', async ({ page }) => {
  await open(page, [dev('d1')])
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: 'Generate worksheet' }).click()
  const card = sheet(page).getByRole('article', { name: /Proposal: Pressure HIGH/ })
  await expect(sheet(page).getByRole('heading', { name: 'Proposed by Generate (1)' })).toBeVisible()
  await expect(card).toContainText('Blocked vent')
  await expect(card).toContainText('Tank overpressure')
  await expect(sheet(page).getByRole('region', { name: 'Generate result' })).toContainText('1 proposal added to review (rows: 1, causes: 0)')
  await expect(sheet(page)).not.toContainText('Added 0 new rows')
  await expect(card).toContainText('Valve fails closed')
  await expect(sheet(page).getByRole('table').getByText('High pressure in the tank')).toHaveCount(0) // only in the card until accepted
  await card.getByRole('button', { name: /^Accept proposal/ }).click()
  await expect(sheet(page).getByRole('heading', { name: 'Proposed by Generate (0)' })).toBeVisible()
  await expect(sheet(page).getByRole('table').getByText('High pressure in the tank')).toBeVisible()
  await expect(worksheetButton(page)).toContainText('(2)')
})

test('Mark node reviewed works on legacy flagged rows that have no timestamp: the request carries a seenAt string', async ({ page }) => {
  const server = await open(page, [legacyFlagged('d1'), flagged('d2', null)])
  await worksheetButton(page).click()
  page.once('dialog', (d) => void d.accept())
  await (await markReviewed(page, 2)).click()
  await expect(needsReview(page)).toHaveCount(0)
  expect(server.clears).toHaveLength(1)
  expect(typeof (server.clears[0] as { seenAt: unknown }).seenAt).toBe('string')
  expect(server.clears[0]).toMatchObject({ nodeUuid: 'u1' })
})

test('Undo shows only on accepted cards; a rejected card has no buttons', async ({ page }) => {
  const server = await open(page, [dev('d1')])
  const card = (id: string, status: string) => ({
    id, nodeId: 'N1', nodeUuid: 'u1', status, staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
    change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: `Card ${id}`, causes: [] } },
  })
  server.proposals = [card('p1', 'accepted'), card('p2', 'rejected')]
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: '2 proposals decided' }).click()
  await sheet(page).getByText('Decided (2)').click()
  await expect(sheet(page).getByRole('article', { name: /Card p2/ }).getByRole('button')).toHaveCount(0)
  await expect(sheet(page).getByRole('article', { name: /Card p1/ }).getByRole('button')).toHaveCount(1)
  await sheet(page).getByRole('article', { name: /Card p1/ }).getByRole('button', { name: /^Undo proposal/ }).click()
  await expect(sheet(page).getByRole('article', { name: /Card p1/ })).toContainText('Undone')
  await expect(sheet(page).getByRole('article', { name: /Card p1/ }).getByRole('button')).toHaveCount(0)
  expect(server.calls).toContain('POST /agent/hazop/proposals/p1/undo')
})

test('an add_cause card names the deviation it goes under', async ({ page }) => {
  const server = await open(page, [dev('d1')])
  server.proposals = [{
    id: 'p1', nodeId: 'N1', nodeUuid: 'u1', status: 'pending', staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
    change: { type: 'add_cause', target: 'd1', value: { text: 'Pump trips', consequences: [{ text: 'No flow' }] } }, // the server sends the deviation id as a plain string
  }]
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: '1 proposal waiting' }).click()
  const card = sheet(page).getByRole('article', { name: 'Proposal: cause under deviation 1 (Deviation d1): Pump trips' })
  await expect(card).toContainText('cause under deviation 1 (Deviation d1): Pump trips')
})

test('clicking a cause\'s text still opens a comment draft, while clicking Dismiss does not', async ({ page }) => {
  const server = await open(page, [dev('d1', { causes: [{ id: 'd1c1', text: 'Cause of d1', consequences: [], origin: 'model', edited: 0, notes: [note('n2', { causeId: 'd1c1', kind: 'action', item: 'Confirm relief sizing' })] }] })])
  await worksheetButton(page).click()
  const bubble = page.getByRole('button', { name: /^Comment( on \d)?$/ })
  await sheet(page).getByRole('button', { name: /^Dismiss Action to verify: Confirm relief sizing/ }).click()
  await expect(sheet(page).getByText('Confirm relief sizing')).toHaveCount(0) // the note is gone
  expect(server.calls).toContain('DELETE /agent/hazop/notes/n2')
  await expect(bubble).toHaveCount(0) // Dismiss is a button: the comment layer ignores it
  await sheet(page).getByText('Cause of d1').click()
  await expect(bubble).toBeVisible() // the text of the cause starts a draft on it
})

// The Q4 controls by role. A viewer opens the job from Recent (the stub lists it) and sees the worksheet read-only.
const proposalCard = (id: string, status: string) => ({
  id, nodeId: 'N1', nodeUuid: 'u1', status, staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
  change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: `Card ${id}`, causes: [] } },
})
const q4Setup = async (page: Page, role: 'viewer' | 'member') => {
  const server = await openJob(page, { devs: [{ ...flagged('d1'), notes: [note('n1')] }], questions: 0, unassigned: [dev('d5')], role })
  server.proposals = [proposalCard('p1', 'pending'), proposalCard('p2', 'pending'), proposalCard('p3', 'accepted')]
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: '2 proposals waiting' }).click()
  await expect(sheet(page).getByRole('heading', { name: 'Proposed by Generate (2)' })).toBeVisible()
  await sheet(page).getByText('Decided (1)').click()
  await sheet(page).getByText(/1 legacy row needs an owner/).click()
  return server
}

test('a viewer sees none of the Q4 controls', async ({ page }) => {
  await q4Setup(page, 'viewer')
  await expect(sheet(page).getByRole('article', { name: /Card p1/ })).toBeVisible()
  await expect(sheet(page).getByText('Vent set pressure')).toBeVisible() // the note itself is readable
  await expect(moreActions(page)).toHaveCount(0)
  for (const name of [ /^Dismiss /, /^Accept proposal/, /^Reject proposal/, /^Undo proposal/, /^Attach \d+ row/])
    await expect(sheet(page).getByRole('button', { name })).toHaveCount(0)
})

test('a member can mark reviewed, dismiss a note, decide and undo proposals, and attach legacy rows', async ({ page }) => {
  const server = await q4Setup(page, 'member')
  page.once('dialog', (d) => void d.accept())
  await (await markReviewed(page, 1)).click()
  await expect(needsReview(page)).toHaveCount(0)
  await sheet(page).getByRole('button', { name: 'Dismiss Information needed: Vent set pressure' }).click()
  await expect(sheet(page).getByText('Vent set pressure')).toHaveCount(0)
  await sheet(page).getByRole('button', { name: /^Accept proposal: Pressure HIGH: Card p1/ }).click()
  await sheet(page).getByRole('button', { name: /^Reject proposal: Pressure HIGH: Card p2/ }).click()
  await sheet(page).getByRole('button', { name: /^Undo proposal: Pressure HIGH: Card p3/ }).click()
  await sheet(page).getByRole('button', { name: 'Attach 1 row to this node' }).click()
  for (const call of ['POST /agent/hazop/studies/ws-job/nodes/N1/needs-review/clear', 'DELETE /agent/hazop/notes/n1', 'POST /agent/hazop/proposals/p1/accept', 'POST /agent/hazop/proposals/p2/reject', 'POST /agent/hazop/proposals/p3/undo'])
    expect(server.calls).toContain(call)
  expect(server.calls.some((c) => c.includes('/attach-legacy'))).toBe(true)
})

// Generate or a proposal decision reloads the open table; an edit made while that reload is in flight must not drop it.
test('a row that arrives with a reload still shows when an edit lands during that reload', async ({ page }) => {
  const server = await open(page, [dev('d1')])
  server.proposals = [proposalCard('p1', 'pending')]
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: '1 proposal waiting' }).click()
  let release!: () => void
  const held = new Promise<void>((r) => (release = r))
  await page.route('**/hazop/studies/ws-job/worksheet*', async (route) => {
    await held // the reload that follows the decision
    return route.fallback()
  })
  await sheet(page).getByRole('button', { name: /^Accept proposal/ }).click() // the stub adds the row d9, then the table reloads (held)
  await expect.poll(() => server.devs.length).toBe(2)
  await sheet(page).getByText('Deviation d1').click()
  await sheet(page).getByLabel('Describe the deviation').fill('Edited meanwhile')
  await page.keyboard.press('Control+Enter')
  await expect.poll(() => server.calls.filter((c) => c.startsWith('PATCH')).length).toBe(1)
  await expect(sheet(page).getByText('Edited meanwhile')).toBeVisible()
  release()
  await expect(sheet(page).getByRole('table').getByText('High pressure in the tank')).toBeVisible()
  await expect(sheet(page).getByText('Edited meanwhile')).toBeVisible()
})
