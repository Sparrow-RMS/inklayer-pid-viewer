import { useId, useState, type ReactNode } from 'react'
import Icon, { type IconName } from './Icon'

/** The one disclosure pattern: a button header with aria-expanded and a chevron that turns 90deg. The body stays mounted (hidden) so its
 *  content can still be found and counted. `variant="card"` is the Reasoning-card look (white 10px card, icon tile, title and sub-line);
 *  `plain` is a link-like header (node sheet, question rows). Controlled with `open` + `onOpenChange`, or uncontrolled with `defaultOpen`. */
export function Accordion({ title, sub, icon, iconNode, tone, variant = 'plain', open, defaultOpen = false, onOpenChange, headSlot, className, children }: {
  title: ReactNode
  sub?: ReactNode
  icon?: IconName
  /** A custom picture for the tile (a spinner, a stop square); wins over `icon`. */
  iconNode?: ReactNode
  tone?: 'ok'
  variant?: 'plain' | 'card'
  open?: boolean
  defaultOpen?: boolean
  onOpenChange?: (open: boolean) => void
  /** Extra content between the title and the chevron (a count, a status). */
  headSlot?: ReactNode
  className?: string
  children: ReactNode
}) {
  const [inner, setInner] = useState(defaultOpen)
  const isOpen = open ?? inner
  const bodyId = useId()
  const toggle = () => { setInner(!isOpen); onOpenChange?.(!isOpen) }
  const rich = variant === 'card' || sub !== undefined
  return (
    <div className={['sp-acc', variant === 'card' && 'sp-acc--card', className].filter(Boolean).join(' ')}>
      <button type="button" className="sp-acc-head" aria-expanded={isOpen} aria-controls={bodyId} onClick={toggle}>
        {(iconNode || icon) && <span className={tone === 'ok' ? 'sp-acc-tile sp-acc-tile--ok' : 'sp-acc-tile'}>{iconNode ?? <Icon name={icon!} />}</span>}
        {rich ? <span className="sp-acc-text"><b>{title}</b>{sub !== undefined && <small>{sub}</small>}</span> : <span>{title}</span>}
        {headSlot}
        <Icon name="chev-r" className="sp-acc-chev" />
      </button>
      <div id={bodyId} className="sp-acc-body" hidden={!isOpen}>{children}</div>
    </div>
  )
}
