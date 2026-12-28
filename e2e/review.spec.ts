import { test, expect } from '@playwright/test'
import path from 'node:path'

// The sidebar (Task 7): tabs Questions / Changes / Chat, every panel mounted, only the open one visible.
type Page = import('@playwright/test').Page
const tab = (page: Page, name: string) => page.getByRole('tab', {name})
const questionsPanel = (page: Page) => page.getByRole('tabpanel', {name: /Questions/})
const changesPanel = (page: Page) => page.getByRole('tabpanel', {name: /Changes/})
const questionRow = (page: Page, id: string) => page.getByRole('region', {name: `Question ${id}`})
const changeCard = (page: Page, headline: string | RegExp) => changesPanel(page).getByRole('article', {name: headline})
const showCard = (page: Page, headline: string | RegExp) => changeCard(page, headline).getByRole('button', {name: /(Show on|Hide from) drawing/}) // the card's own toggle
// Saving an answer is explicit: Save answer in the question's row.
const saveAnswer = (page: Page, id: string) => questionRow(page, id).getByRole('button', {name: 'Save answer'}).click()

test('answer, send, preview and accept a change', async ({ page }) => {
  const question = {id: 'D1', source: 'derived', kind: 'identity', question: 'Which tag?', whyItMatters: 'Identify equipment', assumedMeanwhile: '', entityIds: ['p0-h1'], nodeIds: [], interlockRefs: [], located: true, purpose: 'needed', effect: 'Sets which tag the node uses'}
  const clarifyQuestion = {...question, id: 'D2', question: 'Which rating?', purpose: 'clarify', effect: 'Sharpens the rating', entityIds: []}
  const item = {id: 'D1', kind: 'question', questionId: 'D1', text: 'Which tag?', answer: '', entityIds: ['p0-h1'], nodeIds: [], area: null, tries: 0, status: 'draft', updatedBy: null, updatedAt: null}
  const clarifyItem = {...item, id: 'D2', questionId: 'D2', text: 'Which rating?', entityIds: []}
  const card = {id: 'b1-1', batchId: 'b1', itemId: 'D1', status: 'pending', change: {id: 'b1-1', itemId: 'D1', type: 'set_tag', reason: 'Correction', target: {entity: 'e1'}, value: {tag: 'NEW'}}, findings: [], warnings: [], pipelineIds: ['p0-h1'], decidedBy: null, decidedAt: null}
  const state = {questions: [question, clarifyQuestion], items: [item, clarifyItem], batches: [], cards: [] as typeof card[], log: [], effectiveNodes: {pages: []}, nodeIds: {}, openCount: 2, answeredCount: 0, recordedCount: 2}
  await page.route('**/agent/**', async route => {
    const u = new URL(route.request().url()); const method = route.request().method()
    if (u.pathname === '/agent/harness/run') return route.fulfill({contentType: 'application/x-ndjson', body: JSON.stringify({type:'result', jobId:'fixture-job', message:'Harness complete'}) + '\n'})
    if (u.pathname.endsWith('/review/items/D1') && method === 'PUT') { item.answer = route.request().postDataJSON().answer; state.answeredCount = 1; return route.fulfill({json:item}) }
    if (u.pathname.endsWith('/review/estimate')) return route.fulfill({json:{tokens:100,usd:.01,items:['D1']}})
    if (u.pathname.endsWith('/review/send')) { item.status = 'sent'; item.tries++; state.cards = [card]; return route.fulfill({contentType:'application/x-ndjson',body:JSON.stringify({type:'done',batch:{},cards:[card]})+'\n'}) }
    if (u.pathname.endsWith('/preview')) return route.fulfill({json:{before:{tag:'OLD'},after:{tag:'NEW'}}})
    if (u.pathname.endsWith('/accept')) { card.status = 'accepted'; item.status = 'resolved'; state.openCount = 0; return route.fulfill({json:{cards:[card],effectiveNodes:state.effectiveNodes,stale:[]}}) }
    if (u.pathname.endsWith('/review')) return route.fulfill({json:state})
    if (u.pathname.endsWith('/entities')) return route.fulfill({json:[{id:'p0-h1',agentId:'e1',tag:'OLD',category:'equipment',type:'tank',bbox:{x:.1,y:.1,width:.1,height:.1},routes:[]}]})
    return route.fulfill({status:404, json:{detail:'fixture'}})
  })
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 120000 }) // a cold Vite start can take over 30 s
  await page.locator('input[type=file]').first().setInputFiles(path.resolve('agent/tests/fixtures/pid-sample.pdf'))
  await page.getByRole('button', { name: 'Run settings' }).click()
  await page.getByRole('radio', { name: /Harness/ }).check()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Run analysis', exact: true }).click()
  await expect(page.getByText('Which tag?')).toBeVisible()
  await expect(page.getByText('Needed for the study')).toBeVisible()
  await expect(page.getByText('Helps clarify (1)')).toBeVisible()
  await expect(page.getByText('Which rating?')).toBeHidden() // the clarify group starts closed
  await expect(page.getByText('2 documentation gaps recorded, not asked')).toBeVisible()
  await page.getByText('Which tag?').click()
  await expect(page.getByText('Sets which tag the node uses')).toBeVisible()
  await page.getByLabel('Answer to D1').fill('NEW')
  await expect(page.getByRole('button', {name:/Send answers/})).toBeDisabled() // typed but not saved
  await saveAnswer(page, 'D1')
  await expect(page.getByRole('button', {name:/Send answers/})).toBeEnabled({timeout:10000})
  await page.getByRole('button', {name:/Send answers/}).click()
  await tab(page, 'Chat').click()
  await expect(page.getByText('Done. 1 changes to review')).toBeVisible()
  await tab(page, 'Changes').click()
  await showCard(page, 'Set the tag to NEW').click()
  await expect(changeCard(page, 'Set the tag to NEW').getByRole('button', {name:'Accept', exact:true})).toBeEnabled() // the preview has loaded
  await changeCard(page, 'Set the tag to NEW').getByRole('button', {name:'Accept', exact:true}).click()
  await tab(page, 'Questions').click()
  await expect(page.getByText('No open questions', { exact: true })).toBeVisible()
})


// Opens the review of a mocked job whose state is `state`; every other agent route is a 404.
async function openMockedReview(page: import('@playwright/test').Page, state: object, entities: object[] = [], sentBatch?: object, preview?: object) {
  await page.route('**/agent/**', async route => {
    const u = new URL(route.request().url())
    if (u.pathname === '/agent/harness/run') return route.fulfill({contentType: 'application/x-ndjson', body: JSON.stringify({type:'result', jobId:'fixture-job', message:'Harness complete'}) + '\n'})
    if (u.pathname.endsWith('/review/estimate')) return route.fulfill({json:{tokens:100,usd:.01,items:['D1']}})
    if (u.pathname.endsWith('/review')) return route.fulfill({json:state})
    if (sentBatch && u.pathname.endsWith('/review/send')) return route.fulfill({contentType:'application/x-ndjson', body: JSON.stringify({type:'done', batch: sentBatch, cards: []}) + '\n'})
    if (u.pathname.endsWith('/entities')) return route.fulfill({json: entities})
    if (preview && u.pathname.endsWith('/preview')) return route.fulfill({json: preview})
    return route.fulfill({status:404, json:{detail:'fixture'}})
  })
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 120000 })
  await page.locator('input[type=file]').first().setInputFiles(path.resolve('agent/tests/fixtures/pid-sample.pdf'))
  await page.getByRole('button', { name: 'Run settings' }).click()
  await page.getByRole('radio', { name: /Harness/ }).check()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Run analysis', exact: true }).click()
}

const sentItem = {id: 'D1', kind: 'question', questionId: 'D1', text: 'Which tag?', answer: 'NEW', entityIds: [], nodeIds: [], area: null, tries: 1, status: 'sent', updatedBy: null, updatedAt: null}
const sentQuestion = {id: 'D1', source: 'derived', kind: 'identity', question: 'Which tag?', whyItMatters: '', assumedMeanwhile: '', entityIds: [], nodeIds: [], interlockRefs: [], located: false, purpose: 'needed', effect: ''}

test('review choices persist and only concrete answers are eligible to send', async ({ page }) => {
  test.setTimeout(120_000) // The test loads the full viewer twice.
  const questions = [
    {...sentQuestion, id: 'H4', kind: 'data', question: 'Can the vent pass the maximum credible flow?', choices: ['Capacity sufficient', 'Capacity insufficient']},
    {...sentQuestion, id: 'H2', kind: 'data', question: 'What is the high-level trip setpoint?', choices: ['Use the approved level schedule', 'No trip is installed']},
  ]
  const items = questions.map(q => ({...sentItem, id: q.id, questionId: q.id, text: q.question, answer: '', dontKnow: false, tries: 0, status: 'draft'}))
  const answered = () => items.filter(i => i.answer.trim() && !i.dontKnow)
  const state = {questions, items, batches: [], cards: [], log: [], effectiveNodes: {pages: []}, nodeIds: {}, openCount: 2, answeredCount: 0}
  await page.route('**/agent/**', async route => {
    const { pathname } = new URL(route.request().url())
    if (pathname === '/agent/harness/run') return route.fulfill({contentType: 'application/x-ndjson', body: JSON.stringify({type:'result', jobId:'fixture-job', message:'Harness complete'}) + '\n'})
    if (route.request().method() === 'PUT' && pathname.includes('/review/items/')) {
      const item = items.find(i => pathname.endsWith(`/review/items/${i.id}`))!
      const {answer, dontKnow} = route.request().postDataJSON()
      Object.assign(item, {answer, dontKnow})
      state.answeredCount = answered().length
      return route.fulfill({json: item})
    }
    if (pathname.endsWith('/review/estimate')) {
      const eligible = answered().map(i => i.id)
      return route.fulfill({json: {tokens: 100 * eligible.length, usd: .01 * eligible.length, items: eligible}})
    }
    if (pathname.endsWith('/review')) return route.fulfill({json: state})
    if (pathname.endsWith('/entities')) return route.fulfill({json: []})
    if (pathname.startsWith('/agent/chat/')) return route.fulfill({json: {messages: []}})
    if (pathname.endsWith('/summary')) return route.fulfill({json: {}})
    if (pathname.endsWith('/package')) return route.fulfill({json: {checklist: {provided: 0, total: 0, missing: []}}})
    return route.fulfill({status:404, json:{detail:'fixture'}})
  })
  const openPdf = () => page.locator('input[type=file]').first().setInputFiles(path.resolve('agent/tests/fixtures/pid-sample.pdf'))
  await page.goto('/', {waitUntil: 'domcontentloaded', timeout: 120000})
  await openPdf()
  await page.getByRole('button', { name: 'Run settings' }).click()
  await page.getByRole('radio', { name: /Harness/ }).check()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Run analysis', exact: true }).click()

  const vent = questionRow(page, 'H4')
  const sendButton = page.getByRole('button', {name:/Send answers/})
  await vent.locator('summary').click()
  await expect(vent.getByRole('radio')).toHaveCount(4)
  await vent.getByRole('radio', {name: 'Capacity sufficient', exact: true}).check()
  await expect(sendButton).toBeDisabled() // chosen, not saved
  await saveAnswer(page, 'H4')
  await expect(sendButton).toBeEnabled()
  await vent.getByRole('radio', {name: "I don't know"}).check()
  await saveAnswer(page, 'H4')
  await expect(sendButton).toBeDisabled()
  await expect(page.getByText('0 of 2 answered')).toBeVisible()
  await expect(vent.getByText('0 of 3 tries used')).toBeVisible()

  await page.reload({waitUntil: 'domcontentloaded'})
  await openPdf()
  await expect(vent.locator('summary')).toContainText("I don't know")
  await vent.locator('summary').click()
  await expect(vent.getByRole('radio', {name: "I don't know"})).toBeChecked()
  await expect(vent.getByLabel('Answer to H4')).toBeHidden()
  await expect(sendButton).toBeDisabled()

  const level = questionRow(page, 'H2')
  await level.locator('summary').click()
  await level.getByRole('radio', {name: 'Other', exact: true}).check()
  await level.getByLabel('Answer to H2').fill('Test level schedule revision T1')
  const estimate = page.waitForResponse(async r => r.url().endsWith('/review/estimate') && (await r.json()).items?.includes('H2'))
  await saveAnswer(page, 'H2')
  expect((await (await estimate).json()).items).toEqual(['H2'])
  await expect(sendButton).toBeEnabled()
  await expect(page.getByText('1 of 2 answered')).toBeVisible()
  await level.getByRole('button', {name:'Clear response'}).click()
  await expect(sendButton).toBeDisabled()
  await expect(page.getByText('0 of 2 answered')).toBeVisible()
})

test('a scoped saved answer requires confirmation before it becomes sendable', async ({ page }) => {
  const scope = {source: 'Test schedule T1', mode: 'HSD receipt', targetIds: ['node:p0-node-2']}
  const suggestion = {fromQuestionId: 'H1', version: 'version-1', answer: 'Test level 16.4 m', scope}
  const question = {...sentQuestion, id: 'H2', kind: 'data', question: 'What is the TK-02 trip level?',
    scope: {...scope, id: 'scope-1', need: 'level-setpoints', dataBlock: 'HSD', targets: [{id: scope.targetIds[0], label: 'TK-02'}]}}
  const item = {...sentItem, id: 'H2', questionId: 'H2', text: question.question, status: 'draft', tries: 0,
    answer: '', reuseSuggestion: suggestion as typeof suggestion | null, reusedFrom: null as typeof suggestion | null}
  const state = {questions: [question], items: [item], batches: [], cards: [], log: [], effectiveNodes: {pages: []}, nodeIds: {}, openCount: 1, answeredCount: 0}
  await openMockedReview(page, state)
  await page.route('**/review/items/H2/reuse', async route => {
    expect(route.request().postDataJSON()).toMatchObject({fromQuestionId: 'H1', version: 'version-1'})
    Object.assign(item, {answer: suggestion.answer, reusedFrom: suggestion, reuseSuggestion: null})
    state.answeredCount = 1
    await route.fulfill({json: item})
  })
  await page.getByText(question.question).click()
  await expect(page.getByLabel('Suggested saved answer')).toHaveValue(suggestion.answer)
  await expect(page.getByRole('button', {name: /Send answers/})).toBeDisabled()
  await page.getByRole('button', {name: 'Use saved answer'}).click()
  await expect(page.getByLabel('Answer to H2')).toHaveValue(suggestion.answer)
  await expect(page.getByText('Reused from H1', {exact: false})).toBeVisible()
  await expect(page.getByRole('button', {name: /Send answers/})).toBeEnabled()
})

const pendingCard = (n: number) => ({id: `b1-${n}`, batchId: 'b1', itemId: 'D1', status: 'pending', change: {id: `b1-${n}`, itemId: 'D1', type: 'set_tag', reason: `Reason ${n}`, target: {entity: 'e1'}, value: {tag: 'NEW'}}, findings: [], warnings: [], pipelineIds: [], decidedBy: null, decidedAt: null})
const reviewState = (batchStatus: string, cards: object[]) => ({questions: [sentQuestion], items: [sentItem], batches: [{id: 'b1', itemIds: ['D1'], status: batchStatus, startedAt: '', endedAt: null, model: null, usage: null, costUsd: null, error: null, cardIds: []}], cards, log: [], effectiveNodes: {pages: []}, nodeIds: {}, openCount: 1, answeredCount: 1, recordedCount: 0})

test('21 pending change cards keep their content height in the scrolling list', async ({ page }) => {
  await openMockedReview(page, reviewState('done', Array.from({length: 21}, (_, i) => pendingCard(i + 1))))
  await tab(page, 'Changes').click()
  const cards = changesPanel(page).getByRole('article')
  await expect(cards).toHaveCount(21)
  for (let i = 0; i < 21; i++) {
    const card = (await cards.nth(i).boundingBox())!
    const heading = (await cards.nth(i).locator('.ds-headline').boundingBox())!
    expect(card.height, `card ${i + 1} is squashed`).toBeGreaterThan(heading.height + 10)
  }
  await cards.last().getByRole('button', {name: 'Reject proposal'}).scrollIntoViewIfNeeded()
  await expect(cards.last().getByText('Reason 21')).toBeVisible()
})

for (const [batchStatus, label] of [['running', 'Sent, waiting for the pass'], ['done', 'Agent replied']] as const) {
  test(`a sent item in a ${batchStatus} batch says "${label}"`, async ({ page }) => {
    await openMockedReview(page, reviewState(batchStatus, [pendingCard(1)]))
    await questionsPanel(page).getByText('Which tag?').click()
    await expect(questionRow(page, 'D1').getByText(label, {exact: true})).toBeVisible()
  })
}

const entity = (n: number, agentId: string) => ({id: `p0-h${n}`, agentId, tag: `T${n}`, category: 'equipment', type: 'tank', bbox: {x: .1 * n, y: .2, width: .08, height: .08}, routes: []})
const entities = [entity(1, 'e1'), entity(2, 'e2')]
const cardOf = (id: string, type: string, value: object, extra: object = {}) => ({...pendingCard(1), id, change: {id, itemId: 'D1', type, reason: `Reason ${id}`, target: {entity: 'e1'}, value}, pipelineIds: ['p0-h1', 'p0-h2'], ...extra})
const overlayBoxes = (page: import('@playwright/test').Page) => page.locator('[data-focus-overlay] [data-focus-entity]')

test('one H2 card keeps independent node decisions together', async ({ page }) => {
  const proposals = ['N1', 'N2', 'N3'].map((node, i) => ({
    ...cardOf(`h2-${i}`, 'set_node_value', {field: 'levelSetpoints', value: []}), itemId: 'H2',
    change: {id: `h2-${i}`, itemId: 'H2', type: 'set_node_value', target: {node}, value: {field: 'levelSetpoints', value: []}},
  }))
  const state = reviewState('done', proposals)
  const rows = {entities: [], nodes: [{localId: 'N2', entityIds: ['e2']}], interlocks: []}
  await openMockedReview(page, state, entities, undefined, {before: rows, after: rows})
  await page.route('**/review/cards/*/accept', async route => {
    expect(new URL(route.request().url()).pathname).toMatch(/\/h2-1\/accept$/)
    proposals[1].status = 'accepted'
    await route.fulfill({json: {cards: [proposals[1]], effectiveNodes: state.effectiveNodes, stale: []}})
  })
  await tab(page, 'Changes').click()
  const group = changesPanel(page).getByRole('group', {name: 'Node changes for H2'})
  await expect(group.getByRole('article')).toHaveCount(3)
  await group.getByRole('article', {name: 'Changes for N2'}).getByRole('button', {name: 'Show on drawing'}).click()
  await group.getByRole('button', {name: 'Accept N2'}).click()
  await expect(group.getByRole('article', {name: 'Changes for N2'}).getByText('Accepted', {exact: true})).toBeVisible()
  await expect(group.getByRole('article', {name: 'Changes for N1'}).getByText('Pending', {exact: true})).toBeVisible()
  await expect(group.getByRole('article', {name: 'Changes for N3'}).getByText('Pending', {exact: true})).toBeVisible()
  await expect(group.getByText('2 of 3 pending')).toBeVisible()
})

test('a pending node move compares before and after memberships on the drawing', async ({ page }) => {
  const move = { ...cardOf('move', 'move_to_node', {node: 'N3'}),
    change: { id: 'move', itemId: 'D1', type: 'move_to_node', reason: 'Move the tank item',
      target: { entities: ['e1'] }, value: { node: 'N3' } } }
  const drawn = [...entities, entity(3, 'e3')]
  const rows = (source: string[], destination: string[]) => ({ entities: [], interlocks: [], nodes: [
    {localId: 'N2', entityIds: source}, {localId: 'N3', entityIds: destination},
  ] })
  await openMockedReview(page, reviewState('done', [move]), drawn,
    undefined, { before: rows(['e1', 'e2'], ['e3']), after: rows(['e2'], ['e1', 'e3']) })
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  const heading = showCard(page, 'Move items to node N3')
  await heading.click()
  const controls = page.getByRole('group', {name: 'Node overlay'})
  const moved = overlayBoxes(page).and(page.locator('[data-focus-entity="p0-h1"]'))
  await expect(controls.getByRole('button', {name: 'Both'})).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('N2 → N3')).toBeVisible()
  await expect(page.getByText('One decision applies the removal and addition together.')).toBeVisible()
  await expect(changesPanel(page).getByRole('button', {name: 'Accept move'})).toHaveCount(1)
  await expect(changesPanel(page).getByRole('button', {name: 'Reject move'})).toHaveCount(1)
  await expect(moved).toHaveCount(2)
  await controls.getByRole('button', {name: 'A · Before'}).click()
  await expect(moved).toHaveAttribute('data-role', 'before')
  await controls.getByRole('button', {name: 'B · After'}).click()
  await expect(moved).toHaveAttribute('data-role', 'after')
  await page.getByRole('button', {name: 'N2 · −1 removed'}).click()
  await expect(overlayBoxes(page)).toHaveCount(1)
  await expect(moved).toHaveAttribute('data-role', 'before')
  await heading.click()
  await expect(overlayBoxes(page)).toHaveCount(0)
})

test('a connection card boxes removed items red dashed and added items blue on the sheet', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [cardOf('c1', 'set_connection', {remove: ['e1'], add: ['e2']})]), entities)
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, 'Change what an item connects to').click()
  await expect(overlayBoxes(page)).toHaveCount(2)
  await expect(overlayBoxes(page).filter({has: page.locator('xpath=self::*[@data-role="before"]')})).toHaveCount(1)
  await expect(page.locator('[data-focus-entity="p0-h1"]')).toHaveAttribute('data-role', 'before')
  await expect(page.locator('[data-focus-entity="p0-h1"]')).toHaveCSS('border-top-color', 'rgb(255, 90, 82)')
  await expect(page.locator('[data-focus-entity="p0-h1"]')).toHaveCSS('border-top-style', 'dashed')
  await expect(page.locator('[data-focus-entity="p0-h2"]')).toHaveAttribute('data-role', 'after')
  await expect(page.locator('[data-focus-entity="p0-h2"]')).toHaveCSS('border-top-color', 'rgb(61, 139, 255)')
  await expect(page.locator('.ds-card img')).toHaveCount(0)
  await expect(page.getByText('On the drawing: red dashed = before or removed, blue = after or added')).toBeVisible()
})

test('a connection card whose remove and add ids match nothing still boxes its item cyan and centres on it', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [cardOf('c5', 'set_connection', {remove: ['nope1'], add: ['nope2']})]), entities)
  const sheet = page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')
  await expect(sheet).toBeVisible({timeout: 60000})
  await page.waitForTimeout(3000) // let inklayer's late fit settle before measuring the start width
  const start = (await sheet.boundingBox())!.width
  await tab(page, 'Changes').click()
  await showCard(page, 'Change what an item connects to').click()
  await expect(overlayBoxes(page)).toHaveCount(2)
  for (const box of await overlayBoxes(page).all()) await expect(box).toHaveAttribute('data-role', 'about')
  await expect(page.locator('[data-focus-entity="p0-h1"]')).toHaveCSS('border-top-color', 'rgb(6, 182, 212)')
  // The two boxes span about 216 px, so zoomViewerTo keeps the scale and only centres; the sheet already fits its viewer, so nothing scrolls and both boxes stay in view.
  await page.waitForTimeout(2000)
  expect(Math.abs((await sheet.boundingBox())!.width - start)).toBeLessThan(1)
  const view = (await sheet.locator('xpath=../..').boundingBox())!
  for (const id of ['p0-h1', 'p0-h2']) {
    const box = (await page.locator(`[data-focus-entity="${id}"]`).boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(view.x); expect(box.x + box.width).toBeLessThanOrEqual(view.x + view.width)
    expect(box.y).toBeGreaterThanOrEqual(view.y); expect(box.y + box.height).toBeLessThanOrEqual(view.y + view.height)
  }
  await expect(page.getByText('cyan = the item whose connections change')).toBeVisible()
})

test('a data-only card boxes its items cyan', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [cardOf('c2', 'set_node_value', {value: 1})]), entities)
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, /Record a value/).click()
  await expect(overlayBoxes(page)).toHaveCount(2)
  for (const box of await overlayBoxes(page).all()) {
    await expect(box).toHaveAttribute('data-role', 'about')
    await expect(box).toHaveCSS('border-top-color', 'rgb(6, 182, 212)')
  }
  await expect(page.locator('.ds-card img')).toHaveCount(0)
  await expect(page.getByText('On the drawing: cyan = the items this change is about.')).toBeVisible()
})

test('a field change card boxes its item once and labels the old and new value', async ({ page }) => {
  const LONG = 'A vertical atmospheric storage tank with a fixed cone roof, an inbreathing and outbreathing vent, and a level transmitter on the shell.'
  const rows = (description: string) => ({entities: [{id: 'e1', tag: 'T1', description}], nodes: [], interlocks: []})
  await openMockedReview(page, reviewState('done', [cardOf('f1', 'set_field', {field: 'description', value: LONG}, {pipelineIds: ['p0-h1']})]), entities, undefined, {before: rows('Nozzle'), after: rows(LONG)})
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, /Change the description of an item/).click()
  await expect(overlayBoxes(page)).toHaveCount(1)
  await expect(page.locator('[data-focus-entity="p0-h1"]')).toHaveAttribute('data-role', 'about')
  const before = page.locator('[data-focus-label] [data-change="before"]')
  await expect(before).toHaveText('description: Nozzle')
  await expect(before).toHaveCSS('text-decoration-line', 'line-through')
  await expect(before).toHaveCSS('color', 'rgb(198, 40, 40)')
  const after = page.locator('[data-focus-label] [data-change="after"]')
  await expect(after).toHaveCSS('color', 'rgb(31, 95, 209)')
  await expect(after).toHaveAttribute('title', `description: ${LONG}`)
  await expect(page.getByText('Label: red struck through = before, blue = after.')).toBeVisible()
})

test("a node card boxes the node's own items and labels the added interlock", async ({ page }) => {
  const node = (interlockRefs: string[]) => ({entities: [], nodes: [{localId: 'N2', entityIds: ['e3'], interlockRefs}], interlocks: [{ref: 'I-10', kind: 'level interlock'}]})
  const change = {id: 'n1', itemId: 'D1', type: 'set_node_interlocks', target: {node: 'N2'}, value: {add: ['I-10'], remove: []}}
  await openMockedReview(page, reviewState('done', [cardOf('n1', 'set_node_interlocks', {add: ['I-10'], remove: []}, {change})]), [...entities, entity(3, 'e3')], undefined, {before: node([]), after: node(['I-10'])})
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, 'Change the interlocks on node N2').click()
  await expect(overlayBoxes(page)).toHaveCount(1)
  await expect(page.locator('[data-focus-entity="p0-h3"]')).toBeAttached()
  await expect(page.locator('[data-focus-label] [data-change="after"]')).toHaveText('+ I-10 level interlock')
  await expect(page.locator('[data-focus-label] [data-change="before"]')).toHaveCount(0)
})

test('a card with needsCards names the cards to accept together with', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [cardOf('c3', 'set_tag', {tag: 'A'}, {needsCards: ['c4']}), cardOf('c4', 'set_field', {field: 'x'}, {change: {id: 'c4', itemId: 'D1', type: 'set_field', target: {entity: 'e2'}, value: {}}})]), entities)
  await tab(page, 'Changes').click()
  await expect(page.getByText('Accept together with: set field e2')).toBeVisible()
  await expect(page.getByText('Accept together with')).toHaveCount(1)
})

test('a card with several partners says "one of"', async ({ page }) => {
  const other = (id: string, e: string) => cardOf(id, 'set_field', {field: 'x'}, {change: {id, itemId: 'D1', type: 'set_field', target: {entity: e}, value: {}}})
  await openMockedReview(page, reviewState('done', [cardOf('c3', 'set_tag', {tag: 'A'}, {needsCards: ['c4', 'c5']}), other('c4', 'e2'), other('c5', 'e3')]), entities)
  await tab(page, 'Changes').click()
  await expect(page.getByText('Accept together with one of: set field e2, set field e3')).toBeVisible()
})

test('checking selected cards together shows the result and clears it when the selection changes', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [cardOf('c3', 'set_tag', {tag: 'A'}), cardOf('c4', 'set_tag', {tag: 'B'})]), entities)
  await tab(page, 'Changes').click()
  let body: unknown
  await page.route('**/review/preview', route => { body = route.request().postDataJSON(); return route.fulfill({json: {findings: [{severity: 'error', text: 'ERROR [V2-duplicate] I-01 twice'}]}}) })
  const boxes = page.getByLabel('Check with others')
  await boxes.nth(0).check()
  await expect(page.getByRole('button', {name: /selected together/})).toHaveCount(0)
  await boxes.nth(1).check()
  await page.getByRole('button', {name: 'Check 2 selected together'}).click()
  await expect(page.getByText('error: ERROR I-01 twice')).toBeVisible() // the rule code is not shown
  expect(body).toMatchObject({changeIds: ['c3', 'c4']})
  await boxes.nth(1).uncheck()
  await expect(page.getByText('V2-duplicate')).toHaveCount(0)
})

// Decisions on the mocked state: accept/reject set the card's status, as the server does.
const mockDecisions = (page: import('@playwright/test').Page, cards: any[]) => page.route('**/review/cards/*/*', route => {
  const [, id, action] = new URL(route.request().url()).pathname.match(/cards\/([^/]+)\/(\w+)$/)!
  cards.find(c => c.id === id).status = action === 'accept' ? 'accepted' : 'rejected'
  return route.fulfill({json: {cards: [], effectiveNodes: {pages: []}, stale: []}})
})
const setField = (id: string, e: string, extra: object = {}) => cardOf(id, 'set_field', {field: 'x'}, {change: {id, itemId: 'D1', type: 'set_field', reason: `Reason ${id}`, target: {entity: e}, value: {}}, ...extra})

test('rejecting a selected card clears the check-together result', async ({ page }) => {
  const cards = [setField('c3', 'e1'), setField('c4', 'e2'), setField('c5', 'e3')]
  await openMockedReview(page, reviewState('done', cards), entities)
  await tab(page, 'Changes').click()
  await mockDecisions(page, cards)
  await page.route('**/review/preview', route => route.fulfill({json: {findings: [{severity: 'error', text: 'ERROR [V2-duplicate] I-01 twice'}]}}))
  const boxes = page.getByLabel('Check with others')
  for (let i = 0; i < 3; i++) await boxes.nth(i).check()
  await page.getByRole('button', {name: 'Check 3 selected together'}).click()
  await expect(page.getByText('error: ERROR I-01 twice')).toBeVisible()
  await changesPanel(page).getByRole('article').filter({hasText: 'Reason c5'}).getByRole('button', {name: 'Reject proposal'}).click()
  await expect(page.getByRole('button', {name: 'Check 2 selected together'})).toBeVisible()
  await expect(page.getByText('V2-duplicate')).toHaveCount(0)
})

test('a card names no partner that was already decided', async ({ page }) => {
  const cards = [setField('c3', 'e1', {needsCards: ['c4', 'c5']}), setField('c4', 'e2'), setField('c5', 'e3')]
  await openMockedReview(page, reviewState('done', cards), entities, undefined, {before: {}, after: {}})
  await tab(page, 'Changes').click()
  await mockDecisions(page, cards)
  await expect(page.getByText('Accept together with one of: set field e2, set field e3')).toBeVisible()
  const c4 = changesPanel(page).getByRole('article').filter({hasText: 'Reason c4'})
  await c4.getByRole('button', {name: 'Show on drawing'}).click()
  await c4.getByRole('button', {name: 'Accept', exact: true}).click()
  await expect(page.getByText('Accept together with: set field e3')).toBeVisible()
  await changesPanel(page).getByRole('article').filter({hasText: 'Reason c5'}).getByRole('button', {name: 'Reject proposal'}).click()
  await expect(page.getByText('Accept together with')).toHaveCount(0)
})

test('the summary counts dropped proposals', async ({ page }) => {
  const draft = {...sentItem, status: 'draft', tries: 0}
  const state = {...reviewState('done', []), items: [draft]}
  const batch = {...state.batches[0], dropped: [{itemId: 'D1', type: 'set_tag', reason: 'unknown entity'}, {itemId: 'D1', type: 'set_tag', reason: 'unknown entity'}, {itemId: 'D1', type: 'set_field', reason: 'bad field'}]}
  await openMockedReview(page, state, [], batch)
  await page.getByRole('button', {name: /Send answers/}).click()
  await tab(page, 'Chat').click()
  await expect(page.getByText('3 proposals dropped (unknown entity; bad field)')).toBeVisible()
})

const rowsOf = (entity: object) => ({entities: [{id: 'e1', tag: 'T1', ...entity}], nodes: [], interlocks: []})
const fieldCard = (id: string, entityId: string, pipelineId: string) => cardOf(id, 'set_field', {field: 'description', value: 'x'}, {change: {id, itemId: 'D1', type: 'set_field', reason: `Reason ${id}`, target: {entity: entityId}, value: {field: 'description', value: 'x'}}, pipelineIds: [pipelineId]})

test("a slow preview reply for card A does not redraw A's focus over card B", async ({ page }) => {
  const rows = (agentId: string, description: string) => ({entities: [{id: agentId, tag: 'T', description}], nodes: [], interlocks: []})
  await openMockedReview(page, reviewState('done', [fieldCard('ca', 'e1', 'p0-h1'), fieldCard('cb', 'e2', 'p0-h2')]), entities)
  await page.route('**/review/cards/*/preview', async route => {
    const isA = route.request().url().includes('/ca/')
    if (isA) await new Promise(r => setTimeout(r, 2500))
    const id = isA ? 'e1' : 'e2', name = isA ? 'A' : 'B'
    return route.fulfill({json: {before: rows(id, `${name}-old`), after: rows(id, `${name}-new`)}})
  })
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await changesPanel(page).getByRole('article').filter({hasText: 'Reason ca'}).getByRole('button', {name: 'Show on drawing'}).click()
  await changesPanel(page).getByRole('article').filter({hasText: 'Reason cb'}).getByRole('button', {name: 'Show on drawing'}).click()
  await expect(page.locator('[data-focus-label] [data-change="after"]')).toHaveText('description: B-new')
  await page.waitForTimeout(3500) // A's reply has landed by now
  await expect(overlayBoxes(page)).toHaveCount(1)
  await expect(page.locator('[data-focus-entity="p0-h2"]')).toBeAttached()
  await expect(page.locator('[data-focus-label]')).toHaveCount(1)
  await expect(page.locator('[data-focus-label] [data-change="after"]')).toHaveText('description: B-new')
  const cardA = changesPanel(page).getByRole('article').filter({hasText: 'Reason ca'}) // A's late reply still lands on A's own card and enables its Accept
  await expect(cardA.getByRole('button', {name: 'Accept', exact: true})).toBeEnabled()
})

test('a cleared field shows "(cleared)" in blue, with the old value in red', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [fieldCard('f2', 'e1', 'p0-h1')]), entities, undefined, {before: rowsOf({description: 'Nozzle'}), after: rowsOf({})})
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, /Change the description of an item/).click()
  await expect(page.locator('[data-focus-label] [data-change="before"]')).toHaveText('description: Nozzle')
  await expect(page.locator('[data-focus-label] [data-change="after"]')).toHaveText('description: (cleared)')
})

test('the first item added to an empty array is labelled by its own path', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [fieldCard('f3', 'e1', 'p0-h1')]), entities, undefined, {before: rowsOf({ports: []}), after: rowsOf({ports: [{unit: 'U1'}]})})
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, /Change the description of an item/).click()
  await expect(page.locator('[data-focus-label] [data-change="after"]')).toHaveText('ports.0: {"unit":"U1"}')
})

test('a connection card has no change label', async ({ page }) => {
  await openMockedReview(page, reviewState('done', [cardOf('c6', 'set_connection', {remove: ['e1'], add: ['e2']})]), entities, undefined, {before: rowsOf({connectsTo: ['e1']}), after: rowsOf({connectsTo: ['e2']})})
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({timeout: 60000})
  await tab(page, 'Changes').click()
  await showCard(page, 'Change what an item connects to').click()
  await expect(overlayBoxes(page)).toHaveCount(2)
  await expect(page.locator('[data-focus-label]')).toHaveCount(0)
})

test('a dropped proposal shows its reason on the question row', async ({ page }) => {
  const state = reviewState('done', [])
  state.items = [{...sentItem, status: 'unresolved'}]
  state.batches = [{...state.batches[0], dropped: [{itemId: 'D1', type: 'set_tag', reason: 'unknown entity e9'}, {itemId: 'D2', type: 'set_tag', reason: 'other item'}]}]
  await openMockedReview(page, state)
  await questionsPanel(page).getByText('Which tag?').click()
  await expect(page.getByText('Dropped: unknown entity e9')).toBeVisible()
  await expect(page.getByText('other item')).toHaveCount(0)
})

test('the recovery message counts dropped proposals', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('review-batch:fixture-job', 'b1'))
  const batch = {...reviewState('done', []).batches[0], dropped: [{itemId: 'D1', type: 'set_tag', reason: 'unknown entity'}]}
  await openMockedReview(page, reviewState('done', []), [], batch)
  await tab(page, 'Chat').click()
  await expect(page.getByText('Recovered the review: 0 changes to review, 0 unresolved, 1 proposal dropped (unknown entity).')).toBeVisible()
})
