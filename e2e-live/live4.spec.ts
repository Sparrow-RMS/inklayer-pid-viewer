import { expect, test, type APIRequestContext } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'

const KEY = 'shared-test-key', PW = 'long-enough-password'
const dir = process.env.SEED_JSON!.replace(/seed\.json$/, '')
const SRC = 'C:/Apoorav/inklayer-pid-viewer/data/eval/dg010-general-fixes/jobs/drawing-d6b400884b94'
const hdr = (tok: string) => ({ 'X-API-Key': KEY, Authorization: `Bearer ${tok}` })
const seedOrg = (out: string) => {
  execFileSync('C:/Apoorav/inklayer-pid-viewer/agent/.venv/Scripts/python.exe', ['C:/Apoorav/inklayer-pid-viewer/e2e-live/seed.py', process.env.LIVE_DATA_DIR!, SRC, out], { cwd: 'C:/Apoorav/inklayer-pid-viewer/agent', env: { ...process.env, PIPELINE_JOBS_DIR: process.env.LIVE_DATA_DIR!, ANTHROPIC_API_KEY: 'invalid-test-key', OPENAI_API_KEY: 'invalid-test-key' } })
  return JSON.parse(readFileSync(out, 'utf8'))
}
async function login(request: APIRequestContext, email: string) {
  const r = await request.post('/agent/auth/login', { data: { email, password: PW }, headers: { 'X-API-Key': KEY } })
  return (await r.json()).token as string
}
const post = (request: APIRequestContext, tok: string, pdf: Buffer, name: string) =>
  request.post(`/agent/run?fileName=${name}`, { data: pdf, headers: { ...hdr(tok), 'Content-Type': 'application/pdf' } }).catch(() => null)
const list = async (request: APIRequestContext, tok: string) => (await (await request.get('/agent/runs', { headers: hdr(tok) })).json()) as any[]

test('cases 52 to 55: one slot - other organisation queued, own queue counts ahead, fair order, same drawing once', async ({ request }) => {
  const A = seedOrg(dir + 'q-a.json'), B = seedOrg(dir + 'q-b.json')
  const tA = await login(request, A.admin), tB = await login(request, B.admin)
  const pdf = readFileSync(A.pdf), t = Date.now()
  const started: string[] = [] // order in which runs reached 'running'
  const seen = new Set<string>()
  const watch = async () => {
    const snaps = { a: [] as any[], b: [] as any[] }
    for (let i = 0; i < 400; i++) {
      snaps.a = await list(request, tA); snaps.b = await list(request, tB)
      for (const r of [...snaps.a, ...snaps.b]) if (r.state === 'running' && !seen.has(r.runId)) { seen.add(r.runId); started.push(r.fileName) }
      if (!snaps.a.length && !snaps.b.length && started.length >= 4) break
      await new Promise((r) => setTimeout(r, 100))
    }
  }
  const pending = [post(request, tA, pdf, `x-${t}.pdf`)]
  await new Promise((r) => setTimeout(r, 600))
  pending.push(post(request, tA, pdf, `y-${t}.pdf`)); pending.push(post(request, tA, pdf, `y-${t}.pdf`)) // case 55: the same drawing twice
  await new Promise((r) => setTimeout(r, 300))
  pending.push(post(request, tA, pdf, `z-${t}.pdf`))
  await new Promise((r) => setTimeout(r, 300))
  pending.push(post(request, tB, readFileSync(B.pdf), `w-${t}.pdf`))
  await new Promise((r) => setTimeout(r, 400))
  const a = await list(request, tA), b = await list(request, tB)
  test.info().annotations.push({ type: 'A queue', description: JSON.stringify(a.map((r) => [r.fileName.slice(0, 1), r.state, r.ahead])) })
  test.info().annotations.push({ type: 'B queue', description: JSON.stringify(b.map((r) => [r.fileName.slice(0, 1), r.state, r.ahead])) })
  expect(b.some((r) => r.state === 'queued'), 'case 52: B waits for a free slot').toBe(true)
  expect(a.filter((r) => r.state === 'queued').some((r) => r.ahead >= 1), 'case 53: own queue counts runs ahead').toBe(true)
  expect(a.filter((r) => r.fileName.startsWith('y-')).length, 'case 55: the same drawing twice is one run').toBe(1)
  await watch(); await Promise.all(pending)
  test.info().annotations.push({ type: 'start order', description: started.map((f) => f[0]).join(' ') })
  const order = started.map((f) => f[0])
  expect(order.indexOf('w'), 'case 54: B runs before A\'s other queued drawings').toBeLessThan(order.indexOf('z'))
})
