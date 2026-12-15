import { expect, test, type Browser, type Page, type APIRequestContext } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { track, registerShots } from './shots'

const KEY = 'shared-test-key'
const PW = 'long-enough-password'
const seed = JSON.parse(readFileSync(process.env.SEED_JSON!, 'utf8'))
const suf = Date.now().toString(36)
const M = `member-${suf}@example.com`, V = `viewer-${suf}@example.com`

const hdr = (tok: string) => ({ 'X-API-Key': KEY, Authorization: `Bearer ${tok}` })
async function login(request: APIRequestContext, email: string) {
  const r = await request.post('/agent/auth/login', { data: { email, password: PW }, headers: { 'X-API-Key': KEY } })
  expect(r.status(), await r.text()).toBe(200)
  return (await r.json()).token as string
}
async function invite(request: APIRequestContext, adminTok: string, email: string, role: string) {
  const r = await request.post('/agent/invitations', { data: { email, role }, headers: hdr(adminTok) })
  const { token } = await r.json()
  const s = await request.post('/agent/auth/signup', { data: { token, name: role, password: PW }, headers: { 'X-API-Key': KEY } })
  expect(s.status(), await s.text()).toBe(201)
}
async function signIn(page: Page, email: string) {
  await page.goto('/login'); await page.waitForLoadState('networkidle')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(PW)
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()
}
async function openDrawing(page: Page) {
  await page.getByText('seed-d1.pdf').first().click()
  await page.getByRole('button', { name: /HAZOP worksheet/ }).first().waitFor({ timeout: 30000 })
}
async function userPage(browser: Browser, email: string) {
  const p = track(await (await browser.newContext({ viewport: { width: 1280, height: 1000 } })).newPage()); await signIn(p, email); await openDrawing(p); return p
}
async function openSheet(p: Page) {
  await p.getByRole('button', { name: /HAZOP worksheet/ }).first().click()
  await p.getByRole('button', { name: 'Close worksheet' }).waitFor()
}
const pdfBytes = (n: number) => Buffer.from(`%PDF-1.4\n% live test ${n} ${Date.now()}\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n`)

registerShots()
test.describe.serial('live 2 - seeded drawing', () => {
  let tokA = '', tokM = '', tokV = ''
  test('setup: member and viewer join the seeded organisation', async ({ request }) => {
    tokA = await login(request, seed.admin)
    await invite(request, tokA, M, 'member'); await invite(request, tokA, V, 'viewer')
    tokM = await login(request, M); tokV = await login(request, V)
  })

  test('case 48: reopening a finished drawing replays at once, no queue message', async ({ browser, request }) => {
    const t0 = Date.now()
    const r = await request.post('/agent/run?fileName=seed-d1.pdf', { data: readFileSync(seed.pdf), headers: { ...hdr(tokA), 'Content-Type': 'application/pdf' } })
    const body = await r.text()
    expect(body).toContain('"cached": true'); expect(body.toLowerCase()).not.toContain('queued')
    expect(Date.now() - t0).toBeLessThan(10_000)
    const p = await userPage(browser, seed.admin)
    await expect(p.getByText(/Queued/)).toHaveCount(0)
  })

  test('case 51: member and viewer cannot run the pipeline', async ({ request, browser }) => {
    for (const tok of [tokM, tokV]) {
      const r = await request.post('/agent/run?fileName=seed-d1.pdf', { data: readFileSync(seed.pdf), headers: { ...hdr(tok), 'Content-Type': 'application/pdf' } })
      expect(r.status()).toBe(403)
    }
    const p = await userPage(browser, M)
    const run = p.getByRole('button', { name: 'Run HAZOP pipeline' })
    await expect(run).toBeDisabled()
    expect(await run.evaluate((el) => el.closest('[title]')?.getAttribute('title'))).toBe("Viewers/Members can't do this")
  })

  const reopenSheet = async (p: Page) => { await p.reload(); await p.waitForLoadState('networkidle'); await openDrawing(p); await openSheet(p) }
  // `last` picks the newest matching cell: a row just added is the last empty one, older tests leave empty rows above it.
  const editText = async (p: Page, current: string, next: string, last = false) => {
    const cells = p.getByRole('button', { name: current, exact: true })
    await (last ? cells.last() : cells.first()).click()
    const box = p.locator('textarea.ws-edit'); await box.fill(next); await box.blur()
    await expect(p.getByRole('button', { name: next, exact: true }).first()).toBeVisible()
  }
  const addDeviation = async (p: Page, text: string) => {
    await p.getByRole('button', { name: 'Add deviation' }).click()
    await editText(p, 'Describe the deviation', text, true)
  }

  test('case 72: worksheet add, change, delete survive a reload', async ({ browser }) => {
    const p = await userPage(browser, seed.admin); await openSheet(p)
    await addDeviation(p, 'Live deviation one')
    await reopenSheet(p)
    await expect(p.getByRole('button', { name: 'Live deviation one', exact: true })).toBeVisible()
    await editText(p, 'Live deviation one', 'Live deviation changed')
    await reopenSheet(p)
    await expect(p.getByRole('button', { name: 'Live deviation changed', exact: true })).toBeVisible()
    p.once('dialog', (d) => void d.accept())
    await p.getByRole('button', { name: /^Delete deviation/ }).first().click()
    await reopenSheet(p)
    await expect(p.getByRole('button', { name: 'Live deviation changed', exact: true })).toHaveCount(0)
  })

  test('case 73 and 74: two users, different rows kept; same row last save wins', async ({ browser }) => {
    const a = await userPage(browser, seed.admin), m = await userPage(browser, M)
    await openSheet(a); await openSheet(m)
    await addDeviation(a, 'Admin row'); await reopenSheet(a) // wait for the save to land
    await reopenSheet(m) // a page that has not seen the other user's row yet edits the wrong row (see the finding test)
    await m.getByRole('button', { name: 'Add deviation' }).click()
    await editText(m, 'Describe the deviation', 'Member row', true)
    await reopenSheet(a); await reopenSheet(m)
    for (const p of [a, m]) for (const t of ['Admin row', 'Member row']) await expect(p.getByRole('button', { name: t, exact: true })).toBeVisible()
    // same row at once
    await editText(a, 'Admin row', 'Edit by admin')
    await editText(m, 'Admin row', 'Edit by member')
    await reopenSheet(a); await reopenSheet(m)
    for (const p of [a, m]) await expect(p.getByRole('button', { name: 'Edit by member', exact: true })).toBeVisible()
  })

  test('case 75: the worksheet exports to .xlsx and matches the screen', async ({ browser }) => {
    const p = await userPage(browser, seed.admin); await openSheet(p)
    const dl = p.waitForEvent('download')
    await p.getByRole('button', { name: 'Export XLSX' }).click()
    const d = await dl; const path = 'test-results/export.xlsx'; await d.saveAs(path)
    expect(d.suggestedFilename()).toMatch(/\.xlsx$/)
    const { execFileSync } = await import('node:child_process')
    const text = execFileSync('python', ['-c', "import zipfile,sys;z=zipfile.ZipFile(sys.argv[1]);print(''.join(z.read(n).decode('utf8','ignore') for n in z.namelist() if n.endswith('.xml')))", path]).toString()
    for (const t of ['Edit by member', 'Member row']) expect(text).toContain(t)
  })

  test('case 76: comment on a row, reply as another user, resolve; kept after a reload', async ({ browser }) => {
    const a = await userPage(browser, seed.admin), m = await userPage(browser, M)
    await openSheet(a)
    await a.getByText('Edit by member', { exact: true }).click({ modifiers: ['Control'] })
    await a.getByRole('button', { name: /^Comment( on \d)?$/ }).click()
    await a.getByLabel('Comment', { exact: true }).fill('check this row')
    await a.getByRole('button', { name: 'Post comment' }).click()
    await expect(a.getByRole('button', { name: /^Comment by/ })).toBeVisible()
    await openSheet(m)
    const pin = m.getByRole('button', { name: /^Comment by/ })
    await pin.click()
    await m.getByLabel('Reply', { exact: true }).fill('done, closed it')
    await m.getByRole('button', { name: 'Send reply' }).click()
    await expect(m.getByRole('dialog', { name: 'Comment thread' })).toContainText('done, closed it')
    await m.getByRole('button', { name: 'Resolve thread' }).click()
    await reopenSheet(a)
    await expect(a.getByRole('button', { name: /^Comment by/ })).toHaveCount(0)
    await a.getByRole('button', { name: /Show resolved/ }).click()
    await a.getByRole('button', { name: /^Comment by/ }).click()
    await expect(a.getByRole('dialog', { name: 'Comment thread' })).toContainText('done, closed it')
  })

  test('case 77: study package document is listed and kept after a reload', async ({ browser }) => {
    const p = await userPage(browser, seed.admin)
    await p.getByRole('button', { name: /^Study package/ }).click()
    const chooser = p.waitForEvent('filechooser')
    await p.getByRole('button', { name: /^Attach/ }).first().click()
    await (await chooser).setFiles({ name: 'live-pfd.pdf', mimeType: 'application/pdf', buffer: pdfBytes(1) })
    await expect(p.getByText('live-pfd.pdf')).toBeVisible()
    await p.reload(); await p.waitForLoadState('networkidle'); await openDrawing(p)
    await p.getByRole('button', { name: /^Study package/ }).click()
    await expect(p.getByText('live-pfd.pdf')).toBeVisible()
  })

  test('case 80 and 83: reopening the drawing brings back nodes, worksheet and chat', async ({ browser }) => {
    const p = await userPage(browser, seed.admin)
    await p.getByPlaceholder(/Message the assistant/).fill('Live chat history check')
    await p.getByRole('button', { name: 'Send message' }).click()
    await expect(p.getByText('Live chat history check')).toBeVisible()
    await p.reload(); await p.waitForLoadState('networkidle')
    await p.getByTitle('Back to the upload page').click() // the recent drawings list
    await openDrawing(p)
    await expect(p.getByText('Live chat history check')).toBeVisible()
    await expect(p.getByRole('button', { name: /HAZOP worksheet/ })).toHaveCount(4)
    await openSheet(p)
    await expect(p.getByRole('button', { name: 'Edit by member', exact: true })).toBeVisible()
  })

  test('case 91: nothing about cost, tokens, prices or run limits in the client app', async ({ browser }) => {
    const p = await userPage(browser, seed.admin)
    const bad = /\$\s?\d|cost|token|price|run limit|runs used|contract/i
    const seen = [await p.locator('body').innerText()]
    await openSheet(p); seen.push(await p.locator('body').innerText())
    await p.getByRole('button', { name: 'Close worksheet' }).click()
    await p.getByRole('button', { name: /^Team/ }).click(); seen.push(await p.locator('body').innerText())
    for (const t of seen) expect(t.match(bad)?.[0] ?? '').toBe('')
  })

  test('finding: worksheet banner covers the bottom rows in a 720px window', async ({ browser }) => {
    const p = track(await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage())
    await signIn(p, seed.admin); await openDrawing(p); await openSheet(p)
    await p.getByRole('button', { name: 'Add deviation' }).click()
    await p.waitForTimeout(800)
    await p.screenshot({ path: '.lavish/shots/finding-worksheet-banner.png' })
  })

  test('finding: an edit started while the page refreshes with another user\'s row lands on the wrong row', async ({ browser }) => {
    const a = await userPage(browser, seed.admin), m = await userPage(browser, M)
    await openSheet(a); await openSheet(m)
    await addDeviation(a, 'Race admin row'); await reopenSheet(a)
    await m.getByRole('button', { name: 'Add deviation' }).click()
    await editText(m, 'Describe the deviation', 'Race member row') // edits at once, without waiting for the refresh
    await reopenSheet(a); await reopenSheet(m)
    for (const t of ['Race admin row', 'Race member row']) await expect(a.getByRole('button', { name: t, exact: true }), `${t} lost`).toBeVisible()
  })
})
