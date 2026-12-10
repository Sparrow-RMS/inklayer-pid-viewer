import { useEffect, useState } from 'react'
import { listSavedDrawings, type SavedDrawing } from '../lib/libraryApi'
import Icon from './Icon'
import './RecentDrawings.css'

export interface RecentDrawingsProps {
  onOpen: (drawing: SavedDrawing) => void
  /** The drawing being opened, to show its row as busy. */
  opening: string | null
  /** Why the last open failed, shown under the list. */
  openError: string | null
}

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
export default function RecentDrawings({ onOpen, opening, openError }: RecentDrawingsProps) {
  const [drawings, setDrawings] = useState<SavedDrawing[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')

  useEffect(() => {
    let cancelled = false
    listSavedDrawings().then(
      (list) => !cancelled && setDrawings(list),
      (err) => !cancelled && setError(err instanceof Error ? err.message : String(err)),
    )
    return () => {
      cancelled = true
    }
  }, [])

  // Nothing analysed yet (or the agent can't be reached): the upload screen stands alone.
  if (error || (drawings && drawings.length === 0)) return null

  const filter = query.trim().toLowerCase()
  const shown = (drawings ?? []).filter((d) => d.fileName.toLowerCase().includes(filter))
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

      {!drawings ? (
        <p className="ds-meta recent-message" role="status">Loading your drawings…</p>
      ) : shown.length === 0 ? (
        <p className="ds-meta recent-message">No drawing matches “{query}”.</p>
      ) : (
        <ul className="recent-list">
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
