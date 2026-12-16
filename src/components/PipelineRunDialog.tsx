import { useEffect, useRef, useState, type ReactNode } from 'react'
import Spinner from '../design/Spinner'
import { backdropClose } from '../lib/backdropClose'
import { summarize, type RunCounters, type RunEvent, type RunStage, type RunSummary, type StageStatus } from '../lib/runModel'
import './PipelineRunDialog.css'

export type RunPhase = 'running' | 'done' | 'failed'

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

function DrawingMap({ summary }: { summary: RunSummary }) {
  const grid = tileGrid(summary.tileMap)
  const { tilesRead, tilesTotal } = summary.counters
  const W = 300, H = 190
  return (
    <div className="rc-scan">
      <div className="rc-cap"><span>Drawing map</span><span>{tilesRead === undefined ? 'Waiting for the first tile' : `Tiles ${tilesRead}${tilesTotal ? ` of ${tilesTotal}` : ''}`}</span></div>
      <svg aria-label="Map of the drawing tiles read so far" role="img" viewBox={`0 0 ${W} ${H}`}>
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
      </svg>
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
  percent: number
  sub: string
  message: string
  /** Screen-reader text announced as the run moves. */
  srText: string
  children?: ReactNode
}

// The card's frame: header, progress bar, footer, and the minimise / modal-sheet behaviour. The body is a slot.
function RunShell({ mode, run, onClose, segments, percent, sub, message, srText, children }: RunShellProps) {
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
  const chip = run.phase === 'done' ? { cls: 'accepted', text: 'Done' } : run.phase === 'failed' ? { cls: 'rejected', text: 'Failed' } : { cls: 'pending', text: isQueued(run) ? 'Queued' : 'Running' }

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
            {segments.map((seg) => <i className={`rc-seg rc-seg-${seg.status}`} key={seg.key} />)}
          </div>
          <div className="rc-progmeta"><span>{percent}% complete</span></div>
        </div>

        <div className="rc-b">{children}</div>

        <p aria-live="polite" className="ds-sr-only">{srText}</p>

        <footer className="rc-f">
          <span className="rc-msg">{message}</span>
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
function WorkflowBody({ run, summary, stages, queued, warningCount }: { run: PipelineRun; summary: RunSummary; stages: StageRow[]; queued: boolean; warningCount: number }) {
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
        <DrawingMap summary={summary} />
        <Counters summary={summary} />
      </div>
      <div className="rc-right">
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
      </div>
    </>
  )
}

// Shown over the viewer while a pipeline run is going. Closing minimises it; the run goes on.
// mode="harness" is a typed placeholder: the same frame with an empty body.
export default function PipelineRunDialog({ run, onClose, mode = 'workflow' }: { run: PipelineRun; onClose: () => void; mode?: RunMode }) {
  const summary = summarize(run.events, run.consolidating)
  // One "Warnings" number for the tile and the tab: the node-rule checks' count once the result has it (what the chat reports), the warning lines until then.
  const warningCount = summary.counters.warnings ?? summary.warnings.length
  const queued = isQueued(run)
  const stages: StageRow[] = STAGES.map((def) => ({ def, s: summary.stages.find((x) => x.stage === def.key)! }))
    .map(({ def, s }) => ({ def, s: s.status === 'active' && (queued || run.phase === 'failed') ? { ...s, status: queued ? 'pending' as const : 'failed' as const } : s }))
    .filter(({ def }) => def.key !== 'consolidate' || run.consolidating || summary.stages.find((x) => x.stage === 'consolidate')?.status !== 'pending')
  if (mode === 'harness') return <RunShell mode={mode} run={run} onClose={onClose} segments={[]} percent={0} sub="" message="" srText="" />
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

  return (
    <RunShell mode={mode} run={run} onClose={onClose} percent={percent} sub={sub} message={message} srText={srText}
      segments={stages.map(({ def, s }) => ({ key: def.key, status: s.status }))}>
      <WorkflowBody run={run} summary={summary} stages={stages} queued={queued} warningCount={warningCount} />
    </RunShell>
  )
}
