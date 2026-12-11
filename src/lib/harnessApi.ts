// Client for the extraction harness runner (agent/src/hazop_agent/harness_runner.py).
import { agentFetch, agentUrl } from './agentClient'

const AGENT_URL = agentUrl('/agent')

export type HarnessBox = [number, number, number, number]
/** Who made a step or zoom. Optional: traces from before sub-agents were attributed lack them. */
interface HarnessOrigin {
  /** = order. */
  seq?: number
  /** 'main', or one key per sub-agent ('a1', 'a2'...). */
  agentKey?: string
  /** A sub-agent event: the main-agent start step that owns the sub-agent (null until known; it may change as its evidence grows). */
  parentId?: string | null
  /** The sub-agent's region name once resolved. */
  agentName?: string | null
}
/** One heading of the agent's own account of what it is doing (`TraceEvents` in harness_runner.py). */
export interface HarnessStep extends HarnessOrigin {
  type: 'step'
  id: string
  /** Position in the run's timeline, shared by steps and zooms. */
  order: number
  heading: string
  text: string
  source: 'reasoning' | 'text' | 'region'
  agent: string
  /** An agent text message: the chat gets one folded bubble for it too. */
  notable: boolean
  box?: HarnessBox
  /** A region-start step carries the region's name. */
  regionName?: string | null
  elapsedS: number
}
/** One crop the agent rendered: `box` is page fractions, `image` a PNG in the run's scratch folder. */
export interface HarnessZoom extends HarnessOrigin {
  type: 'zoom'
  id: string
  order: number
  box: HarnessBox
  /** The same crop as [x, y, w, h] page fractions, with its 0-based page: what the viewer zooms to. */
  bbox: HarnessBox
  page: number
  dpi: number | null
  image: string | null
  label: string
  region: string | null
  agent: string
  elapsedS: number
}

export type HarnessEvent =
  | { type: 'started'; runId: string }
  | { type: 'progress'; message: string; elapsedS: number; costUsd: number }
  | HarnessStep
  | HarnessZoom
  | { type: 'result'; jobId: string; message: string; /** The agent's final message. */ answer?: string }
  /** The run was stopped (POST /harness/runs/{id}/cancel): the last event of the stream. */
  | { type: 'cancelled'; runId: string }
  /** offerWorkflow: the viewer may offer the normal pipeline instead. */
  | { type: 'error'; message: string; offerWorkflow: boolean }

/** The saved status (`_public` in harness_runner.py). */
export interface HarnessRun {
  runId: string
  status: 'running' | 'done' | 'failed' | 'cancelled'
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

/** The run's recorded steps and zooms again (`GET /harness/runs/{id}/trace`), for rebuilding a view after a reload. */
export interface HarnessTrace {
  events: (HarnessStep | HarnessZoom)[]
  status: 'running' | 'done' | 'failed' | 'cancelled'
  answer: string
  elapsedS: number
  costUsd: number
}
export async function getHarnessTrace(runId: string): Promise<HarnessTrace> {
  const response = await agentFetch(`${AGENT_URL}/harness/runs/${encodeURIComponent(runId)}/trace`)
  if (!response.ok) throw new Error(`Harness trace request failed (${response.status})`)
  return await response.json()
}

/** Stops a running harness run (admin only); the run keeps its trace. */
export async function cancelHarnessRun(runId: string): Promise<{ status: string }> {
  const response = await agentFetch(`${AGENT_URL}/harness/runs/${encodeURIComponent(runId)}/cancel`, { method: 'POST' })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(body?.detail || `Stopping the harness run failed (${response.status})`)
  }
  return await response.json()
}

/** A crop of the run as a blob URL (the request carries the sign-in token, so a plain <img src> can't). The caller revokes it. */
export async function harnessImage(runId: string, name: string): Promise<string> {
  const response = await agentFetch(`${AGENT_URL}/harness/runs/${encodeURIComponent(runId)}/files/${encodeURIComponent(name)}`)
  if (!response.ok) throw new Error(`Harness image request failed (${response.status})`)
  return URL.createObjectURL(new Blob([await response.blob()], { type: 'image/png' })) // never the server's type: it is shown as an image only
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
