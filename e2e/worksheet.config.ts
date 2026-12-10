import { defineConfig } from '@playwright/test'

// The worksheet check needs only the viewer: every /agent call is answered in the browser by worksheet.spec.ts.
// Serves the built app with `vite preview` (npm run build first: the dev server was too slow on a cold start), never the dev server.
// Run: npx playwright test -c e2e/worksheet.config.ts
export default defineConfig({
  testDir: '.',
  testMatch: 'worksheet.spec.ts',
  testIgnore: 'ui/**', // e2e/ui/worksheet.spec.ts has the same file name and belongs to `npm run e2e:ui`
  timeout: 120000, // the first page load of the built app can be slow
  workers: 1,
  use: { baseURL: 'http://127.0.0.1:5173', browserName: 'chromium', viewport: { width: 1600, height: 1000 } },
  webServer: { cwd: '..', command: 'npx vite preview --host 127.0.0.1 --port 5173 --strictPort', url: 'http://127.0.0.1:5173', reuseExistingServer: false, timeout: 120000 },
})
