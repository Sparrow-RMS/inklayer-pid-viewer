import { expect, test } from '@playwright/test'
import { mockAgent, signInAndOpenDrawing } from './mockAgent'

const lines = [
  { type: 'queued', runId: 'r1', jobId: 'plant-1', ahead: 0 },
  { type: 'started', runId: 'r1' },
  { type: 'run', jobId: 'plant-1', cached: false },
  { type: 'progress', message: '  ! Step 1: some parts of the drawing could not be read. The AI service rejected this request. Please contact Sparrow support.' },
  { type: 'error', message: 'The AI service rejected this request. Please contact Sparrow support.' },
]

test('a failed run shows the public message and no server hint', async ({ page }) => {
  await mockAgent(page, 'admin')
  await page.route('**/agent/run?*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/x-ndjson', body: lines.map((l) => JSON.stringify(l)).join('\n') + '\n' }))
  await signInAndOpenDrawing(page)

  await page.getByRole('button', { name: 'Run HAZOP pipeline' }).click()

  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Step 1: some parts of the drawing could not be read')).toBeVisible()
  await expect(dialog.getByText('The AI service rejected this request. Please contact Sparrow support.').first()).toBeVisible()
  await dialog.getByRole('button', { name: 'Close', exact: true }).first().click()
  await expect(page.getByText('HAZOP pipeline failed: The AI service rejected this request. Please contact Sparrow support.')).toBeVisible()
  await expect(page.getByText(/agent server|hazop-agent serve/)).toHaveCount(0)
})
