import type { ReactNode } from 'react'
import type { Origin, RiskBand, RowNote } from '../../lib/hazopApi'
import Icon from '../Icon'
import Popover from '../Popover'

/** Only rows a person touched say so: a person's own row is Team, a model row they edited is Edited. Model and legacy rows show nothing. */
export function OriginPill({ origin, edited }: { origin?: Origin; edited?: boolean }) {
  if (origin === 'person') return <span className="ds-pill ds-pill--neutral">Team</span>
  if (origin === 'model' && edited) return <span className="ds-pill ds-pill--neutral">Edited</span>
  return null
}

/** Notes from the draft, in the row they name. Viewers see them without Dismiss. */
export function Notes({ notes, busy, readOnly, onDismiss }: { notes?: RowNote[]; busy: boolean; readOnly?: boolean; onDismiss: (id: string) => void }) {
  if (!notes?.length) return null
  return (
    <>
      {notes.map((n) => {
        const label = n.kind === 'action' ? 'Action to verify' : n.decides ? 'Information needed (decides)' : 'Information needed'
        return (
          <p key={n.id} className="ds-callout ds-ws-note">
            <Icon name="warn" />
            <span>
              <strong data-tip={n.decides ? `${label}||${n.decides}` : undefined}>{label}: </strong>
              {n.item}
              {n.blocks && <span> · blocks: {n.blocks}</span>}
              {n.source && <span> · source: {n.source}</span>}
            </span>
            {!readOnly && (
              <button type="button" className="ds-btn ds-btn--text" disabled={busy} onClick={() => onDismiss(n.id)} aria-label={`Dismiss ${label}: ${n.item}`}>Dismiss</button>
            )}
          </p>
        )
      })}
    </>
  )
}

const riskBands: Record<RiskBand, { label: string; tone: string }> = {
  low: { label: 'Low', tone: 'accepted' },
  medium: { label: 'Medium', tone: 'pending' },
  high: { label: 'High', tone: 'rejected' },
  'very-high': { label: 'Very high', tone: 'rejected' },
}

export function RiskPill({ band, score }: { band: RiskBand; score: number }) {
  const { label, tone } = riskBands[band]
  return <span className={`ds-pill ds-pill--${tone}`}>{label} · {score}</span>
}

export function RowMenu({ label, disabled, children }: { label: string; disabled: boolean; children: ReactNode }) {
  return (
    <Popover label={label} fixed trigger={({ open, toggle, ref, id }) => (
      <button type="button" className="ds-btn ds-btn--icon ds-ws-kebab" ref={ref} onClick={toggle} aria-label={label} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} disabled={disabled}>
        <Icon name="more" />
      </button>
    )}>
      {children}
    </Popover>
  )
}
