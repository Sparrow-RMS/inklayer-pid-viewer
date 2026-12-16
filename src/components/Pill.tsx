import { Pill as SpPill, type IconName, type PillTone as SpTone } from '../design'

export type PillTone = 'pending' | 'rejected' | 'accepted' | 'neutral' | 'selected'
type LegacyIcon = 'dash' | 'check' | 'clock' | 'reply' | 'warn' | 'x'

const TONE: Record<PillTone, SpTone> = { pending: 'amber', rejected: 'bad', accepted: 'ok', neutral: 'neutral', selected: 'ok' }
const ICON: Record<LegacyIcon, IconName> = { dash: 'minus', check: 'check', clock: 'alert', reply: 'comment', warn: 'warn', x: 'x' }

/** One status pill: icon and word, never colour alone. (The shared v5 Pill, with the sidebar's tone and icon names.) */
export default function Pill({ tone, icon, children }: { tone: PillTone; icon: LegacyIcon; children: string }) {
  return <SpPill tone={TONE[tone]} icon={ICON[icon]}>{children}</SpPill>
}
