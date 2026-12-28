// The e2e suite's paths and the agent server's environment, shared by live.config.ts,
// global-setup.ts and the specs. Everything the server writes goes under one fixed tmp root,
// never under data/ (the team's real work).
import fs from 'node:fs'
import path from 'node:path'

export const REPO = path.resolve(import.meta.dirname, '..')
export const TMP = path.join(REPO, '.e2e-tmp')
export const DATA = path.join(REPO, 'data')
export const PYTHON = path.join(REPO, 'agent', '.venv', 'Scripts', 'python.exe')
export const SAVED_RUN = path.join(DATA, 'eval', 'HW037-350-E-PR-DG-004', 'runs', 'B-20261130T055040Z')
export const RUN_COPY = path.join(TMP, 'run', 'B-20261130T055040Z')
export const JOBS = path.join(TMP, 'jobs')
export const REPLIES = path.join(TMP, 'replies')
export const MANIFEST = path.join(TMP, 'manifest.json')
// The admin global-setup creates in the tmp database, and the signed-in browser state the live specs start from.
export const ADMIN = { email: 'e2e-admin@example.com', password: 'e2e-admin-password' }
export const STORAGE_STATE = path.join(TMP, 'admin-session.json')
export const VIEWER_ORIGIN = 'http://127.0.0.1:5173'
export const AGENT_ORIGIN = 'http://127.0.0.1:4002'
export const FAKE_HARNESS = path.join(REPO, 'agent', 'tests', 'fixtures', 'fake_harness.py')

export const agentEnv: Record<string, string> = {
  PIPELINE_JOBS_DIR: JOBS,
  HAZOP_DB: path.join(JOBS, 'hazop.sqlite3'),
  OPENAI_API_KEY: '',
  GRASIM_BASE_URL: '', // the suite signs in with our own accounts, whatever agent/.env says
  REVIEW_REPLAY_DIR: REPLIES,
  // harness_runner splits this on spaces (checked in assertSafe).
  HARNESS_COMMAND: [PYTHON, FAKE_HARNESS, RUN_COPY, '0'].join(' '),
}

const inside = (child: string, parent: string) => {
  const rel = path.relative(parent.toLowerCase(), path.resolve(child).toLowerCase())
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel))
}

/** Throws unless every path the server writes to is outside data/ and HARNESS_COMMAND splits cleanly. */
export function assertSafe() {
  if (REPO.includes(' '))
    throw new Error(`e2e: the repo path "${REPO}" contains a space; HARNESS_COMMAND is split on spaces, so the harness stub cannot start. Move the repo to a path without spaces.`)
  for (const p of [TMP, JOBS, agentEnv.HAZOP_DB, REPLIES, RUN_COPY])
    if (inside(p, DATA)) throw new Error(`e2e: ${p} is inside data/; refusing to run`)
  if (!inside(TMP, REPO) || path.basename(TMP) !== '.e2e-tmp') throw new Error(`e2e: unexpected tmp root ${TMP}`)
}

export interface Manifest {
  /** Set when the saved run is absent: every scenario skips. */
  skip?: string
  jobA: string
  jobB: string
  jobDone: string
  pdfPath: string
  pdfStudyId: string
  /** Pipeline entity ids the scenario-1 rectangle selects, and that rectangle (page fractions). */
  commentEntityIds: string[]
  commentRect: { x: number; y: number; width: number; height: number }
}

export const manifest = (): Manifest => JSON.parse(fs.readFileSync(MANIFEST, 'utf-8'))
