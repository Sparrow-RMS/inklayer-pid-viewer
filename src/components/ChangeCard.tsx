import { useRef, useState } from 'react'
import { cardPreview, type Card, type CardPreview, type Entity, type FocusDrawing, type FocusItem } from '../lib/reviewApi'
import { changeLines } from '../lib/changeDiff'
import { focusSequence } from '../lib/focusSequence'
import './ReviewCards.css'

type Props = {
  jobId: string; card: Card; entities: Entity[]
  /** All cards of the review, to name the ones this card must be accepted with. */
  cards: Card[]
  /** The drawing items this card is about: its own ids, else its question's items. */
  focusIds: string[]
  onFocus: FocusDrawing
  onDecide: (id: string, action: 'accept' | 'reject' | 'undo') => Promise<void>
  selected: boolean
  onSelect: (checked: boolean) => void
  grouped?: boolean
}

// The ids a tag is matched by, as the server's normalize_tag.
const norm = (tag: unknown) => String(tag ?? '').toUpperCase().replace(/[\s\-_./\\]/g, '')

const nodeModes = ['Both', 'A · Before', 'B · After'] as const
type NodeMode = (typeof nodeModes)[number]

function nodeDiff(preview: CardPreview) {
  const memberships = (rows: CardPreview['before']['nodes']) => new Map(rows.flatMap(node =>
    typeof node.localId === 'string' && Array.isArray(node.entityIds)
      ? [[node.localId, new Set<string>(node.entityIds)] as const] : []))
  const before = memberships(preview.before.nodes)
  const after = memberships(preview.after.nodes)
  return [...new Set([...before.keys(), ...after.keys()])].flatMap(id => {
    const current = before.get(id) ?? new Set<string>()
    const proposed = after.get(id) ?? new Set<string>()
    const removed = [...current].filter(e => !proposed.has(e))
    const added = [...proposed].filter(e => !current.has(e))
    return removed.length || added.length
      ? [{ id, removed, added, unchanged: [...current].filter(e => proposed.has(e)) }] : []
  })
}

export default function ChangeCard({ jobId, card, entities, cards, focusIds, onFocus, onDecide, selected, onSelect, grouped = false }: Props) {
  const [open, setOpen] = useState(false)
  const [preview, setPreview] = useState<CardPreview | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const latest = useRef(0) // this card's own latest click
  const overlaySequence = useRef(0)
  const [nodeMode, setNodeMode] = useState<NodeMode>('Both')
  const [focusedNode, setFocusedNode] = useState<string | null>(null)
  if (card.change.type === 'no_change') {
    const reason = card.change.value?.reason
    return <article className="review-card">
      <strong>No change needed · {card.itemId}</strong>
      <p>{typeof reason === 'string' ? reason : card.change.reason}</p>
    </article>
  }
  const connection = card.change.type === 'set_connection'
  const moving = card.change.type === 'move_to_node'
  const differences = moving && preview ? nodeDiff(preview) : []
  const nodeId = grouped ? String(card.change.target?.node) : null
  const sourceNodes = differences.filter(row => row.removed.length).map(row => row.id)
  const destination = typeof card.change.value?.node === 'string' ? card.change.value.node : null
  const CardContainer = grouped ? 'div' : 'article'
  const nodeItems = (rows: typeof differences, mode: NodeMode): FocusItem[] => {
    const byId = new Map(entities.map(e => [e.agentId, e.id]))
    const items: FocusItem[] = []
    for (const role of ['about', 'before', 'after'] as const) {
      if ((role === 'before' && mode === 'B · After') || (role === 'after' && mode === 'A · Before')) continue
      const key = ({ about: 'unchanged', before: 'removed', after: 'added' } as const)[role]
      for (const agentId of new Set(rows.flatMap(row => row[key]))) {
        const id = byId.get(agentId)
        if (id) items.push({ id, role })
      }
    }
    return items
  }
  const showNodes = (p: CardPreview, rows: typeof differences, mode: NodeMode, zoom: boolean, focusOnly = false) => {
    const items = nodeItems(rows, mode)
    const nodeIds = new Set(rows.map(row => row.id))
    const routes = (['before', 'after'] as const).flatMap(role => {
      if ((role === 'before' && mode === 'B · After') || (role === 'after' && mode === 'A · Before')) return []
      return (p.nodeRoutes?.[role] ?? []).filter(route => nodeIds.has(route.nodeId)).map(route => ({ ...route, role }))
    })
    const routePage = routes.some(route => route.pageIndex === 0)
    const boxes = items.filter(item => (!focusOnly || item.role !== 'about') && (!routePage || (
      item.role !== 'about' && entities.find(entity => entity.id === item.id)?.category !== 'line'
    )))
    onFocus(card.itemId, boxes, [], true, zoom, {
      routes,
      reason: card.change.reason,
      anchors: boxes.filter(box => box.role !== 'about').map(box => box.id),
    })
    overlaySequence.current = focusSequence.current
  }
  const ids = (key: string) => { const value = card.change.value?.[key]; return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [] }
  const removed = ids('remove'); const added = ids('add')
  // The drawn ids (page 1, with a box) of the things this change is about: its entity, its node's items, or its interlock's items.
  const anchorIds = (p: CardPreview | null): string[] => {
    const { type, target } = card.change
    const drawn = entities.filter(e => (e.pageIndex ?? 0) === 0 && e.bbox)
    const byAgent = (agentIds: unknown[]) => drawn.filter(e => e.agentId && agentIds.includes(e.agentId)).map(e => e.id)
    if (['set_tag', 'set_field', 'add_flag'].includes(type) && target?.entity) return byAgent([target.entity])
    if (['set_node_value', 'set_node_interlocks', 'add_flag', 'move_to_node'].includes(type) && (target?.node || card.change.value?.node)) {
      const node = String(target?.node ?? card.change.value?.node)
      const row = [...(p?.after.nodes ?? []), ...(p?.before.nodes ?? [])].find(r => r.localId === node)
      return byAgent(Array.isArray(row?.entityIds) ? row.entityIds : [])
    }
    if (['add_interlock', 'set_interlock'].includes(type) && target?.ref) {
      const tags = new Set([norm(target.ref)])
      for (const r of [...(p?.after.interlocks ?? []), ...(p?.before.interlocks ?? [])]) for (const t of [...(Array.isArray(r.causeTags) ? r.causeTags : []), ...(Array.isArray(r.finalElementTags) ? r.finalElementTags : [])]) tags.add(norm(t))
      return drawn.filter(e => tags.has(norm(e.tag))).map(e => e.id)
    }
    return []
  }
  // Connections: red dashed = removed, blue = added, cyan = the subject (so a card always shows it). Others: cyan on the anchors; the label carries red and blue.
  const focusItems = (p: CardPreview | null): FocusItem[] => {
    if (connection) {
      const own: FocusItem[] = entities.filter(e => e.agentId && (removed.includes(e.agentId) || added.includes(e.agentId))).map(e => ({ id: e.id, role: removed.includes(e.agentId!) ? 'before' : 'after' }))
      return [...own, ...focusIds.filter(id => !own.some(i => i.id === id)).map((id): FocusItem => ({ id, role: 'about' }))]
    }
    const anchors = anchorIds(p)
    return (anchors.length ? anchors : focusIds).map((id): FocusItem => ({ id, role: 'about' }))
  }
  // One focus per click, after the preview, so the anchor and label are right on the first zoom.
  const toggle = () => {
    const click = ++focusSequence.current; latest.current = click // shared with every other focus and close, so a late reply for an older click drops itself
    setOpen(!open)
    if (open) return onFocus(null, [])
    if (card.status !== 'pending') return onFocus(card.itemId, focusItems(null))
    // The preview is this card's own, so it lands unless the card was clicked again since; only the drawing waits for the latest click anywhere.
    setNodeMode('Both')
    setFocusedNode(null)
    cardPreview(jobId, card.id).then(p => {
      if (click !== latest.current) return
      setPreview(p)
      if (click !== focusSequence.current) return
      const diff = moving ? nodeDiff(p) : []
      if (diff.length) showNodes(p, diff, 'Both', true)
      else onFocus(card.itemId, focusItems(p), connection ? [] : changeLines(p))
    },
      e => { if (click !== latest.current) return; setError(String(e)); if (click === focusSequence.current) onFocus(card.itemId, focusItems(null)) })
  }
  // Only partners still pending: an accepted or rejected one is no longer a choice.
  const together = card.status === 'pending' ? (card.needsCards ?? []).flatMap(id => { const c = cards.find(c => c.id === id); return c?.status === 'pending' ? [`${c.change.type.replaceAll('_', ' ')} ${Object.values(c.change.target ?? {}).join(' ') || c.itemId}`] : [] }) : []
  return <CardContainer className={grouped ? 'review-node-row' : 'review-card'}
    role={grouped ? 'group' : undefined} aria-label={nodeId ? `Changes for ${nodeId}` : undefined}>
    <button type="button" className="review-card-heading" onClick={toggle} aria-expanded={open}>
      {nodeId ?? `${card.change.type.replaceAll('_', ' ')} · ${card.itemId}`} · {card.status}
    </button>
    {card.change.reason && <p>{card.change.reason}</p>}
    {card.warnings.map((w, i) => <p className="review-warning" key={i}>{w}</p>)}
    {card.findings.map((f, i) => <p className="review-warning" key={i}>{f.severity}: {f.text}</p>)}
    {together.length > 0 && <p className="review-warning">Accept together with{together.length > 1 ? ' one of' : ''}: {together.join(', ')}</p>}
    {card.status === 'pending' && card.change.type !== 'unresolved' && <label><input type="checkbox" checked={selected} onChange={e => onSelect(e.target.checked)} /> Check with others</label>}
    {open && <div>
      {preview && differences.length > 0 ? <div className="review-node-diff">
        {destination && sourceNodes.length > 0 && <div className="review-move-scope">
          <strong>{sourceNodes.join(', ')} → {destination}</strong>
          <span>One decision applies the removal and addition together.</span>
        </div>}
        <div role="group" aria-label="Node overlay">
          {nodeModes.map(mode => <button type="button" key={mode} aria-pressed={nodeMode === mode} onClick={() => {
            setNodeMode(mode)
            setFocusedNode(null)
            showNodes(preview, differences, mode, overlaySequence.current !== focusSequence.current)
          }}>{mode}</button>)}
        </div>
        <small>{preview.nodeRoutes?.after.length
          ? 'Arrow colors follow the nodes. Dashed · Before. Solid · After.'
          : 'Red dashed · Removed from node. Blue solid · Added to node. Cyan · Unchanged membership.'}</small>
        <ul>{differences.map(row => <li key={row.id}>
          <button type="button" aria-pressed={focusedNode === row.id} onClick={() => {
            setFocusedNode(row.id)
            const mode = row.added.length && row.removed.length ? 'Both' : row.added.length ? 'B · After' : 'A · Before'
            setNodeMode(mode)
            showNodes(preview, [row], mode, true, true)
          }}>
            {row.id} · {[
              row.removed.length && `−${row.removed.length} removed`,
              row.added.length && `+${row.added.length} added`,
            ].filter(Boolean).join(', ')}
          </button>
        </li>)}</ul>
      </div> : <small>{connection ? 'On the drawing: red dashed = before or removed, blue = after or added' + (focusItems(preview).some(i => i.role === 'about') ? ', cyan = the item whose connections change' : '') : 'On the drawing: cyan = the items this change is about. Label: red struck through = before, blue = after.'}</small>}
      {error && <p role="alert">{error}</p>}
      {preview && <div className="review-diff"><div><b>Before</b><pre>{JSON.stringify(preview.before, null, 2)}</pre></div><div><b>Proposed</b><pre>{JSON.stringify(preview.after, null, 2)}</pre></div></div>}
      {!preview && <pre>{JSON.stringify(card.change.value, null, 2)}</pre>}
    </div>}
    <div className="review-card-actions">
      {card.status === 'pending' && card.change.type !== 'unresolved' && <button disabled={busy || !open || !preview || !!error} title={!preview ? 'Open the card and review its preview first' : undefined} onClick={() => { setBusy(true); void onDecide(card.id, 'accept').finally(() => setBusy(false)) }}>{nodeId ? `Accept ${nodeId}` : moving ? 'Accept move' : 'Accept'}</button>}
      {card.status === 'pending' && <button disabled={busy} onClick={() => { setBusy(true); void onDecide(card.id, 'reject').finally(() => setBusy(false)) }}>{nodeId ? `Reject ${nodeId}` : moving ? 'Reject move' : 'Reject'}</button>}
      {card.status === 'accepted' && <button disabled={busy} onClick={() => { setBusy(true); void onDecide(card.id, 'undo').finally(() => setBusy(false)) }}>{nodeId ? `Undo ${nodeId}` : moving ? 'Undo move' : 'Undo'}</button>}
    </div>
  </CardContainer>
}
