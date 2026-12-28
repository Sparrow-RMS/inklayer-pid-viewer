import { defineConfig } from '@playwright/test'

// Live run against a local agent (:4092) and viewer (:5193) on a throwaway data folder.
// Never fall back to the repo's real data folder: the helpers create operators and migrate accounts.
if (!process.env.LIVE_DATA_DIR || !process.env.SEED_JSON) throw new Error('Run e2e-live/run-all.sh: it sets LIVE_DATA_DIR and SEED_JSON')

export default defineConfig({
  testDir: './e2e-live',
  workers: 1,
  timeout: 150_000,
  reporter: [['list'], ['json', { outputFile: '.lavish/hand-test-results.raw.json' }]],
  use: { baseURL: 'http://127.0.0.1:5193', actionTimeout: 10_000 },
})
