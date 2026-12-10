import { test, expect, type Page } from '@playwright/test'
import path from 'node:path'

// Q4 viewer checks. Every /agent call is answered in memory by the stub below (the worksheet,
// summary, proposal and Generate routes), so no agent server and no file in data/ is needed.
const JOB = 'ws-job'
const NODE = { id: 'N1', nodeUuid: 'u1', label: 'Feed line', description: 'Feed to the tank', categories: [], entityIds: [], bbox: { x: 0.1, y: 0.1, width: 0.2, height: 0.2 }, routes: [] }

type Dev = ReturnType<typeof dev>
const dev = (id: string, over: Record<string, unknown> = {}) => ({
  id, studyId: JOB, nodeId: 'N1', nodeLabel: 'Feed line', nodeUuid: 'u1', parameter: 'Flow', guideword: 'NO/LESS', deviation: `Deviation ${id}`, position: Number(id.slice(1)),
  causes: [{ id: `${id}c1`, text: `Cause of ${id}`, consequences: [] as unknown[], origin: 'model' as string | null, edited: 0, notes: [] as unknown[] }],
  origin: 'model' as string | null, edited: 0, needsReview: null as string | null, needsReviewAt: null as string | null, notes: [] as unknown[], ...over,
})
const note = (id: string, over: Record<string, unknown> = {}) => ({ id, deviationId: 'd1', causeId: null, kind: 'information', item: 'Vent set pressure', blocks: '', decides: '', source: '', createdAt: '2026-12-08T09:00:00Z', ...over })
const flagged = (id: string, at: string | null = '2026-12-08T10:00:00Z') => dev(id, { needsReview: 'a review change touched this node', needsReviewAt: at })
const legacyFlagged = (id: string) => flagged(id, null) // flagged before needs_review_at existed

/** The in-memory server. `generate` picks what Generate answers. */
function stubServer(initial: Dev[]) {
  const server = {
    devs: initial,
    proposals: [] as { id: string; status: string; change: unknown; [k: string]: unknown }[],
    generate: 'busy' as 'busy' | 'propose',
    calls: [] as string[],
    clears: [] as unknown[], // bodies the clear route received
  }
  const nodeDocument = { pages: [{ pageIndex: 0, nodes: [NODE] }] }
  const review = { questions: [], items: [], batches: [], cards: [], log: [], effectiveNodes: nodeDocument, nodeIds: {}, openCount: 0, answeredCount: 0 }
  const handler = async (route: import('@playwright/test').Route) => {
    const request = route.request()
    const url = new URL(request.url())
    const p = url.pathname
    const method = request.method()
    server.calls.push(`${method} ${p}${url.search}`)
    if (p === '/agent/harness/run') return route.fulfill({ contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'result', jobId: JOB, message: 'Harness complete' }) + '\n' })
    if (p.endsWith('/review')) return route.fulfill({ json: review })
    if (p.endsWith('/entities')) return route.fulfill({ json: [] })
    if (p.endsWith('/review/estimate')) return route.fulfill({ json: { tokens: 0, usd: 0, items: [] } })
    if (p.endsWith('/summary')) {
      const rows = url.searchParams.get('needsReview') ? server.devs.filter((d) => d.needsReview) : server.devs
      return route.fulfill({ json: rows.length ? { N1: rows.length } : {} })
    }
    if (p.endsWith('/worksheet/unassigned')) return route.fulfill({ json: [] })
    if (p.endsWith('/worksheet')) return route.fulfill({ json: server.devs })
    if (p.endsWith('/needs-review/clear')) { // worksheets.py clear_needs_review: seenAt is required, nodeUuid must be the node's
      const body = request.postDataJSON() ?? {}
      server.clears.push(body)
      if (typeof body.seenAt !== 'string') return route.fulfill({ status: 422, json: { detail: [{ msg: 'Field required' }] } })
      if (body.nodeUuid !== NODE.nodeUuid) return route.fulfill({ status: 409, json: { detail: 'The node changed while this worksheet was open.' } })
      server.devs.filter((d) => d.needsReview && (!d.needsReviewAt || d.needsReviewAt <= body.seenAt)).forEach((d) => Object.assign(d, { needsReview: null, needsReviewAt: null }))
      return route.fulfill({ json: server.devs })
    }
    const patch = p.match(/\/hazop\/deviations\/(d\d+)$/)
    if (patch && method === 'PATCH') {
      const d = server.devs.find((x) => x.id === patch[1])!
      Object.assign(d, request.postDataJSON(), { edited: 1, origin: d.origin ?? 'person', needsReview: null, needsReviewAt: null })
      return route.fulfill({ json: d })
    }
    const dismiss = p.match(/\/hazop\/notes\/(n\d+)$/)
    if (dismiss && method === 'DELETE') {
      const d = server.devs.find((x) => [x, ...x.causes].some((r) => r.notes.some((n) => (n as { id: string }).id === dismiss[1])))!
      for (const r of [d, ...d.causes]) r.notes = r.notes.filter((n) => (n as { id: string }).id !== dismiss[1])
      Object.assign(d, { edited: 1, needsReview: null, needsReviewAt: null }) // dismissing counts as an edit of the row
      return route.fulfill({ json: d })
    }
    if (p.endsWith('/generate')) {
      if (server.generate === 'busy') return route.fulfill({ status: 423, json: { detail: 'This node is already generating' } })
      server.proposals = [{
        id: 'p1', nodeId: 'N1', nodeUuid: 'u1', status: 'pending', deletedNearby: ['Valve fails closed'],
        change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: 'High pressure in the tank', causes: [{ text: 'Blocked vent', consequences: [{ text: 'Tank overpressure' }] }] } },
      }]
      return route.fulfill({ json: { deviations: server.devs, added: 0, skipped: 0, causesAdded: 0, rowsExtended: 0, warnings: [], notes: '', proposedRows: 1, proposedCauses: 0, suppressed: 0, notesAttached: 0 } })
    }
    if (p.endsWith('/proposals')) return route.fulfill({ json: server.proposals })
    const decision = p.match(/\/proposals\/(p\d+)\/(accept|reject|undo)$/)
    if (decision) {
      if (!request.postDataJSON()?.user?.id) return route.fulfill({ status: 422, json: { detail: [{ msg: 'Field required' }] } })
      const proposal = server.proposals.find((x) => x.id === decision[1])!
      const [needs, becomes] = { accept: ['pending', 'accepted'], reject: ['pending', 'rejected'], undo: ['accepted', 'undone'] }[decision[2]]! // worksheets.py _DECISIONS
      if (proposal.status !== becomes) {
        if (proposal.status !== needs) return route.fulfill({ status: 409, json: { detail: `This proposal is ${proposal.status}, so it cannot be ${becomes}.` } })
        proposal.status = becomes
      }
      if (decision[2] === 'accept') server.devs.push(dev('d9', { parameter: 'Pressure', guideword: 'HIGH', deviation: 'High pressure in the tank' }))
      return route.fulfill({ json: { proposal, deviation: null } })
    }
    return route.fulfill({ status: 404, json: { detail: 'fixture' } })
  }
  return { server, handler }
}

/** Opens the viewer on a harness job whose only node is "Feed line". */
async function open(page: Page, initial: Dev[]) {
  const stub = stubServer(initial)
  await page.route('**/agent/**', stub.handler)
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 120000 })
  await page.locator('input[type=file]').first().setInputFiles(path.resolve('agent/tests/fixtures/pid-sample.pdf'))
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 60000 }) // a loading overlay covers the toolbar until then
  await page.getByRole('button', { name: 'Run settings' }).click()
  await page.getByRole('radio', { name: /Harness/ }).check()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Run analysis', exact: true }).click()
  await page.getByRole('tab', { name: 'Chat' }).click() // the node cards, with the worksheet button, sit in the Chat tab
  return stub
}

const worksheetButton = (page: Page) => page.getByRole('button', { name: /HAZOP worksheet/ })
const sheet = (page: Page) => page.getByRole('region', { name: /HAZOP worksheet for Feed line/ })
const more = (page: Page) => sheet(page).getByRole('button', { name: 'More worksheet actions' })
/** The proposals section starts closed (the strip chip or the heading opens it). */
const openProposals = (page: Page) => sheet(page).getByRole('heading', { name: /^Proposed by Generate/ }).click()

test('a flagged row shows its badge, and the node card in the sidebar shows the count', async ({ page }) => {
  await open(page, [flagged('d1'), dev('d2')])
  await expect(worksheetButton(page)).toContainText('1 needs review')
  await worksheetButton(page).click()
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveCount(1)
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveAttribute('title', 'a review change touched this node')
  await expect(sheet(page).getByRole('group', { name: 'What needs attention' }).getByRole('button', { name: /1 needs review/ })).toBeVisible()
})

test('editing a row clears that row only', async ({ page }) => {
  await open(page, [flagged('d1'), flagged('d2')])
  await expect(worksheetButton(page)).toContainText('2 need review')
  await worksheetButton(page).click()
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveCount(2)
  await sheet(page).getByText('Deviation d1').click()
  await sheet(page).getByLabel('Describe the deviation').fill('Edited by a person')
  await page.keyboard.press('Control+Enter')
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveCount(1)
  await expect(sheet(page).getByText('Deviation d2')).toBeVisible()
  await expect(worksheetButton(page)).toContainText('1 needs review') // the sidebar follows without a reload
})

test('Mark node reviewed clears the whole node', async ({ page }) => {
  const { server } = await open(page, [flagged('d1'), flagged('d2', '2026-12-08T11:00:00Z')])
  page.on('dialog', (d) => void d.accept())
  await worksheetButton(page).click()
  await more(page).click()
  await sheet(page).getByRole('menuitem', { name: /Mark node reviewed \(2\)/ }).click()
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveCount(0)
  await more(page).click()
  await expect(sheet(page).getByRole('menuitem', { name: /Mark node reviewed/ })).toHaveCount(0)
  await expect(worksheetButton(page)).not.toContainText('need')
  expect(server.calls).toContain(`POST /agent/hazop/studies/${JOB}/nodes/N1/needs-review/clear`)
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
  const { server } = await open(page, [{ ...flagged('d1'), notes: [note('n1'), note('n3', { kind: 'action', item: 'Check the drain' })] }, flagged('d2')])
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: /^Dismiss Information needed: Vent set pressure/ }).click()
  await expect(sheet(page).getByText('Vent set pressure')).toHaveCount(0)
  await expect(sheet(page).getByText('Check the drain')).toBeVisible() // the other note stays
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveCount(1) // d1 cleared, d2 still flagged
  expect(server.calls).toContain('DELETE /agent/hazop/notes/n1')
})

test('an undone proposal sits in Decided, and stale and unchecked cards say why', async ({ page }) => {
  const { server } = await open(page, [dev('d1')])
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
  await expect(sheet(page).getByRole('heading', { name: 'Proposed by Generate (1)' })).toBeVisible()
  await openProposals(page)
  await expect(sheet(page).getByRole('article', { name: /Card p1/ })).toContainText('Not checked against existing rows')
  await sheet(page).getByText('Decided (2)').click()
  await expect(sheet(page).getByRole('article', { name: /Card p2/ })).toContainText('Undone')
  await expect(sheet(page).getByRole('article', { name: /Card p2/ })).toContainText('by Asha')
  await expect(sheet(page).getByRole('article', { name: /Card p3/ })).toContainText('Out of date: node changed by review')
})

test('a busy Generate shows a calm note, then a proposal is accepted and its row appears', async ({ page }) => {
  const { server } = await open(page, [dev('d1')])
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: 'Generate missing rows' }).click()
  await expect(sheet(page).getByRole('status')).toContainText('already running')
  await expect(sheet(page).getByRole('button', { name: 'Check again' })).toBeVisible()
  await sheet(page).getByRole('button', { name: 'Check again' }).click()
  await expect(sheet(page).getByRole('status')).toHaveCount(0)

  server.generate = 'propose'
  await sheet(page).getByRole('button', { name: 'Generate missing rows' }).click()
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
  const { server } = await open(page, [legacyFlagged('d1'), flagged('d2', null)])
  page.on('dialog', (d) => void d.accept())
  await worksheetButton(page).click()
  await more(page).click()
  await sheet(page).getByRole('menuitem', { name: /Mark node reviewed \(2\)/ }).click()
  await expect(sheet(page).getByText('Needs review', { exact: true })).toHaveCount(0)
  expect(server.clears).toHaveLength(1)
  expect(typeof (server.clears[0] as { seenAt: unknown }).seenAt).toBe('string')
  expect(server.clears[0]).toMatchObject({ nodeUuid: 'u1' })
})

test('Undo shows only on accepted cards; a rejected card has no buttons', async ({ page }) => {
  const { server } = await open(page, [dev('d1')])
  const card = (id: string, status: string) => ({
    id, nodeId: 'N1', nodeUuid: 'u1', status, staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
    change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: `Card ${id}`, causes: [] } },
  })
  server.proposals = [card('p1', 'accepted'), card('p2', 'rejected')]
  await worksheetButton(page).click()
  await openProposals(page)
  await sheet(page).getByText('Decided (2)').click()
  await expect(sheet(page).getByRole('article', { name: /Card p2/ }).getByRole('button')).toHaveCount(0)
  await expect(sheet(page).getByRole('article', { name: /Card p1/ }).getByRole('button')).toHaveCount(1)
  await sheet(page).getByRole('article', { name: /Card p1/ }).getByRole('button', { name: /^Undo proposal/ }).click()
  await expect(sheet(page).getByRole('article', { name: /Card p1/ })).toContainText('Undone')
  await expect(sheet(page).getByRole('article', { name: /Card p1/ }).getByRole('button')).toHaveCount(0)
  expect(server.calls).toContain('POST /agent/hazop/proposals/p1/undo')
})

test('an add_cause card names the deviation it goes under', async ({ page }) => {
  const { server } = await open(page, [dev('d1')])
  server.proposals = [{
    id: 'p1', nodeId: 'N1', nodeUuid: 'u1', status: 'pending', staleReason: null, unchecked: false, decidedBy: null, deletedNearby: [],
    change: { type: 'add_cause', target: 'd1', value: { text: 'Pump trips', consequences: [{ text: 'No flow' }] } }, // the server sends the deviation id as a plain string
  }]
  await worksheetButton(page).click()
  await sheet(page).getByRole('button', { name: /1 proposal waiting/ }).click()
  const card = sheet(page).getByRole('article', { name: 'Proposal: cause under deviation 1 (Deviation d1): Pump trips' })
  await expect(card).toContainText('cause under deviation 1 (Deviation d1): Pump trips')
})
