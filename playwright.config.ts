import { defineConfig } from '@playwright/test'

// The specs in e2e/ mock the /agent API, so no backend is needed: only the built viewer
// (the dev server is far too slow to load for tests).
export default defineConfig({
  testDir: './e2e',
  use: { baseURL: 'http://127.0.0.1:5199' },
  webServer: { command: 'npm run build && npx vite preview --port 5199 --strictPort --host 127.0.0.1', url: 'http://127.0.0.1:5199', reuseExistingServer: true, timeout: 240_000 },
})
