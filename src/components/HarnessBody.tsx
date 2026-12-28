import { useState } from 'react'
import { Accordion, Icon } from '../design'
import Spinner from '../design/Spinner'
import { buildTimeline, plural, type ReasoningItem, type TimelineRow } from '../lib/reasoningTimeline'

/** What the card shows of a Harness run: the agent's own events, nothing estimated. */
export interface HarnessView {
  items: ReasoningItem[]
  status: 'running' | 'done' | 'stopped' | 'failed'
  /** The latest `progress` thinking line, if the stream has one. */
  thinking?: string
  /** Only when the stream announces how many steps there will be. */
  stepTotal?: number
  elapsedS?: number
  costUsd?: number
  error?: string
}

type StepRow = Extract<TimelineRow, { kind: 'step' }>
type Block = { head: TimelineRow; kids: TimelineRow[] }

const stepsOf = (rows: TimelineRow[]) => rows.filter((r): r is StepRow => r.kind === 'step')

/** A top-level row plus the nested rows (sub-agents) that follow it. */
function blocksOf(rows: TimelineRow[]): Block[] {
  const blocks: Block[] = []
  for (const r of rows) {
    if (r.depth === 0 || !blocks.length) blocks.push({ head: r, kids: [] })
    else blocks[blocks.length - 1].kids.push(r)
  }
  return blocks
}

export const harnessSummary = (h: HarnessView) => {
  const rows = buildTimeline(h.items)
  const steps = stepsOf(rows)
  const latest = steps[steps.length - 1]
  const holdsLatest = (b: Block) => [b.head, ...b.kids].some((r) => r.kind === 'step' && r.n === latest?.n)
  const finishedGroups = blocksOf(rows).filter((b) => b.kids.length && !(h.status === 'running' && holdsLatest(b))).map((b) => (b.head.kind === 'step' ? b.head.heading : b.head.label))
  return { rows, steps, latest, finishedGroups }
}

/** Plain text for Copy log. */
export const harnessLog = (h: HarnessView) =>
  harnessSummary(h).rows.map((r) => r.kind === 'step' ? `${'  '.repeat(r.depth)}${r.n}. ${r.heading}${r.text ? `: ${r.text}` : ''}` : `${'  '.repeat(r.depth)}${r.label}`).join('\n')

function Step({ row, state }: { row: StepRow; state: 'done' | 'running' }) {
  return (
    <li className={`hb-step hb-step-${state}`}>
      <span className="hb-ic">{state === 'running' ? <Spinner label={`Step ${row.n}, in progress`} showLabel={false} size="md" /> : <Icon name="check" />}</span>
      <span className="hb-copy">
        <strong><span className="hb-n">{row.n}</span>{row.heading}</strong>
        {row.text && <small className="hb-text">{row.text}</small>}
      </span>
    </li>
  )
}

/** A region the agent looked at, as a label only: the card never moves the drawing. */
const Region = ({ label }: { label: string }) => <li className="hb-region"><Icon name="search" />{label}</li>

// The Harness run's body: the agent's steps in order, its sub-agents as groups, one quiet thinking line. Counts and labels come from the events only.
export default function HarnessBody({ harness }: { harness: HarnessView }) {
  const { rows, latest } = harnessSummary(harness)
  const running = harness.status === 'running'
  const [toggled, setToggled] = useState<Record<string, boolean>>({})
  const state = (r: StepRow) => (running && r.n === latest?.n ? 'running' : 'done')
  const renderRow = (r: TimelineRow) => r.kind === 'step' ? <Step key={r.key} row={r} state={state(r)} /> : <Region key={r.key} label={r.label} />

  return (
    <div className="hb">
      <p className="hb-now" data-testid="harness-headline">{running ? latest?.heading ?? 'Starting the Harness agent…' : harness.status === 'done' ? 'The agent has finished.' : harness.status === 'stopped' ? 'The run was stopped.' : 'The run failed.'}</p>
      <div className="hb-list" role="log" aria-live="off" aria-label="Agent steps" tabIndex={0}>
        {rows.length === 0 && <div className="rc-empty"><Spinner label="Waiting for the agent's first step…" /></div>}
        <ol className="hb-steps">
          {blocksOf(rows).map((b) => {
            if (!b.kids.length) return renderRow(b.head)
            const sub = stepsOf(b.kids).length
            const live = running && (b.head.kind === 'step' && b.head.n === latest?.n || b.kids.some((k) => k.kind === 'step' && k.n === latest?.n))
            const key = b.head.key
            return (
              <li key={key} className="hb-group">
                <Accordion open={toggled[key] ?? live} onOpenChange={(o) => setToggled({ ...toggled, [key]: o })} title={b.head.kind === 'step' ? b.head.heading : b.head.label} sub={plural(sub, 'step')}
                  icon={live ? undefined : 'check'} iconNode={live ? <Spinner label="Group in progress" showLabel={false} size="md" /> : undefined}>
                  <ol className="hb-steps">{b.kids.map(renderRow)}</ol>
                </Accordion>
              </li>
            )
          })}
        </ol>
      </div>
      {running && harness.thinking && <p className="hb-think">{harness.thinking}</p>}
    </div>
  )
}
