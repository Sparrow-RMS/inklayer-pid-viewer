// Client for the agent's sign-in, invitations and users (agent/src/hazop_agent/auth.py).
// The whole contract lives here, so a backend change is one file.

import { agentError, agentFetch, agentUrl, clearToken, getToken, setToken, USER_KEY } from './agentClient'

export type Role = 'admin' | 'member' | 'viewer'
export interface Organisation { id: string; name: string }
/** organisation comes with sign-in and /auth/me only; team lists leave it out. */
export interface AuthUser { id: string; email: string; name: string; role: Role; organisation?: Organisation }
export interface Invitation { id: string; email: string; role: Role; expiresAt: string; createdAt: string }
export interface CreatedInvitation extends Invitation { token: string }

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await agentFetch(agentUrl(`/agent${path}`), init)
  if (!response.ok) throw new Error(await agentError(response, 'Request failed'))
  return (response.status === 204 ? undefined : await response.json()) as T
}

/** The link an admin sends: copy-link only, no email. */
export const inviteLink = (token: string) => `${window.location.origin}/signup?token=${encodeURIComponent(token)}`

/** The session kept across a refresh: the stored token plus the user it was issued to. */
export function storedSession(): AuthUser | null {
  if (!getToken()) return null
  try { return JSON.parse(localStorage.getItem(USER_KEY) ?? 'null') } catch { return null }
}

/** Whether people sign in through Grasim, so our own sign-in and signup forms are off. A failed call says no. */
export const grasimSignIn = () => request<{ grasim?: boolean }>('/health').then((health) => health.grasim === true, () => false)

export async function login(email: string, password: string): Promise<AuthUser> {
  const { token, user } = await request<{ token: string; user: AuthUser }>('/auth/login', json('POST', { email, password }))
  setToken(token)
  localStorage.setItem(USER_KEY, JSON.stringify(user))
  return user
}

/** Ends the session on the agent too (so a copied token stops working) and forgets it here. The request
 * takes the token before clearToken() runs and isn't waited for, so offline or slow, sign-out still works. */
export const logout = () => {
  request<void>('/auth/logout', { method: 'POST' }).catch(() => {})
  clearToken()
}

/** The signed-in user as the agent sees them now (a role change applies at once), stored in place of the old copy. */
export async function refreshUser(): Promise<AuthUser> {
  const { user } = await request<{ user: AuthUser }>('/auth/me')
  if (getToken()) localStorage.setItem(USER_KEY, JSON.stringify(user))
  return user
}

// POST, not GET: the token stays out of URLs and so out of access logs.
export const checkInvitation = (token: string) => request<{ email: string; role: Role; organisation: string }>('/invitations/check', json('POST', { token }))
export const signup = (token: string, name: string, password: string) => request<unknown>('/auth/signup', json('POST', { token, name, password }))

export const createInvitation = (email: string, role: 'member' | 'viewer') => request<CreatedInvitation>('/invitations', json('POST', { email, role }))
export const listInvitations = () => request<Invitation[]>('/invitations')
export const revokeInvitation = (id: string) => request<void>(`/invitations/${encodeURIComponent(id)}`, { method: 'DELETE' })

export const listUsers = () => request<(AuthUser & { createdAt: string })[]>('/users')
export const setUserRole = (id: string, role: 'member' | 'viewer') => request<AuthUser>(`/users/${encodeURIComponent(id)}`, json('PATCH', { role }))
export const removeUser = (id: string) => request<void>(`/users/${encodeURIComponent(id)}`, { method: 'DELETE' })
