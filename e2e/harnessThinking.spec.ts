import { createHash } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'
import { mockAgent, PDF, seedSession, type Role } from './mockAgent'
import { geometry } from './viewportZoomHelpers'

// A harness run reads as one "Reasoning" card: the agent's steps and zoom points in order, folded once it has ended.
const HJOB = 'plant-0123456789ab-h1'
const HARNESS_PDF_ID = `harness-${createHash('sha256').update(PDF).digest('hex').slice(0, 12)}` // what studyIdFor gives the Recent harness.pdf
const progress = (message: string, elapsedS: number, costUsd: number) => ({ type: 'progress', message, elapsedS, costUsd })
const CREDITS = "OpenAIRateLimitError: Error code: 429 - {'error': {'message': 'You have no credits remaining.', 'code': 'credit_balance_exhausted'}}"
const started = { type: 'started', runId: 'run-1' }
const finished = (answer = '') => ({ type: 'result', jobId: HJOB, message: 'Harness complete', answer })
const cancelled = { type: 'cancelled', runId: 'run-1' }

const step = (id: string, order: number, heading: string, text = 'text') =>
  ({ type: 'step', id, order, heading, text, source: 'reasoning', agent: 'main', notable: false, elapsedS: 5 })
const zoom = (id: string, order: number, region: string | null = 'inlet', bbox = [0.4, 0.4, 0.2, 0.2]) => ({
  type: 'zoom', id, order, label: id, region, page: 0, bbox, box: [bbox[0], bbox[1], bbox[0] + bbox[2], bbox[1] + bbox[3]], dpi: 190, image: null, agent: 'main', elapsedS: 6,
})

const viewerPage = '.pdfViewer .page[data-page-number="1"][data-loaded]'
async function openHarnessPdf(page: Page) {
  await page.goto('/viewer')
  await page.getByRole('button', { name: /harness\.pdf/ }).click()
  await expect(page.locator(viewerPage)).toBeVisible({ timeout: 20_000 }) // the run needs the PDF
}
async function startHarness(page: Page) {
  await page.getByRole('button', { name: 'Run options' }).click()
  await page.getByRole('menuitem', { name: /Harness run \(paid\)/ }).click()
  await page.getByRole('tab', { name: /^Chat/ }).click()
}
/** The run's stream arrives whole, then ends. */
async function runHarness(page: Page, harnessEvents: object[]) {
  const mock = await mockAgent(page, 'admin', [], { harness: true, harnessEvents })
  await seedSession(page, 'admin')
  await openHarnessPdf(page)
  await startHarness(page)
  return mock
}

type Feed = { push: (event: object) => void; end: () => void }
declare global { interface Window { __feed?: Feed } }
/** The run's stream stays open: the test pushes each event itself. (Playwright cannot stream a mocked response.) */
async function liveHarness(page: Page, harnessEvents: object[] = []) {
  const mock = await mockAgent(page, 'admin', [], { harness: true, harnessEvents })
  await seedSession(page, 'admin')
  await page.addInitScript(() => {
    const real = window.fetch.bind(window)
    window.fetch = (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (!url.includes('/harness/run?')) return real(input, init)
      let controller!: ReadableStreamDefaultController<Uint8Array>
      const body = new ReadableStream<Uint8Array>({ start: (c) => { controller = c } })
      window.__feed = { push: (event) => controller.enqueue(new TextEncoder().encode(JSON.stringify(event) + '\n')), end: () => controller.close() }
      return Promise.resolve(new Response(body, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } }))
    }
  })
  await openHarnessPdf(page)
  await startHarness(page)
  const fit = await fitWidth(page)
  await expect.poll(() => page.evaluate(() => !!window.__feed)).toBe(true)
  const push = (...events: object[]) => page.evaluate((list) => list.forEach((e) => window.__feed!.push(e)), events)
  return { ...mock, push, fit, end: () => page.evaluate(() => window.__feed!.end()) }
}

/** The page's width when the whole sheet fits the viewer (the viewer opens at its own default size, which is not that). */
const fitWidth = (page: Page) => page.evaluate(() => {
  const p = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')!
  const c = p.parentElement!.parentElement!
  return p.clientWidth * Math.min((c.clientWidth - 40) / p.clientWidth, (c.clientHeight - 5) / p.clientHeight)
})
const card = (page: Page) => page.locator('section.reasoning')
const head = (page: Page) => card(page).getByRole('button', { name: /^Reasoning/ })
const meta = (page: Page) => card(page).locator('.reasoning-title small')
const chip = (page: Page, label: string) => card(page).getByRole('button', { name: label, exact: true })
const zoomLabel = (page: Page) => page.locator('.ds-zoom-label')
const pageWidth = async (page: Page) => (await geometry(page).catch(() => null))?.page.w ?? NaN // NaN while the viewer is being rebuilt
const expectFitted = (page: Page, fit: number) => expect.poll(() => pageWidth(page)).toBeGreaterThan(fit * 0.9).then(() => expect.poll(() => pageWidth(page)).toBeLessThan(fit * 1.05))
const reopen = async (page: Page) => { await expect(meta(page)).not.toContainText('Working'); if ((await head(page).getAttribute('aria-expanded')) !== 'true') await head(page).click() }

test('steps and zoom groups sit in the order the agent produced them, whatever order they arrived in', async ({ page }) => {
  await runHarness(page, [
    started,
    step('s2', 4, 'Reading the relief valve tags'),
    zoom('z1', 2),
    zoom('z2', 3),
    step('s1', 1, 'Checking the pump discharge header'),
    zoom('z3', 5, 'outlet'),
    zoom('z4', 6, null),
    finished('All read.'),
  ])
  await reopen(page)
  const rows = card(page).locator('.reasoning-timeline > li')
  await expect(rows).toHaveCount(5)
  await expect(rows.nth(0)).toContainText('1. Checking the pump discharge header')
  await expect(rows.nth(1)).toContainText('Zoomed into inlet')
  await expect(rows.nth(1).getByRole('button')).toHaveText(['z1', 'z2']) // consecutive zooms of one region are one group
  await expect(rows.nth(2)).toContainText('2. Reading the relief valve tags')
  await expect(rows.nth(3)).toContainText('Zoomed into outlet')
  await expect(rows.nth(4)).toContainText('Zoomed into the drawing')
  await expect(page.locator('.chat-zoom')).toHaveCount(0) // no separate bubbles
})

test('the meta line pluralises steps and zoom points', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'One'), zoom('z1', 2), finished()])
  await expect(meta(page)).toHaveText('Done · 1 step · 1 zoom point')
})

test('a run with no steps or zooms says 0 of each', async ({ page }) => {
  await runHarness(page, [started, progress('tool: ls', 5, 0.01), finished()])
  await expect(meta(page)).toHaveText('Done · 0 steps · 0 zoom points')
})

test('done: the card folds to its header, shows the answer and the cost line, and reopens with every chip', async ({ page }) => {
  await runHarness(page, [
    started,
    progress('tool: execute python kit/render.py 0 0 1 1', 46, 0.05),
    step('s1', 1, 'Checking the pump discharge header', 'The header leaves P-101 through a check valve.'),
    zoom('z1', 2),
    zoom('z2', 3, 'outlet'),
    progress('tool: read_file scratch/whole.png', 98, 0.09),
    finished('Two nozzles read: <b>N1</b> and N2.'),
  ])
  await expect(card(page)).toHaveCount(1)
  await expect(head(page)).toHaveAttribute('aria-expanded', 'false')
  await expect(meta(page)).toHaveText('Done · 1 step · 2 zoom points')
  await expect(card(page).locator('.reasoning-timeline')).toBeHidden()
  await expect(card(page).locator('.reasoning-foot')).toContainText('Two nozzles read: <b>N1</b> and N2.') // plain text, never HTML
  await expect(page.getByTestId('run-cost')).toHaveText('Worked for 1m 38s, $0.09')
  await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toHaveCount(0)
  await head(page).click()
  await expect(head(page)).toHaveAttribute('aria-expanded', 'true')
  await expect(card(page).locator('.reasoning-chips button')).toHaveText(['z1', 'z2'])
  await expect(card(page).locator('.reasoning-timeline')).toHaveAttribute('aria-live', 'polite')
  await expect(chip(page, 'z1')).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByText(/tool:/)).toHaveCount(0) // progress lines are not shown
  await expect(page.locator('.chat-bubble-folded')).toHaveCount(0)
})

test('a step opens to its full text, which is text and never HTML', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'Region loading box finished', 'Full report: <b>three</b> nozzles found.'), finished()])
  await reopen(page)
  await expect(card(page).getByText('Full report: <b>three</b> nozzles found.')).toBeHidden()
  await card(page).locator('summary').click()
  await expect(card(page).getByText('Full report: <b>three</b> nozzles found.')).toBeVisible()
  await expect(card(page).locator('p b')).toHaveCount(0)
})

test('running: the card is open, the footer shows the latest step with a Stop button for admins', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, step('s1', 1, 'First heading'), step('s2', 2, 'Second heading'), zoom('z1', 3))
  await expect(head(page)).toHaveAttribute('aria-expanded', 'true')
  await expect(meta(page)).toHaveText('Working · 2 steps · 1 zoom point')
  await expect(card(page).locator('.reasoning-live span')).toHaveText('Second heading')
  await expect(card(page).locator('.reasoning-timeline li')).toHaveCount(3)
  await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
  await expect(page.getByTestId('run-cost')).toHaveCount(0)
  await run.push(finished('Done reading.'))
  await run.end()
  await expect(head(page)).toHaveAttribute('aria-expanded', 'false') // folds when the run ends
  await expect(meta(page)).toHaveText('Done · 2 steps · 1 zoom point')
  await expect(card(page).locator('.reasoning-foot')).toContainText('Done reading.')
})

test('a chip zooms the drawing and shows the label; the same chip, Fit sheet and Esc go back', async ({ page }) => {
  const run = await liveHarness(page) // no run end: nothing repaints the drawing while we click
  await run.push(started, zoom('z1', 1, 'inlet', [0.4, 0.4, 0.2, 0.2]), zoom('z2', 2, 'inlet', [0.1, 0.1, 0.2, 0.2]))
  await expect(zoomLabel(page)).toContainText('z2 ·') // followed to the last one
  await page.waitForTimeout(800) // let its animation settle
  await zoomLabel(page).getByRole('button', { name: 'Fit sheet' }).click()
  await expect(zoomLabel(page)).toHaveCount(0)
  await expectFitted(page, run.fit)

  await chip(page, 'z1').click()
  await expect(chip(page, 'z1')).toHaveAttribute('aria-pressed', 'true')
  await expect(zoomLabel(page)).toContainText(/z1 · \d+\.\d×/)
  await expect.poll(() => pageWidth(page)).toBeGreaterThan(run.fit * 1.5)
  await chip(page, 'z2').click()
  await expect(chip(page, 'z2')).toHaveAttribute('aria-pressed', 'true')
  await expect(chip(page, 'z1')).toHaveAttribute('aria-pressed', 'false')
  await expect(zoomLabel(page)).toContainText('z2 ·')

  await chip(page, 'z2').click() // the same chip again
  await expect(zoomLabel(page)).toHaveCount(0)
  await expect(chip(page, 'z2')).toHaveAttribute('aria-pressed', 'false')
  await expectFitted(page, run.fit)

  await chip(page, 'z1').click()
  await expect(zoomLabel(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(zoomLabel(page)).toHaveCount(0)
  await expect(chip(page, 'z1')).toHaveAttribute('aria-pressed', 'false')
  await expectFitted(page, run.fit)
})

test('follow: a live zoom moves the viewer, and the run end fits the page again', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, zoom('z1', 1))
  await expect(zoomLabel(page)).toContainText('z1 ·')
  await expect.poll(() => pageWidth(page)).toBeGreaterThan(run.fit * 1.5)
  await run.push(zoom('z2', 2, 'inlet', [0.1, 0.1, 0.2, 0.2]))
  await expect(zoomLabel(page)).toContainText('z2 ·') // it follows the next one too
  await run.push(cancelled) // (a finished run repaints the drawing, which resets the viewer by itself)
  await run.end()
  await expect(zoomLabel(page)).toHaveCount(0)
  await expectFitted(page, run.fit)
})

test('follow stops after a chip click: the next live zoom leaves the viewer alone', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, zoom('z1', 1), zoom('z2', 2, 'inlet', [0.1, 0.1, 0.2, 0.2]))
  await expect(zoomLabel(page)).toContainText('z2 ·')
  await chip(page, 'z1').click()
  await expect(zoomLabel(page)).toContainText('z1 ·')
  await run.push(zoom('z3', 3, 'inlet', [0.6, 0.6, 0.2, 0.2]))
  await expect(chip(page, 'z3')).toBeVisible()
  await page.waitForTimeout(1000)
  await expect(zoomLabel(page)).toContainText('z1 ·')
})

test('follow stops after a ctrl+wheel on the drawing', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, zoom('z1', 1))
  await expect(zoomLabel(page)).toContainText('z1 ·')
  const g = await geometry(page)
  await page.mouse.move(g.view.x + g.view.w / 2, g.view.y + g.view.h / 2)
  await page.keyboard.down('Control')
  await page.mouse.wheel(0, -300)
  await page.keyboard.up('Control')
  await run.push(zoom('z2', 2, 'inlet', [0.1, 0.1, 0.2, 0.2]))
  await expect(chip(page, 'z2')).toBeVisible()
  await page.waitForTimeout(1000)
  await expect(zoomLabel(page)).toContainText('z1 ·')
})

test('follow stops after Fit sheet or Esc', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, zoom('z1', 1))
  await expect(zoomLabel(page)).toContainText('z1 ·')
  await page.keyboard.press('Escape')
  await expect(zoomLabel(page)).toHaveCount(0)
  await run.push(zoom('z2', 2, 'inlet', [0.1, 0.1, 0.2, 0.2]))
  await expect(chip(page, 'z2')).toBeVisible()
  await page.waitForTimeout(1000)
  await expect(zoomLabel(page)).toHaveCount(0)
})

test('Stop calls the cancel route; the stream then ends "cancelled" and the card keeps its steps and zooms', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, step('s1', 1, 'First heading'), zoom('z1', 2))
  await card(page).getByRole('button', { name: 'Stop', exact: true }).click()
  await expect.poll(() => run.calls).toContain('POST /agent/harness/runs/run-1/cancel')
  await run.push(cancelled)
  await run.end()
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point')
  await expect(card(page).locator('.reasoning-foot')).toHaveText('Run stopped. The steps and zoom points so far are kept in Reasoning.')
  await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toHaveCount(0)
  await expect(page.getByTestId('run-cost')).toHaveCount(0)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(head(page)).toHaveAttribute('aria-expanded', 'false')
  await head(page).click()
  await expect(chip(page, 'z1')).toBeVisible()
  await expect(zoomLabel(page)).toHaveCount(0) // the run end fitted the page
})

test('a dropped stream follows the run through its trace: Stop ends it as Stopped', async ({ page }) => {
  // No end event: the stream closes, the run is still "running" on the server.
  const { calls } = await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2)])
  await expect(meta(page)).toHaveText('Working · 1 step · 1 zoom point')
  await card(page).getByRole('button', { name: 'Stop', exact: true }).click()
  await expect.poll(() => calls).toContain('POST /agent/harness/runs/run-1/cancel')
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point', { timeout: 10_000 }) // the trace poll sees it
  await expect(card(page).locator('.reasoning-foot')).toContainText('Run stopped.')
  // reattachHarness polls the run too: its 'cancelled' message is the card's job, never a chat bubble
  await expect.poll(() => calls.filter((c) => c === 'GET /agent/harness/runs/run-1').length, { timeout: 10_000 }).toBeGreaterThan(1)
  await page.waitForTimeout(300)
  await expect(page.getByText('cancelled', { exact: true })).toHaveCount(0)
})

test('a credits error keeps its friendly alert and the card reads Stopped', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'First heading'), { type: 'error', message: CREDITS, offerWorkflow: true }])
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('OpenAI has no credits left on this key.')
  await expect(alert.getByText('credit_balance_exhausted')).toBeHidden()
  await alert.getByText('Details', { exact: true }).click()
  await expect(alert.getByText('credit_balance_exhausted')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run Workflow instead' })).toBeVisible()
  await expect(meta(page)).toHaveText('Stopped · 1 step · 0 zoom points')
  await expect(card(page).locator('.reasoning-foot')).toHaveText('The run failed. The steps and zoom points so far are kept in Reasoning.')
})

test('a plain error reads as an alert', async ({ page }) => {
  await runHarness(page, [started, { type: 'error', message: 'The model refused the drawing.', offerWorkflow: false }])
  await expect(page.getByRole('alert')).toContainText('The model refused the drawing.')
})

test('opening another file removes the card and returns the viewer to the fitted page', async ({ page }) => {
  const run = await liveHarness(page)
  await run.push(started, zoom('z1', 1))
  await expect(zoomLabel(page)).toContainText('z1 ·')
  await page.locator('.breadcrumb-link').click()
  await page.getByRole('button', { name: /plant\.pdf/ }).click()
  await expect(page.locator(viewerPage)).toBeVisible({ timeout: 20_000 })
  await page.getByRole('tab', { name: /^Chat/ }).click()
  await expect(card(page)).toHaveCount(0)
  await expect(zoomLabel(page)).toHaveCount(0)
  await expect.poll(() => pageWidth(page)).toBeLessThan(run.fit * 1.05)
})

// Reload, then open the file again: from Recent (a finished run has a job) or by upload (a stopped or running one has none).
async function reopenAfterReload(page: Page, via: 'recent' | 'upload' = 'recent') {
  await page.reload()
  if (via === 'recent') await page.getByRole('button', { name: /harness\.pdf/ }).click()
  else await page.locator('input[type=file]').first().setInputFiles({ name: 'harness.pdf', mimeType: 'application/pdf', buffer: Buffer.from(PDF) })
  await expect(page.locator(viewerPage)).toBeVisible({ timeout: 20_000 })
  await page.getByRole('tab', { name: /^Chat/ }).click()
}

test('reload restores a finished run from its trace, collapsed, with its answer and working chips', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2), progress('tool: x', 30, 0.2), finished('The answer.')])
  await expect(meta(page)).toHaveText('Done · 1 step · 1 zoom point')
  await reopenAfterReload(page)
  await expect(meta(page)).toHaveText('Done · 1 step · 1 zoom point')
  await expect(head(page)).toHaveAttribute('aria-expanded', 'false')
  await expect(card(page).locator('.reasoning-foot')).toContainText('The answer.')
  await expect(page.getByTestId('run-cost')).toHaveText('Worked for 30s, $0.20')
  await expect(page.locator('.node-card')).toBeVisible()
  await head(page).click()
  await expect(async () => { // the drawing is repainted once the job's nodes arrive, which drops a zoom made before it
    await chip(page, 'z1').click()
    await expect(zoomLabel(page)).toContainText('z1 ·', { timeout: 1000 })
  }).toPass({ timeout: 15_000 })
})

test('reload restores a stopped run', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2), cancelled])
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point')
  await reopenAfterReload(page, 'upload')
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point')
  await expect(card(page).locator('.reasoning-foot')).toContainText('Run stopped.')
  await head(page).click()
  await expect(chip(page, 'z1')).toBeVisible()
})

test('reload while the run is still going shows a spinner, then the running card, and polls until it ends', async ({ page }) => {
  const { calls } = await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2)])
  await expect(meta(page)).toHaveText('Working · 1 step · 1 zoom point')
  await page.route('**/harness/runs/*/trace', async (route) => { await new Promise((r) => setTimeout(r, 1500)); await route.fallback() })
  await reopenAfterReload(page, 'upload')
  await expect(page.getByText('Loading…')).toBeVisible()
  await expect(meta(page)).toHaveText('Working · 1 step · 1 zoom point')
  await expect(head(page)).toHaveAttribute('aria-expanded', 'true')
  await card(page).getByRole('button', { name: 'Stop', exact: true }).click() // the same Stop as a live run
  await expect.poll(() => calls).toContain('POST /agent/harness/runs/run-1/cancel')
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point', { timeout: 15_000 })
})

test('reload restores a failed run: the server says "failed", the card says Stopped and why', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2), { type: 'error', message: 'The model refused the drawing.', offerWorkflow: false }])
  await reopenAfterReload(page, 'upload')
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point')
  await expect(card(page).locator('.reasoning-foot')).toHaveText('The run failed. The steps and zoom points so far are kept in Reasoning.')
  await head(page).click()
  await expect(chip(page, 'z1')).toBeVisible()
})

test('a /trace that is not there yet (404, a blip) is retried until the card can be built', async ({ page }) => {
  await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2), cancelled])
  let tries = 0
  await page.route('**/harness/runs/*/trace', (route) => (tries++ === 0 ? route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"no trace"}' }) : route.fallback()))
  await reopenAfterReload(page, 'upload')
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point', { timeout: 10_000 })
  expect(tries).toBeGreaterThan(1)
})

test('a dropped stream whose trace fails once still ends the card', async ({ page }) => {
  const { calls } = await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2)])
  await expect(meta(page)).toHaveText('Working · 1 step · 1 zoom point')
  let tries = 0
  await page.route('**/harness/runs/*/trace', (route) => (tries++ === 0 ? route.abort('failed') : route.fallback()))
  await card(page).getByRole('button', { name: 'Stop', exact: true }).click()
  await expect.poll(() => calls).toContain('POST /agent/harness/runs/run-1/cancel')
  await expect(meta(page)).toHaveText('Stopped · 1 step · 1 zoom point', { timeout: 15_000 })
})

test('a dropped stream whose trace never comes still ends the card once the run has ended', async ({ page }) => {
  const { calls } = await runHarness(page, [started, step('s1', 1, 'First heading'), zoom('z1', 2)])
  await page.route('**/harness/runs/*/trace', (route) => route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"no trace"}' }))
  await card(page).getByRole('button', { name: 'Stop', exact: true }).click()
  await expect.poll(() => calls).toContain('POST /agent/harness/runs/run-1/cancel')
  await expect(meta(page)).toHaveText(/^Stopped/, { timeout: 15_000 })
})

/** Starts another run while the first one's card stays: the mock's runs are run-1 and run-2, each with a zoom point z1. */
async function secondRun(page: Page, run: Awaited<ReturnType<typeof liveHarness>>, first: object[], second: object[]) {
  await run.push(...first)
  await run.end()
  await expect(meta(page).first()).toHaveText(/^(Stopped|Done)/)
  await page.evaluate(() => { delete window.__feed })
  await expect(async () => { // a finished run repaints the drawing, which closes an open menu: open it again
    await page.getByRole('button', { name: 'Run options' }).click()
    await page.getByRole('menuitem', { name: /Harness run \(paid\)/ }).click({ timeout: 2000 })
  }).toPass({ timeout: 15_000 })
  await expect.poll(() => page.evaluate(() => !!window.__feed)).toBe(true)
  await run.push(...second)
}
const runOf = (id: string) => ({ type: 'started', runId: id })

test('two runs both have a zoom point z1: pressing one chip leaves the other card alone', async ({ page }) => {
  const run = await liveHarness(page)
  await secondRun(page, run, [runOf('run-1'), zoom('z1', 1), cancelled], [runOf('run-2'), zoom('z1', 1, 'inlet', [0.1, 0.1, 0.2, 0.2])])
  await expect(card(page)).toHaveCount(2)
  await expect(zoomLabel(page)).toContainText('z1 ·') // run 2 is followed
  await page.waitForTimeout(800)
  await zoomLabel(page).getByRole('button', { name: 'Fit sheet' }).click()
  await expect(zoomLabel(page)).toHaveCount(0)
  const z1 = (n: number) => card(page).nth(n).getByRole('button', { name: 'z1', exact: true })
  await card(page).nth(0).getByRole('button', { name: /^Reasoning/ }).click()
  await z1(0).click()
  await expect(zoomLabel(page)).toContainText('z1 ·') // the label shows the label, not the run-qualified id
  await expect(z1(0)).toHaveAttribute('aria-pressed', 'true')
  await expect(z1(1)).toHaveAttribute('aria-pressed', 'false')
  await z1(1).click() // another run's z1 is another region: it switches, not toggles off
  await expect(z1(1)).toHaveAttribute('aria-pressed', 'true')
  await expect(z1(0)).toHaveAttribute('aria-pressed', 'false')
  await expect(zoomLabel(page)).toHaveCount(1)
})

test('opening a drawing from Recent brings back only the card of the run that made that job', async ({ page }) => {
  const run = await liveHarness(page)
  await secondRun(page, run, [runOf('run-1'), step('s1', 1, 'First'), finished('One.')], [runOf('run-2'), step('s2', 1, 'Second'), cancelled])
  await run.end()
  await expect(meta(page).last()).toHaveText(/^Stopped/)
  const traceCalls = () => run.calls.filter((c) => c.endsWith('/trace')).length
  const before = traceCalls()
  await page.locator('.breadcrumb-link').click()
  await page.getByRole('button', { name: /harness\.pdf/ }).click() // job HJOB, made by run 1; the remembered trace is run 2's
  await expect(page.locator(viewerPage)).toBeVisible({ timeout: 20_000 })
  await page.getByRole('tab', { name: /^Chat/ }).click()
  await page.waitForTimeout(1000)
  await expect(card(page)).toHaveCount(0)
  expect(traceCalls()).toBe(before)
})

for (const role of ['member', 'viewer'] as Role[]) {
  test(`a ${role} sees the restored running card without a Stop button`, async ({ page }) => {
    await mockAgent(page, role, [], { harness: true, harnessEvents: [started, step('s1', 1, 'First heading')] })
    await seedSession(page, role)
    await page.addInitScript(([id, job]) => {
      localStorage.setItem(`harnessTrace:${id}`, 'run-1')
      localStorage.setItem(`harnessJob:${id}`, job)
      localStorage.setItem(`harnessTraceJob:${id}`, job) // the job the trace's run made
    }, [HARNESS_PDF_ID, HJOB])
    await openHarnessPdf(page)
    await page.getByRole('tab', { name: /^Chat/ }).click()
    await expect(meta(page)).toHaveText('Working · 1 step · 0 zoom points')
    await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toHaveCount(0)
  })
}

test('your own message scrolls into view even after scrolling up to read the opened card', async ({ page }) => {
  await runHarness(page, [started, ...Array.from({ length: 40 }, (_, i) => step(`s${i}`, i + 1, `Heading number ${i}`)), finished('ok')])
  await reopen(page)
  const list = page.locator('.chat-panel-messages')
  const fromBottom = () => list.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight)
  await list.evaluate((el) => { el.scrollTop = 0 })
  await expect.poll(fromBottom).toBeGreaterThan(300)
  await page.getByPlaceholder('Message the assistant…').fill('what about the outlet?')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.getByText('what about the outlet?')).toBeInViewport()
  await expect.poll(fromBottom).toBeLessThan(80)
})
