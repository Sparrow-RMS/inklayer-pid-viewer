import type { CardPreview, ChangeLine } from './reviewApi'

export interface FieldChange { kind: 'entities' | 'nodes' | 'interlocks'; id: string; path: string; before: unknown; after: unknown }

const KEYS = { entities: 'id', nodes: 'localId', interlocks: 'ref' } as const
const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
// An empty array takes the element type of the array on the other side, so [] to [{...}] is walked into, not printed whole.
const isStrings = (v: unknown, other?: unknown): boolean => Array.isArray(v) && v.every(x => typeof x === 'string') && !(v.length === 0 && Array.isArray(other) && !isStrings(other))

function walk(before: unknown, after: unknown, path: string, out: { path: string; before: unknown; after: unknown }[]) {
  // A missing key counts as [] against an array, so its first item prints as `key.0`, not the whole array.
  if (before === undefined && Array.isArray(after)) before = []
  if (after === undefined && Array.isArray(before)) after = []
  if (JSON.stringify(before) === JSON.stringify(after)) return
  if (isObject(before) && isObject(after) && !isStrings(before, after) && !isStrings(after, before)) {
    for (const k of new Set([...Object.keys(before), ...Object.keys(after)])) walk(before[k], after[k], path ? `${path}.${k}` : k, out)
  } else out.push({ path, before, after })
}

/** The shared diff of a card's preview (also meant for the Before/Proposed panel): every changed leaf, paired by row key. */
export function fieldDiff(preview: CardPreview): FieldChange[] {
  const out: FieldChange[] = []
  for (const kind of Object.keys(KEYS) as (keyof typeof KEYS)[]) {
    const rows = (side: unknown) => new Map((Array.isArray(side) ? side : []).filter(isObject).map(r => [String(r[KEYS[kind]]), r]))
    const before = rows(preview?.before?.[kind]), after = rows(preview?.after?.[kind])
    for (const id of new Set([...before.keys(), ...after.keys()])) {
      const found: { path: string; before: unknown; after: unknown }[] = []
      const b = before.get(id), a = after.get(id)
      if (!b || !a) found.push({ path: '', before: b, after: a })
      else walk(b, a, '', found)
      out.push(...found.map(f => ({ kind, id, ...f })))
    }
  }
  return out
}

const show = (v: unknown) => typeof v === 'string' ? v : JSON.stringify(v)
const empty = (v: unknown) => v === undefined || v === null || v === ''

/** The label's lines: red old values, blue new ones. */
export function changeLines(preview: CardPreview): ChangeLine[] {
  const kindOf = (ref: string) => (Array.isArray(preview?.after?.interlocks) ? preview.after.interlocks : []).find(r => r?.ref === ref)?.kind
  return fieldDiff(preview).flatMap((c): ChangeLine[] => {
    if (c.path === '') {
      const row = (c.after ?? c.before) as Record<string, unknown>
      return c.after
        ? [{ role: 'after', text: `+ ${row.ref ?? row.localId ?? c.id} ${row.kind ?? ''}`.trim() }]
        : [{ role: 'before', text: `− ${c.id}` }]
    }
    if (isStrings(c.before ?? [], c.after) && isStrings(c.after ?? [], c.before) && (Array.isArray(c.before) || Array.isArray(c.after))) {
      const was = (c.before ?? []) as string[], now = (c.after ?? []) as string[]
      const name = (item: string, sign: string): string => c.path === 'interlockRefs' ? `${sign} ${item} ${kindOf(item) ?? ''}`.trim() : `${sign} ${c.path} ${item}`
      return [...was.filter(i => !now.includes(i)).map(i => ({ role: 'before' as const, text: name(i, '−') })), ...now.filter(i => !was.includes(i)).map(i => ({ role: 'after' as const, text: name(i, '+') }))]
    }
    if (empty(c.before) && empty(c.after)) return [] // '' set on a field that never existed: nothing changed
    return [...(empty(c.before) ? [] : [{ role: 'before' as const, text: `${c.path}: ${show(c.before)}` }]), { role: 'after' as const, text: `${c.path}: ${empty(c.after) ? '(cleared)' : show(c.after)}` }]
  })
}

export interface PlainChange { label: string; was: string; now: string }
const humanize = (path: string) => path.split('.').filter(s => !/^\d+$/.test(s)).join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replaceAll('_', ' ').toLowerCase()

/** The card's Before / Proposed rows in plain words (no JSON, no raw codes). `nameOf` names a row: an item's tag, "Node N1", "Interlock X". */
export function plainChanges(preview: CardPreview, nameOf: (kind: FieldChange['kind'], id: string) => string): PlainChange[] {
  return fieldDiff(preview).flatMap((c): PlainChange[] => {
    const who = nameOf(c.kind, c.id)
    if (c.path === '') {
      const row = (c.after ?? c.before) as Record<string, unknown>
      return c.after ? [{ label: who, was: '(none)', now: `Added ${[row.kind, row.ref ?? row.localId].filter(Boolean).join(' ')}`.trim() }] : [{ label: who, was: 'Present', now: '(removed)' }]
    }
    const list = (v: unknown) => (Array.isArray(v) ? v.join(', ') : '') || '(none)'
    const label = `${who} · ${humanize(c.path)}`
    if (Array.isArray(c.before) || Array.isArray(c.after)) return [{ label, was: list(c.before), now: list(c.after) }]
    if (empty(c.before) && empty(c.after)) return []
    return [{ label, was: empty(c.before) ? '(empty)' : show(c.before), now: empty(c.after) ? '(cleared)' : show(c.after) }]
  })
}
