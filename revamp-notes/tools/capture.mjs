// Captures the viewer screens and the iPad audit for one build. Re-run it on the "before" build and on the
// "after" build with different --base and --out, then diff the two folders.
//
//   node revamp-notes/tools/capture.mjs --base http://127.0.0.1:5201 --out revamp-notes/before [--browser webkit|chromium]
//
// Serve the build first: `npx vite preview --port 5201 --strictPort` in the worktree being measured.
// Every /agent call is answered here from memory (same shapes as e2e/ui/fixture.ts). No agent server is
// reached, so no pipeline or harness run can start; any non-GET call is answered 404 and listed in the report.
import { chromium, webkit } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]]] : acc), []))
const base = args.base ?? 'http://127.0.0.1:5201'
const out = path.resolve(args.out ?? path.join(here, '..', 'before'))
const browserName = args.browser ?? 'webkit'
const pdfPath = path.resolve(here, '..', '..', 'agent', 'tests', 'fixtures', 'pid-sample.pdf')
const auditJs = fs.readFileSync(path.join(here, 'sparrow-ipad-audit.js'), 'utf8')
fs.mkdirSync(out, { recursive: true })

const JOB = 'ws-job'
const user = { id: 'u-admin', email: 'admin@example.com', name: 'Test admin', role: 'admin' }
const node = { id: 'N1', nodeUuid: 'u1', label: 'Feed line', description: 'Feed to the tank', categories: [], entityIds: [], bbox: { x: 0.1, y: 0.1, width: 0.2, height: 0.2 }, routes: [] }
const nodeDocument = { pages: [{ pageIndex: 0, nodes: [node] }] }
const questions = [1, 2, 3, 4].map((i) => ({ id: `q${i}`, source: 'fixture', kind: 'identity', question: `What is the tag of vessel ${i}?`, whyItMatters: 'The worksheet names it.', assumedMeanwhile: 'Unnamed.', entityIds: [], nodeIds: ['N1'], interlockRefs: [], located: false, purpose: i < 4 ? 'needed' : 'clarify', effect: '', scope: null }))
const items = questions.map((q, i) => ({ id: `i${i + 1}`, kind: 'question', questionId: q.id, text: q.question, answer: '', entityIds: [], nodeIds: ['N1'], area: null, tries: 0, status: 'draft', dontKnow: false, updatedBy: null, updatedAt: null }))
const cards = [1, 2, 3].map((k) => ({ id: `c${k}`, batchId: 'b1', itemId: `i${k}`, status: 'pending', findings: [], warnings: [], pipelineIds: [], decidedBy: null, decidedAt: null, change: { id: `c${k}`, type: 'set_tag', itemId: `i${k}`, reason: `Reason ${k}`, target: { entityId: `e${k}` }, value: { tag: `TK-0${k}` } } }))
const review = { questions, items, batches: [], cards, log: [], effectiveNodes: nodeDocument, nodeIds: {}, openCount: 4, answeredCount: 0, recordedCount: 0 }
const recent = [{ jobId: JOB, fileName: 'feed.pdf', updatedAt: null, pages: 1, nodes: 1, consolidated: false, deviations: 2, nodesWithWorksheet: 1, has3dView: false, source: 'harness' }]

const blockedWrites = []
const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

async function answer(route) {
  const req = route.request()
  const p = new URL(req.url()).pathname
  if (req.method() !== 'GET') {
    blockedWrites.push(`${req.method()} ${p}`)
    return json(route, { detail: 'capture: writes are not answered' }, 404)
  }
  if (p === '/agent/auth/me') return json(route, { user })
  if (p === '/agent/jobs') return json(route, recent)
  if (p === `/agent/jobs/${JOB}/source.pdf`) return route.fulfill({ status: 200, contentType: 'application/pdf', body: fs.readFileSync(pdfPath) })
  if (p === `/agent/jobs/${JOB}/nodes`) return json(route, { jobId: JOB, fileName: 'feed.pdf', consolidated: false, document: nodeDocument, validation: [] })
  if (p === `/agent/jobs/${JOB}/review`) return json(route, review)
  if (p.endsWith('/comments')) return json(route, { threads: [] })
  if (p.endsWith('/summary')) return json(route, {})
  if (p.endsWith('/entities')) return json(route, [])
  if (p.endsWith('/worksheet')) return json(route, [])
  if (p.endsWith('/worksheet/unassigned')) return json(route, [])
  if (p.endsWith('/review/estimate')) return json(route, { tokens: 0, usd: 0, items: [] })
  if (p.startsWith('/agent/plant-scene/')) return json(route, { jobId: JOB, forms: null, formsStale: false, pages: [] })
  if (p === `/agent/plant3d/${JOB}`) return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>3D page</p>' })
  if (p === '/agent/runs') return json(route, [])
  if (p === '/agent/bots') return json(route, { bots: [], drawingTools: [], contributions: [] })
  if (p === '/agent/mcp-servers') return json(route, [])
  if (p.startsWith('/agent/chat/')) return json(route, { messages: [] })
  return json(route, { detail: 'capture fixture' }, 404)
}

const screens = [
  { w: 1180, h: 820, touch: true, label: 'ipad-landscape' },
  { w: 820, h: 1180, touch: true, label: 'ipad-portrait' },
  { w: 1920, h: 900, touch: false, label: 'desktop' },
]

const launcher = browserName === 'chromium' ? chromium : webkit
const browser = await launcher.launch()
const report = { base, browser: browserName, when: new Date().toISOString(), screens: {}, blockedWrites }

for (const s of screens) {
  const key = `${s.w}x${s.h}`
  const steps = {}
  const ctx = await browser.newContext({ viewport: { width: s.w, height: s.h }, hasTouch: s.touch, isMobile: s.touch })
  await ctx.addInitScript(([token, stored]) => {
    localStorage.setItem('inklayer.session', token)
    localStorage.setItem('inklayer.user', stored)
  }, ['token-admin', JSON.stringify(user)])
  const page = await ctx.newPage()
  await page.route('**/agent/**', answer)
  const step = async (name, fn) => {
    try { await fn(); steps[name] = 'ok' } catch (e) { steps[name] = `failed: ${String(e.message).split('\n')[0].slice(0, 200)}` }
  }
  const shot = (name) => page.screenshot({ path: path.join(out, `${key}-${name}.png`) })

  await page.goto(`${base}/viewer`, { waitUntil: 'domcontentloaded', timeout: 120000 })
  // Open the drawing from Recent (no upload, no run). Waits for the review and page 1 to paint.
  await step('openFromRecent', async () => {
    const reviewLoaded = page.waitForResponse((r) => r.url().endsWith(`/agent/jobs/${JOB}/review`), { timeout: 60000 })
    await page.getByRole('button', { name: /feed\.pdf/ }).click({ timeout: 60000 })
    await reviewLoaded
    await page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]').waitFor({ timeout: 60000 })
    await page.waitForTimeout(800)
  })
  await step('viewer-idle', () => shot('viewer-idle'))

  if (s.touch) {
    await step('touchAudit', async () => {
      await page.addScriptTag({ content: auditJs })
      await page.addScriptTag({ content: fallbackAudit() })
      const touch = await page.evaluate(() => JSON.parse(JSON.stringify(window.__sparrowTouchAudit({}))))
      const acc = await page.evaluate(() => window.__sparrowAudit())
      fs.writeFileSync(path.join(out, `${key}-touch-audit.json`), JSON.stringify(touch, null, 2))
      fs.writeFileSync(path.join(out, `${key}-a11y-audit.json`), JSON.stringify(acc, null, 2))
      report.screens[key] = { targets: touch.targets, overflow: touch.overflow, text: touch.text, inputs: touch.inputs, viewportUnits: touch.viewportUnits, a11y: acc }
    })
  }

  await step('chat-node-cards', async () => {
    await page.getByRole('tab', { name: /^Chat$/ }).click({ timeout: 10000 })
    await page.waitForTimeout(400)
    await shot('chat-node-cards')
  })
  await step('run-menu', async () => {
    await page.getByRole('button', { name: 'Run options' }).click({ timeout: 10000 })
    await page.waitForTimeout(300)
    await shot('run-menu')
    await page.keyboard.press('Escape') // close only: menu items are never clicked (they start runs)
    await page.waitForTimeout(200)
  })
  await step('3d-nodes', async () => {
    await page.getByRole('button', { name: '3D', exact: true }).click({ timeout: 10000 })
    await page.getByRole('menuitem', { name: /Nodes in 3D/ }).click({ timeout: 10000 })
    await page.getByRole('dialog', { name: 'HAZOP nodes in 3D' }).waitFor({ timeout: 30000 })
    await page.waitForTimeout(800)
    await shot('3d-nodes')
    await page.keyboard.press('Escape')
    await page.waitForTimeout(300)
  })
  await step('3d-plant', async () => {
    await page.getByRole('button', { name: '3D', exact: true }).click({ timeout: 10000 })
    await page.getByRole('menuitem', { name: /^3D view/ }).click({ timeout: 10000 })
    await page.getByRole('dialog', { name: '3D plant view' }).waitFor({ timeout: 30000 })
    await page.waitForTimeout(800)
    await shot('3d-plant')
  })
  report.screens[key] = { ...(report.screens[key] ?? {}), steps }
  await ctx.close()
}

await browser.close()
fs.writeFileSync(path.join(out, 'capture-report.json'), JSON.stringify(report, null, 2))
console.log(JSON.stringify(report.screens, null, 1).slice(0, 4000))
console.log(`blocked writes: ${blockedWrites.length ? [...new Set(blockedWrites)].join(', ') : 'none'}`)

// __sparrowAudit is named in revamp-notes/SPEC.md but is not in sparrow-ipad-audit.js, so it is defined here:
// visible interactive controls with no accessible name (aria-label, aria-labelledby, text, title, value, or a label).
function fallbackAudit() {
  return `if(!window.__sparrowAudit){window.__sparrowAudit=function(){
    var sel='button,a[href],input:not([type=hidden]),select,textarea,[role=button],[role=tab],[role=menuitem],[role=switch],[role=checkbox],[role=radio],[role=combobox],summary';
    var els=[].slice.call(document.querySelectorAll(sel)).filter(function(e){var r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'});
    var named=function(e){return !!(e.getAttribute('aria-label')||e.getAttribute('aria-labelledby')||(e.textContent||'').trim()||e.getAttribute('title')||e.value||(e.labels&&e.labels.length)||e.querySelector('img[alt],svg[aria-label],svg title'))};
    var bad=els.filter(function(e){return !named(e)});
    return {interactive:els.length,withoutAccessibleName:bad.length,examples:bad.slice(0,5).map(function(e){return e.tagName.toLowerCase()+(e.className&&typeof e.className==='string'?'.'+e.className.trim().split(/\\s+/)[0]:'')})};
  }}`
}
