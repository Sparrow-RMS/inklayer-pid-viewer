/** Chevron positions along a polyline: every `gap` from `gap / 2`, none within 20 of the end. `angle` is the leg's direction in degrees. */
export function chevronPoints(route: [number, number][], gap: number): { x: number; y: number; angle: number }[] {
  const legs = route.slice(1).map(([x2, y2], i) => {
    const [x1, y1] = route[i]
    return { x1, y1, dx: x2 - x1, dy: y2 - y1, length: Math.hypot(x2 - x1, y2 - y1) }
  })
  const total = legs.reduce((sum, leg) => sum + leg.length, 0)
  const out: { x: number; y: number; angle: number }[] = []
  if (total < 40) return out
  let start = 0 // distance along the route where the current leg begins
  for (const leg of legs) {
    // First chevron at or after this leg's start: gap/2 + k * gap along the whole route.
    let d = start <= gap / 2 ? gap / 2 : gap / 2 + Math.ceil((start - gap / 2) / gap) * gap
    for (; d < start + leg.length && d < total - 20; d += gap) {
      const t = (d - start) / leg.length
      out.push({ x: leg.x1 + leg.dx * t, y: leg.y1 + leg.dy * t, angle: (Math.atan2(leg.dy, leg.dx) * 180) / Math.PI })
    }
    start += leg.length
  }
  return out
}
