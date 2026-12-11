import { createContext, Fragment, useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { getToken } from '../lib/agentClient'
import { pickNodeColor } from '../lib/annotationFromNode'
import {
  GUIDEWORDS,
  PARAMETERS,
  RECOMMENDATION_STATUSES,
  addCause,
  addConsequence,
  addRecommendation,
  addSafeguard,
  attachLegacyRows,
  clearNeedsReview,
  createDeviations,
  decideProposal,
  deleteItem,
  dismissNote,
  getProposals,
  getUnassignedWorksheet,
  getWorksheet,
  riskOf,
  updateItem,
  worksheetNodeId,
  downloadWorksheetXlsx,
  type Cause,
  type Consequence,
  type Deviation,
  type ItemKind,
  type Proposal,
} from '../lib/hazopApi'
import type { GenerateState } from '../lib/useWorksheetGeneration'
import { DENIED, useRole } from '../lib/role'
import Spinner from '../design/Spinner'
import type { ReviewedNode } from './ChatPanel'
import Icon from './Icon'
import Popover from './Popover'
import { Notes, OriginPill, RiskPill, RowMenu } from './worksheet/Cells'
import Messages from './worksheet/Messages'
import { ordered, without, type DeletedItem } from './worksheet/model'
import ProposalCard from './worksheet/ProposalCard'
import { CommentsLayer, Pins, useThreads } from './WorksheetComments'
import RecommendationAdder, { type RecommendationSuggestion } from './RecommendationAdder'
import './HazopWorksheet.css'

export interface HazopWorksheetProps {
  node: ReviewedNode
  /** Null while the PDF's hash is still being computed. */
  studyId: string | null
  /** Room to leave on the right for the chat panel, in px. */
  rightOffset: number
  onClose: () => void
  escapeEnabled?: boolean
  onDeleteCommitted?: () => void
  onDeleteFailed?: (message: string) => void
  /** Called with the node's deviation count and how many need review, after every load or change. */
  onRowsChanged: (nodeId: string, count: number, flagged: number) => void
  /** Changes when something outside the worksheet (a review decision, a finished Generate) may have changed the rows. */
  refreshKey: number
  /** Generate for this node lives in App, so closing the worksheet does not lose it. */
  generate?: GenerateState
  onGenerate: () => void
  onClearGenerate: () => void
  /** Study-package documents still missing; null while unknown. */
  packageMissing?: string[] | null
  onOpenPackage?: () => void
  /** Viewers: editable cells render as plain text and the add / delete buttons are gone. Excel export stays. */
  readOnly?: boolean
  /** Admin ticked "Send to Sparrow" on a comment: the message to put in the chat. */
  onSendToAgent?: (message: string, display: string) => void
  /** The chat is mid-run, so "Send to Sparrow" is off. */
  agentBusy?: boolean
  /** The drawing's nodes, to show a node chip on each suggested recommendation. */
  allNodes?: ReviewedNode[]
  /** Scroll to this item (a data-anchor like "recommendations:id") and tint it; a new `seq` repeats it. */
  focus?: { anchor: string; seq: number } | null
}

const ReadOnlyContext = createContext(false)

/** Text that turns into a textarea on click and saves on blur (Esc cancels). */
function EditableText({ value, placeholder, onSave, className }: { value: string; placeholder: string; onSave: (v: string) => void; className?: string }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)
  const readOnly = useContext(ReadOnlyContext)
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (editing) ref.current?.focus()
  }, [editing])
  const start = () => {
    setDraft(value)
    setEditing(true)
  }
  if (readOnly) return <span className={`ws-text ${className ?? ''}`}>{value}</span>
  if (!editing) {
    return (
      <span
        className={`ws-text ${value ? '' : 'ws-placeholder'} ${className ?? ''}`}
        role="button"
        tabIndex={0}
        title="Click to edit"
        onClick={start}
        onKeyDown={(e) => e.key === 'Enter' && start()}
      >
        {value || placeholder}
      </span>
    )
  }
  const finish = (save: boolean) => {
    setEditing(false)
    if (save && draft.trim() !== value.trim()) onSave(draft.trim())
  }
  return (
    <textarea
      ref={ref}
      className="ws-edit"
      aria-label={placeholder}
      value={draft}
      rows={Math.min(6, Math.max(2, Math.ceil(draft.length / 40)))}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => finish(true)}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          finish(false)
        }
        if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) finish(true)
      }}
    />
  )
}

function Rating({ value, label, onChange }: { value: number | null; label: string; onChange: (v: number | null) => void }) {
  if (useContext(ReadOnlyContext)) return <span aria-label={label}>{value ?? '—'}</span>
  return (
    <select className="ds-ws-select ws-rating" aria-label={label} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">—</option>
      {[1, 2, 3, 4, 5].map((n) => (
        <option key={n} value={n}>
          {n}
        </option>
      ))}
    </select>
  )
}

/** One table row per consequence (or per cause / deviation that has none yet). */
interface Row {
  dev: Deviation
  devNo: string
  devSpan: number // 0 = covered by a row above
  group: boolean
  cause: Cause | null
  causeNo: string
  causeSpan: number
  cons: Consequence | null
  consNo: string
}

function layout(deviations: Deviation[], reviewOnly = false): Row[] {
  const rows: Row[] = []
  let previousParameter: string | undefined
  deviations.forEach((dev, i) => {
    if (reviewOnly && !dev.needsReview) return
    const parameter = dev.parameter.trim().toLowerCase()
    const devNo = `${i + 1}`
    const start = rows.length
    const causes = dev.causes.length ? dev.causes : [null]
    causes.forEach((cause, j) => {
      const causeNo = cause ? `${devNo}.${j + 1}` : ''
      const conses = cause?.consequences.length ? cause.consequences : [null]
      conses.forEach((cons, k) => {
        rows.push({ dev, devNo, devSpan: 0, group: rows.length === start && parameter !== previousParameter, cause, causeNo, causeSpan: k === 0 ? conses.length : 0, cons, consNo: cons ? `${causeNo}.${k + 1}` : '' })
      })
    })
    rows[start].devSpan = rows.length - start
    previousParameter = parameter
  })
  return rows
}

const DELETE_WAIT_MS = 8000
const worksheetWrites = new Map<string, Promise<unknown>>()

/** Wait for earlier writes, including a delete sent while leaving and reopening a worksheet. */
function write<T>(key: string, action: () => Promise<T>): Promise<T> {
  const previous = worksheetWrites.get(key)
  const result = previous ? previous.then(action, action) : action()
  worksheetWrites.set(key, result)
  const clear = () => {
    if (worksheetWrites.get(key) === result) worksheetWrites.delete(key)
  }
  void result.then(clear, clear)
  return result
}

interface PendingDelete extends DeletedItem {
  message: string
  send: (pageHiding: boolean) => void
}

export default function HazopWorksheet({ node, studyId, rightOffset, onClose, escapeEnabled = true, onDeleteCommitted, onDeleteFailed, onRowsChanged, refreshKey, generate, onGenerate, onClearGenerate, packageMissing, onOpenPackage, readOnly = false, onSendToAgent, agentBusy, allNodes = [], focus = null }: HazopWorksheetProps) {
  const { isAdmin } = useRole()
  const nodeId = worksheetNodeId(node)
  const writeKey = JSON.stringify([studyId, nodeId, node.nodeUuid])
  const [deviations, setDeviations] = useState<Deviation[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [writes, setWrites] = useState(0)
  const busy = writes > 0
  const [exporting, setExporting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [reviewOnly, setReviewOnly] = useState(false)
  const [proposalsOpen, setProposalsOpen] = useState<boolean | null>(null)
  const [legacyOpen, setLegacyOpen] = useState(false)
  const [hidden, setHidden] = useState<DeletedItem[]>([])
  const [pending, setPending] = useState<PendingDelete | null>(null)
  const pendingRef = useRef<PendingDelete | null>(null)
  const timer = useRef(0)
  const mounted = useRef(false)
  const [proposals, setProposals] = useState<Proposal[]>([])
  const [unassigned, setUnassigned] = useState<Deviation[]>([])
  const [checks, setChecks] = useState(0) // bumped to reload after a proposal decision or "Check again"
  const latest = useRef<Deviation[]>([]) // the newest list, so a slow request never builds on an older copy
  const edits = useRef(0) // counts local edits; a GET that started before one is out of date
  const loadedAt = useRef<string | null>(null) // when the rows on screen were requested: "Mark node reviewed" sends it as seenAt
  const nodeUuid = node.nodeUuid
  const generating = generate?.status === 'running'
  const generated = generate?.result
  const proposed = (generated?.proposedRows ?? 0) + (generated?.proposedCauses ?? 0)
  // The consequence whose "+ recommendation" box is open, and the drawing's other recommendations it suggests from.
  const [adding, setAdding] = useState<string | null>(null)
  const [drawingDeviations, setDrawingDeviations] = useState<Deviation[] | null>(null)

  const hazop = node.shapeType === 'hazop' ? node.hazop : undefined
  const sorted = useMemo(() => ordered(deviations), [deviations])
  const shown = useMemo(() => hidden.reduce(without, sorted), [hidden, sorted])
  const allRows = useMemo(() => layout(shown), [shown])
  const rows = useMemo(() => reviewOnly ? layout(shown, true) : allRows, [reviewOnly, shown, allRows])
  const comments = useThreads(studyId, nodeId)
  /** data-anchor -> row number, for the comment quote line and the message to Sparrow. */
  const anchorLabels = useMemo(() => {
    const labels: Record<string, string> = {}
    for (const r of allRows) {
      labels[`deviations:${r.dev.id}`] = `${r.devNo} deviation`
      if (r.cause) labels[`causes:${r.cause.id}`] = `${r.causeNo} cause`
      if (!r.cons) continue
      labels[`consequences:${r.cons.id}`] = `${r.consNo} consequence`
      r.cons.safeguards.forEach((s, m) => (labels[`safeguards:${s.id}`] = `${r.consNo}.${m + 1} safeguard`))
      r.cons.recommendations.forEach((rec, m) => (labels[`recommendations:${rec.id}`] = `${r.consNo} recommendation ${m + 1}`))
    }
    return labels
  }, [allRows])

  const commit = useCallback(
    (next: Deviation[]) => {
      latest.current = next
      setDeviations(next)
      onRowsChanged(nodeId, next.length, next.filter((d) => d.needsReview).length)
    },
    [nodeId, onRowsChanged],
  )

  useEffect(() => {
    if (!studyId) return
    let cancelled = false
    const load = async () => {
      await worksheetWrites.get(writeKey)?.catch(() => {})
      if (cancelled) return
      const startedAt = new Date().toISOString()
      const startedEdits = edits.current
      try {
        const loaded = await getWorksheet(studyId, nodeId, nodeUuid)
        if (cancelled) return
        if (edits.current !== startedEdits) return setChecks((c) => c + 1) // an edit landed meanwhile: this copy may lack it, so load again after it
        loadedAt.current = startedAt
        commit(loaded)
        setError(null)
      } catch (err) {
        if (!cancelled) setError(`${(err as Error).message}. Is the agent server running (\`uv run hazop-agent serve\` in agent/)?`)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [studyId, nodeId, nodeUuid, commit, refreshKey, checks, writeKey])

  useEffect(() => {
    if (!studyId) return
    let cancelled = false
    getProposals(studyId, nodeId, nodeUuid).then((p) => !cancelled && setProposals(p), () => {}) // older servers have no proposals route
    getUnassignedWorksheet(studyId).then((r) => !cancelled && setUnassigned(r), () => {})
    return () => {
      cancelled = true
    }
  }, [studyId, nodeId, nodeUuid, refreshKey, checks])

  // Every recommendation of the drawing, fetched the first time a "+ recommendation" box opens.
  useEffect(() => {
    if (!adding || drawingDeviations || !studyId) return
    getWorksheet(studyId).then(setDrawingDeviations, () => setDrawingDeviations([]))
  }, [adding, drawingDeviations, studyId])
  const suggestionPool = useMemo<RecommendationSuggestion[] | null>(() => {
    if (!adding || !drawingDeviations) return null
    const here = deviations.flatMap((d) => d.causes.flatMap((c) => c.consequences)).find((q) => q.id === adding)
    const taken = new Set((here?.recommendations ?? []).map((r) => r.text.trim().toLowerCase()))
    const seen = new Set<string>()
    // This node from the live copy (it may have unsaved-to-the-list edits), the rest from the drawing.
    return [...deviations, ...drawingDeviations.filter((d) => d.nodeId !== nodeId)].flatMap((d) =>
      d.causes.flatMap((c) =>
        c.consequences.flatMap((q) =>
          q.recommendations.flatMap((r) => {
            const key = r.text.trim().toLowerCase()
            if (!key || taken.has(key) || seen.has(key)) return []
            seen.add(key)
            return [{ text: r.text.trim(), owner: r.owner, status: r.status, node: allNodes.find((n) => worksheetNodeId(n) === d.nodeId) }]
          }),
        ),
      ),
    )
  }, [adding, drawingDeviations, deviations, nodeId, allNodes])

  // "Show in worksheet": once the rows are in, scroll to the item and tint it for 3 s.
  useEffect(() => {
    if (!focus || loading) return
    const el = document.querySelector<HTMLElement>(`.hazop-table [data-anchor="${CSS.escape(focus.anchor)}"]`)
    if (!el) return
    el.scrollIntoView({ block: 'center' })
    el.classList.add('ws-focus')
    const timer = setTimeout(() => el.classList.remove('ws-focus'), 3000)
    return () => {
      clearTimeout(timer)
      el.classList.remove('ws-focus')
    }
  }, [focus, loading])

  useEffect(() => {
    if (!escapeEnabled) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      if (document.activeElement instanceof HTMLTextAreaElement || document.activeElement instanceof HTMLInputElement) return
      onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [escapeEnabled, onClose])

  const sendDelete = useCallback((pageHiding = false) => {
    window.clearTimeout(timer.current)
    const item = pendingRef.current
    if (!item) return
    pendingRef.current = null
    if (mounted.current) setPending(null)
    item.send(pageHiding)
  }, [])

  useEffect(() => {
    mounted.current = true
    const pageHide = () => sendDelete(true)
    window.addEventListener('pagehide', pageHide)
    window.addEventListener('inklayer:flush-deletes', pageHide)
    return () => {
      window.removeEventListener('pagehide', pageHide)
      window.removeEventListener('inklayer:flush-deletes', pageHide)
      mounted.current = false
      sendDelete()
    }
  }, [sendDelete])

  /** Serializes edits so a delayed response cannot restore data from before a later edit. */
  const mutate = async (action: () => Promise<void>) => {
    setWrites((count) => count + 1)
    try {
      await write(writeKey, action)
      if (mounted.current) { setError(null); setDeleteError(null) }
      return true
    } catch (err) {
      if (mounted.current) setError((err as Error).message)
      return false
    } finally {
      if (mounted.current) setWrites((count) => count - 1)
    }
  }

  /** The server returns the refreshed deviation(s), which replace the local copy. */
  const change = (action: () => Promise<Deviation | Deviation[] | undefined>) => mutate(async () => {
    const result = await action()
    if (!result || !mounted.current) return
    const updated = Array.isArray(result) ? result : [result]
    const merged = new Map(latest.current.map((d) => [d.id, d]))
    for (const d of updated) merged.set(d.id, d)
    edits.current++
    commit([...merged.values()])
  })

  const edit = (kind: ItemKind, id: string, fields: Record<string, string | number | null>) => change(() => updateItem(kind, id, fields))

  const remove = (kind: ItemKind, id: string, label: string) => {
    sendDelete()
    setDeleteError(null)
    const cascades = kind === 'deviations' || kind === 'causes' || kind === 'consequences'
    const token = getToken()
    const sameSession = () => getToken() === token
    const item: PendingDelete = {
      kind,
      id,
      message: `Deleted ${label}${cascades ? ' and everything under it' : ''}.`,
      send: (pageHiding) => {
        if (!sameSession()) {
          if (mounted.current) setHidden((items) => items.filter((entry) => entry !== item))
          return
        }
        if (mounted.current) setWrites((count) => count + 1)
        // Start immediately on pagehide, while the browser can still accept a keepalive request.
        const keepalive = pageHiding ? deleteItem(kind, id, true) : undefined
        void keepalive?.catch(() => {})
        void write(writeKey, async () => {
          if (!sameSession()) return
          await (keepalive ?? deleteItem(kind, id, true))
          if (!sameSession()) return
          if (!mounted.current) {
            onDeleteCommitted?.()
            return
          }
          edits.current++
          commit(without(latest.current, item))
          comments.reload()
          setDrawingDeviations(null)
          setChecks((count) => count + 1)
        }).catch((err: Error) => {
          if (!sameSession()) return
          if (mounted.current) setDeleteError(err.message)
          else onDeleteFailed?.(err.message)
        }).finally(() => {
          if (mounted.current) {
            setHidden((items) => items.filter((entry) => entry !== item))
            setWrites((count) => count - 1)
          }
        })
      },
    }
    pendingRef.current = item
    setPending(item)
    setHidden((items) => [...items, item])
    timer.current = window.setTimeout(sendDelete, DELETE_WAIT_MS)
  }

  const undoDelete = () => {
    window.clearTimeout(timer.current)
    const item = pendingRef.current
    if (!item) return
    pendingRef.current = null
    setPending(null)
    setHidden((items) => items.filter((entry) => entry !== item))
  }

  const flagged = shown.filter((d) => d.needsReview)

  /** Clears the flag on the whole node; the server only clears rows flagged at or before what this screen has seen. */
  const markReviewed = () => {
    if (!window.confirm(`Mark all ${flagged.length} flagged deviation${flagged.length === 1 ? '' : 's'} of ${node.label} as reviewed?`)) return
    return mutate(async () => {
      const seenAt = flagged.map((d) => d.needsReviewAt ?? '').sort().pop() || loadedAt.current || new Date().toISOString()
      const result = await clearNeedsReview(studyId!, nodeId, nodeUuid ?? flagged[0].nodeUuid ?? null, seenAt)
      if (!mounted.current) return
      edits.current++
      commit(result)
    })
  }

  const mine = nodeUuid ? unassigned.filter((d) => d.nodeId === nodeId) : []

  /** The person confirms this node's older rows are its own; the server returns the node's rows with them. */
  const attachLegacy = () => mutate(async () => {
    const result = await attachLegacyRows(studyId!, nodeId, nodeUuid!, mine.map((d) => d.id))
    if (!mounted.current) return
    edits.current++
    commit(result)
    setUnassigned((rows) => rows.filter((d) => !mine.some((m) => m.id === d.id)))
  })

  const decide = (proposal: Proposal, action: 'accept' | 'reject' | 'undo') => mutate(async () => {
    try {
      await decideProposal(proposal.id, action)
      if (mounted.current) comments.reload()
    } finally {
      if (mounted.current) {
        edits.current++
        setChecks((c) => c + 1)
      }
    }
  })

  const addDeviation = () =>
    change(async () => (await createDeviations(studyId!, nodeId, node.label, [{ parameter: 'Flow', guideword: 'NO/LESS', deviation: '', causes: [] }], nodeUuid))[0])

  const consequences = shown.flatMap((d) => d.causes.flatMap((c) => c.consequences))
  const openRecs = consequences.flatMap((q) => q.recommendations).filter((r) => r.status !== 'closed').length
  const highRisk = consequences.filter((q) => ['high', 'very-high'].includes(riskOf(q)?.band ?? '')).length
  const waiting = proposals.filter((p) => p.status === 'pending')
  const decided = proposals.filter((p) => p.status !== 'pending')
  const proposalsShown = proposalsOpen ?? proposed > 0
  const missing = packageMissing ?? []
  const attention = flagged.length > 0 || proposals.length > 0 || unassigned.length > 0 || missing.length > 0

  return (
    <section className="ds-ws hazop-ws" style={{ right: rightOffset }} role="dialog" aria-label={`HAZOP worksheet for ${node.label}`}>
      <header className="ds-ws-head">
        <button className="ds-btn" type="button" onClick={onClose}>
          <Icon name="left" />
          Back to drawing
        </button>
        <div className="ds-ws-title">
          <div className="ds-ws-line">
            <span className="ds-node-chip" style={{ '--c': pickNodeColor(node.colorIndex) } as CSSProperties}>N{node.nodeNumber}</span>
            <h2 className="ds-title">{node.label.replace(/^N\d+\s*[-:·]?\s*/, '') || node.label}</h2>
          </div>
          <div className="ds-meta">Page {node.pageIndex + 1}</div>
        </div>
      </header>

      {hazop && (
        <details className="ds-disclosure ws-context">
          <summary>
            <Icon name="arrow" className="ds-chev" />
            <span className="ds-disclosure-title">Node context</span>
          </summary>
          <dl className="ds-ws-context">
            <dt>Design intent</dt>
            <dd>{hazop.designIntent || '—'}</dd>
            <dt>Design conditions</dt>
            <dd>
              {hazop.designConditions.pressure} · {hazop.designConditions.temperature} · {hazop.designConditions.material}
            </dd>
            <dt>Equipment</dt>
            <dd>{hazop.equipmentTags.join(', ') || '—'}</dd>
            {hazop.parameters.map((p) => (
              <Fragment key={`${p.parameter}:${p.name}`}>
                <dt>{p.name || p.parameter}</dt>
                <dd>
                  HIGH: {p.highSafeguards.join('; ') || '—'} · LOW: {p.lowSafeguards.join('; ') || '—'}
                </dd>
              </Fragment>
            ))}
            <dt>Interlocks</dt>
            <dd>{hazop.interlockRefs.join(', ') || '—'}</dd>
          </dl>
        </details>
      )}

      <div className="ds-ws-bar">
        {!readOnly && (
          <button className="ds-btn ds-btn--primary" type="button" onClick={addDeviation} disabled={busy || !studyId || loading}>
            Add deviation
          </button>
        )}
        <button
          className="ds-btn"
          type="button"
          onClick={onGenerate}
          disabled={busy || generating || !studyId || loading || !isAdmin}
          title={isAdmin ? "Draft this node's deviations, causes (with their valve / line tags), consequences, safeguards and recommendations from the drawing, the C&E table and the study package. Deviations already here are kept." : DENIED}
        >
          {generating ? 'Generating…' : 'Generate worksheet'}
        </button>
        <button className="ds-btn" type="button" onClick={() => { if (!studyId) return; setExporting(true); downloadWorksheetXlsx(studyId).catch((e) => setError(e.message)).finally(() => setExporting(false)) }} disabled={!studyId || hidden.length > 0} title="Every node of this drawing, one sheet each">
          {exporting ? 'Exporting…' : 'Export Excel'}
        </button>
        {busy && <Spinner label="Saving…" />}
        <span className="ds-meta ws-summary">
          {shown.length} deviations · {consequences.length} consequences · {openRecs} open recommendations · {highRisk} high risk{flagged.length > 0 && <> · {flagged.length} need review</>}
        </span>
        {!readOnly && flagged.length > 0 && (
          <Popover label="More worksheet actions" trigger={({ open, toggle, ref, id }) => (
            <button className="ds-btn ds-btn--icon" type="button" ref={ref} onClick={toggle} aria-label="More worksheet actions" aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined}>
              <Icon name="more" />
            </button>
          )}>
            <button role="menuitem" type="button" onClick={markReviewed} disabled={busy || !studyId || loading || hidden.length > 0}>
              Mark node reviewed ({flagged.length})
            </button>
          </Popover>
        )}
      </div>

      <div className="ds-strip" role="group" aria-label="What needs attention">
        <span className="ds-strip-label">Needs attention</span>
        {flagged.length > 0 && (
          <button className="ds-chipbtn" type="button" aria-pressed={reviewOnly} onClick={() => setReviewOnly(!reviewOnly)}>
            <span className="ds-pill ds-pill--pending"><Icon name="warn" />{flagged.length} need{flagged.length === 1 ? 's' : ''} review</span>
          </button>
        )}
        {proposals.length > 0 && (
          <button className="ds-chipbtn" type="button" aria-pressed={proposalsShown} onClick={() => setProposalsOpen(!proposalsShown)}>
            <span className="ds-pill ds-pill--selected"><Icon name="clock" />{waiting.length
              ? `${waiting.length} proposal${waiting.length === 1 ? '' : 's'} waiting`
              : `${decided.length} proposal${decided.length === 1 ? '' : 's'} decided`}</span>
          </button>
        )}
        {unassigned.length > 0 && (
          <button className="ds-chipbtn" type="button" aria-pressed={legacyOpen} onClick={() => setLegacyOpen(!legacyOpen)}>
            <span className="ds-pill ds-pill--neutral">{unassigned.length} legacy row{unassigned.length === 1 ? ' needs' : 's need'} an owner</span>
          </button>
        )}
        {missing.length > 0 && onOpenPackage && (
          <button className="ds-chipbtn" type="button" onClick={onOpenPackage} title={`Missing: ${missing.join(', ')}`}>
            <span className="ds-pill ds-pill--pending"><Icon name="warn" />Study package: {missing.length} missing</span>
          </button>
        )}
        {reviewOnly && <button className="ds-btn ds-btn--text" type="button" onClick={() => setReviewOnly(false)}>Show all rows</button>}
        {!attention && <span className="ds-meta">Nothing needs attention.</span>}
      </div>
      <Messages error={deleteError ?? error} generate={generate} proposed={proposed} onClearGenerate={onClearGenerate} onCheckAgain={() => { onClearGenerate(); setChecks((c) => c + 1) }} />

      {((proposalsShown && proposals.length > 0) || (legacyOpen && unassigned.length > 0)) && (
        <div className="ws-panels">
          {proposalsShown && proposals.length > 0 && (
            <section className="ds-ws-panel" aria-label="Proposed by Generate">
              <h3 className="ds-ws-h">Proposed by Generate ({waiting.length})</h3>
              {waiting.map((p) => <ProposalCard key={p.id} proposal={p} deviations={shown} busy={busy} readOnly={readOnly} onDecide={(action) => decide(p, action)} />)}
              {decided.length > 0 && (
                <details className="ws-decided">
                  <summary>Decided ({decided.length})</summary>
                  {decided.map((p) => <ProposalCard key={p.id} proposal={p} deviations={shown} busy={busy} readOnly={readOnly} onDecide={(action) => decide(p, action)} />)}
                </details>
              )}
            </section>
          )}
          {legacyOpen && unassigned.length > 0 && (
            <section className="ds-ws-panel" aria-label="Legacy rows">
              <p>These rows are not attached to this node because their historical owner cannot be proven.</p>
              <ul className="ds-ws-list">{unassigned.map((row) => <li key={row.id}>{row.nodeLabel || row.nodeId}: {row.parameter} · {row.deviation}</li>)}</ul>
              {!readOnly && mine.length > 0 && <button className="ds-btn" type="button" onClick={attachLegacy} disabled={busy}>Attach {mine.length} row{mine.length === 1 ? '' : 's'} to this node</button>}
            </section>
          )}
        </div>
      )}

      <CommentsLayer comments={comments} studyId={studyId} nodeTitle={`Node ${node.nodeNumber} · ${node.label}`} labels={anchorLabels} deviations={shown} onSendToAgent={onSendToAgent} agentBusy={agentBusy} overlaysSuspended={!escapeEnabled}>
        <ReadOnlyContext.Provider value={readOnly}>
        <datalist id="hazop-parameters">
          {PARAMETERS.map((p) => (
            <option key={p} value={p} />
          ))}
        </datalist>
        <table className="hazop-table ws-grid ds-table">
          <thead>
            <tr>
              <th className="ds-sticky">Deviation</th>
              <th>Cause</th>
              <th>Consequence</th>
              <th>Safeguards</th>
              <th title="Severity, 1–5">S</th>
              <th title="Likelihood, 1–5">L</th>
              <th title="Risk rating, S × L (example 5×5 matrix)">Risk</th>
              <th>Recommendations</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const { dev, cause, cons } = r
              const risk = cons ? riskOf(cons) : null
              return (
                <Fragment key={`${dev.id}:${cause?.id ?? '-'}:${cons?.id ?? '-'}`}>
                {r.group && (
                  <tr className="ds-group-row"><td className="ds-sticky">{dev.parameter || 'Unspecified parameter'}</td><td colSpan={7} /></tr>
                )}
                <tr>
                  {r.devSpan > 0 && (
                      <td rowSpan={r.devSpan} className="ws-dev ds-sticky" data-anchor={`deviations:${dev.id}`}>
                        <div className="ds-ws-meta">
                          <span className="ds-ws-no">{r.devNo}.</span>
                          {!readOnly && (
                            <input
                              key={dev.parameter}
                              className="ds-ws-select ds-ws-param"
                              aria-label="Parameter"
                              list="hazop-parameters"
                              defaultValue={dev.parameter}
                              onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== dev.parameter && edit('deviations', dev.id, { parameter: e.target.value.trim() })}
                            />
                          )}
                          {readOnly ? <span className="ds-gw">{dev.guideword}</span> : (
                            <select className="ds-ws-select ds-gw" aria-label="Guide word" value={dev.guideword} onChange={(e) => edit('deviations', dev.id, { guideword: e.target.value })}>
                              {[...new Set([...GUIDEWORDS, dev.guideword].filter(Boolean))].map((g) => (
                                <option key={g} value={g}>{g}</option>
                              ))}
                            </select>
                          )}
                        </div>
                        <div className="ds-ws-top">
                          <div className="ds-ws-grow">
                            <EditableText value={dev.deviation} placeholder="Describe the deviation" onSave={(v) => edit('deviations', dev.id, { deviation: v })} />
                            <OriginPill origin={dev.origin} edited={dev.edited} />
                            {dev.needsReview && (
                              <span className="ds-pill ds-pill--pending" title={dev.needsReview}>
                                <Icon name="warn" />
                                Needs review
                              </span>
                            )}
                          </div>
                          {!readOnly && (
                            <RowMenu label={`Actions for deviation ${r.devNo}`} disabled={busy}>
                              <button role="menuitem" type="button" onClick={() => change(() => addCause(dev.id))}>Add cause</button>
                              <button role="menuitem" type="button" onClick={() => remove('deviations', dev.id, `deviation ${r.devNo}`)}>Delete deviation {r.devNo}</button>
                            </RowMenu>
                          )}
                        </div>
                        <Pins anchor={`deviations:${dev.id}`} />
                        <Notes notes={dev.notes} busy={busy} readOnly={readOnly} onDismiss={(id) => change(() => dismissNote(id))} />
                      </td>
                  )}
                  {r.causeSpan > 0 && (
                    <td rowSpan={r.causeSpan} className="ws-cause" data-anchor={cause ? `causes:${cause.id}` : undefined}>
                      {cause ? (
                        <>
                          <div className="ds-ws-top">
                            <div className="ds-ws-grow">
                              <span className="ds-ws-no">{r.causeNo}.</span>
                              <EditableText value={cause.text} placeholder="Describe the cause" onSave={(v) => edit('causes', cause.id, { text: v })} />
                              <OriginPill origin={cause.origin} edited={cause.edited} />
                            </div>
                            {!readOnly && (
                              <RowMenu label={`Actions for cause ${r.causeNo}`} disabled={busy}>
                                <button role="menuitem" type="button" onClick={() => change(() => addConsequence(cause.id))}>Add consequence</button>
                                <button role="menuitem" type="button" onClick={() => remove('causes', cause.id, `cause ${r.causeNo}`)}>Delete cause {r.causeNo}</button>
                              </RowMenu>
                            )}
                          </div>
                          <Pins anchor={`causes:${cause.id}`} />
                          <Notes notes={cause.notes} busy={busy} readOnly={readOnly} onDismiss={(id) => change(() => dismissNote(id))} />
                        </>
                      ) : readOnly ? null : (
                        <span className="ds-meta">Add a cause from the deviation’s menu.</span>
                      )}
                    </td>
                  )}
                  <td className="ws-cons" data-anchor={cons ? `consequences:${cons.id}` : undefined}>
                    {cons ? (
                      <>
                        <div className="ds-ws-top">
                          <div className="ds-ws-grow">
                            <span className="ds-ws-no">{r.consNo}.</span>
                            <EditableText value={cons.text} placeholder="Describe the consequence" onSave={(v) => edit('consequences', cons.id, { text: v })} />
                          </div>
                          {!readOnly && (
                            <RowMenu label={`Actions for consequence ${r.consNo}`} disabled={busy}>
                              <button role="menuitem" type="button" onClick={() => remove('consequences', cons.id, `consequence ${r.consNo}`)}>Delete consequence {r.consNo}</button>
                            </RowMenu>
                          )}
                        </div>
                        <Pins anchor={`consequences:${cons.id}`} />
                      </>
                    ) : cause && !readOnly ? (
                      <span className="ds-meta">Add a consequence from the cause’s menu.</span>
                    ) : null}
                  </td>
                  <td className="ws-list">
                    {cons && (
                      <>
                        {cons.safeguards.map((s, m) => (
                          <div key={s.id} className="ws-item" data-anchor={`safeguards:${s.id}`}>
                            <span className="ds-ws-no">
                              {r.consNo}.{m + 1}.
                            </span>
                            <EditableText value={s.text} placeholder="Safeguard" onSave={(v) => edit('safeguards', s.id, { text: v })} />
                            <Pins anchor={`safeguards:${s.id}`} />
                            {!readOnly && (
                              <RowMenu label={`Actions for safeguard ${r.consNo}.${m + 1}`} disabled={busy}>
                                <button role="menuitem" type="button" onClick={() => remove('safeguards', s.id, `safeguard ${r.consNo}.${m + 1}`)}>Delete safeguard</button>
                              </RowMenu>
                            )}
                          </div>
                        ))}
                        {!readOnly && (
                          <button className="ds-btn ds-btn--text ws-add" onClick={() => change(() => addSafeguard(cons.id))} disabled={busy}>
                            + safeguard
                          </button>
                        )}
                      </>
                    )}
                  </td>
                  <td className="ws-num">{cons && <Rating label="Severity" value={cons.severity} onChange={(v) => edit('consequences', cons.id, { severity: v })} />}</td>
                  <td className="ws-num">{cons && <Rating label="Likelihood" value={cons.likelihood} onChange={(v) => edit('consequences', cons.id, { likelihood: v })} />}</td>
                  <td className="ws-num">{risk ? <RiskPill band={risk.band} score={risk.score} /> : cons ? '—' : ''}</td>
                  <td className="ws-list">
                    {cons && (
                      <>
                        {cons.recommendations.map((rec, m) => (
                          <div key={rec.id} className="ws-item ws-rec" data-anchor={`recommendations:${rec.id}`}>
                            <Pins anchor={`recommendations:${rec.id}`} />
                            <EditableText value={rec.text} placeholder="Recommendation" onSave={(v) => edit('recommendations', rec.id, { text: v })} />
                            <div className="ws-rec-meta">
                              <EditableText value={rec.owner} placeholder="Owner" className="ws-owner" onSave={(v) => edit('recommendations', rec.id, { owner: v })} />
                              {readOnly ? (
                                <span>{rec.status}</span>
                              ) : (
                                <>
                                  <select aria-label="Status" value={rec.status} onChange={(e) => edit('recommendations', rec.id, { status: e.target.value })}>
                                    {RECOMMENDATION_STATUSES.map((st) => (
                                      <option key={st} value={st}>
                                        {st}
                                      </option>
                                    ))}
                                  </select>
                                  <RowMenu label={`Actions for recommendation ${r.consNo}.${m + 1}`} disabled={busy}>
                                    <button role="menuitem" type="button" onClick={() => remove('recommendations', rec.id, `recommendation ${r.consNo}.${m + 1}`)}>Delete recommendation</button>
                                  </RowMenu>
                                </>
                              )}
                            </div>
                          </div>
                        ))}
                        {!readOnly &&
                          (adding === cons.id ? (
                            <RecommendationAdder
                              pool={suggestionPool}
                              disabled={busy}
                              onAddNew={(text) => change(() => addRecommendation(cons.id, text)).then((ok) => ok && setAdding(null))}
                              // A copy is a new action for this consequence: the owner comes along, the status starts open.
                              onCopy={(s) => change(() => addRecommendation(cons.id, s.text, s.owner)).then((ok) => ok && setAdding(null))}
                              onCancel={() => setAdding(null)}
                            />
                          ) : (
                            <button className="ds-btn ds-btn--text ws-add" onClick={() => setAdding(cons.id)} disabled={busy}>
                              + recommendation
                            </button>
                          ))}
                      </>
                    )}
                  </td>
                </tr>
                </Fragment>
              )
            })}
          </tbody>
        </table>
        </ReadOnlyContext.Provider>
        {!loading && shown.length === 0 && (
          <div className="ds-empty ds-ws-empty">
            {readOnly ? 'No deviations yet.' : 'No deviations yet. Use “Generate worksheet” to draft them from the drawing, or add them one by one.'}
          </div>
        )}
        {!loading && shown.length > 0 && rows.length === 0 && <div className="ds-empty ds-ws-empty">No rows match this filter.</div>}
        {loading && <div className="ds-empty ds-ws-empty">Loading…</div>}
      </CommentsLayer>

      {pending && (
        <div className="ds-toast ws-delete-toast" role="status">
          <span>{pending.message}</span>
          <button className="ds-btn" type="button" onClick={undoDelete}>Undo</button>
        </div>
      )}
    </section>
  )
}
