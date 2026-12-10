import type { Deviation, Proposal } from '../../lib/hazopApi'
import Icon from '../Icon'
import { ordered } from './model'

const STATUS = {
  pending: ['pending', 'clock', 'Waiting'],
  accepted: ['accepted', 'check', 'Accepted'],
  rejected: ['rejected', 'x', 'Rejected'],
  undone: ['neutral', 'dash', 'Undone'],
  stale: ['neutral', 'dash', 'Out of date'],
} as const

/** One proposal as plain text: what Generate would add, and the buttons that decide it. */
export default function ProposalCard({ proposal, deviations, busy, readOnly, onDecide }: { proposal: Proposal; deviations: Deviation[]; busy: boolean; readOnly?: boolean; onDecide: (action: 'accept' | 'reject' | 'undo') => void }) {
  const { change, status } = proposal
  const v = change.value
  const adding = change.type === 'add_deviation'
  const underNo = ordered(deviations).findIndex((d) => d.id === change.target) + 1 // 0 = not found
  const under = underNo ? ordered(deviations)[underNo - 1] : undefined
  const summary = adding
    ? `${v.parameter ?? ''} ${v.guideword ?? ''}: ${v.deviation ?? ''}`.trim()
    : `cause under ${under ? `deviation ${underNo} (${under.deviation || `${under.parameter} ${under.guideword}`})` : 'an existing deviation'}: ${v.text ?? ''}`
  const causes = adding ? (v.causes ?? []) : [{ text: v.text ?? '', consequences: v.consequences ?? [] }]
  const [tone, icon, word] = STATUS[status]
  return (
    <article className="ds-card" aria-label={`Proposal: ${summary}`}>
      <div className="ds-card-top">
        <p className="ds-headline">{adding ? 'New deviation' : 'New cause'}</p>
        <span className={`ds-pill ds-pill--${tone}`}>
          <Icon name={icon} />
          {status === 'stale' && proposal.staleReason ? `${word}: ${proposal.staleReason}` : word}
        </span>
      </div>
      <p className="ds-where">
        {summary}
        {proposal.decidedBy && status !== 'pending' && <> · by {proposal.decidedBy.name}</>}
        {proposal.unchecked && <> · Not checked against existing rows</>}
      </p>
      <ul className="ds-ws-list">
        {causes.map((c, i) => (
          <li key={i}>
            Cause: {c.text}
            {c.consequences.map((q, j) => (
              <div key={j}>Consequence: {q.text}</div>
            ))}
          </li>
        ))}
      </ul>
      {proposal.deletedNearby?.length ? (
        <p className="ds-callout">
          <Icon name="warn" />
          <span>Near a cause the team deleted earlier: {proposal.deletedNearby.join('; ')}</span>
        </p>
      ) : null}
      {!readOnly && (status === 'pending' || status === 'accepted') && (
        <div className="ds-actions">
          {status === 'pending' && (
            <>
              <button type="button" className="ds-btn ds-btn--primary" disabled={busy} onClick={() => onDecide('accept')} aria-label={`Accept proposal: ${summary}`}>Accept</button>
              <button type="button" className="ds-btn" disabled={busy} onClick={() => onDecide('reject')} aria-label={`Reject proposal: ${summary}`}>Reject</button>
            </>
          )}
          {status === 'accepted' && ( // the server undoes only an accepted card
            <button type="button" className="ds-btn" disabled={busy} onClick={() => onDecide('undo')} aria-label={`Undo proposal: ${summary}`}>Undo</button>
          )}
        </div>
      )}
    </article>
  )
}
