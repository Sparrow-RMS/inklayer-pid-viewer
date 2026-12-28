import Konva from 'konva'
import type { Node } from 'konva/lib/Node'
import { pickNodeColor } from './annotationFromNode'
import type { NodeDrawingPreview } from './reviewApi'

const svgElement = <K extends keyof SVGElementTagNameMap>(name: K) =>
  document.createElementNS('http://www.w3.org/2000/svg', name)

export function hideOriginalNodeRoutes(annotationIds: Set<string>) {
  const shapes = Konva.stages.flatMap(stage => stage.find((node: Node) => annotationIds.has(node.id()) && node.visible()))
  for (const shape of shapes) shape.hide()
  return () => { for (const shape of shapes) shape.show() }
}

export function drawNodeRoutePreview(overlay: HTMLElement, routes: NodeDrawingPreview['routes']) {
  const svg = svgElement('svg')
  svg.style.cssText = 'position:absolute;overflow:visible'
  svg.setAttribute('aria-hidden', 'true')
  const markers = svgElement('defs')
  svg.append(markers)
  const paths = routes.map((route, index) => {
    const color = pickNodeColor(Number(/^N(\d+)$/.exec(route.nodeId)?.[1] || 1) - 1)
    const line = svgElement('polyline')
    line.dataset.nodeRoute = route.id
    line.dataset.nodeId = route.nodeId
    line.dataset.role = route.role
    line.setAttribute('fill', 'none')
    line.setAttribute('stroke', color)
    line.setAttribute('stroke-width', route.role === 'before' ? '8' : '4')
    line.setAttribute('stroke-linejoin', 'round')
    line.setAttribute('stroke-linecap', 'round')
    if (route.role === 'before') line.setAttribute('stroke-dasharray', '12 8')
    const marker = route.flow === false ? null : svgElement('marker')
    if (marker) {
      marker.id = `review-route-arrow-${index}`
      marker.setAttribute('orient', 'auto')
      marker.setAttribute('markerUnits', 'userSpaceOnUse')
      marker.setAttribute('viewBox', '0 0 12 12')
      marker.setAttribute('refX', '11')
      marker.setAttribute('refY', '6')
      const head = svgElement('path')
      head.setAttribute('d', 'M 0 1 L 11 6 L 0 11 Z')
      head.setAttribute('fill', color)
      marker.append(head)
      markers.append(marker)
      line.setAttribute('marker-end', `url(#${marker.id})`)
    }
    svg.append(line)
    return { line, marker, points: route.points, role: route.role }
  })
  overlay.append(svg)
  return (left: number, top: number, width: number, height: number, scale: number) => {
    Object.assign(svg.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` })
    for (const { line, marker, points, role } of paths) {
      line.setAttribute('points', points.map(p => `${p.x * width},${p.y * height}`).join(' '))
      const size = String(Math.max(11, scale * (role === 'before' ? 14 : 12)))
      marker?.setAttribute('markerWidth', size)
      marker?.setAttribute('markerHeight', size)
    }
  }
}
