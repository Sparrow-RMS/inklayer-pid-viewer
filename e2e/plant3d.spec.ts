import { expect, test, type Page } from '@playwright/test'
import { mockAgent, signInAndOpenDrawing } from './mockAgent'

// "Nodes in 3D" (src/lib/plantScene3d.ts): dragging from a machine rotates, a tap selects, a drag never does.
const tank = (id: string, x: number) => ({ id, category: 'equipment', tag: id.toUpperCase(), type: 'Tank', x, y: 0.5, w: 0.08, h: 0.08, shape: 'vertical_vessel', diameterM: 4, heightM: 6, elevationM: 0, sizedBy: 'model' })
const SCENE = { jobId: 'plant-1', forms: { model: 'm', generatedAt: '2026-01-01T00:00:00Z' }, formsStale: false, pages: [{ pageIndex: 0, aspect: 0.7, pageWidthM: 60, items: [tank('e1', 0.3), tank('e2', 0.5), tank('e3', 0.7)], spans: [] }] }

const stage = (page: Page) => page.locator('.p3n-canvas')
const azimuth = async (page: Page) => Number(await stage(page).getAttribute('data-azimuth'))

/** Moves the mouse over the canvas until the hover label shows, i.e. until it is over a machine. */
async function machinePoint(page: Page) {
  const box = (await page.locator('.p3n-canvas canvas').boundingBox())!
  for (let y = box.y + box.height * 0.3; y < box.y + box.height * 0.8; y += 14) {
    for (let x = box.x + box.width * 0.2; x < box.x + box.width * 0.8; x += 14) {
      await page.mouse.move(x, y)
      await page.waitForTimeout(20)
      if (await page.locator('.p3n-hover').isVisible()) return { x, y }
    }
  }
  throw new Error('no machine found on screen')
}

test.beforeEach(async ({ page }) => {
  await mockAgent(page, 'admin')
  await page.route('**/agent/plant-scene/plant-1', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SCENE) }))
  await signInAndOpenDrawing(page)
  await page.getByRole('button', { name: '3D', exact: true }).click()
  await page.getByRole('menuitem', { name: /Nodes in 3D/ }).click()
  await expect(stage(page)).toHaveAttribute('data-controls-enabled', 'true')
})

test('a drag that starts on a machine rotates and never selects; controls stay enabled', async ({ page }) => {
  const at = await machinePoint(page)
  await expect(page.locator('.p3n-hover')).toHaveCSS('pointer-events', 'none')
  const before = await azimuth(page)
  await page.mouse.down()
  await expect(page.locator('.p3n-hover')).toBeHidden() // no hover while pressed
  for (let i = 1; i <= 30; i++) await page.mouse.move(at.x + i * 8, at.y + i)
  await expect(stage(page)).toHaveAttribute('data-controls-enabled', 'true')
  await page.mouse.up()
  expect(Math.abs((await azimuth(page)) - before)).toBeGreaterThan(0.05)
  await expect(page.locator('.p3n-info')).toHaveCount(0)
  await expect(stage(page)).toHaveAttribute('data-controls-enabled', 'true')
})

test('a tap on a machine selects it', async ({ page }) => {
  await machinePoint(page)
  await page.mouse.down()
  await page.mouse.up()
  await expect(page.locator('.p3n-info')).toContainText(/E\d/)
  await expect(stage(page)).toHaveAttribute('data-controls-enabled', 'true')
})
