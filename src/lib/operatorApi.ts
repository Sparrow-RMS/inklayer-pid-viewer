// Client for the operator console (agent/src/hazop_agent/operators.py): Sparrow's operators
// create and look after client organisations. The operator's session is kept apart from a
// user's (its own storage key and token), so signing in to one never signs in to the other.

import { agentUrl, withApiKey } from './agentClient'

export interface Operator { id: string; email: string; name: string }
export interface Tenant {
  id: string; name: string; status: 'active' | 'suspended'
  /** Active and the contract (if it has an end date) not over: its users can sign in. */
  open: boolean
  tier: 'pooled' | 'silo'; region: string | null; seats: number | null; contractEnd: string | null
  users: number; admins: number; pendingInvitations: number; createdAt: string; createdBy: string | null
}
export interface AdminInvitation { id: string; email: string; role: 'admin'; token: string; expiresAt: string }
export interface NewTenant { name: string; adminEmail: string; seats?: number | null; region?: string | null; contractEnd?: string | null }
export interface TenantChange { status?: 'active' | 'suspended'; seats?: number | null; contractEnd?: string | null }

const TOKEN_KEY = 'inklayer.operator.session'
const OPERATOR_KEY = 'inklayer.operator'
export const OPERATOR_LOGIN = '/operator/login'

const forget = () => {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(OPERATOR_KEY)
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = withApiKey(init.headers)
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body) headers.set('Content-Type', 'application/json')
  const response = await fetch(agentUrl(`/agent/operator${path}`), { ...init, headers })
  if (response.status === 401 && path !== '/login') {
    // The operator session is over (expired, or the operator was removed): back to the console's sign-in.
    forget()
    window.location.assign(OPERATOR_LOGIN)
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : body?.detail?.[0]?.msg
    throw new Error(detail || `Request failed (${response.status})`)
  }
  return (response.status === 204 ? undefined : await response.json()) as T
}

const send = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) })

export function storedOperator(): Operator | null {
  if (!localStorage.getItem(TOKEN_KEY)) return null
  try { return JSON.parse(localStorage.getItem(OPERATOR_KEY) ?? 'null') } catch { return null }
}

export async function operatorLogin(email: string, password: string): Promise<Operator> {
  const { token, operator } = await request<{ token: string; operator: Operator }>('/login', send('POST', { email, password }))
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(OPERATOR_KEY, JSON.stringify(operator))
  return operator
}

export const operatorLogout = forget
export const operatorMe = () => request<{ operator: Operator }>('/me').then((r) => r.operator)
export const listTenants = () => request<Tenant[]>('/tenants')
export const createTenant = (tenant: NewTenant) => request<{ tenant: Tenant; invitation: AdminInvitation }>('/tenants', send('POST', tenant))
export const updateTenant = (id: string, change: TenantChange) => request<Tenant>(`/tenants/${encodeURIComponent(id)}`, send('PATCH', change))
export const inviteAdmin = (id: string, email: string) => request<AdminInvitation>(`/tenants/${encodeURIComponent(id)}/admin-invitations`, send('POST', { email }))
