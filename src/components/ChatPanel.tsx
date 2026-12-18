import { useEffect, useRef, useState, type ReactNode } from 'react'
import { pickNodeColor } from '../lib/annotationFromNode'
import type { ZoomRegion } from '../lib/viewportZoom'
import { nodeNumberOf } from '../lib/nodeRegion'
import { useViewSnapshot } from '../lib/useViewSnapshot'
import { worksheetNodeId } from '../lib/hazopApi'
import { DENIED, useRole } from '../lib/role'
import Spinner from '../design/Spinner'
import { Accordion, Button, Composer, EmptyState, Icon, IconButton, NodeChip, Pill } from '../design'
import ValidationReport from './ValidationReport'
import ReasoningCard, { type ReasoningRun } from './ReasoningCard'
import { tip } from '../design/tooltipCopy'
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
  | { id: string; role: 'user' | 'assistant'; kind: 'text'; text: string; /** Set for a worksheet comment: shown as this line, the full text folded under it. */ display?: string; /** A button under the message (admins only). */ action?: { label: string; onClick: () => void; /** Opens a card (View run): for everyone, and while a run is going. */ open?: boolean }; /** error: an alert with an icon; detail is the raw message, folded under `text`. */ tone?: 'error'; detail?: string }
  /** One card per harness run: its steps and zoom points in order (see ReasoningCard). */
  | ({ id: string; role: 'assistant'; kind: 'reasoning' } & ReasoningRun)
  | { id: string; role: 'assistant'; kind: 'nodes'; nodes: ReviewedNode[] }

export interface ChatPanelProps {
  messages: ChatMessage[]
  isSending: boolean
  /** One status line under the messages (a spinner and these words). */
  status?: string | null
  onSend: (message: string) => void
  /** Stop button of a running harness run's card (admins only). */
  onStopRun: (runId: string) => void
  /** A zoom point chip was clicked. */
  onZoomPoint: (zoom: ZoomRegion) => void
  onNodeStatusChange: (messageId: string, nodeIndex: number, node: ReviewedNode, status: NodeStatus) => void
  /** The node chip on a node card was pressed: show that node on the drawing. Without it the chip is plain text (the drawing work wires it). */
  onShowNode?: (node: ReviewedNode) => void
  collapsed: boolean
  /** Open questions + pending changes, shown on the edge tab while the chat is closed. */
  badge?: number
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
    <Accordion className="hazop-sheet" title="HAZOP node sheet">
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
    </Accordion>
  )
}

function NodeCard({
  node,
  onStatusChange,
  onOpenWorksheet,
  onShowNode,
  canReview,
  worksheetCount,
  needsReview,
}: {
  node: ReviewedNode
  onStatusChange: (status: NodeStatus) => void
  onOpenWorksheet: () => void
  /** Makes the node chip a button that shows the node on the drawing. */
  onShowNode?: () => void
  canReview: boolean
  worksheetCount: number
  needsReview: number
}) {
  const shown = nodeNumberOf(useViewSnapshot().active?.id) === node.nodeNumber // the node the drawing is zoomed to
  return (
    <article className={`node-card sp-card sp-card--chat node-card-${node.status}`} data-node-number={node.nodeNumber} aria-label={`Node ${node.nodeNumber}: ${node.label}`}>
      <div className="node-card-header">
        <NodeChip color={pickNodeColor(node.colorIndex)} pressed={shown} onClick={onShowNode} aria-label={`Show node ${node.nodeNumber} on the drawing`} data-tip={onShowNode ? tip('node.zoom') : undefined}>N{node.nodeNumber}</NodeChip>
        <b className="node-card-label">{node.label}</b>
        <span className="node-card-page">page {node.pageIndex + 1}</span>
      </div>
      {node.status !== 'pending' && (
        <div className="node-card-state">
          <Pill tone={node.status === 'accepted' ? 'ok' : 'bad'} icon={node.status === 'accepted' ? 'check' : 'x'}>{node.status === 'accepted' ? 'Accepted' : 'Rejected'}</Pill>
        </div>
      )}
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
        {node.status !== 'accepted' && <Button variant="acc" icon="check" onClick={() => onStatusChange('accepted')} disabled={!canReview} tip={canReview ? tip('node.accept') : DENIED}>Accept</Button>}
        {node.status !== 'rejected' && <Button icon="x" onClick={() => onStatusChange('rejected')} disabled={!canReview} tip={canReview ? tip('node.reject') : DENIED}>Reject</Button>}
        {node.status !== 'pending' && <Button variant="flat" onClick={() => onStatusChange('pending')} disabled={!canReview} tip={canReview ? tip('node.undo') : DENIED}>Undo</Button>}
        {node.status !== 'rejected' && (
          <Button
            className="node-card-worksheet" data-tour="worksheet-entry"
            onClick={onOpenWorksheet}
            tip={tip('node.worksheet')}
            aria-label={`HAZOP worksheet${worksheetCount ? ` (${worksheetCount})` : ''}${needsReview > 0 ? `, ${needsReview} need${needsReview === 1 ? 's' : ''} review` : ''}`}
          >
            HAZOP worksheet{worksheetCount ? ` (${worksheetCount})` : ''}
            {needsReview > 0 && <span className="node-badge node-badge-review">{needsReview} need{needsReview === 1 ? 's' : ''} review</span>}
            <Icon name="chev-r" />
          </Button>
        )}
      </div>
    </article>
  )
}

export default function ChatPanel({
  messages,
  isSending,
  status = null,
  onSend,
  onStopRun,
  onZoomPoint,
  onNodeStatusChange,
  onShowNode,
  collapsed,
  badge = 0,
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
    const afterClick = () => requestAnimationFrame(track) // an accordion opened or closed: measure once it has re-rendered
    el.addEventListener('click', afterClick)
    return () => {
      el.removeEventListener('scroll', track)
      el.removeEventListener('click', afterClick)
    }
  }, [chatHidden, collapsed])
  useEffect(() => {
    // Your own new message always comes into view, even after scrolling up to read an opened heading (its reasoning card lands in the same render, so the last message isn't yours).
    const mine = messages.findLast((m) => m.role === 'user')?.id
    const sentNow = mine !== lastUserId.current
    lastUserId.current = mine
    if ((atBottom.current || sentNow) && listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [messages, isSending, chatHidden])

  if (collapsed) {
    return <IconButton round icon="comment" className="chat-edge-tab" label={badge > 0 ? `Open chat, ${badge} to review` : 'Open chat'} tip={tip('chat.open')} badge={badge > 0 ? badge : undefined} onClick={onToggleCollapsed} />
  }

  const submit = () => {
    const text = draft.trim()
    if (!text || isSending || !isAdmin) return
    onSend(text)
    setDraft('')
  }

  return (
    <aside className="chat-panel ds-sidebar" data-tour="chat-panel" aria-label="Sidebar">
      <div className="chat-panel-header">
        {tabs ?? <span className="chat-panel-title">Assistant</span>}
        <IconButton icon="panel" label="Collapse chat" tip={tip('chat.collapse')} onClick={onToggleCollapsed} />
      </div>

      {children}
      {!chatHidden && <div className="chat-panel-messages" ref={listRef} role="tabpanel" id="rail-panel-chat" aria-labelledby="rail-tab-chat">
        {messages.length === 0 && (
          <EmptyState icon="comment" title="No messages yet">
            Run the HAZOP pipeline to get this drawing's nodes, then ask about them here: merge, rename or inspect nodes.
          </EmptyState>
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
                    onShowNode={onShowNode && (() => onShowNode(node))}
                    canReview={isAdmin}
                    worksheetCount={worksheetCounts[worksheetNodeId(node)] ?? 0}
                    needsReview={worksheetFlagged[worksheetNodeId(node)] ?? 0}
                  />
                ))}
              </div>
            )
          }
          if (m.kind === 'reasoning') return m.cardOnly ? null : <ReasoningCard key={m.id} run={m} isAdmin={isAdmin} onStop={onStopRun} onZoom={onZoomPoint} />
          const isTip = m.role === 'assistant' && !m.tone && !m.display && m.text.startsWith('Tip: ')
          const report = m.role === 'assistant' && m.text.startsWith('Pipeline finished.\n') ? <ValidationReport text={m.text} /> : null
          return (
            <div key={m.id} role={m.tone === 'error' ? 'alert' : undefined} className={`chat-bubble chat-bubble-${m.role}${m.tone === 'error' ? ' chat-bubble-error' : ''}${m.display ? ' chat-bubble-folded' : ''}${isTip ? ' chat-bubble-tip' : ''}${report ? ' chat-bubble-report' : ''}`}>
              {m.display ? (
                <Accordion title={m.display} sub="Row context for the assistant">
                  <pre>{m.text}</pre>
                </Accordion>
              ) : m.tone === 'error' ? (
                <>
                  <Icon name="warn" />
                  <span>{m.text}</span>
                </>
              ) : isTip ? (
                <>
                  <Icon name="bulb" />
                  <span>{m.text}</span>
                </>
              ) : (
                report ?? m.text
              )}
              {m.detail && (
                <Accordion className="chat-error-detail" title="Details">
                  <pre>{m.detail}</pre>
                </Accordion>
              )}
              {m.action && (
                <Button size="sm" onClick={m.action.onClick} disabled={!m.action.open && (!isAdmin || isSending)} tip={isAdmin || m.action.open ? undefined : DENIED}>
                  {m.action.label}
                </Button>
              )}
            </div>
          )
        })}
        {status && <Spinner label={status} />}
        {isSending && !status && (
          <div className="chat-bubble chat-bubble-assistant chat-bubble-typing" role="status" aria-label="The assistant is typing">
            <span />
            <span />
            <span />
          </div>
        )}
      </div>}

      {!chatHidden && !isAdmin && <div className="chat-panel-readonly ds-callout" role="note">Read-only: only admins can chat with the assistant or accept and reject nodes.</div>}
      {!chatHidden && <div className="sp-comp chat-panel-composer" data-tip={isAdmin ? undefined : DENIED}>
        <Composer value={draft} onChange={setDraft} onSend={submit} label="Message the assistant" placeholder="Message the assistant…" sendLabel="Send message" sendTip={tip('chat.send')} disabled={!isAdmin} sendDisabled={isSending} />
      </div>}
    </aside>
  )
}
