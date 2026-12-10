import { test, expect, type Page } from '@playwright/test'
import { emulateTheme, openJob } from './fixture'
import { shot } from './shot'

// Task 3: the app bar above the drawing. Screenshots in docs/ui-screenshots/01-appbar/.
const TASK = '01-appbar'
const bar = (page: Page) => page.locator('.ds-appbar')
const both = async (page: Page, name: string) => {
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, name)
  }
  await emulateTheme(page, 'light')
}

test('five things in the bar', async ({ page }) => {
  await openJob(page, { fileName: 'DG-004 Rev B.pdf' })
  await expect(bar(page).getByText('DG-004 Rev B.pdf')).toBeVisible()
  await expect(bar(page).getByRole('button', { name: /^Study package/ })).toBeVisible()
  await expect(bar(page).getByRole('button', { name: 'Run analysis' })).toBeVisible()
  const exportButton = bar(page).getByRole('button', { name: 'Export worksheet' })
  await expect(exportButton).toBeDisabled()
  await expect(exportButton).toHaveAttribute('title', 'Available when the export is built (R1)')
  await expect(bar(page).getByRole('button', { name: 'More actions' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run HAZOP pipeline' })).toHaveCount(0) // the old toolbar is gone
  await both(page, 'bar')
})

test('Run arrow opens mode and Advanced', async ({ page }) => {
  await openJob(page)
  await bar(page).getByRole('button', { name: 'Run settings' }).click()
  const pop = page.getByRole('dialog', { name: 'Run settings' })
  await expect(pop.getByRole('radio', { name: /Harness/ })).toBeChecked() // openJob picked it
  await expect(pop.getByRole('radio', { name: /Workflow/ })).not.toBeChecked()
  await expect(pop.getByLabel('Merge each sheet down to at most this many nodes')).toBeHidden()
  await pop.getByText('Advanced').click()
  await pop.getByLabel('Merge each sheet down to at most this many nodes').fill('4')
  await expect(pop.getByLabel('Merge each sheet down to at most this many nodes')).toHaveValue('4')
  await both(page, 'run-settings')
})

test('More lists developer tools in a Developer group', async ({ page }) => {
  await openJob(page)
  await bar(page).getByRole('button', { name: 'More actions' }).click()
  const menu = page.getByRole('menu')
  await expect(menu.getByRole('menuitem')).toHaveText(['Save now', 'Open another drawing…', 'Load pipeline nodes (step3.json)', 'Insert test node', 'Log annotations to console'])
  await expect(menu.getByText('Developer', { exact: true })).toBeVisible()
  await both(page, 'more-menu')
})

test('Esc and an outside click close, and focus returns', async ({ page }) => {
  await openJob(page)
  for (const name of ['More actions', 'Run settings']) {
    const trigger = bar(page).getByRole('button', { name })
    await trigger.click()
    await expect(trigger).toHaveAttribute('aria-expanded', 'true')
    await page.keyboard.press('Escape')
    await expect(trigger).toHaveAttribute('aria-expanded', 'false')
    await expect(trigger).toBeFocused()
  }
  const more = bar(page).getByRole('button', { name: 'More actions' })
  await more.click()
  await page.mouse.click(700, 5) // empty part of the bar
  await expect(more).toHaveAttribute('aria-expanded', 'false')
  await expect(more).toBeFocused()
  await more.click()
  await bar(page).getByRole('button', { name: 'Run settings' }).click() // opening another closes this one
  await expect(more).toHaveAttribute('aria-expanded', 'false')
})

test('Run analysis in the popover closes it and starts one run', async ({ page }) => {
  const server = await openJob(page) // the run from the bar button
  const runs = () => server.calls.filter((c) => c.startsWith('POST /agent/harness/run')).length
  expect(runs()).toBe(1)
  await bar(page).getByRole('button', { name: 'Run settings' }).click()
  await page.getByRole('dialog', { name: 'Run settings' }).getByRole('button', { name: 'Run analysis' }).click()
  await expect(page.getByRole('dialog', { name: 'Run settings' })).toHaveCount(0)
  await expect.poll(runs).toBe(2)
})

test('long file name truncates', async ({ page }) => {
  await openJob(page, { fileName: `${'long-name-'.repeat(12)}.pdf` })
  const barBox = (await bar(page).boundingBox())!
  for (const name of [/^Study package/, 'Run analysis', 'Run settings', 'Export worksheet', 'More actions']) {
    const box = (await bar(page).getByRole('button', { name }).boundingBox())!
    expect(box.x + box.width, `${name} stays inside the bar`).toBeLessThanOrEqual(barBox.x + barBox.width + 1)
    expect(box.x).toBeGreaterThanOrEqual(0)
  }
  expect(barBox.height).toBeLessThan(80) // one row
  await both(page, 'long-name')
})

test('the bar does not claim the drawing marks are saved (the library keeps them only in memory)', async ({ page }) => {
  await openJob(page)
  await expect(bar(page).getByText(/saved/i)).toHaveCount(0)
})
