import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { pickNodeColor } from '../lib/annotationFromNode'
import { showZoomBox } from '../lib/drawingFocus'
import { harnessImage, type HarnessBox } from '../lib/harnessApi'
import { worksheetNodeId } from '../lib/hazopApi'
import { DENIED, useRole } from '../lib/role'
import Spinner from '../design/Spinner'
import Icon from './Icon'
import './ChatPanel.css'

export interface BBox {
  x: number
  y: number
  width: number
  height: number
}

export interface LinePoint {
  x: number
  y: number
}

interface ProposedNodeBase {
  pageIndex: number
  label: string
  description: string
  /** Step 3's node id, for pipeline nodes — keys the node's HAZOP worksheet. */
  nodeId?: string
  /** Persistent study-local identity used to bind worksheet writes and reads. */
  nodeUuid?: string
}

/** One member line's traced route inside a pipeline-clustered node —
 * `entityId` is step 1's id for that line, kept for traceability even though
 * nothing in the frontend needs to resolve it back further right now. */
export interface RouteSegment {
  entityId: string
  /** Ordered with the flow when `flow` is true. */
  points: LinePoint[]
  /** Set on routes traced from the drawing: whether the flow direction is known. */
  flow?: boolean
}

/** The HAZOP node-creation rules' Step 6 fields, as the agent's rules-based
 * step 3 writes them (agent/src/hazop_agent/pipeline/step3/build.py). */
export interface HazopBoundary {
  tag: string
  kind: string
  note: string
}

/** One parameter the node studies (node rules Step 6a), with its own safeguards. */
export interface HazopParameter {
  parameter: string
  name: string
  highSafeguards: string[]
  lowSafeguards: string[]
}

export interface HazopDeviation {
  guideword: string
  /** Step 6a parameter: flow, level, pressure, temperature, composition, mixing, … */
  parameter: string
  /** What deviates, e.g. "flow into ST-V303". */
  detail: string
  /** One item per cause, each naming where it happens. */
  causes: HazopCause[]
}

export interface HazopCause {
  /** e.g. "XV-001 fails closed on 16\"-HSD-065-A21A", or "not credible: …". */
  cause: string
  /** Valve tags, line numbers and equipment tags the cause happens at. */
  tags: string[]
  consequences: HazopConsequence[]
}

export interface HazopConsequence {
  /** What happens if the cause is not stopped: what is affected, and the harm. */
  consequence: string
  /** Tags / C&E rows that prevent or mitigate it. */
  safeguards: string[]
}

interface LevelSetpoint {
  point: string
  value: string
  unit: string
  source: string
  mode: string
}

export interface HazopDetails {
  localId: string
  name: string
  boundaryFrom: HazopBoundary[]
  boundaryTo: HazopBoundary[]
  equipmentTags: string[]
  designIntent: string
  designConditions: { pressure: string; temperature: string; material: string; source: string }
  levelSetpoints?: LevelSetpoint[]
  levelSetpointsByNode?: { nodeId: string; nodeName: string; setpoints: LevelSetpoint[] }[]
  controlLoops: string[]
  interlockRefs: string[]
  reliefDevices: { tag: string; setPressure: string }[]
  parameters: HazopParameter[]
  vacuumProtection: string | null
  keyDeviations: HazopDeviation[]
  operatingModes: string[]
  utilitiesAsSafeguards: string[]
  typicalOf: string | null
  typicalOfName: string | null
  differencesFromTypical: string[]
  revisedScope: boolean
  justification: { rule: string; reason: string }[]
  unverified: string[]
}

export type ProposedNode =
  | (ProposedNodeBase & { shapeType: 'path'; path: LinePoint[] })
  | (ProposedNodeBase & { shapeType: 'rect'; bbox: BBox })
  | (ProposedNodeBase & {
      /** A node produced by the agent's pipeline (a step3 /
       * step3-consolidated.json document). Unlike 'path'/'rect', it can carry
       * MULTIPLE traced routes — one per line entity the clustering folded
       * in — plus an overall bbox as a fallback for a node with no traced
       * line at all (a pure equipment/utility node). */
      shapeType: 'hazop'
      categories: string[]
      bbox: BBox
      routes: RouteSegment[]
      entityCount: number
      /** Step 1 ids of the node's members, for the 3D nodes view (PlantNodes3D). */
      entityIds?: string[]
      processCount: number
      /** Present on nodes built by the rules-based step 3. */
      hazop?: HazopDetails
    })

export type NodeStatus = 'pending' | 'accepted' | 'rejected'

/** colorIndex and nodeNumber are assigned once, when the node is first
 * proposed and painted onto the PDF, and stay fixed through accept/reject/
 * undo — colorIndex so the card's swatch always matches the shape already on
 * canvas, nodeNumber so InkLayer's own on-canvas hover label reads "#2 ·
 * Node 2" instead of an arbitrary, ever-climbing number.
 * mergedInto: when set, this node's shape has been repainted with another
 * node's identity (colorIndex/nodeNumber already point at the target) —
 * mergedInto just drives the "→ merged into Node N" note on the card. */
export type ReviewedNode = ProposedNode & { status: NodeStatus; colorIndex: number; nodeNumber: number; mergedInto?: number }

export type ChatMessage =
  | { id: string; role: 'user' | 'assistant'; kind: 'text'; text: string; /** Set for a worksheet comment: shown as this line, the full text folded under it. */ display?: string; /** A button under the message (admins only). */ action?: { label: string; onClick: () => void }; /** error: an alert with an icon; detail is the raw message, folded under `text`. */ tone?: 'error'; detail?: string }
  /** One per harness run: a numbered list of the agent's headings (text folded under each); `summary` replaces the latest heading once `done`. */
  | { id: string; role: 'assistant'; kind: 'thinking'; steps: { id: string; n: number; heading: string; text: string }[]; done: boolean; summary?: string }
  /** One per harness run and region, updated in place as more zooms of that region arrive (`region` null: the drawing as a whole). */
  | { id: string; role: 'assistant'; kind: 'zoom'; runId: string; region: string | null; zooms: { id: string; box: HarnessBox; dpi: number | null; image: string | null; label: string }[] }
  | { id: string; role: 'assistant'; kind: 'nodes'; nodes: ReviewedNode[] }

export interface ChatPanelProps {
  messages: ChatMessage[]
  isSending: boolean
  /** One status line under the messages (a spinner and these words). */
  status?: string | null
  onSend: (message: string) => void
  onNodeStatusChange: (messageId: string, nodeIndex: number, node: ReviewedNode, status: NodeStatus) => void
  collapsed: boolean
  onToggleCollapsed: () => void
  onOpenWorksheet: (node: ReviewedNode) => void
  /** Worksheet row count per node id, for the button label. */
  worksheetCounts: Record<string, number>
  /** Deviations flagged "needs review" per node id. */
  worksheetFlagged?: Record<string, number>
  /** Replaces the "Assistant" title in the header (the sidebar's tab bar). */
  tabs?: ReactNode
  /** Another tab is showing: no messages, read-only note or input row. */
  chatHidden?: boolean
  /** Rendered under the header (the other tabs' panels). */
  children?: ReactNode
}

let nextId = 0
export const makeMessageId = () => `msg-${Date.now()}-${nextId++}`

const list = (items: string[]) => (items.length ? items.join(', ') : '—')
const boundaries = (items: HazopBoundary[]) =>
  items.length ? items.map((b) => `${b.tag} (${b.kind}${b.note ? `, ${b.note}` : ''})`).join('; ') : '—'

/** The Step 6 table for one node, collapsed by default so the card list stays scannable. */
function HazopSheet({ h }: { h: HazopDetails }) {
  const setpointRow = ({ point, value, unit, mode, source }: LevelSetpoint, node = ''): [string, string] =>
    [`Level setpoint · ${node}${point}${mode.trim() ? ` (${mode})` : ''}`, `${value} ${unit} · ${source}`]
  const rows: [string, string][] = [
    ['Boundary from', boundaries(h.boundaryFrom)],
    ['Boundary to', boundaries(h.boundaryTo)],
    ['Equipment', list(h.equipmentTags)],
    ['Design conditions', `${h.designConditions.pressure} · ${h.designConditions.temperature} · ${h.designConditions.material}` +
      (h.designConditions.source ? ` (${h.designConditions.source})` : '')],
    ['Controls', list(h.controlLoops)],
    ['Interlocks', list(h.interlockRefs)],
    ['Relief devices', h.reliefDevices.length ? h.reliefDevices.map((r) => `${r.tag} @ ${r.setPressure}`).join(', ') : '—'],
    ...(h.levelSetpoints ?? []).map((point) => setpointRow(point)),
    ...(h.levelSetpointsByNode ?? []).flatMap(({ nodeId, nodeName, setpoints }) =>
      setpoints.map((point) => setpointRow(point, `${nodeId} ${nodeName} · `))),
    ...h.parameters.map((p): [string, string] => [p.name || p.parameter, `HIGH: ${list(p.highSafeguards)}; LOW: ${list(p.lowSafeguards)}`]),
    ...(h.vacuumProtection ? [['Vacuum', h.vacuumProtection] as [string, string]] : []),
    ['Operating modes', list(h.operatingModes)],
    ['Utilities (safeguards)', list(h.utilitiesAsSafeguards)],
  ]
  if (h.typicalOf) rows.push(['Typical of', `${h.typicalOfName ?? h.typicalOf} — differences: ${list(h.differencesFromTypical)}`])
  if (h.unverified.length) rows.push(['UNVERIFIED', list(h.unverified)])

  return (
    <details className="hazop-sheet">
      <summary>HAZOP node sheet</summary>
      <dl>
        {rows.map(([k, v]) => (
          <div key={k} className="hazop-sheet-row">
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      {h.keyDeviations.length > 0 && (
        <>
          <div className="hazop-sheet-heading">Key deviations</div>
          <ul>
            {h.keyDeviations.map((d, i) => (
              <li key={i}>
                <strong>{d.guideword} {d.detail || d.parameter}</strong>
                <ul>
                  {d.causes.map((c, j) => (
                    <li key={j}>
                      {c.cause}
                      {c.consequences.map((q, k) => (
                        <div key={k}>
                          → {q.consequence || 'consequence to describe'}
                          {q.safeguards.length > 0 && <> · safeguards: {q.safeguards.join(', ')}</>}
                        </div>
                      ))}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </>
      )}
      {h.justification.length > 0 && (
        <>
          <div className="hazop-sheet-heading">Justification</div>
          <ul>
            {h.justification.map((j, i) => (
              <li key={i}>
                <strong>{j.rule}</strong> {j.reason}
              </li>
            ))}
          </ul>
        </>
      )}
    </details>
  )
}

const f2 = (n: number) => n.toFixed(2)

/** A crop of the drawing: loaded with the sign-in token, shown only when it loads. */
function ZoomThumb({ runId, image, label }: { runId: string; image: string; label: string }) {
  const [src, setSrc] = useState<string | null | false>(null) // null: loading, false: failed
  useEffect(() => {
    let url: string | undefined
    let live = true
    harnessImage(runId, image).then((u) => (live ? setSrc((url = u)) : URL.revokeObjectURL(u)), () => live && setSrc(false))
    return () => {
      live = false
      if (url) URL.revokeObjectURL(url)
    }
  }, [runId, image])
  if (src === false) return null
  return src ? <img className="chat-zoom-img" src={src} alt={`Crop ${label}`} /> : <Spinner label="Loading crop…" />
}

function NodeCard({
  node,
  onStatusChange,
  onOpenWorksheet,
  canReview,
  worksheetCount,
  needsReview,
}: {
  node: ReviewedNode
  onStatusChange: (status: NodeStatus) => void
  onOpenWorksheet: () => void
  canReview: boolean
  worksheetCount: number
  needsReview: number
}) {
  return (
    <div className={`node-card node-card-${node.status}`} data-node-number={node.nodeNumber}>
      <div className="node-card-header">
        <span className="ds-node-chip" style={{ '--c': pickNodeColor(node.colorIndex) } as CSSProperties}>N{node.nodeNumber}</span>
        <span className="node-card-label">{node.label}</span>
        <span className="node-card-page">page {node.pageIndex + 1}</span>
        {node.status !== 'pending' && (
          <span className={`ds-pill ds-pill--${node.status}`}>
            <Icon name={node.status === 'accepted' ? 'check' : 'x'} />
            {node.status === 'accepted' ? 'Accepted' : 'Rejected'}
          </span>
        )}
      </div>
      {node.shapeType === 'hazop' && node.hazop && (node.hazop.revisedScope || node.hazop.typicalOf) && (
        <div className="node-card-badges">
          {node.hazop.revisedScope && <span className="node-badge node-badge-revised">New / modified scope</span>}
          {node.hazop.typicalOf && <span className="node-badge">Typical of {node.hazop.typicalOfName ?? node.hazop.typicalOf}</span>}
        </div>
      )}
      <p className="node-card-description">{node.description}</p>
      {node.mergedInto != null && <p className="node-card-merged">→ merged into Node {node.mergedInto}</p>}
      <div className="node-card-bbox">
        {node.shapeType === 'rect' ? (
          <>
            rect · x {node.bbox.x.toFixed(2)} · y {node.bbox.y.toFixed(2)} · w {node.bbox.width.toFixed(2)} · h{' '}
            {node.bbox.height.toFixed(2)}
          </>
        ) : node.shapeType === 'path' ? (
          <>path · {node.path.map((p) => `(${p.x.toFixed(2)}, ${p.y.toFixed(2)})`).join(' → ')}</>
        ) : (
          <>
            {node.categories.join(' · ')} · {node.entityCount} entit{node.entityCount === 1 ? 'y' : 'ies'} ·{' '}
            {node.processCount} process{node.processCount === 1 ? '' : 'es'} · {node.routes.length} traced line
            {node.routes.length === 1 ? '' : 's'}
          </>
        )}
      </div>
      {node.shapeType === 'hazop' && node.hazop && <HazopSheet h={node.hazop} />}
      <div className="node-card-actions">
        {node.status !== 'accepted' && <button onClick={() => onStatusChange('accepted')} disabled={!canReview} title={canReview ? undefined : DENIED}>Accept</button>}
        {node.status !== 'rejected' && <button onClick={() => onStatusChange('rejected')} disabled={!canReview} title={canReview ? undefined : DENIED}>Reject</button>}
        {node.status !== 'pending' && <button onClick={() => onStatusChange('pending')} disabled={!canReview} title={canReview ? undefined : DENIED}>Undo</button>}
        {node.status !== 'rejected' && (
          <button
            className="node-card-worksheet"
            onClick={onOpenWorksheet}
            aria-label={`HAZOP worksheet${worksheetCount ? ` (${worksheetCount})` : ''}${needsReview > 0 ? `, ${needsReview} need${needsReview === 1 ? 's' : ''} review` : ''}`}
          >
            HAZOP worksheet{worksheetCount ? ` (${worksheetCount})` : ''}
            {needsReview > 0 && <span className="node-badge node-badge-review">{needsReview} need{needsReview === 1 ? 's' : ''} review</span>}
          </button>
        )}
      </div>
    </div>
  )
}

export default function ChatPanel({
  messages,
  isSending,
  status = null,
  onSend,
  onNodeStatusChange,
  collapsed,
  onToggleCollapsed,
  onOpenWorksheet,
  worksheetCounts,
  worksheetFlagged = {},
  tabs,
  chatHidden = false,
  children,
}: ChatPanelProps) {
  const { isAdmin } = useRole()
  const [draft, setDraft] = useState('')
  const listRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  // Follow new messages only while the reader is at the bottom, so an opened heading can be read during a live run.
  const atBottom = useRef(true)
  const lastUserId = useRef<string | undefined>(undefined)
  useEffect(() => {
    const el = listRef.current
    if (!el) return
    const track = () => {
      atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
    }
    atBottom.current = true // a list that has just appeared is scrolled to the bottom
    el.addEventListener('scroll', track, { passive: true })
    el.addEventListener('toggle', track, true) // a heading opened or closed (toggle doesn't bubble: capture)
    return () => {
      el.removeEventListener('scroll', track)
      el.removeEventListener('toggle', track, true)
    }
  }, [chatHidden, collapsed])
  useEffect(() => {
    // Your own new message always comes into view, even after scrolling up to read an opened heading (its "Thinking…" bubble lands in the same render, so the last message isn't yours).
    const mine = messages.findLast((m) => m.role === 'user')?.id
    const sentNow = mine !== lastUserId.current
    lastUserId.current = mine
    if ((atBottom.current || sentNow) && listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [messages, isSending, chatHidden])

  if (collapsed) {
    return (
      <button className="chat-panel-collapsed" onClick={onToggleCollapsed} title="Open chat" aria-label="Open chat">
        💬
      </button>
    )
  }

  const submit = () => {
    const text = draft.trim()
    if (!text || isSending || !isAdmin) return
    onSend(text)
    setDraft('')
  }

  return (
    <aside className="chat-panel ds-sidebar" aria-label="Sidebar">
      <div className="chat-panel-header">
        {tabs ?? <span>Assistant</span>}
        <button className="chat-panel-icon-btn" onClick={onToggleCollapsed} title="Collapse chat" aria-label="Collapse chat">
          ›
        </button>
      </div>

      {children}
      {!chatHidden && <div className="chat-panel-messages" ref={listRef}>
        {messages.length === 0 && (
          <div className="chat-panel-empty">
            Run the HAZOP pipeline to get this drawing's nodes, then ask about them here: merge, rename or inspect nodes.
          </div>
        )}
        {messages.map((m) => {
          if (m.kind === 'nodes') {
            return (
              <div key={m.id} className="node-list">
                {m.nodes.map((node, i) => (
                  <NodeCard
                    key={i}
                    node={node}
                    onStatusChange={(status) => onNodeStatusChange(m.id, i, node, status)}
                    onOpenWorksheet={() => onOpenWorksheet(node)}
                    canReview={isAdmin}
                    worksheetCount={worksheetCounts[worksheetNodeId(node)] ?? 0}
                    needsReview={worksheetFlagged[worksheetNodeId(node)] ?? 0}
                  />
                ))}
              </div>
            )
          }
          if (m.kind === 'thinking') {
            const latest = m.steps[m.steps.length - 1]?.heading
            return (
              <details key={m.id} className="chat-thinking">
                <summary>
                  {!m.done && <span className="chat-thinking-dot" aria-hidden="true" />}
                  <span>{m.done ? m.summary : latest ? `Thinking · ${latest}` : 'Starting the harness run…'}</span>
                </summary>
                <ol>
                  {m.steps.map((step) => (
                    <li key={step.id}>
                      <details>
                        <summary>{`${step.n}. ${step.heading}`}</summary>
                        <p>{step.text}</p>
                      </details>
                    </li>
                  ))}
                </ol>
              </details>
            )
          }
          if (m.kind === 'zoom') {
            return (
              <div key={m.id} className="chat-bubble chat-bubble-assistant chat-zoom">
                <strong>{`Zoomed into ${m.region ?? 'the drawing'}`}</strong>
                {m.zooms.map((z) => (
                  <div key={z.id} className="chat-zoom-entry">
                    <span>{z.label}</span>
                    {z.image && <ZoomThumb runId={m.runId} image={z.image} label={z.label} />}
                    <span className="chat-zoom-coords">{`x ${f2(z.box[0])}-${f2(z.box[2])}, y ${f2(z.box[1])}-${f2(z.box[3])}${z.dpi == null ? '' : ` · ${Math.round(z.dpi)} dpi`}`}</span>
                    <button type="button" className="ds-btn" onClick={() => showZoomBox(z.box, z.label)}>Show on drawing</button>
                  </div>
                ))}
              </div>
            )
          }
          return (
            <div key={m.id} role={m.tone === 'error' ? 'alert' : undefined} className={`chat-bubble chat-bubble-${m.role}${m.tone === 'error' ? ' chat-bubble-error' : ''}${m.display ? ' chat-bubble-folded' : ''}`}>
              {m.display ? (
                <details>
                  <summary>{m.display}</summary>
                  <pre>{m.text}</pre>
                </details>
              ) : m.tone === 'error' ? (
                <>
                  <Icon name="warn" />
                  <span>{m.text}</span>
                </>
              ) : (
                m.text
              )}
              {m.detail && (
                <details className="chat-error-detail">
                  <summary>Details</summary>
                  <pre>{m.detail}</pre>
                </details>
              )}
              {m.action && (
                <button type="button" className="ds-btn" onClick={m.action.onClick} disabled={!isAdmin || isSending} title={isAdmin ? undefined : DENIED}>
                  {m.action.label}
                </button>
              )}
            </div>
          )
        })}
        {status && <Spinner label={status} />}
        {isSending && !status && (
          <div className="chat-bubble chat-bubble-assistant chat-bubble-typing">
            <span />
            <span />
            <span />
          </div>
        )}
      </div>}

      {!chatHidden && !isAdmin && <div className="chat-panel-readonly ds-callout" role="note">Read-only: only admins can chat with the assistant or accept and reject nodes.</div>}
      {!chatHidden && <div className="chat-panel-input-row ds-field">
        <textarea
          ref={textareaRef}
          value={draft}
          disabled={!isAdmin}
          title={isAdmin ? undefined : DENIED}
          placeholder="Message the assistant…"
          rows={1}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit()
            }
          }}
        />
        <button className="ds-btn ds-btn--primary" onClick={submit} disabled={!draft.trim() || isSending || !isAdmin} title={isAdmin ? undefined : DENIED} aria-label="Send message">
          ↑
        </button>
      </div>}
    </aside>
  )
}
