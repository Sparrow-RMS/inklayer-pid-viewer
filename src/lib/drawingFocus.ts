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
function whenPageSettled(pageIndex: number, then: (page: HTMLElement, container: HTMLElement) => void,
                         notWidth?: number, waitMs = 1500, stableMs = 200, isCurrent = () => true) {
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
    const ready = page && container && (notWidth !== undefined || page.dataset.loaded) && width > 0 && width !== notWidth && Date.now() - stableSince >= stableMs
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

/** Focus an already loaded page without remounting the annotator. */
export function zoomViewerTo(box: Box, pageIndex: number) {
  const sequence = focusSequence.current
  const page = document.querySelector<HTMLElement>(`.pdfViewer .page[data-page-number="${pageIndex + 1}"]`)
  const container = page?.parentElement?.parentElement
  if (!page || !container || !page.clientWidth) return
    const c = container.getBoundingClientRect()
    const fill = (share: number) => Math.min(
      (c.width * share) / (Math.max(box.width, 0.004) * page.clientWidth),
      (c.height * share) / (Math.max(box.height, 0.004) * page.clientHeight))
    let factor = fill(ZOOM_FILL)
    // Keep the current scale when the next item is already large enough to inspect.
    if (factor > 1 && Math.max(box.width * page.clientWidth, box.height * page.clientHeight) >= 64) factor = 1
    // Zoom out only as far as needed to show the whole box (H6's 20-item card went to 22% with ZOOM_FILL).
    if (factor < 1) factor = Math.min(1, fill(FIT_FILL))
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
    }, width, 1500, 200, () => sequence === focusSequence.current)
}
