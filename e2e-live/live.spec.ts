import { track, registerShots, slugOf } from './shots'
import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

const KEY = 'shared-test-key'
const OP = { email: 'op1@test.local', password: 'operator-pass-123' }
const PW = 'long-enough-password'
const run = Date.now().toString(36)
const A = { name: `Live A ${run}`, email: `a-admin-${run}@example.com` }
const B = { name: `Live B ${run}`, email: `b-admin-${run}@example.com` }

async function operatorLogin(page: Page, who = OP) {
  await page.goto('/operator/login'); await page.waitForLoadState('networkidle')
  await page.getByLabel('Email').fill(who.email)
  await page.getByLabel('Password').fill(who.password)
  await page.getByRole('button', { name: /Sign in/ }).click()
  await expect(page.getByRole('heading', { name: 'Organisations' })).toBeVisible({ timeout: 20000 })
}

async function createOrg(page: Page, o: { name: string; email: string }, runs = '') {
  await page.getByRole('button', { name: /New organisation/ }).click()
  await page.getByLabel('Organisation name').fill(o.name)
  await page.getByLabel("First admin's email").fill(o.email)
  if (runs) await page.getByLabel(/HAZOP pipeline runs/).fill(runs)
  await page.getByRole('button', { name: /Create and get link/ }).click()
  const link = await page.getByLabel('Admin invite link').inputValue()
  await page.getByRole('button', { name: 'Done' }).click()
  return link
}

async function signUp(browser: Browser, link: string) {
  const ctx = await browser.newContext(); const p = await ctx.newPage()
  await p.goto(new URL(link).pathname + new URL(link).search)
  await p.getByLabel('Name').fill('Admin')
  await p.getByLabel('Password', { exact: true }).fill(PW)
  await p.getByRole('button', { name: /Create account/ }).click()
  await expect(p).toHaveURL(/\/login/)
  await ctx.close()
}

async function token(request: APIRequestContext, email: string) {
  const r = await request.post('/agent/auth/login', { data: { email, password: PW }, headers: { 'X-API-Key': KEY } })
  expect(r.status(), await r.text()).toBe(200)
  return (await r.json()).token as string
}

async function openMenu(page: Page, org: string, item: RegExp) {
  await page.getByLabel('Search organisations').fill(org)
  await page.getByRole('button', { name: `Actions for ${org}` }).click()
  await page.getByRole('button', { name: item }).click()
}

registerShots()
test.describe.serial('live', () => {
  let page: Page, browser_: Browser, tokA = '', tokB = '', ownKey = ''
  test.beforeEach(() => { track(page) }) // the shared operator page, once per test
  test.beforeAll(async ({ browser }) => { browser_ = browser; page = track(await (await browser.newContext()).newPage()) })

  test('setup: operator creates Org A and Org B, both admins sign up', async ({ request }) => {
    await operatorLogin(page)
    const la = await createOrg(page, A, ''); const lb = await createOrg(page, B)
    await signUp(browser_, la); await signUp(browser_, lb)
    tokA = await token(request, A.email); tokB = await token(request, B.email)
  })

  test('case 93: default - shared key on, no keys of its own', async () => {
    await openMenu(page, A.name, /API keys/)
    const sw = page.getByLabel(/Accept the shared app key/)
    await expect(sw).toBeChecked()
    await expect(page.getByText('On. To switch it off, make a key for this organisation first.')).toBeVisible()
  })

  test('case 94: shared key cannot be switched off without a key', async () => {
    await expect(page.getByLabel(/Accept the shared app key/)).toBeDisabled()
  })

  test('case 95: make a key, shown once, list shows name and prefix only', async () => {
    await page.getByLabel('New key name').fill('ERP test')
    await page.getByRole('button', { name: /Make key/ }).click()
    ownKey = await page.getByLabel('New API key').inputValue()
    expect(ownKey.startsWith('inkl_')).toBe(true)
    await expect(page.getByRole('button', { name: /Copy key/ })).toBeVisible()
    const row = page.getByRole('row', { name: /ERP test/ })
    await expect(row).toBeVisible()
    expect(await row.innerText()).not.toContain(ownKey)
  })

  test('case 96: key is not shown again after reopening', async () => {
    await page.screenshot({ path: '.lavish/shots/finding-keys-dialog.png' }) // the dialog cannot be closed in a 720px window
    await page.reload(); await page.waitForLoadState('networkidle')
    await openMenu(page, A.name, /API keys/)
    await expect(page.getByLabel('New API key')).toHaveCount(0)
    expect(await page.getByRole('dialog').innerText()).not.toContain(ownKey)
  })

  test('case 97 and 103: own key + A-admin works; Last used shows today', async ({ request }) => {
    const r = await request.get('/agent/auth/me', { headers: { 'X-API-Key': ownKey, Authorization: `Bearer ${tokA}` } })
    expect(r.status()).toBe(200)
    expect(JSON.stringify(await r.json())).toContain(A.email)
    await page.reload(); await page.waitForLoadState('networkidle')
    await openMenu(page, A.name, /API keys/)
    const row = await page.getByRole('row', { name: /ERP test/ }).innerText()
    const d = new Date(); const today = [d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }), d.toISOString().slice(0, 10), d.toLocaleDateString('en-GB'), d.toLocaleDateString()]
    expect(today.some((t) => row.includes(t)) || /today/i.test(row), row).toBe(true)
  })

  test('case 98: own key with another organisation\'s user is refused, key owner not named', async ({ request }) => {
    const r = await request.get('/agent/auth/me', { headers: { 'X-API-Key': ownKey, Authorization: `Bearer ${tokB}` } })
    expect(r.status()).toBe(401)
    const t = await r.text()
    expect(t).toContain('missing or invalid API key')
    expect(t).not.toContain(A.name)
  })

  test('case 102: own key + operator session cannot reach the operator routes', async ({ request }) => {
    const l = await request.post('/agent/operator/login', { data: OP, headers: { 'X-API-Key': KEY } })
    const opTok = (await l.json()).token
    const r = await request.get('/agent/operator/tenants', { headers: { 'X-API-Key': ownKey, Authorization: `Bearer ${opTok}` } })
    expect([401, 403]).toContain(r.status())
  })

  test('case 99: shared key off - A-admin signed out, sign-in says own key; Org B unaffected', async ({ request }) => {
    page.once('dialog', (d) => void d.accept())
    await page.getByLabel(/Accept the shared app key/).click()
    await expect(page.getByText(/^Off: only this organisation/)).toBeVisible()
    const me = await request.get('/agent/auth/me', { headers: { 'X-API-Key': KEY, Authorization: `Bearer ${tokA}` } })
    expect([401, 403]).toContain(me.status())
    const login = await request.post('/agent/auth/login', { data: { email: A.email, password: PW }, headers: { 'X-API-Key': KEY } })
    expect(login.status()).toBeGreaterThanOrEqual(400)
    expect((await login.text()).toLowerCase()).toContain('own api key')
    const b = await request.get('/agent/auth/me', { headers: { 'X-API-Key': KEY, Authorization: `Bearer ${tokB}` } })
    expect(b.status()).toBe(200)
  })

  test('case 100: the last key cannot be revoked while the shared key is off', async () => {
    page.once('dialog', (d) => void d.accept())
    await page.getByRole('button', { name: 'Revoke' }).click()
    const alert = page.getByRole('alert')
    await expect(alert).toBeVisible()
    await expect(page.getByRole('row', { name: /ERP test/ }).getByRole('button', { name: 'Revoke' })).toBeVisible()
  })

  test('case 101: shared key back on, revoke the key, revoked key is refused', async ({ request }) => {
    page.once('dialog', (d) => void d.accept())
    await page.getByLabel(/Accept the shared app key/).click()
    const me = await request.get('/agent/auth/me', { headers: { 'X-API-Key': KEY, Authorization: `Bearer ${tokA}` } })
    expect(me.status()).toBe(200)
    page.once('dialog', (d) => void d.accept())
    await page.getByRole('button', { name: 'Revoke' }).click()
    await expect(page.getByRole('button', { name: 'Revoke' })).toHaveCount(0)
    const r = await request.get('/agent/auth/me', { headers: { 'X-API-Key': ownKey, Authorization: `Bearer ${tokA}` } })
    expect(r.status()).toBe(401)
    await page.reload(); await page.waitForLoadState('networkidle')
  })

  test('case 50: a file that is not a PDF is refused, nothing queued', async ({ request }) => {
    const r = await request.post('/agent/run', { data: 'not a pdf', headers: { 'X-API-Key': KEY, Authorization: `Bearer ${tokA}`, 'Content-Type': 'application/pdf' } })
    expect(r.status()).toBeGreaterThanOrEqual(400)
    expect(await r.text()).toContain('request body must be a PDF')
    const runs = await request.get('/agent/runs', { headers: { 'X-API-Key': KEY, Authorization: `Bearer ${tokA}` } })
    expect(JSON.stringify(await runs.json())).not.toContain('queued')
  })

  test('case 89 and 90: Billing page, CSV download, other month', async () => {
    await page.getByRole('link', { name: /Billing/ }).click()
    await expect(page.getByRole('heading', { name: 'Billing' })).toBeVisible()
    const dl = page.waitForEvent('download')
    await page.getByRole('button', { name: /CSV/ }).click()
    expect((await dl).suggestedFilename()).toMatch(/\.csv$/)
    await page.getByRole('textbox', { name: 'Month' }).fill('2026-11')
    await expect(page.getByRole('alert')).toHaveCount(0)
  })

  test('case 112: two operators edit one organisation\'s seats - last save wins', async ({ browser }) => {
    const { execFileSync } = await import('node:child_process')
    execFileSync('C:/Apoorav/inklayer-pid-viewer/agent/.venv/Scripts/python.exe', ['-c', "from hazop_agent.auth import create_operator; create_operator('op2@test.local','operator-pass-123')"], { cwd: 'C:/Apoorav/inklayer-pid-viewer/agent', env: { ...process.env, PIPELINE_JOBS_DIR: process.env.LIVE_DATA_DIR! } })
    const p2 = track(await (await browser.newContext()).newPage())
    await operatorLogin(p2, { email: 'op2@test.local', password: 'operator-pass-123' })
    await page.getByRole('link', { name: /Organisations/ }).click()
    const save = async (p: Page, seats: string) => { await openMenu(p, B.name, /Seats, runs and contract/); await p.locator('#op-edit-seats').fill(seats); await p.getByRole('button', { name: 'Save' }).click() }
    await p2.getByLabel('Search organisations').fill(B.name)
    await save(page, '7'); await save(p2, '9')
    await page.reload(); await page.getByLabel('Search organisations').fill(B.name)
    await expect(page.getByRole('row', { name: new RegExp(B.name) })).toContainText('/ 9')
  })
})
