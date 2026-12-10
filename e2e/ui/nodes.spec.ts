import { test, expect, type Page } from '@playwright/test'
import { emulateTheme, openJob } from './fixture'
import { shot } from './shot'

// Task 5: the dock, the node chips and the node menu. Screenshots in docs/ui-screenshots/03-nodes/.
const TASK = '03-nodes'
const both = async (page: Page, name: string) => {
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, name)
  }
  await emulateTheme(page, 'light')
}
const dock = (page: Page) => page.getByRole('toolbar', { name: 'Drawing tools' })
const menu = (page: Page) => page.getByRole('menu', { name: /N1 Feed line/ })

/** The merge menu opens on a click on a painted node (the fixture's only node, a box at 10-30% of the page): try its inside, border and label. */
async function openNodeMenu(page: Page) {
  const box = (await page.locator('.pdfViewer .page[data-page-number="1"]').boundingBox())!
  await page.getByTitle('Select', { exact: true }).click()
  for (const [fx, fy] of [[0.2, 0.2], [0.2, 0.1], [0.1, 0.2], [0.25, 0.082]]) {
    await page.mouse.move(box.x + box.width * fx, box.y + box.height * fy)
    await page.mouse.down()
    await page.mouse.up()
    if (await menu(page).isVisible()) return
    await page.waitForTimeout(300)
  }
  await expect(menu(page)).toBeVisible()
}

/** Annotations the annotator holds now, read through More actions > Log annotations to console. */
async function annotations(page: Page): Promise<{ meta: { authorId: { name: string } } }[]> {
  const logged = page.waitForEvent('console', (m) => m.text().includes('current annotations'))
  await page.getByRole('button', { name: 'More actions' }).click()
  await page.getByRole('menuitem', { name: 'Log annotations to console' }).click()
  return (await logged).args()[1].jsonValue()
}

test('dock holds Nodes and Comment on selection', async ({ page }) => {
  await openJob(page)
  await expect(dock(page).getByRole('button', { name: 'Nodes' })).toHaveAttribute('aria-pressed', 'true')
  const comment = dock(page).getByRole('button', { name: 'Comment on selection' })
  await expect(comment).toHaveAttribute('aria-pressed', 'false')
  await comment.click()
  await expect(comment).toHaveAttribute('aria-pressed', 'true')
  await comment.click()
  await both(page, 'dock')
})

test('Nodes off hides the node boxes and on brings them back', async ({ page }) => {
  await openJob(page)
  await expect.poll(async () => (await annotations(page)).length).toBe(1) // the nodes are painted a moment after the sidebar loads
  const nodes = dock(page).getByRole('button', { name: 'Nodes' })
  await nodes.click()
  await expect(nodes).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 30000 })
  expect(await annotations(page)).toHaveLength(0)
  await both(page, 'nodes-off')
  await nodes.click()
  await expect(nodes).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 30000 })
  expect(await annotations(page)).toHaveLength(1)
})

test('a node is named on hover and carries an N label', async ({ page }) => {
  await openJob(page)
  await expect.poll(async () => (await annotations(page))[0]?.meta.authorId.name).toBe('Feed line') // the name InkLayer shows when the pointer rests on the node
  const box = (await page.locator('.pdfViewer .page[data-page-number="1"]').boundingBox())!
  await page.mouse.move(box.x + box.width * 0.2, box.y + box.height * 0.1)
  await page.waitForTimeout(500)
  await both(page, 'node-hover-chip') // the N1 chip sits on the box's top-left corner
})

test('clicking a node opens its menu; Esc closes it', async ({ page }) => {
  await openJob(page)
  await openNodeMenu(page)
  await expect(menu(page).getByRole('menuitem')).toContainText(['Open worksheet', 'Show its questions and changes', 'Rename (soon)'])
  await expect(menu(page).getByText('Merge into…')).toBeVisible()
  await expect(menu(page).getByText('No other nodes to merge into yet.')).toBeVisible()
  await expect(menu(page).getByRole('menuitem', { name: /^Rename/ })).toBeDisabled()
  await both(page, 'node-menu')
  await page.keyboard.press('Escape')
  await expect(menu(page)).toHaveCount(0)
})

test('Open worksheet opens the node worksheet', async ({ page }) => {
  await openJob(page)
  await openNodeMenu(page)
  await menu(page).getByRole('menuitem', { name: 'Open worksheet' }).click()
  await expect(page.getByRole('region', { name: /HAZOP worksheet for Feed line/ })).toBeVisible()
  await expect(menu(page)).toHaveCount(0)
})

test('Show its questions and changes narrows the sidebar to the node', async ({ page }) => {
  await openJob(page, { otherNode: true }) // question 4 belongs to N2, the other three to N1
  const questions = page.getByRole('tabpanel', { name: /Questions/ })
  await expect(questions.getByText('What is the tag of vessel 1?')).toBeVisible()
  await expect(page.getByRole('tab', { name: /^Questions\s*4$/ })).toBeVisible()
  await openNodeMenu(page)
  await menu(page).getByRole('menuitem', { name: 'Show its questions and changes' }).click()
  await expect(menu(page)).toHaveCount(0)
  await expect(page.getByText(/Showing questions and changes for/)).toBeVisible()
  await expect(questions.getByText('What is the tag of vessel 1?')).toBeVisible()
  await expect(page.getByRole('tab', { name: /^Questions\s*3$/ })).toBeVisible() // N2's question is filtered out
  await expect(page.getByRole('tab', { name: /^Changes\s*3$/ })).toBeVisible()
  await page.getByRole('button', { name: 'Show all' }).click()
  await expect(page.getByText(/Showing questions and changes for/)).toHaveCount(0)
  await expect(page.getByRole('tab', { name: /^Questions\s*4$/ })).toBeVisible()
})
