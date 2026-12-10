import { test, expect, type Page } from '@playwright/test'
import { emulateTheme, openJob } from './fixture'
import { shot } from './shot'

// Task 7: the review sidebar (Questions, Changes, Chat). Screenshots in docs/ui-screenshots/05-sidebar/.
// Fixture review: four questions (i1 free text, i2 with choices, i3, i4 "helps clarify") and three pending set_tag cards on i1 to i3;
// card c2 carries one check message. The node filter ("Show its questions and changes") is covered in nodes.spec.ts.
const TASK = '05-sidebar'
const both = async (page: Page, name: string) => {
  for (const theme of ['light', 'dark'] as const) {
    await emulateTheme(page, theme)
    await shot(page, TASK, name)
  }
  await emulateTheme(page, 'light')
}
const tab = (page: Page, name: RegExp) => page.getByRole('tab', { name })
const panel = (page: Page, name: RegExp) => page.getByRole('tabpanel', { name })
const question = (page: Page, id: string) => page.getByRole('region', { name: `Question ${id}` })
const card = (page: Page, headline: string) => panel(page, /Changes/).getByRole('article', { name: headline })
const sendButton = (page: Page) => page.getByRole('button', { name: 'Send answers', exact: true })
const open = async (page: Page, id: string) => {
  await question(page, id).locator('summary').click()
}

test('three tabs with counts, and the Questions groups', async ({ page }) => {
  await openJob(page)
  await expect(tab(page, /^Questions\s*4$/)).toHaveAttribute('aria-selected', 'true')
  await expect(tab(page, /^Changes\s*3$/)).toHaveAttribute('aria-selected', 'false')
  await expect(tab(page, /^Chat$/)).toHaveAttribute('aria-selected', 'false')
  const questions = panel(page, /Questions/)
  await expect(questions.getByText('0 of 4 answered')).toBeVisible()
  await expect(questions.getByText('Needed for the study')).toBeVisible()
  await expect(questions.getByText('Helps clarify (1)')).toBeVisible()
  await expect(questions.getByText('What is the tag of vessel 4?')).toBeHidden() // the clarify group starts closed
  await expect(questions.getByText('Draft').first()).toBeVisible()
  await expect(page.getByText(/est\. \$/)).toHaveCount(0) // no cost estimate in the sidebar
  await open(page, 'i1')
  await both(page, 'questions')
})

test('Save is disabled until text is typed, Send until a Save; Send posts once and the question shows Sent', async ({ page }) => {
  const stub = await openJob(page)
  await open(page, 'i1')
  const i1 = question(page, 'i1')
  const save = i1.getByRole('button', { name: 'Save answer' })
  await expect(save).toBeDisabled()
  await expect(sendButton(page)).toBeDisabled()
  await expect(page.getByText('No saved answers to send.')).toBeVisible()
  await i1.getByLabel('Answer to i1').fill('TK-01')
  await expect(save).toBeEnabled()
  await expect(i1.getByRole('status')).toHaveText(/Not saved yet\. Send will not include it\./)
  await expect(sendButton(page)).toBeDisabled() // an unsaved draft is never sent
  expect(stub.answers).toEqual([])
  await save.click()
  await expect(page.getByText('1 saved answer will be sent.')).toBeVisible()
  await expect(i1.getByRole('status')).toHaveText(/Saved\. Will be sent with Send answers\./)
  await expect(save).toBeDisabled()
  await expect(sendButton(page)).toBeEnabled()
  await panel(page, /Questions/).getByText('Helps clarify (1)').click() // i4 has no change card yet, so it will read plain "Sent"
  await open(page, 'i4')
  await question(page, 'i4').getByLabel('Answer to i4').fill('TK-04')
  await question(page, 'i4').getByRole('button', { name: 'Save answer' }).click()
  await expect(page.getByText('2 saved answers will be sent.')).toBeVisible()
  await both(page, 'questions-saved')
  await sendButton(page).click()
  await expect(question(page, 'i4').getByText('Sent', { exact: true })).toBeVisible()
  await expect(i1.getByText('Agent replied', { exact: true })).toBeVisible() // i1 already has a card, so the reply pill replaces plain Sent
  await open(page, 'i1') // one question is open at a time
  await expect(i1.getByText('You · sent')).toBeVisible()
  await expect(page.getByText('Sent. Replies appear under each question.')).toBeVisible()
  expect(stub.sends).toBe(1)
  expect(stub.answers.filter((a) => a.id === 'i1')).toHaveLength(1) // saved once, sent once
  await expect(sendButton(page)).toBeDisabled()
})

test("I don't know is saved but never counted or sent", async ({ page }) => {
  const stub = await openJob(page)
  await open(page, 'i2')
  const i2 = question(page, 'i2')
  await expect(i2.getByRole('radio')).toHaveCount(4) // TK-02, TK-03, Other, I don't know
  await i2.getByRole('radio', { name: "I don't know" }).check()
  await i2.getByRole('button', { name: 'Save answer' }).click()
  await expect(i2.getByRole('status')).toHaveText(/Not sent to the agent/)
  await expect(i2.getByText("I don't know", { exact: true }).first()).toBeVisible()
  expect(stub.answers).toEqual([{ id: 'i2', answer: '', dontKnow: true }])
  await expect(page.getByText('No saved answers to send.')).toBeVisible()
  await expect(sendButton(page)).toBeDisabled()
  await i2.getByRole('radio', { name: 'TK-02', exact: true }).check()
  await i2.getByRole('button', { name: 'Save answer' }).click()
  await expect(page.getByText('1 saved answer will be sent.')).toBeVisible()
})

test('Changes: counts, filters and the group heading that opens the question', async ({ page }) => {
  await openJob(page)
  await tab(page, /^Changes/).click()
  const changes = panel(page, /Changes/)
  await expect(changes.getByText('3 pending')).toBeVisible()
  for (const name of ['All 3', 'Pending 3', 'Accepted 0', 'Rejected 0', 'No change 0']) await expect(changes.getByRole('button', { name, exact: true })).toBeVisible()
  await expect(changes.getByRole('article')).toHaveCount(3)
  await expect(card(page, 'Set the tag to TK-01').getByText('Pending', { exact: true })).toBeVisible()
  await both(page, 'changes')

  await changes.getByRole('button', { name: 'Accepted 0' }).click()
  await expect(changes.getByText('No changes in this filter.')).toBeVisible()
  await changes.getByRole('button', { name: 'All 3' }).click()

  await changes.getByRole('button', { name: /i1\s+What is the tag of vessel 1\?/ }).click() // the group heading
  await expect(tab(page, /^Questions/)).toHaveAttribute('aria-selected', 'true')
  await expect(question(page, 'i1').locator('details')).toHaveAttribute('open', '')
})

test('a question links to its change and the card takes focus', async ({ page }) => {
  await openJob(page)
  await open(page, 'i1')
  const i1 = question(page, 'i1')
  await expect(i1.getByText('Reason 1')).toBeVisible() // the agent's reply, from the item's card
  await i1.getByRole('button', { name: /Set the tag to TK-01/ }).click()
  await expect(tab(page, /^Changes/)).toHaveAttribute('aria-selected', 'true')
  await expect(card(page, 'Set the tag to TK-01')).toBeFocused()
})

test('Accept, Reject and Undo call the existing endpoints', async ({ page }) => {
  const stub = await openJob(page)
  await tab(page, /^Changes/).click()
  const c1 = card(page, 'Set the tag to TK-01')
  await expect(c1.getByRole('button', { name: 'Accept', exact: true })).toBeDisabled() // not before it has been shown on the drawing
  await c1.getByRole('button', { name: 'Show on drawing' }).click()
  await expect(c1.getByRole('button', { name: 'Accept', exact: true })).toBeEnabled()
  await c1.getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(panel(page, /Changes/).getByRole('button', { name: 'Accepted 1' })).toBeVisible()
  await expect(card(page, 'Set the tag to TK-01').getByText('Accepted', { exact: true })).toBeVisible()
  await card(page, 'Set the tag to TK-03').getByRole('button', { name: 'Reject proposal' }).click()
  await expect(panel(page, /Changes/).getByRole('button', { name: 'Rejected 1' })).toBeVisible()
  await card(page, 'Set the tag to TK-01').getByRole('button', { name: 'Undo' }).click()
  await expect(panel(page, /Changes/).getByRole('button', { name: 'Pending 2' })).toBeVisible()
  expect(stub.decisions).toEqual(['c1 accept', 'c3 reject', 'c1 undo'])
  expect(stub.calls).toContain('POST /agent/jobs/ws-job/review/cards/c1/accept')
})

test('the check appears once, on its own card, and "Check with others" runs the preview', async ({ page }) => {
  const stub = await openJob(page)
  await tab(page, /^Changes/).click()
  const message = 'Accepting this alone leaves N1 and N3 without setpoints.'
  await expect(page.getByText(message)).toHaveCount(1)
  await expect(card(page, 'Set the tag to TK-02').getByText(message)).toBeVisible()
  await expect(card(page, 'Set the tag to TK-01').locator('.ds-callout')).toHaveCount(0)
  await card(page, 'Set the tag to TK-01').getByLabel('Check with others').check()
  await expect(page.getByRole('button', { name: /selected together/ })).toHaveCount(0)
  await card(page, 'Set the tag to TK-03').getByLabel('Check with others').check()
  await page.getByRole('button', { name: 'Check 2 selected together' }).click()
  await expect(page.getByText('Both change the tag of the same vessel.')).toBeVisible()
  expect(stub.calls).toContain('POST /agent/jobs/ws-job/review/preview')
  await card(page, 'Set the tag to TK-03').getByLabel('Check with others').uncheck()
  await expect(page.getByText('Both change the tag of the same vessel.')).toHaveCount(0)
  await card(page, 'Set the tag to TK-02').getByRole('button', { name: 'Show on drawing' }).click()
  await card(page, 'Set the tag to TK-02').getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(page.getByText(message)).toHaveCount(0) // a decided card shows no check
})

test('Chat is a list of turns with a message box', async ({ page }) => {
  await openJob(page)
  await tab(page, /^Chat$/).click()
  const chat = panel(page, /Chat/)
  await expect(chat.getByRole('button', { name: /HAZOP worksheet/ })).toBeVisible() // the node cards live here
  await expect(chat.getByText(/Loaded 1 node/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Send message' })).toBeDisabled()
  await page.getByLabel('Message the assistant').fill('Which node holds TK-02?')
  await expect(page.getByRole('button', { name: 'Send message' })).toBeEnabled()
  await both(page, 'chat')
})

test('0 questions and 0 changes show plain empty messages', async ({ page }) => {
  await openJob(page, { questions: 0 })
  await expect(tab(page, /^Chat$/)).toHaveAttribute('aria-selected', 'true') // nothing to review: start on Chat
  await expect(tab(page, /^Questions\s*0$/)).toBeVisible()
  await tab(page, /^Questions/).click()
  await expect(panel(page, /Questions/).getByText('No open questions', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Send answers' })).toHaveCount(0)
  await tab(page, /^Changes/).click()
  await expect(panel(page, /Changes/).getByText('No changes yet. Send answers and the proposed changes appear here.')).toBeVisible()
  await both(page, 'empty')
})

test('phone width: the sidebar stacks under the drawing and the page does not scroll sideways', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openJob(page)
  const side = page.getByRole('complementary', { name: 'Review sidebar' })
  await expect(side).toBeVisible()
  const sideBox = (await side.boundingBox())!
  const stageBox = (await page.locator('.ds-stage').boundingBox())!
  expect(sideBox.width).toBeGreaterThan(370)
  expect(sideBox.y).toBeGreaterThanOrEqual(stageBox.y + stageBox.height - 1)
  await page.evaluate(() => window.scrollTo(300, 0))
  expect(await page.evaluate(() => window.scrollX)).toBe(0)
  await side.scrollIntoViewIfNeeded()
  await both(page, 'phone')
})

test('the sidebar collapses and opens again', async ({ page }) => {
  await openJob(page)
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await expect(page.getByRole('complementary', { name: 'Review sidebar' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Open sidebar' }).click()
  await expect(tab(page, /^Questions/)).toBeVisible()
})

test('a card shows its Before and Proposed in words, even with nothing boxed on the drawing', async ({ page }) => {
  await openJob(page)
  await tab(page, /^Changes/).click()
  const c1 = card(page, 'Set the tag to TK-01')
  await c1.getByRole('button', { name: 'Show on drawing' }).click()
  const change = c1.getByRole('group', { name: 'Item · tag' })
  await expect(change.locator('.ds-was')).toHaveText('TK-00')
  await expect(change.locator('.ds-now')).toHaveText('TK-01')
  await expect(c1).not.toContainText('{') // no JSON
  await both(page, 'card-before-proposed')
})

test('a failed Save shows the error on its row, stays unsaved and can be retried', async ({ page }) => {
  const stub = await openJob(page)
  await open(page, 'i1')
  const i1 = question(page, 'i1')
  const save = i1.getByRole('button', { name: 'Save answer' })
  await i1.getByLabel('Answer to i1').fill('TK-01')
  stub.fail.answer = true
  await save.click()
  await expect(i1.getByRole('alert')).toContainText('Fixture failure')
  await expect(i1.getByRole('status')).toHaveText('Not saved.')
  await expect(save).toBeEnabled() // still unsaved, so it can be retried
  await expect(sendButton(page)).toBeDisabled()
  await both(page, 'save-failed')
  stub.fail.answer = false
  await save.click()
  await expect(i1.getByRole('alert')).toHaveCount(0)
  await expect(i1.getByRole('status')).toHaveText(/Saved\. Will be sent/)
})

test('a failed Send shows the error in the send bar', async ({ page }) => {
  const stub = await openJob(page)
  await open(page, 'i1')
  await question(page, 'i1').getByLabel('Answer to i1').fill('TK-01')
  await question(page, 'i1').getByRole('button', { name: 'Save answer' }).click()
  stub.fail.send = true
  await sendButton(page).click()
  await expect(page.getByRole('region', { name: 'Send answers' }).getByRole('alert')).toContainText('Fixture failure')
})

test('a failed Accept shows the error on the card, outside the Chat tab', async ({ page }) => {
  const stub = await openJob(page)
  await tab(page, /^Changes/).click()
  const c1 = card(page, 'Set the tag to TK-01')
  await c1.getByRole('button', { name: 'Show on drawing' }).click()
  stub.fail.decide = true
  await c1.getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(c1.getByRole('alert').filter({ hasText: 'Fixture failure' })).toBeVisible()
  await expect(c1.getByRole('button', { name: 'Accept', exact: true })).toBeEnabled()
})

test('typing over a saved answer says the earlier saved answer will still be sent', async ({ page }) => {
  await openJob(page)
  await open(page, 'i1')
  const i1 = question(page, 'i1')
  await i1.getByLabel('Answer to i1').fill('TK-01')
  await i1.getByRole('button', { name: 'Save answer' }).click()
  await expect(i1.getByRole('status')).toHaveText(/Saved\./)
  await i1.getByLabel('Answer to i1').fill('TK-09')
  await expect(i1.getByRole('status')).toHaveText('Not saved yet. The earlier saved answer will still be sent.')
})
