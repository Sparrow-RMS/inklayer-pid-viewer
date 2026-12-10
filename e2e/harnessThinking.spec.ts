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

test('progress lines fold into one thinking block, which ends as "Worked for"', async ({ page }) => {
  await runHarness(page, [
    { type: 'started', runId: 'run-1' },
    progress('tool: execute python kit/render.py 0 0 1 1', 46, 0.05),
    progress('tool: read_file scratch/whole.png', 60, 0.06),
    progress('region loading box: started', 98, 0.09),
    { type: 'result', jobId: HJOB, message: 'Harness complete' },
  ])
  await expect(thinking(page)).toHaveCount(1)
  await expect(thinking(page).locator('summary')).toContainText('Worked for 1m 38s, $0.09 · 3 steps')
  await thinking(page).locator('summary').click()
  for (const line of ['kit/render.py 0 0 1 1', 'read_file scratch/whole.png', 'region loading box: started']) await expect(thinking(page)).toContainText(line)
  await expect(page.getByText(/^Harness: /)).toHaveCount(0)
})

test('while it runs, the summary shows the latest line', async ({ page }) => {
  // No result and no error: the stream ends but the run is still 'running', so the block stays live on its last line.
  await runHarness(page, [{ type: 'started', runId: 'run-1' }, progress('tool: first', 5, 0.01), progress('tool: second', 9, 0.02)])
  await expect(thinking(page)).toHaveCount(1)
  await expect(thinking(page).locator('summary')).toContainText('tool: second')
  await expect(thinking(page).locator('summary')).not.toContainText('tool: first')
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
