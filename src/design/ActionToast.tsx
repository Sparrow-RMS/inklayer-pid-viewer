import { useEffect, useRef, useState } from 'react'

const LIFETIME_MS = 10000 // the same 10 s as the bar's animation in components.css
const SWIPE_DELAY_MS = { accepted: 700, expired: 250 }

interface Props {
  title: string
  text: string
  actionLabel: string
  /** Shown instead of `title` / `actionLabel` once the button was clicked. */
  doneTitle: string
  doneLabel: string
  /** Return false when nothing was started: the toast then just closes, without claiming `doneLabel`. */
  onAction: () => boolean
  /** After the swipe-away; the caller unmounts the toast. */
  onClose: () => void
}

/** Top-right card with one button. Click: green and inactive. 10 s without a click: grey and inactive. Either way it then swipes away. */
export default function ActionToast({ title, text, actionLabel, doneTitle, doneLabel, onAction, onClose }: Props) {
  const [state, setState] = useState<'open' | 'accepted' | 'expired'>('open')
  const [leaving, setLeaving] = useState(false)
  const holds = useRef(0) // hover and focus each hold the timer
  const left = useRef(LIFETIME_MS)
  const since = useRef(0)
  const timer = useRef(0)
  // A JS timer (not the bar's animationend) so a test can fast-forward it; hover and focus pause both.
  const start = () => {
    since.current = Date.now()
    timer.current = window.setTimeout(() => setState('expired'), left.current)
  }
  const pause = () => {
    window.clearTimeout(timer.current)
    left.current -= Date.now() - since.current
  }
  const hold = (by: 1 | -1) => {
    if (state !== 'open') return
    holds.current = Math.max(0, holds.current + by)
    if (by === 1 && holds.current === 1) pause()
    if (by === -1 && holds.current === 0) start()
  }
  useEffect(() => {
    if (state === 'open') {
      start()
      return () => window.clearTimeout(timer.current)
    }
    const swipe = window.setTimeout(() => setLeaving(true), SWIPE_DELAY_MS[state])
    return () => window.clearTimeout(swipe)
  }, [state])

  return (
    <div
      className={`ds-action-toast${leaving ? ' is-out' : ''}`}
      role="status"
      data-state={state}
      onMouseEnter={() => hold(1)}
      onMouseLeave={() => hold(-1)}
      onFocus={() => hold(1)}
      onBlur={() => hold(-1)}
      onAnimationEnd={(e) => e.target === e.currentTarget && leaving && onClose()}
    >
      <h4>{state === 'accepted' ? doneTitle : title}</h4>
      <p>{text}</p>
      <button
        type="button"
        className="ds-btn ds-btn--primary"
        disabled={state !== 'open'}
        onClick={() => {
          if (!onAction()) return onClose()
          setState('accepted')
        }}
      >
        {state === 'accepted' ? doneLabel : actionLabel}
      </button>
      <div className="ds-action-toast-bar" />
    </div>
  )
}
