import { test, expect, type Page } from '@playwright/test'
import { openFile, openJob, runHarness, stubServer, dev } from './fixture'
import { seedSession } from '../mockAgent'

// The rule (src/design/README.md): every loading state and transition step shows a spinner or the words "Loading…" / "Checking…".
// Each test holds one /agent response back, looks for the status, then lets the response go and sees the status leave.
type Hold = (url: URL, method: string) => boolean

/** Holds back every request `matches` picks until the returned function is called. Register it after the stub's own route (the later route wins). */
async function hold(page: Page, matches: Hold) {
  let release!: () => void
  const gate = new Promise<void>((r) => (release = r))
  await page.route('**/*', async (route) => {
    const request = route.request()
    if (!matches(new URL(request.url()), request.method())) return route.fallback()
    await gate
    return route.fallback()
  })
  return release
}

const status = (page: Page, name: string) => page.getByRole('status', { name, exact: true })

/** Held-back start: the viewer on a fresh file, its chat history or review not answered until released. */
async function startHeld(page: Page, matches: Hold) {
  const stub = stubServer([dev('d1')], 4)
  await seedSession(page, 'admin')
  await page.route('**/agent/**', stub.handler)
  const release = await hold(page, matches)
  await page.goto('/viewer', { waitUntil: 'domcontentloaded', timeout: 120000 })
  await openFile(page)
  return release
}

test('a file that is opening shows "Opening this drawing…" in the Chat until its saved work is back', async ({ page }) => {
  const release = await startHeld(page, (u, m) => m === 'GET' && u.pathname.startsWith('/agent/chat/'))
  await page.getByRole('tab', { name: 'Chat' }).click()
  await expect(status(page, 'Opening this drawing…')).toBeVisible()
  release()
  await expect(status(page, 'Opening this drawing…')).toHaveCount(0)
})

test('Questions and Changes say Loading… while the review is on its way', async ({ page }) => {
  let reviews = 0
  const release = await startHeld(page, (u) => u.pathname.endsWith('/review') && ++reviews === 2) // the 1st is the run's own check that the job loads; the 2nd is the sidebar's
  await runHarness(page)
  await expect.poll(() => reviews).toBe(2) // the job is open and its review is out
  await page.getByRole('tab', { name: /^Questions/ }).click()
  await expect(status(page, 'Loading questions…')).toBeVisible()
  await page.getByRole('tab', { name: /^Changes/ }).click()
  await expect(status(page, 'Loading changes…')).toBeVisible()
  release()
  await expect(status(page, 'Loading changes…')).toHaveCount(0)
  await page.getByRole('tab', { name: /^Questions/ }).click()
  await expect(status(page, 'Loading questions…')).toHaveCount(0)
  await expect(page.getByText('0 of 4 answered')).toBeVisible()
})

test('Send answers shows Sending… until the server answers', async ({ page }) => {
  await openJob(page)
  const q = page.getByRole('region', { name: 'Question i1' })
  await q.locator('summary').click()
  await q.getByLabel('Answer to i1').fill('TK-01')
  await q.getByRole('button', { name: 'Save answer' }).click()
  const release = await hold(page, (u, m) => m === 'POST' && u.pathname.endsWith('/review/send'))
  await page.getByRole('button', { name: 'Send answers', exact: true }).click()
  await expect(status(page, 'Sending…')).toBeVisible()
  release()
  await expect(status(page, 'Sending…')).toHaveCount(0)
})

test('Accept on a change card shows Saving… until the server answers', async ({ page }) => {
  await openJob(page)
  await page.getByRole('tab', { name: /^Changes/ }).click()
  const c1 = page.getByRole('tabpanel', { name: /Changes/ }).getByRole('article', { name: 'Set the tag to TK-01' })
  await c1.getByRole('button', { name: 'Show on drawing' }).click()
  const release = await hold(page, (u, m) => m === 'POST' && u.pathname.endsWith('/cards/c1/accept'))
  await c1.getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(c1.getByRole('status', { name: 'Saving…' })).toBeVisible()
  release()
  await expect(c1.getByRole('status', { name: 'Saving…' })).toHaveCount(0)
})

test('the worksheet shows Saving… for a write and Exporting… for the Excel file', async ({ page }) => {
  await openJob(page)
  await page.getByRole('tab', { name: 'Chat' }).click()
  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  const ws = page.getByRole('dialog', { name: /HAZOP worksheet for Feed line/ })
  await expect(ws).toBeVisible()
  const releaseExport = await hold(page, (u) => u.pathname.endsWith('/worksheet.xlsx'))
  await ws.getByRole('button', { name: 'Export Excel' }).click()
  await expect(ws.getByRole('button', { name: 'Exporting…' })).toBeVisible()
  releaseExport()
  await expect(ws.getByRole('button', { name: 'Export Excel' })).toBeVisible()
  const releaseWrite = await hold(page, (u, m) => m !== 'GET' && u.pathname.includes('/hazop/'))
  await ws.getByRole('button', { name: 'Add deviation' }).click()
  await expect(ws.getByRole('status', { name: 'Saving…' })).toBeVisible()
  releaseWrite()
  await expect(ws.getByRole('status', { name: 'Saving…' })).toHaveCount(0)
})

test('Nodes in 3D says Loading… while its code downloads', async ({ page }) => {
  await openJob(page)
  const release = await hold(page, (u) => /PlantNodes3D/.test(u.pathname))
  await page.getByRole('button', { name: '3D', exact: true }).click()
  await page.getByRole('menuitem', { name: /Nodes in 3D/ }).click()
  await expect(status(page, 'Loading the 3D view…')).toBeVisible()
  release()
  await expect(status(page, 'Loading the 3D view…')).toHaveCount(0)
})
