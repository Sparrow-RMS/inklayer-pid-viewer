import { agentError, agentFetch, agentUrl } from './agentClient'

/** Client for the worksheet comment routes (agent/src/hazop_agent/comments.py). */
const HAZOP_API = import.meta.env.VITE_HAZOP_API_URL || agentUrl('/agent/hazop')

export type AnchorKind = 'deviations' | 'causes' | 'consequences' | 'safeguards' | 'recommendations'

export interface Anchor {
  id: string
  kind: AnchorKind
  itemId: string
  field: string | null
  quote: string | null
  quoteStart: number | null
  quoteEnd: number | null
}

/** What goes out when a thread is created or its pin moves. */
export type AnchorDraft = Pick<Anchor, 'kind' | 'itemId'> & Partial<Pick<Anchor, 'field' | 'quote' | 'quoteStart' | 'quoteEnd'>>

/** `id` and `role` are null for a user who has since been removed. */
export interface CommentAuthor {
  id: string | null
  name: string
  role?: string | null
}

export interface Comment {
  id: string
  author: CommentAuthor
  body: string
  createdAt: string
  editedAt: string | null
}

export interface Thread {
  id: string
  kind: string
  status: 'open' | 'resolved'
  createdBy: CommentAuthor
  createdAt: string
  anchors: Anchor[]
  comments: Comment[]
}

async function request<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {}
  const response = await agentFetch(`${HAZOP_API}${path}`, {
    ...rest,
    body: json === undefined ? undefined : JSON.stringify(json),
    headers: json === undefined ? undefined : { 'Content-Type': 'application/json' },
  })
  if (!response.ok) throw new Error(await agentError(response, 'Comment request failed'))
  return (response.status === 204 ? undefined : await response.json()) as T
}

const study = (studyId: string) => `/studies/${encodeURIComponent(studyId)}/comments`

export const listThreads = (studyId: string, nodeId: string) =>
  request<{ threads: Thread[] }>(`${study(studyId)}?${new URLSearchParams({ nodeId })}`).then((r) => r.threads)

export const createThread = (studyId: string, anchors: AnchorDraft[], body: string) => request<Thread>(study(studyId), { method: 'POST', json: { anchors, body } })

export const replyTo = (threadId: string, body: string) => request<Thread>(`/comment-threads/${threadId}/replies`, { method: 'POST', json: { body } })

export const editComment = (commentId: string, body: string) => request<Thread>(`/comments/${commentId}`, { method: 'PATCH', json: { body } })

/** A reply gives back the thread; the first comment deletes the whole thread (204, undefined). */
export const deleteComment = (commentId: string) => request<Thread | undefined>(`/comments/${commentId}`, { method: 'DELETE' })

export const setThreadStatus = (threadId: string, status: Thread['status']) => request<Thread>(`/comment-threads/${threadId}`, { method: 'PATCH', json: { status } })

export const moveThread = (threadId: string, anchors: AnchorDraft[]) => request<Thread>(`/comment-threads/${threadId}/anchors`, { method: 'PATCH', json: { anchors } })

export const deleteThread = (threadId: string) => request<void>(`/comment-threads/${threadId}`, { method: 'DELETE' })
