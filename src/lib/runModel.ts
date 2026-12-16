// One list of run events for the processing card: the log, the counters and the drawing map all read it.
// Pure: parseRunEvent turns a raw stream event (agent/src/hazop_agent/server.py, see revamp-notes/run-events.md)
// into a RunEvent stamped with the client's arrival time; summarize reduces the list. A counter with no
// source in the stream is undefined (never estimated); the card hides it.

export type RunStage = 'step1' | 'network' | 'step2' | 'sheet' | 'step3' | 'consolidate'
export const RUN_STAGES: RunStage[] = ['step1', 'network', 'step2', 'sheet', 'step3', 'consolidate']

export interface RunMetrics {
  page?: number
  tiles?: number
  textItems?: number
  vectorSegments?: number
  tile?: { id: string; entities: number }
  processes?: number
  interlocks?: number
  // Only on the result event (the run's final totals, as the chat reports them).
  entities?: number
  linesTraced?: number
  nodes?: number
  errors?: number
  warnings?: number
}

export interface RunEvent {
  /** Arrival time on the client, ms since epoch (the stream carries no timestamps). */
  time: number
  /** The pipeline step the event belongs to; null when the stream line does not say (chunk lines, queue and run events). */
  stage: RunStage | null
  tag: string
  text: string
  warn?: boolean
  metrics?: RunMetrics
  /** Set on 'step' events: how the step ended. */
  stepStatus?: string
  /** Set on the final 'result' / 'error' events. */
  end?: 'result' | 'error'
}

const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined)
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === 'object' ? (v as Record<string, unknown>) : {})
const isStage = (s: unknown): s is RunStage => RUN_STAGES.includes(s as RunStage)

/** Mirrors describe_progress in agent/src/hazop_agent/cli.py: one regex per message shape. */
const LINES: { re: RegExp; stage: RunStage | null; tag: string; metrics: (m: RegExpExecArray) => RunMetrics }[] = [
  { re: /^\[step1\] page (\d+): (\d+) tiles, (\d+) text items, (\d+) vector segments/, stage: 'step1', tag: 'step1', metrics: (m) => ({ page: +m[1], tiles: +m[2], textItems: +m[3], vectorSegments: +m[4] }) },
  { re: /^(p\d+-tile-\d+-\d+): (\d+) entities$/, stage: 'step1', tag: 'tile', metrics: (m) => ({ tile: { id: m[1], entities: +m[2] } }) },
  { re: /^\[step2\] page (\d+): classifying (\d+) entities/, stage: 'step2', tag: 'step2', metrics: (m) => ({ page: +m[1] }) },
  { re: /^-> (\d+) processes proposed/, stage: 'step2', tag: 'found', metrics: (m) => ({ processes: +m[1] }) },
  { re: /^\[sheet\] page (\d+):/, stage: 'sheet', tag: 'sheet', metrics: (m) => ({ page: +m[1] }) },
  { re: /^-> (\d+) C&E rows/, stage: 'sheet', tag: 'found', metrics: (m) => ({ interlocks: +m[1] }) },
  { re: /^\[step3\] page (\d+):/, stage: 'step3', tag: 'step3', metrics: (m) => ({ page: +m[1] }) },
  { re: /^-> \d+ nodes (proposed|after repair)/, stage: 'step3', tag: 'found', metrics: () => ({}) },
  { re: /^\[consolidate\] page (\d+):/, stage: 'consolidate', tag: 'consolidate', metrics: (m) => ({ page: +m[1] }) },
  { re: /^chunk \d+: \d+ answers/, stage: null, tag: 'chunk', metrics: () => ({}) },
]

const FAILED: [RegExp, RunStage][] = [[/^Step 1:/, 'step1'], [/^Step 2:/, 'step2'], [/^The C&E table/, 'sheet'], [/^Step 3:/, 'step3'], [/^Some nodes could not be merged/, 'consolidate']]

function parseProgress(message: string, time: number): RunEvent {
  const text = message.trim()
  if (text.startsWith('!')) {
    const body = text.slice(1).trim()
    return { time, stage: FAILED.find(([re]) => re.test(body))?.[1] ?? null, tag: 'warn', text: body, warn: true }
  }
  for (const line of LINES) {
    const m = line.re.exec(text)
    if (m) return { time, stage: line.stage, tag: line.tag, text: text.replace(/^\[\w+\]\s*/, '').replace(/^->\s*/, ''), metrics: line.metrics(m) }
  }
  return { time, stage: null, tag: 'log', text }
}

/** The final totals of the result event: summaries (per step, from the graph state) and validation (Step 7 counts, what the chat reports). */
function parseResult(raw: Record<string, unknown>, time: number): RunEvent {
  const s = obj(raw.summaries)
  const pages = Array.isArray(raw.validation) ? raw.validation.map((p) => obj(obj(p).counts)) : []
  const sum = (key: string) => (pages.length && pages.every((c) => num(c[key]) !== undefined) ? pages.reduce((n, c) => n + (c[key] as number), 0) : undefined)
  const metrics: RunMetrics = {
    entities: num(obj(s.step1).entities),
    linesTraced: num(obj(s.network).pipes),
    processes: num(obj(s.step2).processes),
    interlocks: num(obj(s.sheet).interlocks),
    nodes: num(obj(raw.consolidated ? s.consolidate : s.step3).nodes),
    errors: sum('error'),
    warnings: sum('warning'),
  }
  for (const k of Object.keys(metrics) as (keyof RunMetrics)[]) if (metrics[k] === undefined) delete metrics[k]
  return { time, stage: null, tag: 'result', text: 'Run finished', metrics, end: 'result' }
}

/** A raw stream event as a RunEvent, or null for one the card has nothing to say about. */
export function parseRunEvent(raw: unknown, now: number): RunEvent | null {
  const e = obj(raw)
  switch (e.type) {
    case 'queued': return { time: now, stage: null, tag: 'run', text: num(e.ahead) ? `Queued, ${e.ahead} ahead` : 'Queued' }
    case 'started': return { time: now, stage: null, tag: 'run', text: 'Run started' }
    case 'run': return { time: now, stage: null, tag: 'run', text: e.cached ? 'Replaying saved nodes' : 'Reading the drawing' }
    case 'progress': return typeof e.message === 'string' ? parseProgress(e.message, now) : null
    case 'step': return isStage(e.step) ? { time: now, stage: e.step, tag: 'step', text: `${e.step} ${String(e.status)}`, stepStatus: String(e.status) } : null
    case 'result': return parseResult(e, now)
    case 'error': return { time: now, stage: null, tag: 'error', text: String(e.message ?? ''), warn: true, end: 'error' }
    default: return null
  }
}

export type StageStatus = 'pending' | 'active' | 'done' | 'failed'

export interface StageSummary {
  stage: RunStage
  status: StageStatus
  /** The step was not recomputed (cached or replayed). */
  reused: boolean
  startedAt?: number
  endedAt?: number
  durationMs?: number
}

export interface RunCounters {
  /** Pages that reported (from the step 1 page lines). */
  pages?: number
  tilesRead?: number
  tilesTotal?: number
  textItems?: number
  vectorSegments?: number
  /** While running: the sum of the tile lines (a tile overlap counts twice); the final merged total once the result is in. */
  entities?: number
  entitiesFinal?: boolean
  /** Result only: the traced pipes (network totals). */
  linesTraced?: number
  processes?: number
  /** C&E rows. */
  interlocks?: number
  /** Result only. */
  nodes?: number
  /** Result only, from the node-rule checks (what the chat reports). */
  errors?: number
  warnings?: number
}

export interface RunSummary {
  phase: 'running' | 'done' | 'failed'
  stages: StageSummary[]
  counters: RunCounters
  /** Tile id -> entities read in it. */
  tileMap: Record<string, number>
  /** Events flagged warn (failure lines and the error), oldest first. */
  warnings: RunEvent[]
}

const total = (events: RunEvent[], key: 'tiles' | 'textItems' | 'vectorSegments' | 'processes' | 'interlocks') => {
  const seen = events.map((e) => e.metrics?.[key]).filter((v): v is number => v !== undefined)
  return seen.length ? seen.reduce((a, b) => a + b, 0) : undefined
}

/** `consolidating`: the run reduces nodes, so the consolidate stage is expected (also assumed once it reports). */
export function summarize(events: RunEvent[], consolidating = false): RunSummary {
  const result = events.find((e) => e.end === 'result')
  const failed = events.some((e) => e.end === 'error')
  const phase = failed ? 'failed' : result ? 'done' : 'running'
  const inScope = (s: RunStage) => s !== 'consolidate' || consolidating || events.some((e) => e.stage === 'consolidate')

  const stages: StageSummary[] = []
  let activeSet = false
  let previousEnd = events[0]?.time
  for (const stage of RUN_STAGES) {
    const mine = events.filter((e) => e.stage === stage)
    const stepEvent = mine.find((e) => e.tag === 'step')
    const first = mine.find((e) => e.tag !== 'step')
    const reused = !!stepEvent && stepEvent.stepStatus !== 'computed'
    let status: StageStatus = 'pending'
    let endedAt = stepEvent?.time
    if (stepEvent) status = 'done'
    else if (phase === 'done' && inScope(stage)) { status = 'done'; endedAt = result?.time }
    else if (inScope(stage) && !activeSet && phase !== 'done') { status = phase === 'failed' ? 'failed' : 'active'; activeSet = true }
    // A step with no progress lines (network, cached steps) is timed from the end of the step before it.
    const startedAt = status === 'pending' ? undefined : first?.time ?? previousEnd
    if (endedAt !== undefined) previousEnd = endedAt
    stages.push({ stage, status, reused, startedAt, endedAt, durationMs: startedAt !== undefined && endedAt !== undefined ? Math.max(0, endedAt - startedAt) : undefined })
  }

  const tileEvents = events.filter((e) => e.metrics?.tile)
  const tileMap: Record<string, number> = {}
  for (const e of tileEvents) tileMap[e.metrics!.tile!.id] = e.metrics!.tile!.entities
  const tileSum = tileEvents.length ? Object.values(tileMap).reduce((a, b) => a + b, 0) : undefined
  const pages = events.filter((e) => e.stage === 'step1' && e.metrics?.tiles !== undefined).length
  const final = result?.metrics ?? {}

  const counters: RunCounters = {
    pages: pages || undefined,
    tilesRead: tileEvents.length || undefined,
    tilesTotal: total(events, 'tiles'),
    textItems: total(events, 'textItems'),
    vectorSegments: total(events, 'vectorSegments'),
    entities: final.entities ?? tileSum,
    entitiesFinal: final.entities !== undefined,
    linesTraced: final.linesTraced,
    processes: final.processes ?? total(events, 'processes'),
    interlocks: final.interlocks ?? total(events, 'interlocks'),
    nodes: final.nodes,
    errors: final.errors,
    warnings: final.warnings,
  }
  return { phase, stages, counters, tileMap, warnings: events.filter((e) => e.warn) }
}
