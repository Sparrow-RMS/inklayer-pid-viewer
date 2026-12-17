import type { Card, Question, ReviewItem, ReviewState } from '../lib/reviewApi'
import Spinner from '../design/Spinner'
import { Accordion, EmptyState } from '../design'
import { itemState } from './itemState'
import QuestionRow, { type AnswerHandler, type ReuseHandler } from './QuestionRow'

export interface QuestionsTabProps {
  /** The review is still loading. */
  loading: boolean
  review: ReviewState | null
  /** The items to list: all, or those of the node the sidebar is narrowed to. */
  items: ReviewItem[]
  filtered: boolean
  openId: string | null
  onToggle: (item: ReviewItem, open: boolean) => void
  onAnswer: AnswerHandler
  onReuse: ReuseHandler
  onEditByHand: (itemId: string) => void
  onJumpToCard: (cardId: string) => void
}

/** Summary line: what has been answered, saved, sent and replied to. */
function summary(review: ReviewState, items: ReviewItem[], filtered: boolean) {
  const states = items.map((item) => itemState(item, review.cards.some((c) => c.itemId === item.id), review.batches.some((b) => b.status === 'running' && b.itemIds.includes(item.id))))
  const n = (...keys: string[]) => states.filter((s) => keys.includes(s)).length
  return [
    filtered ? `${items.length} for this node` : `${review.answeredCount} of ${review.items.length} answered`,
    n('saved') && `${n('saved')} saved`,
    n('sent', 'waiting') && `${n('sent', 'waiting')} sent, waiting`,
    n('replied') && `${n('replied')} with a reply`,
    n('done') && `${n('done')} done`,
  ].filter(Boolean).join(' · ')
}

/** The open questions (and the reviewer's comments), grouped by what the study needs. */
export default function QuestionsTab({ loading, review, items, filtered, openId, onToggle, ...handlers }: QuestionsTabProps) {
  if (!review && loading) return <p className="ds-empty"><Spinner label="Loading questions…" /></p>
  if (!review) return <EmptyState icon="list" title="Nothing to answer yet">Run the analysis to get questions to answer.</EmptyState>
  const questions = new Map<string, Question>(review.questions.map((q) => [q.id, q]))
  // A missing purpose (older server) counts as needed; an item whose question is `record` or unknown is never hidden.
  const clarify = items.filter((i) => (i.questionId ? questions.get(i.questionId)?.purpose : undefined) === 'clarify')
  const needed = items.filter((i) => !clarify.includes(i))
  const cardsOf = (item: ReviewItem): Card[] => review.cards.filter((c) => c.itemId === item.id)
  const row = (item: ReviewItem) => (
    <QuestionRow
      key={item.id}
      item={item}
      question={item.questionId ? questions.get(item.questionId) : undefined}
      cards={cardsOf(item)}
      passRunning={review.batches.some((b) => b.status === 'running' && b.itemIds.includes(item.id))}
      dropped={item.status === 'resolved' ? [] : (review.batches.filter((b) => b.itemIds.includes(item.id)).at(-1)?.dropped ?? []).filter((d) => d.itemId === item.id).map((d) => d.reason)}
      open={openId === item.id}
      onToggle={(open) => onToggle(item, open)}
      {...handlers}
    />
  )
  const recorded = review.recordedCount ?? 0
  return (
    <>
      {review.openCount === 0 || items.length === 0 ? (
        <EmptyState icon="list" title={review.openCount === 0 ? 'No open questions' : 'No questions for this node'}>
          {review.openCount === 0 ? 'Questions the assistant needs answered appear here.' : 'Show all to see the other questions.'}
        </EmptyState>
      ) : (
        <>
          <p className="ds-summary">{summary(review, items, filtered)}</p>
          {needed.length > 0 && <h2 className="ds-gtitle">Needed for the study</h2>}
          {needed.map(row)}
          {clarify.length > 0 && (
            <Accordion className="qrow-more" title={`Helps clarify (${clarify.length})`}>
              {clarify.map(row)}
            </Accordion>
          )}
        </>
      )}
      {recorded > 0 && <p className="ds-meta">{recorded} documentation gaps recorded, not asked</p>}
    </>
  )
}
