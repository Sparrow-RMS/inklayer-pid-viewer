/**
 * Where the agent server is, and how to call it. Every client in src/lib goes
 * through here, so pointing the viewer at another agent is one setting.
 *
 * Build-time settings (a .env file at the repo root, or the build's environment):
 *
 *   VITE_AGENT_URL       the agent's public base URL, e.g. https://agent.example.com
 *                        (empty = same site as the viewer, /agent proxied to it)
 *   VITE_AGENT_API_KEY   one of the agent's AGENT_API_KEYS, sent with every call as X-API-Key
 *
 * A key built into the viewer can be read by anyone who can load the viewer:
 * it identifies this app to the agent, it doesn't protect the agent from
 * people who can open the app. Keep the viewer behind your sign-in.
 */

const AGENT_URL = (import.meta.env.VITE_AGENT_URL || '').replace(/\/+$/, '')
const API_KEY = import.meta.env.VITE_AGENT_API_KEY || ''

/** The full URL of an agent path, e.g. agentUrl('/agent/run'). */
export function agentUrl(path: string): string {
  return `${AGENT_URL}${path}`
}

const TOKEN_KEY = 'inklayer.session'

export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY)
export const setToken = (token: string) => localStorage.setItem(TOKEN_KEY, token)
/** Also forgets the stored user (authApi.ts), so a cleared session never leaves a role behind. */
export const USER_KEY = 'inklayer.user'
export const clearToken = () => {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}
/** Fired after a 403: the stored role may be out of date, so the Portal re-reads it from /auth/me. */
export const FORBIDDEN_EVENT = 'inklayer:forbidden'

/**
 * fetch() with the app's API key (X-API-Key) and the signed-in user's token
 * (Authorization: Bearer) added. Takes a full URL (see agentUrl). A 401 anywhere but
 * the sign-in pages means the session is gone (expired, or signed out in another tab):
 * the token is dropped and the user goes to /login.
 */
export async function agentFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  if (API_KEY) headers.set('X-API-Key', API_KEY)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(url, { ...init, headers })
  if (response.status === 401 && !['/login', '/signup'].includes(window.location.pathname)) {
    clearToken()
    window.location.assign('/login')
  }
  if (response.status === 403) window.dispatchEvent(new Event(FORBIDDEN_EVENT))
  return response
}

/** Headers with the app's API key only, for a caller that sends its own token (the operator console, lib/operatorApi.ts). */
export function withApiKey(headers?: HeadersInit): Headers {
  const result = new Headers(headers)
  if (API_KEY) result.set('X-API-Key', API_KEY)
  return result
}

/** The error message an agent response carries, or a fallback. */
export async function agentError(response: Response, fallback: string): Promise<string> {
  const body = await response.json().catch(() => null)
  const detail = typeof body?.detail === 'string' ? body.detail : body?.detail?.[0]?.msg
  if (response.status === 403) return 'Your role can\'t do this.'
  if (response.status === 401 && detail === 'missing or invalid API key') return 'The agent rejected this app\'s API key (check VITE_AGENT_API_KEY against AGENT_API_KEYS).'
  return detail || `${fallback} (${response.status})`
}

/**
 * Downloads an agent file with the key and opens it in a new tab. A plain
 * link can't carry the key. Only for the team's own uploads (study package
 * documents), never for model-written pages: a blob URL runs with this app's origin.
 */
export async function openAgentFile(url: string, fileName: string): Promise<void> {
  // Opened first, while the click still counts as the user's: a tab opened after an await is blocked.
  const tab = window.open('', '_blank')
  const response = await agentFetch(url)
  if (!response.ok) {
    tab?.close()
    throw new Error(await agentError(response, `Couldn't open ${fileName}`))
  }
  // Re-typed from a short list: an uploaded HTML or SVG file must never open as a page on this origin.
  const type = (response.headers.get('content-type') ?? '').split(';')[0].trim().toLowerCase()
  const safe = /^(application\/pdf|image\/(png|jpeg|gif|webp))$/.test(type) ? type : 'application/octet-stream'
  const blobUrl = URL.createObjectURL(new Blob([await response.blob()], { type: safe }))
  if (tab) tab.location.href = blobUrl
  else window.location.assign(blobUrl)
  // Long enough for the tab to load it.
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000)
}
