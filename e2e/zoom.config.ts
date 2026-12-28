import { defineConfig } from '@playwright/test'

// The zoom check needs only the viewer: every /agent call is answered in the browser from the saved DG-004 job.
export default defineConfig({
  testDir: '.',
  testMatch: 'zoom.spec.ts',
  timeout: 120000,
  workers: 1,
  use: { baseURL: 'http://127.0.0.1:5173', browserName: 'chromium', viewport: { width: 1600, height: 1000 } },
  webServer: { command: 'npm run dev -- --host 127.0.0.1 --port 5173', url: 'http://127.0.0.1:5173', reuseExistingServer: true, timeout: 120000 },
})
