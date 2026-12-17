// Persistent viewport zoom on the pdf.js viewer: zoom to a region, keep it until Esc / Fit sheet / the same region again.
// pdf.js has no scale setter we can reach, so the scale is driven through inklayer's ctrl+wheel handler (see applyView).
// One source of truth for the readout: the real page width against the fitted width (measure), whoever changed it (buttons, wheel, pinch, the engine's own dropdown).

/** `bbox` is [x, y, w, h] in page fractions; `page` is 0-based. `color` and `tag` style the outline box (a node: its colour and "N1"; a zoom point: green, no tag). */
export interface ZoomRegion { id: string; label: string; page: number; bbox: [number, number, number, number]; color?: string; tag?: string }
export interface ActiveZoom { id: string; label: string; scaleX: number }
/** What the page header, region tag and zoom readout show. `rel` is the page width over the fitted width (1 = Fit sheet). */
export interface ViewSnapshot { rel: number; active: ActiveZoom | null; zoomed: boolean; page: number }
interface ZoomOptions { animate?: boolean }

const PAD = 1.25 // the region fills 1/PAD of the view on its tighter side
const MAX_ZOOM = 6 // times the fit scale
const MIN_ZOOM = 0.9 // manual zoom out stops here, times the fit scale
const ANIMATE_MS = 450
const OWN_MS = 250 // a scroll this soon after our own move is ours

let active: ActiveZoom | null = null
let region: ZoomRegion | null = null
let lastPage = 0
let run = 0 // bumped to cancel an animation in flight
let moving: string | null = null // the id of the region being flown to (or '' for a plain move); null when settled
let lastOwn = 0 // when we last scrolled or zoomed the viewer ourselves
let lastUser = 0 // when the user last touched the viewer (wheel, pointer, key)
let held = false // a pointer is down in the viewer
let padded = false // the scroll room round the pages is on
let synthetic = false // true while our own wheel event is dispatched, so it doesn't count as the user navigating
let snap: ViewSnapshot = { rel: 1, active: null, zoomed: false, page: 0 }
const listeners = new Set<() => void>()
const navigateListeners = new Set<() => void>()

const own = () => { lastOwn = performance.now() }
const isOwn = () => moving !== null || performance.now() - lastOwn < OWN_MS
/** Call from a gesture or key handler: the user is working on the drawing, so a scroll right now is theirs. */
export const markUser = () => { lastUser = performance.now() }

export const subscribeZoom = (listener: () => void) => {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
export const getActiveZoom = () => active
export const getViewSnapshot = () => snap
/** Fires when the user wheels, zooms or drags the drawing (not for our own zoom). */
export const onUserNavigate = (callback: () => void) => {
  ensureListeners()
  navigateListeners.add(callback)
  return () => { navigateListeners.delete(callback) }
}
const publish = () => {
  const rel = measure()
  const zoomed = padded || active !== null || Math.abs(rel - 1) > 0.01
  const page = curPageIndex()
  if (Math.abs(rel - snap.rel) < 0.001 && snap.active === active && snap.zoomed === zoomed && snap.page === page) return
  snap = { rel, active, zoomed, page }
  listeners.forEach((listener) => listener())
}
const setActive = (next: ActiveZoom | null) => {
  active = next
  syncBox()
  publish()
  if (next) watch()
  else unwatch()
}

const findViewer = (pageIndex: number) => {
  // `.pdfViewer` and `.page[data-page-number]` are pdf.js's markup; inklayer's scroll container is the `.pdfViewer`'s parent.
  const page = document.querySelector<HTMLElement>(`.pdfViewer .page[data-page-number="${pageIndex + 1}"]`)
  const container = page?.parentElement?.parentElement
  return page && container && page.clientWidth > 0 ? { page, container } : null
}

/** The page nearest the middle of the viewer (0-based). */
function curPageIndex() {
  const pages = [...document.querySelectorAll<HTMLElement>('.pdfViewer .page[data-page-number]')]
  const container = pages[0]?.parentElement?.parentElement
  if (!container) return lastPage
  const c = container.getBoundingClientRect()
  const mid = c.top + c.height / 2
  let best = lastPage
  let bestGap = Infinity
  for (const p of pages) {
    const r = p.getBoundingClientRect()
    const gap = mid < r.top ? r.top - mid : mid > r.bottom ? mid - r.bottom : 0
    if (gap < bestGap) { bestGap = gap; best = Number(p.dataset.pageNumber) - 1 }
  }
  return best
}

/** Width of the page when the whole page fits the container (pdf.js's own page-fit margins). */
const fitSize = (page: HTMLElement, container: HTMLElement) => {
  // The container box without scrollbars (a zoomed view has them, the fitted one does not) and the page without its border (a fixed 2b that does not scale):
  // the fit must be the same number wherever it is measured from.
  const r = container.getBoundingClientRect()
  const bx = 2 * page.clientLeft
  const by = 2 * page.clientTop
  const w0 = page.clientWidth - bx
  const h0 = page.clientHeight - by
  const k = Math.min((r.width - 2 * container.clientLeft - 40 - bx) / w0, (r.height - 2 * container.clientTop - 5 - by) / h0)
  return { width: w0 * k + bx, height: h0 * k + by }
}

/** The real zoom: 1 = the page fitted in the viewer. */
function measure() {
  const viewer = findViewer(curPageIndex())
  return viewer ? viewer.page.clientWidth / fitSize(viewer.page, viewer.container).width : 1
}

/** Puts the page point (px, py) in page fractions at the container centre. */
function centre(page: HTMLElement, container: HTMLElement, px: number, py: number) {
  own()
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
  own()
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
  own()
  padded = on
  // max-content width: a block's end padding is not scrollable overflow, but its own box is.
  Object.assign(viewer.style, on
    ? { padding: `${container.clientHeight / 2}px ${container.clientWidth / 2}px`, boxSizing: 'border-box', width: 'max-content', minWidth: '100%' }
    : { padding: '', boxSizing: '', width: '', minWidth: '' })
}

/** The view is the fitted sheet (Fit sheet, load) and nobody has moved it since: a resize of the viewer (toolbar rows, sidebar, rotation) fits it again. */
let fitted = false
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches
const easeOut = (t: number) => 1 - (1 - t) ** 3

/** Moves the view to `width` (page width in px) centred on (px, py); resolves once it has settled. `exact`: land on `width` (manual zoom) instead of aiming a little under it (regions must still fit the view). */
function moveTo(pageIndex: number, width: number, px: number, py: number, animate: boolean, id = '', exact = false): Promise<void> {
  const token = ++run
  const viewer = findViewer(pageIndex)
  if (!viewer) return Promise.resolve()
  const { page, container } = viewer
  const done = () => { if (token === run) moving = null }
  const finish = () => {
    // pdf.js rounds each wheel zoom down to a step of 0.01 of its scale (several % of a small fitted sheet): even a 1% event can move a whole step,
    // and one big correction overshoots and flips between two steps. So close in with small events, and stop once within tolerance.
    // A region aims 4% low so the usual miss lands under the target (still fits the view) rather than over it.
    const aim = exact ? width : width * 0.96
    const tolerance = exact ? 0.02 : 0.04
    for (let i = 0; i < 16 && Math.abs(page.clientWidth / aim - 1) > tolerance; i++) applyView(page, container, aim, px, py, i ? 1.03 : Infinity)
    centre(page, container, px, py)
    publish()
  }
  moving = id
  own()
  const c = container.getBoundingClientRect()
  const p = page.getBoundingClientRect()
  const pageInView = p.top < c.bottom && p.bottom > c.top
  if (!pageInView) centre(page, container, 0.5, 0.5)
  if (!animate || reducedMotion()) { finish(); done(); return Promise.resolve() }
  const w0 = page.clientWidth
  const from = centrePoint(page, container)
  const t0 = performance.now()
  return new Promise((resolve) => {
    const frame = (now: number) => {
      if (token !== run || !page.isConnected) { done(); return resolve() }
      const t = Math.max(0, Math.min(1, (now - t0) / ANIMATE_MS)) // rAF's timestamp can precede t0
      const e = easeOut(t)
      if (t < 1) {
        applyView(page, container, w0 * (width / w0) ** e, from.x + (px - from.x) * e, from.y + (py - from.y) * e)
        requestAnimationFrame(frame)
      } else {
        finish()
        done()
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
  fitted = false
  const viewer = findViewer(r.page)
  if (!viewer) return
  region = r
  lastPage = r.page
  overscan(viewer.container, true)
  const t = target(r, viewer.page, viewer.container)
  setActive({ id: r.id, label: r.label, scaleX: t.scale })
  await moveTo(r.page, t.width, t.px, t.py, animate, r.id)
  // pdf.js may stop short of the request (its own max scale): the tag and readout show what the view really is (publish measures it).
  if (region === r) publish()
}

/** Back to the whole page fitted in the view, and no active zoom. */
export async function clearZoom({ animate = true }: ZoomOptions = {}) {
  region = null
  setActive(null)
  const page = curPageIndex()
  lastPage = page
  const viewer = findViewer(page)
  if (!viewer) { overscan(document.querySelector('.pdfViewer')?.parentElement, false); return publish() }
  const moved = moveTo(page, fitSize(viewer.page, viewer.container).width, 0.5, 0.5, animate, '', true)
  const id = run
  await moved
  if (active) return // another zoom took over meanwhile and owns the padding
  overscan(viewer.container, false) // also when the user wheeled or dragged during the move: no zoom, no padding
  if (id === run) { centre(viewer.page, viewer.container, 0.5, 0.5); fitted = true }
  publish()
}

/** Clicking the active region again goes back to the whole sheet. A second tap while it is still flying there is ignored. */
export function toggleZoom(r: ZoomRegion, options?: ZoomOptions) {
  if (moving === r.id && active?.id === r.id) return Promise.resolve()
  return active?.id === r.id ? clearZoom(options) : zoomToRegion(r, options)
}

/** Manual zoom by a factor about the centre of the viewer (the + and - buttons, the keys). Clears any region: the view is now a custom one. */
export function zoomBy(factor: number) {
  const page = curPageIndex()
  const viewer = findViewer(page)
  if (!viewer) return
  const { page: el, container } = viewer
  const fit = fitSize(el, container).width
  const width = Math.min(MAX_ZOOM * fit, Math.max(MIN_ZOOM * fit, el.clientWidth * factor))
  const at = centrePoint(el, container)
  navigated()
  lastPage = page
  overscan(container, true)
  void moveTo(page, width, at.x, at.y, false, '', true)
}

/** Pans the viewer by screen pixels (arrow keys, one finger, two fingers). */
export function panBy(dx: number, dy: number) {
  const viewer = findViewer(curPageIndex())
  if (!viewer) return
  navigated()
  viewer.container.scrollBy({ left: dx, top: dy, behavior: 'instant' })
}

/** The page buttons: bring page `index` (0-based) into the middle of the viewer, fitted when the view was zoomed. */
export function goToPage(index: number) {
  const viewer = findViewer(index)
  if (!viewer) return
  navigated()
  lastPage = index
  centre(viewer.page, viewer.container, 0.5, 0.5)
  if (snap.zoomed) void clearZoom({ animate: false })
  else publish()
}

/** Esc, Fit sheet and the fit key: back to the fitted page whatever made the view differ. */
export const fitSheet = (options?: ZoomOptions) => clearZoom(options)
export const getRelativeZoom = () => snap.rel
export const isZoomed = () => snap.zoomed

// ---- the outline box of the active region ----
// A position:fixed overlay that follows the page on scroll, zoom and resize; its border is in screen px, so it never scales with the drawing.

let boxFor: string | null = null
let stopBox: (() => void) | undefined
function syncBox() {
  const want = active && region && region.id === active.id ? region : null
  if (want?.id === boxFor) return
  stopBox?.()
  stopBox = undefined
  boxFor = null
  if (!want) return
  const viewer = findViewer(want.page)
  if (!viewer) return
  const { page, container } = viewer
  const [x, y, w, h] = want.bbox
  const color = want.color ?? 'var(--brand)'
  const overlay = document.createElement('div')
  overlay.dataset.regionBox = want.id
  overlay.style.cssText = 'position:fixed;z-index:10;pointer-events:none;overflow:hidden'
  const ring = document.createElement('div')
  ring.style.cssText = `position:absolute;box-sizing:border-box;border:2.5px dashed ${color};border-radius:6px;background:color-mix(in srgb, ${color} 8%, transparent)`
  if (want.tag) {
    const tag = document.createElement('button')
    tag.type = 'button'
    tag.textContent = want.tag
    tag.setAttribute('aria-label', `${want.tag}: back to the whole sheet`)
    tag.style.cssText = `position:absolute;left:0;bottom:100%;margin-bottom:2px;min-height:22px;padding:2px 8px;border:0;border-radius:5px 5px 5px 0;background:${color};color:#fff;font:600 11px var(--mono);cursor:pointer;pointer-events:auto;touch-action:manipulation`
    tag.addEventListener('click', () => { void clearZoom() })
    ring.appendChild(tag)
    overlay.style.overflow = 'visible'
  }
  overlay.appendChild(ring)
  document.body.appendChild(overlay)
  const update = () => {
    const p = page.getBoundingClientRect()
    const c = container.getBoundingClientRect()
    Object.assign(overlay.style, { left: `${c.left}px`, top: `${c.top}px`, width: `${c.width}px`, height: `${c.height}px` })
    Object.assign(ring.style, {
      left: `${p.left + page.clientLeft - c.left + x * page.clientWidth}px`,
      top: `${p.top + page.clientTop - c.top + y * page.clientHeight}px`,
      width: `${w * page.clientWidth}px`,
      height: `${h * page.clientHeight}px`,
    })
  }
  const resize = new ResizeObserver(update)
  resize.observe(page)
  resize.observe(container)
  container.addEventListener('scroll', update, { passive: true })
  window.addEventListener('resize', update)
  update()
  boxFor = want.id
  stopBox = () => { resize.disconnect(); container.removeEventListener('scroll', update); window.removeEventListener('resize', update); overlay.remove() }
}

// ---- tracking the viewer: the readout, user scrolls, page changes ----

/** Call once the drawing has loaded (and again after it is rebuilt). Keeps the readout true to the real scale and notices scrolls we did not make. Returns the cleanup. */
export function trackViewer(): () => void {
  ensureListeners()
  const viewer = findViewer(lastPage) ?? findViewer(0)
  if (!viewer) return () => {}
  const { container } = viewer
  const pdfViewer = container.querySelector('.pdfViewer')
  container.dataset.spSurface = '' // the drawing surface: ViewerToolbar.css sets touch-action and overscroll on it
  if (!container.hasAttribute('tabindex')) container.tabIndex = 0 // so + - 0 and the arrow keys have somewhere to act
  const ro = new ResizeObserver(publish)
  ro.observe(container)
  if (pdfViewer) ro.observe(pdfViewer)
  let size = `${container.clientWidth}x${container.clientHeight}`
  const refit = new ResizeObserver(() => {
    const now = `${container.clientWidth}x${container.clientHeight}`
    if (now !== size && fitted && !active && !moving) void clearZoom({ animate: false })
    size = now
  })
  refit.observe(container)
  const onScroll = () => {
    if (isOwn()) return
    const page = curPageIndex()
    const byUser = held || performance.now() - lastUser < 1000
    // A scroll with no hand on the drawing and no page change is the engine settling: leave it. A page change with no hand on the drawing
    // (the page buttons, a thumbnail) fits the new page and drops the region.
    const changed = page !== lastPage
    lastPage = page
    if (byUser) navigated()
    else if (changed && snap.zoomed) void clearZoom({ animate: false })
  }
  container.addEventListener('scroll', onScroll, { passive: true })
  publish()
  return () => { ro.disconnect(); refit.disconnect(); container.removeEventListener('scroll', onScroll); delete container.dataset.spSurface }
}

/** The user took over: stop any move, drop the region (the view is now a custom one) and tell the listeners (follow mode). */
function navigated(clearRegion = true) {
  fitted = false
  run++ // the user takes over from any animation
  moving = null
  if (clearRegion) {
    region = null
    if (active) setActive(null)
    else publish()
  }
  navigateListeners.forEach((callback) => callback())
}
/** For gesture code: the user is panning or pinching. */
export const userNavigated = () => { markUser(); navigated() }

// ---- listeners: Esc, user navigation, resize ----

let listening = false
function ensureListeners() {
  if (listening) return
  listening = true
  const inViewer = (event: Event) => {
    const container = document.querySelector('.pdfViewer')?.parentElement?.parentElement
    return !!container && event.target instanceof Node && container.contains(event.target)
  }
  document.addEventListener('wheel', (e) => { if (!synthetic && inViewer(e)) { markUser(); navigated() } }, { capture: true, passive: true })
  let drag: { x: number; y: number } | null = null
  document.addEventListener('pointerdown', (e) => { held = inViewer(e); if (held) markUser(); drag = held ? { x: e.clientX, y: e.clientY } : null }, true)
  document.addEventListener('pointermove', (e) => {
    // A drag that draws a shape is not navigation: it only takes over a move in flight and stops follow mode. A real scroll is caught by the scroll listener.
    if (drag && e.buttons && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 4) { drag = null; navigated(moving !== null) }
  }, true)
  const release = () => { drag = null; held = false }
  document.addEventListener('pointerup', release, true)
  document.addEventListener('pointercancel', release, true)
  document.addEventListener('lostpointercapture', release, true)
  window.addEventListener('blur', release)
  document.addEventListener('visibilitychange', release)
  document.addEventListener('keydown', (e) => {
    if (inViewer(e)) markUser()
    if (e.key !== 'Escape' || e.defaultPrevented || !snap.zoomed) return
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
/** While a zoom is active, re-apply it (no animation) when the viewer changes size (rotation, the chat dock opening or closing). */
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
;(window as unknown as { __pidZoom?: unknown }).__pidZoom = { zoomToRegion, toggleZoom, clearZoom, onUserNavigate, zoomBy, getViewSnapshot }
