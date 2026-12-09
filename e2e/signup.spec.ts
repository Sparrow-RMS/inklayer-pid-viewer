import { expect, test } from '@playwright/test'
import { mockAgent } from './mockAgent'

test('signup: valid invite shows the fixed email and role, then goes to /login', async ({ page }) => {
  await mockAgent(page, 'member')
  await page.goto('/signup?token=good')
  await expect(page.getByLabel('Email')).toHaveValue('new@example.com')
  await expect(page.getByLabel('Email')).toHaveAttribute('readonly', '')
  await expect(page.getByText('Member', { exact: true })).toBeVisible()
  await page.getByLabel('Name').fill('New Person')
  await page.getByLabel('Password', { exact: true }).fill('long-enough-password')
  await page.getByRole('button', { name: /Create account/ }).click()
  await expect(page).toHaveURL(/\/login/)
})

test('signup: an unusable invite asks for a new one', async ({ page }) => {
  await mockAgent(page, 'member')
  await page.goto('/signup?token=bad')
  await expect(page.getByRole('alert')).toContainText('Ask your admin for a new invite')
})
