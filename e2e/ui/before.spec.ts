import { test, expect } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { emulateTheme, openJob, startScreen } from './fixture'
import { shot as takeShot } from './shot'

// Task 1: the UI as it is before the redesign, for comparison. Folder docs/ui-screenshots/00-before/.
const TASK = '00-before'
// These are the unmodified UI: once they exist they are kept (a later run would photograph the new UI). UI_BEFORE=1 retakes them.
const kept = fs.existsSync(path.resolve(import.meta.dirname, '../../docs/ui-screenshots', TASK)) && process.env.UI_BEFORE !== '1'
const shot: typeof takeShot = kept ? async () => {} : takeShot

test('captures the current UI for comparison', async ({ page }) => {
  await startScreen(page)
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'start')
  }
  await emulateTheme(page, 'light')
  await openJob(page)
  // The merge menu opens on a click on a painted node: try its label, then its dashed border, then its inside.
  const box = (await page.locator('.pdfViewer .page[data-page-number="1"]').boundingBox())!
  await page.getByTitle('Select', { exact: true }).click()
  for (const [fx, fy] of [[0.25, 0.082], [0.2, 0.1], [0.1, 0.2], [0.2, 0.2]]) {
    await page.mouse.move(box.x + box.width * fx, box.y + box.height * fy)
    await page.mouse.down()
    await page.mouse.up()
    if (await page.locator('.node-merge-menu').isVisible()) break
    await page.waitForTimeout(300)
  }
  const menuOpen = await page.locator('.node-merge-menu').isVisible()
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'viewer')
  }
  await emulateTheme(page, 'light')
  if (menuOpen) for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'node-menu')
  }
  await emulateTheme(page, 'light')
  await page.keyboard.press('Escape')
  await page.getByRole('tab', { name: 'Chat' }).click() // the node cards, with the worksheet button, sit in the Chat tab since Task 7
  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  await expect(page.getByRole('region', { name: /HAZOP worksheet for Feed line/ })).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'worksheet')
  }
})
