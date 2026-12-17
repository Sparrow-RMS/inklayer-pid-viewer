import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  CONTRIBUTION_LABEL,
  createBot,
  createServer,
  deleteBot,
  deleteServer,
  listBots,
  listServers,
  serverTools,
  tryBot,
  updateBot,
  updateServer,
  type Bot,
  type BotEvent,
  type BotFields,
  type DrawingTool,
  type McpServer,
  type McpServerFields,
  type McpTool,
  type Turn,
} from '../lib/botsApi'
import { DENIED, useRole } from '../lib/role'
import Spinner from '../design/Spinner'
import { backdropClose } from '../lib/backdropClose'
import { tip } from '../design/tooltipCopy'
import './BotsPanel.css'

export interface BotsPanelProps {
  /** The open drawing, which "Try it" runs the Bot on. Null when none is open. */
  studyId: string | null
  /** Room to leave on the right for the chat panel, in px. */
  rightOffset: number
  onClose: () => void
  /** A Bot changed the node breakdown while being tried. Same shape as step3.json. */
  onNodesChanged: (document: unknown) => void
}

type Selection = { kind: 'bot'; id: string | null } | { kind: 'server'; id: string | null }

const NEW_BOT: BotFields = {
  name: '',
  title: '',
  kind: 'built-in',
  instructions: '',
  model: '',
  contributes: [],
  tools: [],
  mcp: [],
  endpoint: '',
  enabled: true,
}

const NEW_SERVER: McpServerFields = { name: '', url: '', transport: 'streamable_http' }

function fieldsOf(bot: Bot): BotFields {
  const { name, title, kind, instructions, model, contributes, tools, mcp, endpoint, enabled } = bot
  return { name, title, kind, instructions, model, contributes, tools, mcp, endpoint, enabled }
}

function toggle(list: string[], item: string, on: boolean): string[] {
  return on ? [...new Set([...list, item])] : list.filter((x) => x !== item)
}

/** The credential field: write-only, so it shows whether one is saved, never its value. */
function CredentialField(props: {
  label: string
  saved: boolean
  value: string | undefined
  onChange: (value: string | undefined) => void
  hint: string
}) {
  const clearing = props.value === ''
  return (
    <label className="bots-field">
      <span>{props.label}</span>
      <input
        type="password"
        autoComplete="off"
        value={clearing ? '' : (props.value ?? '')}
        disabled={clearing}
        placeholder={props.saved ? 'Saved. Type to replace it.' : 'e.g. Bearer sk-…'}
        onChange={(e) => props.onChange(e.target.value || undefined)}
      />
      <small>
        {props.hint}
        {props.saved && (
          <label className="bots-inline">
            <input type="checkbox" checked={clearing} onChange={(e) => props.onChange(e.target.checked ? '' : undefined)} />
            Remove the saved credential
          </label>
        )}
      </small>
    </label>
  )
}

function McpGrants(props: {
  servers: McpServer[]
  grants: BotFields['mcp']
  offered: Record<string, McpTool[] | string | null>
  onLoad: (serverId: string) => void
  onChange: (grants: BotFields['mcp']) => void
}) {
  if (!props.servers.length) {
    return <p className="bots-muted">No MCP servers yet. Add one under MCP servers on the left, then grant its tools here.</p>
  }
  const set = (serverId: string, allowedTools: string[]) =>
    props.onChange([...props.grants.filter((g) => g.serverId !== serverId), ...(allowedTools.length ? [{ serverId, allowedTools }] : [])])
  return (
    <ul className="bots-grants">
      {props.servers.map((server) => {
        const allowed = props.grants.find((g) => g.serverId === server.id)?.allowedTools ?? []
        const offered = props.offered[server.id]
        // Granted tools stay listed even before the server is asked, so a grant is never hidden.
        const names = Array.isArray(offered) ? offered.map((t) => t.name) : allowed
        return (
          <li key={server.id}>
            <div className="bots-grant-head">
              <strong>{server.name}</strong>
              <span className="bots-muted">{allowed.length ? `${allowed.length} tool${allowed.length > 1 ? 's' : ''} granted` : 'not granted'}</span>
              <button onClick={() => props.onLoad(server.id)}>{Array.isArray(offered) ? 'Reload tools' : 'Load tools'}</button>
            </div>
            {offered === null && <p className="bots-muted">Connecting…</p>}
            {typeof offered === 'string' && <p className="bots-error-inline">Could not connect: {offered}</p>}
            {names.length > 0 && (
              <div className="bots-checks">
                {names.map((name) => {
                  const description = Array.isArray(offered) ? offered.find((t) => t.name === name)?.description : undefined
                  return (
                    <label key={name} data-tip={description ? `${name}||${description}` : undefined}>
                      <input type="checkbox" checked={allowed.includes(name)} onChange={(e) => set(server.id, toggle(allowed, name, e.target.checked))} />
                      {name}
                    </label>
                  )
                })}
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

type TryLine = { role: 'user' | 'bot' | 'tool' | 'notice' | 'error'; text: string }

function TryIt({ bot, studyId, onNodesChanged }: { bot: Bot; studyId: string | null; onNodesChanged: (document: unknown) => void }) {
  const [lines, setLines] = useState<TryLine[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const log = useRef<HTMLDivElement>(null)

  // Scrolls the log box only: scrollIntoView would scroll the editor too, and open every Bot at the bottom.
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [lines, busy])

  const send = async () => {
    const message = draft.trim()
    if (!message || busy) return
    const history: Turn[] = lines
      .filter((l) => l.role === 'user' || l.role === 'bot')
      .map((l) => ({ role: l.role === 'user' ? 'user' : 'assistant', text: l.text }))
    setDraft('')
    setLines((prev) => [...prev, { role: 'user', text: message }])
    setBusy(true)
    const add = (line: TryLine) => setLines((prev) => [...prev, line])
    try {
      await tryBot(bot.id, message, history, studyId, (event: BotEvent) => {
        if (event.type === 'tool') add({ role: 'tool', text: `${event.source === 'mcp' ? 'MCP' : 'Drawing'} · ${event.name}` })
        else if (event.type === 'refused') add({ role: 'error', text: `Refused ${event.name}: ${event.reason}` })
        else if (event.type === 'notice') add({ role: 'notice', text: event.text })
        else if (event.type === 'message') add({ role: 'bot', text: event.text })
        else if (event.type === 'error') add({ role: 'error', text: event.message })
        else if (event.type === 'nodes') onNodesChanged(event.document)
      })
    } catch (err) {
      add({ role: 'error', text: (err as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="bots-try">
      <div className="bots-try-head">
        <h3>Try it</h3>
        <span className="bots-muted">{studyId ? 'On the open drawing' : 'No drawing open: only its MCP tools can be used'}</span>
        {lines.length > 0 && <button onClick={() => setLines([])}>Clear</button>}
      </div>
      <div className="bots-try-log" ref={log}>
        {!lines.length && <p className="bots-muted">Ask {bot.name} something its job covers, e.g. “What safeguards protect N1 against high level?”</p>}
        {lines.map((l, i) => (
          <div key={i} className={`bots-line bots-line-${l.role}`}>
            {l.text}
          </div>
        ))}
        {busy && <div className="bots-line bots-line-notice">{bot.name} is working…</div>}
      </div>
      <div className="bots-try-input">
        <textarea
          rows={2}
          value={draft}
          placeholder={`Message ${bot.name}`}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              void send()
            }
          }}
        />
        <button className="bots-primary" onClick={() => void send()} disabled={busy || !draft.trim()}>
          Send
        </button>
      </div>
    </section>
  )
}

function BotEditor(props: {
  bot: Bot | null
  drawingTools: DrawingTool[]
  contributions: string[]
  servers: McpServer[]
  offered: Record<string, McpTool[] | string | null>
  onLoadServerTools: (serverId: string) => void
  onSaved: (bot: Bot) => void
  onDeleted: () => void
  onError: (message: string | null) => void
  studyId: string | null
  onNodesChanged: (document: unknown) => void
}) {
  const { bot } = props
  const [fields, setFields] = useState<BotFields>(bot ? fieldsOf(bot) : NEW_BOT)
  const [busy, setBusy] = useState(false)
  const set = <K extends keyof BotFields>(key: K, value: BotFields[K]) => setFields((f) => ({ ...f, [key]: value }))
  const remote = fields.kind === 'remote-ag-ui'
  const groups = useMemo(() => {
    const out: Record<string, DrawingTool[]> = {}
    for (const t of props.drawingTools) (out[t.group] ??= []).push(t)
    return out
  }, [props.drawingTools])

  const save = async () => {
    setBusy(true)
    try {
      props.onSaved(bot ? await updateBot(bot.id, fields) : await createBot(fields))
      setFields((f) => ({ ...f, authorization: undefined }))
      props.onError(null)
    } catch (err) {
      props.onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!bot || !window.confirm(`Delete ${bot.name}? This cannot be undone.`)) return
    setBusy(true)
    try {
      await deleteBot(bot.id)
      props.onDeleted()
    } catch (err) {
      props.onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="bots-editor">
      <h3>{bot ? bot.name : 'New Bot'}</h3>
      <div className="bots-row">
        <label className="bots-field">
          <span>Name</span>
          <input value={fields.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. Fire Safety" maxLength={60} />
        </label>
        <label className="bots-field">
          <span>Role</span>
          <input value={fields.title} onChange={(e) => set('title', e.target.value)} placeholder="e.g. Fire & gas protection" maxLength={80} />
        </label>
      </div>

      <fieldset className="bots-kind">
        <legend>How it runs</legend>
        <label>
          <input type="radio" checked={!remote} onChange={() => set('kind', 'built-in')} />
          <span>
            <strong>Built-in</strong> — you write its instructions; it runs here on the model you choose.
          </span>
        </label>
        <label>
          <input type="radio" checked={remote} onChange={() => set('kind', 'remote-ag-ui')} />
          <span>
            <strong>Your own agent</strong> — an agent you already run, reached at its AG-UI endpoint, in any framework.
          </span>
        </label>
      </fieldset>

      {remote && (
        <>
          <label className="bots-field">
            <span>AG-UI endpoint</span>
            <input value={fields.endpoint} onChange={(e) => set('endpoint', e.target.value)} placeholder="https://agents.example.com/ag-ui" />
          </label>
          <CredentialField
            label="Authorization header"
            saved={!!bot?.hasAuthorization}
            value={fields.authorization}
            onChange={(v) => set('authorization', v)}
            hint="Sent with every run. Stored encrypted and never shown again. "
          />
        </>
      )}

      <label className="bots-field">
        <span>{remote ? 'Instructions (optional, sent to the agent with each run)' : 'Instructions'}</span>
        <textarea
          rows={6}
          value={fields.instructions}
          onChange={(e) => set('instructions', e.target.value)}
          placeholder="Its job in the team: what it looks for, how it judges, what it must never do."
        />
      </label>
      {!remote && (
        <label className="bots-field bots-narrow">
          <span>Model</span>
          <input value={fields.model} onChange={(e) => set('model', e.target.value)} placeholder="Default (PIPELINE_MODEL)" />
        </label>
      )}

      <div className="bots-field">
        <span>Takes part in</span>
        <div className="bots-checks">
          {props.contributions.map((c) => (
            <label key={c}>
              <input type="checkbox" checked={fields.contributes.includes(c)} onChange={(e) => set('contributes', toggle(fields.contributes, c, e.target.checked))} />
              {CONTRIBUTION_LABEL[c] ?? c}
            </label>
          ))}
        </div>
      </div>

      <div className="bots-field">
        <span>Drawing tools</span>
        {Object.entries(groups).map(([group, list]) => (
          <div key={group} className="bots-tool-group">
            <em>{group}</em>
            <div className="bots-checks">
              {list.map((t) => (
                <label key={t.name} data-tip={t.description ? `${t.name}||${t.description}` : undefined} className={t.writes ? 'bots-writes' : undefined}>
                  <input type="checkbox" checked={fields.tools.includes(t.name)} onChange={(e) => set('tools', toggle(fields.tools, t.name, e.target.checked))} />
                  {t.name}
                  {t.writes && <span className="bots-badge">changes the study</span>}
                </label>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div className="bots-field">
        <span>MCP tools</span>
        <McpGrants servers={props.servers} grants={fields.mcp} offered={props.offered} onLoad={props.onLoadServerTools} onChange={(mcp) => set('mcp', mcp)} />
      </div>

      <label className="bots-inline">
        <input type="checkbox" checked={fields.enabled} onChange={(e) => set('enabled', e.target.checked)} />
        Switched on
      </label>

      <div className="bots-actions">
        <button className="bots-primary" onClick={() => void save()} disabled={busy || !fields.name.trim()}>
          {bot ? 'Save changes' : 'Create Bot'}
        </button>
        {busy && <Spinner label="Saving…" />}
        {bot && (
          <button className="bots-danger" onClick={() => void remove()} disabled={busy}>
            Delete
          </button>
        )}
      </div>

      {bot && <TryIt key={bot.id} bot={bot} studyId={props.studyId} onNodesChanged={props.onNodesChanged} />}
    </div>
  )
}

function ServerEditor(props: {
  server: McpServer | null
  offered: McpTool[] | string | null | undefined
  onTest: (serverId: string) => void
  onSaved: (server: McpServer) => void
  onDeleted: () => void
  onError: (message: string | null) => void
}) {
  const { server } = props
  const [fields, setFields] = useState<McpServerFields>(
    server ? { name: server.name, url: server.url, transport: server.transport } : NEW_SERVER,
  )
  const [busy, setBusy] = useState(false)
  const set = <K extends keyof McpServerFields>(key: K, value: McpServerFields[K]) => setFields((f) => ({ ...f, [key]: value }))

  const save = async () => {
    setBusy(true)
    try {
      const saved = server ? await updateServer(server.id, fields) : await createServer(fields)
      setFields((f) => ({ ...f, authorization: undefined }))
      props.onSaved(saved)
      props.onTest(saved.id)
      props.onError(null)
    } catch (err) {
      props.onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!server || !window.confirm(`Remove ${server.name}? Every Bot loses the tools it was granted from it.`)) return
    setBusy(true)
    try {
      await deleteServer(server.id)
      props.onDeleted()
    } catch (err) {
      props.onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="bots-editor">
      <h3>{server ? server.name : 'New MCP server'}</h3>
      <p className="bots-muted">
        A remote MCP server (streamable HTTP or SSE): company standards, incident history, plant data. Register it once, then grant its tools
        to Bots one by one.
      </p>
      <label className="bots-field">
        <span>Name</span>
        <input value={fields.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. Plant data" maxLength={60} />
      </label>
      <div className="bots-row">
        <label className="bots-field">
          <span>Address</span>
          <input value={fields.url} onChange={(e) => set('url', e.target.value)} placeholder="https://mcp.example.com/mcp" />
        </label>
        <label className="bots-field bots-narrow">
          <span>Transport</span>
          <select value={fields.transport} onChange={(e) => set('transport', e.target.value as McpServerFields['transport'])}>
            <option value="streamable_http">Streamable HTTP</option>
            <option value="sse">SSE</option>
          </select>
        </label>
      </div>
      <CredentialField
        label="Authorization header"
        saved={!!server?.hasAuthorization}
        value={fields.authorization}
        onChange={(v) => set('authorization', v)}
        hint="Sent to the server on every request. Stored encrypted and never shown again. "
      />
      <div className="bots-actions">
        <button className="bots-primary" onClick={() => void save()} disabled={busy || !fields.name.trim() || !fields.url.trim()}>
          {server ? 'Save and test' : 'Add and test'}
        </button>
        {busy && <Spinner label="Saving and testing…" />}
        {server && (
          <button onClick={() => props.onTest(server.id)} disabled={busy}>
            Test connection
          </button>
        )}
        {server && (
          <button className="bots-danger" onClick={() => void remove()} disabled={busy}>
            Remove
          </button>
        )}
      </div>
      {server && props.offered !== undefined && (
        <div className="bots-test">
          {props.offered === null ? (
            <p className="bots-muted">Connecting…</p>
          ) : typeof props.offered === 'string' ? (
            <p className="bots-error-inline">Could not connect: {props.offered}</p>
          ) : (
            <>
              <p className="bots-ok">Connected. It offers {props.offered.length} tool{props.offered.length === 1 ? '' : 's'}:</p>
              <ul>
                {props.offered.map((t) => (
                  <li key={t.name}>
                    <code>{t.name}</code> {t.description && <span className="bots-muted">— {t.description}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  )
}

export default function BotsPanel({ studyId, rightOffset, onClose, onNodesChanged }: BotsPanelProps) {
  const { isAdmin } = useRole()
  const lockTitle = isAdmin ? undefined : DENIED
  const [bots, setBots] = useState<Bot[]>([])
  const [servers, setServers] = useState<McpServer[]>([])
  const [drawingTools, setDrawingTools] = useState<DrawingTool[]>([])
  const [contributions, setContributions] = useState<string[]>([])
  // server id -> its tools, why they could not be listed, or null while connecting
  const [offered, setOffered] = useState<Record<string, McpTool[] | string | null>>({})
  const [selected, setSelected] = useState<Selection | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)

  const refresh = useCallback(async () => {
    const [b, s] = await Promise.all([listBots(), listServers()])
    setBots(b.bots)
    setDrawingTools(b.drawingTools)
    setContributions(b.contributions)
    setServers(s)
    return b.bots
  }, [])

  useEffect(() => {
    refresh()
      .then((list) => {
        setLoaded(true)
        setSelected((sel) => sel ?? (list.length ? { kind: 'bot', id: list[0].id } : { kind: 'bot', id: null }))
      })
      .catch((err: Error) => setError(`${err.message}. Is the agent server running (\`uv run hazop-agent serve\` in agent/)?`))
  }, [refresh])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const loadServerTools = useCallback(async (serverId: string) => {
    setOffered((o) => ({ ...o, [serverId]: null }))
    try {
      const result = await serverTools(serverId)
      setOffered((o) => ({ ...o, [serverId]: result.ok ? result.tools : (result.error ?? 'unknown error') }))
    } catch (err) {
      setOffered((o) => ({ ...o, [serverId]: (err as Error).message }))
    }
  }, [])

  const bot = selected?.kind === 'bot' && selected.id ? (bots.find((b) => b.id === selected.id) ?? null) : null
  const server = selected?.kind === 'server' && selected.id ? (servers.find((s) => s.id === selected.id) ?? null) : null
  const editorKey = selected ? `${selected.kind}:${selected.id ?? 'new'}` : 'none'
  const body = useRef<HTMLDivElement>(null)
  // Each Bot or server opens at the top of its form, not where the last one was scrolled to.
  useEffect(() => {
    body.current?.scrollTo({ top: 0 })
  }, [editorKey])

  return (
    <div className="bots-backdrop" style={{ right: rightOffset }} {...backdropClose(onClose)}>
      <div className="bots" role="dialog" aria-modal="true" aria-label="Bots">
        <header className="bots-header">
          <div className="bots-title">
            <h2>Bots</h2>
            <span className="bots-muted">The members of your HAZOP team, and what each one may use.</span>
          </div>
          <button className="bots-close" onClick={onClose} aria-label="Close Bots" data-tip={tip('dialog.close')}>
            ×
          </button>
        </header>
        {error && <div className="bots-error">{error}</div>}
        <div className="bots-main">
          <nav className="bots-nav">
            <div className="bots-nav-head">
              <h4>Bots</h4>
              <button onClick={() => setSelected({ kind: 'bot', id: null })} disabled={!isAdmin} data-tip={lockTitle}>+ New</button>
            </div>
            <ul>
              {bots.map((b) => (
                <li key={b.id}>
                  <button
                    className={selected?.kind === 'bot' && selected.id === b.id ? 'bots-nav-active' : undefined}
                    onClick={() => setSelected({ kind: 'bot', id: b.id })}
                  >
                    <span className="bots-nav-name">
                      {b.name}
                      {!b.enabled && <span className="bots-badge">off</span>}
                    </span>
                    <span className="bots-muted">{b.kind === 'remote-ag-ui' ? 'Your own agent' : b.title || 'Built-in'}</span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="bots-nav-head">
              <h4>MCP servers</h4>
              <button onClick={() => setSelected({ kind: 'server', id: null })} disabled={!isAdmin} data-tip={lockTitle}>+ Add</button>
            </div>
            <ul>
              {servers.map((s) => (
                <li key={s.id}>
                  <button
                    className={selected?.kind === 'server' && selected.id === s.id ? 'bots-nav-active' : undefined}
                    onClick={() => setSelected({ kind: 'server', id: s.id })}
                  >
                    <span className="bots-nav-name">{s.name}</span>
                    <span className="bots-muted">{new URL(s.url).host}</span>
                  </button>
                </li>
              ))}
              {loaded && !servers.length && <li className="bots-muted bots-nav-empty">None yet</li>}
            </ul>
          </nav>
          <div className="bots-body" ref={body}>
            {!loaded && !error && <Spinner label="Loading…" />}
            {/* Every write, Try and tool load is inside: one disabled fieldset covers them all for non-admins. */}
            <fieldset className="bots-lock" disabled={!isAdmin} data-tip={lockTitle}>
            {selected?.kind === 'bot' && loaded && (
              <BotEditor
                key={editorKey}
                bot={bot}
                drawingTools={drawingTools}
                contributions={contributions}
                servers={servers}
                offered={offered}
                onLoadServerTools={(id) => void loadServerTools(id)}
                onSaved={(saved) => void refresh().then(() => setSelected({ kind: 'bot', id: saved.id }))}
                onDeleted={() => void refresh().then(() => setSelected({ kind: 'bot', id: null }))}
                onError={setError}
                studyId={studyId}
                onNodesChanged={onNodesChanged}
              />
            )}
            {selected?.kind === 'server' && (
              <ServerEditor
                key={editorKey}
                server={server}
                offered={server ? offered[server.id] : undefined}
                onTest={(id) => void loadServerTools(id)}
                onSaved={(saved) => void refresh().then(() => setSelected({ kind: 'server', id: saved.id }))}
                onDeleted={() => void refresh().then(() => setSelected({ kind: 'bot', id: null }))}
                onError={setError}
              />
            )}
            </fieldset>
          </div>
        </div>
      </div>
    </div>
  )
}
