// The honest-progress model of the 3D build animation: pure, no DOM. Five stage zones, each with a progress P[i] in 0..1.
// A running stage builds toward CAP and waits there; it reaches 1 only once the build has moved past it.

export type BuildStatus = 'running' | 'done' | 'failed'
export type StageIndex = 0 | 1 | 2 | 3 | 4

export const STAGE_NAMES = ['Planning', 'Tanks', 'Columns', 'Piping', 'Finishing'] as const
export const STAGE_DESC = ['Reading the drawing and planning the layout', 'Raising the vessels and tanks', 'Columns, ladders and platforms', 'Pipe racks, lines and pumps', 'Labels, legend and controls'] as const
/** Nominal seconds per stage: only the pace of the curve, never a promise of when a stage ends. */
export const NOMINAL_S = [6, 9, 8, 12, 5] as const
/** A running stage never shows more than this. */
export const CAP = 0.85
/** `cur` value once the build is done. */
export const DONE = 5

const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v))

/** The reference curve: eases toward 85% over the nominal time, then creeps on slowly. Callers cap it with CAP. */
export function hold(elapsedS: number, nominalS: number) {
  const x = clamp(elapsedS / nominalS)
  let v = 0.85 * (1 - (1 - x) * (1 - x))
  if (elapsedS > nominalS) v += 0.03 * (1 - Math.exp(-(elapsedS - nominalS) / 25))
  return v
}

export interface Where {
  status: BuildStatus
  /** The stage the build reports, or null when it reports none (time-paced). */
  stage: StageIndex | null
  failedStage?: StageIndex
  /** Seconds since the build started (time-paced mode). */
  sinceStartS: number
  /** Seconds in the reported stage. */
  stageS: number
}

/** The stage under way (0..4, DONE when finished) and the seconds spent in it. */
export function locate(w: Where): { cur: number; el: number } {
  if (w.status === 'done') return { cur: DONE, el: 0 }
  if (w.stage !== null) return { cur: w.stage, el: w.stageS }
  // Time-paced: follow the nominal schedule, and stay in the last stage until the build says done.
  let start = 0
  for (let i = 0; i < 5; i++) {
    if (w.sinceStartS < start + NOMINAL_S[i] || i === 4) return { cur: i, el: Math.max(0, w.sinceStartS - start) }
    start += NOMINAL_S[i]
  }
  return { cur: 4, el: 0 }
}

/** Where each zone is heading: done zones 1, the running one on the capped curve, the rest 0. */
export function targets(cur: number, el: number, out: number[] = [0, 0, 0, 0, 0]) {
  for (let i = 0; i < 5; i++) out[i] = cur === DONE || i < cur ? 1 : i === cur ? Math.min(CAP, hold(el, NOMINAL_S[i])) : 0
  return out
}

/** Moves P toward the targets, smoothly (exponential chase). Never goes down, so revealed points stay. */
export function chase(P: number[], tg: number[], cur: number, dt: number) {
  for (let i = 0; i < 5; i++) {
    const tau = i === cur ? 0.35 : 0.5
    if (tg[i] > P[i]) P[i] += (tg[i] - P[i]) * (1 - Math.exp(-dt / tau))
  }
}

/** One still frame per stage (reduced motion): earlier zones whole, the current one partly. */
export function stillP(cur: number) {
  return [0, 1, 2, 3, 4].map((i) => (cur === DONE || i < cur ? 1 : i === cur ? 0.6 : 0))
}

/** The line under the animation. */
export function caption(status: BuildStatus, stage: StageIndex | null, failedStage?: StageIndex) {
  if (status === 'done') return '3D model ready'
  if (status === 'failed') return failedStage === undefined ? 'Build stopped' : `Build stopped at ${STAGE_NAMES[failedStage]}`
  return stage === null ? 'Building the 3D model' : `Stage ${stage + 1} of 5 · ${STAGE_NAMES[stage]}: ${STAGE_DESC[stage][0].toLowerCase()}${STAGE_DESC[stage].slice(1)}`
}
