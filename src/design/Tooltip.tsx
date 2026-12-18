import { useEffect, useRef, useSyncExternalStore, type ReactNode } from 'react'
import Popover from '../components/Popover'
import { tip } from './tooltipCopy'
import './tooltip.css'

// Help mode lives on body.helpmode (the CSS and the engine read it); this store only feeds React.
const helpListeners = new Set<() => void>()
export const isHelpModeOn = () => document.body.classList.contains('helpmode')
export function setHelpMode(on: boolean) {
  document.body.classList.toggle('helpmode', on)
  helpListeners.forEach((fn) => fn())
}
function useHelpMode() {
  return useSyncExternalStore((fn) => (helpListeners.add(fn), () => void helpListeners.delete(fn)), isHelpModeOn, () => false)
}

const closestTip = (target: EventTarget | null) => (target instanceof Element ? target.closest<HTMLElement>('[data-tip]') : null)
const isToggle = (el: HTMLElement) => el.hasAttribute('data-helpmode-toggle')

/** One delegated engine for every [data-tip="Title||Body||Key"]. Returns its cleanup. */
function install(tip: HTMLElement) {
  let current: HTMLElement | null = null
  let showTimer: number | undefined, hideTimer: number | undefined, holdTimer: number | undefined
  let suppressClick = false, touch = false, holdX = 0, holdY = 0
  let suppressTimer: number | undefined
  let autoHide = false // set only by a touch hold, so a stale touch never auto-hides a keyboard-focus tip

  const hide = () => {
    clearTimeout(showTimer); clearTimeout(hideTimer)
    tip.classList.remove('on'); tip.setAttribute('aria-hidden', 'true')
    current?.removeAttribute('aria-describedby'); current = null
  }
  const show = (el: HTMLElement) => {
    clearTimeout(showTimer); clearTimeout(hideTimer)
    current?.removeAttribute('aria-describedby'); current = el
    const [title, body, key] = (el.dataset.tip ?? '').split('||')
    const add = (tag: string, text: string, cls?: string) => {
      const node = document.createElement(tag); node.textContent = text; if (cls) node.className = cls; tip.append(node)
    }
    tip.replaceChildren(); add('b', title); if (body) add('p', body); if (key) add('span', key, 'kbd')
    tip.setAttribute('aria-hidden', 'false'); tip.classList.remove('on')
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight
    // above the control, flipped below when there is no room; clamped to the screen
    const above = r.top - h - 10 >= 8
    const left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2))
    tip.style.left = left + 'px'; tip.style.top = (above ? r.top - h - 10 : r.bottom + 10) + 'px'
    tip.style.setProperty('--ax', Math.max(14, Math.min(w - 14, r.left + r.width / 2 - left)) + 'px')
    tip.dataset.side = above ? 'top' : 'bottom'
    void tip.offsetWidth; tip.classList.add('on'); el.setAttribute('aria-describedby', 'tip')
    if (autoHide) hideTimer = window.setTimeout(hide, 4000)
    autoHide = false
  }

  const on = <K extends keyof DocumentEventMap>(type: K, fn: (e: DocumentEventMap[K]) => void, capture = false) => {
    document.addEventListener(type, fn, capture); return () => document.removeEventListener(type, fn, capture)
  }
  const offs = [
    on('pointerover', (e) => {
      const el = closestTip(e.target)
      if (e.pointerType !== 'mouse' || !el || el === current || isHelpModeOn()) return
      clearTimeout(showTimer); showTimer = window.setTimeout(() => show(el), 320)
    }),
    on('pointerout', (e) => {
      const el = closestTip(e.target)
      if (e.pointerType !== 'mouse' || !el || el.contains(e.relatedTarget as Node | null)) return
      clearTimeout(showTimer); if (current === el) hide()
    }),
    on('focusin', (e) => { const el = closestTip(e.target); if (el && (e.target as HTMLElement).matches(':focus-visible')) show(el) }),
    on('focusout', hide),
    on('keydown', (e) => { if (e.key === 'Escape') hide() }),
    on('scroll', hide, true),
    on('pointerdown', (e) => {
      touch = e.pointerType !== 'mouse'
      suppressClick = false; clearTimeout(suppressTimer) // a hold that no click followed must not swallow this tap
      if (!touch) { if (!isHelpModeOn()) hide(); return }
      const el = closestTip(e.target)
      if (!el) return hide()
      if (isHelpModeOn() && !isToggle(el)) return
      holdX = e.clientX; holdY = e.clientY; clearTimeout(holdTimer)
      holdTimer = window.setTimeout(() => {
        autoHide = true; show(el); suppressClick = true
        suppressTimer = window.setTimeout(() => { suppressClick = false }, 1200); navigator.vibrate?.(8)
      }, 400)
    }),
    on('pointermove', (e) => { if (holdTimer && Math.hypot(e.clientX - holdX, e.clientY - holdY) > 8) { clearTimeout(holdTimer); holdTimer = undefined } }),
    on('pointerup', () => { clearTimeout(holdTimer); holdTimer = undefined }),
    on('pointercancel', () => { clearTimeout(holdTimer); holdTimer = undefined }),
    on('contextmenu', (e) => { if (touch && closestTip(e.target)) e.preventDefault() }),
    // A press-and-hold must not also run the action; Help mode shows the card instead of running it.
    on('click', (e) => {
      const el = closestTip(e.target)
      if (suppressClick) { e.preventDefault(); e.stopImmediatePropagation(); suppressClick = false; return }
      if (isHelpModeOn() && el && !isToggle(el)) { e.preventDefault(); e.stopImmediatePropagation(); autoHide = touch; show(el) }
    }, true),
  ]
  return () => { offs.forEach((off) => off()); hide(); clearTimeout(holdTimer) }
}

/** Mount once near the app root. */
export function TooltipHost() {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => install(ref.current!), [])
  return <div id="tip" ref={ref} role="tooltip" aria-hidden="true" />
}

/** The "?" toggle for the top bar. */
export function HelpModeToggle() {
  const on = useHelpMode()
  return (
    <button type="button" className="help-toggle" data-tour="help-mode" data-helpmode-toggle data-tip={tip('shell.helpMode')} aria-label="Help mode" aria-pressed={on}
      onClick={() => setHelpMode(!on)}>?</button>
  )
}

/** Header pill shown only while Help mode is on. */
export function HelpModePill() {
  if (!useHelpMode()) return null
  return (
    <span className="help-pill" role="status">
      Help mode is on
      <button type="button" data-helpmode-toggle onClick={() => setHelpMode(false)}>Turn off</button>
    </span>
  )
}

/** An "i" button that opens a short explanation with "Got it" (Esc and outside tap close it, via Popover). */
export function InfoPopover({ label, title, children }: { label: string; title: string; children: ReactNode }) {
  return (
    <Popover label={label} trigger={({ open, toggle, ref }) => (
      <button type="button" ref={ref} className="info-btn" aria-label={label} aria-expanded={open} onClick={toggle}>i</button>
    )}>
      <div className="info-pop"><b>{title}</b><p>{children}</p><button type="button" role="menuitem" className="ds-btn">Got it</button></div>
    </Popover>
  )
}
