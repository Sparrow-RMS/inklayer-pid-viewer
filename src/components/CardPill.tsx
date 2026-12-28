import type { Card } from '../lib/reviewApi'
import Pill, { type PillTone } from './Pill'

const STATUS: Record<string, { tone: PillTone; icon: 'clock' | 'check' | 'x' | 'dash'; label: string }> = {
  pending: { tone: 'pending', icon: 'clock', label: 'Pending' },
  accepted: { tone: 'accepted', icon: 'check', label: 'Accepted' },
  rejected: { tone: 'rejected', icon: 'x', label: 'Rejected' },
  undone: { tone: 'neutral', icon: 'dash', label: 'Undone' },
  stale: { tone: 'neutral', icon: 'dash', label: 'Needs another look' },
  recorded: { tone: 'neutral', icon: 'dash', label: 'Recorded' },
}

/** The one pill of a change card: its decision, or "No change". */
export function CardPill({ card }: { card: Card }) {
  const s = card.change.type === 'no_change' ? { tone: 'neutral' as const, icon: 'dash' as const, label: 'No change' } : STATUS[card.status] ?? STATUS.recorded
  return <Pill tone={s.tone} icon={s.icon}>{s.label}</Pill>
}
