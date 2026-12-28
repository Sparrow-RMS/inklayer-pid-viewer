import { defineConfig } from '@playwright/test'

// The 3D build animation's smoke test needs only the dev page (/dev-build.html, simulated run): no agent, nothing paid.
export default defineConfig({
  testDir: '.',
  testMatch: 'buildAnimation.spec.ts',
  workers: 1,
  reporter: 'list',
  use: { baseURL: 'http://127.0.0.1:5181', browserName: 'chromium', viewport: { width: 1280, height: 900 } },
  webServer: { command: 'npx vite --host 127.0.0.1 --port 5181 --strictPort', url: 'http://127.0.0.1:5181/dev-build.html', reuseExistingServer: true, timeout: 120000 },
})
