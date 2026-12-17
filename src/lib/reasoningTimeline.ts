import type { HarnessStep, HarnessZoom } from './harnessApi'
import type { ZoomRegion } from './viewportZoom'

// The Reasoning card's data and its pure timeline builder (no React: unit-tested from e2e/reasoningTimeline.spec.ts).

/** Who made an event. Traces from before sub-agents were attributed lack all three. */
interface Origin {
  /** 'main' or one key per sub-agent ('a1', 'a2'...). */
  agentKey?: string
  /** For a sub-agent event: the main-agent start step that owns that sub-agent (may change as its evidence grows). */
  parentId?: string | null
  agentName?: string | null
}
export type StepItem = { type: 'step'; id: string; order: number; heading: string; text: string; regionName?: string | null } & Origin
export type ZoomItem = { type: 'zoom'; order: number; region: string | null } & ZoomRegion & Origin
/** One event of the run's timeline (`order` is shared by steps and zooms). */
export type ReasoningItem = StepItem | ZoomItem

const MAX_STEPS = 300

/** The id the viewer knows a zoom point by: runs number their zoom points alike (z1, z2...), so the run id qualifies it. */
export const zoomKey = (runId: string, id: string) => `${runId}:${id}`

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

export const toReasoningItem = (e: HarnessStep | HarnessZoom): ReasoningItem => {
  const origin = { agentKey: e.agentKey, parentId: e.parentId, agentName: e.agentName }
  return e.type === 'step'
    ? { type: 'step', id: e.id, order: e.order, heading: e.heading, text: e.text, regionName: e.regionName, ...origin }
    : { type: 'zoom', id: e.id, order: e.order, region: e.region, label: e.label, page: e.page, bbox: e.bbox, ...origin }
}

/** Adds (or replaces, by id) an item and keeps the list in `order`, with at most MAX_STEPS steps. */
export function addReasoningItem(items: ReasoningItem[], item: ReasoningItem): ReasoningItem[] {
  const next = [...items.filter((i) => !(i.type === item.type && i.id === item.id)), item].sort((a, b) => a.order - b.order)
  const oldest = next.find((i) => i.type === 'step')
  return next.filter((i) => i.type === 'step').length > MAX_STEPS ? next.filter((i) => i !== oldest) : next
}

export type TimelineRow =
  | { kind: 'step'; key: string; depth: 0 | 1; /** Counts in display order, nested rows included. */ n: number; heading: string; /** '' when it adds nothing to the heading. */ text: string }
  | { kind: 'zooms'; key: string; depth: 0 | 1; label: string; zooms: ZoomItem[] }

type Block =
  | { kind: 'step'; key: string; heading: string; text: string; kids: Block[]; count: number }
  | { kind: 'zooms'; key: string; label: string; zooms: ZoomItem[] }

const isMain = (i: ReasoningItem) => !i.agentKey || i.agentKey === 'main'
const norm = (s: string) => s.trim().replace(/\.$/, '').toLowerCase()

/**
 * The run as display rows. Main-agent events keep their order; a sub-agent's events are nested under the main step
 * that owns it (a synthetic 'Sub-agent N' row when none is known) and named by their zoom group's label.
 * Consecutive childless rows with one heading merge ('6 sub-agents started', 'Heading ×3').
 */
export function buildTimeline(items: ReasoningItem[]): TimelineRow[] {
  const sorted = [...items].sort((a, b) => a.order - b.order)
  const mainStepIds = new Set(sorted.filter((i) => isMain(i) && i.type === 'step').map((i) => (i as StepItem).id))
  const subs = new Map<string, { n: number; name?: string; owner?: string; events: ReasoningItem[] }>()
  for (const item of sorted) {
    if (isMain(item)) continue
    const sub = subs.get(item.agentKey!) ?? { n: Number(item.agentKey!.replace(/\D/g, '')) || subs.size + 1, events: [] }
    subs.set(item.agentKey!, sub)
    sub.events.push(item)
    if (item.parentId) sub.owner = item.parentId // the latest one wins
    if (item.agentName) sub.name = item.agentName
  }

  const main: ReasoningItem[] = sorted.filter(isMain)
  const owned = new Map<string, string[]>() // owner step id -> its sub-agents' keys
  for (const [key, sub] of subs) {
    if (!sub.owner || !mainStepIds.has(sub.owner)) {
      sub.owner = `sub:${key}` // no known owner: a row of its own where its first event happened
      main.push({ type: 'step', id: sub.owner, order: sub.events[0].order, heading: `Sub-agent ${sub.n}`, text: '', agentKey: 'main' })
    }
    owned.set(sub.owner, [...(owned.get(sub.owner) ?? []), key])
  }
  main.sort((a, b) => a.order - b.order)
  const regionOf = new Map(main.filter((i): i is StepItem => i.type === 'step').map((i) => [i.id, i.regionName]))

  const label = (zooms: ZoomItem[]) => {
    const key = zooms[0].agentKey
    if (key === undefined) return `Zoomed into ${zooms[0].region ?? 'the drawing'}` // before sources were attributed
    const sub = subs.get(key)
    const name = sub && (sub.name ?? regionOf.get(sub.owner!))
    return `${sub ? `Sub-agent ${sub.n}${name ? ` · ${name}` : ''}` : 'Main agent'} · ${plural(zooms.length, 'zoom point')}`
  }
  /** Steps become rows; consecutive zooms of one source (and, in old traces, one region) become one group. */
  const blocksOf = (events: ReasoningItem[]): Block[] => {
    const blocks: Block[] = []
    for (const e of events) {
      const last = blocks[blocks.length - 1]
      if (e.type === 'step') {
        const kids = (owned.get(e.id) ?? []).flatMap((key) => blocksOf(subs.get(key)!.events))
        const text = norm(e.text) === norm(e.heading) ? '' : e.text.trim()
        blocks.push({ kind: 'step', key: `s-${e.id}`, heading: e.heading, text, kids, count: 1 })
      } else if (last?.kind === 'zooms' && last.zooms[0].agentKey === e.agentKey && (e.agentKey !== undefined || last.zooms[0].region === e.region)) {
        last.zooms.push(e)
      } else blocks.push({ kind: 'zooms', key: `z-${e.agentKey ?? ''}-${e.id}`, label: '', zooms: [e] })
    }
    for (const b of blocks) if (b.kind === 'zooms') b.label = label(b.zooms)
    return blocks.reduce<Block[]>((merged, b) => {
      const prev = merged[merged.length - 1]
      if (b.kind === 'step' && prev?.kind === 'step' && !b.kids.length && !prev.kids.length && prev.heading === b.heading) prev.count++
      else merged.push(b)
      return merged
    }, [])
  }

  const rows: TimelineRow[] = []
  let n = 0
  const emit = (blocks: Block[], depth: 0 | 1) => {
    for (const b of blocks) {
      if (b.kind === 'zooms') { rows.push({ kind: 'zooms', key: b.key, depth, label: b.label, zooms: b.zooms }); continue }
      const merged = b.count > 1
      const heading = !merged ? b.heading : norm(b.heading) === 'sub-agent started' ? `${b.count} sub-agents started` : `${b.heading} ×${b.count}`
      rows.push({ kind: 'step', key: b.key, depth, n: ++n, heading, text: merged ? '' : b.text })
      emit(b.kids, 1)
    }
  }
  emit(blocksOf(main), 0)
  return rows
}
