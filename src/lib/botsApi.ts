/**
 * Client for the agent server's Bot and MCP server routes
 * (agent/src/hazop_agent/bots/routes.py): the members of a HAZOP team, what
 * each may use, and running one to try it.
 *
 * Credentials are write-only. A record says `hasAuthorization`; sending
 * `authorization` sets it, '' clears it, and leaving it out keeps it.
 */
import { agentError, agentFetch, agentUrl } from './agentClient'

const AGENT_API = agentUrl('/agent')

export type BotKind = 'built-in' | 'remote-ag-ui'
export type Transport = 'streamable_http' | 'sse'

export interface McpGrant {
  serverId: string
  allowedTools: string[]
}

export interface Bot {
  id: string
  name: string
  title: string
  kind: BotKind
  instructions: string
  model: string
  contributes: string[]
  tools: string[]
  mcp: McpGrant[]
  endpoint: string
  enabled: boolean
  isDefault: boolean
  hasAuthorization: boolean
  createdAt: string
  updatedAt: string
}

export interface BotFields {
  name: string
  title: string
  kind: BotKind
  instructions: string
  model: string
  contributes: string[]
  tools: string[]
  mcp: McpGrant[]
  endpoint: string
  enabled: boolean
  authorization?: string
}

export interface DrawingTool {
  name: string
  description: string
  group: string
  /** Changes the study (the node breakdown), not only reads it. */
  writes: boolean
}

export interface McpServer {
  id: string
  name: string
  url: string
  transport: Transport
  hasAuthorization: boolean
}

export interface McpServerFields {
  name: string
  url: string
  transport: Transport
  authorization?: string
}

export interface McpTool {
  name: string
  description: string
}

export type BotEvent =
  | { type: 'tool'; name: string; args: Record<string, unknown>; source: 'drawing' | 'mcp' }
  | { type: 'refused'; name: string; reason: string }
  | { type: 'nodes'; document: unknown }
  | { type: 'notice'; text: string }
  | { type: 'message'; text: string }
  | { type: 'error'; message: string }

export interface Turn {
  role: 'user' | 'assistant'
  text: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await agentFetch(`${AGENT_API}${path}`, init)
  if (!response.ok) throw new Error(await agentError(response, 'Request failed'))
  return (response.status === 204 ? undefined : await response.json()) as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export function listBots(): Promise<{ bots: Bot[]; drawingTools: DrawingTool[]; contributions: string[] }> {
  return request('/bots')
}

export function createBot(fields: BotFields): Promise<Bot> {
  return request('/bots', json('POST', fields))
}

export function updateBot(id: string, fields: Partial<BotFields>): Promise<Bot> {
  return request(`/bots/${encodeURIComponent(id)}`, json('PATCH', fields))
}

export function deleteBot(id: string): Promise<void> {
  return request(`/bots/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function listServers(): Promise<McpServer[]> {
  return request('/mcp-servers')
}

export function createServer(fields: McpServerFields): Promise<McpServer> {
  return request('/mcp-servers', json('POST', fields))
}

export function updateServer(id: string, fields: Partial<McpServerFields>): Promise<McpServer> {
  return request(`/mcp-servers/${encodeURIComponent(id)}`, json('PATCH', fields))
}

export function deleteServer(id: string): Promise<void> {
  return request(`/mcp-servers/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** Connects to the server and lists its tools: the connection test, and the Bot editor's choices. */
export function serverTools(id: string): Promise<{ ok: boolean; tools: McpTool[]; error?: string }> {
  return request(`/mcp-servers/${encodeURIComponent(id)}/tools`)
}

/** Runs the Bot on one message, on the open drawing when there is one. */
export async function tryBot(
  id: string,
  message: string,
  history: Turn[],
  studyId: string | null,
  onEvent: (event: BotEvent) => void,
): Promise<void> {
  const response = await agentFetch(`${AGENT_API}/bots/${encodeURIComponent(id)}/try`, json('POST', { message, history, studyId }))
  if (!response.ok || !response.body) throw new Error(await agentError(response, 'Request failed'))
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffered = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffered += value
    const lines = buffered.split('\n')
    buffered = lines.pop() ?? ''
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as BotEvent)
  }
  if (buffered.trim()) onEvent(JSON.parse(buffered) as BotEvent)
}

export const CONTRIBUTION_LABEL: Record<string, string> = {
  nodes: 'Nodes',
  causes: 'Causes',
  consequences: 'Consequences',
  safeguards: 'Safeguards',
  recommendations: 'Recommendations',
  review: 'Review',
}
