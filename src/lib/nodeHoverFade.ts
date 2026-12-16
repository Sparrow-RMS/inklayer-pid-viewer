import Konva from 'konva'

// Same name annotationFromNode.ts mirrors from inklayer-react.
const GROUP = 'InkLayer_Annotator_shape_group'
const FADED = 0.12
const SECONDS = 0.18

/**
 * Fades a node's group (chip and shapes) while the pointer is over its chip or strokes, so the drawing behind
 * shows. inklayer-react has no hover callback and its chips do not listen, so this hit-tests on mousemove over
 * the host element instead of attaching per-node Konva listeners: nothing to re-attach after a repaint, zoom or
 * page change. The group's opacity is put back before any press (select, export, save) so a faded value is never
 * serialized. Returns the cleanup.
 */
export function installNodeHoverFade(host: HTMLElement, isNode: (id: string) => boolean): () => void {
  const faded = new Set<Konva.Group>()
  const tweens = new Map<Konva.Group, Konva.Tween>()

  const setOpacity = (g: Konva.Group, opacity: number, instant: boolean) => {
    tweens.get(g)?.destroy()
    tweens.delete(g)
    if (instant || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      g.opacity(opacity)
      g.getLayer()?.batchDraw()
      return
    }
    const tween = new Konva.Tween({ node: g, opacity, duration: SECONDS, easing: Konva.Easings.EaseInOut, onFinish: () => { tween.destroy(); tweens.delete(g) } })
    tweens.set(g, tween)
    tween.play()
  }
  const restoreAll = () => {
    faded.forEach((g) => setOpacity(g, 1, true))
    faded.clear()
  }

  const hovered = (e: MouseEvent): Set<Konva.Group> => {
    const out = new Set<Konva.Group>()
    if (e.buttons) return out // dragging or panning
    for (const stage of Konva.stages) {
      if (!host.contains(stage.container())) continue
      stage.setPointersPositions(e)
      const pos = stage.getPointerPosition()
      if (!pos) continue
      const selected = (stage.find('Transformer') as Konva.Transformer[]).flatMap((t) => t.nodes())
      const usable = (g: Konva.Group) => isNode(g.id()) && !selected.some((n) => n === g || g.isAncestorOf(n))
      const hit = stage.getIntersection(pos)?.findAncestor(`.${GROUP}`, true) as Konva.Group | undefined
      if (hit && usable(hit)) out.add(hit)
      for (const g of stage.find<Konva.Group>(`.${GROUP}`)) {
        const r = g.findOne('Label')?.getClientRect()
        if (r && usable(g) && pos.x >= r.x && pos.x <= r.x + r.width && pos.y >= r.y && pos.y <= r.y + r.height) out.add(g)
      }
    }
    return out
  }

  let frame = 0
  const onMove = (e: MouseEvent) => {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      const now = hovered(e)
      faded.forEach((g) => { if (!now.has(g)) { setOpacity(g, 1, false); faded.delete(g) } })
      now.forEach((g) => { if (!faded.has(g)) { setOpacity(g, FADED, false); faded.add(g) } })
    })
  }
  const onLeave = () => { cancelAnimationFrame(frame); faded.forEach((g) => setOpacity(g, 1, false)); faded.clear() }
  const onPress = () => { cancelAnimationFrame(frame); restoreAll() }

  host.addEventListener('mousemove', onMove)
  host.addEventListener('mouseleave', onLeave)
  document.addEventListener('pointerdown', onPress, true)
  return () => {
    host.removeEventListener('mousemove', onMove)
    host.removeEventListener('mouseleave', onLeave)
    document.removeEventListener('pointerdown', onPress, true)
    cancelAnimationFrame(frame)
    restoreAll()
    tweens.forEach((t) => t.destroy())
    tweens.clear()
  }
}
