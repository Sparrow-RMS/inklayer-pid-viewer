import { expect, test } from '@playwright/test'
import { expectFilled, geometry, measure, openDrawing, zoomTo, type Region } from './viewportZoomHelpers'

// Persistent viewport zoom (src/lib/viewportZoom.ts) on the mock's one-page drawing. Generic boxes, [x, y, w, h] in page fractions.
const box = (id: string, bbox: Region['bbox']): Region => ({ id, label: `region ${id}`, page: 0, bbox })
const REGIONS = [
  box('corner', [0.05, 0.09, 0.3, 0.3]), box('mid', [0.4, 0.4, 0.25, 0.3]), box('wide', [0.3, 0.1, 0.4, 0.15]),
  box('tall', [0.8, 0.5, 0.15, 0.45]), box('bottom-right', [0.65, 0.65, 0.3, 0.3]),
]
const label = (page: import('@playwright/test').Page) => page.locator('.ds-zoom-label')
const fitWidth = (page: import('@playwright/test').Page) => page.evaluate(() => {
  const p = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')!
  const c = p.parentElement!.parentElement!
  return p.clientWidth * Math.min((c.clientWidth - 40) / p.clientWidth, (c.clientHeight - 5) / p.clientHeight)
})

test.beforeEach(async ({ page }) => { await openDrawing(page) })

for (const r of REGIONS) {
  test(`zoom to ${r.id} fills and centres it and shows the label`, async ({ page }) => {
    await zoomTo(page, r)
    await expectFilled(page, r)
    await expect(label(page)).toContainText(`region ${r.id} · `)
    await expect(label(page)).toContainText('×')
    await expect(label(page).getByRole('button', { name: 'Fit sheet' })).toBeVisible()
  })
}

test('the animated zoom settles on the same view', async ({ page }) => {
  await zoomTo(page, REGIONS[1], true)
  await expectFilled(page, REGIONS[1])
})

test('toggling the same region, Fit sheet and Esc return to the fitted page', async ({ page }) => {
  const fit = await fitWidth(page)
  const r = REGIONS[1]
  await zoomTo(page, r)
  expect((await measure(page, r)).pageWidth).toBeGreaterThan(fit * 1.5)
  await page.evaluate((region) => window.__pidZoom.toggleZoom(region), r)
  await expect(label(page)).toHaveCount(0)
  expect((await measure(page, r)).pageWidth / fit).toBeGreaterThan(0.9)
  expect((await measure(page, r)).pageWidth / fit).toBeLessThan(1.04)

  await zoomTo(page, r)
  await label(page).getByRole('button', { name: 'Fit sheet' }).click()
  await expect(label(page)).toHaveCount(0)
  await expect.poll(async () => (await measure(page, r)).pageWidth / fit).toBeLessThan(1.04)

  await zoomTo(page, r)
  await page.keyboard.press('Escape')
  await expect(label(page)).toHaveCount(0)
  await expect.poll(async () => (await measure(page, r)).pageWidth / fit).toBeLessThan(1.04)
})

test('Esc is left alone while typing in a field', async ({ page }) => {
  await zoomTo(page, REGIONS[1])
  await page.evaluate(() => { const i = document.createElement('input'); i.id = 'probe'; document.body.appendChild(i); i.focus() })
  await page.keyboard.press('Escape')
  await expect(label(page)).toBeVisible()
})

test('resizing the window re-applies the zoom', async ({ page }) => {
  const r = REGIONS[1]
  await zoomTo(page, r)
  await page.setViewportSize({ width: 1000, height: 640 })
  await expect.poll(async () => { const m = await measure(page, r); return m.fill > 0.6 && m.fill < 0.85 && m.offX < 0.06 && m.offY < 0.06 ? 'ok' : JSON.stringify(m) }).toBe('ok')
})

test('a user wheel zoom keeps the label and reports the navigation', async ({ page }) => {
  const r = REGIONS[1]
  await page.evaluate(() => {
    const w = window as unknown as { navigated: number }
    w.navigated = 0
    window.__pidZoom.onUserNavigate(() => { w.navigated++ })
  })
  await zoomTo(page, r)
  const navigated = () => page.evaluate(() => (window as unknown as { navigated: number }).navigated)
  expect(await navigated()).toBe(0) // our own synthetic wheel is not the user's
  const before = (await geometry(page)).page.w
  const g = await geometry(page)
  await page.mouse.move(g.view.x + g.view.w / 2, g.view.y + g.view.h / 2)
  await page.keyboard.down('Control')
  await page.mouse.wheel(0, -300)
  await page.keyboard.up('Control')
  await expect.poll(async () => (await geometry(page)).page.w).toBeGreaterThan(before)
  await expect(label(page)).toContainText(`region ${r.id}`)
  expect(await navigated()).toBeGreaterThan(0)
})

test('reduced motion: the zoom lands at once, no animation', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const r = REGIONS[1]
  const widths = await page.evaluate(async (region) => {
    const p = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')!
    const start = p.clientWidth
    const done = window.__pidZoom.zoomToRegion(region, { animate: true })
    const right = p.clientWidth // measured in the same task the zoom started in
    await done
    return { start, right, end: p.clientWidth }
  }, r)
  expect(widths.right).toBe(widths.end)
  expect(widths.end).toBeGreaterThan(widths.start * 1.2)
  await expectFilled(page, r)
})

const padding = (page: import('@playwright/test').Page) => page.evaluate(() => { const v = document.querySelector<HTMLElement>('.pdfViewer')!; return [v.style.padding, v.style.width] })

test('a wheel during the way back to the fitted page still takes the zoom padding off', async ({ page }) => {
  await zoomTo(page, REGIONS[1])
  expect((await padding(page))[0]).not.toBe('')
  await page.evaluate(async () => {
    const back = window.__pidZoom.clearZoom() // animated: it takes 450 ms
    document.querySelector('.pdfViewer')!.parentElement!.dispatchEvent(new WheelEvent('wheel', { deltaY: 10, bubbles: true })) // the user takes over
    await back
  })
  expect(await padding(page)).toEqual(['', '']) // the tag may still say Custom view: the wheel made the view a custom one
})

test('Nodes toggled while zoomed leaves the fitted page where it was, not half a view off', async ({ page }) => {
  const dock = page.getByRole('toolbar', { name: 'Drawing tools' })
  await zoomTo(page, REGIONS[1])
  await page.evaluate(() => window.__pidZoom.clearZoom())
  await expect.poll(async () => (await padding(page))[0]).toBe('')
  const fitted = (await geometry(page)).page
  await zoomTo(page, REGIONS[1])
  await dock.getByRole('button', { name: /^Nodes/ }).click()
  await expect(dock.getByRole('button', { name: /^Nodes/ })).toBeEnabled() // the drawing is rebuilt and ready again
  await expect.poll(async () => { const g = (await geometry(page).catch(() => null))?.page; return g ? Math.max(Math.abs(g.x - fitted.x), Math.abs(g.y - fitted.y), Math.abs(g.w - fitted.w)) : 1e9 }, { timeout: 10_000 }).toBeLessThan(25)
})
