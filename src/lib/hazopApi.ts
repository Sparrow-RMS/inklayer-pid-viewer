import type { ProposedNode } from '../components/ChatPanel'
import { agentError, agentFetch, agentUrl } from './agentClient'

/**
 * Client for the agent server's HAZOP worksheet routes
 * (agent/src/hazop_agent/worksheets.py), proxied by Vite under /agent.
 *
 * A worksheet is the hierarchy HAZOP teams record:
 *   deviation (parameter, guide word, text)
 *     -> cause -> consequence (severity, likelihood, so the risk is per consequence)
 *       -> safeguards, recommendations
 * numbered 1 / 1.1 / 1.1.1 / 1.1.1.1. A study is one drawing, keyed by the same
 * id the pipeline gives its job directory, so a worksheet follows the PDF.
 */
const HAZOP_API = import.meta.env.VITE_HAZOP_API_URL || agentUrl('/agent/hazop')

export type RecommendationStatus = 'open' | 'in progress' | 'closed'

export interface Safeguard {
  id: string
  text: string
}

export interface Recommendation {
  id: string
  text: string
  owner: string
  status: RecommendationStatus
}

export interface Consequence {
  id: string
  text: string
  /** 1–5 on the risk matrix, null until the team rates it. */
  severity: number | null
  likelihood: number | null
  safeguards: Safeguard[]
  recommendations: Recommendation[]
}

/** Who made a row; null on legacy rows. Every field below is optional: older servers do not send them. */
export type Origin = 'model' | 'person' | null

/** A note from the draft (information needed, action to verify), shown under the row it names. */
export interface RowNote {
  id: string
  deviationId: string
  causeId: string | null
  kind: 'information' | 'action'
  item: string
  blocks: string
  /** What the answer decides; empty when nothing waits on it. */
  decides: string
  source: string
  createdAt: string
}

export interface Cause {
  id: string
  text: string
  consequences: Consequence[]
  origin?: Origin
  edited?: boolean
  notes?: RowNote[]
}

export interface Deviation {
  id: string
  studyId: string
  nodeId: string
  nodeLabel: string
  nodeUuid?: string | null
  identityWarning?: string
  parameter: string
  guideword: string
  deviation: string
  position: number
  causes: Cause[]
  origin?: Origin
  edited?: boolean
  /** The reason a review change flagged this row; empty or null when it is not flagged. */
  needsReview?: string | null
  needsReviewAt?: string | null
  notes?: RowNote[]
}

export type ItemKind = 'deviations' | 'causes' | 'consequences' | 'safeguards' | 'recommendations'

/** Guide words as worksheets write them; any other text is kept too. */
export const GUIDEWORDS = ['NO', 'NO/LESS', 'LESS', 'MORE', 'HIGH', 'LOW', 'REVERSE', 'AS WELL AS', 'PART OF', 'OTHER THAN', 'MISDIRECTED', 'EARLY', 'LATE', 'BEFORE', 'AFTER']

/** Parameters in the order a worksheet groups them. */
export const PARAMETERS = ['Flow', 'Level', 'Pressure', 'Temperature', 'Composition', 'Mixing', 'Phase', 'Reaction', 'Other']

export const RECOMMENDATION_STATUSES: RecommendationStatus[] = ['open', 'in progress', 'closed']

/** Same rule as the pipeline's jobs.job_id_for: file-name slug + first 12 hex of sha256(bytes). */
export async function studyIdFor(fileName: string, pdf: ArrayBuffer): Promise<string> {
  const name = fileName || 'document.pdf'
  const stem = /^\.[^.]*$/.test(name) ? name : name.replace(/\.[^.]*$/, '')
  const slug = stem.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'document'
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', pdf.slice(0)))
  const hex = Array.from(digest, (b) => b.toString(16).padStart(2, '0')).join('')
  return `${slug}-${hex.slice(0, 12)}`
}

/** Pipeline nodes carry step 3's id; nodes from other sources fall back to page + label. */
export function worksheetNodeId(node: ProposedNode): string {
  return node.nodeId ?? `p${node.pageIndex}:${node.label}`
}

export type RiskBand = 'low' | 'medium' | 'high' | 'very-high'

/** Example 5x5 matrix. Every company has its own; swap the bands here. */
export function riskOf(c: Pick<Consequence, 'severity' | 'likelihood'>): { score: number; band: RiskBand; label: string } | null {
  if (!c.severity || !c.likelihood) return null
  const score = c.severity * c.likelihood
  const band: RiskBand = score <= 4 ? 'low' : score <= 9 ? 'medium' : score <= 16 ? 'high' : 'very-high'
  return { score, band, label: { low: 'L', medium: 'M', high: 'H', 'very-high': 'VH' }[band] }
}

/** Sort key: the worksheet groups deviations by parameter, in PARAMETERS order. */
export function parameterRank(parameter: string): number {
  const i = PARAMETERS.findIndex((p) => p.toLowerCase() === parameter.trim().toLowerCase())
  return i === -1 ? PARAMETERS.length : i
}

export interface DeviationDraft {
  parameter: string
  guideword: string
  deviation: string
  causes: { text: string; consequences: { text: string; safeguards: { text: string }[] }[] }[]
}

/** A failed request keeps its HTTP status (409 = the node changed while it was drafted). */
export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await agentFetch(`${HAZOP_API}${path}`, {
    ...init,
    headers: init?.body ? { 'Content-Type': 'application/json' } : undefined,
  })
  if (!response.ok) {
    throw new ApiError(await agentError(response, 'HAZOP request failed'), response.status)
  }
  return (response.status === 204 ? undefined : await response.json()) as T
}

const post = <T,>(path: string, body: unknown) => request<T>(path, { method: 'POST', body: JSON.stringify(body) })

export function getWorksheet(studyId: string, nodeId?: string, nodeUuid?: string): Promise<Deviation[]> {
  const query = nodeUuid ? `?${new URLSearchParams({ nodeUuid })}` : nodeId ? `?${new URLSearchParams({ nodeId })}` : ''
  return request(`/studies/${encodeURIComponent(studyId)}/worksheet${query}`)
}

export function getUnassignedWorksheet(studyId: string): Promise<Deviation[]> {
  return request(`/studies/${encodeURIComponent(studyId)}/worksheet/unassigned`)
}

/** Deviations per node id; with `needsReview`, only the flagged ones. */
export function getSummary(studyId: string, needsReview = false): Promise<Record<string, number>> {
  return request(`/studies/${encodeURIComponent(studyId)}/summary${needsReview ? '?needsReview=true' : ''}`)
}

/** A person confirms these rows (no node identity, same node id) belong to this node; returns the node's deviations. */
export function attachLegacyRows(studyId: string, nodeId: string, nodeUuid: string, deviationIds: string[]): Promise<Deviation[]> {
  return post(`/studies/${encodeURIComponent(studyId)}/nodes/${encodeURIComponent(nodeId)}/attach-legacy`, { deviationIds, nodeUuid })
}

/** "Mark node reviewed": clears the flag on rows flagged at or before `seenAt`; returns the node's deviations. */
export function clearNeedsReview(studyId: string, nodeId: string, nodeUuid: string | null, seenAt: string): Promise<Deviation[]> {
  return post(`/studies/${encodeURIComponent(studyId)}/nodes/${encodeURIComponent(nodeId)}/needs-review/clear`, { nodeUuid, seenAt })
}

export type ProposalStatus = 'pending' | 'accepted' | 'rejected' | 'undone' | 'stale'

/** One row or cause Generate proposes for a node that already has rows. */
export interface Proposal {
  id: string
  nodeId: string
  nodeUuid?: string | null
  status: ProposalStatus
  staleReason?: string | null
  decidedBy?: { id: string; name: string } | null
  /** True when Generate could not compare this card with the node's existing rows. */
  unchecked?: boolean
  deletedNearby?: string[]
  change: {
    type: 'add_deviation' | 'add_cause'
    /** add_cause: the id of the deviation the cause goes under; null for add_deviation. */
    target?: string | null
    /** add_deviation: a DeviationDraft; add_cause: one draft cause. */
    value: Partial<DeviationDraft> & { text?: string; consequences?: { text: string }[] }
  }
}

export function getProposals(studyId: string, nodeId: string, nodeUuid?: string): Promise<Proposal[]> {
  const query = new URLSearchParams({ nodeId, ...(nodeUuid ? { nodeUuid } : {}) })
  return request(`/studies/${encodeURIComponent(studyId)}/proposals?${query}`)
}

export function decideProposal(id: string, action: 'accept' | 'reject' | 'undo'): Promise<{ proposal: Proposal; deviation: Deviation | null }> {
  return post(`/proposals/${encodeURIComponent(id)}/${action}`, {})
}

export function createDeviations(studyId: string, nodeId: string, nodeLabel: string, drafts: DeviationDraft[], nodeUuid?: string): Promise<Deviation[]> {
  return post(`/studies/${encodeURIComponent(studyId)}/deviations/bulk`, drafts.map((d) => ({ ...d, nodeId, nodeLabel, nodeUuid })))
}

export interface GenerateResult {
  /** The node's whole worksheet after the draft was added. */
  deviations: Deviation[]
  added: number
  /** Drafted deviations that repeat a row already in the worksheet. */
  skipped: number
  /** New causes added under existing rows, and how many rows got them. */
  causesAdded: number
  rowsExtended: number
  warnings: string[]
  notes: string
  /** Proposals written instead of rows, when the node already had rows. */
  proposedRows?: number
  proposedCauses?: number
  suppressed?: number
  notesAttached?: number
}

/**
 * Step 4: the agent drafts the node's worksheet with the model (deviations,
 * causes naming their tags, consequences, safeguards, recommendations) and
 * adds it. Takes one model call, usually 1-3 minutes. `replace` deletes the
 * node's existing deviations first.
 */
export async function generateWorksheet(studyId: string, nodeId: string, replace = false, nodeUuid?: string): Promise<GenerateResult> {
  // The agent keeps this long request alive with spaces before the JSON, so by
  // the time a draft fails the status is already 200: the error is in the body.
  const result = await post<GenerateResult | { error: { status: number; detail: string } }>(
    `/studies/${encodeURIComponent(studyId)}/nodes/${encodeURIComponent(nodeId)}/generate`,
    { replace, nodeUuid },
  )
  if ('error' in result) throw new ApiError(result.error.detail || `Drafting the worksheet failed (${result.error.status})`, result.error.status)
  return result
}

// Each of these returns the whole deviation the item belongs to, refreshed.
export const addCause = (deviationId: string, text = '') => post<Deviation>(`/deviations/${deviationId}/causes`, { text })
export const addConsequence = (causeId: string, text = '') => post<Deviation>(`/causes/${causeId}/consequences`, { text })
export const addSafeguard = (consequenceId: string, text = '') => post<Deviation>(`/consequences/${consequenceId}/safeguards`, { text })
export const addRecommendation = (consequenceId: string, text = '', owner = '') => post<Deviation>(`/consequences/${consequenceId}/recommendations`, { text, owner })

export function updateItem(kind: ItemKind, id: string, fields: Record<string, string | number | null>): Promise<Deviation> {
  return request(`/${kind}/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(fields) })
}

/** `keepalive` lets the request finish while the page is closing or reloading. */
export function deleteItem(kind: ItemKind, id: string, keepalive = false): Promise<void> {
  return request(`/${kind}/${encodeURIComponent(id)}`, { method: 'DELETE', keepalive })
}

/** A person dismisses a note; it counts as an edit of its row. Returns the refreshed deviation. */
export function dismissNote(id: string): Promise<Deviation> {
  return request(`/notes/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** The whole drawing as an XLSX (one sheet per node), styled by a server-side template. Saves it through the browser. */
export async function downloadWorksheetXlsx(studyId: string, template?: string): Promise<void> {
  const query = template ? `?${new URLSearchParams({ template })}` : ''
  const response = await agentFetch(`${HAZOP_API}/studies/${encodeURIComponent(studyId)}/worksheet.xlsx${query}`)
  if (!response.ok) throw new Error(await agentError(response, 'XLSX export failed'))
  const a = document.createElement('a')
  a.href = URL.createObjectURL(await response.blob())
  a.download = `${studyId}-hazop.xlsx`
  a.click()
  URL.revokeObjectURL(a.href)
}

/** One CSV row per consequence (or per cause / deviation with none), numbered like the worksheet. */
export function worksheetToCsv(nodeLabel: string, deviations: Deviation[]): string {
  const cell = (v: string | number | null) => {
    const s = v == null ? '' : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const header = ['Node', 'Parameter', 'Guide word', 'No.', 'Deviation', 'No.', 'Cause', 'No.', 'Consequence', 'Safeguards', 'S', 'L', 'Risk', 'Recommendations']
  const rows: (string | number | null)[][] = []
  deviations.forEach((d, i) => {
    const dn = `${i + 1}`
    const base = [nodeLabel, d.parameter, d.guideword, dn, d.deviation]
    if (!d.causes.length) rows.push([...base, '', '', '', '', '', '', '', '', ''])
    d.causes.forEach((c, j) => {
      const cn = `${dn}.${j + 1}`
      if (!c.consequences.length) rows.push([...base, cn, c.text, '', '', '', '', '', '', ''])
      c.consequences.forEach((q, k) => {
        const qn = `${cn}.${k + 1}`
        const risk = riskOf(q)
        rows.push([...base, cn, c.text, qn, q.text,
          q.safeguards.map((s, m) => `${qn}.${m + 1} ${s.text}`).join('\n'), q.severity, q.likelihood, risk ? `${risk.score} ${risk.label}` : '',
          q.recommendations.map((r) => `${r.text}${r.owner ? ` [${r.owner}]` : ''} (${r.status})`).join('\n')])
      })
    })
  })
  return [header, ...rows].map((r) => r.map(cell).join(',')).join('\n')
}
