import { expect, test, type Page } from '@playwright/test'
import { mockAgent, PDF, seedSession, type Role } from '../mockAgent'

const DRAWING = 'Open a P&ID drawing'
const RECENT = 'Recent drawings'
const CHOOSE = 'Choose PDF'
const VIEWER_PAGE = '.pdfViewer .page[data-page-number="1"][data-loaded]'

async function openStart(page: Page, role: Role) {
  const agent = await mockAgent(page, role, [], { harness: true })
  await seedSession(page, role)
  await page.goto('/viewer', { waitUntil: 'domcontentloaded' })
  return agent
}

test('an admin can choose a PDF, find Recent drawings and open Bots from the start screen', async ({ page }) => {
  await openStart(page, 'admin')

  const dropZone = page.getByRole('region', { name: DRAWING })
  await expect(dropZone.getByRole('heading', { name: DRAWING })).toBeVisible()
  await expect(dropZone.getByText('Drop a PDF here, or choose a file.')).toBeVisible()
  await expect(dropZone.getByRole('button', { name: CHOOSE })).toBeEnabled()

  const recent = page.getByRole('region', { name: RECENT })
  await expect(recent.getByText('plant.pdf', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Set up Bots' }).click()
  await expect(page.getByRole('dialog', { name: 'Bots', exact: true })).toBeVisible()
})

test('a member cannot choose or drop a new PDF and can still see Recent drawings', async ({ page }) => {
  const { calls } = await openStart(page, 'member')

  const dropZone = page.getByRole('region', { name: DRAWING })
  const choose = dropZone.getByRole('button', { name: CHOOSE })
  await expect(choose).toBeDisabled()
  await expect(choose).toHaveAttribute('title', "Viewers/Members can't do this")

  const dataTransfer = await page.evaluateHandle((pdf) => {
    const transfer = new DataTransfer()
    transfer.items.add(new File([pdf], 'new-drawing.pdf', { type: 'application/pdf' }))
    return transfer
  }, PDF)
  await dropZone.dispatchEvent('dragenter', { dataTransfer })
  await dropZone.dispatchEvent('dragover', { dataTransfer })
  await dropZone.dispatchEvent('drop', { dataTransfer })
  await dataTransfer.dispose()

  await expect(choose).toBeDisabled()
  const recent = page.getByRole('region', { name: RECENT })
  await expect(recent.getByText('plant.pdf', { exact: true })).toBeVisible()
  await expect(page.locator(VIEWER_PAGE)).toHaveCount(0)
  expect(calls.some((call) => call.includes('/agent/jobs/match'))).toBe(false)
})

test('picking a PDF opens the viewer', async ({ page }) => {
  await openStart(page, 'admin')

  const choose = page.getByRole('button', { name: CHOOSE })
  const [picker] = await Promise.all([page.waitForEvent('filechooser'), choose.click()])
  await picker.setFiles({ name: 'new-drawing.pdf', mimeType: 'application/pdf', buffer: Buffer.from(PDF) })

  await expect(page.locator(VIEWER_PAGE)).toBeVisible({ timeout: 60_000 })
  await expect(choose).toHaveCount(0)
})

test('Recent shows the Harness run chip on its saved drawing', async ({ page }) => {
  await openStart(page, 'admin')

  const recent = page.getByRole('region', { name: RECENT })
  const harness = recent.getByRole('button', { name: /^harness\.pdf/ })
  await expect(harness.getByText('Harness run', { exact: true })).toBeVisible()
  const workflow = recent.getByRole('button', { name: /^plant\.pdf/ })
  await expect(workflow).toBeVisible()
  await expect(workflow.getByText('Harness run', { exact: true })).toHaveCount(0)
})

test('the Import screen is the same colour as the shell around it', async ({ page }) => {
  await openStart(page, 'admin')
  const color = (selector: string) => page.locator(selector).first().evaluate((el) => getComputedStyle(el).backgroundColor)
  expect(await color('.upload-screen')).toBe(await color('.dashboard-sidebar')) // the shell's nav: white
})
