import { test, expect, type Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync } from 'node:fs'
import path from 'node:path'

// The saved DG-004 harness job. Read only: every /agent call is answered from these files
// inside the browser, so the test writes nothing to data/ and needs no agent server.
const JOB = 'drawing-cca3b9742e1b-h20261201t040253z'
const JOB_DIR = path.resolve('data/jobs', JOB)
const PDF_NAME = 'HW037-350-E-PR-DG-004_REV B_clean 1.pdf'
const SHOTS = path.resolve('.lavish/zoom-test')

type Box = { x: number; y: number; width: number; height: number }
type Ent = { id: string; agentId?: string; tag?: string; category: string; type: string; bbox: Box | null; routes: unknown; page: number }

const read = (p: string) => JSON.parse(readFileSync(path.join(JOB_DIR, p), 'utf-8'))

/** Same id the viewer computes for a PDF (hazopApi.studyIdFor): slug of the name + sha256[:12] of the bytes. */
function studyIdFor(name: string, bytes: Buffer) {
  const slug = name.replace(/\.[^.]*$/, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)
  return `${slug}-${createHash('sha256').update(bytes).digest('hex').slice(0, 12)}`
}

function fixtures() {
  const step1 = read('step1.json')
  const step3 = read('step3.json')
  const ents: Ent[] = step1.pages[0].entities
  const byAgent = new Map(ents.filter(e => e.agentId).map(e => [e.agentId!, e.id]))
  const byLocal = new Map(step3.pages[0].nodes.map((n: { id: string; hazop: { localId: string } }) => [n.hazop.localId, n.id]))
  const questions = read('harness/output/questions.json').questions.map((q: Record<string, unknown>, i: number) => {
    const entityIds = (q.entityIds as string[]).map(a => byAgent.get(a)).filter(Boolean)
    return { ...q, id: `H${i + 1}`, source: 'harness', entityIds, nodeIds: (q.nodeIds as string[]).map(l => byLocal.get(l)).filter(Boolean), located: entityIds.length > 0 }
  })
  const items = questions.map((q: { id: string; question: string; entityIds: string[]; nodeIds: string[] }) => ({
    id: q.id, kind: 'question', questionId: q.id, text: q.question, answer: '', entityIds: q.entityIds, nodeIds: q.nodeIds,
    area: null, tries: 0, status: 'draft', updatedBy: null, updatedAt: null,
  }))
  const h12 = questions.find((q: { question: string }) => /FA-004 and FA-005/.test(q.question))
  // One pending card about the FA-004 arrestor on TK-05 (the second FA-004), to test the card click.
  const fa004tk05 = h12.entityIds[1]
  const card = {
    id: 'b1-1', batchId: 'b1', itemId: h12.id, status: 'pending', findings: [], warnings: [], pipelineIds: [fa004tk05],
    decidedBy: null, decidedAt: null,
    change: { id: 'b1-1', itemId: h12.id, type: 'add_flag', reason: 'Duplicate tag on TK-05', evidence: '', drawingDisagrees: false,
      target: { entity: ents.find(e => e.id === fa004tk05)?.agentId }, value: { text: 'duplicate tag FA-004' } },
  }
  const h1 = questions.find((q: { question: string }) => /approved causes, actions, voting/.test(q.question))
  // A data-only card with no ids of its own boxes all of its question's items, like DG-010 H6's cards.
  const spread = { ...card, id: 'b1-2', itemId: h1.id, pipelineIds: [],
    change: { id: 'b1-2', itemId: h1.id, type: 'set_node_interlocks', reason: '', evidence: '', drawingDisagrees: false, target: { node: 'N1' }, value: {} } }
  const review = {
    questions, items, batches: [], cards: [card, spread], log: [], effectiveNodes: step3, nodeIds: {},
    openCount: items.length, answeredCount: 0,
  }
  const entities = ents.map(e => ({ id: e.id, agentId: e.agentId, tag: e.tag, category: e.category, type: e.type, bbox: e.bbox, routes: e.routes, pageIndex: 0 }))
  return { review, entities, byId: new Map(ents.map(e => [e.id, e])), card, spread, h1 }
}

/** The page's rendered width (grows when zoomed) and where a page-fraction box sits relative to the view centre. */
async function viewState(page: Page, box: Box) {
  return page.evaluate((b) => {
    const pg = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')
    const ct = pg?.parentElement?.parentElement
    if (!pg || !ct) return { pageWidth: 0, dx: 1, dy: 1, boxPx: 0 } // the viewer is remounting after a focus change
    const p = pg.getBoundingClientRect(), c = ct.getBoundingClientRect()
    const cx = p.left + pg.clientLeft + (b.x + b.width / 2) * pg.clientWidth
    const cy = p.top + pg.clientTop + (b.y + b.height / 2) * pg.clientHeight
    return { pageWidth: pg.clientWidth, dx: Math.abs(cx - (c.left + c.width / 2)) / c.width, dy: Math.abs(cy - (c.top + c.height / 2)) / c.height,
             boxPx: b.width * pg.clientWidth }
  }, box)
}

/** The page width once inklayer's late page-width fit has been applied and held for 1.5 s. */
async function fittedWidth(page: Page) {
  let last = 0
  await expect.poll(async () => {
    const s = await page.evaluate(() => {
      const pg = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')
      return { w: pg?.clientWidth ?? 0, cw: pg?.parentElement?.parentElement?.clientWidth ?? 0 }
    })
    const same = s.w > 0 && s.w < s.cw && s.w === last // actual size (wider than the view) is not the fit
    last = s.w
    return same
  }, { timeout: 20000, intervals: [1500] }).toBe(true)
  return last
}

const boxesInView = (page: Page) => page.evaluate(() => {
  const ov = document.querySelector('[data-focus-overlay]')!.getBoundingClientRect()
  return [...document.querySelectorAll('[data-focus-entity]')].every(b => { const r = b.getBoundingClientRect(); return r.left >= ov.left - 1 && r.right <= ov.right + 1 && r.top >= ov.top - 1 && r.bottom <= ov.bottom + 1 })
})

/** The app logs `[zoom] +ms step` per focus; a focus is finished at its `zoomed + centred` or `centred (no zoom needed)` mark. */
const zoomLogs = new WeakMap<Page, string[]>()
const zoomsFinished = (page: Page) => zoomLogs.get(page)!.filter(m => /zoomed \+ centred|centred \(no zoom needed\)/.test(m)).length
/** Wait until more focuses have finished than `before`; returns the `[zoom]` lines logged so far. */
async function zoomFinished(page: Page, before: number) {
  await expect.poll(() => zoomsFinished(page), { timeout: 15000 }).toBeGreaterThan(before)
  return zoomLogs.get(page)!.join('\n')
}

// The sidebar has tabs: a question row is in Questions, a change card in Changes (its Show on drawing / Hide from drawing button toggles the focus).
const openQuestion = async (page: Page, id: string) => {
  await page.getByRole('tab', { name: /^Questions/ }).click()
  await page.getByRole('region', { name: `Question ${id}` }).locator('summary').click()
}
const cardToggle = async (page: Page, item: string, headline: RegExp) => {
  await page.getByRole('tab', { name: /^Changes/ }).click()
  return page.getByRole('region', { name: `Changes for ${item}` }).getByRole('article', { name: headline }).getByRole('button', { name: /(Show on|Hide from) drawing/ })
}

/** Mock /agent from the saved job, upload the PDF and wait for the fitted page width. */
async function open(page: Page, review: unknown, entities: unknown) {
  zoomLogs.set(page, [])
  page.on('console', m => { if (m.text().startsWith('[zoom]')) zoomLogs.get(page)!.push(m.text()) })
  const pdf = readFileSync(path.join(JOB_DIR, 'source.pdf'))
  const pdfStudy = studyIdFor(PDF_NAME, pdf)
  await page.addInitScript(([key, job]) => localStorage.setItem(key, job), [`harnessJob:${pdfStudy}`, JOB])
  await page.route('**/agent/**', route => {
    const u = new URL(route.request().url()).pathname
    if (u.endsWith(`/jobs/${JOB}/review`)) return route.fulfill({ json: review })
    if (u.endsWith(`/jobs/${JOB}/entities`)) return route.fulfill({ json: entities })
    if (u.endsWith('/review/estimate')) return route.fulfill({ json: { tokens: 0, usd: 0, items: [] } })
    if (u.includes('/agent/chat/')) return route.fulfill({ json: { threadId: JOB, messages: [] } })
    if (u.endsWith('/agent/health')) return route.fulfill({ json: { ok: true, hasApiKey: false, busy: false } })
    return route.fulfill({ status: 404, json: { detail: 'not needed for this test' } })
  })
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 90000 })
  await page.locator('input[type=file]').first().setInputFiles({ name: PDF_NAME, mimeType: 'application/pdf', buffer: pdf })
  const accordion = page.getByRole('tablist', { name: 'Review sidebar' })
  await expect(accordion).toBeVisible({ timeout: 60000 })
  await expect(page.getByText(/Loaded \d+ nodes? from the harness run/)).toBeVisible({ timeout: 60000 }) // the harness paint remounts the viewer; measure after it
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 60000 })
  return { accordion, start: await fittedWidth(page) }
}

test.skip(!existsSync(JOB_DIR), 'the saved DG-004 harness job is not in data/jobs') // reason: team data, not in git; absent on other machines

test('opening a question and clicking a card zoom the drawing in on the item', async ({ page }) => {
  mkdirSync(SHOTS, { recursive: true })
  const { review, entities, byId, card } = fixtures()
  const { start } = await open(page, review, entities)
  await page.screenshot({ path: path.join(SHOTS, '1-before.png') })
  await page.evaluate(() => {
    const pg = document.querySelector('.pdfViewer .page[data-page-number="1"]')!
    ;(window as unknown as { focusPage: Element }).focusPage = pg
  })

  // 1. Open the vent question (H6): its first item is the FA-004 arrestor on TK-01.
  const h6 = review.questions.find((q: { question: string }) => /inbreathing and outbreathing/.test(q.question))
  const first = byId.get(h6.entityIds[0])!.bbox!
  await openQuestion(page, h6.id)
  await expect.poll(async () => (await viewState(page, first)).pageWidth, { timeout: 15000 }).toBeGreaterThan(start * 2)
  await expect.poll(async () => { const s = await viewState(page, first); return Math.max(s.dx, s.dy) }, { timeout: 10000 }).toBeLessThan(0.1)
  const q = await viewState(page, first)
  await expect(page.locator('[data-focus-overlay="H6"] [data-focus-entity]')).toHaveCount(h6.entityIds.length)
  console.log('question timing:\n' + await zoomFinished(page, 0))
  await page.screenshot({ path: path.join(SHOTS, '2-question-H6-zoomed.png') })

  // 2. Click the card about FA-004 on TK-05.
  const target = byId.get(card.pipelineIds[0])!.bbox!
  await page.evaluate(() => {
    const w = window as unknown as { focusWidths: number[] }
    w.focusWidths = []
    const pg = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')!
    new MutationObserver(() => w.focusWidths.push(pg.clientWidth)).observe(pg, { attributes: true, attributeFilter: ['style'] })
  })
  const finishedBeforeCard = zoomsFinished(page)
  await (await cardToggle(page, card.itemId, /^Flag an item for a check/)).click()
  await expect.poll(async () => { const s = await viewState(page, target); return Math.max(s.dx, s.dy) }, { timeout: 15000 }).toBeLessThan(0.1)
  const c = await viewState(page, target)
  expect(c.pageWidth).toBeGreaterThan(start * 2)
  await zoomFinished(page, finishedBeforeCard)
  expect(await page.evaluate(() => document.querySelector('.pdfViewer .page[data-page-number="1"]') === (window as unknown as { focusPage: Element }).focusPage)).toBe(true)
  const widths = await page.evaluate(() => (window as unknown as { focusWidths: number[] }).focusWidths)
  expect(widths.every(w => w > start * 2)).toBe(true)
  await expect(page.locator('[data-focus-overlay="H12"] [data-focus-entity]')).toHaveCount(1) // add_flag: the item boxed once, cyan
  console.log('card timing:\n' + await zoomFinished(page, finishedBeforeCard))
  await page.screenshot({ path: path.join(SHOTS, '3-card-H12-zoomed.png') })

  console.log(JSON.stringify({ startWidth: start, question: { tag: byId.get(h6.entityIds[0])!.tag, ...q }, card: { tag: byId.get(card.pipelineIds[0])!.tag, ...c } }))
})

test('a spread-out card fits its boxes and never zooms out past page width', async ({ page }) => {
  const { review, entities, spread, h1 } = fixtures()
  const { start } = await open(page, review, entities)
  const h6 = review.questions.find((q: { question: string }) => /inbreathing and outbreathing/.test(q.question))
  const cardButton = { click: async () => (await cardToggle(page, spread.itemId, /^Change the interlocks/)).click() }
  const width = async () => (await viewState(page, { x: 0, y: 0, width: 0, height: 0 })).pageWidth

  // From page width: the boxes already fit, so the view only centres.
  await cardButton.click()
  await expect(page.locator('[data-focus-overlay] [data-focus-entity]')).toHaveCount(h1.entityIds.length)
  await zoomFinished(page, 0)
  const w1 = await width()
  console.log(JSON.stringify({ start, afterCardFromPageWidth: w1, ratio: w1 / start }))
  expect(w1).toBeGreaterThanOrEqual(start * 0.95)
  expect(await boxesInView(page)).toBe(true)

  // Close the card, open the vent question (zooms in), then open the spread card from there.
  await cardButton.click()
  const finishedBeforeQuestion = zoomsFinished(page)
  await openQuestion(page, h6.id)
  await expect.poll(width, { timeout: 15000 }).toBeGreaterThan(start * 2)
  await zoomFinished(page, finishedBeforeQuestion) // the question's own focus must end before the card's is counted
  const finishedBeforeSpread = zoomsFinished(page)
  await cardButton.click()
  await zoomFinished(page, finishedBeforeSpread)
  await expect(page.locator('[data-focus-overlay] [data-focus-entity]')).toHaveCount(h1.entityIds.length)
  await expect.poll(async () => (await boxesInView(page)) ? 1 : 0, { timeout: 10000 }).toBe(1)
  const w2 = await width()
  console.log(JSON.stringify({ afterCardFromQuestion: w2, ratio: w2 / start }))
  expect(w2).toBeGreaterThan(start * 1.3)
  expect(await boxesInView(page)).toBe(true)
})
