import Icon from './Icon'

export type PillTone = 'pending' | 'rejected' | 'accepted' | 'neutral' | 'selected'
type IconName = Parameters<typeof Icon>[0]['name']

/** One status pill: icon and word, never colour alone. */
export default function Pill({ tone, icon, children }: { tone: PillTone; icon: IconName; children: string }) {
  return <span className={`ds-pill ds-pill--${tone}`}><Icon name={icon} />{children}</span>
}
