import { useEffect, useMemo, useRef, useState } from 'react'
import { getWorksheet, worksheetNodeId, type Deviation, type Recommendation } from '../lib/hazopApi'
import type { ReviewedNode } from './ChatPanel'
import NodeChip from './NodeChip'
import { backdropClose } from '../lib/backdropClose'
import './RecommendationsModal.css'

type Filter = 'active' | 'all' | 'closed'
const FILTERS: { id: Filter; label: string }[] = [
  { id: 'active', label: 'Open and in progress' },
  { id: 'all', label: 'All' },
  { id: 'closed', label: 'Closed' },
]

interface Row {
  rec: Recommendation
  nodeId: string
  cause: string
  consequence: string
}

const rowsOf = (deviations: Deviation[]): Row[] =>
  deviations.flatMap((d) =>
    d.causes.flatMap((c) => c.consequences.flatMap((q) => q.recommendations.map((rec) => ({ rec, nodeId: d.nodeId, cause: c.text, consequence: q.text })))),
  )

/** Every recommendation of the drawing, grouped by node, each with the cause it answers. Only navigates: editing happens in the worksheet. */
export default function RecommendationsModal(props: {
  studyId: string
  nodes: ReviewedNode[]
  rightOffset: number
  onClose: () => void
  /** Closes this, opens the node's worksheet and focuses the recommendation. */
  onShow: (node: ReviewedNode, recommendationId: string) => void
}) {
  const [rows, setRows] = useState<Row[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<Filter>('active')
  const closeRef = useRef<HTMLButtonElement>(null)
  // Node groups the user folded (accordion); all start open.
  const [folded, setFolded] = useState<Set<string>>(new Set())
  const toggle = (key: string) => setFolded((f) => (f.has(key) ? new Set([...f].filter((k) => k !== key)) : new Set(f).add(key)))

  useEffect(() => {
    let cancelled = false
    getWorksheet(props.studyId)
      .then((d) => !cancelled && setRows(rowsOf(d)))
      .catch((e: Error) => !cancelled && setError(e.message))
    closeRef.current?.focus()
    return () => {
      cancelled = true
    }
  }, [props.studyId])

  const { onClose } = props
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const groups = useMemo(() => {
    const shown = (rows ?? []).filter((r) => (filter === 'all' ? true : filter === 'closed' ? r.rec.status === 'closed' : r.rec.status !== 'closed'))
    const known = new Set(props.nodes.map(worksheetNodeId))
    const byNode = props.nodes
      .map((node): { node: ReviewedNode | null; rows: Row[] } => ({ node, rows: shown.filter((r) => r.nodeId === worksheetNodeId(node)) }))
      .sort((a, b) => a.node!.nodeNumber - b.node!.nodeNumber)
    // A node renamed or merged away still has worksheet rows: list them last, with nothing to open.
    byNode.push({ node: null, rows: shown.filter((r) => !known.has(r.nodeId)) })
    return byNode.filter((g) => g.rows.length > 0)
  }, [rows, filter, props.nodes])
  const total = groups.reduce((n, g) => n + g.rows.length, 0)

  return (
    <div className="recs-backdrop" style={{ right: props.rightOffset }} {...backdropClose(onClose)}>
      <div className="recs" role="dialog" aria-modal="true" aria-label="Recommendations">
        <header className="recs-header">
          <h2>Recommendations</h2>
          <span className="recs-count">{total}</span>
          <span className="recs-spacer" />
          <label className="recs-filter">
            Status
            <select value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
              {FILTERS.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
          <button ref={closeRef} onClick={onClose}>
            Close
          </button>
        </header>
        <div className="recs-body">
          {error && <p className="recs-empty">{error}</p>}
          {!error && rows === null && <p className="recs-empty">Loading…</p>}
          {rows !== null && total === 0 && <p className="recs-empty">No recommendations match this filter.</p>}
          {groups.map(({ node, rows: groupRows }) => {
            const key = node ? String(node.nodeNumber) : 'unassigned'
            const open = !folded.has(key)
            return (
              <section key={key} className="recs-group">
                <h3>
                  <button className="recs-toggle" aria-expanded={open} aria-controls={`recs-${key}`} onClick={() => toggle(key)}>
                    <svg viewBox="0 0 16 16" aria-hidden="true" className={open ? 'open' : ''}>
                      <path d="M6 4l4 4-4 4" />
                    </svg>
                    {node && <NodeChip nodeNumber={node.nodeNumber} colorIndex={node.colorIndex} />}
                    <span>{node ? node.label.replace(/^N\d+\s+/, '') : 'Nodes no longer on the drawing'}</span>
                    <span className="recs-sub">{groupRows.length}</span>
                  </button>
                </h3>
                <div id={`recs-${key}`} hidden={!open}>
                  {groupRows.map((r) => (
                    <div key={r.rec.id} className="recs-row">
                      <div>
                        <div>{r.rec.text || <span className="recs-sub">(empty recommendation)</span>}</div>
                        <div className="recs-sub">
                          <span className={`recs-status recs-status-${r.rec.status.replace(' ', '-')}`}>{r.rec.status}</span>
                          {r.rec.owner && <> · Owner: {r.rec.owner}</>}
                        </div>
                      </div>
                      <div>
                        <div>{r.cause || <span className="recs-sub">(no cause text)</span>}</div>
                        {r.consequence && <div className="recs-sub">Consequence: {r.consequence}</div>}
                      </div>
                      {node ? <button onClick={() => props.onShow(node, r.rec.id)}>Show in worksheet</button> : <span />}
                    </div>
                  ))}
                </div>
              </section>
            )
          })}
        </div>
      </div>
    </div>
  )
}
