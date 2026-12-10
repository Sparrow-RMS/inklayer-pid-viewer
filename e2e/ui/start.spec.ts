import { test, expect, type Request } from '@playwright/test'
import { emulateTheme, PDF, startScreen } from './fixture'
import { shot } from './shot'

// Task 4: start screen and the sign-up placeholder. Screenshots in docs/ui-screenshots/02-start-signup/.
const TASK = '02-start-signup'

test('the start screen has a drop zone and Choose PDF', async ({ page }) => {
  await startScreen(page)
  await expect(page.getByRole('heading', { name: 'Open a P&ID drawing' })).toBeVisible()
  await expect(page.getByText('Drop a PDF here, or choose a file.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Choose PDF' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Sign up' })).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'start')
  }
})

test('Sign up opens the page; submitting sends and stores nothing, and says so; Back returns', async ({ page }) => {
  await startScreen(page)
  await page.getByRole('link', { name: 'Sign up' }).click()
  await expect(page).toHaveURL(/#\/signup$/)
  await expect(page.getByRole('heading', { name: 'Create an account' })).toBeVisible()
  await expect(page.getByText('Sign-up is a placeholder. Nothing you type is stored or sent.')).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'signup')
  }
  await emulateTheme(page, 'light')

  await page.getByLabel('Name').fill('Asha Rao')
  await page.getByLabel('Work email').fill('asha@example.com')
  await page.getByLabel('Password').fill('not-a-real-password')
  await page.getByLabel('Organisation').fill('Example Plant')
  const storage = () => page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]))
  const before = await storage()
  const requests: Request[] = []
  page.on('request', (r) => requests.push(r))
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('status')).toHaveText('Sign-up is not connected yet.')
  await page.waitForTimeout(500) // a request fired by the click would be in the list by now
  expect(requests.map((r) => r.url()), 'no request of any kind after the click').toEqual([])
  expect(await storage()).toBe(before)
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, 'signup-submitted')
  }
  await emulateTheme(page, 'light')

  await page.getByRole('link', { name: 'Back to the viewer' }).click()
  await expect(page).toHaveURL(/#\/$/)
  await expect(page.getByRole('button', { name: 'Choose PDF' })).toBeVisible()
})

test('picking a PDF still opens the viewer', async ({ page }) => {
  await startScreen(page)
  await page.locator('input[type=file]').first().setInputFiles(PDF)
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 60000 })
  await expect(page.locator('.ds-appbar')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Choose PDF' })).toHaveCount(0)
})
