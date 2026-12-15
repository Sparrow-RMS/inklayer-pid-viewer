// Screenshots of every page a test used, saved after the test to .lavish/shots/<case numbers>-<n>.png.
import { test, type Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'

const used = new Set<Page>()
export const track = (p: Page) => { used.add(p); return p }
export const slugOf = (title: string) => (title.match(/^(?:cases? )?([\d ,andto]+):/)?.[1].match(/\d+/g) ?? [title.replace(/\W+/g, '-').slice(0, 30)]).join('-')

// Called at the top of each spec file: a hook registered at import time would only reach the first file.
export const registerShots = () => test.afterEach(async ({}, info) => {
  mkdirSync('.lavish/shots', { recursive: true })
  let i = 1
  for (const p of used) { if (!p.isClosed()) await p.screenshot({ path: `.lavish/shots/${slugOf(info.title)}-${i++}.png` }).catch(() => {}) }
  used.clear()
})
