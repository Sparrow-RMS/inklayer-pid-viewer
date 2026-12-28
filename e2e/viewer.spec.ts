import { expect, test } from '@playwright/test'
import { checkAdminOnlyControls, mockAgent } from './mockAgent'

test('viewer: admin-only controls are disabled and the worksheet is read-only', async ({ page }) => {
  const { calls } = await mockAgent(page, 'viewer')
  await checkAdminOnlyControls(page, false)

  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  await expect(page.getByRole('button', { name: 'Generate worksheet' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Add deviation' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Actions for (deviation|cause|consequence|safeguard|recommendation)/ })).toHaveCount(0)
  await expect(page.getByRole('menuitem', { name: /^(Add cause|Delete )/ })).toHaveCount(0)
  await expect(page.locator('.ws-text[role="button"]')).toHaveCount(0)
  await expect(page.getByText('Valve closed')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Export Excel' })).toBeEnabled()

  await page.getByRole('button', { name: 'Back to drawing' }).click()
  await page.getByRole('button', { name: /^Team/ }).click()
  await expect(page.getByRole('button', { name: 'Invite member' })).toHaveCount(0)
  expect(calls).not.toContain('POST /agent/plant3d')
  // Sizing the 3D nodes view is a write: it was opened above and must not have been asked for.
  expect(calls.some((c) => c.startsWith('GET /agent/plant-scene/'))).toBe(true)
  expect(calls.filter((c) => c.startsWith('POST /agent/plant-scene/'))).toEqual([])
})
