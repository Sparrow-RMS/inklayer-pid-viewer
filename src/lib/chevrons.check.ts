// Self-check for arrowMarks (no frontend test runner yet):
//   node --experimental-strip-types src/lib/chevrons.check.ts
import { arrowMarks } from './chevrons.ts'

const round = (c: { x: number; y: number; angle: number }[]) => c.map(({ x, y, angle }) => [Math.round(x), Math.round(y), Math.round(angle)])

const cases: [string, unknown, unknown][] = [
  ['300 long horizontal, gap 100: three arrows, each centred in its third', round(arrowMarks([[0, 0], [300, 0]], 100, 40)), [[50, 0, 0], [150, 0, 0], [250, 0, 0]]],
  ['a route a little longer than the minimum gets one arrow in its middle', round(arrowMarks([[0, 0], [60, 0]], 100, 40)), [[30, 0, 0]]],
  // 100 right then 100 down (200 long): arrows at 50 (first leg) and 150 along the route (second leg, pointing down).
  ['L-shaped route turns the angle by 90 degrees', round(arrowMarks([[0, 0], [100, 0], [100, 100]], 100, 40)), [[50, 0, 0], [100, 50, 90]]],
  ['a stub shorter than the minimum gets none', arrowMarks([[0, 0], [30, 0]], 100, 40), []],
  ['a single point gives none', arrowMarks([[5, 5]], 100, 40), []],
  ['spacing is sparse: 1000 long at gap 400 gives 2 or 3, never one per 100', arrowMarks([[0, 0], [1000, 0]], 400, 40).length, 3],
]
for (const [name, got, want] of cases) {
  if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`)
  console.log(`ok - ${name}`)
}
