import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react'
import { Navigate, Outlet, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import PidViewer from './App'
import OperatorConsole from './Operator'
import InviteForm from './components/InviteForm'
import Popover from './components/Popover'
import Symbol from './components/Symbol'
import SparrowLockup, { AboutDialog } from './components/SparrowLockup'
import Spinner from './design/Spinner'
import { HelpModePill, HelpModeToggle, setHelpMode } from './design/Tooltip'
import { tip } from './design/tooltipCopy'
import { checkInvitation, listUsers, login, logout, refreshUser, removeUser, setUserRole, signup, storedSession, type AuthUser, type Role } from './lib/authApi'
import { FORBIDDEN_EVENT } from './lib/agentClient'
import { RoleContext, useRole } from './lib/role'
import { backdropClose } from './lib/backdropClose'
import { recall, remember } from './lib/drawingFocus'
import { SHELL_V6 } from './lib/features'
import TourLayer, { TourOffer } from './tour/TourLayer'
import { tourPath } from './tour/tourCopy'
import { hasAppDialog, TourContext, type TourViewer } from './tour/tourContext'
import './Portal.css'

const TOUR_SEEN_KEY = 'sparrow.help-tour.seen.'
const TOUR_GEM_KEY = 'sparrow.help-tour.gem.'

type Section = 'Team' | 'Application'
type TeamUser = AuthUser & { createdAt: string }

const message = (err: unknown) => (err instanceof Error ? err.message : String(err))
const roleLabel = (role: Role) => role[0].toUpperCase() + role.slice(1)

function initialsForName(name: string) {
  return name.split(/\s+/).filter(Boolean).map((part) => part[0]).join('').slice(0, 2).toUpperCase()
}

function Brand() {
  return <SparrowLockup module="P&ID Viewer" />
}

/** The showcase panel on the left, with a page's own form on the right. */
function AuthShell({ children }: { children: ReactNode }) {
  return <main className="login-screen">
    <section className="login-showcase">
      <div aria-hidden="true" className="showcase-glow" />
      <div aria-hidden="true" className="showcase-grid" />
      <header className="showcase-header">
        <img alt="Sparrow" className="sparrow-logo" src="/sparrow-logo.png" />
        <span className="showcase-pill"><i />New · Your P&amp;ID as a 3D shop floor</span>
      </header>

      <div className="login-showcase-copy">
        <p className="showcase-kicker">Process safety · HAZOP</p>
        <h2>HAZOP studies,<br /><span>drafted in hours.</span></h2>
        <p>Drop in a P&amp;ID. Sparrow divides it into nodes, drafts every worksheet, turns the drawing into a 3D model of your shop floor and keeps your team reviewing in one place.</p>
      </div>

      <figure aria-hidden="true" className="showcase-preview">
        <div className="preview-bar"><span /><span /><span /><em>P&amp;ID-104 · Crude Feed Section</em></div>
        <svg className="preview-drawing" viewBox="0 0 420 200">
          <g className="drawing-base">
            <rect height="70" rx="10" width="44" x="34" y="64" />
            <circle cx="186" cy="150" r="16" />
            <rect height="56" rx="22" width="44" x="330" y="40" />
            <path d="M178 48 l16 10 l-16 10 z M210 48 l-16 10 l16 10 z" />
          </g>
          <path className="node-run node-a" d="M78 80 H150 V58 H250 V68 H330" />
          <path className="node-run node-b" d="M78 118 H130 V150 H170" />
          <path className="node-run node-c" d="M202 150 H300 V96 H352" />
          <g className="node-tag" transform="translate(236 26)"><rect height="20" rx="6" width="58" /><text x="29" y="14">NODE 01</text></g>
          <g className="node-tag tag-c" transform="translate(222 122)"><rect height="20" rx="6" width="58" /><text x="29" y="14">NODE 03</text></g>
        </svg>
        <div className="preview-chip">
          <span className="chip-icon"><Symbol>auto_awesome</Symbol></span>
          <span><strong>Node 03 · No flow</strong><small>4 causes · 3 safeguards drafted</small></span>
        </div>
      </figure>

      <ul className="showcase-points">
        <li><Symbol>account_tree</Symbol><span><strong>Auto nodes</strong>Whole pipe runs, painted on the drawing</span></li>
        <li><Symbol>table_chart</Symbol><span><strong>Draft worksheets</strong>Deviations, causes and safeguards</span></li>
        <li><Symbol>forum</Symbol><span><strong>Review together</strong>Edit by hand or through chat</span></li>
        <li className="showcase-point-new"><Symbol>view_in_ar</Symbol><span><strong>3D shop floor <em>New</em></strong>Walk the plant in 3D, every node in colour</span></li>
      </ul>
    </section>

    <section className="login-form-side">
      <div className="login-form-wrap">{children}</div>
    </section>
  </main>
}

function PasswordField({ id, name = 'password', placeholder = 'Enter your password', minLength, value, onChange }: { id: string; name?: string; placeholder?: string; minLength?: number; value: string; onChange: (value: string) => void }) {
  const [showPassword, setShowPassword] = useState(false)
  return <div className="login-input-wrap"><Symbol>lock</Symbol><input autoComplete={name === 'password' ? 'current-password' : 'new-password'} id={id} minLength={minLength} name={name} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} required type={showPassword ? 'text' : 'password'} value={value} /><button aria-label={showPassword ? 'Hide password' : 'Show password'} className="password-toggle" type="button" onClick={() => setShowPassword((value) => !value)}><Symbol>{showPassword ? 'visibility_off' : 'visibility'}</Symbol></button></div>
}

function LoginScreen({ onSignIn }: { onSignIn: (user: AuthUser) => void }) {
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const notice = (location.state as { notice?: string } | null)?.notice

  const signIn = async (event?: FormEvent) => {
    event?.preventDefault()
    setBusy(true)
    setError('')
    try {
      const user = await login(email.trim(), password)
      return user
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }
  const submit = async (event: FormEvent) => {
    const user = await signIn(event)
    if (user) onSignIn(user)
  }
  return <AuthShell>
    <header className="login-heading">
      <h1>Sign in</h1>
      <p>Welcome back. Enter your account details to continue.</p>
    </header>
    {notice && <p className="auth-notice" role="status">{notice}</p>}
    <form className="sign-in-form" onSubmit={submit}>
      <label htmlFor="email">Email</label>
      <div className="login-input-wrap"><Symbol>person</Symbol><input autoComplete="email" id="email" name="email" onChange={(event) => setEmail(event.target.value)} placeholder="name@company.com" required type="text" value={email} /></div>
      <label htmlFor="password">Password</label>
      <PasswordField id="password" onChange={setPassword} value={password} />
      {error && <p className="auth-error" role="alert">{error}</p>}
      <button className="sign-in-button" disabled={busy} type="submit">{busy ? 'Signing in…' : <>Sign in <Symbol>arrow_forward</Symbol></>}</button>
    </form>
  </AuthShell>
}

// Opened from an invite link: the email and role come from the invite, the person picks a name and password.
function SignupScreen() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const navigate = useNavigate()
  const [invite, setInvite] = useState<{ email: string; role: Role; organisation: string } | 'invalid' | null>(null)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    checkInvitation(token).then((found) => !cancelled && setInvite(found), () => !cancelled && setInvite('invalid'))
    return () => { cancelled = true }
  }, [token])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await signup(token, name.trim(), password)
      navigate('/login', { replace: true, state: { notice: 'Account created. Sign in with your new password.' } })
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }

  return <AuthShell>
    <header className="login-heading">
      <h1>Create your account</h1>
      <p>{invite === 'invalid' ? 'This invite link is not valid.' : 'You were invited to this workspace.'}</p>
    </header>
    {invite === null && <Spinner label="Checking your invite…" size="md" />}
    {invite === 'invalid' && <p className="auth-error" role="alert">This invite link is invalid, expired or already used. Ask your admin for a new invite.</p>}
    {invite && invite !== 'invalid' && <form className="sign-in-form" onSubmit={submit}>
      <label htmlFor="signup-email">Email</label>
      <div className="login-input-wrap read-only"><Symbol>alternate_email</Symbol><input id="signup-email" readOnly value={invite.email} /></div>
      <p className="signup-email">Joining <strong>{invite.organisation}</strong> as <span className={`role-badge role-${invite.role}`}>{roleLabel(invite.role)}</span></p>
      <label htmlFor="signup-name">Name</label>
      <div className="login-input-wrap"><Symbol>person</Symbol><input autoComplete="name" id="signup-name" onChange={(event) => setName(event.target.value)} placeholder="Your name" required value={name} /></div>
      <label htmlFor="signup-password">Password</label>
      <PasswordField id="signup-password" minLength={10} name="new-password" onChange={setPassword} placeholder="At least 10 characters" value={password} />
      <small className="field-hint">Use at least 10 characters. No other rules.</small>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <button className="sign-in-button" disabled={busy} type="submit">{busy ? 'Creating your account…' : <>Create account <Symbol>arrow_forward</Symbol></>}</button>
    </form>}
  </AuthShell>
}

const ROLES: Role[] = ['admin', 'member', 'viewer']
const ROLE_DETAILS: Record<Role, { icon: string; blurb: string }> = {
  admin: { icon: 'shield_person', blurb: 'Runs the pipeline and the chatbot, manages the team, bots and study package.' },
  member: { icon: 'edit_note', blurb: 'Edits worksheets. Reads everything else.' },
  viewer: { icon: 'visibility', blurb: 'Opens drawings and reads worksheets, exports CSV.' },
}
const AVATAR_TONES = 6

function avatarTone(name: string) {
  let hash = 0
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return `tone-${hash % AVATAR_TONES}`
}

function Avatar({ name, className = '' }: { name: string; className?: string }) {
  return <span className={`avatar ${avatarTone(name)} ${className}`}>{initialsForName(name)}</span>
}

function InviteDialog({ onClose }: { onClose: () => void }) {
  return <div className="dialog-backdrop" {...backdropClose(onClose)}>
    <section aria-labelledby="add-member-title" aria-modal="true" className="member-dialog" role="dialog">
      <header className="dialog-header">
        <span className="dialog-icon"><Symbol>person_add</Symbol></span>
        <div><h2 id="add-member-title">Invite a teammate</h2><p>Make a single-use link. They choose a name and password.</p></div>
        <button aria-label="Close dialog" className="icon-button" onClick={onClose} type="button"><Symbol>close</Symbol></button>
      </header>
      <div className="dialog-form"><InviteForm /></div>
    </section>
  </div>
}

function Dashboard({ user, onSignOut }: { user: AuthUser; onSignOut: () => void }) {
  const { isAdmin } = useRole()
  const location = useLocation()
  const navigate = useNavigate()
  const section: Section = location.pathname === '/viewer' ? 'Application' : 'Team'
  const [applicationOpened, setApplicationOpened] = useState(() => location.pathname === '/viewer')
  const [members, setMembers] = useState<TeamUser[]>([])
  const [membersLoaded, setMembersLoaded] = useState(false)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [openMenu, setOpenMenu] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [roleFilter, setRoleFilter] = useState<Role | 'All'>('All')
  const [profileOpen, setProfileOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [fileName, setFileName] = useState('') // set by the viewer through onFileName
  const filteredMembers = members.filter((member) => `${member.name} ${member.email}`.toLowerCase().includes(query.toLowerCase()) && (roleFilter === 'All' || member.role === roleFilter))
  const countFor = (role: Role) => members.filter((member) => member.role === role).length

  // Only admins may list users; everyone else sees the role guide instead of a roster.
  useEffect(() => {
    if (isAdmin) listUsers().then(setMembers, (err) => setError(message(err))).finally(() => setMembersLoaded(true))
  }, [isAdmin])

  const changeRole = (member: TeamUser, role: 'member' | 'viewer') => {
    setOpenMenu(null)
    setUserRole(member.id, role).then((updated) => setMembers((current) => current.map((item) => item.id === updated.id ? { ...item, role: updated.role } : item)), (err) => setError(message(err)))
  }
  const remove = (member: TeamUser) => {
    setOpenMenu(null)
    if (!window.confirm(`Remove ${member.name} from the workspace?`)) return
    removeUser(member.id).then(() => setMembers((current) => current.filter((item) => item.id !== member.id)), (err) => setError(message(err)))
  }
  const handleSectionChange = (nextSection: Section) => {
    navigate(nextSection === 'Team' ? '/team' : '/viewer')
    if (nextSection === 'Application') setApplicationOpened(true)
  }

  const stats = [
    { label: 'Total members', value: members.length, icon: 'groups', tone: 'indigo' },
    { label: 'Admins', value: countFor('admin'), icon: 'shield_person', tone: 'violet' },
    { label: 'Members', value: countFor('member'), icon: 'edit_note', tone: 'teal' },
    { label: 'Viewers', value: countFor('viewer'), icon: 'visibility', tone: 'amber' },
  ]

  return <DashboardFrame fileName={fileName} memberCount={isAdmin ? `${members.length}` : ''} user={user} section={section} onSectionChange={handleSectionChange} onSignOut={onSignOut} profileOpen={profileOpen} setProfileOpen={setProfileOpen}>
    <main className="team-content" hidden={section !== 'Team'}>
      <header className="team-hero">
        <div aria-hidden="true" className="team-hero-glow" />
        <div className="team-title">
          <p className="eyebrow">Workspace</p>
          <h1>Team</h1>
          <p>{isAdmin ? 'Invite the people who review drawings and sign off worksheets.' : 'The people who review drawings and sign off worksheets.'}</p>
        </div>
        {isAdmin && <button className="button-primary add-member-button" onClick={() => setDialogOpen(true)} type="button"><Symbol>add</Symbol>Invite member</button>}
      </header>

      {isAdmin && <section aria-label="Team summary" className="stat-grid">
        {stats.map((stat) => <article className={`stat-card stat-${stat.tone}`} key={stat.label}>
          <span className="stat-icon"><Symbol>{stat.icon}</Symbol></span>
          <span className="stat-copy"><small>{stat.label}</small><strong>{stat.value}</strong></span>
        </article>)}
      </section>}

      {notice && <div className="notice-bar" role="status"><Symbol>check_circle</Symbol>{notice}<button aria-label="Dismiss notice" onClick={() => setNotice('')} type="button"><Symbol>close</Symbol></button></div>}
      {error && <p className="auth-error" role="alert">{error}</p>}

      {isAdmin ? <section className="roster-card">
        <div className="roster-tools">
          <label className="roster-search"><Symbol>search</Symbol><input aria-label="Search team members" onChange={(event) => setQuery(event.target.value)} placeholder="Search by name or email" value={query} /></label>
          <div aria-label="Filter by role" className="segmented" role="tablist">
            {(['All', ...ROLES] as const).map((option) => <button aria-selected={roleFilter === option} className={roleFilter === option ? 'active' : ''} key={option} onClick={() => setRoleFilter(option)} role="tab" type="button">
              {option === 'All' ? option : roleLabel(option)}<span>{option === 'All' ? members.length : countFor(option)}</span>
            </button>)}
          </div>
        </div>
        {!membersLoaded ? <p className="roster-no-match"><Spinner label="Loading the team…" size="md" /></p> : filteredMembers.length ? <div className="roster-table-wrap"><table className="roster-table"><thead><tr><th scope="col">Member</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Status</th><th aria-label="Actions" scope="col" /></tr></thead><tbody>
          {filteredMembers.map((member) => <tr key={member.id}>
            <td><div className="member-identity"><Avatar name={member.name} /><span><strong>{member.name}</strong><small>Joined {new Date(member.createdAt).toLocaleDateString()}</small></span></div></td>
            <td className="member-email">{member.email}</td>
            <td><span className={`role-badge role-${member.role}`}><Symbol>{ROLE_DETAILS[member.role].icon}</Symbol>{roleLabel(member.role)}</span></td>
            <td><span className="status-pill"><i />Active</span></td>
            <td className="action-cell">{member.id !== user.id && <div className="action-menu-wrap"><button aria-expanded={openMenu === member.id} aria-label={`Actions for ${member.name}`} className="icon-button row-menu-button" onClick={() => setOpenMenu(openMenu === member.id ? null : member.id)} type="button"><Symbol>more_horiz</Symbol></button>
              {openMenu === member.id && <div className="row-action-menu"><span className="menu-caption">Set role</span>{(['member', 'viewer'] as const).map((role) => <button key={role} onClick={() => changeRole(member, role)} type="button"><span><Symbol>{ROLE_DETAILS[role].icon}</Symbol>{roleLabel(role)}</span>{member.role === role && <Symbol className="menu-check">check</Symbol>}</button>)}<hr /><button className="remove-action" onClick={() => remove(member)} type="button"><span><Symbol>person_remove</Symbol>Remove member</span></button></div>}
            </div>}</td>
          </tr>)}
        </tbody></table></div> : <div className="roster-no-match"><Symbol>search_off</Symbol><strong>No one matches that search</strong><span>Try another name or role filter.</span></div>}
        <footer className="roster-footer"><span>Showing {filteredMembers.length} of {members.length}</span><span><Symbol>lock</Symbol>Access is managed by your workspace admin.</span></footer>
      </section> : <section className="roster-empty">
        <h2>What each role can do</h2>
        <p>You are signed in as {roleLabel(user.role)}. Your workspace admin manages the team and roles.</p>
        <div className="role-cards">
          {ROLES.map((role) => <article className={`role-card role-${role}`} key={role}><Symbol>{ROLE_DETAILS[role].icon}</Symbol><strong>{roleLabel(role)}</strong><span>{ROLE_DETAILS[role].blurb}</span></article>)}
        </div>
      </section>}
    </main>
    {applicationOpened && <div className="application-workspace pdf-application" hidden={section !== 'Application'}><PidViewer embedded active={section === 'Application'} {...{ onFileName: setFileName }} /></div>}
    {dialogOpen && section === 'Team' && isAdmin && <InviteDialog onClose={() => setDialogOpen(false)} />}
    <Outlet />
  </DashboardFrame>
}

type RailItem = { id: string; icon: string; label: string; hint?: string; tipId: 'rail.viewer' | 'rail.team' | 'shell.upload' | 'rail.help'; current?: boolean; onClick: () => void }

function useMedia(query: string) {
  return useSyncExternalStore((notify) => { const mq = window.matchMedia(query); mq.addEventListener('change', notify); return () => mq.removeEventListener('change', notify) }, () => window.matchMedia(query).matches)
}

function DashboardFrame({ children, fileName, memberCount, user, section, onSectionChange, onSignOut, profileOpen, setProfileOpen }: { children: ReactNode; fileName: string; memberCount: string; user: AuthUser; section: Section; onSectionChange: (section: Section) => void; onSignOut: () => void; profileOpen: boolean; setProfileOpen: (open: boolean) => void }) {
  const location = useLocation()
  const [aboutOpen, setAboutOpen] = useState(false)
  const [navRequested, setNavOpen] = useState(false)
  const [tourStep, setTourStep] = useState<string | null>(null)
  const [viewer, reportViewer] = useState<TourViewer | null>(null)
  const seenKey = TOUR_SEEN_KEY + user.id
  const [seenFor, setSeenFor] = useState('')
  const gemKey = TOUR_GEM_KEY + user.id
  const [gemSetting, setGemSetting] = useState<{ key: string; enabled: boolean }>()
  const gemEnabled = gemSetting?.key === gemKey ? gemSetting.enabled : recall(gemKey) === '1'
  const toggleGem = () => {
    setGemSetting({ key: gemKey, enabled: !gemEnabled })
    remember(gemKey, gemEnabled ? null : '1')
  }
  const [dialogVisible, setDialogVisible] = useState(false)
  const onViewer = section === 'Application'
  const activeViewer = onViewer ? viewer : null
  const tourBlocked = !!(viewer?.running || activeViewer?.blocked || dialogVisible)
  const path = useMemo(() => tourPath(activeViewer, onViewer), [activeViewer, onViewer])
  const stepIndex = path.findIndex((step) => step.id === tourStep)
  const tour = useMemo(() => ({ step: tourStep, reportViewer }), [tourStep])
  const menuButton = useRef<HTMLButtonElement>(null)
  const narrow = useMedia('(width <= 760px)')
  const touringRail = !!tourStep?.startsWith('rail') || path[stepIndex]?.target === 'rail-drawings'
  const navOpen = tourStep === null ? navRequested : narrow && touringRail
  const iconOnly = useMedia('(min-width: 760px) and (max-width: 1099px)') && !navOpen
  const closeNav = useCallback(() => setNavOpen(false), [])
  const openUpload = () => { onSectionChange('Application'); window.dispatchEvent(new Event('inklayer:new-file')) }
  const navItems: RailItem[] = [
    { id: 'viewer', icon: 'schema', label: 'P&ID Viewer', tipId: 'rail.viewer', current: section === 'Application', onClick: () => onSectionChange('Application') },
    { id: 'drawings', icon: 'folder_open', label: 'Drawings', tipId: 'shell.upload', onClick: openUpload },
    { id: 'team', icon: 'groups', label: 'Team', hint: memberCount, tipId: 'rail.team', current: section === 'Team', onClick: () => onSectionChange('Team') },
  ]
  const railItem = (item: RailItem) =>
    <button aria-current={item.current ? 'page' : undefined} aria-label={item.label} className={item.current ? 'selected' : ''} data-tip={iconOnly ? tip(item.tipId) : undefined} data-tour={`rail-${item.id}`} key={item.id} onClick={() => { if (touringRail) return; closeNav(); item.onClick() }} type="button">
      <span className="nav-icon"><Symbol>{item.icon}</Symbol></span><span className="nav-label">{item.label}</span>{item.hint && <span className="nav-hint">{item.hint}</span>}
    </button>

  // The overlay closes on a route change, Esc, a tap outside or a rail item; focus goes back to the menu button each time.
  useEffect(() => {
    closeNav()
    setTourStep(null)
  }, [location.pathname, closeNav])
  const navWasOpen = useRef(false)
  useEffect(() => {
    if (navWasOpen.current && !navOpen && tourStep === null && !tourWasOn.current) menuButton.current?.focus() // a tour that just ended restores focus in its own effect, only if it was lost
    navWasOpen.current = navOpen
    if (!navOpen) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setNavOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navOpen, tourStep])

  useEffect(() => {
    const update = () => setDialogVisible(hasAppDialog())
    update()
    const observer = new MutationObserver(update)
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'role', 'open'] })
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (stepIndex < 0 && tourStep) setTourStep('end')
    if (tourBlocked) setTourStep(null)
  }, [tourBlocked, stepIndex, tourStep])

  const markSeen = () => {
    setSeenFor(seenKey)
    remember(seenKey, '1')
  }
  const seen = seenFor === seenKey || recall(seenKey) === '1'
  const offer = !seen && !tourStep && activeViewer?.drawing && activeViewer.ready && !tourBlocked
  const launchTour = () => {
    if (tourBlocked || hasAppDialog()) return
    if (activeViewer?.drawing) markSeen()
    setTourStep('rail')
  }
  const userEndedTour = useRef(false)
  const finishTour = () => {
    markSeen()
    userEndedTour.current = true
    setTourStep(null)
  }
  // Esc, Skip and Done always return focus to the launcher; a run, a dialog or a route change ending the tour does so only if focus was lost.
  const tourWasOn = useRef(false)
  useEffect(() => {
    if (tourWasOn.current && !tourStep) {
      const always = userEndedTour.current
      requestAnimationFrame(() => {
        const active = document.activeElement
        if (!always && active && active !== document.body && !active.closest('.sp-tour-layer')) return
        const launcher = narrow && !navRequested ? menuButton.current : document.querySelector<HTMLElement>('[data-tour="rail-help"]')
        launcher?.focus()
      })
    }
    if (tourStep) userEndedTour.current = false
    tourWasOn.current = !!tourStep
  }, [tourStep, narrow, navRequested])

  const crumb = (label: string, onClick: () => void) => <a className="breadcrumb-link" href="#" onClick={(event) => { event.preventDefault(); onClick() }}>{label}</a>
  const sep = <Symbol>chevron_right</Symbol>
  return <div className={'dashboard-shell' + (SHELL_V6 ? ' v6' : '')} data-nav-open={navOpen ? '' : undefined}>
    <header className="dashboard-header">
      <button aria-controls="main-rail" aria-expanded={navOpen} aria-label="Open navigation" className="menu-button" data-tip={tip('shell.menu')} onClick={() => setNavOpen((open) => !open)} ref={menuButton} type="button"><Symbol>menu</Symbol></button>
      <div className="header-product"><Brand /><span className="header-divider" /><nav aria-label="Breadcrumb" className="breadcrumb">
        {crumb('Workspace', () => onSectionChange('Team'))}{sep}
        {section === 'Team' ? <strong aria-current="page">Team</strong> : <>
          {fileName ? crumb('Drawings', openUpload) : <strong aria-current="page">Drawings</strong>}
          {fileName && <>{sep}<strong aria-current="page" className="breadcrumb-file">{fileName}</strong></>}
        </>}
      </nav></div>
      <div className="topbar-actions">
        <HelpModePill />
        <HelpModeToggle />
        <div className="profile-wrap"><button aria-expanded={profileOpen} className="profile-button" onClick={() => setProfileOpen(!profileOpen)} type="button"><Avatar className="profile-avatar" name={user.name} /><span><strong>{user.name}</strong><small>{roleLabel(user.role)}{user.organisation ? ` · ${user.organisation.name}` : ''}</small></span><Symbol>expand_more</Symbol></button>
          {profileOpen && <div className="profile-menu"><div className="profile-menu-head"><Avatar name={user.name} /><span><strong>{user.name}</strong><small>{user.email}</small>{user.organisation && <small>{user.organisation.name}</small>}</span></div><button onClick={() => { setProfileOpen(false); setAboutOpen(true) }} type="button"><Symbol>info</Symbol>About Sparrow RMS</button><button onClick={() => { setProfileOpen(false); onSignOut() }} type="button"><Symbol>logout</Symbol>Sign out</button></div>}
        </div>
      </div>
    </header>
    <div className="dashboard-body">
      <aside className="dashboard-sidebar" data-tour="rail" id="main-rail">
        <p className="sidebar-section-label">Workspace</p>
        <nav aria-label="Main navigation" className="sidebar-nav">{navItems.map(railItem)}</nav>
        {section === 'Team' && <div className="sidebar-card">
          <span className="sidebar-card-icon"><Symbol>auto_awesome</Symbol></span>
          <strong>Run your first study</strong>
          <span>Open a P&amp;ID and let the agent divide it into HAZOP nodes, then see them on a 3D model of your shop floor.</span>
          <button onClick={() => onSectionChange('Application')} type="button">Open viewer<Symbol>arrow_forward</Symbol></button>
        </div>}
        <nav aria-label="Help" className="sidebar-nav sidebar-foot">
          <Popover fixed label="Help and tour" trigger={({ open, toggle, ref }) =>
            <button aria-expanded={open} aria-haspopup="menu" aria-label="Help and tour" data-tip={iconOnly ? tip('rail.help') : undefined} data-tour="rail-help" onClick={() => { if (!tourStep) toggle() }} ref={ref} type="button">
              <span className="nav-icon"><Symbol>help</Symbol></span><span className="nav-label">Help and tour</span>
            </button>}>
            <button disabled={tourBlocked} onClick={launchTour} role="menuitem" type="button">Take the tour</button>
            <button onClick={() => setHelpMode(true)} role="menuitem" type="button">Show tooltips</button>
            <button disabled={tourBlocked} onClick={launchTour} role="menuitem" type="button">Replay the tour</button>
            <button aria-checked={gemEnabled} onClick={toggleGem} role="menuitemcheckbox" type="button">Show the Sparrow gem guide</button>
            <button onClick={() => { closeNav(); setAboutOpen(true) }} role="menuitem" type="button">About Sparrow RMS</button>
          </Popover>
        </nav>
      </aside>
      {navOpen && <div className="nav-scrim" {...backdropClose(closeNav)} />}
      <div className="dashboard-main"><TourContext.Provider value={tour}>{children}</TourContext.Provider></div>
    </div>
    {aboutOpen && <AboutDialog onClose={() => setAboutOpen(false)} />}
    {offer && <TourOffer onStart={launchTour} onDismiss={markSeen} />}
    {stepIndex >= 0 && <TourLayer gem={gemEnabled && !activeViewer?.hideGem} path={path} index={stepIndex} onStep={(next) => setTourStep(path[next].id)} onFinish={finishTour} />}
  </div>
}

export default function Portal() {
  const [user, setUser] = useState<AuthUser | null>(storedSession)
  const navigate = useNavigate()
  // The agent's view of the user wins over the stored copy: roles change while a tab is open.
  const refresh = useCallback(() => { refreshUser().then(setUser, () => {}) }, [])
  useEffect(() => {
    if (storedSession()) refresh()
    window.addEventListener(FORBIDDEN_EVENT, refresh)
    // Another tab signed in, out or as someone else: follow it.
    const onStorage = (event: StorageEvent) => { if (event.key === null || event.key.startsWith('inklayer.')) setUser(storedSession()) }
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(FORBIDDEN_EVENT, refresh)
      window.removeEventListener('storage', onStorage)
    }
  }, [refresh])
  const signIn = (signedIn: AuthUser) => {
    setUser(signedIn)
    navigate('/team', { replace: true })
  }
  const signOut = () => {
    window.dispatchEvent(new Event('inklayer:flush-deletes')) // send a waiting worksheet delete while the token is still valid
    logout()
    setUser(null)
    navigate('/login', { replace: true })
  }

  return <RoleContext.Provider value={user}>
    <Routes>
      <Route path="/login" element={user ? <Navigate to="/team" replace /> : <LoginScreen onSignIn={signIn} />} />
      <Route path="/signup" element={<SignupScreen />} />
      {/* Sparrow's operators: its own sign-in and session, apart from the users' (Operator.tsx). */}
      <Route path="/operator/*" element={<OperatorConsole />} />
      <Route element={user ? <Dashboard user={user} onSignOut={signOut} /> : <Navigate to="/login" replace />}>
        <Route index element={<Navigate to="/team" replace />} />
        <Route path="team" element={null} />
        <Route path="viewer" element={null} />
      </Route>
      <Route path="*" element={<Navigate to={user ? '/team' : '/login'} replace />} />
    </Routes>
  </RoleContext.Provider>
}
