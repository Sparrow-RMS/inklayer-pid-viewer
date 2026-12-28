// A tiny orthographic camera (yaw, pitch, scale, centre). project() writes into `out`, so the draw loop allocates nothing.

export interface Cam { cY: number; sY: number; cP: number; sP: number; s: number; cx: number; cy: number }

export function makeCam(yaw: number, pitch: number, s: number, cx: number, cy: number): Cam {
  return { cY: Math.cos(yaw), sY: Math.sin(yaw), cP: Math.cos(pitch), sP: Math.sin(pitch), s, cx, cy }
}

/** out = [screen x, screen y, depth]. */
export function project(c: Cam, x: number, y: number, z: number, out: Float32Array | number[]) {
  const x1 = x * c.cY - z * c.sY
  const z1 = x * c.sY + z * c.cY
  out[0] = c.cx + x1 * c.s
  out[1] = c.cy - (y * c.cP + z1 * c.sP) * c.s
  out[2] = z1 * c.cP - y * c.sP
}

export interface Fit { s: number; cx: number; cy: number }

/** The scale and centre that fit every point (flat x,y,z triples) in w x h with the given margin,
 *  also at the ends of the orbit (yaw +- swing), so the slow turn never clips. */
export function fitCam(yaw: number, swing: number, pitch: number, pts: ArrayLike<number>, w: number, h: number, pad: number): Fit {
  let a = 1e9, b = -1e9, d = 1e9, e = -1e9
  const o = [0, 0, 0]
  for (const dy of [-swing, -swing / 2, 0, swing / 2, swing]) {
    const c = makeCam(yaw + dy, pitch, 1, 0, 0)
    for (let i = 0; i < pts.length; i += 3) {
      project(c, pts[i], pts[i + 1], pts[i + 2], o)
      if (o[0] < a) a = o[0]
      if (o[0] > b) b = o[0]
      if (o[1] < d) d = o[1]
      if (o[1] > e) e = o[1]
    }
  }
  const s = Math.min((w - 2 * pad) / (b - a), (h - 2 * pad) / (e - d))
  return { s, cx: w / 2 - ((a + b) / 2) * s, cy: h / 2 - ((d + e) / 2) * s }
}
