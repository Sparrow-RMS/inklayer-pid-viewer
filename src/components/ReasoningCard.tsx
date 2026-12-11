import { useState, useSyncExternalStore } from 'react'
import type { HarnessStep, HarnessZoom } from '../lib/harnessApi'
import { formatElapsed } from '../lib/drawingFocus'
import { getActiveZoom, subscribeZoom, type ZoomRegion } from '../lib/viewportZoom'
import Icon from './Icon'

/** One line of the run's timeline, in the order the agent produced them (`order` is shared by steps and zooms). */
export type ReasoningItem =
  | { type: 'step'; id: string; order: number; heading: string; text: string }
  | ({ type: 'zoom'; order: number; region: string | null } & ZoomRegion)

export interface ReasoningRun {
  /** Empty until the stream's `started` event. */
  runId: string
  items: ReasoningItem[]
  /** failed: the run broke (the chat has the cause), shown as stopped. */
  status: 'running' | 'done' | 'stopped' | 'failed'
  answer?: string
  elapsedS?: number
  costUsd?: number
}

const MAX_STEPS = 300

/** The id the viewer knows a zoom point by: runs number their zoom points alike (z1, z2...), so the run id qualifies it. */
export const zoomKey = (runId: string, id: string) => `${runId}:${id}`

export const toReasoningItem = (e: HarnessStep | HarnessZoom): ReasoningItem =>
  e.type === 'step'
    ? { type: 'step', id: e.id, order: e.order, heading: e.heading, text: e.text }
    : { type: 'zoom', id: e.id, order: e.order, region: e.region, label: e.label, page: e.page, bbox: e.bbox }

/** Adds (or replaces, by id) an item and keeps the list in `order`, with at most MAX_STEPS steps. */
export function addReasoningItem(items: ReasoningItem[], item: ReasoningItem): ReasoningItem[] {
  const next = [...items.filter((i) => !(i.type === item.type && i.id === item.id)), item].sort((a, b) => a.order - b.order)
  const oldest = next.find((i) => i.type === 'step')
  return next.filter((i) => i.type === 'step').length > MAX_STEPS ? next.filter((i) => i !== oldest) : next
}

type ZoomItem = Extract<ReasoningItem, { type: 'zoom' }>
type Entry = { kind: 'step'; n: number; item: Extract<ReasoningItem, { type: 'step' }> } | { kind: 'group'; region: string | null; zooms: ZoomItem[] }

/** Consecutive zooms of one region form a group. */
function entriesOf(items: ReasoningItem[]): Entry[] {
  const entries: Entry[] = []
  let n = 0
  for (const item of items) {
    const last = entries[entries.length - 1]
    if (item.type === 'step') entries.push({ kind: 'step', n: ++n, item })
    else if (last?.kind === 'group' && last.region === item.region) last.zooms.push(item)
    else entries.push({ kind: 'group', region: item.region, zooms: [item] })
  }
  return entries
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

/** The cost line shown while we test. Delete this component and its one use below before deployment (ROADMAP 4.6). */
const RunCost = ({ elapsedS = 0, costUsd = 0 }: { elapsedS?: number; costUsd?: number }) => (
  <p className="reasoning-cost" data-testid="run-cost">{`Worked for ${formatElapsed(elapsedS)}, $${costUsd.toFixed(2)}`}</p>
)

/** One card per harness run: the agent's steps and zoom points in order, folded once the run has ended. */
export default function ReasoningCard({ run, isAdmin, onStop, onZoom }: {
  run: ReasoningRun
  isAdmin: boolean
  onStop: (runId: string) => void
  onZoom: (zoom: ZoomRegion) => void
}) {
  const running = run.status === 'running'
  const [open, setOpen] = useState(running)
  const [wasRunning, setWasRunning] = useState(running)
  if (wasRunning !== running) { // the run ended: fold the card
    setWasRunning(running)
    if (!running) setOpen(false)
  }
  const activeZoom = useSyncExternalStore(subscribeZoom, getActiveZoom)
  const entries = entriesOf(run.items)
  const steps = run.items.filter((i) => i.type === 'step')
  const zooms = run.items.length - steps.length
  const latest = steps[steps.length - 1]?.heading
  const state = { running: 'Working', done: 'Done', stopped: 'Stopped', failed: 'Stopped' }[run.status]

  return (
    <section className={`reasoning reasoning-${run.status}`} aria-label="Reasoning">
      <button type="button" className="reasoning-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="reasoning-icon" aria-hidden="true">
          {running ? <span className="reasoning-dots"><i /><i /><i /></span>
            : run.status === 'done' ? <Icon name="check" />
            : <svg className="ds-icon" viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1" /></svg>}
        </span>
        <span className="reasoning-title">
          <b>Reasoning</b>
          <small>{`${state} · ${plural(steps.length, 'step')} · ${plural(zooms, 'zoom point')}`}</small>
        </span>
        <Icon name="arrow" className="reasoning-chev" />
      </button>
      <ol className="reasoning-timeline" aria-live="polite" hidden={!open}>
        {entries.map((entry) => entry.kind === 'step' ? (
          <li key={`s-${entry.item.id}`} className="reasoning-step">
            <details>
              <summary>{`${entry.n}. ${entry.item.heading}`}</summary>
              <p>{entry.item.text}</p>
            </details>
          </li>
        ) : (
          <li key={`z-${entry.zooms[0].id}`} className="reasoning-zoomgroup">
            <span className="reasoning-zoomhead">{`Zoomed into ${entry.region ?? 'the drawing'}`}</span>
            <div className="reasoning-chips">
              {entry.zooms.map((z) => (
                <button key={z.id} type="button" className="reasoning-chip" aria-pressed={activeZoom?.id === zoomKey(run.runId, z.id)} onClick={() => onZoom({ ...z, id: zoomKey(run.runId, z.id) })}>{z.label}</button>
              ))}
            </div>
          </li>
        ))}
      </ol>
      <div className="reasoning-foot">
        {running ? (
          <div className="reasoning-live">
            <span>{latest ?? 'Starting the harness run…'}</span>
            {isAdmin && run.runId && <button type="button" className="ds-btn" onClick={() => onStop(run.runId)}>Stop</button>}
          </div>
        ) : run.status === 'done' ? (
          <>
            {run.answer && <p className="reasoning-answer">{run.answer}</p>}
            <RunCost elapsedS={run.elapsedS} costUsd={run.costUsd} />
          </>
        ) : (
          <p className="reasoning-answer">{`${run.status === 'failed' ? 'The run failed' : 'Run stopped'}. The steps and zoom points so far are kept in Reasoning.`}</p>
        )}
      </div>
    </section>
  )
}
