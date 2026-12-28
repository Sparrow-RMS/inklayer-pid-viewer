import { expect, type Page } from '@playwright/test'
import { mockAgent, signInAndOpenDrawing } from './mockAgent'

export interface Region { id: string; label: string; page: number; bbox: [number, number, number, number] }
type Zoom = {
  zoomToRegion: (r: Region, o?: { animate?: boolean }) => Promise<void>
  toggleZoom: (r: Region) => Promise<void>
  clearZoom: () => Promise<void>
  onUserNavigate: (cb: () => void) => () => void
}
declare global { interface Window { __pidZoom: Zoom } }

/** Opens the mock's saved drawing; `pdf` replaces its (tiny) PDF. */
export async function openDrawing(page: Page, pdf?: Buffer) {
  await mockAgent(page, 'admin')
  if (pdf) await page.route('**/source.pdf', (route) => route.fulfill({ status: 200, contentType: 'application/pdf', body: pdf }))
  await signInAndOpenDrawing(page)
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 30_000 })
}

export const zoomTo = (page: Page, r: Region, animate = false) => page.evaluate(([region, a]) => window.__pidZoom.zoomToRegion(region as Region, { animate: a as boolean }), [r, animate] as const)

/** The page and the viewer's scroll area, in screen px. */
export const geometry = (page: Page) => page.evaluate(() => {
  const p = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')!
  const c = p.parentElement!.parentElement!
  const pr = p.getBoundingClientRect()
  const cr = c.getBoundingClientRect()
  return { page: { x: pr.left + p.clientLeft, y: pr.top + p.clientTop, w: p.clientWidth, h: p.clientHeight }, view: { x: cr.left + c.clientLeft, y: cr.top + c.clientTop, w: c.clientWidth, h: c.clientHeight } }
})

/** How much of the viewer the region fills (the larger side) and how far its centre is from the viewer's centre, as shares of the viewer. */
export async function measure(page: Page, r: Region) {
  const g = await geometry(page)
  const [x, y, w, h] = r.bbox
  const cx = g.page.x + (x + w / 2) * g.page.w
  const cy = g.page.y + (y + h / 2) * g.page.h
  return {
    fill: Math.max((w * g.page.w) / g.view.w, (h * g.page.h) / g.view.h),
    offX: Math.abs(cx - (g.view.x + g.view.w / 2)) / g.view.w,
    offY: Math.abs(cy - (g.view.y + g.view.h / 2)) / g.view.h,
    pageWidth: g.page.w,
  }
}

/** The region's on-screen rect fills 60-85% of the viewer and sits at its centre. */
export async function expectFilled(page: Page, r: Region) {
  const m = await measure(page, r)
  expect(m.fill, `${r.id} fill`).toBeGreaterThan(0.6)
  expect(m.fill, `${r.id} fill`).toBeLessThan(0.85)
  expect(m.offX, `${r.id} x offset`).toBeLessThan(0.06)
  expect(m.offY, `${r.id} y offset`).toBeLessThan(0.06)
}
