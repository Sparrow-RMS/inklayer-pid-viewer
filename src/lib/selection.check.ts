// Self-check for entitiesInRect (no frontend test runner yet):
//   node --experimental-strip-types src/lib/selection.check.ts
import { entitiesInRect } from './selection.ts'
import type { Entity } from './reviewApi'

const entity = (id: string, bbox: Entity['bbox'], routes: Entity['routes'] = null): Entity =>
  ({ id, tag: null, category: null, type: null, bbox, routes })

const entities = [
  entity('box-inside', { x: 0.42, y: 0.42, width: 0.05, height: 0.05 }),
  entity('box-outside', { x: 0.8, y: 0.8, width: 0.05, height: 0.05 }),
  // A pipe that crosses the rect with both ends outside it, and no bbox.
  entity('pipe-crossing', null, [[{ x: 0.1, y: 0.45 }, { x: 0.9, y: 0.45 }]]),
  // A pipe that bends around the rect without touching it.
  entity('pipe-around', null, [[{ x: 0.3, y: 0.3 }, { x: 0.7, y: 0.3 }, { x: 0.7, y: 0.7 }]]),
]
const rect = { x: 0.4, y: 0.4, width: 0.2, height: 0.2 }

const cases: [string, string[], string[]][] = [
  ['bbox and crossing route hit, the rest miss', entitiesInRect(entities, rect), ['box-inside', 'pipe-crossing']],
  ['empty rect area far away hits nothing', entitiesInRect(entities, { x: 0, y: 0, width: 0.05, height: 0.05 }), []],
  ['rect touching only the bend corner hits the route', entitiesInRect(entities, { x: 0.69, y: 0.69, width: 0.05, height: 0.05 }), ['pipe-around']],
]
for (const [name, got, want] of cases) {
  if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`)
  console.log(`ok - ${name}`)
}
