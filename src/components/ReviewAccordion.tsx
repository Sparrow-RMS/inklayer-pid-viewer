import { useRef, useState } from 'react'
import { isEditableReviewItem, isSendableReviewItem, MAX_TRIES, type AnswerScope, type Box, type Question, type ReviewItem, type ReviewState } from '../lib/reviewApi'
import './ReviewAccordion.css'

export interface ReviewAccordionProps {
  /** The job the review belongs to; keys the rows' local drafts. */
  jobId: string
  review: ReviewState
  /** Estimated cost of the next send, from POST /review/estimate. */
  estimateUsd: number | null
  /** "Comment on selection" is on. */
  selecting: boolean
  /** The entities the last drawn rectangle hit (page fractions). */
  selection: { ids: string[]; rect: Box } | null
  onAnswer: (itemId: string, answer: string, dontKnow: boolean, scope?: AnswerScope) => void
  onReuse: (itemId: string, fromQuestionId: string, version: string) => Promise<ReviewItem | null>
  onSend: () => void
  /** A row was opened (its id) or closed (null). */
  onFocusItem: (itemId: string | null) => void
  onEditByHand: (itemId: string) => void
  onAddComment: (text: string) => Promise<void>
  onCancelSelection: () => void
}

type AnswerDraft = { answer: string; dontKnow: boolean }

function ReuseScope({ scope, saved, onSave }: {
  scope: NonNullable<Question['scope']>
  saved?: AnswerScope | null
  onSave: (scope: AnswerScope) => void
}) {
  const [source, setSource] = useState(saved?.source ?? scope.source)
  const [mode, setMode] = useState(saved?.mode ?? scope.mode)
  const [targetIds, setTargets] = useState(saved?.targetIds ?? [])

  return (
    <details className="review-reuse">
      <summary>{saved ? 'Answer scope saved' : 'Make this answer available for reuse'}</summary>
      <label>Source document and revision <input value={source} onChange={e => setSource(e.target.value)} /></label>
      <label>Operating mode <input value={mode} onChange={e => setMode(e.target.value)} /></label>
      <fieldset className="review-choices">
        <legend>Covered items</legend>
        {scope.targets.map(({ id, label }) => (
          <label key={id}>
            <input type="checkbox" checked={targetIds.includes(id)} onChange={e => {
              const checked = e.target.checked
              setTargets(ids => checked ? [...ids, id] : ids.filter(value => value !== id))
            }} />
            {label}
          </label>
        ))}
      </fieldset>
      <button type="button" disabled={!source.trim() || !mode.trim() || !targetIds.length}
        onClick={() => onSave({ source: source.trim(), mode: mode.trim(), targetIds })}>Confirm answer scope</button>
    </details>
  )
}

function Row({
  item,
  question,
  passRunning,
  dropped,
  open,
  onToggle,
  onAnswer,
  onReuse,
  onEditByHand,
}: {
  item: ReviewItem
  question: Question | undefined
  /** A running batch contains this item. */
  passRunning: boolean
  /** Why the latest pass dropped proposals for this item (they made no card). */
  dropped: string[]
  open: boolean
  onToggle: (open: boolean) => void
  onAnswer: ReviewAccordionProps['onAnswer']
  onReuse: ReviewAccordionProps['onReuse']
  onEditByHand: (itemId: string) => void
}) {
  const choices = question?.choices ?? []
  const [draft, setDraft] = useState<AnswerDraft>({ answer: item.answer, dontKnow: item.dontKnow ?? false })
  const [isCustom, setIsCustom] = useState(() => !draft.dontKnow && (!choices.length || (!!item.answer && !choices.includes(item.answer))))
  const saved = useRef(draft)
  const pending = useRef<number | undefined>(undefined)
  const [confirming, setConfirming] = useState(false)
  const suggestion = item.reuseSuggestion
  // Not cleared on unmount: a pending save still lands if the panel closes.
  const save = (value: AnswerDraft) => {
    window.clearTimeout(pending.current)
    if (value.answer === saved.current.answer && value.dontKnow === saved.current.dontKnow) return
    saved.current = value
    onAnswer(item.id, value.answer, value.dontKnow)
  }

  const select = (answer: string, dontKnow: boolean, custom: boolean) => {
    const value = { answer, dontKnow }
    setIsCustom(custom)
    setDraft(value)
    save(value)
  }

  const editable = item.kind === 'question' && isEditableReviewItem(item)
  const answered = (item.kind === 'question' ? draft.answer : item.text).trim() !== ''
  const located = question ? question.located : item.entityIds.length > 0
  const tries = editable && !draft.dontKnow ? `try ${item.tries + 1} of ${MAX_TRIES}` : `${item.tries} of ${MAX_TRIES} tries used`
  const title = item.kind === 'question' ? item.text : `Your comment on ${item.entityIds.length} item${item.entityIds.length === 1 ? '' : 's'}`

  const confirmReuse = async () => {
    if (!suggestion) return
    setConfirming(true)
    try {
      const result = await onReuse(item.id, suggestion.fromQuestionId, suggestion.version)
      if (result) {
        const value = { answer: result.answer, dontKnow: false }
        saved.current = value
        setDraft(value)
        setIsCustom(true)
      }
    } finally {
      setConfirming(false)
    }
  }

  return (
    <details className={`review-row review-row-${item.status}`} open={open} onToggle={(e) => onToggle(e.currentTarget.open)}>
      <summary>
        <span className={answered ? 'review-tick' : 'review-tick review-tick-off'} aria-label={answered ? 'Answered' : 'Not answered'}>
          {answered ? '✓' : '○'}
        </span>
        <span className="review-row-title">
          {item.id} · {title}
        </span>
        {draft.dontKnow && <span className="review-unknown">I don't know</span>}
      </summary>
      <div className="review-row-body">
        {question?.effect && <p><b>What it changes:</b> {question.effect}</p>}
        {question?.whyItMatters && <p><b>Why it matters:</b> {question.whyItMatters}</p>}
        {question?.assumedMeanwhile && <p><b>Assumed meanwhile:</b> {question.assumedMeanwhile}</p>}
        {item.kind === 'comment' && <p>{item.text}</p>}
        {editable && suggestion && !draft.answer && !draft.dontKnow && (
          <div className="review-reuse">
            <p>Saved answer from {suggestion.fromQuestionId} · {suggestion.scope.source} · {suggestion.scope.mode}</p>
            <p>Applies to {question?.scope?.targets.map(target => target.label).join(', ')}</p>
            <textarea aria-label="Suggested saved answer" value={suggestion.answer} rows={3} readOnly />
            <button type="button" disabled={confirming} onClick={() => void confirmReuse()}>Use saved answer</button>
          </div>
        )}
        {item.kind === 'question' &&
          (editable ? (
            <>
              <div className="review-choices" role="radiogroup" aria-label={`Response options for ${item.id}`}>
                {choices.map(choice => (
                  <label key={choice}>
                    <input type="radio" name={`response-${item.id}`} checked={!isCustom && !draft.dontKnow && draft.answer === choice} onChange={() => select(choice, false, false)} />
                    {choice}
                  </label>
                ))}
                <label>
                  <input type="radio" name={`response-${item.id}`} checked={isCustom} onChange={() => select('', false, true)} />
                  Other
                </label>
                <label>
                  <input type="radio" name={`response-${item.id}`} checked={draft.dontKnow} onChange={() => select('', true, false)} />
                  I don't know
                </label>
              </div>
              {isCustom && (
                <textarea
                  aria-label={`Answer to ${item.id}`}
                  value={draft.answer}
                  rows={2}
                  placeholder="Your answer…"
                  onChange={(e) => {
                    const value = { answer: e.target.value, dontKnow: false }
                    setDraft(value)
                    window.clearTimeout(pending.current)
                    pending.current = window.setTimeout(() => save(value), 600)
                  }}
                  onBlur={() => save(draft)}
                />
              )}
            </>
          ) : (
            item.answer && <p className="review-answer">{item.answer}</p>
          ))}
        {question?.scope && item.answer.trim() && !!draft.answer.trim() && !draft.dontKnow && !item.reusedFrom && item.status !== 'sent' && item.status !== 'locked' && (
          <ReuseScope key={question.scope.id} scope={question.scope} saved={item.answerScope} onSave={scope => {
            window.clearTimeout(pending.current)
            saved.current = draft
            onAnswer(item.id, draft.answer, false, scope)
          }} />
        )}
        {item.reusedFrom && <p>Reused from {item.reusedFrom.fromQuestionId} · {item.reusedFrom.scope.source}</p>}
        {item.reuseNeedsReview && <p className="review-warning">The source answer or question scope changed. Review or replace this response before sending it.</p>}
        <div className="review-row-meta">
          <span>{tries}</span>
          {editable && (answered || draft.dontKnow) && (
            <button type="button" onClick={() => select('', false, !choices.length)}>Clear response</button>
          )}
          {!located && <span>no location</span>}
          {dropped.map((reason, i) => <span key={i} className="review-warning">Dropped: {reason}</span>)}
          {item.status === 'resolved' && <span className="review-status-resolved">resolved</span>}
          {item.status === 'sent' && <span>{passRunning ? 'sent, waiting for the pass' : 'changes to review'}</span>}
          {item.status === 'locked' && (
            <button type="button" onClick={() => onEditByHand(item.id)}>
              Edit by hand
            </button>
          )}
        </div>
      </div>
    </details>
  )
}

function SelectionPrompt({
  selection,
  onAddComment,
  onCancel,
}: {
  selection: ReviewAccordionProps['selection']
  onAddComment: (text: string) => Promise<void>
  onCancel: () => void
}) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  if (!selection)
    return (
      <div className="review-selection">
        Draw a rectangle with the rectangle tool to select items.
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    )
  if (selection.ids.length === 0)
    return (
      <div className="review-selection">
        No items in that box. Draw another rectangle.
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    )
  return (
    <div className="review-selection">
      <div>
        {selection.ids.length} item{selection.ids.length === 1 ? '' : 's'} selected
      </div>
      <textarea aria-label="Comment on the selected items" value={text} rows={2} placeholder="What is wrong or missing here?" onChange={(e) => setText(e.target.value)} />
      <div className="review-row-meta">
        <button
          type="button"
          disabled={!text.trim() || busy}
          onClick={() => {
            setBusy(true)
            void onAddComment(text.trim()).finally(() => setBusy(false))
          }}
        >
          Add comment
        </button>
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}

/** The open questions (and the reviewer's comments), above the chat input. */
export default function ReviewAccordion(props: ReviewAccordionProps) {
  const { review } = props
  const [openId, setOpenId] = useState<string | null>(null)
  const questions = new Map(review.questions.map((q) => [q.id, q]))
  const canSend = review.items.some(isSendableReviewItem)
  // A missing purpose (older server) counts as needed; an item whose question is `record` or unknown is never hidden.
  const clarifyItems = review.items.filter((i) => (i.questionId ? questions.get(i.questionId)?.purpose : undefined) === 'clarify')
  const neededItems = review.items.filter((i) => !clarifyItems.includes(i))
  const recordedCount = review.recordedCount ?? 0

  const toggle = (item: ReviewItem, open: boolean) => {
    if (open) {
      setOpenId(item.id)
      const question = item.questionId ? questions.get(item.questionId) : undefined
      props.onFocusItem(question && !question.located ? null : item.id)
    } else if (openId === item.id) {
      setOpenId(null)
      props.onFocusItem(null)
    }
  }

  const renderRow = (item: ReviewItem) => (
    <Row
      key={item.id}
      item={item}
      question={item.questionId ? questions.get(item.questionId) : undefined}
      passRunning={review.batches.some((b) => b.status === 'running' && b.itemIds.includes(item.id))}
      dropped={item.status === 'resolved' ? [] : (review.batches.filter((b) => b.itemIds.includes(item.id)).at(-1)?.dropped ?? []).filter((d) => d.itemId === item.id).map((d) => d.reason)}
      open={openId === item.id}
      onToggle={(open) => toggle(item, open)}
      onAnswer={props.onAnswer}
      onReuse={props.onReuse}
      onEditByHand={props.onEditByHand}
    />
  )

  return (
    <section className="review-accordion" aria-label="Open questions">
      {props.selecting && <SelectionPrompt selection={props.selection} onAddComment={props.onAddComment} onCancel={props.onCancelSelection} />}
      <div className="review-accordion-head">
        <b>Open questions</b>
        <span>
          {review.answeredCount} of {review.items.length} answered
        </span>
      </div>
      <div className="review-accordion-rows">
        {review.openCount === 0 ? (
          <div className="review-empty">No open questions</div>
        ) : (
          <>
            {neededItems.length > 0 && <div className="review-group-title">Needed for the study</div>}
            {neededItems.map(renderRow)}
            {clarifyItems.length > 0 && (
              <details className="review-clarify">
                <summary className="review-group-title">Helps clarify ({clarifyItems.length})</summary>
                {clarifyItems.map(renderRow)}
              </details>
            )}
          </>
        )}
      </div>
      {recordedCount > 0 && <div className="review-recorded">{recordedCount} documentation gaps recorded, not asked</div>}
      {review.openCount > 0 && (
        <div className="review-send">
          <button type="button" disabled={!canSend} onClick={props.onSend}>
            Send answers{props.estimateUsd != null && canSend ? ` (est. $${props.estimateUsd.toFixed(2)})` : ''}
          </button>
        </div>
      )}
    </section>
  )
}
