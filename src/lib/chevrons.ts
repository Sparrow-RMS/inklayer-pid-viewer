/**
 * Where to put flow arrows along a route: evenly spaced, about `gap` apart, each centred in
 * its share of the route so a short route gets one arrow in its middle. None on a route shorter
 * than `minLength` (a stub between two symbols), so a node made of many short pieces is not
 * covered in arrows. Angles are in degrees, along the leg the arrow sits on.
 */
export function arrowMarks(route: [number, number][], gap: number, minLength: number): { x: number; y: number; angle: number }[] {
  const legs = route.slice(1).map(([x2, y2], i) => {
    const [x1, y1] = route[i]
    return { x1, y1, dx: x2 - x1, dy: y2 - y1, length: Math.hypot(x2 - x1, y2 - y1) }
  })
  const total = legs.reduce((sum, leg) => sum + leg.length, 0)
  if (total < minLength || total === 0) return []
  const count = Math.max(1, Math.round(total / gap))
  const out: { x: number; y: number; angle: number }[] = []
  let k = 0
  let start = 0 // distance along the route where the current leg begins
  for (const leg of legs) {
    for (; k < count; k++) {
      const d = ((k + 0.5) * total) / count
      if (d > start + leg.length) break
      const t = leg.length ? (d - start) / leg.length : 0
      out.push({ x: leg.x1 + leg.dx * t, y: leg.y1 + leg.dy * t, angle: (Math.atan2(leg.dy, leg.dx) * 180) / Math.PI })
    }
    start += leg.length
  }
  return out
}
