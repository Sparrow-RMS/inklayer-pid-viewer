// Design B, "Point Cloud": a laser sweep scans a generic site into existence as points, one zone per build stage.
// The site is not the user's plant: nothing here comes from the drawing, and nothing reads as a tag.
import { DONE } from './progressModel'
import { makeCam, project, type Fit } from './projector'

const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v))
const lerp = (a: number, b: number, t: number) => a + (b - a) * t
const sm = (t: number) => { t = clamp(t); return t * t * (3 - 2 * t) }
function rng(seed: number) {
  return () => {
    seed |= 0
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
const rgba = (rgb: readonly [number, number, number], a: number) => `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})`

// Brand colours only, plus the failure amber (never red).
const ZONE_RGB = [[111, 207, 146], [86, 247, 116], [155, 249, 180], [230, 244, 236], [255, 255, 255]] as const
const WHITE = [255, 255, 255] as const
const AMBER = [240, 165, 59] as const // #F0A53B
const BEAM_EDGE = [180, 84, 26] as const // #B4541A
const LIME = [86, 247, 116] as const // #56F774
const TINT = [201, 234, 207] as const // #C9EACF

// ---------- the point set: built once per module ----------
const X: number[] = [], Y: number[] = [], Z: number[] = [], ZN: number[] = [], U: number[] = [], PH: number[] = [], SZ: number[] = []
;(function build() {
  const R = rng(11)
  const add = (zn: number, x: number, y: number, z: number, sz = 1) => {
    X.push(x); Y.push(y); Z.push(z); ZN.push(zn)
    U.push(clamp((x + 6.6) / 13.2 + (R() - 0.5) * 0.05, 0, 1.04)) // where along the sweep this point appears
    PH.push(R() * 6.28); SZ.push(sz)
  }
  // zone 0: survey grid + boundary
  for (let x = -6; x <= 6; x++) for (let z = -3; z <= 3; z++) add(0, x, 0, z, 0.9)
  for (let x = -6.2; x <= 6.21; x += 0.3) { add(0, x, 0, -3.7, 0.8); add(0, x, 0, 3.7, 0.8) }
  for (let z = -3.7; z <= 3.71; z += 0.3) { add(0, -6.2, 0, z, 0.8); add(0, 6.2, 0, z, 0.8) }
  // zone 1/2: vessels and columns (rings of points, a top disc)
  const cyl = (zn: number, cx: number, cz: number, r: number, h: number, step: number, n: number, sz: number) => {
    let j = 0
    for (let y = 0.02; y <= h + 0.01; y += step, j++) for (let k = 0; k < n; k++) { const a = ((k + (j % 2) * 0.5) / n) * 6.283; add(zn, cx + r * Math.cos(a), y, cz + r * Math.sin(a), sz) }
    const m = Math.ceil(n * 0.6)
    for (let k = 0; k < m; k++) { const a = (k / m) * 6.283; add(zn, cx + r * 0.55 * Math.cos(a), h, cz + r * 0.55 * Math.sin(a), sz) }
  }
  cyl(1, -4.2, -1.2, 1.2, 1.8, 0.25, 26, 1.2); cyl(1, -2.0, -2.0, 0.95, 1.4, 0.25, 20, 1.2)
  for (let x = -4.8; x <= -1.6; x += 0.26) for (let k = 0; k < 16; k++) { const a = (k / 16) * 6.283; add(1, x, 0.95 + 0.7 * Math.sin(a), 1.9 + 0.7 * Math.cos(a), 1.2) } // horizontal drum
  cyl(2, 1.0, -0.6, 0.55, 4.4, 0.3, 16, 1.2); cyl(2, 3.4, 0.9, 0.45, 3.6, 0.3, 14, 1.2)
  for (const py of [2.0, 3.0, 3.8]) for (let k = 0; k < 18; k++) { const a = (k / 18) * 6.283; add(2, 1.0 + 0.9 * Math.cos(a), py, -0.6 + 0.9 * Math.sin(a), 1) } // platform rings
  for (let y = 0.3; y < 3.6; y += 0.25) add(2, 3.4 - 0.5, y, 0.9 + 0.4, 0.9) // ladder dots
  // zone 3: pipe runs and pump boxes
  const pipe = (pts: number[][]) => {
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1]
      const m = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) / 0.14))
      for (let j = 0; j <= m; j++) { const t = j / m; add(3, lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t), 1.1) }
    }
  }
  pipe([[-4.2, 1.8, -1.2], [-4.2, 2.6, -1.2], [0.45, 2.6, -1.2], [0.45, 2.6, -0.6]])
  pipe([[-2.0, 1.4, -2.0], [-2.0, 3.0, -2.0], [2.95, 3.0, -2.0], [2.95, 3.0, 0.9]])
  pipe([[-3.2, 1.65, 1.9], [-3.2, 3.4, 1.9], [1.0, 3.4, 1.9], [1.0, 3.4, -0.05]])
  pipe([[3.4, 0.4, 1.35], [3.4, 0.4, 2.2], [4.5, 0.4, 2.2]])
  const box = (cx: number, cz: number, wx: number, hy: number, wz: number) => {
    const c = [[-1, -1], [1, -1], [1, 1], [-1, 1]]
    for (let i = 0; i < 4; i++) {
      const a = c[i], b = c[(i + 1) % 4]
      for (let j = 0; j <= 6; j++) { const t = j / 6; for (const y of [0, hy]) add(3, cx + (lerp(a[0], b[0], t) * wx) / 2, y + 0.02, cz + (lerp(a[1], b[1], t) * wz) / 2, 1.1) }
    }
    for (const [dx, dz] of c) for (let y = 0; y <= hy; y += 0.15) add(3, cx + (dx * wx) / 2, y, cz + (dz * wz) / 2, 1.1)
  }
  box(5.0, 2.2, 1.0, 0.55, 0.6); box(5.0, 3.2, 1.0, 0.55, 0.6)
  // zone 4: tag stems with BLANK label outlines, and a legend box
  const label = (x: number, y: number, z: number, base: number) => {
    for (let yy = base; yy < y; yy += 0.14) add(4, x, yy, z, 1.3)
    const w = 0.9, hh = 0.46
    for (let i = 0; i <= 8; i++) { const t = i / 8; add(4, x - w / 2 + w * t, y - hh / 2, z, 1.4); add(4, x - w / 2 + w * t, y + hh / 2, z, 1.4) }
    for (let i = 1; i < 4; i++) { const t = i / 4; add(4, x - w / 2, y - hh / 2 + hh * t, z, 1.4); add(4, x + w / 2, y - hh / 2 + hh * t, z, 1.4) }
  }
  label(-4.2, 3.7, -1.2, 1.8); label(-2.0, 4.2, -2.0, 3.0); label(1.0, 5.6, -0.6, 4.4); label(3.4, 4.8, 0.9, 3.6); label(5.0, 1.7, 2.7, 0.55); label(-3.2, 4.4, 1.9, 3.4)
  for (let i = 0; i <= 12; i++) { const t = i / 12; add(4, -5.9 + t * 1.9, 0, 2.9, 1.3); add(4, -5.9 + t * 1.9, 0, 3.8, 1.3) }
  for (let i = 0; i <= 6; i++) { const t = i / 6; add(4, -5.9, 0, 2.9 + t * 0.9, 1.3); add(4, -4.0, 0, 2.9 + t * 0.9, 1.3) }
  for (let i = 0; i < 7; i++) { add(4, -5.7 + i * 0.12, 0, 3.15, 1); add(4, -5.7 + i * 0.12, 0, 3.4, 1) }
})()

const N = X.length
const px = Float32Array.from(X), py = Float32Array.from(Y), pz = Float32Array.from(Z)
const zone = Uint8Array.from(ZN), pu = Float32Array.from(U), pph = Float32Array.from(PH), psz = Float32Array.from(SZ)
/** Every 4th point left out for touch devices and narrow boxes: about 1,500 points. Same set every time. */
const LITE = Uint16Array.from({ length: N }, (_, i) => i).filter((i) => i % 4 !== 3)

export const POINT_COUNT = N
export const LITE_POINT_COUNT = LITE.length

// ---------- the faint generic ground sheet: lines only, no text ----------
const BOX: number[][] = [[-6.6, 0, -4.2], [6.6, 0, -4.2], [6.6, 0, 4.2], [-6.6, 0, 4.2], [-6.6, 5.6, -4.2], [6.6, 5.6, -4.2], [6.6, 5.6, 4.2], [-6.6, 5.6, 4.2]]
const EDGES = [[4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7], [0, 1], [1, 2], [2, 3], [3, 0]]
interface Seg { p: number[]; style: string; lw: number; dash: number[] }
const NO_DASH: number[] = []
const seg = (p: number[], a: number, lw: number, dash = NO_DASH): Seg => ({ p, style: rgba(TINT, a), lw, dash })
const ring = (cx: number, cz: number, r: number) => Array.from({ length: 25 }, (_, i) => [cx + r * Math.cos((i / 24) * 6.283), cz + r * Math.sin((i / 24) * 6.283)]).flat()
const SHEET: Seg[] = [
  seg([-6.6, -4.2, 6.6, -4.2, 6.6, 4.2, -6.6, 4.2, -6.6, -4.2], 0.34, 1.4),
  seg([-6.3, -3.9, 6.3, -3.9, 6.3, 3.9, -6.3, 3.9, -6.3, -3.9], 0.2, 1),
  seg([2.9, 3.9, 2.9, 2.6, 6.3, 2.6], 0.26, 1), seg([4.6, 3.9, 4.6, 2.6], 0.2, 1),
  seg([-5.7, -3.3, -1.2, -3.3, -1.2, -2.7], 0.22, 2.4), seg([0.2, -3.3, 3.8, -3.3], 0.22, 2.4), seg([-1.0, -3.0, 3.0, -3.0], 0.16, 1, [4, 3]),
  seg(ring(1.3, -3.3, 0.32), 0.22, 1), seg(ring(2.1, -3.3, 0.32), 0.22, 1),
  ...[-3.4, -0.4].map((cx) => seg([cx - 0.12, -3.2, cx + 0.12, -3.4, cx + 0.12, -3.2, cx - 0.12, -3.4, cx - 0.12, -3.2], 0.24, 1)),
]
const SHEET_FILL = 'rgba(201,234,207,.045)'

export type Variant = 'dialog' | 'banner'
/** The scene composition for each box shape. */
export const VIEW = { dialog: { yaw: -0.56, pitch: 0.55, size: 1 }, banner: { yaw: -0.3, pitch: 0.18, size: 0.8 } } as const
/** The orbit, in radians either side of the resting angle (about 12 degrees). */
export const SWING = 0.22

/** Everything the camera must keep inside the box: all points, the sheet's corners, and the done-state outline. */
export const FIT_POINTS: number[] = (() => {
  const a: number[] = []
  for (let i = 0; i < N; i++) a.push(px[i], py[i], pz[i])
  for (const b of BOX) a.push(b[0], b[1] * 0.84, b[2])
  return a
})()

// ---------- drawing ----------
const LEVELS = 6
const LEVEL_A = [0.2, 0.36, 0.52, 0.68, 0.84, 1]
const COLOURS = [...ZONE_RGB, WHITE] // zone 0..4, then the sweep's hot edge
const FILL: string[] = COLOURS.flatMap((c) => LEVEL_A.map((a) => rgba(c, a)))
const FILL_AMBER = LEVEL_A.map((a) => rgba(AMBER, a))
const NB = COLOURS.length * LEVELS

export interface Draw {
  /** Progress of each zone, 0..1. */
  P: number[]
  /** The stage under way, DONE when finished. */
  cur: number
  /** 0..1, how far the done outline has drawn in. */
  D: number
  /** Seconds of animation time (orbit, pulse). */
  clock: number
  failed: boolean
  reduced: boolean
}

/** A renderer owns its scratch buffers, so a frame allocates only one gradient. */
export function makeRenderer() {
  const qx = new Float32Array(N), qy = new Float32Array(N), qs = new Float32Array(N)
  const qb = new Uint8Array(N), order = new Uint16Array(N)
  const cnt = new Int32Array(NB + 1)
  const tmp = new Float32Array(3)
  const o = new Float32Array(3)
  const o2 = new Float32Array(3)

  return function draw(ctx: CanvasRenderingContext2D, w: number, h: number, variant: Variant, F: Fit, S: Draw, lite: boolean) {
    ctx.clearRect(0, 0, w, h)
    const { yaw, pitch, size } = VIEW[variant]
    const { P, cur, failed, reduced } = S
    const done = cur === DONE
    const cam = makeCam(yaw + (reduced ? 0 : SWING * Math.sin(S.clock * 0.28)), pitch, F.s, F.cx, F.cy)
    const dimK = failed ? 0.5 : 1
    const pulse = !reduced && !failed

    // ground sheet
    ctx.save()
    ctx.lineJoin = 'round'
    ctx.beginPath()
    for (let i = 0; i < 4; i++) { project(cam, BOX[i][0], 0, BOX[i][2], o); if (i) ctx.lineTo(o[0], o[1]); else ctx.moveTo(o[0], o[1]) }
    ctx.closePath(); ctx.fillStyle = SHEET_FILL; ctx.fill()
    for (const s of SHEET) {
      ctx.beginPath()
      for (let i = 0; i < s.p.length; i += 2) { project(cam, s.p[i], 0, s.p[i + 1], o); if (i) ctx.lineTo(o[0], o[1]); else ctx.moveTo(o[0], o[1]) }
      ctx.strokeStyle = s.style; ctx.lineWidth = s.lw; ctx.setLineDash(s.dash); ctx.stroke()
    }
    ctx.restore()

    // points: work out each one's screen spot and bucket (zone colour x alpha level), then draw a bucket as one path
    const sc = size * Math.min(1.6, Math.max(0.85, F.s / 26))
    const grow = done && !reduced ? 1 + 0.5 * (1 - S.D) : 1
    cnt.fill(0)
    const m = lite ? LITE.length : N
    let q = 0
    for (let k = 0; k < m; k++) {
      const i = lite ? LITE[k] : k
      const zn = zone[i]
      const p = P[zn]
      let v: number
      if (reduced) v = zn < cur || done ? 1 : zn === cur ? (pu[i] < 0.55 ? 1 : 0) : 0
      else { v = clamp((p * 1.1 - pu[i]) / 0.1); if (zn === 0 && v < 0.05) v = 0 }
      if (v <= 0.01) continue
      project(cam, px[i], py[i], pz[i], tmp)
      // near points a little brighter and larger (the reference divided by F.s*16, which made this a constant 1: a mild cue now)
      const depth = clamp(0.8 - tmp[2] / 40)
      let a = v * (0.5 + 0.5 * depth) * dimK
      let hot = false
      if (!reduced && zn === cur) {
        const d = p * 1.1 - pu[i]
        hot = d < 0.1 && d >= 0
        if (pulse && p > 0.8) a *= 0.82 + 0.18 * Math.sin(S.clock * 2.1 + pph[i]) // still alive while it waits
      }
      if (done && !reduced) a = Math.min(1, a * (1 + 0.5 * (1 - S.D)))
      const lvl = Math.min(LEVELS - 1, Math.floor(a * LEVELS))
      if (a < 0.03) continue
      const sz = (1.2 + 1.3 * depth) * psz[i] * sc * grow
      const b = (hot ? 5 : zn) * LEVELS + lvl
      qx[q] = tmp[0] - sz / 2; qy[q] = tmp[1] - sz / 2; qs[q] = sz; qb[q] = b; cnt[b + 1]++
      q++
    }
    for (let b = 0; b < NB; b++) cnt[b + 1] += cnt[b]
    for (let k = 0; k < q; k++) order[cnt[qb[k]]++] = k
    // after the placement cnt[b] is the END of bucket b; the start is the end of b-1
    let start = 0
    for (let b = 0; b < NB; b++) {
      const end = cnt[b]
      if (end > start) {
        ctx.beginPath()
        for (let k = start; k < end; k++) { const j = order[k]; ctx.rect(qx[j], qy[j], qs[j], qs[j]) }
        const lvl = b % LEVELS
        ctx.fillStyle = failed && b >= 5 * LEVELS ? FILL_AMBER[lvl] : FILL[b]
        ctx.fill()
      }
      start = end
    }

    // bounding box, on done
    if (done) {
      const al = sm(S.D) * 0.7
      ctx.strokeStyle = rgba(LIME, al); ctx.lineWidth = 1; ctx.beginPath()
      for (const [a, b] of EDGES) {
        project(cam, BOX[a][0] * 0.94, BOX[a][1] * 0.84, BOX[a][2] * 0.94, o); project(cam, BOX[b][0] * 0.94, BOX[b][1] * 0.84, BOX[b][2] * 0.94, o2)
        ctx.moveTo(o[0], o[1]); ctx.lineTo(o2[0], o2[1])
      }
      ctx.stroke()
    }

    // the sweep: on the running zone; frozen and amber on failure; slides off to the right after done
    const bz = done ? 4 : cur
    const showBeam = !reduced ? (!done || S.D < 1) : failed && !done
    if (showBeam) {
      const bu = failed ? clamp(P[bz] * 1.1 - 0.05) : P[bz] * 1.1 - 0.05 + (!done && P[bz] > 0.8 ? 0.03 * Math.sin(S.clock * 1.3) : 0)
      const bx = lerp(-6.6, 6.6, clamp(bu, 0, 1))
      const col = failed ? AMBER : LIME
      project(cam, bx, 0, -4.2, o); project(cam, bx, 0, 4.2, o2); project(cam, bx, 3.6, 4.2, tmp)
      const ax = o[0], ay = o[1], bxx = o2[0], by = o2[1]
      project(cam, bx, 3.6, -4.2, o)
      ctx.globalAlpha = done ? 1 - sm(S.D) : 1
      const gr = ctx.createLinearGradient(ax, ay, o[0], o[1])
      gr.addColorStop(0, rgba(col, 0.16)); gr.addColorStop(1, rgba(col, 0))
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bxx, by); ctx.lineTo(tmp[0], tmp[1]); ctx.lineTo(o[0], o[1]); ctx.closePath()
      ctx.fillStyle = gr; ctx.fill()
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bxx, by)
      ctx.lineWidth = 5; ctx.strokeStyle = rgba(failed ? BEAM_EDGE : col, failed ? 0.35 : 0.18); ctx.stroke()
      ctx.lineWidth = 1.6; ctx.strokeStyle = rgba(col, 1); ctx.stroke()
      ctx.globalAlpha = 1
    }
  }
}
