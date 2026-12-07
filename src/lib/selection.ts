// Hit-testing for "Comment on selection": which entities a drawn rectangle touches.
// Everything is in page fractions (the units /entities uses).
import type { Box, Entity } from './reviewApi'

type Point = { x: number; y: number }

const overlaps = (a: Box, b: Box) =>
  a.x <= b.x + b.width && b.x <= a.x + a.width && a.y <= b.y + b.height && b.y <= a.y + a.height

/** Liang–Barsky clip: whether segment p→q touches rect r (a point when p equals q). */
function segmentHits(p: Point, q: Point, r: Box): boolean {
  const dx = q.x - p.x
  const dy = q.y - p.y
  let t0 = 0
  let t1 = 1
  for (const [d, e] of [[-dx, p.x - r.x], [dx, r.x + r.width - p.x], [-dy, p.y - r.y], [dy, r.y + r.height - p.y]]) {
    if (d === 0) {
      if (e < 0) return false
      continue
    }
    const t = e / d
    if (d < 0) t0 = Math.max(t0, t)
    else t1 = Math.min(t1, t)
    if (t0 > t1) return false
  }
  return true
}

/** Ids of the entities whose bbox, or any route segment, intersects `rect`. */
export function entitiesInRect(entities: Entity[], rect: Box): string[] {
  return entities
    .filter(
      (e) =>
        (e.bbox && overlaps(e.bbox, rect)) ||
        (e.routes ?? []).some((route) => route.some((p, i) => segmentHits(p, route[i + 1] ?? p, rect))),
    )
    .map((e) => e.id)
}
