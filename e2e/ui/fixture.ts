import { expect, type Page, type Route } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { seedSession, type Role } from '../mockAgent'

// The in-memory /agent server for the UI specs and e2e/worksheet.spec.ts: worksheet, review, proposal and Generate routes
// that bots' e2e/mockAgent.ts does not have. Every /agent call is answered here, so no agent server and no file in data/ is needed.
const userOf = (r: Role) => ({ id: `u-${r}`, email: `${r}@example.com`, name: `Test ${r}`, role: r })
export const JOB = 'ws-job'
export const NODE = { id: 'N1', nodeUuid: 'u1', label: 'Feed line', description: 'Feed to the tank', categories: [], entityIds: [], bbox: { x: 0.1, y: 0.1, width: 0.2, height: 0.2 }, routes: [] as unknown[] }

export type Dev = ReturnType<typeof dev>
export const dev = (id: string, over: Record<string, unknown> = {}) => ({
  id, studyId: JOB, nodeId: 'N1', nodeLabel: 'Feed line', nodeUuid: 'u1', parameter: 'Flow', guideword: 'NO/LESS', deviation: `Deviation ${id}`, position: Number(id.slice(1)),
  causes: [{ id: `${id}c1`, text: `Cause of ${id}`, consequences: [] as unknown[], origin: 'model' as string | null, edited: 0, notes: [] as unknown[] }],
  origin: 'model' as string | null, edited: 0, needsReview: null as string | null, needsReviewAt: null as string | null, notes: [] as unknown[], ...over,
})

/** A review with `n` questions (the first three are "needed") and, for n > 0, three pending set_tag cards. */
function reviewState(n: number, nodeDocument: unknown) {
  const questions = Array.from({ length: n }, (_, i) => ({
    id: `q${i + 1}`, source: 'fixture', kind: 'identity', question: `What is the tag of vessel ${i + 1}?`, whyItMatters: 'The worksheet names it.', assumedMeanwhile: 'Unnamed.',
    entityIds: [], nodeIds: ['N1'], interlockRefs: [], located: false, purpose: i < 3 ? 'needed' : 'clarify', effect: '', ...(i === 1 ? { choices: ['TK-02', 'TK-03'] } : {}), scope: null,
  }))
  const items = questions.map((q, i) => ({ id: `i${i + 1}`, kind: 'question', questionId: q.id, text: q.question, answer: '', entityIds: [], nodeIds: ['N1'], area: null, tries: 0, status: 'draft', dontKnow: false, updatedBy: null, updatedAt: null }))
  const cards = n === 0 ? [] : [1, 2, 3].map((k) => ({
    id: `c${k}`, batchId: 'b1', itemId: `i${k}`, status: 'pending', findings: [], warnings: k === 2 ? ['Accepting this alone leaves N1 and N3 without setpoints.'] : [], pipelineIds: [], decidedBy: null, decidedAt: null,
    change: { id: `c${k}`, type: 'set_tag', itemId: `i${k}`, reason: `Reason ${k}`, target: { entityId: `e${k}` }, value: { tag: `TK-0${k}` } },
  }))
  return { questions, items, batches: [], cards, log: [], effectiveNodes: nodeDocument, nodeIds: {}, openCount: n, answeredCount: 0, recordedCount: 0 }
}

/** The in-memory server. `server.generate` picks what Generate answers (it proposes one row by default). */
export function stubServer(initial: Dev[], questions = 4, extra: { node?: typeof NODE; moveCard?: boolean; otherNode?: boolean; unassigned?: Dev[]; missing?: string[]; role?: Role; recent?: boolean; pageIndex?: number } = {}) {
  const server = {
    devs: initial,
    unassigned: extra.unassigned ?? [],
    deleted: [] as string[], // DELETE /hazop/<kind>/<id> calls: `deviations/d1`
    proposals: [] as { id: string; status: string; change: unknown; [k: string]: unknown }[],
    generate: 'propose' as 'busy' | 'propose', // the server no longer answers 423, so 'busy' only exercises the old UI branch
    calls: [] as string[],
    clears: [] as unknown[], // bodies the clear route received
    sends: 0, // POST /review/send calls
    decisions: [] as string[], // `c1 accept` ...
    answers: [] as { id: string; answer: string; dontKnow: boolean }[], // PUT /review/items/<id> bodies
    fail: { answer: false, send: false, decide: false }, // true: that route answers 500 { detail: 'Fixture failure' } until reset
  }
  const nodeDocument = { pages: [{ pageIndex: extra.pageIndex ?? 0, nodes: [extra.node ?? NODE] }] }
  const review = reviewState(questions, nodeDocument)
  if (extra.otherNode) review.items[3].nodeIds = ['N2'] // the "helps clarify" question belongs to another node, for the node filter
  // A pending "move item e1 to N3" card, for the Both / A / B overlay.
  if (extra.moveCard) review.cards.push({ id: 'cmove', batchId: 'b1', itemId: 'i1', status: 'pending', findings: [], warnings: [], pipelineIds: [], decidedBy: null, decidedAt: null, change: { id: 'cmove', type: 'move_to_node', itemId: 'i1', reason: 'Move the feed route to N3', target: { entities: ['e1'] }, value: { node: 'N3' } } } as never)
  const handler = async (route: Route) => {
    const request = route.request()
    const url = new URL(request.url())
    const p = url.pathname
    const method = request.method()
    server.calls.push(`${method} ${p}${url.search}`)
    // The review loop: answers, send, card previews and decisions mutate `review`, as review/api.py does.
    const answer = p.match(/\/review\/items\/(i\d+)$/)
    if (answer && method === 'PUT') {
      if (server.fail.answer) return route.fulfill({ status: 500, json: { detail: 'Fixture failure' } })
      const { answer: text, dontKnow } = request.postDataJSON()
      const item = review.items.find((i) => i.id === answer[1])!
      Object.assign(item, { answer: text, dontKnow: !!dontKnow })
      server.answers.push({ id: item.id, answer: text, dontKnow: !!dontKnow })
      review.answeredCount = review.items.filter((i) => i.answer.trim() && !i.dontKnow).length
      return route.fulfill({ json: item })
    }
    if (p.endsWith('/review/send')) {
      if (server.fail.send) return route.fulfill({ status: 500, json: { detail: 'Fixture failure' } })
      server.sends++
      const sent = review.items.filter((i) => i.answer.trim() && !i.dontKnow && i.status === 'draft')
      sent.forEach((i) => Object.assign(i, { status: 'sent', tries: i.tries + 1 }))
      const batch = { id: 'b2', itemIds: sent.map((i) => i.id), status: 'done', startedAt: '', endedAt: null, model: null, usage: null, costUsd: null, error: null, cardIds: [], dropped: [] }
      return route.fulfill({ contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'done', batch, cards: [] }) + '\n' })
    }
    const cardPreview = p.match(/\/review\/cards\/(c\w+)\/preview$/)
    // c1 changes the tag of an item that is not on the drawing (no entity in this fixture): its Before / Proposed must still show in the card.
    if (cardPreview) return route.fulfill({ json: cardPreview[1] === 'c1'
      ? { before: { entities: [{ id: 'e1', tag: 'TK-00' }], nodes: [], interlocks: [] }, after: { entities: [{ id: 'e1', tag: 'TK-01' }], nodes: [], interlocks: [] } }
      : { before: { entities: [], nodes: [], interlocks: [] }, after: { entities: [], nodes: [], interlocks: [] } } })
    const decide = p.match(/\/review\/cards\/(c\w+)\/(accept|reject|undo)$/)
    if (decide && method === 'POST') {
      if (server.fail.decide) return route.fulfill({ status: 500, json: { detail: 'Fixture failure' } })
      const card = review.cards.find((c) => c.id === decide[1])!
      card.status = { accept: 'accepted', reject: 'rejected', undo: 'pending' }[decide[2]]!
      server.decisions.push(`${card.id} ${decide[2]}`)
      return route.fulfill({ json: { cards: [card], effectiveNodes: nodeDocument, stale: [] } })
    }
    if (p.endsWith('/review/preview')) return route.fulfill({ json: { findings: [{ severity: 'warning', text: 'Both change the tag of the same vessel.' }] } })
    if (p === '/agent/auth/me') return route.fulfill({ json: { user: userOf(extra.role ?? 'admin') } })
    // `recent`: the job is in the Recent list and opens from it, for roles that cannot upload or run the harness.
    if (p === '/agent/jobs') return route.fulfill({ json: extra.recent ? [{ jobId: JOB, fileName: 'feed.pdf', updatedAt: null, pages: 1, nodes: 1, consolidated: false, deviations: 2, nodesWithWorksheet: 1, has3dView: false, source: 'harness' }] : [] })
    if (extra.recent && p === `/agent/jobs/${JOB}/source.pdf`) return route.fulfill({ contentType: 'application/pdf', body: fs.readFileSync(PDF) })
    if (extra.recent && p === `/agent/jobs/${JOB}/nodes`) return route.fulfill({ json: { jobId: JOB, fileName: 'feed.pdf', consolidated: false, document: nodeDocument, validation: [] } })
    if (p.endsWith('/comments') && method === 'GET') return route.fulfill({ json: { threads: [] } })
    if (p === '/agent/harness/run') return route.fulfill({ contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'result', jobId: JOB, message: 'Harness complete' }) + '\n' })
    if (p.endsWith('/review')) return route.fulfill({ json: review })
    if (p.endsWith('/entities')) return route.fulfill({ json: [] })
    if (p.endsWith('/review/estimate')) return route.fulfill({ json: { tokens: 0, usd: 0, items: [] } })
    if (p.endsWith('/summary')) {
      const rows = url.searchParams.get('needsReview') ? server.devs.filter((d) => d.needsReview) : server.devs
      return route.fulfill({ json: rows.length ? { N1: rows.length } : {} })
    }
    if (p.endsWith('/worksheet/unassigned')) return route.fulfill({ json: server.unassigned })
    if (p.endsWith('/attach-legacy')) { // the legacy rows now belong to the node
      server.devs.push(...server.unassigned.map((d) => Object.assign(d, { nodeUuid: NODE.nodeUuid })))
      server.unassigned = []
      return route.fulfill({ json: server.devs })
    }
    if (p.endsWith('/package') && extra.missing) return route.fulfill({ json: { studyId: JOB, documentTypes: [], documents: [], checklist: { items: [], provided: 7 - extra.missing.length, partial: 0, missing: extra.missing, total: 7, ready: false } } })
    if (p.endsWith('/worksheet')) return route.fulfill({ json: server.devs })
    if (p.endsWith('/needs-review/clear')) { // worksheets.py clear_needs_review: seenAt is required, nodeUuid must be the node's
      const body = request.postDataJSON() ?? {}
      server.clears.push(body)
      if (typeof body.seenAt !== 'string') return route.fulfill({ status: 422, json: { detail: [{ msg: 'Field required' }] } })
      if (body.nodeUuid !== NODE.nodeUuid) return route.fulfill({ status: 409, json: { detail: 'The node changed while this worksheet was open.' } })
      server.devs.filter((d) => d.needsReview && (!d.needsReviewAt || d.needsReviewAt <= body.seenAt)).forEach((d) => Object.assign(d, { needsReview: null, needsReviewAt: null }))
      return route.fulfill({ json: server.devs })
    }
    const patch = p.match(/\/hazop\/deviations\/(d\d+)$/)
    if (patch && method === 'PATCH') {
      const d = server.devs.find((x) => x.id === patch[1])!
      Object.assign(d, request.postDataJSON(), { edited: 1, origin: d.origin ?? 'person', needsReview: null, needsReviewAt: null })
      return route.fulfill({ json: d })
    }
    const remove = p.match(/\/hazop\/(deviations|causes|consequences|safeguards|recommendations)\/(\w+)$/)
    if (remove && method === 'DELETE') {
      server.deleted.push(`${remove[1]}/${remove[2]}`)
      if (remove[1] === 'deviations') server.devs = server.devs.filter((d) => d.id !== remove[2])
      return route.fulfill({ status: 204 })
    }
    const dismiss = p.match(/\/hazop\/notes\/(n\d+)$/)
    if (dismiss && method === 'DELETE') {
      const d = server.devs.find((x) => [x, ...x.causes].some((r) => r.notes.some((n) => (n as { id: string }).id === dismiss[1])))!
      for (const r of [d, ...d.causes]) r.notes = r.notes.filter((n) => (n as { id: string }).id !== dismiss[1])
      Object.assign(d, { edited: 1, needsReview: null, needsReviewAt: null }) // dismissing counts as an edit of the row
      return route.fulfill({ json: d })
    }
    if (p.endsWith('/generate')) {
      if (server.generate === 'busy') return route.fulfill({ status: 423, json: { detail: 'This node is already generating' } })
      server.proposals = [{
        id: 'p1', nodeId: 'N1', nodeUuid: 'u1', status: 'pending', deletedNearby: ['Valve fails closed'],
        change: { type: 'add_deviation', target: null, value: { parameter: 'Pressure', guideword: 'HIGH', deviation: 'High pressure in the tank', causes: [{ text: 'Blocked vent', consequences: [{ text: 'Tank overpressure' }] }] } },
      }]
      return route.fulfill({ json: { deviations: server.devs, added: 0, skipped: 0, causesAdded: 0, rowsExtended: 0, warnings: [], notes: '', proposedRows: 1, proposedCauses: 0, suppressed: 0, notesAttached: 0 } })
    }
    if (p.endsWith('/proposals')) return route.fulfill({ json: server.proposals })
    const decision = p.match(/\/proposals\/(p\d+)\/(accept|reject|undo)$/)
    if (decision) {
      const proposal = server.proposals.find((x) => x.id === decision[1])!
      const [needs, becomes] = { accept: ['pending', 'accepted'], reject: ['pending', 'rejected'], undo: ['accepted', 'undone'] }[decision[2]]! // worksheets.py _DECISIONS
      if (proposal.status !== becomes) {
        if (proposal.status !== needs) return route.fulfill({ status: 409, json: { detail: `This proposal is ${proposal.status}, so it cannot be ${becomes}.` } })
        proposal.status = becomes
      }
      if (decision[2] === 'accept') server.devs.push(dev('d9', { parameter: 'Pressure', guideword: 'HIGH', deviation: 'High pressure in the tank' }))
      return route.fulfill({ json: { proposal, deviation: null } })
    }
    return route.fulfill({ status: 404, json: { detail: 'fixture' } })
  }
  return { server, handler }
}

export type Stub = ReturnType<typeof stubServer>['server']

export const PDF = path.resolve(import.meta.dirname, '../../agent/tests/fixtures/pid-sample.pdf')

export async function emulateTheme(page: Page, theme: 'light' | 'dark') {
  await page.emulateMedia({ colorScheme: theme })
  await page.locator('html').evaluate((html, value) => { html.dataset.theme = value }, theme)
}

/** Starts a signed-in session on the upload screen of bots' shell (every /agent call is still answered). */
export async function startScreen(page: Page, role: Role = 'admin') {
  await seedSession(page, role)
  await page.route('**/agent/**', stubServer([], 4, { role }).handler)
  await page.goto('/viewer', { waitUntil: 'domcontentloaded', timeout: 120000 })
}

/** Opens the PDF through the upload screen and waits until page 1 is painted (a loading overlay covers the toolbar until then). */
export async function openFile(page: Page, name?: string) {
  await page.locator('input[type=file]').first().setInputFiles(name ? { name, mimeType: 'application/pdf', buffer: fs.readFileSync(PDF) } : PDF)
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 60000 })
}

/** Starts the harness run from the dock's Run options menu (admins only). */
export async function runHarness(page: Page) {
  await page.getByRole('button', { name: 'Run options' }).click()
  await page.getByRole('menuitem', { name: /Harness run \(paid\)/ }).click()
}

/** Opens the viewer on a harness job whose only node is "Feed line": drawing open, harness run done, review loaded, nodes painted. */
export async function openJob(page: Page, opts: { devs?: Dev[]; questions?: number; fileName?: string; node?: typeof NODE; moveCard?: boolean; otherNode?: boolean; unassigned?: Dev[]; missing?: string[]; role?: Role } = {}): Promise<Stub> {
  const role = opts.role ?? 'admin'
  const stub = stubServer(opts.devs ?? [dev('d1'), dev('d2')], opts.questions ?? 4, { ...opts, recent: role !== 'admin' })
  await seedSession(page, role)
  await page.route('**/agent/**', stub.handler)
  await page.goto('/viewer', { waitUntil: 'domcontentloaded', timeout: 120000 })
  if (role === 'admin') await openFile(page, opts.fileName)
  const reviewLoaded = page.waitForResponse((r) => r.url().endsWith(`/agent/jobs/${JOB}/review`))
  // Only an admin can upload or start a run: the others open the job from Recent.
  if (role === 'admin') await runHarness(page)
  else await page.getByRole('button', { name: /feed\.pdf/ }).click()
  await reviewLoaded
  // The sidebar opens on Questions when the review has items, else on Chat; the node cards sit in the Chat tab.
  await expect(page.getByRole('tab', { name: (opts.questions ?? 4) > 0 ? /^Questions/ : /^Chat$/ })).toHaveAttribute('aria-selected', 'true')
  // The node boxes are painted a moment after the sidebar loads.
  await page.waitForFunction(() => (window as unknown as { Konva?: { stages: { find: (s: string) => unknown[] }[] } }).Konva?.stages.some((st) => st.find('.InkLayer_Annotator_shape_group').length > 0))
  return stub.server
}
