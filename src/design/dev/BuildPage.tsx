// Dev-only: open /dev-build.html on `npm run dev`. The 3D build animation on a SIMULATED run: no agent, no network, nothing paid.
// Not in the production build, nothing imports it.
import { useEffect, useRef, useState } from 'react'
import { Button } from '..'
import BuildAnimation, { type StageIndex } from '../../components/BuildAnimation/BuildAnimation'
import { caption, NOMINAL_S } from '../../components/BuildAnimation/progressModel'

const SPEEDS = [1, 6, 20]
const btn = { minHeight: 44 } // touch target

export default function BuildPage() {
  const [, bump] = useState(0)
  const sim = useRef({ t: 0, playing: true, speed: 1, slow: false, nosig: false, reduced: window.matchMedia('(prefers-reduced-motion: reduce)').matches, failed: false, failStage: 0 as StageIndex })
  const s = sim.current
  const [ms, setMs] = useState<{ dialog: string; banner: string }>({ dialog: '-', banner: '-' })

  // The simulated clock; one re-render per frame is fine for a dev page.
  useEffect(() => {
    let raf = 0, last = performance.now()
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick)
      const dt = Math.min(0.1, (now - last) / 1000); last = now
      if (s.playing && !s.failed) s.t = Math.min(s.t + dt * s.speed, total())
      bump((n) => n + 1)
    }
    raf = requestAnimationFrame(tick)
    const id = window.setInterval(() => {
      const q = (v: string) => document.querySelector<HTMLCanvasElement>(`[data-variant="${v}"] canvas`)?.dataset.drawMs ?? '-'
      setMs({ dialog: q('dialog'), banner: q('banner') })
    }, 500)
    return () => { cancelAnimationFrame(raf); clearInterval(id) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const dur = () => NOMINAL_S.map((d, i) => (i === 3 && s.slow ? 42 : d))
  const total = () => dur().reduce((a, b) => a + b, 0)
  const startOf = (i: number) => dur().slice(0, i).reduce((a, b) => a + b, 0)
  let at: number = 5
  for (let i = 0; i < 5; i++) if (s.t < startOf(i + 1)) { at = i; break }
  const done = at === 5
  const status = s.failed ? 'failed' : done ? 'done' : 'running'
  const stage = s.nosig || done ? null : (at as StageIndex)
  const failedStage = s.failed ? s.failStage : undefined
  const props = {
    status, stage, failedStage, reducedMotion: s.reduced, timeScale: s.speed,
    stageElapsedMs: stage === null ? undefined : (s.t - startOf(stage)) * 1000,
    startedAt: Date.now() - s.t * 1000,
  } as const
  const cap = caption(status, stage, failedStage)

  const set = (patch: Partial<typeof s>) => { Object.assign(s, patch) }
  const jump = (i: number) => set({ failed: false, t: s.nosig ? NOMINAL_S.slice(0, i).reduce((a, b) => a + b, 0) : startOf(i), playing: true })

  return (
    <div style={{ padding: 24, font: '14px/1.45 var(--font-ui)', color: 'var(--ink)' }}>
      <h2 style={{ font: '600 16px var(--disp)' }}>3D build animation: simulated run (no agent, nothing paid)</h2>
      <p>Pre-complete. Dialog box 450 x 300, banner box 560 x 176. Controls mirror the five-directions page.</p>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, margin: '12px 0' }}>
        <Button style={btn} onClick={() => set({ playing: !s.playing })}>{s.playing ? 'Pause' : 'Play'}</Button>
        <Button style={btn} onClick={() => set({ t: 0, failed: false, playing: true })}>Restart</Button>
        {SPEEDS.map((v) => <Button key={v} style={btn} aria-pressed={s.speed === v} onClick={() => set({ speed: v })}>{v}x</Button>)}
        {NOMINAL_S.map((_, i) => <Button key={i} style={btn} onClick={() => jump(i)}>Stage {i + 1}</Button>)}
        <Button style={btn} onClick={() => !s.failed && !done && set({ failed: true, failStage: Math.min(4, at) as StageIndex })}>Fail</Button>
        <Button style={btn} aria-pressed={s.slow} onClick={() => set({ slow: !s.slow })}>Make Piping slow (42 s)</Button>
        <Button style={btn} aria-pressed={s.nosig} onClick={() => set({ nosig: !s.nosig })}>No stage signal</Button>
        <Button style={btn} aria-pressed={s.reduced} onClick={() => set({ reduced: !s.reduced })}>Reduced motion</Button>
      </div>
      <p>Sim time {s.t.toFixed(1)} s of {total()} s{props.stage === null && status === 'running' ? ' · stage not reported: pacing on time' : ''}. Draw time per frame (average): dialog {ms.dialog} ms, banner {ms.banner} ms.</p>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 24, alignItems: 'flex-start' }}>
        <figure style={{ margin: 0 }}>
          <div style={{ width: 450, height: 300 }}><BuildAnimation variant="dialog" {...props} /></div>
          <figcaption style={{ marginTop: 6, color: status === 'failed' ? '#B4541A' : 'var(--mut)' }}>{cap}</figcaption>
        </figure>
        <figure style={{ margin: 0 }}>
          <div style={{ width: 560, height: 176 }}><BuildAnimation variant="banner" {...props} /></div>
          <figcaption style={{ marginTop: 6, color: status === 'failed' ? '#B4541A' : 'var(--mut)' }}>{cap}</figcaption>
        </figure>
      </div>
    </div>
  )
}
