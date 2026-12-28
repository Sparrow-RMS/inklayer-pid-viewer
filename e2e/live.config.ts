import { defineConfig } from '@playwright/test'
import { agentEnv, assertSafe, PYTHON, REPO, STORAGE_STATE } from './env'

// Before any server starts: Playwright launches webServers before globalSetup runs.
assertSafe()

// Pending a port to the bots shell: review.spec and scenarios.spec still target the old UI and are not run.
// Needs the real agent and a copy of the saved DG-004 run: run `npm run e2e` (or `npm run e2e:fast`).
export default defineConfig({
  testDir: '.',
  testMatch: ['review.spec.ts', 'scenarios.spec.ts'], // the other specs in e2e/ are bots' mock specs or have their own config
  timeout: 60000,
  workers: 1,
  globalSetup: './global-setup.ts',
  use: { baseURL: 'http://127.0.0.1:5173', browserName: 'chromium', storageState: STORAGE_STATE },
  webServer: [
    {
      command: `"${PYTHON}" -m hazop_agent.cli serve`,
      cwd: `${REPO}/agent`,
      env: agentEnv,
      port: 4002,
      reuseExistingServer: false,
      timeout: 60000,
    },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5173', cwd: REPO, url: 'http://127.0.0.1:5173', reuseExistingServer: false, timeout: 60000 },
  ],
})
