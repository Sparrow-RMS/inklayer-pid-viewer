import { useEffect, useId, useRef, useState, type ReactNode, type Ref } from 'react'
import { createPortal } from 'react-dom'

const menuItem = '[role="menuitem"], [role="menuitemcheckbox"]'

interface PopoverProps {
  label: string
  fixed?: boolean
  className?: string
  trigger: (props: { open: boolean; toggle: () => void; ref: Ref<HTMLButtonElement>; id: string }) => ReactNode
  children: ReactNode
}

/** A worksheet menu. Fixed menus escape the worksheet's scrolling grid. */
export default function Popover({ label, fixed = false, className = '', trigger, children }: PopoverProps) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const menu = panel.current
    const anchor = button.current
    if (!menu || !anchor) return

    const position = () => {
      if (!fixed) return
      const rect = anchor.getBoundingClientRect()
      const gap = 4
      const margin = 8
      const left = Math.max(margin, Math.min(rect.right - menu.offsetWidth, window.innerWidth - menu.offsetWidth - margin))
      const top = rect.bottom + gap + menu.offsetHeight <= window.innerHeight - margin
        ? rect.bottom + gap
        : Math.max(margin, rect.top - menu.offsetHeight - gap)
      Object.assign(menu.style, { left: left + 'px', top: top + 'px' })
    }
    position()
    const focusTarget = menu.querySelector<HTMLElement>(`:is(${menuItem}):not(:disabled)`) ?? menu
    focusTarget.focus({ preventScroll: true })

    const outside = (event: PointerEvent) => {
      if (!(event.target instanceof Node) || anchor.contains(event.target) || menu.contains(event.target)) return
      setOpen(false)
    }
    const keydown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return
      if (event.key === 'Escape') {
        event.preventDefault()
        setOpen(false)
        anchor.focus()
      }
      if (!menu.contains(document.activeElement)) return
      const items = Array.from(menu.querySelectorAll<HTMLElement>(`:is(${menuItem}):not(:disabled)`))
      if (!items.length) return
      const index = items.indexOf(document.activeElement as HTMLElement)
      const next = {
        ArrowDown: (index + 1) % items.length,
        ArrowUp: (index + items.length - 1) % items.length,
        Home: 0,
        End: items.length - 1,
      }[event.key]
      if (next !== undefined) {
        event.preventDefault()
        items[next].focus({ preventScroll: true })
      }
    }
    document.addEventListener('keydown', keydown, true)
    document.addEventListener('pointerdown', outside, true)
    window.addEventListener('scroll', position, true)
    window.addEventListener('resize', position)
    return () => {
      document.removeEventListener('keydown', keydown, true)
      document.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('scroll', position, true)
      window.removeEventListener('resize', position)
    }
  }, [open, fixed])

  const content = open && (
    <div
      id={id}
      ref={panel}
      className={`ds-popover ds-menu ${fixed ? 'ws-fixed-menu' : 'ds-popover--right'} ${className}`}
      role="menu"
      tabIndex={-1}
      aria-label={label}
      onClick={(event) => {
        const item = (event.target as HTMLElement).closest(menuItem)
        if (!item || item.hasAttribute('data-keep-open')) return
        setOpen(false)
        button.current?.focus()
      }}
      onBlur={(event) => {
        if (event.relatedTarget && event.relatedTarget !== button.current && !event.currentTarget.contains(event.relatedTarget)) setOpen(false)
      }}
    >
      {children}
    </div>
  )
  return (
    <span className="ds-popover-anchor">
      {trigger({ open, toggle: () => setOpen((value) => !value), ref: button, id })}
      {fixed ? createPortal(content, document.body) : content}
    </span>
  )
}
