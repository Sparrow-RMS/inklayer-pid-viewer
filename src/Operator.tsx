// The operator console, at /operator: Sparrow's sales and ops people create client organisations,
// send the first admin an invite link, set seats and contract end, and suspend or reactivate.
// Separate from the client application: its own sign-in, its own session (lib/operatorApi.ts).
// Operators themselves are made with `hazop-agent create-operator`.

import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import Symbol from './components/Symbol'
import { inviteLink } from './lib/authApi'
import {
  createTenant, inviteAdmin, listTenants, operatorLogin, operatorLogout, operatorMe, storedOperator, updateTenant,
  type AdminInvitation, type Operator, type Tenant,
} from './lib/operatorApi'
import './Portal.css'
import './Operator.css'

const message = (err: unknown) => (err instanceof Error ? err.message : String(err))
const day = (iso: string) => new Date(iso).toLocaleDateString()

function Brand() {
  return <div className="brand brand-compact">
    <span className="brand-mark"><Symbol>account_tree</Symbol></span>
    <span className="brand-copy"><strong>Inklayer</strong><small>OPERATOR CONSOLE</small></span>
  </div>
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
  return <div className="dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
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
  const [form, setForm] = useState({ name: '', adminEmail: '', seats: '', region: '', contractEnd: '' })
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
        region: form.region.trim() || null, contractEnd: form.contractEnd || null,
      })
      onCreated(created.tenant)
      setInvitation(created.invitation)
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
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onSaved(await updateTenant(tenant.id, { seats: seats ? Number(seats) : null, contractEnd: contractEnd || null }))
      onClose()
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }
  return <Dialog blurb={`Lowering seats below ${tenant.users + tenant.pendingInvitations} in use keeps everyone, but blocks new invitations. After the contract end, nobody in ${tenant.name} can sign in.`} icon="tune" onClose={onClose} title={`Seats and contract · ${tenant.name}`}>
    <form className="op-form" onSubmit={submit}>
      <div className="op-field-row">
        <span><label htmlFor="op-edit-seats">Seats</label><div className="field-wrap"><input id="op-edit-seats" min={1} onChange={(event) => setSeats(event.target.value)} placeholder="No limit" type="number" value={seats} /></div></span>
        <span><label htmlFor="op-edit-end">Contract end</label><div className="field-wrap"><input id="op-edit-end" onChange={(event) => setContractEnd(event.target.value)} type="date" value={contractEnd} /></div></span>
      </div>
      <small className="field-hint">Leave a field empty for no limit or no end date.</small>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <div className="op-dialog-actions">
        <button className="button-secondary" onClick={onClose} type="button">Cancel</button>
        <button className="button-primary" disabled={busy} type="submit">Save</button>
      </div>
    </form>
  </Dialog>
}

function StatusPill({ tenant }: { tenant: Tenant }) {
  if (tenant.status === 'suspended') return <span className="status-pill op-status op-suspended"><i />Suspended</span>
  if (!tenant.open) return <span className="status-pill op-status op-ended"><i />Contract ended</span>
  return <span className="status-pill op-status op-active"><i />Active</span>
}

type Open = { kind: 'create' } | { kind: 'admin' | 'edit'; tenant: Tenant } | null

function Console({ operator, onSignOut }: { operator: Operator; onSignOut: () => void }) {
  const [tenants, setTenants] = useState<Tenant[] | null>(null)
  const [query, setQuery] = useState('')
  const [dialog, setDialog] = useState<Open>(null)
  const [menu, setMenu] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const reload = () => listTenants().then(setTenants, (err) => setError(message(err)))
  useEffect(() => { void reload() }, [])

  const replace = (tenant: Tenant) => setTenants((current) => (current ?? []).some((t) => t.id === tenant.id)
    ? (current ?? []).map((t) => (t.id === tenant.id ? tenant : t))
    : [...(current ?? []), tenant].sort((a, b) => a.name.localeCompare(b.name)))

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
  const shown = all.filter((t) => `${t.name} ${t.region ?? ''}`.toLowerCase().includes(query.toLowerCase()))
  const stats = [
    { label: 'Organisations', value: all.length, icon: 'domain', tone: 'indigo' },
    { label: 'Active', value: all.filter((t) => t.open).length, icon: 'check_circle', tone: 'teal' },
    { label: 'Suspended or ended', value: all.filter((t) => !t.open).length, icon: 'block', tone: 'amber' },
    { label: 'Users', value: all.reduce((sum, t) => sum + t.users, 0), icon: 'groups', tone: 'violet' },
  ]

  return <div className="dashboard-shell">
    <header className="dashboard-header">
      <div className="header-product"><Brand /><span className="header-divider" /><nav aria-label="Breadcrumb" className="breadcrumb"><span>Operator console</span><Symbol>chevron_right</Symbol><strong>Organisations</strong></nav></div>
      <div className="op-header-right">
        <span className="op-who"><strong>{operator.name || operator.email}</strong><small>{operator.email}</small></span>
        <button className="button-secondary" onClick={onSignOut} type="button"><Symbol>logout</Symbol>Sign out</button>
      </div>
    </header>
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
        {tenants === null ? <div className="roster-no-match"><span>Loading…</span></div>
          : shown.length ? <div className="roster-table-wrap"><table className="roster-table"><thead><tr><th scope="col">Organisation</th><th scope="col">Status</th><th scope="col">Users / seats</th><th scope="col">Admins</th><th scope="col">Contract end</th><th aria-label="Actions" scope="col" /></tr></thead><tbody>
            {shown.map((t) => <tr key={t.id}>
              <td><span className="op-org"><strong>{t.name}</strong><small>{[t.region?.toUpperCase(), `Created ${day(t.createdAt)}`, t.createdBy && `by ${t.createdBy}`].filter(Boolean).join(' · ')}</small></span></td>
              <td><StatusPill tenant={t} /></td>
              <td className="op-num">{t.users} / {t.seats ?? '∞'}{t.pendingInvitations > 0 && <small>{t.pendingInvitations} invited</small>}</td>
              <td className="op-num">{t.admins}{t.admins === 0 && <small className="op-warn">{t.pendingInvitations ? 'Waiting to join' : 'None: send a link'}</small>}</td>
              <td>{t.contractEnd ? day(t.contractEnd) : <span className="op-muted">None</span>}</td>
              <td className="action-cell"><div className="action-menu-wrap">
                <button aria-expanded={menu === t.id} aria-label={`Actions for ${t.name}`} className="icon-button row-menu-button" onClick={() => setMenu(menu === t.id ? null : t.id)} type="button"><Symbol>more_horiz</Symbol></button>
                {menu === t.id && <div className="row-action-menu op-menu">
                  <button onClick={() => { setMenu(null); setDialog({ kind: 'admin', tenant: t }) }} type="button"><span><Symbol>shield_person</Symbol>Admin invite link</span></button>
                  <button onClick={() => { setMenu(null); setDialog({ kind: 'edit', tenant: t }) }} type="button"><span><Symbol>tune</Symbol>Seats and contract</span></button>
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
    <Route path="*" element={<Navigate replace to="/operator" />} />
  </Routes>
}
