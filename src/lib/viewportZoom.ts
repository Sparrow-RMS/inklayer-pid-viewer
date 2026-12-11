// Persistent viewport zoom on the pdf.js viewer: zoom to a region, keep it until Esc / Fit sheet / the same region again.
// pdf.js has no scale setter we can reach, so the scale is driven through inklayer's ctrl+wheel handler (see applyView).

/** `bbox` is [x, y, w, h] in page fractions; `page` is 0-based. */
export interface ZoomRegion { id: string; label: string; page: number; bbox: [number, number, number, number] }
export interface ActiveZoom { id: string; label: string; scaleX: number }
interface ZoomOptions { animate?: boolean }

const PAD = 1.25 // the region fills 1/PAD of the view on its tighter side
const MAX_ZOOM = 6 // times the fit scale
const ANIMATE_MS = 450

let active: ActiveZoom | null = null
let region: ZoomRegion | null = null
let lastPage = 0
let run = 0 // bumped to cancel an animation in flight
let synthetic = false // true while our own wheel event is dispatched, so it doesn't count as the user navigating
const listeners = new Set<() => void>()
const navigateListeners = new Set<() => void>()

export const subscribeZoom = (listener: () => void) => {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
export const getActiveZoom = () => active
/** Fires when the user wheels, zooms or drags the drawing (not for our own zoom). */
export const onUserNavigate = (callback: () => void) => {
  ensureListeners()
  navigateListeners.add(callback)
  return () => { navigateListeners.delete(callback) }
}
const setActive = (next: ActiveZoom | null) => {
  active = next
  listeners.forEach((listener) => listener())
  if (next) watch()
  else unwatch()
}

const findViewer = (pageIndex: number) => {
  // `.pdfViewer` and `.page[data-page-number]` are pdf.js's markup; inklayer's scroll container is the `.pdfViewer`'s parent.
  const page = document.querySelector<HTMLElement>(`.pdfViewer .page[data-page-number="${pageIndex + 1}"]`)
  const container = page?.parentElement?.parentElement
  return page && container && page.clientWidth > 0 ? { page, container } : null
}

/** Width of the page when the whole page fits the container (pdf.js's own page-fit margins). */
const fitSize = (page: HTMLElement, container: HTMLElement) => {
  const k = Math.min((container.clientWidth - 40) / page.clientWidth, (container.clientHeight - 5) / page.clientHeight)
  return { width: page.clientWidth * k, height: page.clientHeight * k }
}

/** Puts the page point (px, py) in page fractions at the container centre. */
function centre(page: HTMLElement, container: HTMLElement, px: number, py: number) {
  const p = page.getBoundingClientRect()
  const c = container.getBoundingClientRect()
  container.scrollTo({
    left: container.scrollLeft + p.left + page.clientLeft + px * page.clientWidth - (c.left + container.clientLeft + container.clientWidth / 2),
    top: container.scrollTop + p.top + page.clientTop + py * page.clientHeight - (c.top + container.clientTop + container.clientHeight / 2),
    behavior: 'instant',
  })
}

/** The page point now at the container centre, in page fractions. */
function centrePoint(page: HTMLElement, container: HTMLElement) {
  const p = page.getBoundingClientRect()
  const c = container.getBoundingClientRect()
  return {
    x: (c.left + container.clientLeft + container.clientWidth / 2 - p.left - page.clientLeft) / page.clientWidth,
    y: (c.top + container.clientTop + container.clientHeight / 2 - p.top - page.clientTop) / page.clientHeight,
  }
}

function applyView(page: HTMLElement, container: HTMLElement, width: number, px: number, py: number, maxStep = Infinity) {
  const factor = Math.min(maxStep, Math.max(1 / maxStep, width / page.clientWidth))
  if (Math.abs(factor - 1) > 0.002) {
    const c = container.getBoundingClientRect()
    synthetic = true
    try {
      container.dispatchEvent(new WheelEvent('wheel', {
        deltaY: -100 * Math.log(factor), ctrlKey: true, bubbles: true, cancelable: true,
        clientX: c.left + c.width / 2, clientY: c.top + c.height / 2,
      }))
    } finally { synthetic = false }
  }
  centre(page, container, px, py)
}

/** Half a view of empty scroll room round the pages, so a region at the sheet's edge can still be centred. Only while zoomed: the plain viewer is left as inklayer lays it out. */
function overscan(container: HTMLElement | null | undefined, on: boolean) {
  const viewer = container?.querySelector<HTMLElement>('.pdfViewer')
  if (!container || !viewer) return
  // max-content width: a block's end padding is not scrollable overflow, but its own box is.
  Object.assign(viewer.style, on
    ? { padding: `${container.clientHeight / 2}px ${container.clientWidth / 2}px`, boxSizing: 'border-box', width: 'max-content', minWidth: '100%' }
    : { padding: '', boxSizing: '', width: '', minWidth: '' })
}

const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches
const easeOut = (t: number) => 1 - (1 - t) ** 3

/** Moves the view to `width` (page width in px) centred on (px, py); resolves once it has settled. */
function moveTo(pageIndex: number, width: number, px: number, py: number, animate: boolean): Promise<void> {
  const id = ++run
  const viewer = findViewer(pageIndex)
  if (!viewer) return Promise.resolve()
  const { page, container } = viewer
  const finish = () => {
    // pdf.js rounds each wheel zoom down to a step (up to 7% of a fitted sheet): even a 1% event moves a whole step, and one big
    // correction overshoots and flips between two steps. So close in with small events, and stop once within 4%.
    // It aims 4% low so the usual miss lands under the target (still fits the view) rather than over it.
    const aim = width * 0.96
    for (let i = 0; i < 16 && Math.abs(page.clientWidth / aim - 1) > 0.04; i++) applyView(page, container, aim, px, py, i ? 1.03 : Infinity)
    centre(page, container, px, py)
  }
  const c = container.getBoundingClientRect()
  const p = page.getBoundingClientRect()
  const pageInView = p.top < c.bottom && p.bottom > c.top
  if (!pageInView) centre(page, container, 0.5, 0.5)
  if (!animate || reducedMotion()) { finish(); return Promise.resolve() }
  const w0 = page.clientWidth
  const from = centrePoint(page, container)
  const t0 = performance.now()
  return new Promise((resolve) => {
    const frame = (now: number) => {
      if (id !== run || !page.isConnected) return resolve()
      const t = Math.max(0, Math.min(1, (now - t0) / ANIMATE_MS)) // rAF's timestamp can precede t0
      const e = easeOut(t)
      if (t < 1) {
        applyView(page, container, w0 * (width / w0) ** e, from.x + (px - from.x) * e, from.y + (py - from.y) * e)
        requestAnimationFrame(frame)
      } else {
        finish()
        resolve()
      }
    }
    requestAnimationFrame(frame)
  })
}

function target(r: ZoomRegion, page: HTMLElement, container: HTMLElement) {
  const fit = fitSize(page, container)
  const [x, y, w, h] = r.bbox
  const k = Math.min(container.clientWidth / (Math.max(w, 0.004) * fit.width * PAD), container.clientHeight / (Math.max(h, 0.004) * fit.height * PAD))
  const scale = Math.max(1, Math.min(MAX_ZOOM, k))
  return { scale, width: fit.width * scale, px: x + w / 2, py: y + h / 2 }
}

/** Zooms to the region, fills the view with it (about 80%) and keeps it until clearZoom. Resolves once the view has settled. */
export async function zoomToRegion(r: ZoomRegion, { animate = true }: ZoomOptions = {}) {
  ensureListeners()
  const viewer = findViewer(r.page)
  if (!viewer) return
  region = r
  lastPage = r.page
  overscan(viewer.container, true)
  const t = target(r, viewer.page, viewer.container)
  setActive({ id: r.id, label: r.label, scaleX: t.scale })
  await moveTo(r.page, t.width, t.px, t.py, animate)
  // pdf.js may stop short of the request (its own max scale): show what the view really is.
  if (region === r) {
    const now = findViewer(r.page)
    if (now) {
      const scaleX = now.page.clientWidth / fitSize(now.page, now.container).width
      if (Math.abs(scaleX - t.scale) > 0.05) setActive({ id: r.id, label: r.label, scaleX })
    }
  }
}

/** Back to the whole page fitted in the view, and no active zoom. */
export async function clearZoom({ animate = true }: ZoomOptions = {}) {
  region = null
  setActive(null)
  const viewer = findViewer(lastPage)
  if (!viewer) return overscan(document.querySelector('.pdfViewer')?.parentElement, false)
  const moved = moveTo(lastPage, fitSize(viewer.page, viewer.container).width, 0.5, 0.5, animate)
  const id = run
  await moved
  if (active) return // another zoom took over meanwhile and owns the padding
  overscan(viewer.container, false) // also when the user wheeled or dragged during the move: no zoom, no padding
  if (id === run) centre(viewer.page, viewer.container, 0.5, 0.5)
}

/** Clicking the active region again goes back to the whole sheet. */
export const toggleZoom = (r: ZoomRegion, options?: ZoomOptions) => (active?.id === r.id ? clearZoom(options) : zoomToRegion(r, options))

// ---- listeners: Esc, user navigation, resize ----

let listening = false
function ensureListeners() {
  if (listening) return
  listening = true
  const inViewer = (event: Event) => {
    const container = document.querySelector('.pdfViewer')?.parentElement?.parentElement
    return !!container && event.target instanceof Node && container.contains(event.target)
  }
  const navigated = () => {
    run++ // the user takes over from any animation
    navigateListeners.forEach((callback) => callback())
  }
  document.addEventListener('wheel', (e) => { if (!synthetic && inViewer(e)) navigated() }, { capture: true, passive: true })
  let drag: { x: number; y: number } | null = null
  document.addEventListener('pointerdown', (e) => { drag = inViewer(e) ? { x: e.clientX, y: e.clientY } : null }, true)
  document.addEventListener('pointermove', (e) => {
    if (drag && e.buttons && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 4) { drag = null; navigated() }
  }, true)
  document.addEventListener('pointerup', () => { drag = null }, true)
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || e.defaultPrevented || !active) return
    const el = document.activeElement
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement || (el instanceof HTMLElement && el.isContentEditable)) return
    // Esc belongs to an open menu, popover, dialog or the worksheet first.
    // (Some dialogs stay mounted but hidden, so only visible ones count.)
    if ([...document.querySelectorAll('[role="menu"], [role="dialog"], dialog[open], .ds-popover, .ds-ws')].some((e) => e.checkVisibility())) return
    void clearZoom()
  })
}

let resizeObserver: ResizeObserver | undefined
let observed: Element | undefined
const unwatch = () => {
  resizeObserver?.disconnect()
  resizeObserver = observed = undefined
}
/** While a zoom is active, re-apply it (no animation) when the viewer changes size. */
function watch() {
  const container = findViewer(lastPage)?.container
  if (!container || container === observed) return
  unwatch()
  observed = container
  let size = `${container.clientWidth}x${container.clientHeight}`
  resizeObserver = new ResizeObserver(() => {
    const now = `${container.clientWidth}x${container.clientHeight}`
    if (now === size) return // observe() reports the current size once
    size = now
    if (region) void zoomToRegion(region, { animate: false })
  })
  resizeObserver.observe(container)
}

// A handle for e2e specs (they cannot import the app's modules).
;(window as unknown as { __pidZoom?: unknown }).__pidZoom = { zoomToRegion, toggleZoom, clearZoom, onUserNavigate }
