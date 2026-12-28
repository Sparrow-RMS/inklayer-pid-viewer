import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { track, registerShots } from './shots'
import { execFileSync } from 'node:child_process'

const KEY = 'shared-test-key'
const PW = 'long-enough-password'
const OP = { email: 'op1@test.local', password: 'operator-pass-123' }
const seed = JSON.parse(readFileSync(process.env.SEED_JSON!, 'utf8'))
const hdr = (tok: string) => ({ 'X-API-Key': KEY, Authorization: `Bearer ${tok}` })
async function login(request: APIRequestContext, email: string) {
  const r = await request.post('/agent/auth/login', { data: { email, password: PW }, headers: { 'X-API-Key': KEY } })
  expect(r.status(), await r.text()).toBe(200)
  return (await r.json()).token as string
}
let n = 0
const freshPdf = () => Buffer.from(`%PDF-1.4\n% fresh ${Date.now()} ${n++}\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n`)
const runPdf = (request: APIRequestContext, tok: string, data: Buffer, name = 'fresh.pdf') =>
  request.post(`/agent/run?fileName=${name}`, { data, headers: { ...hdr(tok), 'Content-Type': 'application/pdf' } })

async function operatorLogin(page: Page) {
  await page.goto('/operator/login'); await page.waitForLoadState('networkidle')
  await page.getByLabel('Email').fill(OP.email); await page.getByLabel('Password').fill(OP.password)
  await page.getByRole('button', { name: /Sign in/ }).click()
  await expect(page.getByRole('heading', { name: 'Organisations' })).toBeVisible({ timeout: 20000 })
}
async function setRuns(page: Page, org: string, value: string) {
  await page.getByLabel('Search organisations').fill(org)
  await page.getByRole('button', { name: `Actions for ${org}` }).click()
  await page.getByRole('button', { name: /Seats, runs and contract/ }).click()
  await page.locator('#op-edit-runs').fill(value)
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
}

registerShots()
test.describe.serial('live 3 - limits, billing, queue', () => {
  let page: Page, tokA = ''
  test.beforeEach(() => { track(page) }) // the shared operator page, once per test
  test.beforeAll(async ({ browser, request }) => {
    page = track(await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage())
    tokA = await login(request, seed.admin)
    await operatorLogin(page)
  })

  test('case 69 and 64: limit 0 refuses a fresh run, a finished drawing still opens', async ({ request }) => {
    await setRuns(page, seed.org, '0')
    const r = await runPdf(request, tokA, freshPdf())
    const text = await r.text()
    expect(r.status(), text).toBeGreaterThanOrEqual(400)
    expect(text).toContain('used all the HAZOP pipeline runs')
    expect(text).not.toMatch(/\d+\s*(\/|of)\s*\d+/) // no numbers shown to the client
    const again = await runPdf(request, tokA, readFileSync(seed.pdf), 'seed-d1.pdf')
    expect(again.status()).toBe(200); expect(await again.text()).toContain('"cached": true')
  })

  test('case 68: clearing the limit shows ? and fresh runs are no longer refused for it', async ({ request }) => {
    await setRuns(page, seed.org, '')
    await page.reload(); await page.getByLabel('Search organisations').fill(seed.org)
    await expect(page.getByRole('row', { name: new RegExp(seed.org) })).toContainText('∞')
    const r = await runPdf(request, tokA, freshPdf()); const text = await r.text()
    expect(text).not.toContain('used all the HAZOP pipeline runs')
  })

  test('case 88 and 86: reopening costs nothing; six months of history', async () => {
    await page.goto('/operator/billing'); await page.waitForLoadState('networkidle')
    const row = page.getByRole('row', { name: new RegExp(seed.org) })
    await expect(row).toBeVisible()
    test.info().annotations.push({ type: 'billing-row', description: (await row.innerText()).replace(/\s+/g, ' ') })
    await row.getByRole('button', { name: /Six-month history/ }).click()
    const dlg = page.getByRole('dialog')
    await expect(dlg).toBeVisible(); await expect(dlg.getByRole('row')).toHaveCount(7)
    const months = (await dlg.innerText()).match(/(January|February|March|April|May|June|July|August|September|October|November|December) 20\d\d/g) ?? []
    test.info().annotations.push({ type: 'months', description: months.join(', ') })
    expect(new Set(months).size).toBe(6)
    await expect(dlg.getByRole('row').nth(1)).toContainText('$0.00') // this month: the reopen above cost nothing
  })

  test('case 59 and 60: a queued run can be cancelled; another organisation cannot see the queue', async ({ request }) => {
    const sp = process.env.SEED_JSON!.replace(/seed\.json$/, '')
    execFileSync('C:/Apoorav/inklayer-pid-viewer/agent/.venv/Scripts/python.exe', ['C:/Apoorav/inklayer-pid-viewer/e2e-live/seed.py', process.env.LIVE_DATA_DIR!, 'C:/Apoorav/inklayer-pid-viewer/data/eval/dg010-general-fixes/jobs/drawing-d6b400884b94', sp + 'seed-b.json'], { cwd: 'C:/Apoorav/inklayer-pid-viewer/agent', env: { ...process.env, PIPELINE_JOBS_DIR: process.env.LIVE_DATA_DIR!, ANTHROPIC_API_KEY: 'invalid-test-key', OPENAI_API_KEY: 'invalid-test-key' } })
    const b = JSON.parse(readFileSync(sp + 'seed-b.json', 'utf8'))
    const tokB = await login(request, b.admin)
    const pdf = readFileSync(seed.pdf), stamp = Date.now()
    const runs = [1, 2, 3].map((i) => runPdf(request, tokA, pdf, `q${i}-${stamp}.pdf`).catch(() => null)) // three fresh runs, one slot per organisation
    let queued: any[] = []
    for (let i = 0; i < 20 && queued.length < 1; i++) {
      await new Promise((r) => setTimeout(r, 250))
      const list = await (await request.get('/agent/runs', { headers: hdr(tokA) })).json()
      queued = (Array.isArray(list) ? list : list.runs ?? []).filter((x: any) => x.state === 'queued')
    }
    test.info().annotations.push({ type: 'queued seen', description: String(queued.length) })
    const other = await (await request.get('/agent/runs', { headers: hdr(tokB) })).json()
    expect(JSON.stringify(other)).toBe('[]') // case 60
    expect(queued.length, 'no queued run was seen: the runs finished too fast').toBeGreaterThan(0)
    const del = await request.delete(`/agent/runs/${queued[0].runId}`, { headers: hdr(tokA) })
    expect(del.status()).toBe(204) // case 59
    await Promise.all(runs)
  })
})
