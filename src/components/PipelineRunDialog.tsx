import { useEffect, useRef, useState, type ReactNode } from 'react'
import Spinner from '../design/Spinner'
import { backdropClose } from '../lib/backdropClose'
import HarnessBody, { harnessLog, harnessSummary, type HarnessView } from './HarnessBody'
import { plural } from '../lib/reasoningTimeline'
import { progressFor, siteStage } from '../lib/constructionProgress'
import { summarize, type RunCounters, type RunEvent, type RunStage, type RunSummary, type StageStatus } from '../lib/runModel'
import BuildAnimation, { type StageIndex } from './BuildAnimation/BuildAnimation'
import { caption, STAGE_NAMES, type BuildStatus } from './BuildAnimation/progressModel'
import { useShownStage } from './BuildAnimation/shownStage'
import './PipelineRunDialog.css'

/** The 3D model built alongside the run (plant3dApi events): its reasoning notes, and only the figures the stream gives. */
export interface Plant3dProgress {
  status: 'running' | 'done' | 'failed'
  /** The model's reasoning summary, in order. */
  thoughts: string[]
  /** Characters of the model written so far (the stream has no total). */
  chars?: number
  error?: string
}

export type RunPhase = 'running' | 'done' | 'failed' | 'stopped'

export interface PipelineRun {
  open: boolean
  phase: RunPhase
  startedAt: number
  finishedAt?: number
  /** Every stream event, oldest first (runModel.parseRunEvent): the log, counters and map all read this one list. */
  events: RunEvent[]
  error?: string
  consolidating: boolean
  /** The drawing being analysed. */
  fileName?: string
  runId?: string
  /** Followed after a reload, from the upload screen: no drawing is open to paint on; events replay at once, so stage times mean nothing. */
  followed?: boolean
  /** Waiting its turn: the organisation's runs ahead. Unset once it starts. */
  queued?: number
  /** The drawing's first page (a data URL), shown under the map when the viewer has the PDF. */
  preview?: string
}

// Kept as a constant: the promo panel that showed it was removed from the processing card (item f).
export const RUN_PROMO_TEXT = 'Sparrow traces whole pipe runs and marks each HAZOP node directly on your drawing.'

const STAGES: { key: RunStage; label: string; detail: string; counters: [string, keyof RunCounters][] }[] = [
  { key: 'step1', label: 'Reading the drawing', detail: 'Symbols, text and line work, tile by tile', counters: [['Tiles', 'tilesRead'], ['Text items', 'textItems'], ['Vector segments', 'vectorSegments']] },
  { key: 'network', label: 'Tracing the pipe network', detail: 'Following every drawn line between equipment', counters: [['Lines traced', 'linesTraced']] },
  { key: 'step2', label: 'Classifying processes', detail: 'Grouping equipment into process functions', counters: [['Processes', 'processes']] },
  { key: 'sheet', label: 'Reading the C&E table', detail: 'Interlocks and trips marked on the sheet', counters: [['C&E rows', 'interlocks']] },
  { key: 'step3', label: 'Building HAZOP nodes', detail: 'Proposing nodes and checking them against the rules', counters: [['Nodes', 'nodes'], ['Warnings', 'warnings']] },
  { key: 'consolidate', label: 'Consolidating nodes', detail: 'Merging down to your max nodes per page', counters: [] },
]

const STATUS_WORD: Record<StageStatus, string> = { pending: 'waiting', active: 'in progress', done: 'done', failed: 'failed' }

function Icon({ name }: { name: string }) {
  return <span aria-hidden="true" className="run-symbol">{name}</span>
}

const pad = (n: number) => String(n).padStart(2, '0')
const clock = (ms: number) => { const d = new Date(ms); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}` }
function duration(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}:${pad(s % 60)}`
}

/** Tile ids are `p<page>-tile-<row>-<col>`: the grid is drawn from the ids seen so far (real tile boxes are not streamed). */
function tileGrid(tileMap: Record<string, number>) {
  const cells = Object.entries(tileMap).flatMap(([id, entities]) => {
    const m = /^p(\d+)-tile-(\d+)-(\d+)$/.exec(id)
    return m ? [{ page: +m[1], row: +m[2], col: +m[3], entities }] : []
  })
  if (!cells.length) return null
  const page = Math.max(...cells.map((c) => c.page))
  const mine = cells.filter((c) => c.page === page)
  return { page, rows: Math.max(...mine.map((c) => c.row)) + 1, cols: Math.max(...mine.map((c) => c.col)) + 1, cells: mine }
}

function DrawingMap({ summary, preview }: { summary: RunSummary; preview?: string }) {
  const grid = tileGrid(summary.tileMap)
  const { tilesRead, tilesTotal } = summary.counters
  const W = 300, H = 190
  return (
    <div className="rc-scan">
      <div className="rc-cap"><span>Drawing map</span><span>{tilesRead === undefined ? 'Waiting for the first tile' : `Tiles ${tilesRead}${tilesTotal ? ` of ${tilesTotal}` : ''}`}</span></div>
      {preview && (
        // The drawing is the base; the tiles are drawn over it as an even grid read from the tile ids (the real tile boxes are not streamed, and real tiles overlap a little).
        <div aria-label="The drawing with the tiles read so far" className="rc-mapwrap" role="img">
          <img alt="" className="rc-mapimg" src={preview} />
          <div className="rc-grid" style={{ gridTemplate: `repeat(${grid?.rows ?? 1}, 1fr) / repeat(${grid?.cols ?? 1}, 1fr)` }}>
            {grid?.cells.map((c) => <span className={c.entities ? 'rc-gcell rc-gcell-lit' : 'rc-gcell'} key={`${c.row}-${c.col}`} style={{ gridRow: c.row + 1, gridColumn: c.col + 1 }}>{c.entities}</span>)}
          </div>
        </div>
      )}
      {!preview && <svg aria-label="Map of the drawing tiles read so far" role="img" viewBox={`0 0 ${W} ${H}`}>
        <rect className="rc-map-page" height={H} rx="8" width={W} x="0" y="0" />
        {grid?.cells.map((c) => {
          const w = W / grid.cols, h = H / grid.rows
          return (
            <g key={`${c.row}-${c.col}`}>
              <rect className={c.entities ? 'rc-tile rc-tile-lit' : 'rc-tile'} height={h - 4} rx="4" width={w - 4} x={c.col * w + 2} y={c.row * h + 2} />
              <text className="rc-tile-n" dominantBaseline="middle" textAnchor="middle" x={c.col * w + w / 2} y={c.row * h + h / 2}>{c.entities}</text>
            </g>
          )
        })}
      </svg>}
      <div className="rc-map-note">{grid ? `Page ${grid.page + 1}: entities found in each tile` : 'Tiles light up here as they are read'}</div>
    </div>
  )
}

function Counters({ summary }: { summary: RunSummary }) {
  const c = summary.counters
  const live = summary.phase === 'running'
  const tiles = c.tilesRead === undefined ? undefined : c.tilesTotal ? `${c.tilesRead} of ${c.tilesTotal}` : c.tilesRead
  const items: { label: string; value: string | number | undefined; sofar?: boolean; warn?: boolean }[] = [
    { label: 'Pages', value: c.pages },
    { label: 'Tiles read', value: tiles },
    { label: 'Text items', value: c.textItems },
    { label: 'Vector segments', value: c.vectorSegments },
    { label: 'Entities', value: c.entities, sofar: live && !c.entitiesFinal },
    { label: 'Lines traced', value: c.linesTraced },
    { label: 'Processes', value: c.processes, sofar: live },
    { label: 'C&E rows', value: c.interlocks, sofar: live },
    { label: 'Nodes', value: c.nodes },
    { label: 'Warnings', value: c.warnings, warn: !!c.warnings },
  ]
  const shown = items.filter((i) => i.value !== undefined)
  if (!shown.length) return null
  return (
    <dl className="rc-mets">
      {shown.map((i) => (
        <div className={i.warn ? 'rc-met rc-met-warn' : 'rc-met'} key={i.label}>
          <dt>{i.label}{i.sofar && <em> so far</em>}</dt>
          <dd>{i.value}</dd>
        </div>
      ))}
    </dl>
  )
}

type LogTab = 'activity' | 'warnings' | 'details'

function LogLine({ e }: { e: RunEvent }) {
  return (
    <div className={e.warn ? 'rc-ln rc-ln-warn' : 'rc-ln'}>
      <span className="rc-tm">{clock(e.time)}</span>
      <span className="rc-tg">{e.tag}</span>
      <span className="rc-tx">{e.text}</span>
    </div>
  )
}

export type RunMode = 'workflow' | 'harness'

const isQueued = (run: PipelineRun) => run.phase === 'running' && run.queued !== undefined

interface RunShellProps {
  mode: RunMode
  run: PipelineRun
  onClose: () => void
  /** One progress segment per stage. */
  segments: { key: string; status: StageStatus }[]
  /** null: the stream gives no total, so the bar is indeterminate and no percentage is shown. */
  percent: number | null
  /** Replaces "N% complete" under the bar. */
  meta?: string
  sub: string
  message: string
  /** Screen-reader text announced as the run moves. */
  srText: string
  /** A control beside the footer message (the Harness run's Stop). */
  action?: ReactNode
  /** A row between the progress bar and the body (the 3D model's progress). */
  strip?: ReactNode
  children?: ReactNode
}

// The card's frame: header, progress bar, footer, and the minimise / modal-sheet behaviour. The body is a slot.
function RunShell({ mode, run, onClose, segments, percent, meta, sub, message, srText, action, strip, children }: RunShellProps) {
  const [now, setNow] = useState(() => Date.now())
  const closeRef = useRef<HTMLButtonElement>(null)
  // App passes a new inline onClose every render: the key listener reads the latest one without re-running the focus effect.
  const onCloseRef = useRef(onClose)
  useEffect(() => { onCloseRef.current = onClose })

  useEffect(() => {
    if (run.phase !== 'running') return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [run.phase])

  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onCloseRef.current() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const elapsed = (run.finishedAt ?? now) - run.startedAt
  const chip = run.phase === 'done' ? { cls: 'accepted', text: 'Done' } : run.phase === 'failed' ? { cls: 'rejected', text: 'Failed' } : run.phase === 'stopped' ? { cls: 'neutral', text: 'Stopped' } : { cls: 'pending', text: isQueued(run) ? 'Queued' : 'Running' }

  return (
    <div className="rc-backdrop" {...backdropClose(onClose)}>
      <section aria-labelledby="rc-title" aria-modal="true" className="rc" data-mode={mode} role="dialog">
        <header className="rc-h">
          <div className="rc-h-copy">
            <h2 id="rc-title">Analysing {run.fileName ?? 'your P&ID'}</h2>
            <div className="rc-sub">{sub}</div>
          </div>
          <span className={`ds-pill ds-pill--${chip.cls}`}>{chip.text}</span>
          <span className="rc-timer"><Icon name="schedule" />{duration(elapsed)}</span>
          <button aria-label="Minimise" className="rc-x" onClick={onClose} ref={closeRef} type="button"><Icon name="close" /></button>
        </header>

        <div className="rc-prog">
          <div className="rc-segs">
            {segments.length
              ? segments.map((seg) => <i className={`rc-seg rc-seg-${seg.status}`} key={seg.key} />)
              : <i className={`rc-seg rc-seg-done rc-bar${percent === null ? ' rc-bar-ind' : ''}`} style={percent === null ? undefined : { width: `${percent}%` }} />}
          </div>
          <div className="rc-progmeta"><span>{meta ?? `${percent}% complete`}</span></div>
        </div>

        {strip}
        <div className="rc-b">{children}</div>

        <p aria-live="polite" className="ds-sr-only">{srText}</p>

        <footer className="rc-f">
          <span className="rc-msg">{message}</span>
          {run.phase === 'running' && action}
          {run.phase === 'done' && !run.followed
            ? <button className="ds-btn ds-btn--primary rc-btn" onClick={onClose} type="button">Review nodes<Icon name="arrow_forward" /></button>
            : run.phase !== 'running' && <button className="ds-btn rc-btn" onClick={onClose} type="button">Close</button>}
        </footer>
      </section>
    </div>
  )
}

type StageRow = { def: (typeof STAGES)[number]; s: RunSummary['stages'][number] }

// The workflow run's body: stage list, counters, drawing map, tabs and Copy log, all from the one event list.
function WorkflowBody({ run, summary, stages, queued, warningCount, plant3d, shown3d }: { run: PipelineRun; summary: RunSummary; stages: StageRow[]; queued: boolean; warningCount: number; /** Set while the 3D panel replaces the right side. */ plant3d?: Plant3dProgress; shown3d: { stage: StageIndex; status: BuildStatus } }) {
  const [tab, setTab] = useState<LogTab>('activity')
  const [copied, setCopied] = useState<'' | 'yes' | 'no'>('')
  const logRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const log = logRef.current
    if (log) log.scrollTop = log.scrollHeight
  }, [run.events.length, tab])

  const logText = () => run.events.map((e) => `${clock(e.time)} ${e.tag} ${e.text}`).join('\n')
  const copy = () => navigator.clipboard.writeText(logText()).then(() => setCopied('yes'), () => setCopied('no')).then(() => window.setTimeout(() => setCopied(''), 2500))

  const grid = tileGrid(summary.tileMap)
  const details: [string, string | undefined][] = [
    ['Drawing', run.fileName],
    ['Run ID', run.runId],
    ['Started', clock(run.startedAt)],
    ['Finished', run.finishedAt ? clock(run.finishedAt) : undefined],
    ['Pages read', summary.counters.pages?.toString()],
    ['Tiles', grid ? `${grid.rows} rows × ${grid.cols} columns (page ${grid.page + 1})` : undefined],
    ['Events', String(run.events.length)],
  ]

  return (
    <>
      <div className="rc-left">
        {plant3d ? <Plant3dBuild shown={shown3d} /> : <><DrawingMap summary={summary} preview={run.preview} /><Counters summary={summary} /></>}
      </div>
      {plant3d ? <Plant3dPanel plant3d={plant3d} /> : <div className="rc-right">
        <ol className="rc-stages">
          {stages.map(({ def, s }) => (
            <li className={`rc-stg rc-stg-${s.status}`} key={def.key}>
              <span className="rc-ic">
                {s.status === 'done' ? <Icon name="check" /> : s.status === 'failed' ? <Icon name="close" /> : s.status === 'active' ? <Spinner label={`${def.label}, in progress`} showLabel={false} size="md" /> : null}
              </span>
              <span className="rc-stg-copy">
                <strong>{def.label}{s.status === 'done' && s.reused && <span className="rc-reused">reused</span>}</strong>
                <small>{def.detail}</small>
                {s.status !== 'pending' && (
                  <span className="rc-tech">
                    {def.counters.flatMap(([label, key]) => {
                      const v = summary.counters[key]
                      if (v === undefined || typeof v === 'boolean') return []
                      const text = key === 'tilesRead' && summary.counters.tilesTotal ? `${v} of ${summary.counters.tilesTotal}` : String(v)
                      return [<span className="rc-chip" key={key}>{label} {text}</span>]
                    })}
                  </span>
                )}
              </span>
              <span className="rc-dur">{!run.followed && s.durationMs !== undefined && s.status !== 'pending' ? duration(s.durationMs) : ''}</span>
            </li>
          ))}
        </ol>

        <div className="rc-tabs" role="tablist">
          {([['activity', 'Activity', run.events.length], ['warnings', 'Warnings', warningCount], ['details', 'Run details', undefined]] as const).map(([id, label, count]) => (
            <button aria-selected={tab === id} className="rc-tab" key={id} onClick={() => setTab(id)} role="tab" type="button">
              {label}{count !== undefined && <span className="rc-count">{count}</span>}
            </button>
          ))}
          <span className="rc-grow" />
          <button className="ds-btn rc-btn" onClick={copy} type="button">{copied === 'yes' ? 'Copied' : copied === 'no' ? 'Copy failed' : 'Copy log'}</button>
        </div>
        <div className="rc-log" ref={logRef}>
          {tab === 'activity' && (
            <div aria-live="off" role="log" tabIndex={0} aria-label="Activity log">
              {run.events.length === 0
                ? <div className="rc-empty"><Spinner label={queued ? 'Waiting for a free slot…' : run.followed ? 'Waiting for the agent…' : 'Uploading the drawing and warming up the agent…'} /></div>
                : run.events.map((e, i) => <LogLine e={e} key={i} />)}
            </div>
          )}
          {tab === 'warnings' && (
            <div tabIndex={0} aria-label="Warnings">
              {summary.counters.warnings !== undefined && <div className="rc-empty">Node-rule checks: {summary.counters.errors ?? 0} errors, {summary.counters.warnings} warnings. The chat lists them.</div>}
              {summary.warnings.length === 0 && summary.counters.warnings === undefined ? <div className="rc-empty">No warnings so far.</div> : summary.warnings.map((e, i) => <LogLine e={e} key={i} />)}
            </div>
          )}
          {tab === 'details' && (
            <dl className="rc-kv">
              {details.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
            </dl>
          )}
        </div>
      </div>}
    </>
  )
}

const P3D_WORD = { running: 'Building', done: 'Ready', failed: 'Failed' } as const

/** The row under the progress bar: the 3D model's own progress. Pressing it swaps the card's right side to the 3D build. */
function Plant3dStrip({ plant3d, shown, onToggle }: { plant3d: Plant3dProgress; shown: boolean; onToggle: () => void }) {
  const note = plant3d.status === 'running' ? (plant3d.chars ? `${plant3d.chars.toLocaleString()} characters written` : 'Starting…') : plant3d.status === 'done' ? 'The model is ready' : plant3d.error ?? 'The 3D model could not be built'
  return (
    <button aria-pressed={shown} className={`rc-3d rc-3d-${plant3d.status}`} onClick={onToggle} type="button">
      <Icon name="deployed_code" />
      <span className="rc-3d-copy"><strong>3D model · {P3D_WORD[plant3d.status]}</strong><small>{note}</small></span>
      <span aria-hidden="true" className="rc-3d-bar"><i /></span>
      <span className="rc-3d-go">{shown ? 'Back to stages' : 'View 3D'}<Icon name="arrow_forward" /></span>
    </button>
  )
}

// The right side while the 3D strip is pressed: the model's reasoning notes as they arrive (latest on top of the list, one at a time in focus).
// The left side while the 3D strip is pressed: the 3D build as a point cloud scanned into being (BuildAnimation), with its caption.
// The stream reports no stage, so the stage is read off the characters written, as the 3D plant view does (constructionProgress): the same signal, not a measured one.
function Plant3dBuild({ shown }: { shown: { stage: StageIndex; status: BuildStatus } }) {
  const { stage, status } = shown // stages are shown one after the other, even when the characters jump (useShownStage)
  const failedStage = status === 'failed' ? stage : undefined
  const text = caption(status, stage, failedStage)
  return (
    <div className="rc-bld" data-status={status}>
      <div className="rc-bld-box"><BuildAnimation variant="dialog" status={status} stage={stage} failedStage={failedStage} /></div>
      <p className="rc-bld-cap">{status === 'running' ? <Spinner label={text} /> : text}</p>
    </div>
  )
}

function Plant3dPanel({ plant3d }: { plant3d: Plant3dProgress }) {
  return (
    <div className="rc-right rc-p3d">
      <div className="rc-p3d-head">
        <h3>3D model {plant3d.status === 'running' ? 'in progress' : plant3d.status === 'done' ? 'is ready' : 'failed'}</h3>
      </div>
      {plant3d.status === 'failed' && <p className="rc-p3d-now">{plant3d.error}</p>}
      <div aria-label="3D model notes" aria-live="off" className="rc-log" role="log" tabIndex={0}>
        {plant3d.thoughts.length === 0 ? <div className="rc-empty"><Spinner label="Waiting for the first note…" /></div> : plant3d.thoughts.map((t, i) => <div className="rc-p3d-note" key={i}><span className="rc-tm">{i + 1}</span><span className="rc-tx">{t}</span></div>)}
      </div>
      <p className="rc-map-note">{plant3d.chars ? `${plant3d.chars.toLocaleString()} characters written. ` : ''}No total is known, so there is no percentage.</p>
    </div>
  )
}

// The Harness run's body: the agent's reasoning replaces the stage list, map and log. Tabs: Reasoning, Warnings (only when there is one), Run details.
function HarnessCard({ run, harness }: { run: PipelineRun; harness: HarnessView }) {
  const [tab, setTab] = useState<'reasoning' | 'warnings' | 'details'>('reasoning')
  const [copied, setCopied] = useState<'' | 'yes' | 'no'>('')
  const copy = () => navigator.clipboard.writeText(harnessLog(harness)).then(() => setCopied('yes'), () => setCopied('no')).then(() => window.setTimeout(() => setCopied(''), 2500))
  const warning = harness.error
  const tabs: ['reasoning' | 'warnings' | 'details', string][] = [['reasoning', 'Reasoning'], ...(warning ? [['warnings', 'Warnings'] as ['warnings', string]] : []), ['details', 'Run details']]
  const details: [string, string | undefined][] = [
    ['Drawing', run.fileName], ['Mode', 'Harness'], ['Run ID', run.runId], ['Started', clock(run.startedAt)], ['Finished', run.finishedAt ? clock(run.finishedAt) : undefined],
    ['Duration', harness.elapsedS === undefined ? undefined : duration(harness.elapsedS * 1000)],
    ['Cost', harness.costUsd === undefined ? undefined : `$${harness.costUsd.toFixed(2)}`], // only when the stream carries it
    ['Steps', String(harnessSummary(harness).steps.length)],
  ]
  return (
    <div className="rc-right rc-one">
      <div className="rc-tabs" role="tablist">
        {tabs.map(([id, label]) => (
          <button aria-selected={tab === id} className="rc-tab" key={id} onClick={() => setTab(id)} role="tab" type="button">{label}</button>
        ))}
        <span className="rc-grow" />
        <button className="ds-btn rc-btn" onClick={copy} type="button">{copied === 'yes' ? 'Copied' : copied === 'no' ? 'Copy failed' : 'Copy log'}</button>
      </div>
      {tab === 'reasoning' && <HarnessBody harness={harness} />}
      {tab === 'warnings' && <div className="rc-log" tabIndex={0} aria-label="Warnings"><div className="rc-ln rc-ln-warn"><span className="rc-tx">{warning}</span></div></div>}
      {tab === 'details' && <dl className="rc-kv rc-log">{details.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}
    </div>
  )
}

// Shown over the viewer while a pipeline run is going. Closing minimises it; the run goes on.
// mode="harness" is the same frame with the agent's reasoning as its body (`harness` carries the events).
export default function PipelineRunDialog({ run, onClose, mode = 'workflow', harness, onStop, plant3d, startIn3d }: { run: PipelineRun; onClose: () => void; mode?: RunMode; startIn3d?: boolean; harness?: HarnessView; /** Workflow only: the 3D model built beside the run. */ plant3d?: Plant3dProgress; /** Harness only: set for admins while the run goes. */ onStop?: () => void }) {
  const [view, setView] = useState<'run' | '3d'>(startIn3d && plant3d ? '3d' : 'run')
  useEffect(() => { if (startIn3d) setView('3d') }, [startIn3d])
  // The 3D build's stage, shown one at a time. Its bar replaces the Workflow's while the 3D view is open.
  const shown3d = useShownStage(plant3d ? siteStage(progressFor(plant3d.chars ?? 0)) as StageIndex : 0, plant3d?.status ?? 'done')
  const in3d = view === '3d' && !!plant3d
  const summary = summarize(run.events, run.consolidating)
  // One "Warnings" number for the tile and the tab: the node-rule checks' count once the result has it (what the chat reports), the warning lines until then.
  const warningCount = summary.counters.warnings ?? summary.warnings.length
  const queued = isQueued(run)
  const stages: StageRow[] = STAGES.map((def) => ({ def, s: summary.stages.find((x) => x.stage === def.key)! }))
    .map(({ def, s }) => ({ def, s: s.status === 'active' && (queued || run.phase === 'failed') ? { ...s, status: queued ? 'pending' as const : 'failed' as const } : s }))
    .filter(({ def }) => def.key !== 'consolidate' || run.consolidating || summary.stages.find((x) => x.stage === 'consolidate')?.status !== 'pending')
  if (mode === 'harness' && harness) {
    const { steps, latest, finishedGroups } = harnessSummary(harness)
    const total = harness.stepTotal
    const phase = harness.status === 'running' ? 'running' : harness.status
    const finished = steps.filter((x) => x.n !== latest?.n || harness.status !== 'running').length
    const percent = harness.status === 'done' ? 100 : total ? Math.round((finished / total) * 100) : null
    const sub = phase === 'running' ? 'Harness agent: you can close this, the run continues' : phase === 'done' ? 'Your HAZOP nodes are ready' : phase === 'stopped' ? 'The run was stopped' : 'The run failed'
    const message = phase === 'done' ? 'The nodes are painted on the drawing and listed in the assistant.' : phase === 'failed' ? harness.error ?? 'The run stopped.' : phase === 'stopped' ? 'The steps so far are kept in Run details.' : 'A message in the Chat tab says when the nodes are ready.'
    const meta = total ? `${finished} of ${total} steps` : plural(steps.length, 'step') + (phase === 'running' ? ' so far' : '')
    return (
      <RunShell mode={mode} run={{ ...run, phase }} onClose={onClose} segments={[]} action={onStop && <button className="ds-btn rc-btn" onClick={onStop} type="button">Stop run</button>} percent={percent} meta={meta} sub={sub} message={message}
        srText={finishedGroups.length ? `Finished: ${finishedGroups[finishedGroups.length - 1]}. ${meta}.` : `${meta}.`}>
        <HarnessCard run={run} harness={harness} />
      </RunShell>
    )
  }
  const doneCount = stages.filter(({ s }) => s.status === 'done').length
  const percent = run.phase === 'done' ? 100 : Math.round((doneCount / stages.length) * 100)
  const current = stages.findIndex(({ s }) => s.status === 'active')
  const sub = run.phase === 'done' ? 'Your HAZOP nodes are ready'
    : run.phase === 'failed' ? 'The pipeline stopped'
      : queued ? 'Waiting for a free slot'
        : `Stage ${Math.max(current, 0) + 1} of ${stages.length}: you can close this, the run continues`
  const message = run.phase === 'done'
    ? run.followed ? 'Open the drawing from Your analysed drawings.' : 'The nodes are painted on the drawing and listed in the assistant.'
    : run.phase === 'failed' ? run.error ?? 'The run stopped.'
      : queued ? `Queued: ${run.queued ? `${run.queued} of your organisation's run${run.queued === 1 ? '' : 's'} ahead` : 'waiting for a free slot'}. It starts on its own.`
        : 'Runs in the background. A message in the Chat tab says when the nodes are ready.'
  const srText = `${queued ? 'Waiting for a free slot. ' : ''}${stages.map(({ def, s }) => `${def.label}: ${STATUS_WORD[s.status]}.`).join(' ')}`

  const segments3d = [0, 1, 2, 3, 4].map((i) => ({ key: STAGE_NAMES[i], status: (shown3d.status === 'done' || i < shown3d.stage ? 'done' : i === shown3d.stage ? (shown3d.status === 'failed' ? 'failed' : 'active') : 'pending') as StageStatus }))
  const meta3d = shown3d.status === 'done' ? '3D model ready' : shown3d.status === 'failed' ? `3D build stopped at ${STAGE_NAMES[shown3d.stage]}` : `3D stage ${shown3d.stage + 1} of 5 · ${STAGE_NAMES[shown3d.stage]}`
  const sub3d = shown3d.status === 'done' ? 'The 3D model is ready' : shown3d.status === 'failed' ? 'The 3D model could not be built' : '3D model: you can close this, the build continues'
  return (
    <RunShell mode={mode} run={run} onClose={onClose} percent={percent} sub={in3d ? sub3d : sub} meta={in3d ? meta3d : undefined} message={message} srText={in3d ? `${meta3d}.` : srText}
      strip={plant3d && <Plant3dStrip plant3d={plant3d} shown={view === '3d'} onToggle={() => setView(view === '3d' ? 'run' : '3d')} />}
      segments={in3d ? segments3d : stages.map(({ def, s }) => ({ key: def.key, status: s.status }))}>
      <WorkflowBody run={run} summary={summary} stages={stages} queued={queued} warningCount={warningCount} plant3d={in3d ? plant3d : undefined} shown3d={shown3d} />
    </RunShell>
  )
}
