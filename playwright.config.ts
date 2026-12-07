import { defineConfig } from '@playwright/test'
import { agentEnv, assertSafe, PYTHON, REPO } from './e2e/env'

// Before any server starts: Playwright launches webServers before globalSetup runs.
assertSafe()

export default defineConfig({
  testDir: './e2e',
  timeout: 60000,
  workers: 1,
  globalSetup: './e2e/global-setup.ts',
  use: { baseURL: 'http://127.0.0.1:5173', browserName: 'chromium' },
  webServer: [
    {
      command: `"${PYTHON}" -m hazop_agent.cli serve`,
      cwd: `${REPO}/agent`,
      env: agentEnv,
      port: 4002,
      reuseExistingServer: false,
      timeout: 60000,
    },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5173', url: 'http://127.0.0.1:5173', reuseExistingServer: false, timeout: 60000 },
  ],
})
