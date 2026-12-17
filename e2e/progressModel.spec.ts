import { expect, test } from '@playwright/test'
import { CAP, chase, DONE, hold, locate, targets, type StageIndex } from '../src/components/BuildAnimation/progressModel'

// Pure functions, no browser: the 3D build animation never runs ahead of the build.
const DT = 1 / 30

/** Runs the chase for `seconds`; the stage and its elapsed time come from `at(t)`. Returns every state of P. */
function run(P: number[], seconds: number, at: (t: number) => { cur: number; el: number }) {
  const states: number[][] = []
  for (let t = 0; t < seconds; t += DT) {
    const { cur, el } = at(t)
    chase(P, targets(cur, el), cur, DT)
    states.push(P.slice())
  }
  return states
}

test('hold is the reference curve', () => {
  expect(hold(0, 6)).toBe(0)
  expect(hold(6, 6)).toBeCloseTo(0.85, 5)
  expect(hold(3, 6)).toBeCloseTo(0.85 * (1 - 0.25), 5)
  expect(hold(10000, 6)).toBeCloseTo(0.88, 3) // the reference creeps past 85%: targets() caps it
})

test('a running stage stops at 85% after a long stall; earlier zones fill, later ones stay empty; nothing goes down', () => {
  const states = run([0, 0, 0, 0, 0], 600, (t) => ({ cur: 3, el: t }))
  expect(Math.max(...states.map((P) => P[3]))).toBeLessThanOrEqual(CAP)
  const last = states[states.length - 1]
  expect(last[3]).toBeGreaterThan(CAP - 0.01)
  expect(last.slice(0, 3).every((v) => v > 0.99)).toBe(true)
  expect(last[4]).toBe(0)
  expect(states.every((P, i) => i === 0 || P.every((v, z) => v >= states[i - 1][z]))).toBe(true)
})

test('a stage reaches 100% only once the build moves past it', () => {
  const P = [1, 1, 1, 0.85, 0]
  run(P, 5, () => ({ cur: 4, el: 0 }))
  expect(P[3]).toBeGreaterThan(0.99)
  expect(P[4]).toBeLessThanOrEqual(CAP)
})

test('time-paced: the last stage never passes 85% until the build is done', () => {
  const at = (t: number) => locate({ status: 'running', stage: null, sinceStartS: 1000 + t, stageS: 0 }) // far past the nominal 40 s
  expect(at(0).cur).toBe(4)
  const states = run([0, 0, 0, 0, 0], 300, at)
  expect(Math.max(...states.map((P) => P[4]))).toBeLessThanOrEqual(CAP)
  const done = locate({ status: 'done', stage: null, sinceStartS: 3, stageS: 0 })
  expect(done.cur).toBe(DONE)
  const P = states[states.length - 1]
  run(P, 6, () => done)
  expect(P.every((v) => v > 0.99)).toBe(true)
  // and early on it follows the schedule: 10 s in is stage 2 (index 1)
  expect(locate({ status: 'running', stage: null, sinceStartS: 10, stageS: 0 }).cur).toBe(1)
})

test('a late start catches up smoothly: no zone jumps more than 10% in one frame', () => {
  const states = run([0, 0, 0, 0, 0], 8, () => ({ cur: 3 as StageIndex, el: 30 }))
  let worst = 0
  let prev = [0, 0, 0, 0, 0]
  for (const P of states) { for (let z = 0; z < 5; z++) worst = Math.max(worst, P[z] - prev[z]); prev = P }
  expect(worst).toBeLessThan(0.1)
  expect(prev[0]).toBeGreaterThan(0.99)
})
