import { test, expect, type Page } from '@playwright/test'
import { dev, openJob, NODE } from './fixture'

const ws = (page: Page) => page.getByRole('dialog', { name: /HAZOP worksheet for Feed line/ })
const strip = (page: Page) => ws(page).getByRole('group', { name: 'What needs attention' })
const open = async (page: Page) => {
  await page.getByRole('tab', { name: 'Chat' }).click() // the node cards, with the worksheet button, sit in the Chat tab
  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  await expect(ws(page)).toBeVisible()
}
const more = (page: Page) => ws(page).getByRole('button', { name: 'More worksheet actions' })

const NODE_WITH_CONTEXT = {
  ...NODE,
  hazop: { localId: 'N1', name: 'Feed line', boundaryFrom: [], boundaryTo: [], equipmentTags: ['TK-01', 'P-01'], designIntent: 'Feed the tank at a steady rate.', designConditions: { pressure: '2 barg', temperature: '40 C', material: 'CS', source: '' },
    controlLoops: [], interlockRefs: ['I-10'], reliefDevices: [], parameters: [{ parameter: 'flow', name: 'Flow', highSafeguards: ['FAH-01'], lowSafeguards: [] }], vacuumProtection: null, keyDeviations: [], operatingModes: [], utilitiesAsSafeguards: [],
    typicalOf: null, typicalOfName: null, differencesFromTypical: [], revisedScope: false, justification: [], unverified: [] },
} as typeof NODE

const note = (id: string, over: Record<string, unknown> = {}) => ({ id, deviationId: 'd1', causeId: null, kind: 'information', item: 'Vent set pressure', blocks: '', decides: '', source: '', createdAt: '2026-12-08T09:00:00Z', ...over })
const consequence = (id: string, over: Record<string, unknown> = {}) => ({ id, text: `Consequence ${id}`, severity: null, likelihood: null, safeguards: [] as unknown[], recommendations: [] as unknown[], ...over })
const flagged = (id: string) => dev(id, { needsReview: 'a review change touched this node', needsReviewAt: '2026-12-08T10:00:00Z' })
/** A full row: team-made cause, a rated consequence (3 x 3 = Medium 9), one safeguard, one recommendation, one note. */
const full = () => dev('d1', {
  guideword: 'NO/LESS', deviation: 'No flow from the feed line', needsReview: 'a review change touched this node', needsReviewAt: '2026-12-08T10:00:00Z',
  notes: [note('n1', { blocks: 'relief sizing' })],
  causes: [{ id: 'd1c1', text: 'Inlet valve closed', origin: 'person', edited: 0, notes: [], consequences: [consequence('d1c1q1', { text: 'No feed reaches the tank', severity: 3, likelihood: 3, safeguards: [{ id: 's1', text: 'Low-flow alarm FAL-01' }], recommendations: [{ id: 'r1', text: 'Add a flow trip', owner: 'Asha', status: 'open' }] })] }],
})
const proposal = (id: string, status: string, over: Record<string, unknown> = {}) => ({
  id, nodeId: 'N1', nodeUuid: 'u1', status, staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
  change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: 'High pressure in the tank', causes: [{ text: 'Blocked vent', consequences: [{ text: 'Tank overpressure' }] }] } }, ...over,
})

test('header: Back to drawing, node chip, title and the context disclosure', async ({ page }) => {
  await openJob(page, { node: NODE_WITH_CONTEXT })
  await open(page)
  await expect(ws(page).getByRole('button', { name: 'Back to drawing' })).toBeVisible()
  await expect(ws(page).locator('.ds-node-chip')).toHaveText('N1')
  await expect(ws(page).getByRole('heading', { name: 'Feed line' })).toBeVisible()
  await expect(ws(page).getByText('Page 1')).toBeVisible()
  const context = ws(page).locator('details.ds-disclosure')
  await expect(context).toHaveJSProperty('open', false)
  await context.getByText('Node context').click()
  await expect(context.getByText('Feed the tank at a steady rate.')).toBeVisible()
  await expect(context.getByText('TK-01, P-01')).toBeVisible()
})

test('action bar: Add deviation, Generate worksheet and the more menu', async ({ page }) => {
  const stub = await openJob(page, { devs: [flagged('d1'), flagged('d2')] })
  await open(page)
  await expect(ws(page).getByRole('button', { name: 'Add deviation' })).toBeEnabled()
  await expect(ws(page).getByRole('button', { name: 'Generate worksheet' })).toHaveAttribute('title', /Deviations already here are kept/)
  await expect(ws(page).getByText(/^2 deviations · 0 consequences · 0 open recommendations · 0 high risk.*2 need review/)).toBeVisible()
  await more(page).click()
  const menu = ws(page).getByRole('menu', { name: 'More worksheet actions' })
  await expect(menu.getByRole('menuitem')).toHaveText(['Mark node reviewed (2)'])
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
  await expect(more(page)).toBeFocused() // focus returns to the button that opened the menu
  await more(page).click()
  await page.mouse.click(5, 5) // outside click
  await expect(menu).toHaveCount(0)
  page.once('dialog', (d) => void d.accept())
  await more(page).click()
  await menu.getByRole('menuitem', { name: 'Mark node reviewed (2)' }).click()
  await expect(ws(page).getByText('Needs review', { exact: true })).toHaveCount(0)
  expect(stub.clears).toHaveLength(1)
  await expect(more(page)).toHaveCount(0)
  await page.route('**/worksheet.xlsx', (route) => route.fulfill({ contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', body: 'workbook' }))
  const download = page.waitForEvent('download')
  await ws(page).getByRole('button', { name: 'Export Excel' }).click()
  expect((await download).suggestedFilename()).toMatch(/hazop\.xlsx$/)
})

test('the Needs attention strip: four chips with counts; needs review filters the rows', async ({ page }) => {
  const stub = await openJob(page, { devs: [flagged('d1'), flagged('d2'), dev('d3')], unassigned: [dev('d7', { nodeUuid: null })], missing: ['PFD', 'layout', 'C&E', 'process description', 'set values', 'data sheets'] })
  stub.proposals = [proposal('p1', 'pending')]
  await open(page)
  const chips = strip(page).getByRole('button')
  await expect(chips).toHaveText([/2 need review/, /1 proposal waiting/, /1 legacy row needs an owner/, /Study package: 6 missing/])
  await expect(ws(page).getByText('Needs review', { exact: true })).toHaveCount(2) // one pill per flagged row, no banner and no row bar
  const review = chips.first()
  await expect(review).toHaveAttribute('aria-pressed', 'false')
  await review.click()
  await expect(review).toHaveAttribute('aria-pressed', 'true')
  await expect(ws(page).getByText('Deviation d1')).toBeVisible()
  await expect(ws(page).getByText('Deviation d3')).toHaveCount(0)
  await ws(page).getByRole('button', { name: 'Show all rows' }).click()
  await expect(ws(page).getByText('Deviation d3')).toBeVisible()
  await expect(review).toHaveAttribute('aria-pressed', 'false')
  await chips.filter({ hasText: 'Study package: 6 missing' }).click()
  const studyPackage = page.getByRole('dialog', { name: 'Study package' })
  await expect(studyPackage).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(studyPackage).toHaveCount(0)
  await expect(ws(page)).toBeVisible()
})

test('"proposals waiting" opens Proposed by Generate; Accept, Undo and Reject', async ({ page }) => {
  const stub = await openJob(page, { devs: [dev('d1')] })
  stub.proposals = [proposal('p1', 'pending', { deletedNearby: ['Valve fails closed'] }), proposal('p2', 'pending', { change: { type: 'add_deviation', target: null, value: { parameter: 'Level', guideword: 'LOW', deviation: 'Low level', causes: [] } } })]
  await open(page)
  const section = ws(page).getByRole('region', { name: 'Proposed by Generate' })
  await expect(section.getByRole('article')).toHaveCount(0) // closed until asked for
  await strip(page).getByRole('button', { name: /2 proposals waiting/ }).click()
  await expect(section.getByRole('heading', { name: 'Proposed by Generate (2)' })).toBeVisible()
  const p1 = section.getByRole('article', { name: /Proposal: Pressure HIGH/ })
  await expect(p1).toContainText('Near a cause the team deleted earlier')
  await p1.getByRole('button', { name: /^Accept proposal/ }).click()
  await expect(ws(page).locator('tr', { hasText: 'High pressure in the tank' }).first()).toBeVisible()
  await expect(section.getByRole('heading', { name: 'Proposed by Generate (1)' })).toBeVisible()
  await section.getByText('Decided (1)').click()
  await section.getByRole('article', { name: /Proposal: Pressure HIGH/ }).getByRole('button', { name: /^Undo proposal/ }).click()
  await expect(section.getByRole('article', { name: /Proposal: Pressure HIGH/ })).toContainText('Undone')
  await section.getByRole('article', { name: /Proposal: Level LOW/ }).getByRole('button', { name: /^Reject proposal/ }).click()
  await expect(section.getByRole('heading', { name: 'Proposed by Generate (0)' })).toBeVisible()
  expect(stub.calls).toContain('POST /agent/hazop/proposals/p1/accept')
  expect(stub.calls).toContain('POST /agent/hazop/proposals/p1/undo')
  expect(stub.calls).toContain('POST /agent/hazop/proposals/p2/reject')
})

test('the legacy chip opens the reconciliation and attaches the rows', async ({ page }) => {
  const stub = await openJob(page, { devs: [dev('d1')], unassigned: [dev('d7', { nodeUuid: null, deviation: 'Old row' })] })
  await open(page)
  await expect(ws(page).getByText('Old row')).toHaveCount(0) // not in the table: the owner is not proven
  await strip(page).getByRole('button', { name: /1 legacy row needs an owner/ }).click()
  const legacy = ws(page).getByRole('region', { name: 'Legacy rows' })
  await expect(legacy).toContainText('Old row')
  await legacy.getByRole('button', { name: 'Attach 1 row to this node' }).click()
  await expect(ws(page).locator('tr', { hasText: 'Old row' })).toBeVisible()
  await expect(strip(page).getByRole('button', { name: /legacy/ })).toHaveCount(0)
  expect(stub.calls).toContain('POST /agent/hazop/studies/ws-job/nodes/N1/attach-legacy')
})

test('the grid has eight columns; Parameter is a group row, the guide word a pill; origin and risk pills', async ({ page }) => {
  await openJob(page, { devs: [full(), dev('d2', { origin: 'person', parameter: 'Pressure', guideword: 'HIGH' }), dev('d3', { origin: 'model', edited: 1, parameter: 'Pressure', guideword: 'LOW' }), dev('d4', { origin: null, parameter: 'Level', causes: [] })] })
  await open(page)
  const table = ws(page).getByRole('table')
  await expect(table.getByRole('columnheader')).toHaveText(['Deviation', 'Cause', 'Consequence', 'Safeguards', 'S', 'L', 'Risk', 'Recommendations'])
  await expect(table.locator('tr.ds-group-row')).toHaveText([/^Flow/, /^Level/, /^Pressure/]) // one group row per parameter, in the worksheet's parameter order
  await expect(table.getByLabel('Parameter')).toHaveCount(4) // still two fields in the data: the parameter is edited in the cell
  await expect(table.getByLabel('Guide word').first()).toHaveValue('NO/LESS')
  await expect(table.getByLabel('Guide word').first()).toHaveClass(/ds-gw/)
  // origin pill only where a person touched the row: Team (d2 and the cause of d1), Edited (d3); model rows and the legacy row show none
  await expect(table.getByText('Team', { exact: true })).toHaveCount(2)
  await expect(table.getByText('Edited', { exact: true })).toHaveCount(1)
  await expect(table.getByText('Model', { exact: false })).toHaveCount(0)
  await expect(table.getByText('Medium · 9', { exact: true })).toBeVisible() // band word and number
  await expect(table.getByLabel('Severity').first()).toHaveValue('3')
  await expect(table.getByText('Low-flow alarm FAL-01')).toBeVisible()
  await expect(table.getByText('Add a flow trip')).toBeVisible()
})

test('the Deviation column stays in view when the table scrolls sideways', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await openJob(page, { devs: [full()] })
  await open(page)
  const wrap = ws(page).locator('.hazop-table-wrap')
  expect(await wrap.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true)
  const cell = ws(page).getByRole('cell', { name: /No flow from the feed line/ })
  const left = (await wrap.boundingBox())!.x
  await wrap.evaluate((el) => { el.scrollLeft = 300 })
  expect(Math.abs((await cell.boundingBox())!.x - left)).toBeLessThan(2)
})

test('notes sit inside their rows and Dismiss removes one', async ({ page }) => {
  const stub = await openJob(page, { devs: [full()] })
  await open(page)
  const cell = ws(page).getByRole('cell', { name: /No flow from the feed line/ })
  await expect(cell).toContainText('Information needed: Vent set pressure')
  await expect(cell).toContainText('blocks: relief sizing')
  await cell.getByRole('button', { name: /^Dismiss Information needed: Vent set pressure/ }).click()
  await expect(ws(page).getByText('Vent set pressure')).toHaveCount(0)
  expect(stub.calls).toContain('DELETE /agent/hazop/notes/n1')
})

test('Delete shows a toast with Undo and the row returns; nothing is sent until the toast ends', async ({ page }) => {
  const stub = await openJob(page, { devs: [dev('d1'), dev('d2')] })
  await open(page)
  const menuOf = (n: number) => ws(page).getByRole('button', { name: `Actions for deviation ${n}` })
  await menuOf(1).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await expect(ws(page).getByText('Deviation d1')).toHaveCount(0)
  const toast = page.getByRole('status').filter({ hasText: 'Deleted deviation 1' })
  await expect(toast).toContainText('everything under it')
  await expect(ws(page).getByRole('button', { name: 'Export Excel' })).toBeDisabled()
  await toast.getByRole('button', { name: 'Undo' }).click()
  await expect(ws(page).getByText('Deviation d1')).toBeVisible()
  await expect(toast).toHaveCount(0)
  await expect(ws(page).getByRole('button', { name: 'Export Excel' })).toBeEnabled()
  expect(stub.deleted).toEqual([]) // no confirm dialog and no request: Undo only cancels
  await menuOf(2).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 2' }).click()
  await ws(page).getByRole('button', { name: 'Back to drawing' }).click() // leaving the worksheet ends the wait: the delete goes through
  await expect.poll(() => stub.deleted).toEqual(['deviations/d2'])
  await expect(page.getByRole('button', { name: /HAZOP worksheet/ })).toContainText('(1)')
})

test('an expired delete toast sends the delete', async ({ page }) => {
  const stub = await openJob(page, { devs: [dev('d1'), dev('d2')] })
  await open(page)
  await ws(page).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Deleted deviation 1' })).toBeVisible()
  await expect.poll(() => stub.deleted, { timeout: 15000 }).toEqual(['deviations/d1'])
  await expect(page.getByRole('status').filter({ hasText: 'Deleted deviation 1' })).toHaveCount(0)
  await expect(ws(page).getByText('Deviation d1')).toHaveCount(0)
})

test('empty worksheet: plain message, nothing needs attention', async ({ page }) => {
  await openJob(page, { devs: [] })
  await open(page)
  await expect(ws(page).getByText(/No deviations yet/)).toBeVisible()
  await expect(strip(page)).toContainText('Nothing needs attention.')
})

test('Back to drawing shows the drawing and boxes the node', async ({ page }) => {
  await openJob(page)
  await open(page)
  const drawing = page.locator('.pdfViewer .page[data-page-number="1"]')
  const mountedPage = await drawing.elementHandle()
  await expect(drawing).toBeVisible()
  await ws(page).getByRole('button', { name: 'Back to drawing' }).click()
  await expect(ws(page)).toHaveCount(0)
  expect(await mountedPage?.evaluate((pageElement) => pageElement.isConnected)).toBe(true)
  await expect(page.locator('[data-focus-overlay="node"]')).toBeVisible()
  await expect(page.locator('[data-focus-overlay="node"]')).toHaveCount(0, { timeout: 10000 }) // the box fades after a few seconds
})

test('a delete still waiting when the page is hidden (reload or close) is sent once', async ({ page }) => {
  const stub = await openJob(page, { devs: [dev('d1'), dev('d2')] })
  await open(page)
  await ws(page).getByRole('button', { name: 'Actions for deviation 2' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 2' }).click()
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')))
  await expect.poll(() => stub.deleted).toEqual(['deviations/d2'])
  await ws(page).getByRole('button', { name: 'Back to drawing' }).click()
  await open(page)
  await expect(ws(page).getByText('Deviation d1')).toBeVisible()
  expect(stub.deleted).toEqual(['deviations/d2'])
})

test('a body-portaled cause menu and Dismiss leave comment drafts to the cell text', async ({ page }) => {
  const row = full()
  row.causes[0].notes = [note('n2', { causeId: 'd1c1', kind: 'action', item: 'Check the valve' })]
  await openJob(page, { devs: [row] })
  await open(page)
  const cause = ws(page).locator('[data-anchor="causes:d1c1"]')
  const draft = page.getByRole('button', { name: /^Comment( on \d)?$/ })
  const actions = cause.getByRole('button', { name: 'Actions for cause 1.1' })
  await actions.click()
  const menu = page.getByRole('menu', { name: 'Actions for cause 1.1' })
  await expect(menu.getByRole('menuitem', { name: 'Add consequence' })).toBeVisible()
  expect(await menu.evaluate((element) => element.parentElement === document.body && getComputedStyle(element).position === 'fixed')).toBe(true)
  await expect(draft).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
  await expect(actions).toBeFocused()
  await expect(ws(page)).toBeVisible()
  await cause.getByRole('button', { name: /^Dismiss Action to verify: Check the valve/ }).click()
  await expect(cause.getByText('Check the valve')).toHaveCount(0)
  await expect(draft).toHaveCount(0)
  await cause.locator('.ws-text').click()
  await expect(draft).toBeVisible()
  await actions.click()
  await expect(menu).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
  await expect(draft).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(draft).toHaveCount(0)
  await expect(ws(page)).toBeVisible()
})

test('a refused delete restores the row and shows the failure', async ({ page }) => {
  await openJob(page, { devs: [dev('d1'), dev('d2')] })
  await page.route('**/hazop/deviations/d1', (route) => route.fulfill({ status: 409, json: { detail: 'Delete refused by the server' } }))
  await open(page)
  await ws(page).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await expect(ws(page).getByText('Deviation d1')).toHaveCount(0)
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')))
  await expect(ws(page).getByRole('alert')).toContainText('Delete refused by the server')
  await expect(ws(page).getByText('Deviation d1')).toBeVisible()

  await ws(page).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await ws(page).getByRole('button', { name: 'Back to drawing' }).click()
  await expect(page.getByRole('alert')).toContainText('Could not delete worksheet row')
  await expect(page.getByRole('button', { name: /HAZOP worksheet/ })).toContainText('(2)')
})


test('a refused delete message goes away once a later edit succeeds', async ({ page }) => {
  await openJob(page, { devs: [dev('d1'), dev('d2')] })
  await page.route('**/hazop/deviations/d1', (route) => route.request().method() === 'DELETE' ? route.fulfill({ status: 409, json: { detail: 'Delete refused by the server' } }) : route.fallback())
  await open(page)
  await ws(page).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')))
  await expect(ws(page).getByRole('alert')).toContainText('Delete refused by the server')
  await ws(page).getByLabel('Guide word').nth(1).selectOption('MORE')
  await expect(ws(page).getByRole('alert')).toHaveCount(0)
})

test('a pending delete does not run after the browser session changes', async ({ page }) => {
  const stub = await openJob(page, { devs: [dev('d1'), dev('d2')] })
  await open(page)
  await ws(page).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await expect(ws(page).getByText('Deviation d1')).toHaveCount(0)
  await page.evaluate(() => {
    localStorage.setItem('inklayer.session', 'new-session')
    window.dispatchEvent(new Event('pagehide'))
  })
  await expect(ws(page).getByText('Deviation d1')).toBeVisible()
  await expect(ws(page).getByRole('button', { name: 'Export Excel' })).toBeEnabled()
  expect(stub.deleted).toEqual([])
})
