import type { Page, Route } from '@playwright/test'

export type Role = 'admin' | 'member' | 'viewer'

/** A comment thread as the agent sends it (agent/src/hazop_agent/comments.py). */
export interface MockThread {
  id: string
  kind: string
  status: 'open' | 'resolved'
  createdBy: { id: string | null; name: string }
  createdAt: string
  anchors: { id: string; kind: string; itemId: string; field: string | null; quote: string | null; quoteStart: number | null; quoteEnd: number | null }[]
  comments: { id: string; author: { id: string | null; name: string; role: string | null }; body: string; createdAt: string; editedAt: string | null }[]
}

/** A thread by another author on the cause "Valve closed" (c1), for specs that start with a pin on screen. */
export const seededThread = (): MockThread => ({
  id: 't-seed', kind: 'comment', status: 'open', createdBy: { id: 'u-other', name: 'Apoorav Malik' }, createdAt: new Date().toISOString(),
  anchors: [{ id: 'a-seed', kind: 'causes', itemId: 'c1', field: 'text', quote: 'Valve closed', quoteStart: null, quoteEnd: null }],
  comments: [{ id: 'c-seed', author: { id: 'u-other', name: 'Apoorav Malik', role: 'member' }, body: 'hello', createdAt: new Date().toISOString(), editedAt: null }],
})

const JOB = 'plant-1'
const NODES = { pages: [{ pageIndex: 0, nodes: [{ id: 'n1', label: 'Feed line', description: 'Crude feed', categories: ['line'], entityIds: ['e1'], bbox: { x: 0.1, y: 0.1, width: 0.3, height: 0.2 }, routes: [] }] }] }
const DEVIATION = {
  id: 'd1', studyId: JOB, nodeId: 'n1', nodeLabel: 'Feed line', parameter: 'Flow', guideword: 'NO', deviation: 'No flow', position: 0,
  causes: [{ id: 'c1', text: 'Valve closed', consequences: [{ id: 'q1', text: 'Pump runs dry', severity: 3, likelihood: 2, safeguards: [{ id: 's1', text: 'Low-flow trip' }], recommendations: [{ id: 'r1', text: 'Check SIL', owner: 'Ravi', status: 'open' }] }] }],
}

/** A deviation on a node that is not on the drawing: its recommendation can still be suggested when typing a new one. */
const OTHER_DEVIATION = {
  id: 'd2', studyId: JOB, nodeId: 'n2', nodeLabel: 'Other', parameter: 'Level', guideword: 'MORE', deviation: 'High level', position: 0,
  causes: [{ id: 'c2', text: 'Transmitter fails', consequences: [{ id: 'q2', text: 'Overflow', severity: 3, likelihood: 2, safeguards: [], recommendations: [{ id: 'r2', text: 'Install high level trip', owner: 'Meera', status: 'in progress' }] }] }],
}

/** A one-page PDF, enough for pdf.js to open. */
export const PDF = '%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R/Size 4>>\n%%EOF'

/** A 1x1 PNG: the crop a harness zoom event points at. */
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==', 'base64')

/** Who made a harness event (what harness_runner.py adds): the main agent by default; a sub-agent names its key and the start step that owns it. */
export type MockOrigin = { agentKey?: string; parentId?: string | null; agentName?: string | null }
/** A harness step event; `order` is also its `seq`. */
export const mockStep = (id: string, order: number, heading: string, text = 'text', extra: MockOrigin & { regionName?: string } = {}) =>
  ({ type: 'step', id, order, seq: order, heading, text, source: 'reasoning', agent: 'main', notable: false, elapsedS: 5, agentKey: 'main', parentId: null, ...extra })
/** A harness zoom event with its crop as [x, y, w, h] page fractions. */
export const mockZoom = (id: string, order: number, extra: MockOrigin & { region?: string | null; bbox?: number[] } = {}) => {
  const { region = 'inlet', bbox = [0.4, 0.4, 0.2, 0.2], ...origin } = extra
  return { type: 'zoom', id, order, seq: order, label: id, region, page: 0, bbox, box: [bbox[0], bbox[1], bbox[0] + bbox[2], bbox[1] + bbox[3]], dpi: 190, image: null, agent: 'main', elapsedS: 6, agentKey: 'main', parentId: null, ...origin }
}
/** The same event as an older trace has it: without the sub-agent fields. */
export const legacy = <T extends object>(event: T) => {
  const { seq: _seq, agentKey: _key, parentId: _parent, agentName: _name, regionName: _region, ...rest } = event as T & Record<string, unknown>
  return rest
}

/** The harness job of `mockAgent(..., { harness: true })`: the review loop and the Recent chip. */
const HJOB = 'plant-0123456789ab-h1'
const HNODES = { pages: [{ pageIndex: 0, nodes: [{ id: 'h1', nodeUuid: 'hu1', label: 'Harness node', description: 'From a harness run', categories: [], entityIds: [], bbox: { x: 0.1, y: 0.1, width: 0.3, height: 0.2 }, routes: [] }] }] }
const hQuestion = { id: 'q1', source: 'fixture', kind: 'identity', question: 'What is the tag of the vessel?', whyItMatters: 'The worksheet names it.', assumedMeanwhile: 'Unnamed.', entityIds: [], nodeIds: ['h1'], interlockRefs: [], located: false, purpose: 'needed', effect: '', scope: null }
const hItem = { id: 'i1', kind: 'question', questionId: 'q1', text: hQuestion.question, answer: '', dontKnow: false, entityIds: [], nodeIds: ['h1'], area: null, tries: 0, status: 'draft', updatedBy: null, updatedAt: null }
const hCard = { id: 'c1', batchId: 'b1', itemId: 'i1', status: 'pending', findings: [], warnings: [], pipelineIds: [], decidedBy: null, decidedAt: null,
  change: { id: 'c1', type: 'set_tag', itemId: 'i1', reason: 'The answer names it', target: { entityId: 'e1' }, value: { tag: 'TK-01' } } }
const noRows = { entities: [], nodes: [], interlocks: [] }

/** A pipeline run the mock is following: running until `done`, then a saved drawing. */
export interface MockRun { runId: string; jobId: string; fileName: string; state: 'queued' | 'running'; ahead: number; done: boolean; failed?: boolean; lines?: string[] }

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

/**
 * Answers every /agent call from memory. `calls` records "METHOD /path" so a spec can check
 * that a role never sent a request its role can't make.
 */
export async function mockAgent(page: Page, role: Role, threads: MockThread[] = [], { harness = false, cardStatus = 'pending', itemStatus = 'draft', harnessEvents }: { harness?: boolean; cardStatus?: string; itemStatus?: string; /** What POST /harness/run streams, instead of started + result; with no result or error the run stays 'running' for the poll. */ harnessEvents?: object[] } = {}) {
  // What /agent/auth/me answers with: a spec changes `current.role` to play an admin changing someone's role.
  const current = { role }
  const userOf = (r: Role) => ({ id: `u-${r}`, email: `${r}@example.com`, name: `Test ${r}`, role: r })
  const user = userOf(role)
  const calls: string[] = []
  const chatMessages: string[] = []
  const chatDisplays: (string | undefined)[] = []
  const runs: MockRun[] = []
  let seq = 0
  const review = { questions: [hQuestion], items: [{ ...hItem, status: itemStatus }], batches: [] as unknown[], cards: [{ ...hCard, status: cardStatus }], log: [], effectiveNodes: HNODES, nodeIds: {}, openCount: 1, answeredCount: 0, recordedCount: 0 }
  const invitations: { id: string; email: string; role: string; expiresAt: string; createdAt: string }[] = []
  // The run's end, read from the scripted events (none of result, error, cancelled: still running) unless Stop was clicked.
  const stopped = { on: false }
  const runStatus = (): 'running' | 'done' | 'failed' | 'cancelled' => { // the server's words (harness_runner.py)
    const types = (harnessEvents ?? []).map((e) => (e as { type: string }).type)
    return types.includes('result') ? 'done' : types.includes('error') ? 'failed' : types.includes('cancelled') || stopped.on ? 'cancelled' : harnessEvents ? 'running' : 'done'
  }
  await page.route('**/agent/**', (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    calls.push(`${request.method()} ${path}`)
    if (path === '/agent/auth/login') {
      const { password } = request.postDataJSON()
      return password === 'correct-password' ? json(route, { token: `token-${role}`, user: userOf(current.role) }) : json(route, { detail: 'wrong email or password' }, 401)
    }
    const comment = path.match(/^\/agent\/hazop\/comments\/([^/]+)$/)
    const thread = path.match(/^\/agent\/hazop\/comment-threads\/([^/]+)(\/replies|\/anchors)?$/)
    if (path.startsWith('/agent/hazop/studies/') && path.endsWith('/comments')) {
      if (request.method() === 'GET') return json(route, { threads })
      const { anchors, body } = request.postDataJSON()
      const t: MockThread = { id: `t${++seq}`, kind: 'comment', status: 'open', createdBy: { id: user.id, name: user.name }, createdAt: new Date().toISOString(), anchors: anchors.map((a: object) => ({ id: `a${++seq}`, field: null, quote: null, quoteStart: null, quoteEnd: null, ...a })), comments: [{ id: `c${++seq}`, author: { ...user, role }, body, createdAt: new Date().toISOString(), editedAt: null }] }
      threads.push(t)
      return json(route, t, 201)
    }
    if (thread || comment) {
      const t = threads.find((x) => (thread ? x.id === thread[1] : x.comments.some((c) => c.id === comment![1])))
      if (!t) return json(route, { detail: 'not found' }, 404)
      const body = request.postDataJSON() ?? {}
      if (request.method() === 'DELETE' && (thread || t.comments[0].id === comment![1])) {
        threads.splice(threads.indexOf(t), 1)
        return route.fulfill({ status: 204 })
      }
      if (thread?.[2] === '/replies') t.comments.push({ id: `c${++seq}`, author: { ...user, role }, body: body.body, createdAt: new Date().toISOString(), editedAt: null })
      else if (thread?.[2] === '/anchors') t.anchors = body.anchors.map((a: object) => ({ id: `a${++seq}`, field: null, quote: null, quoteStart: null, quoteEnd: null, ...a }))
      else if (thread) t.status = body.status
      else if (request.method() === 'DELETE') t.comments = t.comments.filter((c) => c.id !== comment![1])
      else t.comments = t.comments.map((c) => (c.id === comment![1] ? { ...c, body: body.body, editedAt: new Date().toISOString() } : c))
      return json(route, t)
    }
    if (path === '/agent/chat' && request.method() === 'POST') {
      const sent = request.postDataJSON()
      chatMessages.push(sent.message)
      chatDisplays.push(sent.display)
      return route.fulfill({ status: 200, contentType: 'application/x-ndjson', body: '{"type":"message","text":"Noted."}\n' })
    }
    if (path === '/agent/jobs/match' && request.method() === 'POST') return json(route, { exact: null, content: null, sameName: [] })
    if (path === '/agent/harness/run' && request.method() === 'POST') {
      const body = harnessEvents ?? [{ type: 'started', runId: 'run-1' }, { type: 'result', jobId: HJOB, message: 'Harness complete' }]
      return route.fulfill({ status: 200, contentType: 'application/x-ndjson', body: body.map((e) => JSON.stringify(e)).join('\n') + '\n' })
    }
    if (/^\/agent\/harness\/runs\/[^/]+\/files\/[\w.-]+\.png$/.test(path)) return route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
    if (/^\/agent\/harness\/runs\/[^/]+\/trace$/.test(path)) {
      const events = (harnessEvents ?? []) as { type: string; answer?: string; elapsedS?: number; costUsd?: number }[]
      const progress = events.filter((e) => e.type === 'progress').pop()
      return json(route, { events: events.filter((e) => ['step', 'zoom'].includes(e.type)), status: runStatus(), answer: events.find((e) => e.type === 'result')?.answer ?? '', elapsedS: progress?.elapsedS ?? 0, costUsd: progress?.costUsd ?? 0 })
    }
    if (/^\/agent\/harness\/runs\/[^/]+\/cancel$/.test(path) && request.method() === 'POST') {
      stopped.on = true
      return json(route, { status: 'cancelled' })
    }
    if (path.startsWith('/agent/harness/runs/')) return json(route, { runId: 'run-1', status: runStatus(), startedAt: '2026-01-01T00:00:00Z', elapsedS: 1, costUsd: 0, message: { cancelled: 'cancelled', failed: 'the harness exited with code 1' }[runStatus() as string] ?? 'Harness complete', jobId: HJOB })
    if (harness && path.startsWith(`/agent/jobs/${HJOB}/`)) {
      const rest = path.slice(`/agent/jobs/${HJOB}`.length)
      const card = rest.match(/^\/review\/cards\/c1\/(accept|reject|undo|preview)$/)
      if (rest === '/source.pdf') return route.fulfill({ status: 200, contentType: 'application/pdf', body: PDF })
      if (rest === '/nodes') return json(route, { jobId: HJOB, fileName: 'harness.pdf', consolidated: false, document: HNODES, validation: [] })
      if (rest === '/review') return json(route, review)
      if (rest === '/entities') return json(route, [])
      if (rest === '/review/estimate') return json(route, { tokens: 0, usd: 0, items: [] })
      if (rest === '/review/items/i1' && request.method() === 'PUT') {
        const { answer, dontKnow } = request.postDataJSON()
        return json(route, Object.assign(review.items[0], { answer, dontKnow: !!dontKnow }))
      }
      if (rest === '/review/send') {
        const batch = { id: 'b2', itemIds: ['i1'], status: 'done', startedAt: '', endedAt: null, model: null, usage: null, costUsd: null, error: null, cardIds: [], dropped: [] }
        return route.fulfill({ status: 200, contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'done', batch, cards: [] }) + '\n' })
      }
      if (card?.[1] === 'preview') return json(route, { before: noRows, after: noRows })
      if (card) {
        review.cards[0].status = { accept: 'accepted', reject: 'rejected', undo: 'pending' }[card[1] as 'accept' | 'reject' | 'undo']
        return json(route, { cards: review.cards, effectiveNodes: HNODES, stale: [] })
      }
    }
    if (path === '/agent/auth/logout') return route.fulfill({ status: 204 })
    if (path === '/agent/runs') return json(route, runs.filter((r) => !r.done && !r.failed).map((r) => ({ ...r, maxNodes: null, queuedAt: new Date().toISOString(), startedAt: r.state === 'running' ? new Date().toISOString() : null })))
    const runEvents = path.match(/^\/agent\/runs\/([^/]+)\/events$/)
    if (runEvents) {
      const run = runs.find((r) => r.runId === runEvents[1])
      if (!run) return json(route, { detail: 'no such run' }, 404)
      // A held-open stream can't be mocked: this one ends, and the viewer follows the run again until it has a result.
      const events: object[] = [{ type: 'queued', runId: run.runId, jobId: run.jobId, ahead: run.ahead }]
      if (run.state === 'running') events.push({ type: 'started', runId: run.runId }, { type: 'run', jobId: run.jobId, cached: false }, ...(run.lines ?? ['[step1] reading page 1']).map((message) => ({ type: 'progress', message })))
      if (run.failed) events.push({ type: 'error', message: 'The pipeline stopped.' })
      if (run.done) events.push({ type: 'result', jobId: run.jobId, fileName: run.fileName, consolidated: false, document: NODES, issues: [], validation: [] })
      return route.fulfill({ status: 200, contentType: 'application/x-ndjson', body: events.map((e) => JSON.stringify(e) + '\n').join('') })
    }
    if (path === '/agent/auth/me') return json(route, { user: userOf(current.role) })
    if (path.startsWith('/agent/plant-scene/')) return json(route, { jobId: JOB, forms: null, formsStale: false, pages: [] })
    if (path === '/agent/jobs') {
      const plant = { jobId: JOB, fileName: 'plant.pdf', updatedAt: null, pages: 1, nodes: 1, consolidated: false, deviations: 1, nodesWithWorksheet: 1, has3dView: true, source: null }
      const finished = runs.filter((r) => r.done).map((r) => ({ ...plant, jobId: r.jobId, fileName: r.fileName, deviations: 0, nodesWithWorksheet: 0, has3dView: false }))
      return json(route, harness ? [plant, { ...plant, jobId: HJOB, fileName: 'harness.pdf', deviations: 0, nodesWithWorksheet: 0, has3dView: false, source: 'harness' }, ...finished] : [plant, ...finished])
    }
    if (path === `/agent/jobs/${JOB}/source.pdf`) return route.fulfill({ status: 200, contentType: 'application/pdf', body: PDF })
    if (path === `/agent/jobs/${JOB}/nodes`) return json(route, { jobId: JOB, fileName: 'plant.pdf', consolidated: false, document: NODES, validation: [] })
    if (path === '/agent/hazop/consequences/q1/recommendations' && request.method() === 'POST') {
      const { text, owner } = request.postDataJSON()
      const q = DEVIATION.causes[0].consequences[0]
      return json(route, { ...DEVIATION, causes: [{ ...DEVIATION.causes[0], consequences: [{ ...q, recommendations: [...q.recommendations, { id: 'r-new', text, owner, status: 'open' }] }] }] }, 201)
    }
    if (path.endsWith('/worksheet/unassigned') || path.endsWith('/proposals')) return json(route, [])
    if (path.endsWith('/worksheet')) {
      const nodeId = new URL(request.url()).searchParams.get('nodeId')
      return json(route, [DEVIATION, OTHER_DEVIATION].filter((d) => !nodeId || d.nodeId === nodeId))
    }
    if (path.endsWith('/summary')) return json(route, new URL(request.url()).searchParams.has('needsReview') ? {} : { n1: 1 })
    if (path.endsWith('/package')) return json(route, { studyId: JOB, documentTypes: [{ id: 'pfd', name: 'PFD', why: 'Process flow' }], documents: [{ id: 'doc1', studyId: JOB, docType: 'pfd', fileName: 'pfd.pdf', contentType: 'application/pdf', size: 10, note: '', uploadedAt: '2026-01-01T00:00:00Z' }], checklist: { items: [{ id: 'pfd', name: 'PFD', why: 'Process flow', status: 'provided', fromDrawing: null, documentIds: ['doc1'] }], provided: 1, partial: 0, missing: [], total: 1, ready: true } })
    if (path === '/agent/bots') return json(route, { bots: [{ id: 'b1', name: 'Fire Safety', title: 'Fire', kind: 'built-in', enabled: true, hasAuthorization: false }], drawingTools: [], contributions: [] })
    if (path === '/agent/mcp-servers') return json(route, [])
    if (path.startsWith('/agent/chat/')) return json(route, { messages: [] })
    if (path === `/agent/plant3d/${JOB}`) return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>3D page</p>' })
    if (path === '/agent/users') return json(route, [{ ...user, createdAt: '2026-01-01T00:00:00Z' }, { id: 'u2', email: 'other@example.com', name: 'Other Person', role: 'viewer', createdAt: '2026-01-02T00:00:00Z' }])
    if (path === '/agent/invitations' && request.method() === 'POST') {
      const { email, role: invited } = request.postDataJSON()
      const created = { id: `i${++seq}`, email, role: invited, expiresAt: '2030-01-01T00:00:00Z', createdAt: '2026-01-01T00:00:00Z' }
      invitations.push(created)
      return json(route, { ...created, token: 'tok-123' }, 201)
    }
    if (path.startsWith('/agent/invitations/') && request.method() === 'DELETE') {
      invitations.splice(0, invitations.length, ...invitations.filter((i) => !path.endsWith(`/${i.id}`)))
      return route.fulfill({ status: 204 })
    }
    if (path === '/agent/invitations') return json(route, invitations)
    if (path === '/agent/invitations/check') return request.postDataJSON().token === 'good' ? json(route, { email: 'new@example.com', role: 'member' }) : json(route, { detail: 'invalid' }, 404)
    if (path === '/agent/auth/signup') return json(route, { id: 'u3' }, 201)
    return json(route, { detail: 'not mocked' }, 404)
  })
  return { user, calls, current, threads, chatMessages, chatDisplays, runs }
}

/** Starts a page already signed in as `role`, as the login page leaves it (src/lib/agentClient.ts keys). */
export async function seedSession(page: Page, role: Role) {
  const user = { id: `u-${role}`, email: `${role}@example.com`, name: `Test ${role}`, role }
  await page.addInitScript(([token, stored]) => {
    localStorage.setItem('inklayer.session', token)
    localStorage.setItem('inklayer.user', stored)
  }, [`token-${role}`, JSON.stringify(user)])
}

/** Signs in through the login page, then opens the viewer's saved drawing. */
export async function signInAndOpenDrawing(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Email').fill('someone@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()
  await page.getByText('plant.pdf').click()
  await page.getByRole('button', { name: /Open HAZOP worksheet|HAZOP worksheet/ }).first().waitFor()
}

/**
 * Checks every Admin-only control the plan lists: disabled (with the tooltip) unless `isAdmin`.
 * Starts on the upload screen, then opens the saved drawing and goes through the toolbar, chat, worksheet, package and Bots.
 */
export async function checkAdminOnlyControls(page: Page, isAdmin: boolean) {
  const { expect } = await import('@playwright/test')
  const locked = async (locator: ReturnType<Page['locator']>) => {
    if (isAdmin) await expect(locator).toBeEnabled()
    else {
      await expect(locator).toBeDisabled()
      // The nearest data-tip is what the tooltip engine shows on hover (Bots puts it on a fieldset around its forms).
      expect(await locator.evaluate((el) => el.closest('[data-tip]')?.getAttribute('data-tip'))).toBe("Viewers/Members can't do this")
    }
  }

  await page.goto('/login')
  await page.getByLabel('Email').fill('someone@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()

  await locked(page.getByRole('button', { name: 'Choose PDF', exact: true }))
  await page.getByText('plant.pdf').click()
  await page.getByRole('button', { name: /HAZOP worksheet/ }).waitFor()

  for (const name of ['Run HAZOP pipeline']) await locked(page.getByRole('button', { name }))
  await locked(page.getByPlaceholder('Message the assistant…'))
  if (isAdmin) await page.getByPlaceholder('Message the assistant…').fill('hello') // Send stays off while the box is empty
  await locked(page.getByRole('button', { name: 'Send message' }))
  await locked(page.getByRole('button', { name: 'Accept' }))
  await locked(page.getByRole('button', { name: 'Reject' }))

  await page.getByRole('button', { name: 'Study package' }).click()
  await locked(page.getByRole('button', { name: 'Attach…' }))
  await locked(page.getByRole('button', { name: 'Remove pfd.pdf' }))
  await page.getByRole('button', { name: 'Close study package' }).click()

  await page.getByRole('button', { name: 'Bots', exact: true }).click()
  await locked(page.getByRole('button', { name: '+ New' }))
  await locked(page.getByRole('button', { name: 'Save changes' }))
  await page.getByRole('button', { name: 'Close Bots' }).click()

  await page.getByRole('button', { name: '3D', exact: true }).click()
  await page.getByRole('menuitem', { name: /3D view/ }).click()
  await locked(page.getByRole('button', { name: 'Regenerate' }))
  await page.getByRole('button', { name: 'Close 3D view' }).click()

  await page.getByRole('button', { name: '3D', exact: true }).click()
  await page.getByRole('menuitem', { name: /Nodes in 3D/ }).click()
  await locked(page.getByRole('button', { name: 'Re-size equipment' }))
  await page.getByRole('button', { name: 'Close', exact: true }).click()
}

/** A thread whose author has since been removed: the agent sends a null id and role. */
export const removedUserThread = (): MockThread => {
  const t = seededThread()
  t.id = 't-removed'
  t.createdBy = { id: null, name: 'Removed user' }
  t.comments[0].author = { id: null, name: 'Removed user', role: null }
  return t
}
