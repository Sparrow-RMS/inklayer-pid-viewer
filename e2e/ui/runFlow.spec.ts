import { expect, test } from '@playwright/test'
import { seedSession } from '../mockAgent'
import { dev, NODE, openFile, runHarness, stubServer } from './fixture'

test('Workflow and Harness finish, and Recent reopens the reviewed Harness result', async ({ page }) => {
  const { handler, server } = stubServer([dev('d1')], 4, { recent: true })
  await seedSession(page, 'admin')
  await page.route('**/agent/**', handler)

  let workflowRuns = 0
  await page.route('**/agent/run?*', (route) => {
    workflowRuns++
    const events = [
      { type: 'run', jobId: 'workflow-job', cached: true },
      {
        type: 'result', jobId: 'workflow-job', fileName: 'feed.pdf', consolidated: false,
        document: { pages: [{ pageIndex: 0, nodes: [{ ...NODE, label: 'Workflow feed line' }] }] },
        issues: [], validation: [],
      },
    ]
    return route.fulfill({
      contentType: 'application/x-ndjson',
      body: events.map((event) => JSON.stringify(event)).join('\n') + '\n',
    })
  })

  await page.goto('/viewer')
  await openFile(page, 'feed.pdf')
  const sidebar = page.getByRole('complementary', { name: 'Sidebar' })
  await page.getByRole('button', { name: 'Run HAZOP pipeline', exact: true }).click()
  await expect(sidebar.getByText('Pipeline finished.', { exact: true })).toBeVisible()
  await expect(sidebar.locator('.node-card').filter({ hasText: 'Workflow feed line' })).toBeVisible()
  expect(workflowRuns).toBe(1)

  await runHarness(page)
  await page.getByRole('tab', { name: /^Changes/ }).click()
  const changes = page.getByRole('tabpanel', { name: /^Changes/ })
  const proposal = changes.getByRole('article').first()
  await proposal.getByRole('button', { name: 'Show on drawing' }).click()
  await proposal.getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(changes.getByText('Accepted', { exact: true })).toHaveCount(1)
  expect(server.calls.filter((call) => call.startsWith('POST /agent/harness/run?'))).toHaveLength(1)

  await page.getByRole('button', { name: 'P&ID Viewer', exact: true }).click()
  const recent = page.getByRole('button', { name: /feed\.pdf/ })
  await expect(recent.getByText('Harness run', { exact: true })).toBeVisible()
  const matchesBeforeReopen = server.calls.filter((call) => call.startsWith('POST /agent/jobs/match')).length
  await recent.click()
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible()
  await page.getByRole('tab', { name: /^Changes/ }).click()
  await expect(changes.getByText('Accepted', { exact: true })).toHaveCount(1)
  expect(server.calls.filter((call) => call.startsWith('POST /agent/jobs/match'))).toHaveLength(matchesBeforeReopen)
})
