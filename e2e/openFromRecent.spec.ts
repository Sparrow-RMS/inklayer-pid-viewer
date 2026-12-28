import { createHash } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { mockAgent, PDF, seedSession } from './mockAgent'

// The locked rule: a drawing opened from Recent is never swapped for another job and never runs the match,
// even when a harness run or job is remembered for the same PDF.
const HJOB = 'plant-0123456789ab-h1'
const PDF_ID = `plant-${createHash('sha256').update(PDF).digest('hex').slice(0, 12)}` // what studyIdFor gives plant.pdf's bytes

test('a drawing opened from Recent does not match, swap jobs or follow a remembered harness run', async ({ page }) => {
  const { calls } = await mockAgent(page, 'admin', [], { harness: true })
  await seedSession(page, 'admin')
  await page.addInitScript(([run, job, pdfId]) => {
    localStorage.setItem(`harnessRun:${pdfId}`, run) // the mock says this run finished as HJOB
    localStorage.setItem(`harnessJob:${pdfId}`, job)
  }, ['run-1', HJOB, PDF_ID])
  await page.goto('/viewer')
  await page.getByRole('button', { name: /plant\.pdf/ }).click()
  await expect(page.locator('.pdfViewer .page[data-page-number="1"][data-loaded]')).toBeVisible({ timeout: 20_000 }) // the PDF render is slow when many workers share the machine
  await page.waitForTimeout(1000) // a swap would need a poll and two requests more
  expect(calls.filter((c) => c.includes('/jobs/match'))).toEqual([])
  expect(calls.filter((c) => c.includes(HJOB) || c.includes('/harness/runs/'))).toEqual([]) // plant.pdf's own job stays the open one
})
