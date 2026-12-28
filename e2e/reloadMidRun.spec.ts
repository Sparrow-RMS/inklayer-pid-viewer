import { expect, test, type Page } from '@playwright/test'
import { mockAgent, type MockRun } from './mockAgent'

// Test case 56: closing the tab mid-run and coming back must not look like a lost run.
async function openUploadScreen(page: Page, runs: MockRun[] = [], seeded: MockRun[] = []) {
  runs.push(...seeded)
  await page.goto('/login')
  await page.getByLabel('Email').fill('someone@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()
}

const run = (id: string, fileName: string, extra: Partial<MockRun> = {}): MockRun => ({ runId: id, jobId: `job-${id}`, fileName, state: 'running', ahead: 0, done: false, ...extra })

test('a run still going shows in the drawings list, can be followed, and becomes a drawing when done', async ({ page }) => {
  const { runs } = await mockAgent(page, 'viewer')
  await openUploadScreen(page, runs, [run('r-1', 'tank-farm.pdf')])

  const entry = page.getByRole('button', { name: /tank-farm\.pdf/ })
  await expect(entry).toContainText('Running')
  await expect(entry).not.toContainText('r-1')

  await entry.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Analysing your P&ID')).toBeVisible()
  await expect(dialog.getByText('reading page 1')).toBeVisible()

  runs[0].done = true
  await expect(dialog.getByText('Your HAZOP nodes are ready')).toBeVisible({ timeout: 15_000 })
  await expect(dialog.getByText('Open the drawing from Your analysed drawings.')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'View nodes' })).toHaveCount(0)
  await dialog.locator('.run-primary').click()
  await expect(page.getByRole('button', { name: /tank-farm\.pdf/ })).not.toContainText('Running', { timeout: 15_000 })
  await expect(page.getByRole('button', { name: /tank-farm\.pdf/ })).toContainText('no worksheets yet')
})

test('a queued run shows its place, and its dialog says it is waiting', async ({ page }) => {
  const { runs } = await mockAgent(page, 'viewer')
  await openUploadScreen(page, runs, [run('r-q', 'queued.pdf', { state: 'queued', ahead: 2 })])
  const entry = page.getByRole('button', { name: /queued\.pdf/ })
  await expect(entry).toContainText('Queued: 2 ahead')
  await entry.click()
  await expect(page.getByRole('dialog').getByText('Waiting for a free slot')).toBeVisible()
  await expect(page.getByRole('dialog').getByText('Analysing your P&ID')).toHaveCount(0)
})

test('a failing /agent/runs leaves the drawings list as it is', async ({ page }) => {
  await mockAgent(page, 'viewer')
  await page.route('**/agent/runs', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }))
  await openUploadScreen(page)
  await expect(page.getByRole('button', { name: /plant\.pdf/ })).toBeVisible()
  await expect(page.getByText('boom')).toHaveCount(0)
})

test('clicking the entry again after closing the dialog does not start a second follower', async ({ page }) => {
  const { runs } = await mockAgent(page, 'viewer')
  await openUploadScreen(page, runs, [run('r-1', 'tank-farm.pdf')])
  const entry = page.getByRole('button', { name: /tank-farm\.pdf/ })
  const dialog = page.getByRole('dialog')
  await entry.click()
  await expect(dialog.getByText('reading page 1')).toBeVisible()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await entry.click()
  runs[0].lines = ['[step1] reading page 1', '[step1] second line']
  await expect(dialog.getByText('second line')).toBeVisible({ timeout: 6000 })
  await page.waitForTimeout(3000)
  await expect(dialog.getByText('second line')).toHaveCount(1)
  await expect(dialog.getByText('reading page 1')).toHaveCount(1)
})

test("following run B never shows run A's lines or its end", async ({ page }) => {
  const { runs } = await mockAgent(page, 'viewer')
  await openUploadScreen(page, runs, [run('r-a', 'first-a.pdf', { lines: ['[step1] reading A'] }), run('r-b', 'second-b.pdf', { lines: ['[step1] reading B'] })])
  const dialog = page.getByRole('dialog')
  await page.getByRole('button', { name: /first-a\.pdf/ }).click()
  await expect(dialog.getByText('reading A')).toBeVisible()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('button', { name: /second-b\.pdf/ }).click()
  await expect(dialog.getByText('reading B')).toBeVisible()
  await expect(dialog.getByText('reading A')).toHaveCount(0)
  runs[0].lines = ['[step1] reading A', '[step1] later A']
  runs[0].done = true
  await page.waitForTimeout(4000)
  await expect(dialog.getByText('Your HAZOP nodes are ready')).toHaveCount(0)
  await expect(dialog.getByText('later A')).toHaveCount(0)
  await expect(dialog.getByText('Analysing your P&ID')).toBeVisible()
})

test('a temporary error on the drawings list does not hide it for good', async ({ page }) => {
  const { runs } = await mockAgent(page, 'viewer')
  let calls = 0
  await page.route('**/agent/jobs', (route) => (calls++ === 0 ? route.fulfill({ status: 502, contentType: 'application/json', body: '{"detail":"bad gateway"}' }) : route.fallback()))
  await openUploadScreen(page, runs, [run('r-1', 'tank-farm.pdf')])
  await expect(page.getByRole('button', { name: /tank-farm\.pdf/ })).toContainText('Running')
  runs[0].done = true
  await expect(page.getByRole('button', { name: /tank-farm\.pdf/ })).toContainText('no worksheets yet', { timeout: 15_000 })
  await expect(page.getByRole('button', { name: /plant\.pdf/ })).toBeVisible()
})

test('a run that was not followed and did not finish leaves a notice that can be dismissed', async ({ page }) => {
  const { runs } = await mockAgent(page, 'viewer')
  await openUploadScreen(page, runs, [run('r-1', 'tank-farm.pdf')])
  await expect(page.getByRole('button', { name: /tank-farm\.pdf/ })).toContainText('Running')
  runs[0].failed = true
  const notice = page.getByRole('status').filter({ hasText: 'did not finish' })
  await expect(notice).toContainText('tank-farm.pdf', { timeout: 15_000 })
  await expect(page.getByRole('button', { name: /tank-farm\.pdf/ })).toHaveCount(0)
  await notice.getByRole('button', { name: 'Dismiss' }).click()
  await expect(notice).toHaveCount(0)
})
