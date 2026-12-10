import { test, expect, type Page } from '@playwright/test'
import { emulateTheme, NODE, openJob } from './fixture'
import { shot } from './shot'

// Task 6: route arrows (white halo, chevrons, N chip at the start). Screenshots in docs/ui-screenshots/04-arrows/.
const TASK = '04-arrows'
const ROUTE = [{ x: 0.15, y: 0.3 }, { x: 0.6, y: 0.3 }, { x: 0.6, y: 0.55 }]
const ROUTE_NODE = { ...NODE, routes: [{ entityId: 'r1', points: ROUTE, flow: true }] }
const page1 = (page: Page) => page.locator('.pdfViewer .page[data-page-number="1"]')
const loaded = (page: Page) => expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 30000 })
const both = async (page: Page, name: string) => {
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, name)
  }
  await emulateTheme(page, 'light')
}

/** The painted annotations, read from the annotator's Konva stage (bots' shell has no "Log annotations" action): each shape group, serialized. */
async function annotations(page: Page): Promise<{ id: string; extensions: { konva: { serialized: string } } }[]> {
  await loaded(page)
  return page.evaluate(() => {
    const konva = (window as unknown as { Konva: { stages: { find: (selector: string) => { id: () => string; toJSON: () => string }[] }[] } }).Konva
    return konva.stages.flatMap((stage) => stage.find('.InkLayer_Annotator_shape_group').map((g) => ({ id: g.id(), extensions: { konva: { serialized: g.toJSON() } } })))
  })
}

test('a route is drawn as arrow, halo, chevrons and chip, with the arrow first', async ({ page }) => {
  await openJob(page, { node: ROUTE_NODE })
  const [route] = await annotations(page)
  const group = JSON.parse(route.extensions.konva.serialized)
  expect(group.children.map((c: { className: string }) => c.className)).toEqual(['Arrow', 'Path', 'Path', 'Label']) // arrow stays children[0]: InkLayer's export and transformer read it
  const [, halo, chevrons] = group.children
  expect(halo.attrs.stroke).toBe('white')
  expect(halo.attrs.strokeWidth).toBe(group.children[0].attrs.strokeWidth + 4)
  expect(halo.attrs.globalCompositeOperation).toBe('destination-over')
  expect(chevrons.attrs.data.match(/M/g).length).toBeGreaterThan(1) // one M per chevron
  expect(group.children[3].children[1].attrs.text).toBe('N1') // Task 5's chip, reused: no second chip
  await both(page, 'route-pending')
})

test('a route with an unknown direction has no chevrons', async ({ page }) => {
  await openJob(page, { node: { ...NODE, routes: [{ entityId: 'r1', points: ROUTE, flow: false }] } })
  await expect.poll(async () => (await annotations(page)).length).toBe(1)
  const [route] = await annotations(page)
  expect(JSON.parse(route.extensions.konva.serialized).children.map((c: { className: string }) => c.className)).toEqual(['Arrow', 'Path', 'Label'])
})

test('an accepted route is solid; hovering it does not remount the annotator', async ({ page }) => {
  await openJob(page, { node: ROUTE_NODE })
  expect(JSON.parse((await annotations(page))[0].extensions.konva.serialized).children[0].attrs.dash).toEqual([10, 6]) // pending: dashed
  await page.getByRole('tab', { name: 'Chat' }).click() // the node card (Accept the node) is in the Chat tab
  await page.locator('.node-card').getByRole('button', { name: 'Accept', exact: true }).click()
  await expect.poll(async () => JSON.parse((await annotations(page))[0].extensions.konva.serialized).children[0].attrs.dash).toBeUndefined() // accepted: solid (the annotator remounts once on the click)
  const box = (await page1(page).boundingBox())!
  await page1(page).evaluate((el) => { el.dataset.probe = 'same' })
  for (const [fx, fy] of [[0.3, 0.3], [0.6, 0.4], [0.5, 0.8]]) {
    await page.mouse.move(box.x + box.width * fx, box.y + box.height * fy)
    await page.waitForTimeout(150)
  }
  await expect(page1(page)).toHaveAttribute('data-probe', 'same') // the same page element: no remount
  await page.mouse.move(box.x + box.width * 0.3, box.y + box.height * 0.3)
  await both(page, 'route-accepted')
})

test('the Both / A / B overlay of a node move', async ({ page }) => {
  await openJob(page, { node: ROUTE_NODE, moveCard: true })
  await loaded(page)
  const rows = (n1: string[], n3: string[]) => ({ entities: [], interlocks: [], nodes: [{ localId: 'N1', entityIds: n1 }, { localId: 'N3', entityIds: n3 }] })
  const routeOf = (nodeId: string) => ({ id: 'r1', nodeId, pageIndex: 0, points: ROUTE, flow: true })
  await page.route('**/review/cards/cmove/preview', (route) => route.fulfill({ json: { before: rows(['e1'], []), after: rows([], ['e1']), nodeRoutes: { before: [routeOf('N1')], after: [routeOf('N3')] } } }))
  await page.getByRole('tab', { name: /^Changes/ }).click()
  await page.getByRole('article', { name: 'Move items to node N3' }).getByRole('button', { name: 'Show on drawing' }).click()
  const controls = page.getByRole('group', { name: 'Node overlay' })
  for (const [mode, name] of [['Both', 'overlay-both'], ['A · Before', 'overlay-a'], ['B · After', 'overlay-b']]) {
    await controls.getByRole('button', { name: mode }).click()
    await expect(controls.getByRole('button', { name: mode })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('[data-focus-overlay] [data-node-route]')).toHaveCount(mode === 'Both' ? 2 : 1)
    await both(page, name)
  }
})
