import { expect, test, type Page } from '@playwright/test'
import { mockAgent } from './mockAgent'

// The rule (src/design/README.md): every loading state shows a spinner or "Loading…" / "Checking…".
// Each test holds one /agent response back, looks for the status, then lets it go and sees the status leave.
async function hold(page: Page, matches: (path: string, method: string) => boolean) {
  let release!: () => void
  const gate = new Promise<void>((r) => (release = r))
  await page.route('**/agent/**', async (route) => {
    const request = route.request()
    if (!matches(new URL(request.url()).pathname, request.method())) return route.fallback()
    await gate
    return route.fallback()
  })
  return release
}
const status = (page: Page, name: string) => page.getByRole('status', { name, exact: true })
const signIn = async (page: Page) => {
  await page.goto('/login')
  await page.getByLabel('Email').fill('admin@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
}

test('signup: "Checking your invite…" until the invite is checked', async ({ page }) => {
  await mockAgent(page, 'member')
  const release = await hold(page, (p) => p === '/agent/invitations/check')
  await page.goto('/signup?token=good')
  await expect(status(page, 'Checking your invite…')).toBeVisible()
  release()
  await expect(status(page, 'Checking your invite…')).toHaveCount(0)
  await expect(page.getByLabel('Email')).toHaveValue('new@example.com')
})

test('login: the button says Signing in… while the server answers', async ({ page }) => {
  await mockAgent(page, 'admin')
  const release = await hold(page, (p) => p === '/agent/auth/login')
  await page.goto('/login')
  await page.getByLabel('Email').fill('admin@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await expect(page.getByRole('button', { name: 'Signing in…' })).toBeDisabled()
  release()
  await expect(page).toHaveURL(/\/team/)
})

test('team: "Loading the team…" until the roster is back, not "No one matches"', async ({ page }) => {
  await mockAgent(page, 'admin')
  const release = await hold(page, (p) => p === '/agent/users')
  await signIn(page)
  await expect(status(page, 'Loading the team…')).toBeVisible()
  await expect(page.getByText('No one matches that search')).toHaveCount(0)
  release()
  await expect(status(page, 'Loading the team…')).toHaveCount(0)
  await expect(page.getByText('Other Person')).toBeVisible()
})

test('invite: the button says Creating the invite… while the server answers', async ({ page }) => {
  await mockAgent(page, 'admin')
  await signIn(page)
  await page.getByRole('button', { name: 'Invite member' }).click()
  await page.getByLabel('Email').fill('new@example.com')
  const release = await hold(page, (p, m) => p === '/agent/invitations' && m === 'POST')
  await page.getByRole('button', { name: 'Create invite' }).click()
  await expect(page.getByRole('button', { name: 'Creating the invite…' })).toBeDisabled()
  release()
  await expect(page.getByLabel('Invite link')).toHaveValue(/\/signup\?token=/)
})

test('Bots: "Loading…" until the Bots and servers are listed', async ({ page }) => {
  await mockAgent(page, 'admin')
  await signIn(page)
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()
  const release = await hold(page, (p) => p === '/agent/bots')
  await page.getByRole('button', { name: 'Set up Bots' }).click()
  const bots = page.getByRole('dialog', { name: 'Bots' })
  await expect(bots.getByRole('status', { name: 'Loading…' })).toBeVisible()
  release()
  await expect(bots.getByRole('status', { name: 'Loading…' })).toHaveCount(0)
  await expect(bots.getByRole('button', { name: /Fire Safety/ })).toBeVisible()
})
