import Konva from 'konva'
import type { PdfAnnotatorProps } from 'inklayer-react'
import type { ProposedNode } from '../components/ChatPanel'
import { chevronPoints } from './chevrons'

export type Annotation = NonNullable<PdfAnnotatorProps['initialAnnotations']>[number]

export type NodeReviewState = 'pending' | 'accepted'

export interface PageDimensions {
  /** pdfjs viewport size at scale 1 (CSS pixels) — this is also the
   *  coordinate space InkLayer's Konva canvas uses internally, top-left
   *  origin, no zoom baked in. */
  width: number
  height: number
}

// Must match inklayer-react's internal SHAPE_GROUP_NAME
// (src/extensions/annotator/painter/const.ts) — annotations are only
// recognized as its shape-group type if the wrapping Konva.Group has this
// exact name.
const SHAPE_GROUP_NAME = 'InkLayer_Annotator_shape_group'

const STROKE_WIDTH = 2
// Paths are the primary way nodes get marked (tracing the pipe route, like a
// highlighter), so they read better a bit bolder than a thin rect outline.
const PATH_STROKE_WIDTH = 3
const OPACITY = 1
const CHIP_HEIGHT = 24 // 13px text + 2 x 4px padding, rounded up
// A node not yet accepted is drawn dashed; accepting it swaps to a solid
// stroke, same color/position/id — a visual state change, not a new shape.
const PENDING_DASH = [10, 6]
const HALO_EXTRA = 4 // the white halo under a route is this much wider than the line
const CHEVRON_GAP = 100

// Validated categorical palette (dataviz skill, references/palette.md) — 8
// slots pass adjacent-pair CVD/contrast gates in both modes. Past 8 nodes
// this cycles, which trades strict distinguishability for "good enough to
// segregate a handful of shapes that already carry their own text label."
const NODE_COLORS_LIGHT = [
  '#2a78d6', // blue
  '#eb6834', // orange
  '#1baf7a', // aqua
  '#eda100', // yellow
  '#e87ba4', // magenta
  '#008300', // green
  '#4a3aa7', // violet
  '#e34948', // red
]
const NODE_COLORS_DARK = [
  '#3987e5',
  '#d95926',
  '#199e70',
  '#c98500',
  '#d55181',
  '#008300',
  '#9085e9',
  '#e66767',
]

export function pickNodeColor(colorIndex: number): string {
  const theme = typeof document === 'undefined' ? undefined : document.documentElement.dataset.theme
  const isDark = theme === 'dark' || (!theme && typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches)
  const palette = isDark ? NODE_COLORS_DARK : NODE_COLORS_LIGHT
  return palette[colorIndex % palette.length]
}

const cssVar = (name: string) => (typeof document === 'undefined' ? '' : getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || undefined

/** The "N3" label on a node's box (the design system's node chip, drawn on the canvas). Added after the shape so the shape stays the group's first child. */
function addChip(group: Konva.Group, chip: { x: number; y: number; text: string }, color: string) {
  const label = new Konva.Label({ x: chip.x, y: chip.y, listening: false })
  label.add(new Konva.Tag({ fill: cssVar('--ds-surface') ?? 'white', stroke: color, strokeWidth: 2, cornerRadius: 4, strokeScaleEnabled: false }))
  label.add(new Konva.Text({ text: chip.text, fontFamily: 'JetBrains Mono, monospace', fontSize: 13, fontStyle: '500', fill: cssVar('--ds-ink') ?? 'black', padding: 4 }))
  group.add(label)
}

function hexToRgba(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16)
  const r = (n >> 16) & 255
  const g = (n >> 8) & 255
  const b = n & 255
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

/**
 * Builds the same Konva.Group/Konva.Rect serialization InkLayer's own
 * rectangle tool produces when a human draws one (see
 * EditorRectangle.mouseDownHandler / Editor.dispatchAddEvent upstream).
 * initialAnnotations round-trips through the legacy IAnnotationStore shape
 * internally (features/annotator/index.tsx → annotationsToStores), which
 * reads `extensions.konva.serialized` for what to actually draw — without a
 * real Konva group there, nothing renders even though the annotation is
 * otherwise valid.
 */
function buildRectGroup(
  id: string,
  rect: { x: number; y: number; width: number; height: number },
  color: string,
  review: NodeReviewState,
  chipText?: string,
) {
  const group = new Konva.Group({ draggable: false, name: SHAPE_GROUP_NAME, id })
  group.add(
    new Konva.Rect({
      x: rect.x,
      y: rect.y,
      width: rect.width,
      height: rect.height,
      strokeScaleEnabled: false,
      visible: true,
      stroke: color,
      strokeWidth: STROKE_WIDTH,
      dash: review === 'pending' ? PENDING_DASH : undefined,
      opacity: OPACITY,
    }),
  )
  // Above the top-left corner, or inside it when the box touches the top of the page.
  if (chipText) addChip(group, { x: rect.x, y: rect.y >= CHIP_HEIGHT ? rect.y - CHIP_HEIGHT : rect.y, text: chipText }, color)
  return group
}

/**
 * Same idea, but for a node traced along its process flow path — points
 * ordered upstream-to-downstream, with an arrowhead at the end showing flow
 * direction. Konva.Arrow accepts a multi-point `points` array just like
 * Konva.Line (it draws the pointer off the final segment's direction), so
 * this is EditorArrow's shape with more than two points, no smoothing (no
 * `tension`) so it stays sharp through 90° pipe bends instead of rounding
 * them off.
 */
function buildPathGroup(
  id: string,
  points: { x: number; y: number }[],
  color: string,
  review: NodeReviewState,
  arrow = true,
  chipText?: string,
) {
  const group = new Konva.Group({ draggable: false, name: SHAPE_GROUP_NAME, id })
  const line = points.map((p, i) => `${i ? 'L' : 'M'}${p.x} ${p.y}`).join(' ')
  group.add(
    new Konva.Arrow({
      points: points.flatMap((p) => [p.x, p.y]),
      stroke: color,
      fill: color,
      strokeWidth: PATH_STROKE_WIDTH,
      dash: review === 'pending' ? PENDING_DASH : undefined,
      // No arrowhead where the flow direction isn't known: a wrong arrow is worse than none.
      pointerLength: arrow ? 12 : 0,
      pointerWidth: arrow ? 12 : 0,
      lineCap: 'round',
      lineJoin: 'round',
      hitStrokeWidth: 20,
      strokeScaleEnabled: false,
      visible: true,
      opacity: OPACITY,
    }),
  )
  // Halo: a white line drawn behind everything already on the layer, so the arrow stays the group's first
  // child (InkLayer's export and transformer read children[0]) yet is readable over black linework.
  // Path rather than Line/Arrow: the export's line writer only reads those two.
  group.add(new Konva.Path({ data: line, stroke: 'white', strokeWidth: PATH_STROKE_WIDTH + HALO_EXTRA, lineCap: 'round', lineJoin: 'round', strokeScaleEnabled: false, globalCompositeOperation: 'destination-over', listening: false }))
  // Chevrons along the route show the flow where it is known (the same rule as the arrowhead).
  if (arrow) {
    const chevrons = chevronPoints(points.map((p): [number, number] => [p.x, p.y]), CHEVRON_GAP).map(({ x, y, angle }) => {
      const [c, s] = [Math.cos((angle * Math.PI) / 180), Math.sin((angle * Math.PI) / 180)]
      return [[-5, -6], [3, 0], [-5, 6]].map(([u, v], i) => `${i ? 'L' : 'M'}${x + u * c - v * s} ${y + u * s + v * c}`).join(' ')
    })
    if (chevrons.length) group.add(new Konva.Path({ data: chevrons.join(' '), stroke: color, strokeWidth: PATH_STROKE_WIDTH, lineCap: 'round', lineJoin: 'round', strokeScaleEnabled: false, listening: false, opacity: OPACITY }))
  }
  if (chipText && points[0]) addChip(group, { x: points[0].x, y: Math.max(0, points[0].y - CHIP_HEIGHT), text: chipText }, color)
  return group
}

/**
 * A traced route as an Annotation. kind 'line' (InkLayer's own arrow tool,
 * P.ARROW / pdfjs LINE) rather than 'ink': Export PDF picks its writer from
 * the kind, and the Ink writer only reads Konva.Line children, so it silently
 * dropped these Konva.Arrow shapes and exported empty markups. The Line
 * writer handles multi-point arrows, arrowhead included.
 */
function routeAnnotation(
  id: string,
  pageIndex: number,
  points: { x: number; y: number }[],
  color: string,
  review: NodeReviewState,
  meta: Annotation['meta'],
  hazopNode: Record<string, unknown>,
  arrow = true,
  chipText?: string,
): Annotation {
  const konvaGroup = buildPathGroup(id, points, color, review, arrow, chipText)
  const serialized = konvaGroup.toJSON()
  const clientRect = Konva.Node.create(serialized).getClientRect()

  return {
    id,
    kind: 'line',
    target: {
      pageIndex,
      geometry: { type: 'path', points, closed: false },
      coordinateSystem: 'pdf-user-space',
    },
    payload: { kind: 'line', arrowStart: false, arrowEnd: arrow },
    appearance: { strokeColor: color, strokeWidth: PATH_STROKE_WIDTH, opacity: OPACITY },
    meta,
    extensions: { konva: { serialized, clientRect }, hazopNode },
  } as Annotation
}

/**
 * Converts a VLM-proposed node (normalized, top-left-origin image fractions)
 * into an InkLayer shape or path Annotation.
 *
 * `id`, `colorIndex`, and `nodeNumber` are supplied by the caller and must
 * stay the same across calls for the same node (e.g. pending → accepted):
 * reusing `id` means the shape already on canvas gets restyled in place on
 * the next remount rather than a second copy being drawn; a stable, unique
 * `nodeNumber` is what lets InkLayer's own hover/selection label ("#N ·
 * Author") read as "#2 · <node name>" instead of an arbitrary, ever-climbing
 * number — its numbering system only overrides numbers it hasn't seen
 * before or that collide, so a number we've already used for this node
 * stays put (see references/annotation_numbering.ts upstream).
 */
export function nodeToAnnotation(
  node: ProposedNode,
  pageDims: PageDimensions,
  author: { id: string; name: string },
  colorIndex: number,
  id: string,
  review: NodeReviewState,
  nodeNumber: number,
): Annotation {
  const color = pickNodeColor(colorIndex)
  const meta = {
    authorId: { id: author.id, name: node.label }, // InkLayer's hover label reads "#<number> · <name>"
    referenceNumber: nodeNumber,
    createdAt: new Date().toISOString(),
    isNative: false,
    source: 'inklayer' as const,
  }
  const hazopNode = { label: node.label, description: node.description, review }

  if (node.shapeType === 'path') {
    const points = node.path.map((p) => ({ x: p.x * pageDims.width, y: p.y * pageDims.height }))
    return routeAnnotation(id, node.pageIndex, points, color, review, meta, hazopNode, true, `N${nodeNumber}`)
  }

  const rect = {
    x: node.bbox.x * pageDims.width,
    y: node.bbox.y * pageDims.height,
    width: node.bbox.width * pageDims.width,
    height: node.bbox.height * pageDims.height,
  }

  const konvaGroup = buildRectGroup(id, rect, color, review, `N${nodeNumber}`)
  const serialized = konvaGroup.toJSON()
  const clientRect = Konva.Node.create(serialized).getClientRect()

  return {
    id,
    kind: 'shape',
    target: {
      pageIndex: node.pageIndex,
      geometry: { type: 'rect', rect },
      coordinateSystem: 'pdf-user-space',
    },
    payload: { kind: 'shape', shape: 'rect' },
    appearance: { strokeColor: color, fillColor: hexToRgba(color, 0.15), strokeWidth: STROKE_WIDTH, opacity: OPACITY },
    meta,
    extensions: { konva: { serialized, clientRect }, hazopNode },
  } as Annotation
}

// The open-questions review highlights an item's entities in cyan, apart from the node palette.
const FOCUS_COLOR = '#06b6d4'

/** A solid cyan rect over one entity bbox (page fractions), for the review's highlight. */
export function focusBoxAnnotation(
  id: string,
  pageIndex: number,
  box: { x: number; y: number; width: number; height: number },
  pageDims: PageDimensions,
  author: { id: string; name: string },
  label: string,
): Annotation {
  const rect = { x: box.x * pageDims.width, y: box.y * pageDims.height, width: box.width * pageDims.width, height: box.height * pageDims.height }
  const serialized = buildRectGroup(id, rect, FOCUS_COLOR, 'accepted').toJSON()
  return {
    id,
    kind: 'shape',
    target: { pageIndex, geometry: { type: 'rect', rect }, coordinateSystem: 'pdf-user-space' },
    payload: { kind: 'shape', shape: 'rect' },
    appearance: { strokeColor: FOCUS_COLOR, strokeWidth: STROKE_WIDTH, opacity: OPACITY },
    meta: { authorId: { id: author.id, name: label }, createdAt: new Date().toISOString(), isNative: false, source: 'inklayer' },
    extensions: { konva: { serialized, clientRect: Konva.Node.create(serialized).getClientRect() } },
  } as Annotation
}

/**
 * Same idea as `nodeToAnnotation`, but for a node produced by the
 * agent's pipeline (agent/, a step3 document) rather than a single shape.
 * The key difference: a clustered HAZOP node can span many
 * lines — step 3 unions its member processes' traced routes, and a
 * consolidated node (e.g. "the whole ST-V305 train") can carry dozens — so
 * one node maps to an ARRAY of annotations here, not one. They share a
 * common `idPrefix` (so pending → accepted restyles the same shapes rather
 * than drawing new ones), the same color, and the same `nodeNumber`, so they
 * read as one logical node on canvas and in the merge menu despite being
 * several underlying Konva shapes.
 *
 * A node with no traced line at all (a pure equipment/utility function, e.g.
 * "instrument air supply") falls back to a single rect over its overall
 * extent — the same fallback `nodeToAnnotation` uses, so every node is
 * guaranteed at least one visible shape.
 */
export function hazopNodeToAnnotations(
  node: Extract<ProposedNode, { shapeType: 'hazop' }>,
  pageDims: PageDimensions,
  author: { id: string; name: string },
  colorIndex: number,
  idPrefix: string,
  review: NodeReviewState,
  nodeNumber: number,
): Annotation[] {
  const color = pickNodeColor(colorIndex)
  const meta = {
    authorId: { id: author.id, name: node.label }, // InkLayer's hover label reads "#<number> · <name>"
    referenceNumber: nodeNumber,
    createdAt: new Date().toISOString(),
    isNative: false,
    source: 'inklayer' as const,
  }
  const hazopNode = { label: node.label, description: node.description, review, categories: node.categories }

  if (node.routes.length > 0) {
    return node.routes.map((route, i) => {
      const id = `${idPrefix}-r${i}`
      const points = route.points.map((p) => ({ x: p.x * pageDims.width, y: p.y * pageDims.height }))
      // Traced routes say whether their direction is known; the model's own
      // routes are always drawn upstream-first.
      return routeAnnotation(id, node.pageIndex, points, color, review, meta, { ...hazopNode, entityId: route.entityId }, route.flow ?? true, i === 0 ? `N${nodeNumber}` : undefined)
    })
  }

  const id = `${idPrefix}-rect`
  const rect = {
    x: node.bbox.x * pageDims.width,
    y: node.bbox.y * pageDims.height,
    width: node.bbox.width * pageDims.width,
    height: node.bbox.height * pageDims.height,
  }

  const konvaGroup = buildRectGroup(id, rect, color, review, `N${nodeNumber}`)
  const serialized = konvaGroup.toJSON()
  const clientRect = Konva.Node.create(serialized).getClientRect()

  return [
    {
      id,
      kind: 'shape',
      target: {
        pageIndex: node.pageIndex,
        geometry: { type: 'rect', rect },
        coordinateSystem: 'pdf-user-space',
      },
      payload: { kind: 'shape', shape: 'rect' },
      appearance: { strokeColor: color, fillColor: hexToRgba(color, 0.15), strokeWidth: STROKE_WIDTH, opacity: OPACITY },
      meta,
      extensions: { konva: { serialized, clientRect }, hazopNode },
    } as Annotation,
  ]
}
