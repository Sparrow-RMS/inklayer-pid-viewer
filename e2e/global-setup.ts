// Rebuilds the e2e tmp root: imported DG-004 jobs, recorded replies and manifest.json
// (e2e/setup_fixtures.py, run with the agent server's own environment).
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { agentEnv, assertSafe, MANIFEST, PYTHON, REPO, SAVED_RUN, TMP } from './env'

export default function globalSetup() {
  assertSafe()
  fs.rmSync(TMP, { recursive: true, force: true })
  fs.mkdirSync(path.join(TMP, 'replies'), { recursive: true })
  fs.mkdirSync(path.join(TMP, 'jobs'), { recursive: true })
  const run = spawnSync(PYTHON, [path.join(REPO, 'e2e', 'setup_fixtures.py'), TMP, SAVED_RUN], {
    cwd: path.join(REPO, 'agent'),
    env: { ...process.env, ...agentEnv, PYTHONIOENCODING: 'utf-8' },
    encoding: 'utf-8',
  })
  process.stdout.write(`[e2e setup]\n${run.stdout}${run.stderr}`)
  if (run.status === 3) {
    fs.writeFileSync(MANIFEST, JSON.stringify({ skip: 'saved DG-004 harness run is absent' }))
    return
  }
  if (run.status !== 0) throw new Error(`e2e/setup_fixtures.py failed (exit ${run.status}): ${run.error ?? run.stderr}`)
}
