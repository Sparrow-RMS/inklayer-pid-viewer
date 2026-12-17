import type { ReviewedNode } from '../components/ChatPanel'
import type { Box, Card } from './reviewApi'
import { focusSequence } from './focusSequence'

// Drawing focus helpers: zoom and centre the viewer on a box, and the overlay a focus leaves on the page.

// localStorage can throw (private window, blocked site data): the run still works without it.
export const recall = (key: string) => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
export const remember = (key: string, value: string | null) => {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    /* see recall */
  }
}
export const formatElapsed = (s: number) => (s >= 60 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s` : `${Math.round(s)}s`)

// A focused item is zoomed until it fills about this share of the view.
const ZOOM_FILL = 0.3
// Zooming out stops once the boxes fit in this share of the view: a card's union box must not shrink to ZOOM_FILL.
const FIT_FILL = 0.9
const MAX_ZOOM_STEP = 8

/** Calls `then` once the page size has been unchanged for `stableMs` (and, when `notWidth` is
 *  given, differs from it, i.e. a zoom has taken effect). After `waitMs` it calls `then` anyway
 *  if the page exists and `notWidth` was given (a zoom that changed nothing must still centre). */
function whenPageSettled(pageIndex: number, then: (page: HTMLElement, container: HTMLElement) => void, {
  notWidth, stableMs = 200, isCurrent = () => true, requireLoaded = true,
}: { notWidth?: number; stableMs?: number; isCurrent?: () => boolean; requireLoaded?: boolean } = {}) {
  const waitMs = 1500
  const started = Date.now()
  let lastWidth = -1
  let stableSince = Date.now()
  const tick = () => {
    if (!isCurrent()) return
    // `.pdfViewer` and `.page[data-page-number]` are pdf.js's own markup; inklayer's
    // scroll container (a hashed CSS-module class) is the `.pdfViewer`'s parent.
    const page = document.querySelector<HTMLElement>(`.pdfViewer .page[data-page-number="${pageIndex + 1}"]`)
    const container = page?.parentElement?.parentElement
    const width = page?.clientWidth ?? 0
    if (width !== lastWidth) stableSince = Date.now()
    lastWidth = width
    const ready = page && container && (!requireLoaded || notWidth !== undefined || page.dataset.loaded) && width > 0 && width !== notWidth && Date.now() - stableSince >= stableMs
    const timedOut = Date.now() - started >= waitMs
    if (ready || (timedOut && notWidth !== undefined && page && container)) then(page!, container!)
    else if (!timedOut) window.setTimeout(tick, 100)
  }
  tick()
}

export const droppedNote = (dropped: { reason: string }[]) => dropped.length ? `, ${dropped.length} proposal${dropped.length === 1 ? '' : 's'} dropped (${[...new Set(dropped.map(d => d.reason))].slice(0, 2).join('; ')})` : ''

export function reviewOutcomeCounts(cards: Card[]) {
  const unresolved = cards.filter(c => c.change.type === 'unresolved').length
  const noChange = cards.filter(c => c.change.type === 'no_change').length
  return `${cards.length - unresolved - noChange} changes to review, ${unresolved} unresolved${noChange ? `, ${noChange} with no change needed` : ''}`
}

// Timing of one focus (click → zoomed), logged to the console as `[zoom] +ms step` lines.
let zoomT0 = 0
let stopFocusOverlay: (() => void) | undefined
/** The cleanup of the overlay a focus just drew; clearFocus runs it. */
export const setFocusOverlayCleanup = (stop: () => void) => {
  stopFocusOverlay = stop
}
export function clearFocus() {
  focusSequence.current++
  stopFocusOverlay?.()
  stopFocusOverlay = undefined
  document.querySelectorAll('[data-focus-overlay]').forEach((element) => element.remove())
}
export function markZoom(step: string, start = false) {
  const now = performance.now()
  if (start) zoomT0 = now
  console.log(`[zoom] +${Math.round(now - zoomT0)} ms ${step}`)
}

function centreOn(box: Box, page: HTMLElement, container: HTMLElement) {
  const p = page.getBoundingClientRect()
  const c = container.getBoundingClientRect()
  container.scrollTo({
    left: container.scrollLeft + p.left + page.clientLeft - c.left + (box.x + box.width / 2) * page.clientWidth - c.width / 2,
    top: container.scrollTop + p.top + page.clientTop - c.top + (box.y + box.height / 2) * page.clientHeight - c.height / 2,
  })
}

/** Draws a DOM outline over `box` (page fractions) that follows the page through scroll, zoom and resize. It stays until clearFocus, or until `timeoutMs`. */
function outlineBox(box: Box, page: HTMLElement, container: HTMLElement, { kind, border, pad = 0, radius = '0', label, timeoutMs }:
  { kind: string; border: string; pad?: number; radius?: string; label?: string; timeoutMs?: number }) {
  const { x, y } = box
  const overlay = document.createElement('div')
  overlay.dataset.focusOverlay = kind
  overlay.style.cssText = 'position:fixed;z-index:10;pointer-events:none;overflow:hidden'
  const ring = document.createElement('div')
  ring.style.cssText = `position:absolute;box-sizing:border-box;border:${border};border-radius:${radius}`
  if (label) {
    const tag = document.createElement('span')
    tag.textContent = label // model text: a text node, never HTML
    tag.style.cssText = 'position:absolute;left:0;top:0;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:0 4px;font-size:var(--ds-fs-meta);line-height:16px;background:var(--ds-accent);color:var(--ds-on-accent)'
    ring.appendChild(tag)
  }
  overlay.appendChild(ring)
  document.body.appendChild(overlay)

  const update = () => {
    const p = page.getBoundingClientRect()
    const c = container.getBoundingClientRect()
    Object.assign(overlay.style, { left: `${c.left}px`, top: `${c.top}px`, width: `${c.width}px`, height: `${c.height}px` })
    Object.assign(ring.style, {
      left: `${p.left + page.clientLeft - c.left + x * page.clientWidth - pad}px`,
      top: `${p.top + page.clientTop - c.top + y * page.clientHeight - pad}px`,
      width: `${box.width * page.clientWidth + 2 * pad}px`,
      height: `${box.height * page.clientHeight + 2 * pad}px`,
    })
  }
  const resize = new ResizeObserver(update)
  resize.observe(page)
  resize.observe(container)
  container.addEventListener('scroll', update, { passive: true })
  window.addEventListener('resize', update)
  update()
  const timer = timeoutMs ? window.setTimeout(clearFocus, timeoutMs) : undefined
  setFocusOverlayCleanup(() => {
    window.clearTimeout(timer)
    resize.disconnect()
    container.removeEventListener('scroll', update)
    window.removeEventListener('resize', update)
    overlay.remove()
  })
}

/** Centre the worksheet's node on the drawing and outline it for three seconds. */
export function flashNode(node: ReviewedNode) {
  clearFocus()
  const sequence = focusSequence.current
  whenPageSettled(node.pageIndex, (page, container) => {
    const points = node.shapeType === 'path' ? node.path : [
      { x: node.bbox.x, y: node.bbox.y },
      { x: node.bbox.x + node.bbox.width, y: node.bbox.y + node.bbox.height },
    ]
    if (!points.length) return
    const xs = points.map(({ x }) => x)
    const ys = points.map(({ y }) => y)
    const x = Math.min(...xs)
    const y = Math.min(...ys)
    const box = { x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y }
    centreOn(box, page, container)

    outlineBox(box, page, container, { kind: 'node', border: '3px solid var(--ds-accent)', pad: 4, radius: '4px', timeoutMs: 3000 })
  }, { stableMs: 0, requireLoaded: false, isCurrent: () => sequence === focusSequence.current })
}

/** Focus an already loaded page without remounting the annotator. */
/** `fitBox`: scale so the box fills the view (the agent's crop), instead of keeping the current scale when the box is already big enough to inspect. */
export function zoomViewerTo(box: Box, pageIndex: number, fitBox = false) {
  const sequence = focusSequence.current
  const page = document.querySelector<HTMLElement>(`.pdfViewer .page[data-page-number="${pageIndex + 1}"]`)
  const container = page?.parentElement?.parentElement
  if (!page || !container || !page.clientWidth) return
    const c = container.getBoundingClientRect()
    const fill = (share: number) => Math.min(
      (c.width * share) / (Math.max(box.width, 0.004) * page.clientWidth),
      (c.height * share) / (Math.max(box.height, 0.004) * page.clientHeight))
    let factor = fitBox ? fill(FIT_FILL) : fill(ZOOM_FILL)
    // Keep the current scale when the next item is already large enough to inspect.
    if (!fitBox && factor > 1 && Math.max(box.width * page.clientWidth, box.height * page.clientHeight) >= 64) factor = 1
    // Zoom out only as far as needed to show the whole box (H6's 20-item card went to 22% with ZOOM_FILL).
    if (!fitBox && factor < 1) factor = Math.min(1, fill(FIT_FILL))
    factor = Math.max(1 / MAX_ZOOM_STEP, Math.min(MAX_ZOOM_STEP, factor))
    markZoom(`current zoom, adjustment ×${factor.toFixed(2)}`)
    if (factor >= 0.9 && factor <= 1.1) {
      centreOn(box, page, container)
      markZoom('centred (no zoom needed)')
      return
    }
    const p = page.getBoundingClientRect()
    const width = page.clientWidth
    container.dispatchEvent(new WheelEvent('wheel', {
      deltaY: -100 * Math.log(factor), ctrlKey: true, bubbles: true, cancelable: true,
      clientX: p.left + page.clientLeft + (box.x + box.width / 2) * page.clientWidth,
      clientY: p.top + page.clientTop + (box.y + box.height / 2) * page.clientHeight,
    }))
    whenPageSettled(pageIndex, (zoomed, ct) => {
      centreOn(box, zoomed, ct)
      markZoom('zoomed + centred')
    }, { notWidth: width, isCurrent: () => sequence === focusSequence.current })
}

/** Zoom to a crop the harness agent made and keep a dashed, labelled outline on it until the next focus. `box` is [x0, y0, x1, y1] page fractions. */
export function showZoomBox([x0, y0, x1, y1]: [number, number, number, number], label: string) {
  const box = { x: x0, y: y0, width: x1 - x0, height: y1 - y0 }
  clearFocus()
  const sequence = focusSequence.current
  zoomViewerTo(box, 0, true)
  whenPageSettled(0, (page, container) => outlineBox(box, page, container, { kind: 'zoom', border: '2px dashed var(--ds-accent)', label }),
    { stableMs: 0, requireLoaded: false, isCurrent: () => sequence === focusSequence.current })
}

const ZOOM_HOLD_MS = 2500
let pulseUntil = 0
/** Zoom in on a crop the agent looked at, hold, then zoom back out to the whole page (unless something else took the focus meanwhile). `live`: skip it when the last pulse is still playing, so a run's burst of zooms isn't a strobe. */
export function pulseZoomBox(box: [number, number, number, number], label: string, live = false) {
  if (live && Date.now() < pulseUntil) return
  pulseUntil = Date.now() + ZOOM_HOLD_MS + 1500
  showZoomBox(box, label)
  const sequence = focusSequence.current
  window.setTimeout(() => {
    if (sequence !== focusSequence.current) return
    clearFocus()
    zoomViewerTo({ x: 0, y: 0, width: 1, height: 1 }, 0) // the whole page: zooms out to fit
  }, ZOOM_HOLD_MS)
}
