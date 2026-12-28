import { test, expect, type Page } from '@playwright/test'
import { dev, openFile, runHarness, startScreen, stubServer } from './fixture'

// "Run Workflow instead", offered under a failed harness run, belongs to the drawing it was offered for.
const offer = (page: Page) => page.getByRole('button', { name: 'Run Workflow instead' })

/** The upload screen, with a harness run that fails and offers Workflow, and a Workflow run that never ends. */
async function setup(page: Page) {
  const stub = stubServer([dev('d1')], 0)
  await startScreen(page)
  await page.route('**/agent/**', stub.handler)
  await page.route('**/agent/harness/run*', (route) => route.fulfill({ contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'error', message: 'No budget left.', offerWorkflow: true }) + '\n' }))
  await page.route('**/agent/run*', async (route) => {
    stub.server.calls.push('POST /agent/run')
    await new Promise(() => {})
    return route.abort()
  })
  return stub.server
}

async function failedRun(page: Page) {
  await openFile(page, 'A.pdf')
  await runHarness(page)
  await page.getByRole('tab', { name: 'Chat' }).click()
  await expect(offer(page)).toBeEnabled()
}

test('the button is gone once another file is opened, and starts nothing there', async ({ page }) => {
  const server = await setup(page)
  await failedRun(page)
  await page.getByRole('button', { name: 'P&ID Viewer', exact: true }).click()
  await openFile(page, 'B.pdf')
  await page.getByRole('tab', { name: 'Chat' }).click()
  await expect(offer(page)).toHaveCount(0)
  expect(server.calls.filter((c) => c === 'POST /agent/run')).toEqual([])
})

test('the button is disabled while a run is going', async ({ page }) => {
  const server = await setup(page)
  await failedRun(page)
  await offer(page).click()
  await expect.poll(() => server.calls.filter((c) => c === 'POST /agent/run').length).toBe(1)
  await expect(offer(page)).toBeDisabled()
})
