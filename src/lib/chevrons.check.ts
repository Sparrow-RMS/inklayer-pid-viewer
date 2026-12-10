// Self-check for chevronPoints (no frontend test runner yet):
//   node --experimental-strip-types src/lib/chevrons.check.ts
import { chevronPoints } from './chevrons.ts'

const round = (c: { x: number; y: number; angle: number }[]) => c.map(({ x, y, angle }) => [Math.round(x), Math.round(y), Math.round(angle)])

const cases: [string, unknown, unknown][] = [
  ['300 long horizontal, gap 100: x=50,150,250 at angle 0', round(chevronPoints([[0, 0], [300, 0]], 100)), [[50, 0, 0], [150, 0, 0], [250, 0, 0]]],
  // 100 right then 100 down (200 long): chevrons at 50 (first leg) and 150 along the route (second leg); 250 is past the end.
  ['L-shaped route turns the angle by 90 degrees', round(chevronPoints([[0, 0], [100, 0], [100, 100]], 100)), [[50, 0, 0], [100, 50, 90]]],
  ['a route shorter than 40 gives none', chevronPoints([[0, 0], [30, 0]], 100), []],
  ['a single point gives none', chevronPoints([[5, 5]], 100), []],
]
for (const [name, got, want] of cases) {
  if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`)
  console.log(`ok - ${name}`)
}
