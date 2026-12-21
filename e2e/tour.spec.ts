import { createHash } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'
import { mockAgent, mockZoom, PDF, seedSession } from './mockAgent'

test.use({ hasTouch: true })

for (const width of [1180, 480]) {
  test(`rail tour protects navigation and restores focus at ${width}px`, async ({ page }) => {
    await mockAgent(page, 'admin')
    await seedSession(page, 'admin')
    await page.setViewportSize({ width, height: 820 })
    await page.goto('/viewer')
    const menu = page.getByRole('button', { name: 'Open navigation' })
    if (width < 760) await menu.tap()
    const help = page.getByRole('button', { name: 'Help and tour' })
    await help.tap()
    await page.getByRole('menuitem', { name: 'Take the tour' }).tap()
    const tour = page.getByRole('dialog', { name: 'Your workspace' })
    const next = tour.getByRole('button', { name: 'Next' })
    await expect(next).toBeFocused()
    expect((await next.boundingBox())?.height).toBeGreaterThanOrEqual(44)

    await next.press('Enter')
    await page.getByRole('button', { name: 'Next' }).tap()
    await expect(page.getByRole('dialog', { name: 'Drawings' })).toBeVisible()
    await page.evaluate(() => {
      window.addEventListener('inklayer:new-file', () => document.body.setAttribute('data-test-open-upload', 'true'))
    })
    await page.locator('[data-tour="rail-drawings"]').tap()
    await page.locator('[data-tour="rail-drawings"]').press('Enter')
    await expect(page.locator('body')).not.toHaveAttribute('data-test-open-upload')
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(help).toBeFocused()
    await help.tap()
    await page.getByRole('menuitem', { name: 'Replay the tour' }).tap()
    await expect(tour).toBeVisible()
  })
}

test('a missing rail skips to a closing card that highlights the upload section', async ({ page }) => {
  await mockAgent(page, 'admin')
  await seedSession(page, 'admin')
  await page.goto('/viewer')
  await page.locator('[data-tour="rail"]').evaluate((element) => element.removeAttribute('data-tour'))
  await page.getByRole('button', { name: 'Help and tour' }).click()
  await page.getByRole('menuitem', { name: 'Take the tour' }).click()
  await page.getByRole('button', { name: 'Skip step' }).click()
  const closing = page.getByRole('dialog', { name: 'Open a drawing' })
  await expect(closing).toContainText('Use Choose PDF here to upload a P&ID, or open a saved drawing from Recent drawings.')
  const upload = page.getByRole('region', { name: 'Open a P&ID drawing' })
  await expect.poll(async () => {
    const target = await upload.boundingBox()
    const spotlight = await page.locator('.sp-tour-spotlight').boundingBox()
    return target && spotlight && Math.abs(spotlight.x - target.x) < 1 && Math.abs(spotlight.y - target.y) < 1
      && Math.abs(spotlight.width - target.width) < 1 && Math.abs(spotlight.height - target.height) < 1
  }).toBe(true)
  const helpMode = page.getByRole('button', { name: 'Help mode', exact: true })
  await expect(helpMode).toHaveAttribute('aria-pressed', 'false')
  await closing.getByRole('button', { name: 'Done' }).click()
  await expect(upload.getByRole('button', { name: 'Choose PDF' })).toBeEnabled()
})

test('a fresh drawing offers the tour once and shows chat before Run', async ({ page }) => {
  const { calls } = await mockAgent(page, 'admin')
  await seedSession(page, 'admin')
  await page.setViewportSize({ width: 1180, height: 820 })
  const openFresh = async () => {
    await page.goto('/viewer')
    await page.locator('input[type=file]').first().setInputFiles({ name: 'fresh.pdf', mimeType: 'application/pdf', buffer: Buffer.from(PDF) })
    await expect(page.locator('.sp-tray-empty')).toBeVisible()
    await expect(page.locator('.pdfViewer .page[data-loaded]')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Run HAZOP pipeline' })).toBeVisible()
  }
  await openFresh()
  const offer = page.getByRole('complementary', { name: 'Help tour invitation' })
  await offer.getByRole('button', { name: 'Not now' }).click()
  await openFresh()
  await expect(offer).toHaveCount(0)
  await page.addScriptTag({ path: 'revamp-notes/tools/sparrow-ipad-audit.js' })
  await page.addScriptTag({ path: 'e2e/fixtures/sparrow-tour-checks.js' })
  const audit = () => page.evaluate(() => {
    const tools = window as unknown as {
      __sparrowAudit: () => { accessibility: { withoutAccessibleName: number } }
      __sparrowTouchAudit: () => { targets: { under44: number } }
    }
    return {
      unnamed: tools.__sparrowAudit().accessibility.withoutAccessibleName,
      under44: tools.__sparrowTouchAudit().targets.under44,
    }
  })
  const before = await audit()
  await expect(page.locator('sparrow-gem')).toHaveCount(0)
  const help = page.getByRole('button', { name: 'Help and tour' })
  await help.click()
  await page.getByRole('menuitemcheckbox', { name: 'Show the Sparrow gem guide', checked: false }).click()
  const message = page.getByRole('textbox', { name: 'Message the assistant' })
  await message.fill('Keep this draft')
  await help.click()
  await page.getByRole('menuitem', { name: 'Replay the tour' }).click()
  await message.press('Enter')
  await expect(message).toHaveValue('Keep this draft')
  expect(calls).not.toContain('POST /agent/chat')
  await expect(page.locator('sparrow-gem')).toBeVisible()
  const checks = await page.evaluate(() => (window as unknown as { __sparrowGemChecks: () => Promise<{ name: string; pass: boolean }[]> }).__sparrowGemChecks())
  expect(checks).toHaveLength(13)
  expect(checks.filter((check) => !check.pass)).toEqual([])
  for (const title of ['Your workspace', 'P&ID Viewer', 'Drawings', 'Team', 'Help and tour', 'Chat', 'Chat, Questions, Changes', 'The drawing', 'Toolbar']) {
    await page.getByRole('dialog', { name: title, exact: true }).getByRole('button', { name: 'Next' }).click()
  }
  await expect(page.getByRole('dialog', { name: 'Run the analysis first' })).toBeVisible()
  const run = page.getByRole('button', { name: 'Run HAZOP pipeline' })
  await run.tap()
  await run.press('Enter')
  await page.getByRole('button', { name: 'Run options' }).press('Space')
  const after = await audit()
  console.log('Tour audits at 1180 x 820', { before, after })
  expect(after.unnamed).toBeLessThanOrEqual(before.unnamed)
  expect(after.under44).toBeLessThanOrEqual(before.under44)
  await expect(page.getByRole('menu')).toHaveCount(0)
  await page.getByRole('button', { name: 'Skip tour' }).click()
  expect(calls.filter((call) => /^(?:POST|PUT|PATCH|DELETE).*\/(?:runs?|generate|export|accept|reject|submit|delete)(?:\/|$)/.test(call))).toEqual([])
})

test('an analysed drawing reveals portrait chat and restores it after the tour', async ({ page }) => {
  const job = 'plant-0123456789ab-h1'
  const id = `harness-${createHash('sha256').update(PDF).digest('hex').slice(0, 12)}`
  const { calls } = await mockAgent(page, 'admin', [], {
    harness: true,
    harnessEvents: [mockZoom('z1', 1), { type: 'result', jobId: job }],
  })
  await seedSession(page, 'admin')
  await page.addInitScript(([id, job]) => {
    localStorage.setItem(`harnessTrace:${id}`, 'run-1')
    localStorage.setItem(`harnessTraceJob:${id}`, job)
  }, [id, job])
  await page.setViewportSize({ width: 820, height: 1180 })
  await page.goto('/viewer')
  await page.getByRole('button', { name: /harness\.pdf/ }).click()
  const offer = page.getByRole('complementary', { name: 'Help tour invitation' })
  await offer.getByRole('button', { name: 'Start' }).click()
  for (const title of ['Your workspace', 'P&ID Viewer', 'Drawings', 'Team', 'Help and tour', 'The drawing', 'Toolbar', 'Run it again', 'More tools', 'The drawing', 'Your nodes']) {
    await page.getByRole('dialog', { name: title, exact: true }).getByRole('button', { name: 'Next' }).click()
  }
  await expect(page.getByRole('dialog', { name: 'Pick a node' })).toBeVisible()
  await page.locator('[data-tour="node-first"]').press('Enter')
  const worksheet = page.getByRole('dialog', { name: 'Open the worksheet' })
  await worksheet.getByRole('button', { name: 'Next' }).focus()
  await page.locator('[data-tour="worksheet-entry"]').first().press('Enter')
  await expect(worksheet).toBeVisible()
  await worksheet.getByRole('button', { name: 'Next' }).click()
  for (const title of ['Chat', 'Chat, Questions, Changes']) {
    await page.getByRole('dialog', { name: title, exact: true }).getByRole('button', { name: 'Next' }).click()
  }
  await expect(page.getByRole('dialog', { name: 'Follow the agent' })).toBeVisible()
  await expect(page.locator('[data-tour="zoom-point"]').first()).toBeInViewport()
  await page.getByRole('dialog', { name: 'Follow the agent' }).getByRole('button', { name: 'Next' }).click()
  const closing = page.getByRole('dialog', { name: 'Help mode is on' })
  const helpMode = page.getByRole('button', { name: 'Help mode', exact: true })
  await expect(helpMode).toHaveAttribute('aria-pressed', 'true')
  await closing.getByRole('button', { name: 'Turn off and finish' }).click()
  await expect(helpMode).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('[data-tour="chat-panel"]')).toHaveCount(0)
  expect(calls.filter((call) => /^(?:POST|PUT|PATCH|DELETE).*\/(?:runs?|generate|export|accept|reject|submit|delete)(?:\/|$)/.test(call))).toEqual([])
})

test('an active trace blocks the offer and replay in the viewer and on Team', async ({ page }) => {
  const job = 'plant-0123456789ab-h1'
  const id = `harness-${createHash('sha256').update(PDF).digest('hex').slice(0, 12)}`
  await mockAgent(page, 'admin', [], { harness: true, harnessEvents: [mockZoom('z1', 1)] })
  await seedSession(page, 'admin')
  await page.addInitScript(([id, job]) => {
    localStorage.setItem(`harnessTrace:${id}`, 'run-1')
    localStorage.setItem(`harnessTraceJob:${id}`, job)
  }, [id, job])
  await page.goto('/viewer')
  const trace = page.waitForResponse('**/agent/harness/runs/run-1/trace')
  await page.getByRole('button', { name: /harness\.pdf/ }).click()
  await trace
  const help = page.getByRole('button', { name: 'Help and tour' })
  await help.click()
  await expect(page.getByRole('menuitem', { name: 'Replay the tour' })).toBeDisabled()
  await expect(page.getByRole('complementary', { name: 'Help tour invitation' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Team', exact: true }).click()
  await help.click()
  await expect(page.getByRole('menuitem', { name: 'Take the tour' })).toBeDisabled()
})

const HARNESS_JOB = 'plant-0123456789ab-h1'
const protectedCalls = (calls: string[]) => calls.filter((call) => /^(?:POST|PUT|PATCH|DELETE).*\/(?:runs?|generate|export|accept|reject|undo|submit|send|delete)(?:\/|$)/.test(call))

/** The mocked analysed harness drawing (Questions tab, chat-renderable zoom point), opened from Recent. */
async function openAnalysed(page: Page, width: number, height: number, { gem = false } = {}) {
  const id = `harness-${createHash('sha256').update(PDF).digest('hex').slice(0, 12)}`
  const mock = await mockAgent(page, 'admin', [], { harness: true, harnessEvents: [mockZoom('z1', 1), { type: 'result', jobId: HARNESS_JOB }] })
  await seedSession(page, 'admin')
  await page.addInitScript(([id, job, gem]) => {
    localStorage.setItem(`harnessTrace:${id}`, 'run-1')
    localStorage.setItem(`harnessTraceJob:${id}`, job)
    if (gem) localStorage.setItem('sparrow.help-tour.gem.u-admin', '1')
  }, [id, HARNESS_JOB, gem] as const)
  await page.setViewportSize({ width, height })
  await page.goto('/viewer')
  await page.getByRole('button', { name: /harness\.pdf/ }).click()
  await expect(page.locator('[data-tour="node-first"]').first()).toBeVisible()
  await expect(page.getByRole('complementary', { name: 'Help tour invitation' })).toBeVisible()
  return mock
}
const takeTour = async (page: Page) => {
  const offer = page.getByRole('complementary', { name: 'Help tour invitation' })
  if (await offer.isVisible()) return offer.getByRole('button', { name: 'Start' }).click()
  const help = page.getByRole('button', { name: 'Help and tour' })
  if (await page.getByRole('button', { name: 'Open navigation' }).isVisible()) await page.getByRole('button', { name: 'Open navigation' }).tap()
  await help.click()
  await page.getByRole('menuitem', { name: /the tour$/ }).first().click()
}
const nextThrough = async (page: Page, titles: string[]) => {
  for (const title of titles) await page.getByRole('dialog', { name: title, exact: true }).getByRole('button', { name: 'Next' }).click()
}
const railSteps = ['Your workspace', 'P&ID Viewer', 'Drawings', 'Team', 'Help and tour']
/** Next until the card titled `title` shows: which conditional steps appear depends on the layout. */
const nextUntil = async (page: Page, title: string) => {
  const card = page.getByRole('dialog', { name: title, exact: true })
  for (let i = 0; i < 20 && !(await card.isVisible()); i++) await page.locator('.sp-tour-card [data-tour-next]').click()
  await expect(card).toBeVisible()
}
const inViewport = (box: { x: number; y: number; width: number; height: number } | null, width: number, height: number) =>
  !!box && box.x >= 0 && box.y >= 0 && box.x + box.width <= width && box.y + box.height <= height
const overlaps = (a: { x: number; y: number; width: number; height: number }, b: { x: number; y: number; width: number; height: number }) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height

test('starting from the offer at 744px highlights the rail once it has slid into the viewport', async ({ page }) => {
  await openAnalysed(page, 744, 820)
  // A slower slide makes the mid-slide measurement stick unless the tour measures again when the slide ends.
  await page.addStyleTag({ content: '.dashboard-shell.v6 .dashboard-sidebar { transition-duration: 1s !important }' })
  await page.getByRole('complementary', { name: 'Help tour invitation' }).getByRole('button', { name: 'Start' }).click()
  await expect(page.getByRole('dialog', { name: 'Your workspace' })).toBeVisible()
  const rail = page.locator('[data-tour="rail"]')
  await expect.poll(async () => (await rail.boundingBox())?.x).toBe(0)
  await expect.poll(async () => {
    const spotlight = await page.locator('.sp-tour-spotlight').boundingBox()
    const target = await rail.boundingBox()
    return inViewport(spotlight, 744, 820) && !!target && Math.abs(spotlight!.x - target.x) < 0.5 && Math.abs(spotlight!.width - target.width) < 0.5
  }, { timeout: 1000 }).toBe(true)
})

test('a dialog appearing mid-tour ends the tour and focus returns to Help and tour', async ({ page }) => {
  await openAnalysed(page, 1180, 820)
  await takeTour(page)
  await expect(page.getByRole('dialog', { name: 'Your workspace' })).toBeVisible()
  // A run or dialog starting is the same path: the tour is blocked and ends. The mock injects a visible dialog.
  await page.evaluate(() => {
    const dialog = document.createElement('div')
    dialog.setAttribute('role', 'dialog')
    dialog.textContent = 'Another dialog'
    document.body.append(dialog)
  })
  await expect(page.locator('.sp-tour-layer')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Help and tour' })).toBeFocused()
})

test('Esc on a chat step restores a collapsed chat, the tab and the Quick guide', async ({ page }) => {
  await openAnalysed(page, 1180, 820)
  const questions = page.getByRole('tab', { name: /^Questions/ })
  const guide = page.getByRole('note').filter({ hasText: 'Quick guide' })
  await expect(questions).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: 'Collapse chat' }).click()
  await expect(page.locator('[data-tour="chat-panel"]')).toHaveCount(0)
  await expect(guide).toBeVisible()
  await takeTour(page)
  await nextUntil(page, 'Pick a node')
  await page.locator('[data-tour="node-first"]').first().press('Enter')
  await nextThrough(page, ['Open the worksheet'])
  await expect(page.getByRole('dialog', { name: 'Chat', exact: true })).toBeVisible()
  await expect(page.locator('[data-tour="chat-panel"]')).toBeVisible()
  await expect(guide).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(page.locator('.sp-tour-layer')).toHaveCount(0)
  await expect(page.locator('[data-tour="chat-panel"]')).toHaveCount(0)
  await page.getByRole('button', { name: 'Open chat' }).click()
  await expect(questions).toHaveAttribute('aria-selected', 'true')
  await expect(guide).toBeVisible()
})

test('Accept, Reject, the worksheet and More tools do nothing during the tour', async ({ page }) => {
  const { calls } = await openAnalysed(page, 1180, 820)
  const downloads: string[] = []
  page.on('download', (download) => downloads.push(download.suggestedFilename()))
  await page.getByRole('tab', { name: /^Changes/ }).click()
  const change = page.getByRole('tabpanel', { name: /Changes/ }).getByRole('article', { name: 'Set the tag to TK-01' })
  await change.getByRole('button', { name: 'Show on drawing' }).click()
  await expect(change.getByRole('button', { name: 'Accept', exact: true })).toBeEnabled()
  await takeTour(page)
  await expect(page.getByRole('dialog', { name: 'Your workspace' })).toBeVisible()
  await change.getByRole('button', { name: 'Accept', exact: true }).click({ force: true })
  await change.getByRole('button', { name: 'Reject proposal' }).click({ force: true })
  await page.getByRole('button', { name: 'Skip tour' }).click()
  await page.getByRole('tab', { name: 'Chat' }).click()
  await takeTour(page)
  // Each protected control is pressed on its own highlighted step: the card must stay and nothing may open or be called.
  await nextUntil(page, 'Run it again')
  await page.getByRole('button', { name: 'Run HAZOP pipeline', exact: true }).click({ force: true })
  await page.getByRole('button', { name: 'Run options' }).click({ force: true })
  await expect(page.getByRole('menu')).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: 'Run it again', exact: true })).toBeVisible()
  await nextUntil(page, 'More tools')
  await page.getByRole('button', { name: 'More', exact: true }).click({ force: true })
  await expect(page.getByRole('menu')).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: 'More tools', exact: true })).toBeVisible()
  await nextUntil(page, 'Open the worksheet')
  await page.getByRole('button', { name: /^HAZOP worksheet/ }).first().click({ force: true })
  await expect(page.getByRole('dialog', { name: 'HAZOP worksheet' })).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: 'Open the worksheet', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Skip tour' }).click()
  expect(protectedCalls(calls)).toEqual([])
  expect(downloads).toEqual([]) // Export is client-side, so a download is what its handler would leave behind
})

test('tapping the highlighted zoom point zooms the drawing and advances', async ({ page }) => {
  await openAnalysed(page, 820, 1180)
  await takeTour(page)
  await nextUntil(page, 'Pick a node')
  await page.locator('[data-tour="node-first"]').press('Enter')
  await nextThrough(page, ['Open the worksheet', 'Chat', 'Chat, Questions, Changes'])
  await expect(page.getByRole('dialog', { name: 'Follow the agent' })).toBeVisible()
  await page.locator('[data-tour="zoom-point"]').first().tap()
  await expect(page.getByRole('dialog', { name: 'Help mode is on' })).toBeVisible()
  await page.getByRole('button', { name: 'Turn off and finish' }).click()
  await page.getByRole('button', { name: 'Open chat' }).click()
  await page.getByRole('tab', { name: 'Chat' }).click()
  await page.getByRole('button', { name: /^Reasoning/ }).click()
  await expect(page.locator('[data-tour="zoom-point"]').first()).toHaveAttribute('aria-pressed', 'true')
})

test('at 480px the node chip is not under the card on the node step', async ({ page }) => {
  await openAnalysed(page, 480, 820)
  await takeTour(page)
  await nextUntil(page, 'Pick a node')
  const card = page.getByRole('dialog', { name: 'Pick a node' })
  await expect(card).toBeVisible()
  await expect.poll(async () => {
    const cardBox = await card.boundingBox()
    const chip = await page.locator('[data-tour="node-first"]').first().boundingBox()
    return !!cardBox && !!chip && inViewport(cardBox, 480, 820) && !overlaps(cardBox, chip)
  }).toBe(true)
})

test('the gem stays hidden while Questions or Changes is the visible tab', async ({ page }) => {
  await openAnalysed(page, 1180, 820, { gem: true })
  for (const tab of [/^Questions/, /^Changes/]) {
    await page.getByRole('tab', { name: tab }).click()
    await takeTour(page)
    await expect(page.getByRole('dialog', { name: 'Your workspace' })).toBeVisible()
    await expect(page.locator('sparrow-gem')).toHaveCount(0)
    await nextThrough(page, railSteps)
    await expect(page.getByRole('dialog', { name: 'Help and tour', exact: true })).toHaveCount(0) // wait for the step after the rail
    await expect(page.locator('.sp-tour-card')).toBeVisible()
    await expect(page.locator('sparrow-gem')).toHaveCount(0)
    await page.getByRole('button', { name: 'Skip tour' }).click()
  }
  await page.getByRole('tab', { name: 'Chat' }).click()
  await takeTour(page)
  await expect(page.locator('sparrow-gem')).toBeVisible()
})

test('a dialog that takes focus mid-tour on a narrow rail step keeps it', async ({ page }) => {
  await openAnalysed(page, 744, 1000)
  await takeTour(page)
  await expect(page.getByRole('dialog', { name: 'Your workspace' })).toBeVisible()
  await page.evaluate(() => {
    const dialog = document.createElement('div')
    dialog.setAttribute('role', 'dialog')
    const close = document.createElement('button')
    close.textContent = 'Close other dialog'
    dialog.append(close)
    document.body.append(dialog)
    close.focus()
  })
  await expect(page.locator('.sp-tour-layer')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Close other dialog' })).toBeFocused()
})
