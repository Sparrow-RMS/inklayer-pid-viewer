import { useCallback, useEffect, useRef, useState } from 'react'
import { listSavedDrawings, type SavedDrawing } from '../lib/libraryApi'
import Icon from './Icon'
import Spinner from '../design/Spinner'
import { listActiveRuns, type ActiveRun } from '../lib/runPipeline'
import './RecentDrawings.css'

export interface RecentDrawingsProps {
  onOpen: (drawing: SavedDrawing) => void
  /** The drawing being opened, to show its row as busy. */
  opening: string | null
  /** Why the last open failed, shown under the list. */
  openError: string | null
  /** Follows a queued or running drawing's live progress. */
  onFollow: (run: ActiveRun) => void
  /** Changes when a followed run ends, so the list is read again. */
  refreshKey: number
}

const POLL_MS = 5000

// Past this many, a search box appears.
const SEARCH_FROM = 6

function formatDate(iso: string | null) {
  if (!iso) return ''
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

function worksheetLine(d: SavedDrawing) {
  if (!d.deviations) return 'no worksheets yet'
  return `${d.deviations} worksheet row${d.deviations === 1 ? '' : 's'} on ${d.nodesWithWorksheet} of ${d.nodes} node${d.nodes === 1 ? '' : 's'}`
}

// Drawings whose HAZOP pipeline has finished, on the upload screen: one click
// reopens a drawing with its nodes, worksheets and chat, no upload needed.
export default function RecentDrawings({ onOpen, opening, openError, onFollow, refreshKey }: RecentDrawingsProps) {
  const [drawings, setDrawings] = useState<SavedDrawing[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [runs, setRuns] = useState<ActiveRun[]>([])
  const runsRef = useRef<ActiveRun[]>([])
  const latestRunsRequest = useRef(0)
  // Runs that left the queue without becoming a saved drawing, until dismissed.
  const [unfinished, setUnfinished] = useState<ActiveRun[]>([])
  const [query, setQuery] = useState('')

  const loadDrawings = useCallback(
    () =>
      listSavedDrawings().then(
        (list) => {
          setDrawings(list)
          setError(null)
          return list
        },
        (err) => {
          setError(err instanceof Error ? err.message : String(err))
          return null
        },
      ),
    [],
  )

  // Queued and running drawings sit in the list too, so a reload mid-run doesn't look like a lost run.
  // A failing /agent/runs leaves the list as it is. A run that left the queue is a saved drawing now (or it
  // didn't finish): its row stays until the drawings are read again, and a response older than the latest request is ignored.
  // shortcut: "finished" = a saved drawing with the run's job id exists, so a failed re-run of an already analysed drawing shows no notice.
  const loadRuns = useCallback(async () => {
    const request = ++latestRunsRequest.current
    const next = await listActiveRuns().catch(() => null)
    if (!next || request !== latestRunsRequest.current) return
    const gone = runsRef.current.filter((r) => !next.some((n) => n.runId === r.runId))
    if (gone.length) {
      const list = await loadDrawings()
      if (request !== latestRunsRequest.current) return
      const failed = list ? gone.filter((r) => !list.some((d) => d.jobId === r.jobId)) : []
      if (failed.length) setUnfinished((prev) => [...prev, ...failed])
    }
    runsRef.current = next
    setRuns(next)
  }, [loadDrawings])

  useEffect(() => {
    void loadDrawings()
    void loadRuns()
  }, [loadDrawings, loadRuns, refreshKey])

  // Only while something is queued or running.
  const polling = runs.length > 0
  useEffect(() => {
    if (!polling) return
    const timer = window.setInterval(() => void loadRuns(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [polling, loadRuns])

  // Nothing analysed yet (or the agent can't be reached): the upload screen stands alone.
  if (runs.length === 0 && unfinished.length === 0 && (error || (drawings && drawings.length === 0))) return null

  const filter = query.trim().toLowerCase()
  const matches = (name: string) => name.toLowerCase().includes(filter)
  const shown = (drawings ?? []).filter((d) => matches(d.fileName))
  const shownRuns = runs.filter((r) => matches(r.fileName))
  const openingDrawing = drawings?.find((d) => d.jobId === opening)

  return (
    <section className="recent" aria-labelledby="recent-title">
      <header className="recent-head">
        <h2 className="ds-title" id="recent-title">Recent drawings</h2>
        {drawings && <span className="ds-count">{drawings.length}</span>}
        {drawings && drawings.length >= SEARCH_FROM && (
          <input className="recent-search" type="search" placeholder="Find a drawing" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Find a drawing" />
        )}
      </header>

      {unfinished.map((r) => (
        <p className="ds-callout recent-error" key={r.runId} role="status">
          A drawing you started did not finish: {r.fileName}. You can run it again.
          <button type="button" className="recent-dismiss" onClick={() => setUnfinished((prev) => prev.filter((x) => x.runId !== r.runId))}>Dismiss</button>
        </p>
      ))}

      {!drawings && runs.length === 0 ? (
        <p className="ds-meta recent-message" role="status">Loading your drawings…</p>
      ) : shown.length === 0 && shownRuns.length === 0 ? (
        <p className="ds-meta recent-message">No drawing matches “{query}”.</p>
      ) : (
        <ul className="recent-list">
          {shownRuns.map((r) => (
            <li className="ds-group" key={r.runId}>
              <button className="recent-row" type="button" onClick={() => onFollow(r)} title={`Follow the analysis of ${r.fileName}`}>
                <Icon name="doc" className="recent-icon" />
                <span className="recent-text">
                  <strong>{r.fileName}</strong>
                  <small className="ds-meta">Analysis in progress · click to follow it</small>
                </span>
                <span className="ds-pill ds-pill--selected">
                  <Spinner label={r.state === 'running' ? 'Running' : r.ahead ? `Queued: ${r.ahead} ahead` : 'Queued: next up'} />
                </span>
              </button>
            </li>
          ))}
          {shown.map((d) => {
            const busy = opening === d.jobId
            const date = formatDate(d.updatedAt)
            return (
              <li className="ds-group" key={d.jobId}>
                <button className="recent-row" type="button" onClick={() => onOpen(d)} disabled={opening !== null} aria-busy={busy} title={`Open ${d.fileName} with its nodes and worksheets`}>
                  <Icon name="doc" className="recent-icon" />
                  <span className="recent-text">
                    <strong>{d.fileName}</strong>
                    <small className="ds-meta">
                      {d.nodes} node{d.nodes === 1 ? '' : 's'}
                      {d.consolidated ? ' (reduced)' : ''} · {worksheetLine(d)}
                      {date && ` · ${date}`}
                    </small>
                  </span>
                  {d.source === 'harness' && <span className="ds-pill ds-pill--neutral">Harness run</span>}
                  {d.has3dView && <span className="ds-pill ds-pill--neutral">3D</span>}
                  {busy ? <Icon name="clock" className="recent-icon" /> : <Icon name="arrow" className="recent-icon" />}
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <p className="ds-meta recent-status" role="status">{openingDrawing && `Opening ${openingDrawing.fileName}…`}</p>
      {openError && <p className="ds-callout recent-error" role="alert">{openError}</p>}
    </section>
  )
}
