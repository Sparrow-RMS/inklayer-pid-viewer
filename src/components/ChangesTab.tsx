import { useEffect, useRef, useState } from 'react'
import { plainCheck } from '../lib/cardText'
import { previewSelection, type Card, type Entity, type FocusDrawing, type ReviewItem, type ReviewState } from '../lib/reviewApi'
import Spinner from '../design/Spinner'
import ChangeCard from './ChangeCard'
import { Button, EmptyState, Icon } from '../design'
import ManualChangeForm from './ManualChangeForm'

/** Cards that share one answer and one node each are decided node by node, inside their question's group. */
function groupReviewCards(cards: Card[]) {
  const byAnswer = new Map<string, Card[]>()
  for (const card of cards) {
    if (card.batchId === 'manual' || card.change.type === 'move_to_node' ||
        typeof card.change.target?.node !== 'string' || card.needsCards?.length) continue
    const key = JSON.stringify([card.batchId, card.itemId])
    const group = byAnswer.get(key)
    if (group) group.push(card)
    else byAnswer.set(key, [card])
  }
  const grouped = new Map<string, Card[]>()
  for (const group of byAnswer.values()) {
    if (group.length < 2 || new Set(group.map(card => card.change.target?.node)).size !== group.length) continue
    for (const card of group) grouped.set(card.id, group)
  }
  return grouped
}

const FILTERS = [['all', 'All'], ['pend', 'Pending'], ['acc', 'Accepted'], ['rej', 'Rejected'], ['nc', 'No change']] as const
type Filter = (typeof FILTERS)[number][0]
const categoryOf = (card: Card): Exclude<Filter, 'all'> | 'other' =>
  card.change.type === 'no_change' ? 'nc' : card.status === 'pending' ? 'pend' : card.status === 'accepted' ? 'acc' : card.status === 'rejected' ? 'rej' : 'other'

export interface ChangesTabProps {
  /** The review is still loading. */
  loading: boolean
  jobId: string | null
  review: ReviewState | null
  entities: Entity[]
  /** Cards to list: all, or those of the node the sidebar is narrowed to. */
  cards: Card[]
  manualItem: string | null
  onCloseManual: () => void
  onDecide: (id: string, action: 'accept' | 'reject' | 'undo') => Promise<void>
  onFocus: FocusDrawing
  /** A group heading was clicked: open that question. */
  onOpenQuestion: (itemId: string) => void
  /** A question's link asked for this card (the id changes with every request). */
  jumpTo: { cardId: string; n: number } | null
}

export default function ChangesTab({ loading, jobId, review, entities, cards, manualItem, onCloseManual, onDecide, onFocus, onOpenQuestion, jumpTo }: ChangesTabProps) {
  const [filter, setFilter] = useState<Filter>('all')
  const [selected, setSelected] = useState<string[]>([])
  const [check, setCheck] = useState<{ key: string; lines: string[] } | null>(null) // lines of the last "check together" result, for the selection key it was asked for
  const root = useRef<HTMLDivElement>(null)
  const allCards = review?.cards ?? []
  const pending = new Set(allCards.filter(c => c.status === 'pending').map(c => c.id))
  const decisionsKey = allCards.map(card => card.status).join('-')
  const chosen = selected.filter(id => pending.has(id))
  const select = (id: string, on: boolean) => setSelected(s => on ? [...s, id] : s.filter(x => x !== id))
  // The result belongs to one effective selection: a tick, an untick or a selected card leaving 'pending' drops it, and a reply for an older selection is never shown.
  // The sidebar remounts this tab per job, so ticks never carry over to another job.
  const selectionKey = chosen.join(',')
  const [seenKey, setSeenKey] = useState(selectionKey)
  if (seenKey !== selectionKey) { setSeenKey(selectionKey); setCheck(null) }
  const checkTogether = () => {
    const show = (lines: string[]) => setCheck({ key: selectionKey, lines })
    previewSelection(jobId!, chosen).then(
      r => show(r.findings.length ? r.findings.map(f => `${f.severity}: ${plainCheck(f.text)}`) : ['No new errors or warnings with these together.']),
      e => show([String(e)]))
  }

  // A question's link: show every card (reset during render), then take focus on the one asked for.
  const [seenJump, setSeenJump] = useState(jumpTo)
  if (seenJump !== jumpTo) { setSeenJump(jumpTo); setFilter('all') }
  useEffect(() => {
    if (!jumpTo) return
    const timer = window.setTimeout(() => {
      const el = root.current?.querySelector<HTMLElement>(`[data-card="${CSS.escape(jumpTo.cardId)}"]`)
      el?.scrollIntoView({ block: 'nearest' })
      el?.focus()
    }, 0)
    return () => window.clearTimeout(timer)
  }, [jumpTo])

  if (!review && loading) return <p className="ds-empty"><Spinner label="Loading changes…" /></p>
  if (!review || !jobId) return <EmptyState icon="sheet" title="No changes yet">Run the analysis to get proposed changes.</EmptyState>
  const groups = groupReviewCards(allCards)
  const n = (f: Filter) => cards.filter(c => f === 'all' || categoryOf(c) === f).length
  const visible = cards.filter(c => filter === 'all' || categoryOf(c) === filter)
  const itemOf = (id: string): ReviewItem | undefined => review.items.find(i => i.id === id)
  // One group per question (or comment), in the order its first card appears.
  const byItem = new Map<string, Card[]>()
  for (const card of visible) byItem.set(card.itemId, [...(byItem.get(card.itemId) ?? []), card])

  const renderCard = (proposal: Card, grouped = false) => {
    const focusIds = proposal.pipelineIds.length ? proposal.pipelineIds : itemOf(proposal.itemId)?.entityIds ?? []
    return <ChangeCard key={`${jobId}-${proposal.id}-${decisionsKey}`} jobId={jobId}
      card={proposal} entities={entities} cards={allCards} focusIds={focusIds} onFocus={onFocus}
      onDecide={onDecide} selected={chosen.includes(proposal.id)} onSelect={on => select(proposal.id, on)} grouped={grouped} />
  }
  const manual = manualItem ? itemOf(manualItem) : undefined

  return (
    <div ref={root}>
      {manual && <ManualChangeForm key={manual.id} jobId={jobId} item={manual} entities={entities} nodeIds={review.nodeIds} onDone={onCloseManual} />}
      {cards.length === 0 ? (
        <EmptyState icon="sheet" title="No pending changes">Send answers and the proposed changes appear here.</EmptyState>
      ) : (
        <>
          <p className="ds-summary"><b>{n('pend')} pending</b> · {n('acc')} accepted · {n('rej')} rejected · {n('nc')} no change</p>
          <div className="ds-seg" role="group" aria-label="Filter changes">
            {FILTERS.map(([key, label]) => <button type="button" key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>{label} <span className="ds-count">{n(key)}</span></button>)}
          </div>
          {chosen.length > 1 && <div className="ds-actions"><Button onClick={checkTogether}>Check {chosen.length} selected together</Button></div>}
          {chosen.length > 1 && check?.key === selectionKey && <div className="ds-callout"><Icon name="warn" /><div>{check.lines.map((line, i) => <p key={i}>{line}</p>)}</div></div>}
          {visible.length === 0 && <EmptyState icon="sheet" title="No changes in this filter.">Pick another filter to see the rest.</EmptyState>}
          {[...byItem].map(([itemId, itemCards]) => {
            const item = itemOf(itemId)
            return (
              <section className="ds-group" key={itemId} aria-label={`Changes for ${itemId}`}>
                <h3 className="ds-group-head">
                  {item?.kind === 'question'
                    ? <button type="button" className="ds-link" onClick={() => onOpenQuestion(itemId)}><span className="ds-tag">{itemId}</span> {item.text} <Icon name="arrow" /></button>
                    : <span className="ds-where"><span className="ds-tag">{itemId}</span> {item ? 'Your question' : ''}</span>}
                </h3>
                {itemCards.map(card => {
                  const group = groups.get(card.id)
                  if (!group) return renderCard(card)
                  if (itemCards.find(c => groups.get(c.id) === group) !== card) return null // the group is drawn once, at its first card
                  const inView = itemCards.filter(c => groups.get(c.id) === group)
                  return <div role="group" aria-label={`Node changes for ${itemId}`} key={`${jobId}-${card.id}`}>
                    <p className="ds-meta">Node by node · {group.filter(p => p.status === 'pending').length} of {group.length} pending</p>
                    {inView.map(proposal => renderCard(proposal, true))}
                  </div>
                })}
              </section>
            )
          })}
        </>
      )}
    </div>
  )
}
