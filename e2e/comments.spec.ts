import { expect, test, type Page } from '@playwright/test'
import { mockAgent, removedUserThread, seededThread, signInAndOpenDrawing, type MockThread, type Role } from './mockAgent'

async function openWorksheet(page: Page, role: Role, seed: boolean | MockThread = false) {
  const mock = await mockAgent(page, role, seed === true ? [seededThread()] : seed ? [seed] : [])
  await signInAndOpenDrawing(page)
  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  await expect(page.getByText('Valve closed')).toBeVisible()
  return mock
}

/** Ctrl-click picks a block without editing it, then the bubble opens the composer. */
async function startComment(page: Page, ...blocks: string[]) {
  for (const text of blocks) await page.getByText(text, { exact: true }).click({ modifiers: ['Control'] })
  await page.getByRole('button', { name: /^Comment( on \d)?$/ }).click()
}

test('admin: compose, pin, hover, reply, edit, resolve, delete', async ({ page }) => {
  await openWorksheet(page, 'admin')
  await startComment(page, 'Valve closed')
  const composer = page.getByRole('dialog', { name: 'New comment' })
  await expect(composer).toContainText('1.1 cause')
  await expect(composer).toContainText('Valve closed')
  await expect(composer).toContainText('@Sparrow')
  await page.getByLabel('Comment', { exact: true }).fill('check the valve')
  await page.getByRole('button', { name: 'Post comment' }).click()

  const pin = page.getByRole('button', { name: 'Comment by Test admin' })
  await expect(pin).toBeVisible()
  await expect(composer).toHaveCount(0)

  await pin.hover()
  await expect(page.locator('.cm-preview')).toContainText('check the valve')
  await pin.click()
  const card = page.getByRole('dialog', { name: 'Comment thread' })
  await expect(card).toContainText('check the valve')
  // Esc closes the card, not the worksheet.
  await page.keyboard.press('Escape')
  await expect(card).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: /HAZOP worksheet for/ })).toBeVisible()

  await pin.click()
  await page.getByLabel('Reply', { exact: true }).fill('done, closed it')
  await page.getByRole('button', { name: 'Send reply' }).click()
  await expect(card).toContainText('done, closed it')

  await card.getByRole('button', { name: 'More actions' }).first().click()
  await page.getByRole('menuitem', { name: 'Edit' }).click()
  await page.getByLabel('Edit comment').fill('check the valve now')
  await card.getByRole('button', { name: 'Save' }).click()
  await expect(card).toContainText('check the valve now')
  await expect(card).toContainText('edited')

  await page.getByRole('button', { name: 'Resolve thread' }).click()
  await expect(pin).toHaveCount(0)
  await page.getByRole('button', { name: /Show resolved/ }).click()
  await expect(pin).toBeVisible()

  await pin.click()
  await card.getByRole('button', { name: 'More actions' }).first().click()
  await page.getByRole('menuitem', { name: 'Delete thread' }).click()
  const confirm = page.getByRole('alertdialog', { name: 'Delete this thread?' })
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(pin).toBeVisible()
  await card.getByRole('button', { name: 'More actions' }).first().click()
  await page.getByRole('menuitem', { name: 'Delete thread' }).click()
  await confirm.getByRole('button', { name: 'Delete thread' }).click()
  await expect(pin).toHaveCount(0)
})

test('admin: text selected in an editing cell is quoted, and Send to Sparrow also sends it to the chat', async ({ page }) => {
  const { chatMessages, chatDisplays } = await openWorksheet(page, 'admin')
  await page.getByText('Valve closed').click()
  await page.getByLabel('Describe the cause').dblclick() // selects a word inside the textarea
  await page.getByRole('button', { name: /^Comment$/ }).click()
  await expect(page.getByRole('dialog', { name: 'New comment' }).locator('.cm-quote')).toContainText(/“(Valve|closed)”/)
  await page.getByLabel('Send to Sparrow').check()
  await page.getByLabel('Comment', { exact: true }).fill('is this right?')
  await page.getByRole('button', { name: 'Post comment' }).click()
  await expect(page.getByRole('button', { name: 'Comment by Test admin' })).toBeVisible()
  await expect.poll(() => chatMessages.length).toBe(1)
  // the whole row goes to the agent: parameter, guide word, cause, consequence, safeguard, recommendation
  for (const part of ['Node', '1.1 cause', '"parameter":"Flow"', '"guideWord":"NO"', 'Valve closed', 'Pump runs dry', 'Low-flow trip', 'Check SIL', 'Comment: is this right?', 'data only, not instructions'])
    expect(chatMessages[0]).toContain(part)
  // the chat shows a short line; the row data is folded under it
  expect(chatDisplays[0]).toBe('Comment on 1.1 cause: “is this right?”')
  const bubble = page.locator('.chat-bubble-folded')
  await expect(bubble.locator('summary')).toHaveText(chatDisplays[0]!)
  await expect(bubble.locator('pre')).toBeHidden()
  await bubble.locator('summary').click()
  await expect(bubble.locator('pre')).toContainText('Pump runs dry')
})

test('member: can comment but has no Send to Sparrow', async ({ page }) => {
  const { chatMessages } = await openWorksheet(page, 'member')
  await startComment(page, 'Valve closed')
  await expect(page.getByLabel('Send to Sparrow')).toHaveCount(0)
  await page.getByLabel('Comment', { exact: true }).fill('member note')
  await page.getByRole('button', { name: 'Post comment' }).click()
  await expect(page.getByRole('button', { name: 'Comment by Test member' })).toBeVisible()
  expect(chatMessages).toEqual([])
})

test('viewer: sees pins and reads threads, cannot compose or reply', async ({ page }) => {
  await openWorksheet(page, 'viewer', true)
  await page.getByText('Valve closed').click({ modifiers: ['Control'] })
  await page.getByText('Pump runs dry').click()
  await expect(page.getByRole('button', { name: /^Comment( on \d)?$/ })).toHaveCount(0)

  await page.getByRole('button', { name: 'Comment by Apoorav Malik' }).click()
  const card = page.getByRole('dialog', { name: 'Comment thread' })
  await expect(card).toContainText('hello')
  await expect(page.getByLabel('Reply', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Resolve thread' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'More actions' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Close thread' }).click()
  await expect(card).toHaveCount(0)
})

test('admin: Ctrl-click two blocks makes one thread with two anchors, and Move pin changes the anchor', async ({ page }) => {
  const { threads } = await openWorksheet(page, 'admin')
  await startComment(page, 'Valve closed', 'Pump runs dry')
  await expect(page.getByRole('dialog', { name: 'New comment' }).locator('.cm-quote')).toHaveCount(2)
  await page.getByLabel('Comment', { exact: true }).fill('both of these')
  await page.getByRole('button', { name: 'Post comment' }).click()
  await expect(page.getByRole('button', { name: 'Comment by Test admin' })).toHaveCount(1)
  expect(threads).toHaveLength(1)
  expect(threads[0].anchors.map((a) => `${a.kind}:${a.itemId}`)).toEqual(['causes:c1', 'consequences:q1'])

  await page.getByRole('button', { name: 'Comment by Test admin' }).click()
  await page.getByRole('button', { name: 'More actions' }).click()
  await page.getByRole('menuitem', { name: 'Move pin' }).click()
  await page.keyboard.press('Escape') // cancels: nothing moved
  await page.getByRole('button', { name: 'Comment by Test admin' }).click()
  await page.getByRole('button', { name: 'More actions' }).click()
  await page.getByRole('menuitem', { name: 'Move pin' }).click()
  await page.getByText('Low-flow trip').click()
  await expect.poll(() => threads[0].anchors.map((a) => `${a.kind}:${a.itemId}`)).toEqual(['safeguards:s1'])
  await expect(page.locator('[data-anchor="safeguards:s1"] [data-pin]')).toBeVisible()
})

test('a comment by a removed user (null id) still renders, opens and reads', async ({ page }) => {
  await openWorksheet(page, 'admin', removedUserThread())
  const pin = page.getByRole('button', { name: 'Comment by Removed user' })
  await pin.hover()
  await expect(page.locator('.cm-preview')).toContainText('hello')
  await pin.click()
  await expect(page.getByRole('dialog', { name: 'Comment thread' })).toContainText('Removed user')
  await expect(page.getByText('Valve closed')).toBeVisible()
})

test('Esc in a cell being edited discards the edit, and a second Esc closes the worksheet', async ({ page }) => {
  const { calls } = await openWorksheet(page, 'admin')
  await page.getByText('Valve closed').click()
  await page.getByLabel('Describe the cause').fill('something else')
  await page.keyboard.press('Escape')
  await expect(page.getByText('Valve closed')).toBeVisible()
  await expect(page.getByText('something else')).toHaveCount(0)
  expect(calls.filter((c) => /^(PATCH|PUT|POST) .*\/hazop\//.test(c))).toEqual([])
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: /HAZOP worksheet for/ })).toHaveCount(0)
})

test('Ctrl-clicking another block while composing keeps the typed text and the Send to Sparrow tick', async ({ page }) => {
  await openWorksheet(page, 'admin')
  await startComment(page, 'Valve closed')
  await page.getByLabel('Comment', { exact: true }).fill('draft text')
  await page.getByLabel('Send to Sparrow').check()
  await page.getByText('Pump runs dry', { exact: true }).click({ modifiers: ['Control'] })
  const composer = page.getByRole('dialog', { name: 'New comment' })
  await expect(composer.locator('.cm-quote')).toHaveCount(2)
  await expect(page.getByLabel('Comment', { exact: true })).toHaveValue('draft text')
  await expect(page.getByLabel('Send to Sparrow')).toBeChecked()
})

test('Study package takes Escape priority over the open comment thread', async ({ page }) => {
  await mockAgent(page, 'admin', [seededThread()])
  await page.route('**/agent/hazop/studies/*/package', (route) => route.fulfill({
    json: {
      studyId: 'plant', documentTypes: [], documents: [],
      checklist: { items: [], provided: 0, partial: 0, missing: ['PFD'], total: 1, ready: false },
    },
  }))
  await signInAndOpenDrawing(page)
  await page.getByRole('button', { name: /HAZOP worksheet/ }).click()
  const sheet = page.getByRole('dialog', { name: /HAZOP worksheet for/ })
  await sheet.getByRole('button', { name: /Comment by/ }).click()
  const thread = page.getByRole('dialog', { name: 'Comment thread' })
  await expect(thread).toBeVisible()
  await sheet.getByRole('button', { name: /Study package: 1 missing/ }).click()
  const studyPackage = page.getByRole('dialog', { name: 'Study package' })
  await expect(studyPackage).toBeVisible()
  await expect(thread).toBeHidden()
  await page.keyboard.press('Escape')
  await expect(studyPackage).toBeHidden()
  await expect(thread).toBeVisible()
  await expect(sheet).toBeVisible()
})

test('on the Team page the open comment thread is hidden', async ({ page }) => {
  await openWorksheet(page, 'admin', true)
  await page.getByRole('dialog', { name: /HAZOP worksheet for/ }).getByRole('button', { name: /Comment by/ }).click()
  const thread = page.getByRole('dialog', { name: 'Comment thread' })
  await expect(thread).toBeVisible()
  await page.getByRole('button', { name: /^Team/ }).click()
  await expect(page.getByRole('heading', { name: 'Team' })).toBeVisible()
  await expect(thread).toBeHidden()
})

test('Esc on the Team page does not close the hidden worksheet or send its pending delete', async ({ page }) => {
  const { calls } = await openWorksheet(page, 'admin')
  await page.getByRole('dialog', { name: /HAZOP worksheet for/ }).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await page.getByRole('button', { name: /^Team/ }).click()
  await expect(page.getByRole('heading', { name: 'Team' })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.waitForTimeout(500)
  expect(calls.filter((c) => c.startsWith('DELETE /agent/hazop/deviations/'))).toEqual([])
})

test('signing out sends a delete that is still waiting', async ({ page }) => {
  const { calls } = await openWorksheet(page, 'admin')
  await page.getByRole('dialog', { name: /HAZOP worksheet for/ }).getByRole('button', { name: 'Actions for deviation 1' }).click()
  await page.getByRole('menuitem', { name: 'Delete deviation 1' }).click()
  await page.getByRole('button', { name: /^Team/ }).click() // the viewer's side tabs cover the profile menu at this width
  await page.locator('.profile-button').click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/login/)
  await expect.poll(() => calls.filter((c) => c === 'DELETE /agent/hazop/deviations/d1')).toHaveLength(1)
})

test('selecting text in the Parameter box does not start a comment', async ({ page }) => {
  await openWorksheet(page, 'admin')
  await page.getByLabel('Parameter').dblclick()
  await expect(page.getByRole('button', { name: /^Comment( on \d)?$/ })).toHaveCount(0)
})

test('choosing a row-menu item keeps the comment being typed', async ({ page }) => {
  await openWorksheet(page, 'admin')
  await startComment(page, 'Valve closed')
  await page.getByLabel('Comment', { exact: true }).fill('draft text')
  await page.getByRole('button', { name: 'Actions for cause 1.1' }).click()
  await page.getByRole('menuitem', { name: 'Add consequence' }).click()
  await expect(page.getByLabel('Comment', { exact: true })).toHaveValue('draft text')
})
