import { expect, test, type Page } from '@playwright/test'
import { mockAgent } from './mockAgent'

const TOKEN = 'inklayer.session'
const stored = (page: Page) => page.evaluate((key) => localStorage.getItem(key), TOKEN)

async function signIn(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Email').fill('someone@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
}

test('a 401 clears the token and goes to /login', async ({ page }) => {
  await mockAgent(page, 'admin')
  await signIn(page)
  await expect(page.getByRole('heading', { name: 'Team' })).toBeVisible()
  expect(await stored(page)).not.toBeNull()
  await page.route('**/agent/jobs', (route) => route.fulfill({ status: 401, contentType: 'application/json', body: '{"detail":"invalid or expired session"}' }))
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()
  await expect(page).toHaveURL(/\/login/)
  expect(await stored(page)).toBeNull()
})

test('a role changed by an admin shows after a refresh', async ({ page }) => {
  const { current } = await mockAgent(page, 'member')
  await signIn(page)
  await expect(page.getByRole('button', { name: 'Invite member' })).toHaveCount(0)
  current.role = 'admin'
  await page.reload()
  await expect(page.getByRole('button', { name: 'Invite member' })).toBeVisible()
  await expect(page.locator('.profile-button small')).toHaveText('Admin')
})

test('signing out in another tab signs this one out', async ({ page }) => {
  await mockAgent(page, 'admin')
  await signIn(page)
  await expect(page.getByRole('heading', { name: 'Team' })).toBeVisible()
  const other = await page.context().newPage()
  await other.goto('/login')
  await other.evaluate(() => { localStorage.clear() })
  await expect(page).toHaveURL(/\/login/)
})

test('signing out tells the agent to end the session, with the token it had', async ({ page }) => {
  const { calls } = await mockAgent(page, 'admin')
  await signIn(page)
  await expect(page.getByRole('heading', { name: 'Team' })).toBeVisible()
  const logout = page.waitForRequest('**/agent/auth/logout')
  await page.locator('.profile-button').click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  expect((await logout).headers().authorization).toBe('Bearer token-admin')
  await expect(page).toHaveURL(/\/login/)
  expect(await stored(page)).toBeNull()
  expect(calls).toContain('POST /agent/auth/logout')
})

test('header shows the Sparrow lockup and the page title', async ({ page }) => {
  await mockAgent(page, 'member')
  await signIn(page)
  await expect(page.locator('.sparrow-lockup')).toContainText('Sparrow RMS')
  await expect(page.locator('.sparrow-lockup')).toContainText('P&ID Viewer')
  await expect(page).toHaveTitle('P&ID Viewer · Sparrow RMS')
})
