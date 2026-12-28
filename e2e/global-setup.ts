// Rebuilds the e2e tmp root: imported DG-004 jobs, recorded replies and manifest.json
// (e2e/setup_fixtures.py, run with the agent server's own environment).
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { ADMIN, agentEnv, AGENT_ORIGIN, assertSafe, MANIFEST, PYTHON, REPO, SAVED_RUN, STORAGE_STATE, TMP, VIEWER_ORIGIN } from './env'

export default async function globalSetup() {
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
  if (run.status !== 0 && run.status !== 3) throw new Error(`e2e/setup_fixtures.py failed (exit ${run.status}): ${run.error ?? run.stderr}`)
  if (run.status === 3) fs.writeFileSync(MANIFEST, JSON.stringify({ skip: 'saved DG-004 harness run is absent' }))
  await signInAdmin()
}

/** The same function `hazop-agent create-admin` calls (the CLI itself asks for the password on a terminal), then a real sign-in. */
async function signInAdmin() {
  const admin = spawnSync(PYTHON, ['-c', 'import sys; from hazop_agent.auth import create_admin; print(create_admin(sys.argv[1], sys.argv[2]))', ADMIN.email, ADMIN.password], {
    cwd: path.join(REPO, 'agent'),
    env: { ...process.env, ...agentEnv },
    encoding: 'utf-8',
  })
  if (admin.status !== 0) throw new Error(`create_admin failed (exit ${admin.status}): ${admin.error ?? admin.stderr}`)
  const response = await fetch(`${AGENT_ORIGIN}/agent/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(ADMIN) })
  if (!response.ok) throw new Error(`e2e admin sign-in failed (${response.status}): ${await response.text()}`)
  const { token, user } = await response.json()
  // The keys src/lib/agentClient.ts and authApi.ts keep the session under.
  const localStorage = [{ name: 'inklayer.session', value: token }, { name: 'inklayer.user', value: JSON.stringify(user) }]
  fs.writeFileSync(STORAGE_STATE, JSON.stringify({ cookies: [], origins: [{ origin: VIEWER_ORIGIN, localStorage }] }))
}
