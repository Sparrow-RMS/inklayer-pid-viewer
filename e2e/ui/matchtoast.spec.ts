import { test, expect, type Page } from '@playwright/test'
import fs from 'node:fs'
import { PDF, dev, stubServer } from './fixture'

// Opening a PDF: the background match against saved jobs (POST /agent/jobs/match) and the "Same name, file has changed" toast.
type Match = { exact: string | null; content: string | null; sameName: { jobId: string; fileName: string }[] }
const NOTHING: Match = { exact: null, content: null, sameName: [] }
const CHANGED: Match = { exact: null, content: null, sameName: [{ jobId: 'old-123456789abc-h1', fileName: 'DG-004 Rev B.pdf' }] }
const FILE = 'DG-004 Rev B.pdf'

/** A promise a test settles later, to hold a match answer back. */
function gate() {
  let release!: (m: Match) => void
  const answer = new Promise<Match>((r) => (release = r))
  return { answer, release }
}

/** The in-memory agent. Call n of POST /agent/jobs/match gets answers[n] (the last one repeats): a Match, 'fail', or a held-back promise. */
async function setup(page: Page, answers: (Match | 'fail' | Promise<Match>)[]) {
  const stub = stubServer([dev('d1')], 4)
  await page.route('**/agent/**', stub.handler)
  let n = 0
  await page.route('**/agent/jobs/match*', async (route) => {
    stub.server.calls.push(`${route.request().method()} ${new URL(route.request().url()).search}`)
    const answer = await answers[Math.min(n++, answers.length - 1)]
    return answer === 'fail' ? route.fulfill({ status: 500, json: { detail: 'x' } }) : route.fulfill({ json: answer })
  })
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 120000 })
  return { server: stub.server, matchCalls: () => n }
}

async function openFile(page: Page, name = FILE) {
  await page.locator('input[type=file]').first().setInputFiles({ name, mimeType: 'application/pdf', buffer: fs.readFileSync(PDF) })
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 60000 })
}

/** Harness mode, chosen before any toast can cover the Run menu (the tests hold the match answer back until then). */
async function chooseHarness(page: Page) {
  await page.getByRole('button', { name: 'Run settings' }).click()
  await page.getByRole('radio', { name: /Harness/ }).check()
  await page.keyboard.press('Escape')
}

const toast = (page: Page) => page.locator('.ds-action-toast[role=status]') // its title changes to Done once accepted
const harnessRuns = (calls: string[]) => calls.filter((c) => c.includes('/harness/run')).length

test('same name, changed content: the toast offers a new run; the button runs it and the card goes inactive, then leaves', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
  await chooseHarness(page)
  await expect(toast(page)).toHaveCount(0) // the open never waits for the check
  held.release(CHANGED)
  await expect(toast(page)).toBeVisible()
  await expect(toast(page)).toContainText('DG-004 Rev B.pdf matches a saved job, but the drawing content is different.')
  expect(server.calls.some((c) => c.startsWith('POST') && c.includes('fileName=DG-004'))).toBe(true)
  expect(harnessRuns(server.calls)).toBe(0)
  await toast(page).getByRole('button', { name: 'Start a new run' }).click()
  await expect(toast(page)).toHaveAttribute('data-state', 'accepted')
  await expect(toast(page).getByRole('button', { name: 'New run started' })).toBeDisabled()
  await expect.poll(() => server.calls.filter((c) => c === 'POST /agent/harness/run?fileName=DG-004+Rev+B.pdf').length).toBe(1)
  await expect(toast(page)).toHaveCount(0)
})

test('no click for 10 s: the card goes inactive and leaves, and no run starts', async ({ page }) => {
  await page.clock.install()
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
  await chooseHarness(page)
  held.release(CHANGED)
  await expect(toast(page)).toBeVisible()
  await page.clock.fastForward(9000)
  await expect(toast(page)).toHaveAttribute('data-state', 'open')
  await page.clock.fastForward(1500)
  await expect(toast(page)).toHaveAttribute('data-state', 'expired')
  await expect(toast(page).getByRole('button', { name: 'Start a new run' })).toBeDisabled()
  await page.clock.fastForward(500)
  await expect(toast(page)).toHaveCount(0)
  expect(harnessRuns(server.calls)).toBe(0)
})

test('focus holds the 10 s timer', async ({ page }) => {
  await page.clock.install()
  const held = gate()
  await setup(page, [held.answer])
  await openFile(page)
  await chooseHarness(page)
  held.release(CHANGED)
  await expect(toast(page)).toBeVisible()
  await toast(page).getByRole('button', { name: 'Start a new run' }).focus()
  await page.clock.fastForward(15000)
  await expect(toast(page)).toHaveAttribute('data-state', 'open')
  await page.locator('body').click({ position: { x: 5, y: 500 } }) // blur: the timer runs again
  await page.clock.fastForward(11000)
  await expect(toast(page)).toHaveAttribute('data-state', 'expired')
})

test('the button while a run is going starts nothing and does not claim it did', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await page.route('**/agent/harness/run*', async (route) => { // the first run never ends
    server.calls.push('POST /agent/harness/run')
    await new Promise(() => {})
    return route.abort()
  })
  await openFile(page)
  await chooseHarness(page)
  await page.getByRole('button', { name: 'Run analysis', exact: true }).click()
  await expect.poll(() => harnessRuns(server.calls)).toBe(1)
  held.release(CHANGED)
  await toast(page).getByRole('button', { name: 'Start a new run' }).click()
  await expect(toast(page)).toHaveCount(0)
  await expect(page.getByText('New run started')).toHaveCount(0)
  expect(harnessRuns(server.calls)).toBe(1)
})

test('a matched saved job is opened with a note, and no toast', async ({ page }) => {
  await setup(page, [{ exact: null, content: 'ws-job', sameName: CHANGED.sameName }])
  await openFile(page)
  await expect(page.getByText('Matched saved job ws-job by content (file name differs).')).toBeAttached()
  await expect(toast(page)).toHaveCount(0)
})

test('a failed check is silent', async ({ page }) => {
  const { matchCalls } = await setup(page, ['fail'])
  await openFile(page)
  await expect.poll(matchCalls).toBe(1)
  await page.waitForTimeout(500)
  await expect(toast(page)).toHaveCount(0)
})

test('an answer that arrives after another PDF was opened paints nothing', async ({ page }) => {
  const held = gate()
  const { matchCalls } = await setup(page, [held.answer, NOTHING])
  await openFile(page, 'A.pdf')
  await expect.poll(matchCalls).toBe(1)
  await page.getByRole('button', { name: 'More actions' }).click()
  await page.getByRole('menuitem', { name: 'Open another drawing…' }).click()
  await openFile(page, 'B.pdf')
  await expect.poll(matchCalls).toBe(2)
  held.release({ exact: 'ws-job', content: null, sameName: CHANGED.sameName }) // A's answer, late
  await page.waitForTimeout(800)
  await expect(page.getByText(/Matched saved job/)).toHaveCount(0)
  await expect(toast(page)).toHaveCount(0)
})

test('a drawing run with Workflow is not swapped for its saved harness job on reopen', async ({ page }) => {
  const { matchCalls } = await setup(page, [NOTHING, { exact: 'ws-job', content: null, sameName: [] }])
  await openFile(page)
  await expect.poll(matchCalls).toBe(1)
  await page.getByRole('button', { name: 'Run analysis', exact: true }).click() // Workflow is the default mode
  await expect(page.getByText(/HAZOP pipeline failed/)).toBeAttached() // the stub has no /agent/run: the choice was still made
  await page.getByRole('button', { name: 'More actions' }).click()
  await page.getByRole('menuitem', { name: 'Open another drawing…' }).click()
  await openFile(page)
  await page.waitForTimeout(800)
  expect(matchCalls()).toBe(1) // the check was skipped
  await expect(page.getByText(/Matched saved job/)).toHaveCount(0)
})
