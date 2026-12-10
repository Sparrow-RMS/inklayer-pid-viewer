import type { Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'

const ROOT = path.resolve(import.meta.dirname, '../../docs/ui-screenshots')
// task -> (name -> NN). A name gets its number the first time it is shot in this run, so the light and dark
// shots of one scene share it.
const numbers = new Map<string, Map<string, number>>()

/** Saves docs/ui-screenshots/<task>/<NN>-<name>-<theme>.png. The theme is data-theme on <html>, else the emulated colour scheme. */
export async function shot(page: Page, task: string, name: string) {
  const theme = await page.evaluate(() => document.documentElement.dataset.theme ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
  await page.waitForTimeout(300) // let the 120 ms colour transitions finish after a theme switch and the PDF page paint
  const seen = numbers.get(task) ?? numbers.set(task, new Map()).get(task)!
  if (!seen.has(name)) seen.set(name, seen.size + 1)
  const dir = path.join(ROOT, task)
  fs.mkdirSync(dir, { recursive: true })
  await page.screenshot({ path: path.join(dir, `${String(seen.get(name)).padStart(2, '0')}-${name}-${theme}.png`) })
}
