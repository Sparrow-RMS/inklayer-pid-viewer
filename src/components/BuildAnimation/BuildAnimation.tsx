import { useEffect, useLayoutEffect, useRef } from 'react'
import { useMediaQuery } from '../../lib/useMediaQuery'
import { FIT_POINTS, makeRenderer, SWING, VIEW, type Variant } from './pointCloud'
import { caption, chase, DONE, locate, NOMINAL_S, STAGE_NAMES, stillP, targets, type BuildStatus, type StageIndex } from './progressModel'
import { fitCam, type Fit } from './projector'
import './BuildAnimation.css'

export type { BuildStatus, StageIndex }

export interface BuildAnimationProps {
  /** Scene composition for a 450x300 box (dialog) or a 560x176 box (banner). */
  variant: Variant
  status: BuildStatus
  /** The stage the build reports; null = it reports none, and the animation paces on time from startedAt. */
  stage: StageIndex | null
  /** Seconds-in-stage, when the caller knows it (else counted from when the stage was first seen). */
  stageElapsedMs?: number
  /** ms epoch of the build start, for time-paced mode. */
  startedAt?: number
  /** Shown in amber when status is 'failed'. */
  failedStage?: StageIndex
  /** Default: the user's prefers-reduced-motion setting. */
  reducedMotion?: boolean
  /** Dev harness only: runs the animation clock faster (the 6x and 20x test speeds). */
  timeScale?: number
  className?: string
}

const FRAME_MS = 30 // 30 fps cap
const PAD = 14
const DONE_DRAW_S = 1.8

interface Ctl { redraw: () => void; sync: () => void }

/** The 3D build as a laser sweep that scans a generic site into points. Fills its parent box. */
export default function BuildAnimation(props: BuildAnimationProps) {
  const { variant, status, stage, failedStage } = props
  const systemReduced = useMediaQuery('(prefers-reduced-motion: reduce)')
  const reduced = props.reducedMotion ?? systemReduced
  const wrap = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const live = useRef({ props, reduced })
  const ctl = useRef<Ctl | null>(null)
  useLayoutEffect(() => { live.current = { props, reduced } })

  useEffect(() => {
    const cv = canvas.current!, box = wrap.current!
    const ctx = cv.getContext('2d')
    if (!ctx) return
    const render = makeRenderer()
    const st = {
      w: 0, h: 0, lite: false, fit: null as Fit | null, fitKey: '',
      P: [0, 0, 0, 0, 0], tg: [0, 0, 0, 0, 0], clock: 0, doneAt: null as number | null,
      cur: 0, prevStatus: '' as string, failStage: -1,
      stageAt: 0, stageSeen: -2 as number, mountAt: Date.now(),
      draws: 0, armed: false, ms: 0, raf: 0, lastTs: 0, visible: !document.hidden, inView: true,
    }

    // Where the build is now: its stage and the seconds spent in it.
    const where = () => {
      const { props: p } = live.current
      const now = Date.now()
      const s = p.stage ?? -1
      if (s !== st.stageSeen) { st.stageSeen = s; st.stageAt = s === 0 && p.startedAt ? p.startedAt : now }
      return locate({ status: p.status, stage: p.stage, failedStage: p.failedStage, sinceStartS: (now - (p.startedAt ?? st.mountAt)) / 1000, stageS: (p.stageElapsedMs ?? now - st.stageAt) / 1000 })
    }

    // The first frame: a build already done shows settled, one already failed shows where it stopped, a running one starts empty.
    const reset = (p: BuildAnimationProps) => {
      const loc = where()
      st.P = [0, 0, 0, 0, 0]; st.doneAt = null; st.failStage = -1; st.cur = loc.cur
      if (p.status === 'done') { st.P = [1, 1, 1, 1, 1]; st.doneAt = -DONE_DRAW_S }
      else if (p.status === 'failed') { st.failStage = p.failedStage ?? Math.min(4, loc.cur); st.P = targets(st.failStage, NOMINAL_S[st.failStage] / 2) }
    }
    reset(live.current.props)
    st.prevStatus = live.current.props.status

    const step = (dt: number) => {
      const { props: p } = live.current
      const loc = where()
      // A new run in the same box (status back to running, or an earlier stage): start the cloud over.
      if ((p.status === 'running' && st.prevStatus !== 'running' && st.prevStatus !== '') || (p.status === 'running' && loc.cur < st.cur)) { reset(p); st.clock = 0 }
      st.prevStatus = p.status
      st.clock += dt
      if (p.status === 'failed') {
        if (st.failStage < 0) st.failStage = p.failedStage ?? Math.min(4, st.cur)
        return
      }
      st.failStage = -1
      st.cur = loc.cur
      chase(st.P, targets(loc.cur, loc.el, st.tg), loc.cur, dt)
      if (loc.cur === DONE && st.doneAt === null) st.doneAt = st.clock
      if (loc.cur < DONE) st.doneAt = null
    }

    const draw = () => {
      const { props: p, reduced: still } = live.current
      if (!st.w) return
      const key = `${p.variant}${st.w}x${st.h}${still}`
      if (st.fitKey !== key) { st.fitKey = key; st.fit = fitCam(VIEW[p.variant].yaw, still ? 0 : SWING, VIEW[p.variant].pitch, FIT_POINTS, st.w, st.h, PAD) }
      const cur = p.status === 'failed' ? Math.max(0, st.failStage) : st.cur
      const done = p.status === 'done'
      const t0 = performance.now()
      render(ctx, st.w, st.h, p.variant, st.fit!, {
        P: still ? stillP(cur) : st.P, cur, failed: p.status === 'failed', reduced: still, clock: still ? 0 : st.clock,
        D: done ? (still || st.doneAt === null ? 1 : Math.min(1, Math.max(0, (st.clock - st.doneAt) / DONE_DRAW_S))) : 0,
      }, st.lite)
      st.ms = st.ms ? st.ms * 0.9 + (performance.now() - t0) * 0.1 : performance.now() - t0
      cv.dataset.draws = String(++st.draws)
      cv.dataset.drawMs = st.ms.toFixed(1)
    }

    const tick = (ts: number) => {
      st.raf = requestAnimationFrame(tick)
      if (ts - st.lastTs < FRAME_MS) return
      const dt = st.lastTs ? Math.min(0.1, (ts - st.lastTs) / 1000) : 0 // a long gap (tab hidden) never jumps the cloud
      st.lastTs = ts
      step(dt * (live.current.props.timeScale ?? 1))
      draw()
    }

    // Motion on: a loop while the tab is visible and the box is on screen. Reduced motion: no loop, one still frame per change.
    const sync = () => {
      const run = !live.current.reduced && st.visible && st.inView
      if (run && !st.raf) { st.lastTs = 0; st.raf = requestAnimationFrame(tick) }
      else if (!run && st.raf) { cancelAnimationFrame(st.raf); st.raf = 0 }
    }
    const redraw = () => { st.armed = true; step(0); draw() }
    ctl.current = { redraw, sync }

    const size = () => {
      const w = Math.floor(box.clientWidth), h = Math.floor(box.clientHeight)
      if (!w || !h || (w === st.w && h === st.h)) return
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      st.w = w; st.h = h; st.fitKey = ''
      st.lite = navigator.maxTouchPoints > 0 || w < 400 // about 1,500 points on iPad and small boxes
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      if (!st.raf && st.armed) draw() // a running loop redraws by itself
    }
    const ro = new ResizeObserver(size)
    ro.observe(box)
    const io = new IntersectionObserver((e) => { st.inView = e[e.length - 1].isIntersecting; sync() })
    io.observe(box)
    const vis = () => { st.visible = !document.hidden; sync() }
    document.addEventListener('visibilitychange', vis)
    size()

    return () => {
      ctl.current = null
      cancelAnimationFrame(st.raf)
      ro.disconnect(); io.disconnect()
      document.removeEventListener('visibilitychange', vis)
    }
  }, [])

  // Motion on or off, or the build moved on: start or stop the loop; with reduced motion, draw the still frame once.
  useEffect(() => {
    if (reduced) { ctl.current?.sync(); ctl.current?.redraw() } else ctl.current?.sync()
  }, [reduced, status, stage, failedStage, variant])

  return (
    <div className={`ba${props.className ? ` ${props.className}` : ''}`} ref={wrap} data-variant={variant} data-status={status}>
      <canvas aria-label={status === 'running' ? (stage === null ? 'Building the 3D model' : `Building the 3D model, stage ${stage + 1} of 5, ${STAGE_NAMES[stage]}`) : caption(status, stage, failedStage)} className="ba-canvas" ref={canvas} role="img" />
    </div>
  )
}
