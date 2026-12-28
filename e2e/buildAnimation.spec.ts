import { expect, test } from '@playwright/test'

// Run: npx playwright test -c e2e/buildAnimation.config.ts   (the dev page has a simulated run; nothing is paid)
const draws = async (page: import('@playwright/test').Page) => Number(await page.locator('canvas').first().getAttribute('data-draws'))

test('mounts, draws, and unmounts without errors', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
  await page.goto('/dev-build.html')
  await expect.poll(() => draws(page)).toBeGreaterThan(1)
  await expect(page.locator('canvas').first()).toHaveAttribute('aria-label', /Building the 3D model, stage 1 of 5, Planning/)
  await page.goto('about:blank') // unmounts
  expect(errors).toEqual([])
})

test('reduced motion: one frame per stage change, no loop', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/dev-build.html')
  await page.getByRole('button', { name: 'Pause', exact: true }).click()
  await expect.poll(() => draws(page)).toBeGreaterThan(0)
  await page.waitForTimeout(500)
  const before = await draws(page)
  await page.waitForTimeout(800)
  expect(await draws(page)).toBe(before) // nothing redraws on its own
  await page.getByRole('button', { name: 'Stage 3', exact: true }).click()
  await expect.poll(() => draws(page)).toBeGreaterThan(before)
  await page.getByRole('button', { name: 'Pause', exact: true }).click()
  const after = await draws(page)
  await page.waitForTimeout(800)
  expect(await draws(page)).toBe(after)
})
