// Touch and keyboard for the drawing. Zoom itself stays pdf.js's (inklayer's own pinch handler keeps doing the scaling); this adds what the engine misses:
// one finger pans when no drawing tool is active, two fingers pan while they pinch, and + - 0 and the arrow keys.
// A mouse drags the same way (pointer events, primary button, Select tool, not on an annotation or a control); the pencil (touchType "stylus", pointerType "pen") is never handled here: it draws.
// Touch events, not pointer events: the engine and Konva listen to touch events, and the only way to keep them from fighting the pan is to see the same stream.
import { fitSheet, panBy, userNavigated, zoomBy } from './viewportZoom'

const STEP = 1.3
const PAN_KEY_PX = 80
const START_PX = 8 // a finger must move this far before it counts as a pan (a tap stays a tap)
const MOUSE_START_PX = 4 // same for the mouse: a plain click (select a node, open a menu) still works
const CONTROLS = 'button, a, input, select, textarea, label, [role="button"], [role="menu"], [role="dialog"], [contenteditable="true"], .ds-popover'

type Gesture =
  | { mode: 'none' }
  | { mode: 'one'; x: number; y: number; startX: number; startY: number; moved: boolean; canPan: boolean }
  | { mode: 'two'; x: number; y: number }

let gesture: Gesture = { mode: 'none' }
let installed: (() => void) | undefined

const surfaceOf = (target: EventTarget | null) => (target instanceof Element ? target.closest<HTMLElement>('[data-sp-surface]') : null)
const isStylus = (t: Touch) => (t as Touch & { touchType?: string }).touchType === 'stylus'
const mid = (a: Touch, b: Touch) => ({ x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 })

/** The engine marks its active tool with the "soft" variant; Select is the first button of the tool group. A tool other than Select draws with one finger. */
function drawingToolActive(surface: HTMLElement) {
  const stage = surface.closest('.ds-stage') ?? document
  const select = [...stage.querySelectorAll<HTMLElement>('button[title="Select"]')][0]
  const group = select?.parentElement
  if (!group) return false
  return [...group.children].some((b) => b !== select && b.classList.contains('rt-variant-soft'))
}

/** True when the point is on one of our own shapes or a hand-drawn one: a drag there belongs to the engine (select, move). */
function onAnnotation(x: number, y: number) {
  const konva = (window as unknown as { Konva?: { stages?: { container: () => HTMLElement; getIntersection: (p: { x: number; y: number }) => { findAncestor: (selector: string, includeSelf?: boolean) => unknown } | null }[] } }).Konva
  for (const stage of konva?.stages ?? []) {
    const r = stage.container().getBoundingClientRect()
    if (x < r.left || x > r.right || y < r.top || y > r.bottom) continue
    const hit = stage.getIntersection({ x: x - r.left, y: y - r.top })
    if (hit?.findAncestor('.InkLayer_Annotator_shape_group', true)) return true
  }
  return false
}

let mouse: { x: number; y: number; startX: number; startY: number; moved: boolean; id: number; surface: HTMLElement } | null = null
let hovered: HTMLElement | null = null // the surface showing the grab cursor (components.css, [data-pan])
let suppressClick = false

const setPan = (surface: HTMLElement | null, value?: string) => {
  if (hovered && hovered !== surface) delete hovered.dataset.pan
  hovered = surface
  if (surface) { if (value) surface.dataset.pan = value; else delete surface.dataset.pan }
}

/** The surface a mouse press at this event would pan, or null: same rule as the one-finger pan, minus UI controls and the scrollbar. */
function mousePanSurface(e: PointerEvent) {
  const surface = surfaceOf(e.target)
  if (!surface || (e.target as Element).closest(CONTROLS)) return null
  if (e.clientX - surface.getBoundingClientRect().left > surface.clientWidth || e.clientY - surface.getBoundingClientRect().top > surface.clientHeight) return null // scrollbar
  return drawingToolActive(surface) || onAnnotation(e.clientX, e.clientY) ? null : surface
}

function endMouse() {
  if (mouse?.moved) { try { mouse.surface.releasePointerCapture(mouse.id) } catch { /* already released */ } }
  mouse = null
  setPan(hovered, undefined)
}

const reset = () => { gesture = { mode: 'none' }; endMouse() }

export function installViewerGestures(): () => void {
  if (installed) return installed
  const opts = { capture: true, passive: false } as const

  const onStart = (e: TouchEvent) => {
    const surface = surfaceOf(e.target)
    if (!surface) return reset()
    const fingers = [...e.touches].filter((t) => !isStylus(t))
    if ([...e.changedTouches].some(isStylus)) return // the pencil draws; leave the whole event to the engine
    if (fingers.length === 2) {
      // Two fingers: inklayer's own handler pinches; we add the pan. Nothing else may scroll or zoom the page.
      e.preventDefault()
      gesture = { mode: 'two', ...mid(fingers[0], fingers[1]) }
    } else if (fingers.length === 1) {
      const t = fingers[0]
      gesture = { mode: 'one', x: t.clientX, y: t.clientY, startX: t.clientX, startY: t.clientY, moved: false, canPan: !drawingToolActive(surface) && !onAnnotation(t.clientX, t.clientY) }
    } else reset()
  }

  const onMove = (e: TouchEvent) => {
    if (gesture.mode === 'none' || !surfaceOf(e.target)) return
    const fingers = [...e.touches].filter((t) => !isStylus(t))
    if (gesture.mode === 'two' && fingers.length === 2) {
      const m = mid(fingers[0], fingers[1])
      if (e.cancelable) e.preventDefault()
      userNavigated() // a pinch too: the view is now a custom one
      if (m.x !== gesture.x || m.y !== gesture.y) {
        panBy(gesture.x - m.x, gesture.y - m.y)
        gesture = { mode: 'two', ...m }
      }
    } else if (gesture.mode === 'one' && fingers.length === 1 && gesture.canPan) {
      const t = fingers[0]
      if (!gesture.moved && Math.hypot(t.clientX - gesture.startX, t.clientY - gesture.startY) < START_PX) return
      if (e.cancelable) e.preventDefault()
      e.stopPropagation() // the engine must not also treat this as a drag
      userNavigated()
      panBy(gesture.x - t.clientX, gesture.y - t.clientY)
      gesture = { ...gesture, moved: true, x: t.clientX, y: t.clientY }
    } else if (gesture.mode === 'two') reset() // a finger came off: no pan until every finger is up
  }

  const onEnd = (e: TouchEvent) => {
    if (e.touches.length === 0) reset()
    else if (gesture.mode === 'two') reset() // two -> one: the rest of this touch is not a pan
    else if (gesture.mode === 'one' && e.touches.length > 1) reset()
  }

  const onKey = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return
    const surface = surfaceOf(e.target)
    if (!surface) return
    const el = e.target
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement || (el instanceof HTMLElement && el.isContentEditable)) return
    const pan = { ArrowLeft: [-PAN_KEY_PX, 0], ArrowRight: [PAN_KEY_PX, 0], ArrowUp: [0, -PAN_KEY_PX], ArrowDown: [0, PAN_KEY_PX] }[e.key]
    if (pan) panBy(pan[0], pan[1])
    else if (e.key === '+' || e.key === '=') zoomBy(STEP)
    else if (e.key === '-' || e.key === '_') zoomBy(1 / STEP)
    else if (e.key === '0') void fitSheet()
    else return
    e.preventDefault()
  }

  document.addEventListener('touchstart', onStart, opts)
  document.addEventListener('touchmove', onMove, opts)
  document.addEventListener('touchend', onEnd, opts)
  document.addEventListener('touchcancel', reset, opts)
  const onMouseDown = (e: PointerEvent) => {
    endMouse()
    if (e.pointerType !== 'mouse' || e.button !== 0) return
    const surface = mousePanSurface(e)
    if (surface) mouse = { x: e.clientX, y: e.clientY, startX: e.clientX, startY: e.clientY, moved: false, id: e.pointerId, surface }
  }
  const onMouseMove = (e: PointerEvent) => {
    if (e.pointerType !== 'mouse') return
    if (!mouse) return setPan(e.buttons ? null : mousePanSurface(e), 'grab')
    if (!(e.buttons & 1)) return endMouse()
    if (!mouse.moved) {
      if (Math.hypot(e.clientX - mouse.startX, e.clientY - mouse.startY) < MOUSE_START_PX) return
      mouse.moved = true
      mouse.surface.setPointerCapture(mouse.id)
      window.getSelection()?.removeAllRanges()
      setPan(mouse.surface, 'drag')
    }
    e.preventDefault()
    userNavigated() // a drag cancels the active region, like a scroll or a finger pan
    panBy(mouse.x - e.clientX, mouse.y - e.clientY)
    mouse.x = e.clientX
    mouse.y = e.clientY
  }
  const onMouseUp = () => {
    if (mouse?.moved) { suppressClick = true; setTimeout(() => { suppressClick = false }, 0) } // the click that ends a drag selects nothing
    endMouse()
  }
  const onClick = (e: MouseEvent) => { if (suppressClick) { suppressClick = false; e.stopPropagation(); e.preventDefault() } }
  const onMouseCompat = (e: MouseEvent) => { if (mouse?.moved) e.stopPropagation() } // the engine's mouse listeners must not also treat the drag as a drag
  document.addEventListener('pointerdown', onMouseDown, opts)
  document.addEventListener('pointermove', onMouseMove, opts)
  document.addEventListener('pointerup', onMouseUp, opts)
  document.addEventListener('pointercancel', reset, opts)
  document.addEventListener('lostpointercapture', endMouse, opts)
  document.addEventListener('mousemove', onMouseCompat, opts)
  document.addEventListener('click', onClick, opts)
  document.addEventListener('keydown', onKey)
  window.addEventListener('blur', reset)
  document.addEventListener('visibilitychange', reset)
  installed = () => {
    document.removeEventListener('touchstart', onStart, opts)
    document.removeEventListener('touchmove', onMove, opts)
    document.removeEventListener('touchend', onEnd, opts)
    document.removeEventListener('touchcancel', reset, opts)
    document.removeEventListener('pointerdown', onMouseDown, opts)
    document.removeEventListener('pointermove', onMouseMove, opts)
    document.removeEventListener('pointerup', onMouseUp, opts)
    document.removeEventListener('pointercancel', reset, opts)
    document.removeEventListener('lostpointercapture', endMouse, opts)
    document.removeEventListener('mousemove', onMouseCompat, opts)
    document.removeEventListener('click', onClick, opts)
    document.removeEventListener('keydown', onKey)
    window.removeEventListener('blur', reset)
    document.removeEventListener('visibilitychange', reset)
    installed = undefined
    reset()
  }
  return installed
}
