import { useContext, useState, useSyncExternalStore } from 'react'
import { buildTimeline, plural, zoomKey, type ReasoningItem, type ZoomItem } from '../lib/reasoningTimeline'
import { formatElapsed } from '../lib/drawingFocus'
import { getActiveZoom, subscribeZoom, type ZoomRegion } from '../lib/viewportZoom'
import { Accordion, Button, Chip, Icon } from '../design'

export interface ReasoningRun {
  /** Empty until the stream's `started` event. */
  runId: string
  items: ReasoningItem[]
  /** failed: the run broke (the chat has the cause), shown as stopped. */
  status: 'running' | 'done' | 'stopped' | 'failed'
  answer?: string
  elapsedS?: number
  costUsd?: number
  /** A live run of this viewer: the run card shows it, the chat does not. (A card rebuilt after a reload is shown in the chat.) */
  cardOnly?: boolean
  /** The latest progress line of the stream, for the run card's quiet thinking line. */
  thinking?: string
  error?: string
}

import { TourContext } from '../tour/tourContext'

const MAX_CHIPS = 6 // zoom chips shown before "+N more"
const LONG_TEXT = 200 // a step's text longer than this is cut to three lines until "Show more"

/** A row's text: whole when short, otherwise cut to three lines with a Show more / Show less button. */
function StepText({ text }: { text: string }) {
  const [more, setMore] = useState(false)
  const long = text.length > LONG_TEXT
  return (
    <>
      <span className={`reasoning-text${long && !more ? ' reasoning-clamp' : ''}`}>{text}</span>
      {long && <button type="button" className="reasoning-showmore" aria-expanded={more} onClick={() => setMore(!more)}>{more ? 'Show less' : 'Show more'}</button>}
    </>
  )
}

/** A group's zoom chips: the first MAX_CHIPS (and the pressed one), the rest behind "+N more". */
function ZoomChips({ runId, zooms, activeId, onZoom }: { runId: string; zooms: ZoomItem[]; activeId?: string; onZoom: (zoom: ZoomRegion) => void }) {
  const [all, setAll] = useState(false)
  const shown = zooms.filter((z, i) => all || i < MAX_CHIPS || activeId === zoomKey(runId, z.id))
  const hidden = zooms.length - shown.length
  return (
    <div className="reasoning-chips">
      {shown.map((z) => (
        <Chip key={z.id} className="reasoning-chip" data-tour="zoom-point" pressed={activeId === zoomKey(runId, z.id)} data-tip={`${z.region ?? z.label}||Zoom the drawing to where the assistant looked. Tap again to go back.`} onClick={() => onZoom({ ...z, id: zoomKey(runId, z.id) })}>{z.label}</Chip>
      ))}
      {zooms.length > MAX_CHIPS && (
        <Chip more className="reasoning-morechips" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'Show fewer' : `+${hidden} more`}</Chip>
      )}
    </div>
  )
}

/** The cost line shown while we test. Delete this component and its one use below before deployment (ROADMAP 4.6). */
const RunCost = ({ elapsedS = 0, costUsd = 0 }: { elapsedS?: number; costUsd?: number }) => (
  <p className="reasoning-cost" data-testid="run-cost">{`Worked for ${formatElapsed(elapsedS)}, $${costUsd.toFixed(2)}`}</p>
)

/** One card per harness run: the agent's steps and zoom points in order, folded once the run has ended. */
export default function ReasoningCard({ run, isAdmin, onStop, onZoom, defaultOpen }: {
  run: ReasoningRun
  /** Starts open or closed; by default open while running. (The review page uses it.) */
  defaultOpen?: boolean
  isAdmin: boolean
  onStop: (runId: string) => void
  onZoom: (zoom: ZoomRegion) => void
}) {
  const tourStep = useContext(TourContext)?.step
  const running = run.status === 'running'
  const [open, setOpen] = useState(defaultOpen ?? running)
  const [wasRunning, setWasRunning] = useState(running)
  if (wasRunning !== running) { // the run ended: fold the card
    setWasRunning(running)
    if (!running) setOpen(false)
  }
  const activeZoom = useSyncExternalStore(subscribeZoom, getActiveZoom)
  const rows = buildTimeline(run.items)
  const steps = run.items.filter((i) => i.type === 'step')
  const zooms = run.items.length - steps.length
  const latest = steps[steps.length - 1]?.heading
  const state = { running: 'Working', done: 'Done', stopped: 'Stopped', failed: 'Stopped' }[run.status]

  const tile = running ? <span className="reasoning-dots"><i /><i /><i /></span>
    : run.status === 'done' ? undefined
    : <svg className="sp-i" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor" stroke="none" /></svg>

  return (
    <section className={`reasoning reasoning-${run.status}`} aria-label="Reasoning">
      <Accordion variant="card" open={open || (tourStep === 'zoom-point' && zooms > 0)} onOpenChange={setOpen} title="Reasoning" sub={`${state} · ${plural(steps.length, 'step')} · ${plural(zooms, 'zoom point')}`}
        icon={run.status === 'done' ? 'check' : undefined} iconNode={tile} tone={run.status === 'done' ? 'ok' : undefined}>
        <ol className="reasoning-timeline" aria-live="polite">
          {rows.map((row) => row.kind === 'step' ? (
            <li key={row.key} className={`reasoning-step${row.depth ? ' reasoning-nested' : ''}`}>
              <span className="reasoning-n">{row.n}</span>
              <span className="reasoning-body">
                <span>{row.heading}</span>
                {row.text && <StepText text={row.text} />}
              </span>
            </li>
          ) : (
            <li key={row.key} className={`reasoning-zoomgroup${row.depth ? ' reasoning-nested' : ''}`}>
              <span className="reasoning-zoomhead"><Icon name="search" />{row.label}</span>
              <ZoomChips runId={run.runId} zooms={row.zooms} activeId={activeZoom?.id} onZoom={onZoom} />
            </li>
          ))}
        </ol>
      </Accordion>
      <div className="reasoning-foot">
        {running ? (
          <div className="reasoning-live">
            <span>{latest ?? 'Starting the harness run…'}</span>
            {isAdmin && run.runId && <Button size="sm" onClick={() => onStop(run.runId)}>Stop</Button>}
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
