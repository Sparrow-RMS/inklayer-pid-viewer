import { expect, test, type Page } from '@playwright/test'
import { dev, openFile, stubServer } from './fixture'
import { seedSession } from '../mockAgent'

// Export PDF in the dock: a real PDF downloads; when the export fails, a toast says why and the button comes back.
async function open(page: Page) {
  const stub = stubServer([dev('d1')], 4)
  await seedSession(page, 'admin')
  await page.route('**/agent/**', stub.handler)
  await page.goto('/viewer', { waitUntil: 'domcontentloaded', timeout: 120000 })
  await openFile(page)
}

test('Export PDF downloads the annotated PDF', async ({ page }) => {
  await open(page)
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export PDF' }).click()
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/i)
  await expect(page.getByRole('button', { name: 'Export PDF' })).toHaveAttribute('aria-busy', 'false')
})

test('a failed Export PDF shows an error toast, and the button comes back', async ({ page }) => {
  await open(page)
  await page.evaluate(() => { // the library builds the file as a PDF Blob: make that fail, after the drawing has loaded
    const RealBlob = window.Blob
    window.Blob = function (parts?: BlobPart[], options?: BlobPropertyBag) {
      if (options?.type === 'application/pdf') throw new Error('disk full')
      return new RealBlob(parts, options)
    } as unknown as typeof Blob
  })
  await page.getByRole('button', { name: 'Export PDF' }).click()
  const toast = page.getByRole('alert').filter({ hasText: 'Could not export the PDF' })
  await expect(toast).toBeVisible()
  await expect(toast).toContainText('disk full')
  await expect(page.getByRole('button', { name: 'Export PDF' })).toBeEnabled() // not stuck spinning
  await toast.getByRole('button', { name: 'Dismiss' }).click()
  await expect(toast).toHaveCount(0)
})

test('Export PDF shows a spinner while it runs, and the dock does not move', async ({ page }) => {
  await open(page)
  const exportBtn = page.getByRole('button', { name: 'Export PDF' })
  await expect(exportBtn).toBeVisible()
  await expect.poll(async () => JSON.stringify(await exportBtn.boundingBox())).not.toBe('null') // laid out
  const before = await exportBtn.boundingBox()
  await exportBtn.evaluate((el) => { // record the busy flag: a fast export could finish between two polls
    const seen: string[] = []
    ;(window as unknown as { exportBusy: string[] }).exportBusy = seen
    new MutationObserver(() => seen.push(`${el.getAttribute('aria-busy')}|${el.querySelector('[role=status]') ? 'spinner' : 'icon'}`)).observe(el, { attributes: true, childList: true, subtree: true })
  })
  const download = page.waitForEvent('download')
  await exportBtn.click()
  await download
  await expect.poll(() => page.evaluate(() => (window as unknown as { exportBusy: string[] }).exportBusy.join(','))).toContain('true|spinner')
  await expect(page.getByRole('button', { name: 'Export PDF' })).toHaveAttribute('aria-busy', 'false') // done: the icon is back
  expect(await page.getByRole('button', { name: 'Export PDF' }).boundingBox()).toEqual(before)
})
