import { test, expect, type Page } from '@playwright/test'
import { emulateTheme, openJob, runHarness, startScreen, stubServer } from './fixture'
import { shot } from './shot'

// Task 5: Ask about selection, the node chips and the node menu, in bots' shell. Screenshots in docs/ui-screenshots/03-nodes/.
const TASK = '03-nodes'
const both = async (page: Page, name: string) => {
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, name)
  }
  await emulateTheme(page, 'light')
}
const menu = (page: Page) => page.locator('.node-merge-menu') // bots' merge menu is a plain panel, not role=menu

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

const ask = (page: Page) => page.getByRole('button', { name: 'Ask about selection' })

test('Ask about selection is a toggle in the Questions tab, and a drawn rectangle with no items says so', async ({ page }) => {
  await openJob(page)
  await expect(page.getByRole('tab', { name: /^Questions/ })).toHaveAttribute('aria-selected', 'true')
  await expect(ask(page)).toHaveAttribute('aria-pressed', 'false')
  await expect(ask(page)).toHaveAttribute('title', 'Then draw a rectangle with the rectangle tool: the items it touches are attached to your question')
  await ask(page).click()
  await expect(ask(page)).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('Draw a rectangle with the rectangle tool to select items.')).toBeVisible()
  const box = (await page.locator('.pdfViewer .page[data-page-number="1"]').boundingBox())!
  await page.getByTitle('Rectangle', { exact: true }).click()
  await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.6)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width * 0.8, box.y + box.height * 0.8, { steps: 5 })
  await page.mouse.up()
  await expect(page.getByText('No items in that box. Draw another rectangle.')).toBeVisible() // the fixture has no entities
  await both(page, 'ask-about-selection')
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(ask(page)).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByText('No items in that box. Draw another rectangle.')).toHaveCount(0)
})

test('a node is named by its author label and carries an N label', async ({ page }) => {
  await openJob(page)
  const box = (await page.locator('.pdfViewer .page[data-page-number="1"]').boundingBox())!
  const author = page.locator('.InkLayer_Annotator_annotation_author_label') // the name InkLayer shows when the pointer rests on the node (or with Show annotation authors on)
  await expect(author).toContainText('Feed line')
  await page.getByTitle('Show annotation authors · Hold Alt to peek').click()
  await expect(author).toBeVisible()
  await page.mouse.move(box.x + box.width * 0.2, box.y + box.height * 0.1)
  const labels = await page.evaluate(() => (window as unknown as { Konva: { stages: { find: (s: string) => { text: () => string }[] }[] } }).Konva.stages.flatMap((st) => st.find('Text').map((t) => t.text())))
  expect(labels).toEqual(['N1']) // the chip on the box's top-left corner
  await both(page, 'node-hover-chip')
})

test('clicking a node opens its menu; Esc closes it', async ({ page }) => {
  await openJob(page)
  await openNodeMenu(page)
  await expect(menu(page).getByRole('button')).toContainText(['Open HAZOP worksheet for Node 1', 'Show its questions and changes'])
  await expect(menu(page).getByText('Merge Node 1 into…')).toBeVisible()
  await expect(menu(page).getByText('No other nodes to merge into yet.')).toBeVisible()
  await both(page, 'node-menu')
  await page.keyboard.press('Escape')
  await expect(menu(page)).toHaveCount(0)
})

test('Open worksheet opens the node worksheet', async ({ page }) => {
  await openJob(page)
  await openNodeMenu(page)
  await menu(page).getByRole('button', { name: 'Open HAZOP worksheet for Node 1' }).click()
  await expect(page.getByRole('dialog', { name: /HAZOP worksheet for Feed line/ })).toBeVisible()
  await expect(menu(page)).toHaveCount(0)
})

test('Show its questions and changes narrows the sidebar to the node', async ({ page }) => {
  await openJob(page, { otherNode: true }) // question 4 belongs to N2, the other three to N1
  const questions = page.getByRole('tabpanel', { name: /Questions/ })
  await expect(questions.getByText('What is the tag of vessel 1?')).toBeVisible()
  await expect(page.getByRole('tab', { name: /^Questions\s*4$/ })).toBeVisible()
  await openNodeMenu(page)
  await menu(page).getByRole('button', { name: 'Show its questions and changes' }).click()
  await expect(menu(page)).toHaveCount(0)
  await expect(page.getByText(/Showing questions and changes for/)).toBeVisible()
  await expect(questions.getByText('What is the tag of vessel 1?')).toBeVisible()
  await expect(page.getByRole('tab', { name: /^Questions\s*3$/ })).toBeVisible() // N2's question is filtered out
  await expect(page.getByRole('tab', { name: /^Changes\s*3$/ })).toBeVisible()
  await page.getByRole('button', { name: 'Show all' }).click()
  await expect(page.getByText(/Showing questions and changes for/)).toHaveCount(0)
  await expect(page.getByRole('tab', { name: /^Questions\s*4$/ })).toBeVisible()
})

test('drawing tools hide the node marks and restore them on the same PDF page', async ({ page }) => {
  await openJob(page)
  const drawing = page.locator('.pdfViewer .page[data-page-number="1"]')
  const toggle = page.getByRole('toolbar', { name: 'Drawing tools' }).getByRole('button', { name: /^Nodes/ })
  const count = () => page.locator('.InkLayer_Annotator_annotation_author_label').filter({ hasText: 'Feed line' }).count()

  await expect(drawing).toBeVisible()
  await expect.poll(count).toBe(1)
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')

  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-pressed', 'false')
  await expect(drawing).toBeVisible()
  await expect.poll(count).toBe(0)

  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  await expect(drawing).toBeVisible()
  await expect.poll(count).toBe(1)
})

/** Blank pages with real cross-reference offsets, for testing offscreen PDF navigation. */
function blankPdf(pageCount: number) {
  const pageIds = Array.from({ length: pageCount }, (_, index) => index + 3)
  const kids = pageIds.map((id) => `${id} 0 R`).join(' ')
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    `<< /Type /Pages /Kids [${kids}] /Count ${pageCount} >>`,
    ...pageIds.map(() => '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << >> >>'),
  ]
  let pdf = '%PDF-1.4\n'
  const offsets = objects.map((object, index) => {
    const offset = pdf.length
    pdf += (index + 1) + ' 0 obj\n' + object + '\nendobj\n'
    return offset
  })
  const xref = pdf.length
  pdf += 'xref\n0 ' + (objects.length + 1) + '\n0000000000 65535 f \n'
  for (const offset of offsets) pdf += String(offset).padStart(10, '0') + ' 00000 n \n'
  pdf += 'trailer\n<< /Size ' + (objects.length + 1) + ' /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n'
  return Buffer.from(pdf)
}

test('Back to drawing reveals a later node and the Nodes toggle keeps that viewport and drawn marks', async ({ page }) => {
  await startScreen(page)
  await page.route('**/agent/**', stubServer([], 0, { pageIndex: 5 }).handler)
  await page.locator('input[type=file]').first().setInputFiles({
    name: 'multi-page.pdf',
    mimeType: 'application/pdf',
    buffer: blankPdf(6),
  })
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible()
  await runHarness(page)
  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  const drawing = page.locator('.pdfViewer .page[data-page-number="6"]')
  await expect(drawing).not.toBeInViewport()
  await page.getByRole('button', { name: 'Back to drawing' }).click()
  await expect(drawing).toBeInViewport()
  await expect(page.locator('[data-focus-overlay="node"]')).toBeVisible()

  const box = (await drawing.boundingBox())!
  const center = Math.min(box.y + box.height / 2, (page.viewportSize()?.height ?? 1000) - 150)
  await page.getByTitle('Rectangle', { exact: true }).click()
  await page.mouse.move(box.x + box.width * 0.45, center)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width * 0.55, center + 35, { steps: 3 })
  await page.mouse.up()
  const shapeCount = () => page.evaluate(() => {
    const { Konva } = window as unknown as { Konva: { stages: { find: (selector: string) => unknown[] }[] } }
    return Konva.stages.reduce((total, stage) => total + stage.find('.InkLayer_Annotator_shape_group').length, 0)
  })
  await expect.poll(shapeCount).toBe(2)
  const toggle = page.getByRole('toolbar', { name: 'Drawing tools' }).getByRole('button', { name: /^Nodes/ })
  await toggle.click()
  await expect(toggle).toBeEnabled()
  await expect(drawing).toBeInViewport()
  await expect.poll(shapeCount).toBe(1)
  await toggle.click()
  await expect(toggle).toBeEnabled()
  await expect(drawing).toBeInViewport()
  await expect.poll(shapeCount).toBe(2)
})
