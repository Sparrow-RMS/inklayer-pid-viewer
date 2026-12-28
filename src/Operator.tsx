// The operator console, at /operator: Sparrow's sales and ops people create client organisations,
// send the first admin an invite link, set seats and contract end, give it API keys of its own,
// and suspend or reactivate;
// /operator/billing shows what each organisation's AI use costs, month by month.
// Separate from the client application: its own sign-in, its own session (lib/operatorApi.ts).
// Operators themselves are made with `hazop-agent create-operator`.

import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useNavigate } from 'react-router-dom'
import Symbol from './components/Symbol'
import SparrowLockup from './components/SparrowLockup'
import { tip } from './design/tooltipCopy'
import { inviteLink } from './lib/authApi'
import {
  createApiKey, createTenant, downloadBillingCsv, FEATURES, getBilling, getTenantBilling, inviteAdmin, listApiKeys, listTenants,
  operatorLogin, operatorLogout, operatorMe, revokeApiKey, storedOperator, updateTenant,
  type AdminInvitation, type ApiKey, type BillingReport, type Feature, type Operator, type Tenant, type TenantBilling, type TenantHistory,
} from './lib/operatorApi'
import { backdropClose } from './lib/backdropClose'
import './Portal.css'
import './Operator.css'

const message = (err: unknown) => (err instanceof Error ? err.message : String(err))
const day = (iso: string) => new Date(iso).toLocaleDateString()

function Brand() {
  return <SparrowLockup module="Operator console" />
}

function OperatorLogin({ onSignIn }: { onSignIn: (operator: Operator) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSignIn(await operatorLogin(email.trim(), password))
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }
  return <main className="login-screen operator-login">
    <section className="login-form-side">
      <div className="login-form-wrap">
        <Brand />
        <header className="login-heading operator-login-heading">
          <h1>Operator sign-in</h1>
          <p>For Sparrow staff who set up and look after client organisations. Client users sign in at <a href="/login">the app</a>.</p>
        </header>
        <form className="sign-in-form" onSubmit={submit}>
          <label htmlFor="op-email">Email</label>
          <div className="login-input-wrap"><Symbol>badge</Symbol><input autoComplete="username" id="op-email" onChange={(event) => setEmail(event.target.value)} placeholder="you@sparrowrms.in" required type="email" value={email} /></div>
          <label htmlFor="op-password">Password</label>
          <div className="login-input-wrap"><Symbol>lock</Symbol><input autoComplete="current-password" id="op-password" onChange={(event) => setPassword(event.target.value)} required type="password" value={password} /></div>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button className="sign-in-button" disabled={busy} type="submit">Sign in <Symbol>arrow_forward</Symbol></button>
        </form>
      </div>
    </section>
  </main>
}

function Dialog({ icon, title, blurb, onClose, children }: { icon: string; title: string; blurb: string; onClose: () => void; children: ReactNode }) {
  return <div className="dialog-backdrop" {...backdropClose(onClose)}>
    <section aria-labelledby="op-dialog-title" aria-modal="true" className="member-dialog" role="dialog">
      <header className="dialog-header">
        <span className="dialog-icon"><Symbol>{icon}</Symbol></span>
        <div><h2 id="op-dialog-title">{title}</h2><p>{blurb}</p></div>
        <button aria-label="Close dialog" className="icon-button" onClick={onClose} type="button"><Symbol>close</Symbol></button>
      </header>
      <div className="dialog-form">{children}</div>
    </section>
  </div>
}

/** The admin's invite link: shown once, since the agent keeps only its hash. */
function LinkResult({ invitation, onDone }: { invitation: AdminInvitation; onDone: () => void }) {
  const url = inviteLink(invitation.token)
  const [copied, setCopied] = useState(false)
  const copy = () => navigator.clipboard?.writeText(url).then(() => setCopied(true), () => {})
  return <>
    <div className="invite-link" role="status">
      <span>Send this link to <strong>{invitation.email}</strong>. It works once and expires on {day(invitation.expiresAt)}. They choose their own password and join as admin. It is shown only now.</span>
      <input aria-label="Admin invite link" onFocus={(event) => event.target.select()} readOnly value={url} />
      <button className="button-secondary" onClick={() => void copy()} type="button"><Symbol>content_copy</Symbol>{copied ? 'Copied' : 'Copy link'}</button>
    </div>
    <div className="op-dialog-actions"><button className="button-primary" onClick={onDone} type="button">Done</button></div>
  </>
}

function CreateDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (tenant: Tenant) => void }) {
  const [form, setForm] = useState({ name: '', adminEmail: '', seats: '', region: '', contractEnd: '', runLimit: '' })
  const [invitation, setInvitation] = useState<AdminInvitation | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm({ ...form, [key]: event.target.value })
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const created = await createTenant({
        name: form.name.trim(), adminEmail: form.adminEmail.trim(), seats: form.seats ? Number(form.seats) : null,
        region: form.region.trim() || null, contractEnd: form.contractEnd || null, runLimit: form.runLimit ? Number(form.runLimit) : null,
      })
      onCreated(created.tenant)
      if (created.invitation) setInvitation(created.invitation)
      else onClose()
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }
  return <Dialog blurb={invitation ? 'Created. Now send the first admin their link.' : 'Its first admin gets an invite link and invites their own team.'} icon="domain_add" onClose={onClose} title="New organisation">
    {invitation ? <LinkResult invitation={invitation} onDone={onClose} /> : <form className="op-form" onSubmit={submit}>
      <label htmlFor="op-name">Organisation name</label>
      <div className="field-wrap"><Symbol>domain</Symbol><input id="op-name" maxLength={200} onChange={set('name')} placeholder="Acme Refining" required value={form.name} /></div>
      <label htmlFor="op-admin">First admin's email</label>
      <div className="field-wrap"><Symbol>alternate_email</Symbol><input id="op-admin" onChange={set('adminEmail')} placeholder="hse.lead@acme.com" required type="email" value={form.adminEmail} /></div>
      <div className="op-field-row">
        <span><label htmlFor="op-seats">Seats</label><div className="field-wrap"><input id="op-seats" min={1} onChange={set('seats')} placeholder="No limit" type="number" value={form.seats} /></div></span>
        <span><label htmlFor="op-end">Contract end</label><div className="field-wrap"><input id="op-end" onChange={set('contractEnd')} type="date" value={form.contractEnd} /></div></span>
      </div>
      <label htmlFor="op-runs">HAZOP pipeline runs <small>(for the whole contract)</small></label>
      <div className="field-wrap"><Symbol>schema</Symbol><input id="op-runs" min={0} onChange={set('runLimit')} placeholder="No limit" type="number" value={form.runLimit} /></div>
      <small className="field-hint">Each new drawing that runs to the end counts once. Failed runs and opening a drawing already run are free.</small>
      <label htmlFor="op-region">Region <small>(optional, recorded only for now)</small></label>
      <div className="field-wrap"><Symbol>public</Symbol><input id="op-region" maxLength={50} onChange={set('region')} placeholder="e.g. in, eu, us" value={form.region} /></div>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <div className="op-dialog-actions">
        <button className="button-secondary" onClick={onClose} type="button">Cancel</button>
        <button className="button-primary" disabled={busy} type="submit"><Symbol>add</Symbol>Create and get link</button>
      </div>
    </form>}
  </Dialog>
}

function AdminDialog({ tenant, onClose, onInvited }: { tenant: Tenant; onClose: () => void; onInvited: () => void }) {
  const [email, setEmail] = useState('')
  const [invitation, setInvitation] = useState<AdminInvitation | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      setInvitation(await inviteAdmin(tenant.id, email.trim()))
      onInvited()
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }
  return <Dialog blurb={`Another admin for ${tenant.name}, or a new link for one whose link expired or was lost. An older link for the same email stops working.`} icon="shield_person" onClose={onClose} title="Admin invite link">
    {invitation ? <LinkResult invitation={invitation} onDone={onClose} /> : <form className="op-form" onSubmit={submit}>
      <label htmlFor="op-admin-email">Admin's email</label>
      <div className="field-wrap"><Symbol>alternate_email</Symbol><input id="op-admin-email" onChange={(event) => setEmail(event.target.value)} required type="email" value={email} /></div>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <div className="op-dialog-actions">
        <button className="button-secondary" onClick={onClose} type="button">Cancel</button>
        <button className="button-primary" disabled={busy} type="submit"><Symbol>link</Symbol>Make link</button>
      </div>
    </form>}
  </Dialog>
}

function EditDialog({ tenant, onClose, onSaved }: { tenant: Tenant; onClose: () => void; onSaved: (tenant: Tenant) => void }) {
  const [seats, setSeats] = useState(tenant.seats?.toString() ?? '')
  const [contractEnd, setContractEnd] = useState(tenant.contractEnd ?? '')
  const [runLimit, setRunLimit] = useState(tenant.runLimit?.toString() ?? '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSaved(await updateTenant(tenant.id, { seats: seats ? Number(seats) : null, contractEnd: contractEnd || null, runLimit: runLimit ? Number(runLimit) : null }))
      onClose()
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }
  return <Dialog blurb={`Lowering seats below ${tenant.users + tenant.pendingInvitations} in use keeps everyone, but blocks new invitations. After the contract end, nobody in ${tenant.name} can sign in. ${tenant.runsUsed} HAZOP run${tenant.runsUsed === 1 ? '' : 's'} used so far.`} icon="tune" onClose={onClose} title={`Seats, runs and contract · ${tenant.name}`}>
    <form className="op-form" onSubmit={submit}>
      <div className="op-field-row">
        <span><label htmlFor="op-edit-seats">Seats</label><div className="field-wrap"><input id="op-edit-seats" min={1} onChange={(event) => setSeats(event.target.value)} placeholder="No limit" type="number" value={seats} /></div></span>
        <span><label htmlFor="op-edit-end">Contract end</label><div className="field-wrap"><input id="op-edit-end" onChange={(event) => setContractEnd(event.target.value)} type="date" value={contractEnd} /></div></span>
      </div>
      <label htmlFor="op-edit-runs">HAZOP pipeline runs <small>(for the whole contract)</small></label>
      <div className="field-wrap"><input id="op-edit-runs" min={0} onChange={(event) => setRunLimit(event.target.value)} placeholder="No limit" type="number" value={runLimit} /></div>
      <small className="field-hint">Leave a field empty for no limit or no end date. To give more runs, raise the run limit; runs already used stay counted.</small>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <div className="op-dialog-actions">
        <button className="button-secondary" onClick={onClose} type="button">Cancel</button>
        <button className="button-primary" disabled={busy} type="submit">Save</button>
      </div>
    </form>
  </Dialog>
}

/** The organisation's own API keys, and whether the shared app key still works for it. */
function KeysDialog({ tenant, onClose, onChanged }: { tenant: Tenant; onClose: () => void; onChanged: (tenant: Tenant) => void }) {
  const [keys, setKeys] = useState<ApiKey[] | null>(null)
  const [shared, setShared] = useState(tenant.sharedKey)
  const [name, setName] = useState('')
  const [made, setMade] = useState<{ key: ApiKey; secret: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const load = () => listApiKeys(tenant.id).then((r) => { setKeys(r.keys); setShared(r.sharedKey) }, (err) => setError(message(err)))
  useEffect(() => { void load() }, [tenant.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const active = (keys ?? []).filter((k) => !k.revokedAt)

  const act = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    try { await work() } catch (err) { setError(message(err)) } finally { setBusy(false) }
  }
  const make = (event: FormEvent) => {
    event.preventDefault()
    void act(async () => {
      setMade(await createApiKey(tenant.id, name.trim()))
      setName('')
      setCopied(false)
      await load()
      onChanged({ ...tenant, sharedKey: shared, ownKeys: active.length + 1 })
    })
  }
  const revoke = (key: ApiKey) => {
    if (!window.confirm(`Revoke "${key.name}" (${key.prefix}…)? Anything using it stops working at once.`)) return
    void act(async () => {
      await revokeApiKey(tenant.id, key.id)
      await load()
      onChanged({ ...tenant, sharedKey: shared, ownKeys: active.length - 1 })
    })
  }
  const toggleShared = (on: boolean) => {
    const question = on
      ? `Let ${tenant.name} use the shared app key again? The usual viewer works for its users again.`
      : `Switch the shared app key off for ${tenant.name}? Its users can then only reach Sparrow RMS through an app that carries one of its own keys; the usual viewer stops working for them at once.`
    if (!window.confirm(question)) return
    void act(async () => {
      const updated = await updateTenant(tenant.id, { sharedKey: on })
      setShared(updated.sharedKey)
      onChanged(updated)
    })
  }
  const copy = () => made && navigator.clipboard?.writeText(made.secret).then(() => setCopied(true), () => {})

  return <Dialog blurb="By default every organisation uses the shared app key. Give one its own keys for its integrations or its own app, and switch the shared key off if it must use only those." icon="key" onClose={onClose} title={`API keys · ${tenant.name}`}>
    <label className="op-switch">
      <input checked={shared} disabled={busy || (shared && active.length === 0)} onChange={(event) => toggleShared(event.target.checked)} type="checkbox" />
      <span><strong>Accept the shared app key</strong><small>{shared
        ? (active.length ? 'On: the usual viewer and its own keys both work.' : 'On. To switch it off, make a key for this organisation first.')
        : 'Off: only this organisation\'s own keys work for its users.'}</small></span>
    </label>

    {made && <div className="invite-link" role="status">
      <span>The key <strong>{made.key.name}</strong>. It is shown only now: copy it into the app or integration that will use it, sent as the <code>X-API-Key</code> header. It works only with {tenant.name}'s users.</span>
      <input aria-label="New API key" onFocus={(event) => event.target.select()} readOnly value={made.secret} />
      <button className="button-secondary" onClick={() => void copy()} type="button"><Symbol>content_copy</Symbol>{copied ? 'Copied' : 'Copy key'}</button>
    </div>}

    <span className="field-label">Its own keys</span>
    {keys === null ? <p className="op-muted">Loading…</p> : keys.length ? <table className="op-mini-table"><thead><tr><th scope="col">Name</th><th scope="col">Key</th><th scope="col">Last used</th><th aria-label="Actions" scope="col" /></tr></thead><tbody>
      {keys.map((k) => <tr className={k.revokedAt ? 'op-revoked' : undefined} key={k.id}>
        <td>{k.name}<small className="op-muted op-block">Made {day(k.createdAt)}{k.createdBy && ` by ${k.createdBy}`}</small></td>
        <td><code>{k.prefix}…</code></td>
        <td>{k.revokedAt ? <span className="op-muted">Revoked {day(k.revokedAt)}</span> : k.lastUsedAt ? day(k.lastUsedAt) : <span className="op-muted">Never</span>}</td>
        <td className="op-num">{!k.revokedAt && <button className="button-secondary op-small-button" disabled={busy} onClick={() => revoke(k)} type="button">Revoke</button>}</td>
      </tr>)}
    </tbody></table> : <p className="op-muted">None yet: it uses the shared app key.</p>}

    <form className="op-form op-inline-form" onSubmit={make}>
      <div className="field-wrap"><Symbol>key</Symbol><input aria-label="New key name" maxLength={100} onChange={(event) => setName(event.target.value)} placeholder="What it's for, e.g. SAP integration" required value={name} /></div>
      <button className="button-primary" disabled={busy} type="submit"><Symbol>add</Symbol>Make key</button>
    </form>
    {error && <p className="auth-error" role="alert">{error}</p>}
    <div className="op-dialog-actions"><button className="button-secondary" onClick={onClose} type="button">Close</button></div>
  </Dialog>
}

function StatusPill({ tenant }: { tenant: Tenant }) {
  if (tenant.status === 'suspended') return <span className="status-pill op-status op-suspended"><i />Suspended</span>
  if (!tenant.open) return <span className="status-pill op-status op-ended"><i />Contract ended</span>
  return <span className="status-pill op-status op-active"><i />Active</span>
}

function ConsoleHeader({ operator, onSignOut }: { operator: Operator; onSignOut: () => void }) {
  return <header className="dashboard-header">
    <div className="header-product"><Brand /><span className="header-divider" />
      <nav aria-label="Operator console" className="op-tabs">
        <NavLink end to="/operator"><Symbol>domain</Symbol>Organisations</NavLink>
        <NavLink to="/operator/billing"><Symbol>payments</Symbol>Billing</NavLink>
      </nav>
    </div>
    <div className="op-header-right">
      <span className="op-who"><strong>{operator.name || operator.email}</strong><small>{operator.email}</small></span>
      <button className="button-secondary" onClick={onSignOut} type="button"><Symbol>logout</Symbol>Sign out</button>
    </div>
  </header>
}

// --- billing ------------------------------------------------------------------------------------

const FEATURE_LABELS: Record<Feature, string> = {
  pipeline: 'HAZOP pipeline', worksheet: 'Worksheet drafts', chat: 'Chat', '3d-view': '3D view', '3d-nodes': '3D nodes', survey: 'Survey', 'client-review': 'Client review', other: 'Other',
}
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 })
const money = (value: number) => (value > 0 && value < 0.005 ? '< $0.01' : dollars.format(value))
const count = new Intl.NumberFormat('en-US')
const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })
const thisMonth = () => new Date().toISOString().slice(0, 7)
const monthName = (month: string) => new Date(`${month}-01T00:00:00Z`).toLocaleDateString(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' })

function FeatureSplit({ byFeature }: { byFeature: TenantBilling['byFeature'] }) {
  const parts = FEATURES.filter((f) => byFeature[f]?.calls).map((f) => `${FEATURE_LABELS[f]} ${money(byFeature[f]!.cost)}`)
  return <small>{parts.join(' · ') || 'No AI use'}</small>
}

function HistoryDialog({ tenant, onClose }: { tenant: TenantBilling; onClose: () => void }) {
  const [history, setHistory] = useState<TenantHistory | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { getTenantBilling(tenant.id, 6).then(setHistory, (err) => setError(message(err))) }, [tenant.id])
  const months = history ? [...history.months].reverse() : []
  return <Dialog blurb="The last six months of AI cost, newest first, and the models it went to." icon="receipt_long" onClose={onClose} title={tenant.name}>
    {error && <p className="auth-error" role="alert">{error}</p>}
    {!history && !error && <p className="op-muted">Loading…</p>}
    {history && <>
      <table className="op-mini-table"><thead><tr><th scope="col">Month</th><th scope="col">Cost</th><th scope="col">Calls</th><th scope="col">Drawings run</th></tr></thead><tbody>
        {months.map((m) => <tr key={m.month} data-tip={FEATURES.some((f) => m.byFeature[f]) ? `Cost by feature||${FEATURES.filter((f) => m.byFeature[f]).map((f) => `${FEATURE_LABELS[f]}: ${money(m.byFeature[f]!)}`).join(' · ')}` : undefined}>
          <td>{monthName(m.month)}</td><td className="op-num">{money(m.cost)}{m.unpricedCalls > 0 && <small className="op-warn">+{m.unpricedCalls} unpriced</small>}</td>
          <td className="op-num">{count.format(m.calls)}</td><td className="op-num">{m.drawingsRun}</td>
        </tr>)}
      </tbody></table>
      <span className="field-label">By model</span>
      {history.byModel.length ? <table className="op-mini-table"><thead><tr><th scope="col">Model</th><th scope="col">Cost</th><th scope="col">Calls</th><th scope="col">Tokens in / out</th></tr></thead><tbody>
        {history.byModel.map((m) => <tr key={`${m.provider}:${m.model}`}>
          <td>{m.model}</td><td className="op-num">{m.cost === null ? <span className="op-warn">No price</span> : money(m.cost)}</td>
          <td className="op-num">{count.format(m.calls)}</td><td className="op-num">{compact.format(m.inputTokens)} / {compact.format(m.outputTokens)}</td>
        </tr>)}
      </tbody></table> : <p className="op-muted">No AI use in these months.</p>}
    </>}
    <div className="op-dialog-actions"><button className="button-primary" onClick={onClose} type="button">Close</button></div>
  </Dialog>
}

function Billing({ operator, onSignOut }: { operator: Operator; onSignOut: () => void }) {
  const [month, setMonth] = useState(thisMonth)
  // The last answer, with the month it is for: a month still loading shows nothing stale.
  const [loaded, setLoaded] = useState<{ month: string; report?: BillingReport; error?: string } | null>(null)
  const [history, setHistory] = useState<TenantBilling | null>(null)
  const [csvError, setCsvError] = useState('')
  useEffect(() => {
    let cancelled = false
    getBilling(month).then((report) => !cancelled && setLoaded({ month, report }), (err) => !cancelled && setLoaded({ month, error: message(err) }))
    return () => { cancelled = true }
  }, [month])
  const report = loaded?.month === month ? loaded.report ?? null : null
  const error = (loaded?.month === month ? loaded.error : '') || csvError
  const setError = setCsvError

  const tenants = report?.tenants ?? []
  const stats = [
    { label: `Cost, ${monthName(month)}`, value: money(report?.total.cost ?? 0), icon: 'payments', tone: 'indigo' },
    { label: 'Model calls', value: count.format(report?.total.calls ?? 0), icon: 'bolt', tone: 'violet' },
    { label: 'Drawings run', value: count.format(tenants.reduce((sum, t) => sum + t.drawingsRun, 0)), icon: 'schema', tone: 'teal' },
    { label: 'Organisations using AI', value: `${tenants.filter((t) => t.calls).length} of ${tenants.length}`, icon: 'domain', tone: 'amber' },
  ]
  return <div className="dashboard-shell">
    <ConsoleHeader onSignOut={onSignOut} operator={operator} />
    <main className="team-content">
      <header className="team-hero">
        <div aria-hidden="true" className="team-hero-glow" />
        <div className="team-title">
          <p className="eyebrow">Operator console</p>
          <h1>Billing</h1>
          <p>What each organisation's AI use cost Sparrow, from every model call, at the models' list prices in US dollars. Not an invoice: it's the basis for one.</p>
        </div>
        <div className="op-billing-tools">
          <label className="field-wrap op-month"><Symbol>calendar_month</Symbol><input aria-label="Month" max={thisMonth()} onChange={(event) => event.target.value && setMonth(event.target.value)} type="month" value={month} /></label>
          <button className="button-secondary" disabled={!report} onClick={() => downloadBillingCsv(month).catch((err) => setError(message(err)))} type="button"><Symbol>download</Symbol>CSV</button>
        </div>
      </header>

      <section aria-label="Summary" className="stat-grid">
        {stats.map((stat) => <article className={`stat-card stat-${stat.tone}`} key={stat.label}>
          <span className="stat-icon"><Symbol>{stat.icon}</Symbol></span>
          <span className="stat-copy"><small>{stat.label}</small><strong>{stat.value}</strong></span>
        </article>)}
      </section>

      {report && report.total.unpricedCalls > 0 && <p className="op-warning" role="status"><Symbol>warning</Symbol>
        {count.format(report.total.unpricedCalls)} call(s) went to a model with no price ({report.unpricedModels.join(', ')}), so the costs above leave them out. Add its price to the agent's MODEL_PRICES_FILE.</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}

      <section className="roster-card">
        {!report && !error ? <div className="roster-no-match"><span>Loading…</span></div>
          : tenants.length ? <div className="roster-table-wrap"><table className="roster-table"><thead><tr><th scope="col">Organisation</th><th scope="col">Cost</th><th scope="col">Calls</th><th scope="col">Drawings run</th><th scope="col">Tokens in / out</th><th aria-label="History" scope="col" /></tr></thead><tbody>
            {tenants.map((t) => <tr key={t.id}>
              <td><span className="op-org"><strong>{t.name}</strong><FeatureSplit byFeature={t.byFeature} /></span></td>
              <td className="op-num"><strong>{money(t.cost)}</strong>{t.unpricedCalls > 0 && <small className="op-warn">+{t.unpricedCalls} unpriced</small>}</td>
              <td className="op-num">{count.format(t.calls)}</td>
              <td className="op-num">{t.drawingsRun}</td>
              <td className="op-num">{compact.format(t.tokens.input + t.tokens.cacheRead + t.tokens.cacheWrite)} / {compact.format(t.tokens.output)}</td>
              <td className="action-cell"><button aria-label={`Six-month history for ${t.name}`} className="icon-button" onClick={() => setHistory(t)} data-tip={tip('operator.history')} type="button"><Symbol>history</Symbol></button></td>
            </tr>)}
          </tbody></table></div>
          : <div className="roster-no-match"><Symbol>domain_add</Symbol><strong>No organisations yet</strong></div>}
        <footer className="roster-footer"><span>{monthName(month)} (UTC)</span><span><Symbol>info</Symbol>Model list prices; Claude's built in, others from MODEL_PRICES_FILE.</span></footer>
      </section>
    </main>
    {history && <HistoryDialog onClose={() => setHistory(null)} tenant={history} />}
  </div>
}

type Open = { kind: 'create' } | { kind: 'admin' | 'edit' | 'keys'; tenant: Tenant } | null

function Console({ operator, onSignOut }: { operator: Operator; onSignOut: () => void }) {
  const [tenants, setTenants] = useState<Tenant[] | null>(null)
  const [query, setQuery] = useState('')
  const [found, setFound] = useState<{ q: string; list: Tenant[] } | null>(null) // the agent's answer for a search (empty if it failed)
  const [refresh, setRefresh] = useState(0) // bumped when data changed, so the current search is asked again
  const [dialog, setDialog] = useState<Open>(null)
  const [menu, setMenu] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = () => listTenants().then(setTenants, (err) => setError(message(err)))
  const reload = () => { setRefresh((n) => n + 1); return load() }
  useEffect(() => { void load() }, [])
  const q = query.trim()
  useEffect(() => {
    if (!q) return
    let stale = false
    const timer = setTimeout(() => listTenants(q).then((list) => { if (!stale) setFound({ q, list }) }, (err) => {
      if (stale) return
      setError(message(err))
      setFound({ q, list: [] }) // answered, with nothing: ends Loading…, and the error shows
    }), 250)
    return () => { stale = true; clearTimeout(timer) }
  }, [q, refresh])

  const replace = (tenant: Tenant) => {
    setTenants((current) => (current ?? []).some((t) => t.id === tenant.id)
      ? (current ?? []).map((t) => (t.id === tenant.id ? tenant : t))
      : [...(current ?? []), tenant].sort((a, b) => a.name.localeCompare(b.name)))
    setRefresh((n) => n + 1)
  }

  const setStatus = (tenant: Tenant, status: 'active' | 'suspended') => {
    setMenu(null)
    const question = status === 'suspended'
      ? `Suspend ${tenant.name}? Its ${tenant.users} users are signed out at once and can't sign in. Nothing is deleted.`
      : `Reactivate ${tenant.name}? Its users can sign in again${tenant.open || !tenant.contractEnd ? '' : ' once the contract end date is moved'}.`
    if (!window.confirm(question)) return
    updateTenant(tenant.id, { status }).then((updated) => {
      replace(updated)
      setNotice(`${updated.name} is ${status === 'suspended' ? 'suspended' : 'active again'}.`)
    }, (err) => setError(message(err)))
  }

  const all = tenants ?? []
  const searching = q !== '' && found?.q !== q // a search the agent hasn't answered yet
  const shown = q ? (found?.list ?? []) : all
  const stats = [
    { label: 'Organisations', value: all.length, icon: 'domain', tone: 'indigo' },
    { label: 'Active', value: all.filter((t) => t.open).length, icon: 'check_circle', tone: 'teal' },
    { label: 'Suspended or ended', value: all.filter((t) => !t.open).length, icon: 'block', tone: 'amber' },
    { label: 'Users', value: all.reduce((sum, t) => sum + t.users, 0), icon: 'groups', tone: 'violet' },
  ]

  return <div className="dashboard-shell">
    <ConsoleHeader onSignOut={onSignOut} operator={operator} />
    <main className="team-content">
      <header className="team-hero">
        <div aria-hidden="true" className="team-hero-glow" />
        <div className="team-title">
          <p className="eyebrow">Operator console</p>
          <h1>Organisations</h1>
          <p>Each client organisation, its users and seats. Admins manage their own team once they've joined.</p>
        </div>
        <button className="button-primary add-member-button" onClick={() => setDialog({ kind: 'create' })} type="button"><Symbol>add</Symbol>New organisation</button>
      </header>

      <section aria-label="Summary" className="stat-grid">
        {stats.map((stat) => <article className={`stat-card stat-${stat.tone}`} key={stat.label}>
          <span className="stat-icon"><Symbol>{stat.icon}</Symbol></span>
          <span className="stat-copy"><small>{stat.label}</small><strong>{stat.value}</strong></span>
        </article>)}
      </section>

      {notice && <div className="notice-bar" role="status"><Symbol>check_circle</Symbol>{notice}<button aria-label="Dismiss notice" onClick={() => setNotice('')} type="button"><Symbol>close</Symbol></button></div>}
      {error && <p className="auth-error" role="alert">{error}</p>}

      <section className="roster-card">
        <div className="roster-tools">
          <label className="roster-search"><Symbol>search</Symbol><input aria-label="Search organisations" onChange={(event) => setQuery(event.target.value)} placeholder="Search by name or region" value={query} /></label>
        </div>
        {tenants === null || searching ? <div className="roster-no-match"><span>Loading…</span></div>
          : shown.length ? <div className="roster-table-wrap"><table className="roster-table"><thead><tr><th scope="col">Organisation</th><th scope="col">Status</th><th scope="col">Users / seats</th><th scope="col">HAZOP runs</th><th scope="col">Admins</th><th scope="col">Contract end</th><th aria-label="Actions" scope="col" /></tr></thead><tbody>
            {shown.map((t) => <tr key={t.id}>
              <td><span className="op-org"><strong>{t.name}</strong><small>{[t.region?.toUpperCase(), `Created ${day(t.createdAt)}`, t.createdBy && `by ${t.createdBy}`].filter(Boolean).join(' · ')}</small>
                {(!t.sharedKey || t.ownKeys > 0) && <small className="op-key-note"><Symbol>key</Symbol>{t.sharedKey ? `${t.ownKeys} key${t.ownKeys === 1 ? '' : 's'} of its own` : 'Own keys only'}</small>}</span></td>
              <td><StatusPill tenant={t} /></td>
              <td className="op-num">{t.users} / {t.seats ?? '∞'}{t.pendingInvitations > 0 && <small>{t.pendingInvitations} invited</small>}</td>
              <td className="op-num">{t.runsUsed} / {t.runLimit ?? '∞'}{t.runLimit !== null && t.runsUsed >= t.runLimit && <small className="op-warn">None left</small>}</td>
              <td className="op-num">{t.admins ?? 'In Grasim'}{t.admins === 0 && <small className="op-warn">{t.pendingInvitations ? 'Waiting to join' : 'None: send a link'}</small>}</td>
              <td>{t.contractEnd ? day(t.contractEnd) : <span className="op-muted">None</span>}</td>
              <td className="action-cell"><div className="action-menu-wrap">
                <button aria-expanded={menu === t.id} aria-label={`Actions for ${t.name}`} className="icon-button row-menu-button" onClick={() => setMenu(menu === t.id ? null : t.id)} type="button"><Symbol>more_horiz</Symbol></button>
                {menu === t.id && <div className="row-action-menu op-menu">
                  <button onClick={() => { setMenu(null); setDialog({ kind: 'admin', tenant: t }) }} type="button"><span><Symbol>shield_person</Symbol>Admin invite link</span></button>
                  <button onClick={() => { setMenu(null); setDialog({ kind: 'edit', tenant: t }) }} type="button"><span><Symbol>tune</Symbol>Seats, runs and contract</span></button>
                  <button onClick={() => { setMenu(null); setDialog({ kind: 'keys', tenant: t }) }} type="button"><span><Symbol>key</Symbol>API keys</span></button>
                  <hr />
                  {t.status === 'active'
                    ? <button className="remove-action" onClick={() => setStatus(t, 'suspended')} type="button"><span><Symbol>block</Symbol>Suspend</span></button>
                    : <button onClick={() => setStatus(t, 'active')} type="button"><span><Symbol>play_circle</Symbol>Reactivate</span></button>}
                </div>}
              </div></td>
            </tr>)}
          </tbody></table></div>
          : <div className="roster-no-match"><Symbol>{all.length ? 'search_off' : 'domain_add'}</Symbol><strong>{all.length ? 'No organisation matches that search' : 'No organisations yet'}</strong><span>{all.length ? 'Try another name.' : 'Create the first one with New organisation.'}</span></div>}
        <footer className="roster-footer"><span>Showing {shown.length} of {all.length}</span><span><Symbol>lock</Symbol>Operators see accounts only, never drawings or worksheets.</span></footer>
      </section>
    </main>
    {dialog?.kind === 'create' && <CreateDialog onClose={() => setDialog(null)} onCreated={(tenant) => { replace(tenant); setNotice(`${tenant.name} created.`) }} />}
    {dialog?.kind === 'admin' && <AdminDialog onClose={() => setDialog(null)} onInvited={() => void reload()} tenant={dialog.tenant} />}
    {dialog?.kind === 'keys' && <KeysDialog onChanged={replace} onClose={() => setDialog(null)} tenant={dialog.tenant} />}
    {dialog?.kind === 'edit' && <EditDialog onClose={() => setDialog(null)} onSaved={(tenant) => { replace(tenant); setNotice(`${tenant.name} updated.`) }} tenant={dialog.tenant} />}
  </div>
}

export default function OperatorConsole() {
  const [operator, setOperator] = useState<Operator | null>(storedOperator)
  const navigate = useNavigate()
  useEffect(() => {
    // Confirms the stored session is still good; a 401 sends the operator to sign-in (operatorApi.ts).
    if (storedOperator()) operatorMe().then(setOperator, () => {})
  }, [])
  const signIn = (signedIn: Operator) => {
    setOperator(signedIn)
    navigate('/operator', { replace: true })
  }
  const signOut = () => {
    operatorLogout()
    setOperator(null)
    navigate('/operator/login', { replace: true })
  }
  return <Routes>
    <Route path="login" element={operator ? <Navigate replace to="/operator" /> : <OperatorLogin onSignIn={signIn} />} />
    <Route index element={operator ? <Console onSignOut={signOut} operator={operator} /> : <Navigate replace to="/operator/login" />} />
    <Route path="billing" element={operator ? <Billing onSignOut={signOut} operator={operator} /> : <Navigate replace to="/operator/login" />} />
    <Route path="*" element={<Navigate replace to="/operator" />} />
  </Routes>
}
