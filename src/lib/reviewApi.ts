// Client for the open-questions review (agent/src/hazop_agent/review/api.py).
// Every call goes through agentFetch, so it carries the session token; the server takes the reviewer from the session.
import { agentFetch, agentUrl } from './agentClient'

const AGENT_URL = agentUrl('/agent')

/** review/questions.py Question. */
export interface Question {
  id: string
  source: string
  kind: 'identity' | 'connection' | 'interlock' | 'data' | 'boundary' | 'node'
  question: string
  whyItMatters: string
  assumedMeanwhile: string
  entityIds: string[]
  nodeIds: string[]
  interlockRefs: string[]
  located: boolean
  /** needed: a study input; clarify: sharpens an answer; record: noted only, never asked. */
  purpose: 'needed' | 'clarify' | 'record'
  /** What the answer would change; '' when unknown. */
  effect: string
  choices?: string[]
  scope?: { id: string; need: string; dataBlock: string; source: string; mode: string; targets: { id: string; label: string }[] } | null
}

export interface AnswerScope {
  source: string
  mode: string
  targetIds: string[]
}

interface AnswerOrigin {
  fromQuestionId: string
  version: string
  scope: AnswerScope
}

export interface ReviewUser {
  id: string
  name: string
}

/** Page-fraction box, as the crop route and `area` use it. */
export interface Box {
  x: number
  y: number
  width: number
  height: number
}

export type ItemStatus = 'draft' | 'sent' | 'resolved' | 'unresolved' | 'locked'

/** review/store.py item (seed_items / add_comment). */
export interface ReviewItem {
  id: string
  kind: 'question' | 'comment'
  questionId: string | null
  text: string
  answer: string
  dontKnow?: boolean
  answerScope?: AnswerScope | null
  reusedFrom?: AnswerOrigin | null
  reuseSuggestion?: (AnswerOrigin & { answer: string }) | null
  reuseNeedsReview?: boolean
  entityIds: string[]
  nodeIds: string[]
  area: Box | null
  tries: number
  status: ItemStatus
  updatedBy: ReviewUser | null
  updatedAt: string | null
}

export const MAX_TRIES = 3 // review/store.py MAX_TRIES

export const isEditableReviewItem = (item: ReviewItem) =>
  (item.status === 'draft' || item.status === 'unresolved') && item.tries < MAX_TRIES

export const isSendableReviewItem = (item: ReviewItem) =>
  isEditableReviewItem(item) && (item.kind === 'question' ? !item.dontKnow && !item.reuseNeedsReview && !!item.answer.trim() : !!item.text.trim())

export interface BatchUsage {
  input: number
  cached: number
  output: number
}

/** review/store.py batch (start_batch / finish_batch / fail_batch). */
export interface Batch {
  id: string
  itemIds: string[]
  status: 'running' | 'done' | 'failed'
  startedAt: string
  endedAt: string | null
  model: string | null
  usage: BatchUsage | null
  costUsd: number | null
  error: string | null
  cardIds: string[]
  /** Proposals that failed validation and made no card. Absent on old servers and records. */
  dropped?: { itemId: string; type: string; reason: string }[]
}

export type ChangeType =
  | 'set_connection'
  | 'set_tag'
  | 'set_field'
  | 'add_flag'
  | 'move_to_node'
  | 'set_node_value'
  | 'set_interlock'
  | 'add_interlock'
  | 'set_node_interlocks'
  | 'unresolved'
  | 'no_change'

/** review/changes.py Change. */
export interface Change {
  id: string
  type: ChangeType
  itemId: string
  reason?: string
  evidence?: string
  drawingDisagrees?: boolean
  target?: Record<string, unknown>
  value?: Record<string, unknown>
}

export type CardStatus = 'pending' | 'accepted' | 'rejected' | 'undone' | 'stale' | 'recorded'

/** review/store.py card (finish_batch / add_card). */
export interface Card {
  id: string
  batchId: string
  itemId: string
  change: Change
  status: CardStatus
  findings: { severity: 'error' | 'warning'; text: string }[]
  warnings: string[]
  pipelineIds: string[]
  /** Ids of other pending cards to accept together with this one. Absent on old servers and records. */
  needsCards?: string[]
  decidedBy: ReviewUser | null
  decidedAt: string | null
}

export interface LogEntry {
  changeId: string
  action: 'accept' | 'reject' | 'undo'
  user: ReviewUser
  at: string
  before: unknown
  after: unknown
  fingerprint: unknown
}

/** GET /review. */
export interface ReviewState {
  questions: Question[]
  items: ReviewItem[]
  batches: Batch[]
  cards: Card[]
  log: LogEntry[]
  /** The step3-shaped document the viewer paints (edits.current_document). */
  effectiveNodes: unknown
  nodeIds: Record<string, string | null>
  openCount: number
  answeredCount: number
  /** Questions marked `record`: kept out of the items. */
  recordedCount: number
}

/** GET /entities. */
export interface Entity {
  id: string
  agentId?: string | null
  pageIndex?: number
  tag: string | null
  category: string | null
  type: string | null
  // The server sends null when the entity has none (e.get).
  bbox: Box | null
  routes: { x: number; y: number }[][] | null
}

/** POST /review/estimate. */
export interface Estimate {
  tokens: number
  usd: number
  items: string[]
}

/** POST /review/send, NDJSON. */
export type SendEvent =
  | { type: 'started'; batchId: string; items: string[] }
  | { type: 'done'; batch: Batch; cards: Card[] }
  | { type: 'error'; message: string }

/** POST /review/cards/{id}/{accept|reject|undo}. */
export interface DecideResult {
  cards: Card[]
  effectiveNodes: unknown
  /** Change ids from effective.refresh. */
  stale: string[]
}

const jobUrl = (jobId: string) => `${AGENT_URL}/jobs/${encodeURIComponent(jobId)}`

async function request<T>(url: string, what: string, method = 'GET', body?: object): Promise<T> {
  const response = await agentFetch(url, {
    method,
    ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  })
  if (!response.ok) {
    const err = await response.json().catch(() => null)
    throw new Error(typeof err?.detail === 'string' ? err.detail : `${what} failed (${response.status})`)
  }
  return (await response.json()) as T
}

export const getReview = (jobId: string) => request<ReviewState>(`${jobUrl(jobId)}/review`, 'Review request')

export const getEntities = (jobId: string) => request<Entity[]>(`${jobUrl(jobId)}/entities`, 'Entities request')

export const putAnswer = (jobId: string, itemId: string, answer: string, dontKnow = false, answerScope?: AnswerScope) =>
  request<ReviewItem>(`${jobUrl(jobId)}/review/items/${encodeURIComponent(itemId)}`, 'Answer request', 'PUT', { answer, dontKnow, answerScope })

export const confirmSavedAnswer = (jobId: string, itemId: string, fromQuestionId: string, version: string) =>
  request<ReviewItem>(`${jobUrl(jobId)}/review/items/${encodeURIComponent(itemId)}/reuse`, 'Reuse answer', 'POST', { fromQuestionId, version })

export const addComment = (jobId: string, text: string, entityIds: string[], area: Box | null) =>
  request<ReviewItem>(`${jobUrl(jobId)}/review/items`, 'Comment request', 'POST', { text, entityIds, area })

// No body: the server's estimate route takes none.
export const estimate = (jobId: string) =>
  request<Estimate>(`${jobUrl(jobId)}/review/estimate`, 'Estimate request', 'POST')

export const decideCard = (jobId: string, changeId: string, action: 'accept' | 'reject' | 'undo') =>
  request<DecideResult>(`${jobUrl(jobId)}/review/cards/${encodeURIComponent(changeId)}/${action}`, 'Decision request', 'POST', {})

export const manualChange = (jobId: string, itemId: string, change: Partial<Change>) =>
  request<Card>(`${jobUrl(jobId)}/review/manual`, 'Manual change request', 'POST', { itemId, change })

/** POST /review/preview: the new findings if these pending cards were accepted together. Applies nothing. */
export const previewSelection = (jobId: string, changeIds: string[]) =>
  request<{ findings: Card['findings'] }>(`${jobUrl(jobId)}/review/preview`, 'Check request', 'POST', { changeIds })

/** How a drawing item is boxed on the sheet: before (red dashed), after (blue), about (cyan). */
export type FocusRole = 'before' | 'after' | 'about'
export interface FocusItem { id: string; role: FocusRole }
/** One line of the label next to a boxed item: the old value (red, struck through) or the new one (blue). */
export interface ChangeLine { role: 'before' | 'after'; text: string }
export interface NodeRoute { id: string; nodeId: string; pageIndex: number; points: { x: number; y: number }[]; flow?: boolean }
export interface NodeDrawingPreview { routes: (NodeRoute & { role: ChangeLine['role'] })[]; reason?: string; anchors?: string[] }
export type FocusDrawing = (label: string | null, items: FocusItem[], lines?: ChangeLine[], fitAll?: boolean, zoom?: boolean, nodePreview?: NodeDrawingPreview) => void

/** Runs a batch; resolves when the stream ends. The pass finishes on the server even if the client drops. */
export async function sendBatch(jobId: string, batchId: string, onEvent: (event: SendEvent) => void): Promise<void> {
  const response = await agentFetch(`${jobUrl(jobId)}/review/send`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ batchId }),
  })
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null)
    throw Object.assign(new Error(typeof body?.detail === 'string' ? body.detail : `Send request failed (${response.status})`), { status: response.status })
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffered = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffered += value
    const lines = buffered.split('\n')
    buffered = lines.pop() ?? ''
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as SendEvent)
  }
  if (buffered.trim()) onEvent(JSON.parse(buffered) as SendEvent)
}

/** review/api.py preview: the touched rows, before and after the change. */
export interface PreviewRows { entities: Record<string, unknown>[]; nodes: Record<string, unknown>[]; interlocks: Record<string, unknown>[] }
export interface CardPreview { before: PreviewRows; after: PreviewRows; nodeRoutes?: { before: NodeRoute[]; after: NodeRoute[] } }

export const cardPreview = (jobId: string, cardId: string) =>
  request<CardPreview>(`${jobUrl(jobId)}/review/cards/${encodeURIComponent(cardId)}/preview`, 'Preview request')

