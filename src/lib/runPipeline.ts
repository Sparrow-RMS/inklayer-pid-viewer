// Client for the LangGraph agent's HTTP endpoint (agent/src/hazop_agent/server.py,
// `uv run hazop-agent serve`). Uploads the open PDF; a fresh run waits its turn in the
// agent's queue (run_queue.py), then runs step 1 → 2 → 3 (and consolidation when maxNodes
// is set), streaming progress back as newline-delimited JSON until the final nodes
// document arrives. The run belongs to the agent, not to this request: if the connection
// drops, the stream is picked up again from /agent/runs/{runId}/events.

import { agentError, agentFetch, agentUrl } from './agentClient'

const AGENT_RUN_URL = import.meta.env.VITE_AGENT_RUN_URL || agentUrl('/agent/run')

export interface ValidationFinding {
  check: string
  severity: 'error' | 'warning' | 'info'
  detail: string
  source: string
}

export interface PageValidation {
  pageIndex: number
  counts: { error: number; warning: number; info: number }
  findings: ValidationFinding[]
}

export type PipelineEvent =
  /** A fresh run waits its turn; ahead = the organisation's own runs before it. */
  | { type: 'queued'; runId: string; jobId: string; ahead: number }
  /** Its turn came. */
  | { type: 'started'; runId: string }
  /** First event of the run itself: cached = this drawing's nodes are already on disk. */
  | { type: 'run'; jobId: string; cached: boolean }
  | { type: 'progress'; message: string }
  | { type: 'step'; step: string; status: 'computed' | 'replayed' | 'cached' }
  | {
      type: 'result'
      jobId: string
      fileName: string
      consolidated: boolean
      // Same shape as step3.json / step3-consolidated.json.
      document: unknown
      issues: { step: string; page?: number; problem: string }[]
      /** Step 7 of the node rules, for the rules-based breakdown. */
      validation: PageValidation[]
    }
  | { type: 'error'; message: string }

const RECONNECTS = 5
const RECONNECT_DELAY_MS = 2000

/** Reads an NDJSON body, passing each event on; false if the connection broke before it ended. */
async function readEvents(body: NonNullable<Response['body']>, onEvent: (event: PipelineEvent) => void): Promise<boolean> {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader()
  let buffered = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffered += value
      const lines = buffered.split('\n')
      buffered = lines.pop() ?? ''
      for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as PipelineEvent)
    }
  } catch {
    return false
  }
  if (buffered.trim()) onEvent(JSON.parse(buffered) as PipelineEvent)
  return true
}

export async function runPipeline(
  pdf: ArrayBuffer,
  fileName: string,
  maxNodes: number | null,
  onEvent: (event: PipelineEvent) => void,
): Promise<void> {
  const params = new URLSearchParams({ fileName: fileName || 'document.pdf' })
  if (maxNodes) params.set('maxNodes', String(maxNodes))

  const response = await agentFetch(`${AGENT_RUN_URL}?${params}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/pdf' },
    body: pdf,
  })
  if (!response.ok || !response.body) {
    throw new Error(await agentError(response, 'Pipeline request failed'))
  }

  // Following the run again replays its events from the start: skip the ones already passed on.
  let runId: string | null = null
  let seen = 0
  let ended = false
  const track = (event: PipelineEvent) => {
    if (event.type === 'queued') runId = event.runId
    if (event.type === 'result' || event.type === 'error') ended = true
    seen += 1
    onEvent(event)
  }
  await readEvents(response.body, track)

  for (let attempt = 1; !ended && runId && attempt <= RECONNECTS; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, RECONNECT_DELAY_MS))
    const again = await agentFetch(agentUrl(`/agent/runs/${encodeURIComponent(runId)}/events`)).catch(() => null)
    if (!again?.ok || !again.body) continue
    let replayed = 0
    const before = seen
    await readEvents(again.body, (event) => {
      replayed += 1
      if (replayed > before) track(event)
    })
  }
}

const SEVERITY_ORDER = ['error', 'warning', 'info'] as const

/** The Step 7 report as chat text: counts first, then findings, errors first. */
export function formatValidation(pages: PageValidation[]): string {
  const lines: string[] = []
  for (const page of pages) {
    const { error, warning, info } = page.counts
    lines.push(`Node-rules validation, page ${page.pageIndex + 1}: ${error} error${error === 1 ? '' : 's'}, ${warning} warning${warning === 1 ? '' : 's'}, ${info} note${info === 1 ? '' : 's'}.`)
    for (const severity of SEVERITY_ORDER) {
      for (const f of page.findings.filter((x) => x.severity === severity)) {
        lines.push(`• [${severity}] ${f.check}: ${f.detail}`)
      }
    }
  }
  return lines.join('\n')
}
