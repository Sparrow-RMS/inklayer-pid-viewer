import { defineConfig } from '@playwright/test'

// UI checks for the redesign. Every /agent call is answered in the browser (fixture.ts), so no agent server
// and nothing in data/ is needed. Serves the built app with `vite preview`: run `npm run build` first.
// Run: npm run e2e:ui   (a spec name after `--` runs one file, e.g. npm run e2e:ui -- sidebar)
export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.ts',
  timeout: 120000, // the first page load of the built app can be slow
  workers: 1,
  reporter: 'list', // the default html reporter would serve a report and wait after a failure
  expect: { timeout: 10000 },
  use: { baseURL: 'http://127.0.0.1:5173', browserName: 'chromium', viewport: { width: 1600, height: 1000 }, actionTimeout: 10000 }, // a missing button fails in 10 s, not at the test timeout
  webServer: { cwd: '../..', command: 'npx vite preview --host 127.0.0.1 --port 5173 --strictPort', url: 'http://127.0.0.1:5173', reuseExistingServer: false, timeout: 120000 },
})
