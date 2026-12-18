import { useEffect, useLayoutEffect, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { IconButton, Button, Icon, NodeChip } from '../design'
import { pickNodeColor } from '../lib/annotationFromNode'
import { recall, remember } from '../lib/drawingFocus'
import { QUICK_GUIDE_KEY, QUICK_GUIDE_MOUSE, QUICK_GUIDE_TITLE, QUICK_GUIDE_TOUCH } from '../lib/quickGuide'
import { useViewSnapshot } from '../lib/useViewSnapshot'
import { clearZoom, fitSheet, goToPage, zoomBy } from '../lib/viewportZoom'
import type { ReviewedNode } from './ChatPanel'
import './StageOverlay.css'

const STEP = 1.3
const coarse = () => window.matchMedia('(pointer: coarse)').matches

/** Over the drawing: Quick guide card, region tag and the Legend dialog (floating, over the engine's scroll area and not its header rows or thumbnails),
 *  and the right end of the drawing toolbar (page nav, Legend toggle, zoom group), put into the engine's tool row, which keeps the tools on the left. */
export default function StageOverlay({ host, ready, nodes, hideGuide }: {
  /** The element the engine is drawn in. */
  host: RefObject<HTMLElement | null>
  /** Changes when the drawing is (re)built, so the overlay re-measures. */
  ready: unknown
  nodes: ReviewedNode[]
  hideGuide?: boolean
}) {
  const { rel, active, zoomed, page } = useViewSnapshot()
  const [inset, setInset] = useState<{ top: number; left: number; right: number; bottom: number } | null>(null)
  const [guide, setGuide] = useState(() => recall(QUICK_GUIDE_KEY) !== '1')
  const [legend, setLegend] = useState(false)
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  const [legendBox, setLegendBox] = useState<HTMLElement | null>(null)

  // Where the engine's scroll area is inside the host, so cards never cover its toolbar rows or the thumbnail sidebar.
  useLayoutEffect(() => {
    const el = host.current
    const surface = el?.querySelector('.pdfViewer')?.parentElement
    if (!el || !surface) { setInset(null); return }
    const measure = () => {
      const h = el.getBoundingClientRect()
      const s = surface.getBoundingClientRect()
      setInset({ top: s.top - h.top, left: s.left - h.left, right: h.right - s.right, bottom: h.bottom - s.bottom })
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    ro.observe(surface)
    return () => ro.disconnect()
  }, [host, ready])

  // The engine's tool row (its second header row): our pieces go at its right end.
  useLayoutEffect(() => {
    const header = host.current?.querySelector<HTMLElement>("[class*='_viewerContainer-header_']")
    if (!header) { setSlot(null); return }
    const el = document.createElement('div')
    el.className = 'sp-tbar-right'
    header.appendChild(el)
    setSlot(el)
    return () => { el.remove(); setSlot(null) }
  }, [host, ready])

  useEffect(() => {
    if (!legend) return
    const away = (e: PointerEvent) => { if (!legendBox?.contains(e.target as Node) && !slot?.contains(e.target as Node)) setLegend(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.preventDefault(); setLegend(false); slot?.querySelector<HTMLElement>('[aria-controls]')?.focus() } }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc) }
  }, [legend, legendBox, slot])

  const dismiss = () => { setGuide(false); remember(QUICK_GUIDE_KEY, '1') }
  const showTag = zoomed && (active || Math.abs(rel - 1) > 0.01)
  const touch = coarse()
  const pages = host.current?.querySelectorAll('.pdfViewer .page').length || 1
  const tbar = slot && createPortal(
    <>
      <div className="sp-tgroup" role="group" aria-label="Page">
        <IconButton icon="chev-l" label="Previous page" tip="Previous page" disabled={page <= 0} onClick={() => goToPage(page - 1)} />
        <span className="sp-pg">Page {page + 1} / {pages}</span>
        <IconButton icon="chev-r" label="Next page" tip="Next page" disabled={page >= pages - 1} onClick={() => goToPage(page + 1)} />
      </div>
      <span className="sp-tdv" />
      <IconButton icon="help" label="Legend and help" pressed={legend} aria-expanded={legend} aria-controls="sp-legend" tip="Legend and help||Node colours, zoom points, risk colours and shortcuts." onClick={() => setLegend((v) => !v)} />
      <div className="sp-tgroup" role="group" aria-label="Zoom">
        <IconButton icon="minus" label="Zoom out" tip="Zoom out||You can also scroll over the drawing." onClick={() => zoomBy(1 / STEP)} />
        <output className="sp-zval" aria-label="Zoom">{Math.round(rel * 100)}%</output>
        <IconButton icon="plus" label="Zoom in" tip="Zoom in||You can also pinch the drawing." onClick={() => zoomBy(STEP)} />
        <IconButton icon="fit" label="Fit sheet" tip="Fit sheet||Show the whole page. Esc does the same." onClick={() => void fitSheet()} />
      </div>
    </>,
    slot,
  )
  return (
    <>
    {tbar}
    {inset && <div className="sp-layer" style={inset}>
      {guide && !hideGuide && (
        <div className="sp-float sp-guide" role="note">
          <span className="sp-guide-bulb"><Icon name="bulb" /></span>
          <div><b>{QUICK_GUIDE_TITLE}</b>{touch ? QUICK_GUIDE_TOUCH : QUICK_GUIDE_MOUSE}</div>
          <IconButton icon="x" label="Dismiss guide" tip="Dismiss" onClick={dismiss} />
        </div>
      )}
      {showTag && (
        <div className="sp-float sp-rtag ds-zoom-label" data-zoom-id={active?.id}>
          <span role="status" className="ds-zoom-label-text">{active ? active.label : 'Custom view'} · {rel.toFixed(1)}×</span>
          <Button size="sm" onClick={() => void clearZoom()}>Fit sheet</Button>
        </div>
      )}
      {legend && (
        <div ref={setLegendBox} className="sp-float sp-legend" id="sp-legend" role="dialog" aria-label="Legend and help">
          <section>
            <h4>Nodes</h4>
            {nodes.length === 0 && <p>Each node gets its own colour when the analysis proposes them.</p>}
            {nodes.map((n) => (
              <div className="sp-legend-row" key={n.nodeNumber}><NodeChip color={pickNodeColor(n.colorIndex)}>N{n.nodeNumber}</NodeChip>{n.label.replace(/^N\d+\s+/, '')}</div>
            ))}
            <p>A node is a section of the process studied together. {touch ? 'Tap' : 'Click'} one to zoom to it.</p>
          </section>
          <section>
            <h4>Zoom points</h4>
            <p>Green tags in the chat are regions the agent inspected. {touch ? 'Tap' : 'Click'} one to fly there; {touch ? 'tap' : 'click'} again to return.</p>
          </section>
          <section>
            <h4>Risk = severity × likelihood</h4>
            <div className="sp-legend-row"><i style={{ background: 'var(--risk-low)' }} />1–4 Low</div>
            <div className="sp-legend-row"><i style={{ background: 'var(--risk-med)' }} />5–9 Medium</div>
            <div className="sp-legend-row"><i style={{ background: 'var(--risk-high)' }} />10–16 High</div>
            <div className="sp-legend-row"><i style={{ background: 'var(--risk-crit)' }} />17–25 Very high</div>
          </section>
          <section>
            <h4>Shortcuts</h4>
            {touch
              ? <p><kbd>Pinch</kbd> zoom <kbd>Drag</kbd> pan <kbd>Tap</kbd> a node</p>
              : <p><kbd>Scroll</kbd> zoom <kbd>Drag</kbd> pan <kbd>+</kbd> <kbd>-</kbd> zoom <kbd>0</kbd> or <kbd>Esc</kbd> fit sheet <kbd>Arrows</kbd> pan</p>}
          </section>
        </div>
      )}
    </div>}
    </>
  )
}
