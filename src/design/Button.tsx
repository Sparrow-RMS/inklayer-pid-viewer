import type { ButtonHTMLAttributes } from 'react'
import Icon, { type IconName } from './Icon'

export type ButtonVariant = 'default' | 'pri' | 'acc' | 'lime' | 'flat'
export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant
  size?: 'md' | 'sm'
  /** Small count badge after the label. */
  count?: number | string
  /** `amber` marks a count that needs attention. */
  countTone?: 'amber'
  icon?: IconName
  /** Tooltip, `Title||Body` (the data-tip system). */
  tip?: string
}

const cls = (...parts: (string | false | undefined)[]) => parts.filter(Boolean).join(' ')

export function Button({ variant = 'default', size = 'md', count, countTone, icon, tip, className, type = 'button', children, ...rest }: ButtonProps) {
  return (
    <button type={type} data-tip={tip} className={cls('sp-btn', variant !== 'default' && `sp-btn--${variant}`, size === 'sm' && 'sp-btn--sm', className)} {...rest}>
      {icon && <Icon name={icon} />}
      {children}
      {count !== undefined && <span className={cls('sp-cnt', countTone && `sp-cnt--${countTone}`)}>{count}</span>}
    </button>
  )
}

/** The main action plus an arrow button that opens a menu (the caller owns the menu). `menuLabel` names the arrow. */
export function SplitButton({ menuLabel, onMenu, menuProps, children, ...main }: ButtonProps & { menuLabel: string; onMenu: () => void; menuProps?: ButtonHTMLAttributes<HTMLButtonElement> }) {
  const { variant, size, disabled } = main
  return (
    <span className="sp-split">
      <Button {...main}>{children}</Button>
      <Button variant={variant} size={size} disabled={disabled} aria-label={menuLabel} aria-haspopup="menu" onClick={onMenu} {...menuProps}>
        <Icon name="chev-d" />
      </Button>
    </span>
  )
}

export type IconButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label' | 'children'> & {
  icon: IconName
  /** Required: the accessible name. */
  label: string
  /** Sets aria-pressed (toggle). Leave undefined for a plain button. */
  pressed?: boolean
  /** Count or dot on the corner, for example items needing attention. */
  badge?: number | string
  round?: boolean
  tip?: string
}

export function IconButton({ icon, label, pressed, badge, round, tip, className, type = 'button', ...rest }: IconButtonProps) {
  return (
    <button type={type} aria-label={label} aria-pressed={pressed} data-tip={tip} className={cls('sp-ibtn', round && 'sp-ibtn--round', className)} {...rest}>
      <Icon name={icon} />
      {badge !== undefined && <span className="sp-badge" aria-hidden="true">{badge}</span>}
    </button>
  )
}
