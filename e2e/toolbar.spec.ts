import http from 'node:http'
import type { AddressInfo } from 'node:net'
import { expect, test, type Page } from '@playwright/test'
import { mockAgent, signInAndOpenDrawing, type Role } from './mockAgent'

async function openDrawing(page: Page, role: Role) {
  await mockAgent(page, role)
  await signInAndOpenDrawing(page)
}

test('dock never scrolls and the node list jumps the chat to that node', async ({ page }) => {
  await openDrawing(page, 'admin')

  // The last button must end before the sidebar starts (nothing hidden behind it, no scrollbar).
  const last = await page.getByRole('button', { name: 'Export PDF' }).boundingBox()
  const sidebar = await page.getByRole('complementary', { name: 'Sidebar' }).boundingBox()
  expect(last!.x + last!.width).toBeLessThanOrEqual(sidebar!.x)

  // From another tab, the jump brings the Chat tab back, then scrolls to the node's card.
  await page.getByRole('tab', { name: /Questions/ }).click()
  await page.getByRole('button', { name: 'Jump to node in chat' }).click()
  await page.getByRole('menuitem').first().click()
  await expect(page.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.locator('[data-node-number="1"]')).toBeInViewport()
})

test('run options menu: harness run is admin only, Esc closes it and gives focus back', async ({ page }) => {
  await openDrawing(page, 'admin')
  const options = page.getByRole('button', { name: 'Run options' })
  await options.click()
  await expect(page.getByRole('menuitem', { name: /Workflow/ })).toBeEnabled()
  await expect(page.getByRole('menuitem', { name: /Harness run \(paid\)/ })).toBeEnabled()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
  await expect(options).toBeFocused()
})

test('run options menu: a member sees the harness run disabled with the reason', async ({ page }) => {
  await openDrawing(page, 'member')
  await page.getByRole('button', { name: 'Run options' }).click()
  const harness = page.getByRole('menuitem', { name: /Harness run \(paid\)/ })
  await expect(harness).toBeDisabled()
  await expect(harness).toHaveAttribute('title', /can't do this/)
})

test('dock never scrolls at 1280 while a run is in progress', async ({ page }) => {
  // A tiny agent that starts a run (the "run" event) and then stays quiet, so the toolbar shows its progress button.
  const hold = http.createServer((req, res) => {
    const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }
    if (req.method === 'OPTIONS') return res.writeHead(204, cors).end()
    res.writeHead(200, { ...cors, 'content-type': 'application/x-ndjson' })
    res.write('{"type":"run","jobId":"held-000000000000","cached":false}\n')
  })
  await new Promise<void>((done) => hold.listen(0, '127.0.0.1', done))
  try {
    const { port } = hold.address() as AddressInfo
    await openDrawing(page, 'admin')
    await page.route('**/agent/run*', (route) => route.continue({ url: `http://127.0.0.1:${port}/run` }))
    await page.getByRole('button', { name: 'Run options' }).click()
    await page.getByRole('menuitem', { name: /Workflow/ }).click()
    await expect(page.getByRole('button', { name: /Running/ })).toBeVisible()
    const last = await page.getByRole('button', { name: 'Export PDF' }).boundingBox()
    const sidebar = await page.getByRole('complementary', { name: 'Sidebar' }).boundingBox()
    expect(last!.x + last!.width).toBeLessThanOrEqual(sidebar!.x)
  } finally {
    hold.closeAllConnections()
    hold.close()
  }
})

test('Export PDF shows a spinner while it runs, and the dock does not move', async ({ page }) => {
  await openDrawing(page, 'admin')
  const exportBtn = page.getByRole('button', { name: 'Export PDF' })
  const before = await exportBtn.boundingBox()
  // Record the busy flag: the export can finish before a poll would see it.
  await exportBtn.evaluate((el) => {
    const seen: string[] = []
    ;(window as unknown as { exportBusy: string[] }).exportBusy = seen
    new MutationObserver(() => seen.push(`${el.getAttribute('aria-busy')}|${el.querySelector('[role=status]') ? 'spinner' : 'icon'}`)).observe(el, { attributes: true, childList: true, subtree: true })
  })
  await exportBtn.click()
  await expect.poll(() => page.evaluate(() => (window as unknown as { exportBusy: string[] }).exportBusy.join(','))).toContain('true|spinner')
  await expect(page.getByRole('button', { name: 'Export PDF' })).toHaveAttribute('aria-busy', 'false') // done: the icon is back
  const after = await page.getByRole('button', { name: 'Export PDF' }).boundingBox()
  expect(after).toEqual(before)
})
