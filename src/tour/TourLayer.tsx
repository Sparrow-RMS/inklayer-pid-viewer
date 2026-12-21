import { createElement, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Button } from '../design'
import { isHelpModeOn, setHelpMode } from '../design/Tooltip'
import { afterBranch, firstOffer, helpModeClosing, missingTarget, type TourStep } from './tourCopy'
import './tour.css'

const gap = 16

function placeCard(card: HTMLElement, target: DOMRect | null) {
  const { innerWidth: width, innerHeight: height } = window
  const w = card.offsetWidth
  const h = card.offsetHeight
  const clampX = (x: number) => Math.max(gap, Math.min(x, width - w - gap))
  const clampY = (y: number) => Math.max(gap, Math.min(y, height - h - gap))
  let left = (width - w) / 2
  let top = (height - h) / 2
  let side = ''
  if (target) {
    const below = target.bottom + gap
    const above = target.top - gap - h
    const right = target.right + gap
    const before = target.left - gap - w
    const x = target.left + target.width / 2
    const y = target.top + target.height / 2
    if (right + w <= width - gap || before >= gap) {
      side = right + w <= width - gap ? 'right' : 'left'
      left = side === 'right' ? right : before
      top = clampY(y - h / 2)
      card.style.setProperty('--tour-arrow', `${Math.max(gap, Math.min(h - gap, y - top))}px`)
    } else if (below + h <= height - gap || above >= gap) {
      side = below + h <= height - gap ? 'below' : 'above'
      top = side === 'below' ? below : above
      left = clampX(x - w / 2)
      card.style.setProperty('--tour-arrow', `${Math.max(gap, Math.min(w - gap, x - left))}px`)
    } else {
      top = target.top < height - target.bottom ? height - h - gap : gap
    }
  }
  card.dataset.side = side
  // Below 520px CSS makes the card a bottom sheet; pin it to the top when it would cover the target.
  const sheetOnTop = matchMedia('(max-width: 519px)').matches && !!target && target.bottom > height - h - gap && target.top >= h + gap
  card.dataset.sheet = sheetOnTop ? 'top' : ''
  card.style.setProperty('--tour-left', `${clampX(left)}px`)
  card.style.setProperty('--tour-top', `${clampY(top)}px`)
}

export function TourOffer({ onStart, onDismiss }: { onStart: () => void; onDismiss: () => void }) {
  return createPortal(
    <aside aria-label="Help tour invitation" className="sp-tour-card sp-tour-offer">
      <h2>{firstOffer}</h2>
      <div className="sp-tour-actions">
        <Button onClick={onDismiss}>Not now</Button>
        <Button onClick={onStart} variant="pri">Start</Button>
      </div>
    </aside>,
    document.body,
  )
}

function visibleTarget(id: string) {
  return [...document.querySelectorAll<HTMLElement>(`[data-tour="${id}"]`)].find((element) => {
    const bounds = element.getBoundingClientRect()
    return bounds.width > 0 && bounds.height > 0 && !element.closest('[hidden]') && getComputedStyle(element).visibility === 'visible'
  })
}

function GemGuide({ step }: { step: string }) {
  const gem = useRef<HTMLElement & { nudge?: () => void }>(null)
  useEffect(() => {
    let current = true
    void import('./sparrowGem.js').then(() => { if (current) gem.current?.nudge?.() })
    return () => { current = false }
  }, [step])
  return createElement('sparrow-gem', { className: 'sp-tour-gem', pace: 'calm', ref: gem })
}

export default function TourLayer({ gem, path, index, onStep, onFinish }: {
  gem: boolean
  path: TourStep[]
  index: number
  onStep: (index: number) => void
  onFinish: () => void
}) {
  const step = path[index]
  const last = step.id === 'end'
  const targetId = step.target ?? step.id
  const endingWithHelp = last && targetId === 'help-mode'
  const card = useRef<HTMLDivElement>(null)
  const helpAfterTour = useRef<boolean | undefined>(undefined)
  const skipped = useRef(new Set<string>())
  const direction = useRef(1)
  const [measurement, setMeasurement] = useState<{ id: string; rect: DOMRect | null }>()
  const measured = measurement?.id === step.id
  const rect = measured ? measurement.rect : null
  const missing = !last && measured && !rect
  const loading = !last && !measured
  const copy = missing ? missingTarget : step
  const shownSteps = path.filter((item) => !skipped.current.has(item.id) || item.id === step.id)
  const position = shownSteps.findIndex((item) => item.id === step.id)
  const move = (next: number, delta: number) => {
    direction.current = delta
    while (path[next] && skipped.current.has(path[next].id)) next += delta
    onStep(Math.max(0, Math.min(next, path.length - 1)))
  }
  const skip = () => {
    const next = afterBranch(path, index)
    for (const descendant of path.slice(index + (step.conditional ? 0 : 1), next)) skipped.current.add(descendant.id)
    if (direction.current < 0 && step.conditional) move(index - 1, -1)
    else move(next, 1)
  }
  const forward = () => {
    if (endingWithHelp) finish(true)
    else if (last) onFinish()
    else if (missing) skip()
    else move(index + 1, 1)
  }
  const finish = (helpOn: boolean) => {
    helpAfterTour.current = helpOn
    onFinish()
  }

  useLayoutEffect(() => {
    const initialHelp = isHelpModeOn()
    return () => setHelpMode(helpAfterTour.current ?? initialHelp)
  }, [])

  useLayoutEffect(() => { setHelpMode(endingWithHelp) }, [endingWithHelp])

  useLayoutEffect(() => {
    const node = card.current
    if (!node) return
    let target: HTMLElement | undefined
    let frame = 0
    let timeout = 0
    const scrollTarget = step.id === 'worksheet-entry' || step.id === 'zoom-point'
    const scrollPanel = scrollTarget ? document.querySelector<HTMLElement>('.chat-panel-messages') : null
    const scrollTop = scrollPanel?.scrollTop ?? 0
    let found = false
    const measure = () => {
      const next = visibleTarget(targetId)
      if (target !== next) {
        if (target) observer.unobserve(target)
        if (next) {
          observer.observe(next)
          if (scrollTarget) next.scrollIntoView({ block: 'nearest', inline: 'nearest' })
        }
        target = next
      }
      const bounds = target?.getBoundingClientRect() ?? null
      if (bounds || last || found) {
        found ||= !!bounds
        window.clearTimeout(timeout)
        setMeasurement({ id: step.id, rect: bounds })
      }
      placeCard(node, bounds)
    }
    const schedule = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(measure)
    }
    // The rail slides in over 0.2s; a transform fires no resize observer, so measure again when it settles.
    const onTransitionEnd = (event: TransitionEvent) => {
      if (event.target instanceof Element && event.target.closest('.dashboard-sidebar')) schedule()
    }
    const observer = new ResizeObserver(schedule)
    const mutations = new MutationObserver(schedule)
    const shell = document.querySelector('.dashboard-shell')
    if (shell) mutations.observe(shell, { subtree: true, childList: true, attributes: true, attributeFilter: ['hidden', 'data-nav-open', 'data-tour'] })
    timeout = window.setTimeout(() => setMeasurement({ id: step.id, rect: null }), 650)
    setMeasurement(undefined)
    measure()
    observer.observe(node)
    window.addEventListener('resize', schedule)
    window.addEventListener('scroll', schedule, true)
    window.addEventListener('transitionend', onTransitionEnd, true)
    return () => {
      cancelAnimationFrame(frame)
      window.clearTimeout(timeout)
      observer.disconnect()
      mutations.disconnect()
      window.removeEventListener('resize', schedule)
      window.removeEventListener('scroll', schedule, true)
      window.removeEventListener('transitionend', onTransitionEnd, true)
      if (scrollPanel?.isConnected) scrollPanel.scrollTop = scrollTop
    }
  }, [step.id, targetId, last])

  useLayoutEffect(() => {
    if (loading) card.current?.focus({ preventScroll: true })
    else card.current?.querySelector<HTMLElement>('[data-tour-next]')?.focus({ preventScroll: true })
  }, [index, loading])

  useEffect(() => {
    if (missing && step.conditional) skip()
  })

  useEffect(() => {
    const inCard = (target: EventTarget | null) => target instanceof Node && card.current?.contains(target)
    // Node and zoom chips are safe, read-only zooms: let their own handler run, then advance.
    const isNodeTarget = (target: EventTarget | null) => !loading && (step.id === 'node-first' || step.id === 'zoom-point') && target instanceof Element && !!target.closest(`[data-tour="${step.id}"]`)
    const stop = (event: Event) => {
      event.preventDefault()
      event.stopPropagation()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' || (inCard(event.target) && ['ArrowLeft', 'ArrowRight'].includes(event.key))) {
        stop(event)
        if (event.key === 'Escape') onFinish()
        if (event.key === 'ArrowLeft' && index > 0) move(index - 1, -1)
        if (event.key === 'ArrowRight' && !loading) forward()
      } else if (event.key === 'Enter' && !inCard(event.target) && !isNodeTarget(event.target)) {
        stop(event)
      }
    }
    const onClick = (event: MouseEvent) => {
      if (inCard(event.target)) return
      if (isNodeTarget(event.target)) {
        // Let the existing node handler zoom before advancing.
        requestAnimationFrame(forward)
        return
      }
      stop(event)
    }
    const onSubmit = (event: SubmitEvent) => { if (!inCard(event.target)) stop(event) }
    window.addEventListener('keydown', onKey, true)
    window.addEventListener('click', onClick, true)
    window.addEventListener('submit', onSubmit, true)
    return () => {
      window.removeEventListener('keydown', onKey, true)
      window.removeEventListener('click', onClick, true)
      window.removeEventListener('submit', onSubmit, true)
    }
  })

  return createPortal(
    <div className="sp-tour-layer">
      <div aria-hidden="true" className="sp-tour-spotlight" style={rect ? { left: rect.left, top: rect.top, width: rect.width, height: rect.height } : undefined} />
      <div aria-describedby={endingWithHelp ? 'sp-tour-body sp-tour-help-mode' : 'sp-tour-body'} aria-labelledby="sp-tour-title" className="sp-tour-card" ref={card} role="dialog" tabIndex={-1}>
        <div className="sp-tour-heading">
          {gem && <GemGuide step={step.id} />}
          <p aria-live="polite" className="sp-tour-kicker">{gem && 'Sparrow guide · '}Step {position + 1} of {shownSteps.length}</p>
        </div>
        <h2 id="sp-tour-title">{copy.title}</h2>
        <p id="sp-tour-body" role={loading ? 'status' : undefined}>{loading ? 'Loading…' : copy.body}</p>
        {endingWithHelp && <p id="sp-tour-help-mode">{helpModeClosing}</p>}
        <div aria-hidden="true" className="sp-tour-dots">
          {shownSteps.map((item) => <i className={item.id === step.id ? 'current' : undefined} key={item.id} />)}
        </div>
        <div className="sp-tour-actions">
          {index > 0 && <Button onClick={() => move(index - 1, -1)}>Back</Button>}
          <Button onClick={last ? () => { skipped.current.clear(); move(0, 1) } : onFinish}>{last ? 'Replay' : 'Skip tour'}</Button>
          {endingWithHelp && <Button onClick={() => finish(false)}>Turn off and finish</Button>}
          <Button data-tour-next disabled={loading || (missing && step.conditional)} onClick={forward} variant="pri">{last ? 'Done' : missing ? 'Skip step' : 'Next'}</Button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
