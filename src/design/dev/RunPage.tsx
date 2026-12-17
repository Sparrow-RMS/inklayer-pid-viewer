// Dev-only review page for the run card: open /dev-run.html on `npm run dev`. Not in the production build, nothing imports it.
// Workflow data is the recorded fixture (e2e/fixtures/run-events.json); the Harness steps are SAMPLE data, hand-written (no run, no network, no zoom).
import { useEffect, useState } from 'react'
import { Button } from '..'
import PipelineRunDialog, { type PipelineRun, type Plant3dProgress, type RunMode } from '../../components/PipelineRunDialog'
import type { HarnessView } from '../../components/HarnessBody'
import { SAMPLE_ITEMS } from './chatSample'
import { parseRunEvent, type RunEvent } from '../../lib/runModel'
import fixture from '../../../e2e/fixtures/run-events.json'
import samplePdf from './sample.pdf?url'
import { renderFirstPageThumb } from '../../lib/renderPdfPages'

const T0 = Date.now()
const workflowEvents = (n: number) => (fixture.events as unknown[]).slice(0, n).map((e, i) => parseRunEvent(e, T0 + 1000 * i)).filter((e): e is RunEvent => !!e)
const base = { open: true, startedAt: T0, consolidating: false, fileName: 'pid-sample.pdf', runId: 'sample-run' }

// SAMPLE steps: the chat sample's, plus a region name on one step. No zoom items are needed: the card shows regions as labels.
const ITEMS = SAMPLE_ITEMS

export default function RunPage() {
  const [mode, setMode] = useState<RunMode>('harness')
  const [count, setCount] = useState(6) // events (workflow) or items (harness) shown so far
  const [status, setStatus] = useState<HarnessView['status']>('running')
  const [total, setTotal] = useState<number | undefined>()
  const [cost, setCost] = useState(false)
  const [open, setOpen] = useState(true)
  const [play, setPlay] = useState(false)
  const [preview, setPreview] = useState<string>()
  useEffect(() => { void fetch(samplePdf).then((r) => r.arrayBuffer()).then(renderFirstPageThumb).then(setPreview, () => {}) }, []) // the sample drawing under the map
  const [p3dState, setP3dState] = useState<'on' | 'off' | 'failed'>('on')
  const [simRun, setSimRun] = useState(0) // bump to start a simulated real-paced build: 130k characters over 6 minutes, played 4x faster
  useEffect(() => {
    if (!simRun) return
    setP3dState('on'); setP3dChars(0)
    const id = window.setInterval(() => setP3dChars((c) => (c === null ? c : Math.min(130000, c + 361 * 4 * 0.25))), 250)
    return () => clearInterval(id)
  }, [simRun])
  const [p3dChars, setP3dChars] = useState<number | null>(null) // forces a running build at this many characters (to see stages follow a jump)
  // SAMPLE 3D notes, written by hand: one more arrives with each workflow event, so the strip moves with the run.
  const NOTES = ['SAMPLE: reading the title block and sheet scale.', 'SAMPLE: placing the surge drum T-101 and its nozzles.', 'SAMPLE: routing the charge-pump header to P-101A/B.', 'SAMPLE: sizing the preheater E-201 from its duty note.', 'SAMPLE: adding the flare header and PSV.', 'SAMPLE: checking elevations against the notes.', 'SAMPLE: writing the scene file.']
  const max = mode === 'harness' ? ITEMS.length : fixture.events.length

  useEffect(() => {
    if (!play) return
    const id = window.setInterval(() => setCount((c) => { if (c >= max) { setPlay(false); return c } return c + 1 }), 900)
    return () => window.clearInterval(id)
  }, [play, max])

  const finished = status !== 'running'
  const harness: HarnessView = { items: ITEMS.slice(0, count), status, stepTotal: total, thinking: status === 'running' ? 'SAMPLE: comparing the feed line with the tank outlets…' : undefined, error: status === 'failed' ? 'SAMPLE: the run failed.' : undefined, ...(cost && finished ? { elapsedS: 74, costUsd: 0.42 } : {}) }
  const wfDone = count >= fixture.events.length
  const shown = Math.min(NOTES.length, Math.floor(count / 3))
  const p3d: Plant3dProgress | undefined = mode === 'workflow' && p3dState !== 'off'
    ? p3dState === 'failed' ? { status: 'failed', thoughts: NOTES.slice(0, 2), error: 'SAMPLE: the model call failed, the run itself is not affected.' }
      : p3dChars !== null ? { status: 'running', thoughts: NOTES.slice(0, 3), chars: p3dChars }
      : { status: shown >= NOTES.length ? 'done' : 'running', thoughts: NOTES.slice(0, shown), chars: shown ? shown * 1240 : undefined } : undefined
  const run: PipelineRun = mode === 'harness'
    ? { ...base, phase: 'running', events: [], finishedAt: finished ? T0 + 74000 : undefined }
    : { ...base, preview, phase: wfDone ? 'done' : 'running', events: workflowEvents(count), finishedAt: wfDone ? T0 + 9000 : undefined }

  return (
    <div style={{ padding: 24, font: '14px/1.45 var(--font-ui)', color: 'var(--ink)', maxWidth: 900 }}>
      <h2 style={{ font: '600 16px var(--disp)' }}>Run card: pre-complete, SAMPLE data, hand-written (Harness) / recorded fixture (Workflow)</h2>
      <p>One card for both runs. Close = minimise (the run goes on). The drawing is never touched. Use the controls, then check the card against the acceptance list in the report.</p>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
        <Button aria-pressed={mode === 'workflow'} onClick={() => { setMode('workflow'); setCount(6) }}>Workflow run</Button>
        <Button aria-pressed={mode === 'harness'} onClick={() => { setMode('harness'); setCount(6); setStatus('running') }}>Harness run (paid)</Button>
        <Button onClick={() => setPlay(!play)}>{play ? 'Pause' : 'Play'} the events</Button>
        <Button onClick={() => setCount(Math.min(max, count + 1))}>Next event</Button>
        <Button onClick={() => { setCount(max); if (mode === 'harness') setStatus('done') }}>Jump to done</Button>
        <Button onClick={() => { setCount(1); setStatus('running'); setPlay(false) }}>Restart</Button>
      </div>
      {mode === 'harness' && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
          {(['running', 'done', 'stopped', 'failed'] as const).map((s) => <Button key={s} aria-pressed={status === s} onClick={() => setStatus(s)}>Status: {s}</Button>)}
          <Button aria-pressed={total !== undefined} onClick={() => setTotal(total ? undefined : ITEMS.filter((i) => i.type === 'step').length + 2)}>Stream announces a step total: {total ? 'yes' : 'no'}</Button>
          <Button aria-pressed={cost} onClick={() => setCost(!cost)}>Stream has cost figures: {cost ? 'yes' : 'no'}</Button>
        </div>
      )}
      {/* Floats above the open card, so the 3D state can be switched while the card is showing. */}
      {mode === 'workflow' && <div style={{ position: 'fixed', right: 12, bottom: 12, zIndex: 1100, display: 'flex', flexDirection: 'column', gap: 8, padding: 10, background: '#fff', border: '1px solid var(--line)', borderRadius: 12, boxShadow: '0 6px 20px rgba(0,0,0,.2)' }}>{(['on', 'failed', 'off'] as const).map((s) => <Button key={s} aria-pressed={p3dState === s && p3dChars === null} onClick={() => { setP3dChars(null); setP3dState(s) }}>3D model: {s === 'on' ? 'building beside the run' : s}</Button>)}<Button onClick={() => setSimRun((n) => n + 1)}>3D: simulate a real build (4x)</Button><Button aria-pressed={p3dChars === 3000} onClick={() => { setP3dState('on'); setP3dChars(3000) }}>3D: 3k characters (stage 2)</Button><Button aria-pressed={p3dChars === 90000} onClick={() => { setP3dState('on'); setP3dChars(90000) }}>3D: jump to 90k (stage 5)</Button></div>}
      <Button variant="pri" onClick={() => setOpen(true)}>{run.phase === 'running' && status === 'running' ? 'Running… view progress' : 'Open the card'}</Button>
      {open && <PipelineRunDialog mode={mode} run={run} plant3d={p3d} harness={mode === 'harness' ? harness : undefined} onClose={() => setOpen(false)} />}
    </div>
  )
}
