// Client for the extraction harness runner (agent/src/hazop_agent/harness_runner.py).
import { agentFetch, agentUrl } from './agentClient'

const AGENT_URL = agentUrl('/agent')

export type HarnessEvent =
  | { type: 'started'; runId: string }
  | { type: 'progress'; message: string; elapsedS: number; costUsd: number }
  | { type: 'result'; jobId: string; message: string }
  /** offerWorkflow: the viewer may offer the normal pipeline instead. */
  | { type: 'error'; message: string; offerWorkflow: boolean }

/** The saved status (`_public` in harness_runner.py). */
export interface HarnessRun {
  runId: string
  status: 'running' | 'done' | 'failed'
  startedAt: string
  elapsedS: number
  costUsd: number
  message: string
  jobId: string | null
}

export async function runHarness(pdf: ArrayBuffer, fileName: string, onEvent: (event: HarnessEvent) => void): Promise<void> {
  const params = new URLSearchParams({ fileName: fileName || 'document.pdf' })
  const response = await agentFetch(`${AGENT_URL}/harness/run?${params}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/pdf' },
    body: pdf,
  })
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null)
    throw Object.assign(new Error(body?.detail || `Harness request failed (${response.status})`), { status: response.status })
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffered = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffered += value
    const lines = buffered.split('\n')
    buffered = lines.pop() ?? ''
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as HarnessEvent)
  }
  if (buffered.trim()) onEvent(JSON.parse(buffered) as HarnessEvent)
}

export async function getHarnessRun(runId: string): Promise<HarnessRun> {
  const response = await agentFetch(`${AGENT_URL}/harness/runs/${encodeURIComponent(runId)}`)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(body?.detail || `Harness status request failed (${response.status})`)
  }
  return (await response.json()) as HarnessRun
}

/** Saved jobs an opened PDF belongs to (`match_pdf` in agent/src/hazop_agent/pipeline/jobs.py). */
export interface JobMatch {
  exact: string | null
  content: string | null
  sameName: { jobId: string; fileName: string }[]
}

export async function matchJobs(pdf: ArrayBuffer, fileName: string): Promise<JobMatch> {
  const params = new URLSearchParams({ fileName: fileName || 'document.pdf' })
  const response = await agentFetch(`${AGENT_URL}/jobs/match?${params}`, { method: 'POST', headers: { 'Content-Type': 'application/pdf' }, body: pdf })
  if (!response.ok) throw new Error(`Job match request failed (${response.status})`)
  return (await response.json()) as JobMatch
}
