import type { ButtonHTMLAttributes, CSSProperties, ReactNode } from 'react'
import Icon, { type IconName } from './Icon'

const cls = (...parts: (string | false | undefined)[]) => parts.filter(Boolean).join(' ')

/** Mono tag (a zoom point, an ID). A button when `onClick` or `pressed` is given (pressed sets aria-pressed), otherwise plain text. */
export function Chip({ pressed, more, className, children, onClick, ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type'> & { pressed?: boolean; /** The "+N more" style. */ more?: boolean }) {
  const klass = cls('sp-chip', more && 'sp-chip--more', className)
  if (!onClick && pressed === undefined) return <span className={klass}>{children}</span>
  return <button type="button" className={klass} aria-pressed={pressed} onClick={onClick} {...rest}>{children}</button>
}

/** Node id chip. `color` sets --c (default is the first node colour). A button when `onClick` is given. */
export function NodeChip({ color, pressed, onClick, children, className, ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type'> & { color?: string; pressed?: boolean }) {
  const style = color ? ({ '--c': color } as CSSProperties) : undefined
  const klass = cls('sp-nchip', className)
  if (!onClick) return <span className={klass} style={style}>{children}</span>
  return <button type="button" className={klass} style={style} aria-pressed={pressed} onClick={onClick} {...rest}>{children}</button>
}

export type PillTone = 'neutral' | 'ok' | 'bad' | 'amber' | 'quiet'
/** Status pill. Add an icon and a word: colour alone is not a signal. */
export function Pill({ tone = 'neutral', icon, children }: { tone?: PillTone; icon?: IconName; children: ReactNode }) {
  return <span className={cls('sp-pill', tone !== 'neutral' && `sp-pill--${tone}`)}>{icon && <Icon name={icon} />}{children}</span>
}

/** Amber "needs attention" chip. A button when `onClick` is given. */
export function NeedChip({ onClick, children, ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type'>) {
  const inner = <><Icon name="alert" />{children}</>
  if (!onClick) return <span className="sp-needchip">{inner}</span>
  return <button type="button" className="sp-needchip" onClick={onClick} {...rest}>{inner}</button>
}
