import { expect, test } from '@playwright/test'
import { mockAgent } from './mockAgent'

test('dock never scrolls and the node list jumps the chat to that node', async ({ page }) => {
  await mockAgent(page, 'admin')
  await page.goto('/login')
  await page.getByLabel('Email').fill('someone@example.com')
  await page.getByLabel('Password', { exact: true }).fill('correct-password')
  await page.getByRole('button', { name: /^Sign in/ }).click()
  await page.getByRole('button', { name: /P&ID Viewer/ }).click()
  await page.getByText('plant.pdf').click()
  await page.getByRole('button', { name: /HAZOP worksheet/ }).waitFor()

  // The last button must end before the chat panel starts (nothing hidden behind it, no scrollbar).
  const last = await page.getByRole('button', { name: 'Export PDF' }).boundingBox()
  const chat = await page.locator('.chat-panel').boundingBox()
  expect(last!.x + last!.width).toBeLessThanOrEqual(chat!.x)

  await page.getByRole('button', { name: 'Jump to node in chat' }).click()
  await page.getByRole('menuitem').first().click()
  await expect(page.locator('[data-node-number="1"]')).toBeInViewport()
})
