import { useRef, useState } from 'react'
import Icon from './Icon'
import { cardPreview, type Card, type CardPreview, type Entity, type FocusDrawing, type FocusItem } from '../lib/reviewApi'
import { changeLines, plainChanges } from '../lib/changeDiff'
import { focusSequence, nextFocus } from '../lib/focusSequence'
import { cardHeadline, cardReason, plainCheck } from '../lib/cardText'
import { CardPill } from './CardPill'
import { useRole } from '../lib/role'
import Spinner from '../design/Spinner'
import { tip } from '../design/tooltipCopy'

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
  const { canEditWorksheet } = useRole()
  const [open, setOpen] = useState(false)
  const [preview, setPreview] = useState<CardPreview | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [decideError, setDecideError] = useState('') // a failed Accept, Reject or Undo, shown on the card
  const latest = useRef(0) // this card's own latest click
  const overlaySequence = useRef(0)
  const [nodeMode, setNodeMode] = useState<NodeMode>('Both')
  const [focusedNode, setFocusedNode] = useState<string | null>(null)
  const headline = cardHeadline(card)
  if (card.change.type === 'no_change') {
    return <article className="ds-card ds-card--quiet" data-card={card.id} tabIndex={-1} aria-label={headline}>
      <div className="ds-card-top"><p className="ds-headline">{headline}</p><CardPill card={card} /></div>
      <p className="ds-where">{cardReason(card)}</p>
    </article>
  }
  const connection = card.change.type === 'set_connection'
  const moving = card.change.type === 'move_to_node'
  const differences = moving && preview ? nodeDiff(preview) : []
  const nodeId = grouped ? String(card.change.target?.node) : null
  const sourceNodes = differences.filter(row => row.removed.length).map(row => row.id)
  const destination = typeof card.change.value?.node === 'string' ? card.change.value.node : null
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
    const click = nextFocus(); latest.current = click // shared with every other focus and close, so a late reply for an older click drops itself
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
  const quiet = card.status !== 'pending'
  const entityTag = entities.find(e => e.agentId && e.agentId === card.change.target?.entity)?.tag
  const where = [card.change.target?.node && `Node ${card.change.target.node}`, entityTag && `Item ${entityTag}`].filter(Boolean).join(' · ')
  const checks = [...card.warnings, ...card.findings.map(f => `${f.severity}: ${f.text}`)].map(plainCheck)
  if (together.length) checks.push(`Accept together with${together.length > 1 ? ' one of' : ''}: ${together.join(', ')}`)
  const decide = (action: 'accept' | 'reject' | 'undo') => {
    setBusy(true); setDecideError('')
    onDecide(card.id, action).catch(e => setDecideError((e as Error).message)).finally(() => setBusy(false))
  }
  const nameOf = (kind: 'entities' | 'nodes' | 'interlocks', id: string) => kind === 'nodes' ? `Node ${id}` : kind === 'interlocks' ? `Interlock ${id}` : `Item ${entities.find(e => e.id === id || e.agentId === id)?.tag ?? ''}`.trim()
  const changes = preview ? plainChanges(preview, nameOf) : []
  return <article className={quiet ? 'ds-card ds-card--quiet' : 'ds-card'} data-card={card.id} tabIndex={-1} aria-label={nodeId ? `Changes for ${nodeId}` : headline}>
    <div className="ds-card-top"><p className="ds-headline">{headline}</p><CardPill card={card} /></div>
    {where && <p className="ds-where">{where}</p>}
    {card.change.reason && <p className={quiet ? 'ds-where' : 'ds-why'}>{card.change.reason}</p>}
    {!quiet && checks.length > 0 && <div className="ds-callout"><Icon name="warn" /><div>{checks.map((c, i) => <p key={i}>{c}</p>)}</div></div>}
    {open && <div>
      {preview && differences.length > 0 ? <div className="ds-node-diff">
        {destination && sourceNodes.length > 0 && <p className="ds-why"><strong>{sourceNodes.join(', ')} → {destination}</strong><br />One decision applies the removal and addition together.</p>}
        <div className="ds-seg" role="group" aria-label="Node overlay">
          {nodeModes.map(mode => <button type="button" key={mode} aria-pressed={nodeMode === mode} onClick={() => {
            setNodeMode(mode)
            setFocusedNode(null)
            showNodes(preview, differences, mode, overlaySequence.current !== focusSequence.current)
          }}>{mode}</button>)}
        </div>
        <p className="ds-meta">{preview.nodeRoutes?.after.length
          ? 'Arrow colors follow the nodes. Dashed · Before. Solid · After.'
          : 'Red dashed · Removed from node. Blue solid · Added to node. Cyan · Unchanged membership.'}</p>
        <div className="ds-seg">{differences.map(row => <button type="button" key={row.id} aria-pressed={focusedNode === row.id} onClick={() => {
          setFocusedNode(row.id)
          const mode = row.added.length && row.removed.length ? 'Both' : row.added.length ? 'B · After' : 'A · Before'
          setNodeMode(mode)
          showNodes(preview, [row], mode, true, true)
        }}>
          {row.id} · {[
            row.removed.length && `−${row.removed.length} removed`,
            row.added.length && `+${row.added.length} added`,
          ].filter(Boolean).join(', ')}
        </button>)}</div>
      </div> : <>
        {changes.map((c, i) => <div className="ds-change" role="group" aria-label={c.label} key={i}>
          <div><small>Before · {c.label}</small><span className="ds-was">{c.was}</span></div>
          <div><small>Proposed</small><span className="ds-now">{c.now}</span></div>
        </div>)}
        <p className="ds-meta">{connection ? 'On the drawing: red dashed = before or removed, blue = after or added' + (focusItems(preview).some(i => i.role === 'about') ? ', cyan = the item whose connections change' : '') : 'On the drawing: cyan = the items this change is about. Label: red struck through = before, blue = after.'}</p>
      </>}
      {error && <p className="ds-callout" role="alert"><Icon name="warn" />{error}</p>}
    </div>}
    {decideError && <p className="ds-callout" role="alert"><Icon name="warn" />{decideError}</p>}
    <div className="ds-actions">
      {busy && <Spinner label="Saving…" />}
      {canEditWorksheet && card.status === 'pending' && card.change.type !== 'unresolved' && <button type="button" className="ds-btn ds-btn--primary" disabled={busy || !open || !preview || !!error} data-tip={!preview ? tip('change.needPreview') : undefined} onClick={() => decide('accept')}>{nodeId ? `Accept ${nodeId}` : moving ? 'Accept move' : 'Accept'}</button>}
      {canEditWorksheet && card.status === 'pending' && <button type="button" className="ds-btn" disabled={busy} onClick={() => decide('reject')}>{nodeId ? `Reject ${nodeId}` : moving ? 'Reject move' : 'Reject proposal'}</button>}
      {canEditWorksheet && card.status === 'accepted' && <button type="button" className="ds-btn ds-btn--text" disabled={busy} onClick={() => decide('undo')}>{nodeId ? `Undo ${nodeId}` : moving ? 'Undo move' : 'Undo'}</button>}
      <button type="button" className="ds-btn ds-btn--text" onClick={toggle} aria-expanded={open}>{open ? 'Hide from drawing' : 'Show on drawing'}</button>
      {card.status === 'pending' && card.change.type !== 'unresolved' && <label className="ds-check"><input type="checkbox" checked={selected} onChange={e => onSelect(e.target.checked)} /> Check with others</label>}
    </div>
  </article>
}
