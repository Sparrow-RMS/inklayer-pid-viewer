import { expect, test } from '@playwright/test'
import { checkAdminOnlyControls, mockAgent } from './mockAgent'

test('admin: every control is enabled, worksheet is editable, team page has invite and roles', async ({ page }) => {
  const { calls } = await mockAgent(page, 'admin')
  await checkAdminOnlyControls(page, true)

  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  await expect(page.getByRole('button', { name: 'Generate worksheet' })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Add deviation' })).toBeVisible()
  await expect(page.locator('.ws-text[role="button"]').first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Export Excel' })).toBeEnabled()

  await page.getByRole('button', { name: 'Back to drawing' }).click()
  await page.getByRole('button', { name: /^Team/ }).click()
  await expect(page.getByRole('button', { name: 'Invite member' })).toBeVisible()
  await page.getByRole('button', { name: 'Actions for Other Person' }).click()
  await expect(page.getByRole('button', { name: 'Member', exact: true })).toBeVisible()
  expect(calls).toContain('GET /agent/users')
})

test('wrong password shows the error and stays on /login', async ({ page }) => {
  await mockAgent(page, 'admin')
  await page.goto('/login')
  await page.getByLabel('Email').fill('admin@example.com')
  await page.getByLabel('Password', { exact: true }).fill('nope')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await expect(page.getByRole('alert')).toHaveText('wrong email or password')
  await expect(page).toHaveURL(/\/login/)
})

test('the login page has no Invite button', async ({ page }) => {
  await mockAgent(page, 'admin')
  await page.goto('/login')
  await expect(page.getByRole('button', { name: /^Sign in/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /Invite/ })).toHaveCount(0)
})

test('admin: Invite member on /team creates a link, keeps it visible, and lists it as pending with Revoke', async ({ page }) => {
  await mockAgent(page, 'admin')
  await page.goto('/login')
  await page.getByLabel('Email').fill('admin@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await page.getByRole('button', { name: 'Invite member' }).click()
  await page.getByLabel('Email').fill('new@example.com')
  await page.getByRole('radio', { name: /Viewer/ }).click()
  await page.getByRole('button', { name: 'Create invite' }).click()
  await expect(page.getByLabel('Invite link')).toHaveValue(/\/signup\?token=tok-123$/)
  await expect(page.getByRole('button', { name: 'Copy link', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Copy link for new@example.com' })).toBeVisible()
  await page.getByRole('button', { name: 'Revoke' }).click()
  await expect(page.getByRole('button', { name: 'Revoke' })).toHaveCount(0)
})
