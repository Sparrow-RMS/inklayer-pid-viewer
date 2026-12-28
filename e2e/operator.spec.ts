import { expect, test, type Page } from '@playwright/test'

const org = (id: string, name: string, region: string) => ({
  id, name, status: 'active', open: true, tier: 'pooled', region, seats: 5, contractEnd: null, users: 2, admins: 1,
  pendingInvitations: 0, sharedKey: true, ownKeys: 0, runLimit: null, runsUsed: 0, createdAt: '2026-01-01T00:00:00Z', createdBy: null,
})
const ORGS = [org('t1', 'Acme Chemicals', 'in'), org('t2', 'Zenith', 'eu')]

/** The console's API in memory; `searches` records the `q` of each list request, like the agent would see it. */
async function mockConsole(page: Page) {
  const searches: string[] = []
  const calls: string[] = []
  const orgs = [...ORGS]
  await page.addInitScript(() => {
    localStorage.setItem('inklayer.operator.session', 'op-token')
    localStorage.setItem('inklayer.operator', JSON.stringify({ id: 'o1', email: 'ops@example.com', name: 'Ops' }))
  })
  await page.route('**/agent/operator/**', (route) => {
    const url = new URL(route.request().url())
    calls.push(`${route.request().method()} ${url.pathname}`)
    if (url.pathname.endsWith('/tenants') && route.request().method() === 'POST') {
      const { name, adminEmail } = route.request().postDataJSON()
      const tenant = org(`t${orgs.length + 1}`, name, 'in')
      orgs.push(tenant)
      return route.fulfill({ status: 201, json: { tenant, invitation: { id: 'i1', email: adminEmail, role: 'admin', token: 'tok', expiresAt: '2030-01-01T00:00:00Z' } } })
    }
    if (url.pathname.endsWith('/tenants')) {
      const q = (url.searchParams.get('q') ?? '').toLowerCase()
      searches.push(q)
      return route.fulfill({ json: orgs.filter((t) => `${t.name} ${t.region}`.toLowerCase().includes(q)) })
    }
    if (url.pathname.endsWith('/logout')) return route.fulfill({ status: 204 })
    return route.fulfill({ json: { operator: { id: 'o1', email: 'ops@example.com', name: 'Ops' } } })
  })
  return { searches, calls }
}

test('searching organisations asks the agent, and the summary cards still count every organisation', async ({ page }) => {
  const { searches } = await mockConsole(page)
  await page.goto('/operator')
  await expect(page.getByText('Showing 2 of 2')).toBeVisible()
  await page.getByLabel('Search organisations').fill('zen')
  await expect(page.getByText('Showing 1 of 2')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Actions for Zenith' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Actions for Acme Chemicals' })).toHaveCount(0)
  await expect(page.locator('.stat-card', { hasText: 'Organisations' }).locator('strong')).toHaveText('2')
  expect(searches).toContain('zen')
  await page.getByLabel('Search organisations').fill('nothing like it')
  await expect(page.getByText('No organisation matches that search')).toBeVisible()
})

test('operator sign-out tells the agent to end the session', async ({ page }) => {
  const { calls } = await mockConsole(page)
  await page.goto('/operator')
  const logout = page.waitForRequest('**/agent/operator/logout')
  await page.getByRole('button', { name: 'Sign out' }).click()
  expect((await logout).headers().authorization).toBe('Bearer op-token')
  await expect(page).toHaveURL(/\/operator\/login/)
  expect(calls).toContain('POST /agent/operator/logout')
})

test('a failed search ends Loading… and shows the error; a new organisation shows up in an active search', async ({ page }) => {
  await mockConsole(page)
  await page.goto('/operator')
  await expect(page.getByText('Showing 2 of 2')).toBeVisible()
  await page.route(/\/agent\/operator\/tenants\?q=bad$/, (route) => route.fulfill({ status: 500, json: { detail: 'search broke' } }))
  await page.getByLabel('Search organisations').fill('bad')
  await expect(page.getByRole('alert')).toHaveText('search broke')
  await expect(page.getByText('Loading…')).toHaveCount(0)

  // Creating an organisation while a search is active: the list is asked again, so the new one is in it.
  await page.getByLabel('Search organisations').fill('new')
  await page.getByRole('button', { name: 'New organisation' }).click()
  await page.getByLabel('Organisation name').fill('New Co')
  await page.getByLabel("First admin's email").fill('boss@newco.example')
  await page.getByRole('button', { name: 'Create and get link' }).click()
  await expect(page.getByText('New Co created.')).toBeVisible()
  await expect(page.getByText('Showing 1 of 3')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Actions for New Co' })).toBeVisible()
})
