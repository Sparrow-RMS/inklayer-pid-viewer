import type { ReviewedNode } from '../components/ChatPanel'
import { pickNodeColor } from './annotationFromNode'
import type { ZoomRegion } from './viewportZoom'

/** The zoom region id of a node. The dock, the chat chip, the Nodes menu and the outline box all read "the active node" from the active zoom, so they cannot disagree. */
export const nodeRegionId = (nodeNumber: number) => `node:${nodeNumber}`
/** The node number of an active zoom id, or null when the active zoom is not a node. */
export const nodeNumberOf = (zoomId: string | undefined) => (zoomId?.startsWith('node:') ? Number(zoomId.slice(5)) : null)

/** The part of the drawing a node covers, as a zoom region (page fractions). */
export function nodeRegion(node: ReviewedNode): ZoomRegion {
  let x: number, y: number, w: number, h: number
  if (node.shapeType === 'path') {
    const xs = node.path.map((p) => p.x)
    const ys = node.path.map((p) => p.y)
    x = Math.min(...xs); y = Math.min(...ys); w = Math.max(...xs) - x; h = Math.max(...ys) - y
  } else ({ x, y, width: w, height: h } = node.bbox)
  return { id: nodeRegionId(node.nodeNumber), label: `N${node.nodeNumber}`, page: node.pageIndex, bbox: [x, y, w, h], color: pickNodeColor(node.colorIndex), tag: `N${node.nodeNumber}` }
}
