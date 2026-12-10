import { expect, test, type Page } from '@playwright/test'
import { mockAgent, seedSession, type Role } from './mockAgent'

// The review loop by role, on the mock's harness job (`{ harness: true }`): Recent chip, answering, Send answers,
// Accept / Reject / Undo and the paid harness run. `calls` proves that nothing a role may not do was sent.
const DENIED = "Viewers/Members can't do this"
const HJOB = 'plant-0123456789ab-h1'
const sent = (calls: string[], suffix: string) => calls.filter((c) => c.startsWith('POST') && c.endsWith(suffix))

/** Signs in as `role` and opens the harness job from Recent; the sidebar starts on Questions. */
async function openHarnessJob(page: Page, role: Role) {
  const mock = await mockAgent(page, role, [], { harness: true })
  await seedSession(page, role)
  await page.goto('/viewer')
  const row = page.getByRole('button', { name: /harness\.pdf/ })
  await expect(row.getByText('Harness run', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /plant\.pdf/ }).getByText('Harness run')).toHaveCount(0) // only harness jobs carry the chip
  await row.click()
  await expect(page.getByRole('tab', { name: /^Questions/ })).toHaveAttribute('aria-selected', 'true')
  return mock
}

const send = (page: Page) => page.getByRole('button', { name: 'Send answers', exact: true })
const question = (page: Page) => page.getByRole('region', { name: 'Question i1' })
const card = (page: Page) => page.getByRole('tabpanel', { name: /Changes/ }).getByRole('article', { name: 'Set the tag to TK-01' })
const harnessItem = (page: Page) => page.getByRole('menuitem', { name: /Harness run \(paid\)/ })

test('viewer: reads the review but cannot answer, send, decide or start a harness run', async ({ page }) => {
  const { calls } = await openHarnessJob(page, 'viewer')
  await question(page).locator('summary').click()
  await expect(question(page).getByLabel('Answer to i1')).toHaveCount(0)
  await expect(question(page).getByRole('button', { name: 'Save answer' })).toHaveCount(0)
  await expect(send(page)).toBeDisabled()
  await expect(send(page)).toHaveAttribute('title', DENIED)

  await page.getByRole('tab', { name: /^Changes/ }).click()
  await expect(card(page)).toBeVisible()
  await expect(card(page).getByRole('button', { name: 'Show on drawing' })).toBeVisible()
  await card(page).getByRole('button', { name: 'Show on drawing' }).click()
  for (const name of ['Accept', 'Reject proposal', 'Undo']) await expect(card(page).getByRole('button', { name, exact: true })).toHaveCount(0)

  await page.getByRole('button', { name: 'Run options' }).click()
  await expect(harnessItem(page)).toBeDisabled()
  await expect(harnessItem(page)).toHaveAttribute('title', DENIED)

  expect(calls.filter((c) => c.startsWith('PUT') && c.includes(`/jobs/${HJOB}/review/items/`))).toEqual([])
  expect(sent(calls, `/jobs/${HJOB}/review/send`)).toEqual([])
  expect(calls.filter((c) => /\/review\/cards\/c1\/(accept|reject|undo)$/.test(c))).toEqual([])
  expect(sent(calls, '/harness/run')).toEqual([])
})

test('member: answers and decides, but Send answers and the harness run stay admin-only', async ({ page }) => {
  const { calls } = await openHarnessJob(page, 'member')
  await question(page).locator('summary').click()
  await question(page).getByLabel('Answer to i1').fill('TK-01')
  await question(page).getByRole('button', { name: 'Save answer' }).click()
  await expect(page.getByText('1 saved answer will be sent.')).toBeVisible()
  expect(calls).toContain(`PUT /agent/jobs/${HJOB}/review/items/i1`)
  await expect(send(page)).toBeDisabled() // a saved answer is waiting, and still a member cannot send it
  await expect(send(page)).toHaveAttribute('title', DENIED)

  await page.getByRole('tab', { name: /^Changes/ }).click()
  await card(page).getByRole('button', { name: 'Show on drawing' }).click()
  await card(page).getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(card(page).getByText('Accepted', { exact: true })).toBeVisible()
  await card(page).getByRole('button', { name: 'Undo', exact: true }).click()
  await expect(card(page).getByText('Pending', { exact: true })).toBeVisible()
  await card(page).getByRole('button', { name: 'Reject proposal', exact: true }).click()
  await expect(card(page).getByText('Rejected', { exact: true })).toBeVisible()
  for (const action of ['accept', 'undo', 'reject']) expect(calls).toContain(`POST /agent/jobs/${HJOB}/review/cards/c1/${action}`)

  await page.getByRole('button', { name: 'Run options' }).click()
  await expect(harnessItem(page)).toBeDisabled()
  await expect(harnessItem(page)).toHaveAttribute('title', DENIED)

  expect(sent(calls, `/jobs/${HJOB}/review/send`)).toEqual([])
  expect(sent(calls, '/harness/run')).toEqual([])
})

test('admin: answers, sends, decides and starts the harness run', async ({ page }) => {
  const { calls } = await openHarnessJob(page, 'admin')
  await question(page).locator('summary').click()
  await expect(send(page)).toBeDisabled() // nothing saved yet
  await question(page).getByLabel('Answer to i1').fill('TK-01')
  await question(page).getByRole('button', { name: 'Save answer' }).click()
  await expect(send(page)).toBeEnabled()
  await expect(send(page)).not.toHaveAttribute('title', DENIED)
  await send(page).click()
  await expect.poll(() => sent(calls, `/jobs/${HJOB}/review/send`).length).toBe(1) // the mock keeps the item a draft, so the bar's text does not change

  await page.getByRole('tab', { name: /^Changes/ }).click()
  await card(page).getByRole('button', { name: 'Show on drawing' }).click()
  await card(page).getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(card(page).getByText('Accepted', { exact: true })).toBeVisible()
  await card(page).getByRole('button', { name: 'Undo', exact: true }).click()
  await expect(card(page).getByText('Pending', { exact: true })).toBeVisible()
  await card(page).getByRole('button', { name: 'Reject proposal', exact: true }).click()
  await expect(card(page).getByText('Rejected', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Run options' }).click()
  await expect(harnessItem(page)).toBeEnabled()
  await expect(harnessItem(page)).not.toHaveAttribute('title', /.+/)
  await harnessItem(page).click()
  await expect.poll(() => sent(calls, '/harness/run').length).toBe(1)
})
