// The user's five review scenarios plus the Harness/Workflow selector, against the real viewer and
// agent server. Fix-up replies are recorded (REVIEW_REPLAY_DIR), the harness is a stub that replays
// the saved DG-004 run (HARNESS_COMMAND); see e2e/env.ts and e2e/setup_fixtures.py.
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { manifest, REPO, type Manifest } from './env'

const SCRIPT = JSON.parse(fs.readFileSync(path.join(REPO, 'e2e', 'script.json'), 'utf-8'))
const AGENT = 'http://127.0.0.1:4002/agent'
const USER = { id: 'local-reviewer', name: 'Reviewer' }

interface Item { id: string; status: string; tries: number; entityIds: string[] }
interface Batch { id: string; itemIds: string[]; status: string; cardIds: string[] }

let m: Manifest // read in beforeAll: global setup writes it after the spec files are loaded
test.describe.configure({ mode: 'serial' })
test.beforeAll(() => {
  m = manifest()
})
test.beforeEach(() => {
  test.skip(!!m.skip, m.skip) // reason: data/ (the saved DG-004 run) is not in git; constraints say skip, never fail
})

const accordion = (page: Page) => page.getByRole('region', { name: 'Open questions' })

/** Opens drawing.pdf with `job` as its remembered harness job (localStorage `harnessJob:<pdf study id>`). */
async function openJob(page: Page, job: string | null) {
  if (job) await page.addInitScript(([k, v]) => localStorage.setItem(k, v), [`harnessJob:${m.pdfStudyId}`, job])
  await page.goto('/', { timeout: 120000 }) // a cold Vite start can take over 30 s
  await page.locator('input[type=file]').first().setInputFiles(m.pdfPath) // file name: drawing.pdf
  if (job) await expect(accordion(page)).toBeVisible({ timeout: 120000 })
}

async function getReview(request: APIRequestContext, job: string) {
  const res = await request.get(`${AGENT}/jobs/${job}/review`)
  expect(res.ok()).toBe(true)
  return (await res.json()) as { items: Item[]; batches: Batch[]; cards: { id: string; itemId: string; status: string }[]; openCount: number }
}

/** Types an answer into a row and waits until the server has it (the row saves on blur). */
async function answer(page: Page, id: string, text: string) {
  const box = accordion(page).getByLabel(`Answer to ${id}`)
  const title = page.getByText(new RegExp(`^${id} · `))
  const row = accordion(page).locator('.review-row').filter({has: title})
  if ((await row.getAttribute('open')) === null) await row.locator('summary').click()
  if (!(await box.isVisible())) await row.getByRole('radio', {name: 'Other', exact: true}).check()
  await box.fill(text)
  const saved = page.waitForResponse((r) => r.url().endsWith(`/review/items/${id}`) && r.request().method() === 'PUT')
  await box.blur()
  expect((await saved).ok()).toBe(true)
}

const sendButton = (page: Page) => accordion(page).getByRole('button', { name: /Send answers/ })
const cardHeading = (page: Page, type: string, item: string, status = 'pending') =>
  page.getByRole('button', { name: `${type} · ${item} · ${status}` })

/** "Comment on selection": draws the scripted rectangle with InkLayer's rectangle tool on page 1. */
async function drawSelection(page: Page, count: number) {
  await expect(page.getByText(/Loaded \d+ nodes? from the harness run/)).toBeVisible({ timeout: 120000 }) // page size known
  await page.getByRole('button', { name: 'Comment on selection' }).click()
  const rectangle = page.getByRole('button', { name: 'Rectangle' })
  const r = m.commentRect
  // A viewer remount (nodes painted, row focus) resets InkLayer's tool, so retry until the selection lands.
  for (let attempt = 0; attempt < 4; attempt++) {
    await rectangle.click()
    await expect(rectangle).toHaveClass(/rt-variant-soft/) // InkLayer's "active tool" style
    const box = (await page.getByRole('region', { name: /Page/ }).locator('.konvajs-content').boundingBox())!
    const at = (fx: number, fy: number) => [box.x + fx * box.width, box.y + fy * box.height] as const
    await page.mouse.move(...at(r.x, r.y))
    await page.mouse.down()
    await page.mouse.move(...at(r.x + r.width / 2, r.y + r.height / 2), { steps: 10 })
    await page.mouse.move(...at(r.x + r.width, r.y + r.height), { steps: 10 })
    await page.mouse.up()
    try {
      await expect(page.getByText(`${count} items selected`)).toBeVisible({ timeout: 5000 })
      return
    } catch {
      /* the tool was reset under the drag: try again */
    }
  }
  throw new Error('the rectangle selection never registered')
}

test('1. happy path: answer, pinned comment, estimate, send', async ({ page }) => {
  test.setTimeout(300000)
  const s1 = SCRIPT.scenario1
  await openJob(page, m.jobA)
  await answer(page, 'D1', s1.answers.D1)

  await drawSelection(page, m.commentEntityIds.length)
  await page.getByLabel('Comment on the selected items').fill(s1.comment)
  const added = page.waitForResponse((r) => r.url().endsWith('/review/items') && r.request().method() === 'POST')
  await page.getByRole('button', { name: 'Add comment' }).click()
  const comment = (await (await added).json()) as Item
  // The recorded reply is keyed by these ids (setup_fixtures.comment_rect mirrors src/lib/selection.ts).
  expect(comment.entityIds.slice().sort()).toEqual(m.commentEntityIds)
  await expect(accordion(page).getByText(/^C1 · Your comment on 8 items/)).toBeVisible()

  await expect(sendButton(page)).toHaveText(/Send answers \(est\. \$\d+\.\d{2}\)/, { timeout: 15000 })
  await sendButton(page).click()
  await expect(page.getByText(/^Sent 2 answers/)).toBeVisible()
  await expect(page.getByText('Done. 2 changes to review, 0 unresolved.')).toBeVisible({ timeout: 60000 })
  await expect(cardHeading(page, 'add interlock', 'D1')).toBeVisible()
  await expect(cardHeading(page, 'add flag', 'C1')).toBeVisible()

  const review = await getReview(page.request, m.jobA)
  for (const id of ['D1', 'C1']) expect(review.items.find((i) => i.id === id)).toMatchObject({ status: 'sent', tries: 1 })
})

test('2. no open questions: nothing to send', async ({ page }) => {
  test.setTimeout(180000)
  const sends: string[] = []
  page.on('request', (r) => {
    if (r.url().includes('/review/send')) sends.push(r.url())
  })
  await openJob(page, m.jobDone)
  await expect(accordion(page).getByText('No open questions', { exact: true })).toBeVisible()
  await expect(page.getByText('The review is complete: no open questions.')).toBeVisible()
  await expect(sendButton(page)).toHaveCount(0)
  await page.waitForResponse((r) => r.url().endsWith('/review/estimate'), { timeout: 15000 }) // the viewer has settled
  expect(sends).toEqual([])
  expect((await getReview(page.request, m.jobDone)).batches).toEqual([])
})

test('3. all answered: cards, red/blue preview, accept and reject', async ({ page }) => {
  test.setTimeout(600000)
  const s3 = SCRIPT.scenario3
  await openJob(page, m.jobB)
  const items = (await getReview(page.request, m.jobB)).items
  expect(items.length).toBeGreaterThan(40)
  for (const item of items) await answer(page, item.id, s3.answers[item.id] ?? s3.defaultAnswer)
  await expect(accordion(page).getByLabel('Answered', { exact: true })).toHaveCount(items.length)
  await expect(accordion(page).getByLabel('Not answered')).toHaveCount(0)
  await expect(accordion(page).getByText(`${items.length} of ${items.length} answered`)).toBeVisible()

  await sendButton(page).click()
  await expect(page.getByText('Done. 2 changes to review, 0 unresolved.')).toBeVisible({ timeout: 120000 })
  const rejected = cardHeading(page, 'add flag', s3.rejectItem)
  const accepted = cardHeading(page, 'set node value', s3.acceptItem)
  await expect(rejected).toBeVisible()
  await expect(accepted).toBeVisible()

  // Click a card: the crop shows the item red dashed (before) and blue (after).
  await rejected.click()
  const marks = page.getByLabel('Affected items')
  await expect(page.getByRole('img', { name: 'Affected drawing area' })).toBeVisible()
  await expect(marks.locator('rect[stroke="#ff5a52"][stroke-dasharray]')).not.toHaveCount(0)
  await expect(marks.locator('rect[stroke="#3d8bff"]:not([stroke-dasharray])')).not.toHaveCount(0)
  await expect(page.getByText('Red dashed: before or removed. Blue: after or added.', { exact: false })).toBeVisible()
  await expect(page.getByText('Proposed', { exact: true })).toBeVisible()

  const nodeList = page.locator('.node-list') // the painted node cards; no accessible name of their own
  await expect(nodeList).toHaveCount(1)
  await nodeList.evaluate((el) => el.setAttribute('data-e2e-before', ''))
  await expect(nodeList.getByText(s3.newIntent)).toHaveCount(0)

  await page.getByRole('article').filter({ has: rejected }).getByRole('button', { name: 'Reject' }).click()
  await expect(cardHeading(page, 'add flag', s3.rejectItem, 'rejected')).toBeVisible()

  await accepted.click()
  const acceptButton = page.getByRole('article').filter({ has: page.getByRole('button', { name: `set node value · ${s3.acceptItem} · pending` }) }).getByRole('button', { name: 'Accept' })
  await expect(acceptButton).toBeEnabled({ timeout: 30000 }) // after the preview loads
  await acceptButton.click()
  await expect(cardHeading(page, 'set node value', s3.acceptItem, 'accepted')).toBeVisible({ timeout: 60000 })

  // The node display repaints from the effective result: a new node list, with the accepted intent.
  await expect(page.locator('.node-list[data-e2e-before]')).toHaveCount(0)
  await expect(nodeList.getByText(s3.newIntent)).toBeVisible()
  await expect(page.getByText(/^Review decisions: 1 accepted, 1 rejected; \d+ items still open\.$/)).toBeVisible()
})

test('4. stream break: the server finishes, the reload shows the cards, a resend is free', async ({ page, context }) => {
  test.setTimeout(300000)
  const [id, text] = Object.entries(SCRIPT.scenario4.answers)[0] as [string, string]
  await openJob(page, m.jobA)
  await answer(page, id, text)
  await expect(sendButton(page)).toBeEnabled()
  const closed = page.waitForEvent('close')
  page.on('request', (r) => {
    if (r.url().includes('/review/send')) void page.close()
  })
  await sendButton(page).click()
  await closed

  let batch: Batch | undefined
  await expect
    .poll(async () => (batch = (await getReview(context.request, m.jobA)).batches.find((b) => b.itemIds.includes(id)))?.status, { timeout: 60000 })
    .toBe('done')

  const again = await context.newPage() // same browser storage: the viewer also resends its saved batch id
  await openJob(again, m.jobA)
  await expect(cardHeading(again, 'add flag', id)).toBeVisible()
  await expect(again.getByText('Recovered the review: 1 changes to review.')).toBeVisible()

  const res = await again.request.post(`${AGENT}/jobs/${m.jobA}/review/send`, { data: { batchId: batch!.id, user: USER } })
  expect(res.ok()).toBe(true)
  const events = (await res.text()).trim().split('\n').map((l) => JSON.parse(l))
  expect(events.map((e) => e.type)).toEqual(['started', 'done'])
  expect(events[1].batch).toMatchObject({ id: batch!.id, status: 'done', cardIds: batch!.cardIds })
  expect((await getReview(again.request, m.jobA)).items.find((i) => i.id === id)).toMatchObject({ tries: 1, status: 'sent' })
})

test('5. a 4th answer: three unresolved tries lock the item, then edit by hand', async ({ page }) => {
  test.setTimeout(300000)
  const { item: id, tries } = SCRIPT.scenario5 as { item: string; tries: string[] }
  await openJob(page, m.jobA)
  for (const [n, text] of tries.entries()) {
    await answer(page, id, text)
    await sendButton(page).click()
    await expect(page.getByText('Done. 1 changes to review, 1 unresolved.')).toHaveCount(n + 1, { timeout: 60000 })
    await expect.poll(async () => (await getReview(page.request, m.jobA)).items.find((i) => i.id === id)?.tries).toBe(n + 1)
  }
  expect((await getReview(page.request, m.jobA)).items.find((i) => i.id === id)).toMatchObject({ status: 'locked', tries: 3 })

  const row = accordion(page).getByRole('group').filter({ hasText: `${id} · ` })
  if (!(await row.getByText('3 of 3 tries used').isVisible())) await accordion(page).getByText(new RegExp(`^${id} · `)).click()
  await expect(row.getByText('3 of 3 tries used')).toBeVisible()
  await expect(accordion(page).getByLabel(`Answer to ${id}`)).toHaveCount(0)
  await expect(sendButton(page)).toBeDisabled()
  const refused = await page.request.post(`${AGENT}/jobs/${m.jobA}/review/send`, { data: { batchId: 'e2e-4th-send', user: USER } })
  expect(refused.status()).toBe(409)

  await row.getByRole('button', { name: 'Edit by hand' }).click()
  await expect(page.getByText(`Manual change · ${id}`)).toBeVisible()
  await page.getByLabel('Change type').selectOption('add_flag')
  await page.getByLabel('Value').fill('Two FA-005 arrestors, on TK-03 and TK-04')
  await page.getByRole('button', { name: 'Create change card' }).click()
  await expect(cardHeading(page, 'add flag', id)).toBeVisible()
  const review = await getReview(page.request, m.jobA)
  expect(review.cards.find((c) => c.id === 'manual-1')).toMatchObject({ itemId: id, status: 'pending' })
})

test('6a. selector: Harness runs the stub and opens the new job', async ({ page }) => {
  test.setTimeout(300000)
  await openJob(page, null)
  await page.getByLabel('Run mode').selectOption('harness')
  const run = page.waitForResponse((r) => r.url().includes('/agent/harness/run'))
  await page.getByRole('button', { name: 'Run HAZOP pipeline' }).click()
  await expect(page.getByText('Starting the harness run…')).toBeVisible()
  const events = (await (await run).text()).trim().split('\n').map((l) => JSON.parse(l))
  expect(events[0].type).toBe('started')
  expect(events.filter((e) => e.type === 'progress').length).toBeGreaterThan(0)
  const result = events.at(-1)
  expect(result.type).toBe('result')
  expect(result.jobId).toMatch(new RegExp(`^${m.pdfStudyId}-h\\d{8}t\\d{6}z$`))
  expect([m.jobA, m.jobB, m.jobDone]).not.toContain(result.jobId)
  await expect(accordion(page)).toBeVisible({ timeout: 120000 })
  await expect(page.getByText(/^D1 · What does interlock I-01 do\?/)).toBeVisible()
  expect(await page.evaluate((k) => localStorage.getItem(k), `harnessJob:${m.pdfStudyId}`)).toBe(result.jobId)
})

test('6b. selector: Workflow calls /agent/run (fulfilled in the browser)', async ({ page }) => {
  test.setTimeout(180000)
  const calls: string[] = []
  // Never reaches the server: the real workflow would run the paid pipeline.
  await page.route((u) => u.pathname === '/agent/run', (route) => {
    calls.push(route.request().url())
    return route.fulfill({
      contentType: 'application/x-ndjson',
      body: JSON.stringify({ type: 'result', jobId: m.pdfStudyId, fileName: 'drawing.pdf', consolidated: false, document: { pages: [] }, issues: [], validation: [] }) + '\n',
    })
  })
  await openJob(page, null)
  await expect(page.getByLabel('Run mode')).toHaveValue('workflow')
  await page.getByRole('button', { name: 'Run HAZOP pipeline' }).click()
  await expect(page.getByText(/loaded, but it has no nodes to paint/)).toBeVisible({ timeout: 30000 })
  expect(calls).toHaveLength(1)
  expect(new URL(calls[0]).searchParams.get('fileName')).toBe('drawing.pdf')
})
