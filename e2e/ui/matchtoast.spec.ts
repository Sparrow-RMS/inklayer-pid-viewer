import { test, expect, type Page } from '@playwright/test'
import { dev, openFile as openFixtureFile, runHarness, stubServer } from './fixture'
import { seedSession } from '../mockAgent'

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
  await seedSession(page, 'admin')
  await page.goto('/viewer', { waitUntil: 'domcontentloaded', timeout: 120000 })
  return { server: stub.server, matchCalls: () => n }
}

const openFile = (page: Page, name = FILE) => openFixtureFile(page, name)

/** Back to the upload page: the portal's breadcrumb, as "Open another drawing…" was in the old app bar. */
const openAnother = (page: Page) => page.getByRole('button', { name: 'P&ID Viewer', exact: true }).click()

const toast = (page: Page) => page.locator('.ds-action-toast[role=status]') // its title changes to Done once accepted
const workflowRuns = (calls: string[]) => calls.filter((c) => c.startsWith('POST /agent/run?')).length
const harnessRuns = (calls: string[]) => calls.filter((c) => c.includes('/harness/run')).length

// Workflow is the default mode: the toast repeats the last run mode, so it starts Workflow unless a harness run was tried first.
test('same name, changed content: the toast offers a new run; the button runs it and the card goes inactive, then leaves', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
  await expect(toast(page)).toHaveCount(0) // the open never waits for the check
  held.release(CHANGED)
  await expect(toast(page)).toBeVisible()
  await expect(toast(page)).toContainText('DG-004 Rev B.pdf matches a saved job, but the drawing content is different.')
  expect(server.calls.some((c) => c.startsWith('POST') && c.includes('fileName=DG-004'))).toBe(true)
  expect(workflowRuns(server.calls)).toBe(0)
  expect(harnessRuns(server.calls)).toBe(0)
  await toast(page).getByRole('button', { name: 'Start a new run' }).click()
  await expect(toast(page)).toHaveAttribute('data-state', 'accepted')
  await expect(toast(page).getByRole('button', { name: 'New run started' })).toBeDisabled()
  await expect.poll(() => server.calls.filter((c) => c === 'POST /agent/run?fileName=DG-004+Rev+B.pdf').length).toBe(1)
  expect(harnessRuns(server.calls)).toBe(0)
  await expect(toast(page)).toHaveCount(0)
})

test('after a harness run was tried, the toast repeats the harness run', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await page.route('**/agent/harness/run*', (route) => { // the first run fails at once: the mode stays Harness and nothing is busy or painted
    server.calls.push(`POST ${new URL(route.request().url()).pathname}${new URL(route.request().url()).search}`)
    return route.fulfill({ contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'error', message: 'No budget left.' }) + '\n' })
  })
  await openFile(page)
  held.release(CHANGED) // a paid run waits for the check, so it is answered first
  await expect(toast(page)).toBeVisible()
  await runHarness(page)
  await expect(page.getByRole('button', { name: 'Run HAZOP pipeline' })).toBeEnabled() // the failed run is over
  await expect.poll(() => server.calls.filter((c) => c === 'POST /agent/harness/run?fileName=DG-004+Rev+B.pdf').length).toBe(1)
  await toast(page).getByRole('button', { name: 'Start a new run' }).click()
  await expect(toast(page)).toHaveAttribute('data-state', 'accepted')
  await expect.poll(() => server.calls.filter((c) => c === 'POST /agent/harness/run?fileName=DG-004+Rev+B.pdf').length).toBe(2)
  expect(workflowRuns(server.calls)).toBe(0)
})

test('no click for 10 s: the card goes inactive and leaves, and no run starts', async ({ page }) => {
  await page.clock.install()
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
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
  expect(workflowRuns(server.calls)).toBe(0)
})

test('focus holds the 10 s timer', async ({ page }) => {
  await page.clock.install()
  const held = gate()
  await setup(page, [held.answer])
  await openFile(page)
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
  held.release(CHANGED) // a paid run waits for the check, so it is answered first
  await expect(toast(page)).toBeVisible()
  await runHarness(page)
  await expect.poll(() => harnessRuns(server.calls)).toBe(1)
  await toast(page).getByRole('button', { name: 'Start a new run' }).click()
  await expect(toast(page)).toHaveCount(0)
  await expect(page.getByText('New run started')).toHaveCount(0)
  expect(harnessRuns(server.calls)).toBe(1)
  expect(workflowRuns(server.calls)).toBe(0)
})

test('a matched saved job is opened with a note, and no toast', async ({ page }) => {
  await setup(page, [{ exact: null, content: 'ws-job', sameName: CHANGED.sameName }])
  await openFile(page)
  await page.getByRole('tab', { name: 'Chat' }).click() // the note is a chat message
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
  await openAnother(page)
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
  await page.getByRole('button', { name: 'Run HAZOP pipeline' }).click() // Workflow is the default mode
  await page.getByRole('tab', { name: 'Chat' }).click()
  await expect(page.getByText(/HAZOP pipeline failed/)).toBeAttached() // the stub has no /agent/run: the choice was still made
  await openAnother(page)
  await openFile(page)
  await page.waitForTimeout(800)
  expect(matchCalls()).toBe(1) // the check was skipped
  await expect(page.getByText(/Matched saved job/)).toHaveCount(0)
})

// The paid run must not start while the check is still out: the answer may be "this file already has a run".
test('Harness run clicked while the saved-job check is still out waits for it, and does not start when the file already has a run', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
  await runHarness(page)
  await page.waitForTimeout(1500)
  expect(harnessRuns(server.calls)).toBe(0) // still waiting for the check
  held.release({ exact: 'ws-job', content: null, sameName: [] })
  await page.getByRole('tab', { name: 'Chat' }).click() // the note is a chat message
  await expect(page.getByText(/Matched saved job ws-job/)).toBeAttached()
  await page.waitForTimeout(1000)
  expect(harnessRuns(server.calls)).toBe(0) // the saved run opened instead of a second paid run
})

test('Harness run clicked while the check is out and nothing is saved goes ahead once the check is back; a later run is not held back', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
  await runHarness(page)
  await page.waitForTimeout(1000)
  expect(harnessRuns(server.calls)).toBe(0)
  held.release(NOTHING)
  await expect.poll(() => harnessRuns(server.calls)).toBe(1)
})

// The wait for the check is visible: a status line in the Chat and a busy Run button, both gone once the check is back.
test('Harness run waiting for the check shows "Checking whether this file already has a run…" and a busy Run button', async ({ page }) => {
  const held = gate()
  await setup(page, [held.answer])
  await openFile(page)
  await expect(page.getByRole('status', { name: 'Checking whether this file already has a run…' })).toHaveCount(0) // the open itself never waits
  await runHarness(page)
  const checking = page.getByRole('status', { name: 'Checking whether this file already has a run…' })
  await expect(checking).toBeVisible()
  await expect(checking).toHaveText('Checking whether this file already has a run…')
  await expect(page.locator('.viewer-toolbar [aria-busy=true]')).toContainText('Running…')
  held.release({ exact: 'ws-job', content: null, sameName: [] })
  await expect(checking).toHaveCount(0)
})

test('the Checking status also goes when the check finds nothing and the run starts', async ({ page }) => {
  const held = gate()
  const { server } = await setup(page, [held.answer])
  await openFile(page)
  await runHarness(page)
  const checking = page.getByRole('status', { name: 'Checking whether this file already has a run…' })
  await expect(checking).toBeVisible()
  held.release(NOTHING)
  await expect(checking).toHaveCount(0)
  await expect.poll(() => harnessRuns(server.calls)).toBe(1)
})

test('Harness run clicked while the file is still opening, before the check is even sent, waits for it too', async ({ page }) => {
  const { server } = await setup(page, [{ exact: 'ws-job', content: null, sameName: [] }])
  let release!: () => void
  const held = new Promise<void>((r) => (release = r))
  await page.route('**/agent/hazop/studies/*/package*', async (route) => { await held; return route.fallback() }) // the open is slow, so the check has not started
  await openFile(page)
  await runHarness(page)
  await page.waitForTimeout(1500)
  expect(harnessRuns(server.calls)).toBe(0)
  release()
  await page.getByRole('tab', { name: 'Chat' }).click()
  await expect(page.getByText(/Matched saved job ws-job/)).toBeAttached()
  await page.waitForTimeout(1000)
  expect(harnessRuns(server.calls)).toBe(0)
})
