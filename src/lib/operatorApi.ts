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
  users: number; admins: number | null; pendingInvitations: number; createdAt: string; createdBy: string | null
  /** The shared app key (AGENT_API_KEYS) still works for this organisation: the default. */
  sharedKey: boolean
  /** Active keys of its own. */
  ownKeys: number
  /** HAZOP pipeline runs allowed in the contract, in all; null = no limit. Only fresh runs count. */
  runLimit: number | null
  runsUsed: number
}
export interface AdminInvitation { id: string; email: string; role: 'admin'; token: string; expiresAt: string }
export interface NewTenant { name: string; adminEmail: string; seats?: number | null; region?: string | null; contractEnd?: string | null; runLimit?: number | null }
export interface TenantChange { status?: 'active' | 'suspended'; seats?: number | null; contractEnd?: string | null; runLimit?: number | null; sharedKey?: boolean }
export interface ApiKey { id: string; name: string; prefix: string; createdAt: string; createdBy: string | null; lastUsedAt: string | null; revokedAt: string | null }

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

/** Ends the session on the agent too (so a copied token stops working) and forgets it here. The request
 * takes the token before forget() runs and isn't waited for, so offline or slow, sign-out still works. */
export const operatorLogout = () => {
  request<void>('/logout', { method: 'POST' }).catch(() => {})
  forget()
}
export const operatorMe = () => request<{ operator: Operator }>('/me').then((r) => r.operator)
/** Every organisation, or those whose name or region contains `q` (searched on the agent). */
export const listTenants = (q = '') => request<Tenant[]>(q ? `/tenants?q=${encodeURIComponent(q)}` : '/tenants')
export const createTenant = (tenant: NewTenant) => request<{ tenant: Tenant; invitation: AdminInvitation | null }>('/tenants', send('POST', tenant))
export const updateTenant = (id: string, change: TenantChange) => request<Tenant>(`/tenants/${encodeURIComponent(id)}`, send('PATCH', change))
export const inviteAdmin = (id: string, email: string) => request<AdminInvitation>(`/tenants/${encodeURIComponent(id)}/admin-invitations`, send('POST', { email }))

// --- an organisation's own API keys (agent api_keys.py) --------------------------------------------
const keysPath = (id: string) => `/tenants/${encodeURIComponent(id)}/api-keys`
export const listApiKeys = (id: string) => request<{ sharedKey: boolean; keys: ApiKey[] }>(keysPath(id))
/** The key itself (`secret`) comes back only here, once. */
export const createApiKey = (id: string, name: string) => request<{ key: ApiKey; secret: string }>(keysPath(id), send('POST', { name }))
export const revokeApiKey = (id: string, keyId: string) => request<void>(`${keysPath(id)}/${encodeURIComponent(keyId)}`, { method: 'DELETE' })

// --- billing: what each organisation's AI use costs (agent usage.py) ---------------------------

export const FEATURES = ['pipeline', 'worksheet', 'chat', '3d-view', '3d-nodes', 'survey', 'client-review', 'other'] as const
export type Feature = typeof FEATURES[number]
export interface Tokens { input: number; output: number; cacheRead: number; cacheWrite: number }
export interface Totals { calls: number; cost: number; unpricedCalls: number; tokens: Tokens; drawingsRun: number }
export interface TenantBilling extends Totals {
  id: string; name: string; status: 'active' | 'suspended'; open: boolean; users: number; seats: number | null
  byFeature: Partial<Record<Feature, { calls: number; cost: number }>>
}
export interface BillingReport {
  month: string; currency: 'USD'; tenants: TenantBilling[]
  total: { calls: number; cost: number; unpricedCalls: number }
  /** Models used that month with no price: their calls have no cost. */
  unpricedModels: string[]
}
export interface MonthBilling extends Totals { month: string; byFeature: Partial<Record<Feature, number>> }
export interface ModelBilling { model: string; provider: string; calls: number; cost: number | null; unpricedCalls: number; inputTokens: number; outputTokens: number }
export interface TenantHistory { tenant: Tenant; currency: 'USD'; months: MonthBilling[]; byModel: ModelBilling[] }

export const getBilling = (month: string) => request<BillingReport>(`/billing?month=${encodeURIComponent(month)}`)
export const getTenantBilling = (id: string, months = 6) => request<TenantHistory>(`/tenants/${encodeURIComponent(id)}/billing?months=${months}`)

/** The month's billing as a CSV download (fetched with the operator's token, then saved). */
export async function downloadBillingCsv(month: string): Promise<void> {
  const headers = withApiKey()
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(agentUrl(`/agent/operator/billing.csv?month=${encodeURIComponent(month)}`), { headers })
  if (!response.ok) throw new Error(`Couldn't download the spreadsheet (${response.status})`)
  const url = URL.createObjectURL(await response.blob())
  const link = Object.assign(document.createElement('a'), { href: url, download: `sparrow-billing-${month}.csv` })
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
