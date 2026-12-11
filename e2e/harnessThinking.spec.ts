import { expect, test, type Page } from '@playwright/test'
import { mockAgent, seedSession } from './mockAgent'

// A live harness run reads as one folding "thinking" block, and a failure reads as an error, not a chat bubble.
const HJOB = 'plant-0123456789ab-h1'
const progress = (message: string, elapsedS: number, costUsd: number) => ({ type: 'progress', message, elapsedS, costUsd })
const CREDITS = "OpenAIRateLimitError: Error code: 429 - {'error': {'message': 'You have no credits remaining.', 'code': 'credit_balance_exhausted'}}"

async function runHarness(page: Page, harnessEvents: object[]) {
  await mockAgent(page, 'admin', [], { harness: true, harnessEvents })
  await seedSession(page, 'admin')
  await page.goto('/viewer')
  await page.getByRole('button', { name: /harness\.pdf/ }).click()
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 20_000 }) // the run needs the PDF
  await page.getByRole('button', { name: 'Run options' }).click()
  await page.getByRole('menuitem', { name: /Harness run \(paid\)/ }).click()
  await page.getByRole('tab', { name: /^Chat/ }).click()
}
const thinking = (page: Page) => page.locator('details.chat-thinking')

const step = (id: string, heading: string, text: string, notable = false) =>
  ({ type: 'step', id, heading, text, source: notable ? 'text' : 'reasoning', agent: 'main', notable, elapsedS: 5 })
const zoom = (id: string, region: string | null, box: number[], image: string | null = `${id}.png`) =>
  ({ type: 'zoom', id, box, dpi: 190, image, label: `${region ?? 'whole'} ${id}`, region, agent: 'main', elapsedS: 6 })
const bubbles = (page: Page) => page.locator('.chat-bubble-folded')
const zooms = (page: Page) => page.locator('.chat-zoom')

test('the accordion lists numbered headings with the text hidden until clicked, no tool lines, and ends "Worked for"', async ({ page }) => {
  await runHarness(page, [
    { type: 'started', runId: 'run-1' },
    progress('tool: execute python kit/render.py 0 0 1 1', 46, 0.05),
    step('s1', 'Checking the pump discharge header', 'The header leaves P-101 through a check valve.'),
    step('s2', 'Reading the relief valve tags', 'PSV-201 sits on the vessel.'),
    progress('tool: read_file scratch/whole.png', 98, 0.09),
    { type: 'result', jobId: HJOB, message: 'Harness complete' },
  ])
  await expect(thinking(page)).toHaveCount(1)
  await expect(thinking(page).locator(':scope > summary')).toContainText('Worked for 1m 38s, $0.09 · 2 steps')
  await thinking(page).locator(':scope > summary').click()
  const headings = thinking(page).locator('li > details > summary')
  await expect(headings).toHaveText(['1. Checking the pump discharge header', '2. Reading the relief valve tags'])
  await expect(page.getByText('The header leaves P-101 through a check valve.')).toBeHidden()
  await headings.first().click()
  await expect(page.getByText('The header leaves P-101 through a check valve.')).toBeVisible()
  await expect(page.getByText('PSV-201 sits on the vessel.')).toBeHidden()
  await expect(page.getByText(/tool:/)).toHaveCount(0)
  await expect(bubbles(page)).toHaveCount(0) // reasoning stays in the accordion
  await expect(page.getByText(/^Harness: /)).toHaveCount(0)
})

test('while it runs, the summary shows the latest heading', async ({ page }) => {
  // No result and no error: the stream ends but the run is still 'running', so the block stays live on its last heading.
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, step('s1', 'First heading', 'a'), step('s2', 'Second heading', 'b')])
  await expect(thinking(page)).toHaveCount(1)
  await expect(thinking(page).locator(':scope > summary')).toContainText('Thinking · Second heading')
  await expect(thinking(page).locator(':scope > summary')).not.toContainText('First heading')
})

test('an agent text step stays in the accordion: no bubble, its full text under its heading', async ({ page }) => {
  await runHarness(page, [
    { type: 'started', runId: 'run-1' },
    step('s1', 'Region loading box finished', 'Full report: <b>three</b> nozzles found.', true),
    { type: 'result', jobId: HJOB, message: 'Harness complete' },
  ])
  await expect(bubbles(page)).toHaveCount(0)
  await thinking(page).locator(':scope > summary').click()
  await thinking(page).locator('li summary').click()
  await expect(thinking(page).getByText('Full report: <b>three</b> nozzles found.')).toBeVisible() // model text is text, never HTML
})

test('zooms of one region share one bubble that grows, another region gets its own', async ({ page }) => {
  await runHarness(page, [
    { type: 'started', runId: 'run-1' },
    zoom('z1', 'inlet', [0.05, 0.09, 0.2, 0.45]),
    zoom('z2', 'inlet', [0.3, 0.1, 0.4, 0.2]),
    zoom('z3', 'outlet', [0.5, 0.5, 0.9, 0.9]),
    zoom('z4', null, [0, 0, 1, 1], null),
    { type: 'result', jobId: HJOB, message: 'Harness complete' },
  ])
  await expect(zooms(page)).toHaveCount(3)
  await expect(zooms(page).nth(0)).toContainText('Zoomed into inlet')
  await expect(zooms(page).nth(0).locator('.chat-zoom-entry')).toHaveCount(2)
  await expect(zooms(page).nth(0)).not.toContainText('dpi') // no coordinates in the bubble
  await expect(zooms(page).nth(1)).toContainText('Zoomed into outlet')
  await expect(zooms(page).nth(1).locator('.chat-zoom-entry')).toHaveCount(1)
  await expect(zooms(page).nth(2)).toContainText('Zoomed into the drawing')
  await expect(zooms(page).getByRole('img')).toHaveCount(0) // the drawing zooms, the bubble shows no crop
  await expect(zooms(page).getByRole('button', { name: /^Zoom in:/ })).toHaveCount(4)
})

test('a zoom zooms the drawing in, then back out; clicking the bubble does it again', async ({ page }) => {
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, zoom('z1', 'inlet', [0.4, 0.4, 0.44, 0.43]), { type: 'result', jobId: HJOB, message: 'Harness complete' }])
  await expect(page.locator('.node-card')).toBeVisible()
  const ring = page.locator('[data-focus-overlay="zoom"] > div')
  const pageEl = page.locator('.pdfViewer .page[data-page-number="1"]')
  await page.waitForTimeout(4500) // the run's own live zoom (in, hold, out) has played by now
  const fitted = (await pageEl.boundingBox())!.width
  // Painting the run's nodes redraws the canvas a moment after the card shows and clears any focus: click until one plays.
  await expect(async () => {
    await zooms(page).getByRole('button', { name: /^Zoom in:/ }).click()
    await expect(ring).toBeVisible({ timeout: 500 })
    await page.waitForTimeout(800) // a still-pending node paint would clear it
    await expect(ring).toBeVisible({ timeout: 500 })
  }).toPass({ timeout: 15_000 })
  await expect(ring).toHaveCSS('border-top-style', 'dashed')
  await expect(ring).toContainText('inlet z1')
  await expect.poll(async () => (await pageEl.boundingBox())!.width, { timeout: 5000 }).toBeGreaterThan(fitted * 1.3) // zoomed in on the box
  await expect(ring).toBeHidden({ timeout: 6000 }) // after the hold the outline goes
  await expect.poll(async () => (await pageEl.boundingBox())!.width, { timeout: 6000 }).toBeLessThan(fitted * 2) // and the page is back out, fitted to the viewer (not the zoomed 10x)
})

test('a stream of progress only gives no bubble and still ends "Worked for"', async ({ page }) => {
  await runHarness(page, [
    { type: 'started', runId: 'run-1' },
    progress('tool: ls', 5, 0.01),
    progress('tool: read_file scratch/whole.png', 9, 0.02),
    { type: 'result', jobId: HJOB, message: 'Harness complete' },
  ])
  await expect(thinking(page).locator(':scope > summary')).toContainText('Worked for 9s, $0.02 · 2 steps')
  await expect(zooms(page)).toHaveCount(0)
  await expect(bubbles(page)).toHaveCount(0)
  await expect(thinking(page).locator('li')).toHaveCount(0)
})

test('a credits error reads as an alert with a friendly line and the raw text in Details', async ({ page }) => {
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, progress('tool: a', 5, 0.01), { type: 'error', message: CREDITS, offerWorkflow: true }])
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('OpenAI has no credits left on this key.')
  await expect(alert.getByText('credit_balance_exhausted')).toBeHidden()
  await alert.getByText('Details', { exact: true }).click()
  await expect(alert.getByText('credit_balance_exhausted')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run Workflow instead' })).toBeVisible()
  await expect(page.locator('details.chat-thinking summary')).toContainText('Stopped after')
  await expect(thinking(page).locator('summary')).not.toContainText('Thinking')
})

test('a plain error reads as an alert', async ({ page }) => {
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, { type: 'error', message: 'The model refused the drawing.', offerWorkflow: false }])
  await expect(page.getByRole('alert')).toContainText('The model refused the drawing.')
})

test('a zoom with an unknown dpi still shows its bubble', async ({ page }) => {
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, { ...zoom('z1', 'inlet', [0.05, 0.09, 0.2, 0.45]), dpi: null }, { type: 'result', jobId: HJOB, message: 'Harness complete' }])
  await expect(zooms(page)).toContainText('Zoomed into inlet')
})

test('opening another file drops the zoom bubbles of the drawing before', async ({ page }) => {
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, zoom('z1', 'inlet', [0.05, 0.09, 0.2, 0.45]), { type: 'result', jobId: HJOB, message: 'Harness complete' }])
  await expect(zooms(page)).toHaveCount(1)
  await page.locator('.breadcrumb-link').click()
  await page.getByRole('button', { name: /plant\.pdf/ }).click()
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 20_000 })
  await page.getByRole('tab', { name: /^Chat/ }).click()
  await expect(zooms(page)).toHaveCount(0)
})

test('your own message scrolls into view even after scrolling up to read', async ({ page }) => {
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, ...Array.from({ length: 14 }, (_, i) => zoom(`z${i}`, `region ${i}`, [0.1, 0.1, 0.3, 0.3])), { type: 'result', jobId: HJOB, message: 'Harness complete' }])
  const list = page.locator('.chat-panel-messages')
  const fromBottom = () => list.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight)
  await expect.poll(fromBottom).toBeLessThan(80)
  await list.evaluate((el) => { el.scrollTop = 0 })
  await expect.poll(fromBottom).toBeGreaterThan(300)
  await page.getByPlaceholder('Message the assistant…').fill('what about the outlet?')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.getByText('what about the outlet?')).toBeInViewport()
  await expect.poll(fromBottom).toBeLessThan(80)
})
