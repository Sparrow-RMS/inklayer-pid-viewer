import { expect, test } from '@playwright/test'
import { checkAdminOnlyControls, mockAgent } from './mockAgent'

test('member: admin-only controls are disabled, worksheet stays editable, no team controls', async ({ page }) => {
  const { calls } = await mockAgent(page, 'member')
  await checkAdminOnlyControls(page, false)

  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  await expect(page.getByRole('button', { name: 'Generate worksheet' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Replace with new draft' })).toHaveCount(0) // removed: the server refuses replace
  await expect(page.getByRole('button', { name: 'Add deviation' })).toBeVisible()
  await expect(page.locator('.ws-text[role="button"]').first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Export Excel' })).toBeEnabled()

  await page.getByRole('button', { name: 'Back to drawing' }).click()
  await page.getByRole('button', { name: /^Team/ }).click()
  await expect(page.getByRole('button', { name: 'Invite member' })).toHaveCount(0)
  expect(calls).not.toContain('GET /agent/users')
  // Not an admin: opens the cached 3D page, never POSTs generate.
  expect(calls.some((c) => c.startsWith('GET /agent/plant3d/plant-'))).toBe(true)
  expect(calls).not.toContain('POST /agent/plant3d')
  // Sizing the 3D nodes view is a write: it was opened above and must not have been asked for.
  expect(calls.some((c) => c.startsWith('GET /agent/plant-scene/'))).toBe(true)
  expect(calls.filter((c) => c.startsWith('POST /agent/plant-scene/'))).toEqual([])
})
