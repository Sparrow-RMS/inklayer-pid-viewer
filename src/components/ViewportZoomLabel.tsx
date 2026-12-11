import { useSyncExternalStore } from 'react'
import { clearZoom, getActiveZoom, subscribeZoom } from '../lib/viewportZoom'
import './ViewportZoomLabel.css'

/** Names the region the viewer is zoomed to, with a way back to the whole sheet. Hidden when not zoomed. */
export function ViewportZoomLabel() {
  const zoom = useSyncExternalStore(subscribeZoom, getActiveZoom)
  if (!zoom) return null
  return (
    <div className="ds-zoom-label" data-zoom-id={zoom.id}>
      <span role="status" className="ds-zoom-label-text">{zoom.label} · {zoom.scaleX.toFixed(1)}×</span>
      <button type="button" className="ds-btn" onClick={() => void clearZoom()}>Fit sheet</button>
    </div>
  )
}
