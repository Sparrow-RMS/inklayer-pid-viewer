import type { HTMLAttributes, ReactNode } from 'react'
import Icon, { type IconName } from './Icon'

/** `variant="chat"` is the 10px card used inside the chat dock, `page` the 12px card used on pages. */
export function Card({ variant = 'page', pad, className, ...rest }: HTMLAttributes<HTMLDivElement> & { variant?: 'page' | 'chat'; pad?: boolean }) {
  const klass = ['sp-card', variant === 'chat' && 'sp-card--chat', pad && 'sp-card--pad', className].filter(Boolean).join(' ')
  return <div className={klass} {...rest} />
}

/** Centred empty state: tint tile with an icon, a bold title and a muted hint. */
export function EmptyState({ icon, title, children }: { icon: IconName; title: string; children?: ReactNode }) {
  return (
    <div className="sp-empty">
      <div className="sp-empty-tile"><Icon name={icon} /></div>
      <b>{title}</b>
      {children}
    </div>
  )
}
