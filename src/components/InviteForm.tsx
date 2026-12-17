import { useEffect, useState, type FormEvent } from 'react'
import { createInvitation, inviteLink, listInvitations, revokeInvitation, type Invitation } from '../lib/authApi'
import Symbol from './Symbol'

const ROLES = [
  { id: 'member', label: 'Member', icon: 'edit_note', blurb: 'Edits worksheets. Reads everything else.' },
  { id: 'viewer', label: 'Viewer', icon: 'visibility', blurb: 'Reads drawings and worksheets. Exports CSV.' },
] as const

const message = (err: unknown) => (err instanceof Error ? err.message : String(err))

// Admin only (the agent checks too): makes a single-use invite link to copy, and lists the ones still open.
export default function InviteForm() {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<'member' | 'viewer'>('member')
  const [link, setLink] = useState('')
  // Only the creating response carries the token (the agent stores just its hash), so links can be copied again only until the dialog closes.
  const [links, setLinks] = useState<Record<string, string>>({})
  const copy = (url: string) => navigator.clipboard?.writeText(url).catch(() => {})
  const [pending, setPending] = useState<Invitation[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const reload = () => listInvitations().then(setPending, (err) => setError(message(err)))
  useEffect(() => { void reload() }, [])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const created = await createInvitation(email.trim(), role)
      const url = inviteLink(created.token)
      setLink(url)
      setLinks((prev) => ({ ...prev, [created.id]: url }))
      setEmail('')
      // The link is also shown below, for when the browser refuses clipboard access.
      await copy(url)
      await reload()
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }

  return <form className="invite-form" onSubmit={submit}>
    <label htmlFor="invite-email">Email</label>
    <div className="field-wrap"><Symbol>alternate_email</Symbol><input id="invite-email" onChange={(event) => setEmail(event.target.value)} placeholder="jane@company.com" required type="email" value={email} /></div>
    <span className="field-label" id="invite-role-label">Role</span>
    <div aria-labelledby="invite-role-label" className="role-picker role-picker-two" role="radiogroup">
      {ROLES.map((option) => <button aria-checked={role === option.id} className={`role-option role-${option.id}${role === option.id ? ' selected' : ''}`} key={option.id} onClick={() => setRole(option.id)} role="radio" type="button">
        <Symbol>{option.icon}</Symbol><strong>{option.label}</strong><small>{option.blurb}</small>
      </button>)}
    </div>
    {error && <p className="auth-error" role="alert">{error}</p>}
    <button className="button-primary invite-submit" disabled={busy} type="submit"><Symbol>link</Symbol>{busy ? 'Creating the invite…' : 'Create invite'}</button>
    {link && <div className="invite-link" role="status">
      <span>Link copied. It works once and expires in 7 days. Send it to the invitee.</span>
      <input aria-label="Invite link" onFocus={(event) => event.target.select()} readOnly value={link} />
      <button className="button-secondary" onClick={() => void copy(link)} type="button"><Symbol>content_copy</Symbol>Copy link</button>
    </div>}
    {pending.length > 0 && <div className="invite-pending">
      <span className="field-label">Pending invites</span>
      <ul>{pending.map((invite) => <li key={invite.id}>
        <span><strong>{invite.email}</strong><small>{invite.role} · expires {new Date(invite.expiresAt).toLocaleDateString()}</small></span>
        {links[invite.id] && <button aria-label={`Copy link for ${invite.email}`} className="button-secondary" onClick={() => void copy(links[invite.id])} type="button">Copy link</button>}
        <button className="button-secondary" onClick={() => revokeInvitation(invite.id).then(reload, (err) => setError(message(err)))} type="button">Revoke</button>
      </li>)}</ul>
    </div>}
  </form>
}
