import { useState } from 'react'
import { cardHeadline, cardReason } from '../lib/cardText'
import { useRole } from '../lib/role'
import { isEditableReviewItem, isSendableReviewItem, MAX_TRIES, type AnswerScope, type Card, type Question, type ReviewItem } from '../lib/reviewApi'
import Icon from './Icon'
import Pill from './Pill'
import { CardPill } from './CardPill'
import { ITEM_STATE, itemState } from './itemState'
import Spinner from '../design/Spinner'

/** Resolves once the answer is saved; rejects with the reason when it is not. */
export type AnswerHandler = (itemId: string, answer: string, dontKnow: boolean, scope?: AnswerScope) => Promise<void>
export type ReuseHandler = (itemId: string, fromQuestionId: string, version: string) => Promise<ReviewItem | null>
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
    <details className="ds-more">
      <summary>{saved ? 'Answer scope saved' : 'Make this answer available for reuse'}</summary>
      <div className="ds-field">
        <label>Source document and revision <input type="text" value={source} onChange={e => setSource(e.target.value)} /></label>
        <label>Operating mode <input type="text" value={mode} onChange={e => setMode(e.target.value)} /></label>
        <fieldset>
          <legend>Covered items</legend>
          {scope.targets.map(({ id, label }) => (
            <label key={id} className="ds-choice">
              <input type="checkbox" checked={targetIds.includes(id)} onChange={e => {
                const checked = e.target.checked
                setTargets(ids => checked ? [...ids, id] : ids.filter(value => value !== id))
              }} />
              {label}
            </label>
          ))}
        </fieldset>
        <button type="button" className="ds-btn" disabled={!source.trim() || !mode.trim() || !targetIds.length}
          onClick={() => onSave({ source: source.trim(), mode: mode.trim(), targetIds })}>Confirm answer scope</button>
      </div>
    </details>
  )
}

export default function QuestionRow({ item, question, cards, passRunning, dropped, open, onToggle, onAnswer, onReuse, onEditByHand, onJumpToCard }: {
  item: ReviewItem
  question: Question | undefined
  /** The change cards made from this item's answers. */
  cards: Card[]
  /** A running batch contains this item. */
  passRunning: boolean
  /** Why the latest pass dropped proposals for this item (they made no card). */
  dropped: string[]
  open: boolean
  onToggle: (open: boolean) => void
  onAnswer: AnswerHandler
  onReuse: ReuseHandler
  onEditByHand: (itemId: string) => void
  onJumpToCard: (cardId: string) => void
}) {
  const { canEditWorksheet } = useRole() // viewers read: they get no way to answer, reuse or edit
  const choices = question?.choices ?? []
  const stored: AnswerDraft = { answer: item.answer, dontKnow: item.dontKnow ?? false }
  const [draft, setDraft] = useState<AnswerDraft>(stored)
  const [isCustom, setIsCustom] = useState(() => !stored.dontKnow && (!choices.length || (!!item.answer && !choices.includes(item.answer))))
  const [submitted, setSubmitted] = useState<AnswerDraft>(stored) // what was last handed to onAnswer
  const [confirming, setConfirming] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const suggestion = item.reuseSuggestion

  const dirty = draft.answer !== submitted.answer || draft.dontKnow !== submitted.dontKnow
  const canSave = dirty && !saving && (draft.dontKnow || draft.answer.trim() !== '')
  // Saving is explicit: nothing reaches the server (and so never a batch) until this runs.
  // `submitted` only moves once the server has the answer, so a failed save stays unsaved and can be retried.
  const submit = async (next: AnswerDraft, scope?: AnswerScope) => {
    setSaving(true)
    setSaveError('')
    try {
      await onAnswer(item.id, next.answer, next.dontKnow, scope)
      setSubmitted(next)
      return true
    } catch (err) {
      setSaveError((err as Error).message)
      return false
    } finally {
      setSaving(false)
    }
  }
  const save = () => void submit(draft)
  const select = (answer: string, dontKnow: boolean, custom: boolean) => {
    setIsCustom(custom)
    setDraft({ answer, dontKnow })
  }
  const clear = async () => {
    const value = { answer: '', dontKnow: false }
    if (!await submit(value)) return
    setIsCustom(!choices.length)
    setDraft(value)
  }

  const answerable = item.kind === 'question' && isEditableReviewItem(item)
  const editable = canEditWorksheet && answerable
  const located = question ? question.located : item.entityIds.length > 0
  const tries = editable && !draft.dontKnow ? `Try ${item.tries + 1} of ${MAX_TRIES}.` : `${item.tries} of ${MAX_TRIES} tries used.`
  const title = item.kind === 'question' ? item.text : `Your question about ${item.entityIds.length} item${item.entityIds.length === 1 ? '' : 's'}`
  const state = ITEM_STATE[itemState(item, cards.length > 0, passRunning)]
  const earlierSent = isSendableReviewItem(item) // the saved answer on the server goes out whatever the draft says
  const status = saveError ? 'Not saved.'
    : canSave && earlierSent ? 'Not saved yet. The earlier saved answer will still be sent.'
    : canSave ? 'Not saved yet. Send will not include it.'
    : submitted.dontKnow ? 'Recorded as “I don’t know”. Not sent to the agent.'
    : submitted.answer.trim() ? 'Saved. Will be sent with Send answers.'
    : choices.length ? 'Nothing chosen yet.' : 'Empty. Nothing to save.'

  const confirmReuse = async () => {
    if (!suggestion) return
    setConfirming(true)
    try {
      const result = await onReuse(item.id, suggestion.fromQuestionId, suggestion.version)
      if (result) {
        const value = { answer: result.answer, dontKnow: false }
        setSubmitted(value)
        setDraft(value)
        setIsCustom(true)
      }
    } finally {
      setConfirming(false)
    }
  }

  return (
    <section aria-label={`Question ${item.id}`}>
      <details className="ds-disclosure" open={open} onToggle={(e) => onToggle(e.currentTarget.open)}>
        <summary>
          <Icon name="arrow" className="ds-chev" />
          <span className="ds-tag">{item.id}</span>
          <span className="ds-disclosure-title">{title}</span>
          <Pill tone={state.tone} icon={state.icon}>{state.label}</Pill>
        </summary>
        <div className="ds-thread">
          {(question?.effect || question?.whyItMatters || question?.assumedMeanwhile) && <div className="ds-turn">
            {question.effect && <p className="ds-body"><b>What it changes:</b> {question.effect}</p>}
            {question.whyItMatters && <p className="ds-body"><b>Why it matters:</b> {question.whyItMatters}</p>}
            {question.assumedMeanwhile && <p className="ds-body"><b>Assumed meanwhile:</b> {question.assumedMeanwhile}</p>}
          </div>}
          {item.kind === 'comment' && <div className="ds-turn"><p className="ds-who">You · question</p><p className="ds-body">{item.text}</p></div>}
          {item.kind === 'question' && !answerable && item.answer.trim() && <div className="ds-turn">
            <p className="ds-who">You · sent</p>
            <p className="ds-body">{item.answer}</p>
          </div>}
          {(cards.length > 0 || dropped.length > 0) && <div className="ds-turn">
            <p className="ds-who">Agent</p>
            {cards.map(card => cardReason(card) && <p className="ds-body" key={card.id}>{cardReason(card)}</p>)}
            {dropped.map((reason, i) => <p className="ds-callout" key={i}><Icon name="warn" />Dropped: {reason}</p>)}
            <div className="ds-jumps">
              {cards.map(card => <button type="button" className="ds-jump" key={card.id} onClick={() => onJumpToCard(card.id)}>{cardHeadline(card)} <CardPill card={card} /></button>)}
            </div>
          </div>}
          {editable && suggestion && !draft.answer && !draft.dontKnow && (
            <div className="ds-turn">
              <div className="ds-action-note">
                <p className="ds-body">Saved answer from {suggestion.fromQuestionId} · {suggestion.scope.source} · {suggestion.scope.mode}<br />
                  Applies to {question?.scope?.targets.map(target => target.label).join(', ')}</p>
                <div className="ds-field" style={{ width: '100%' }}>
                  <textarea aria-label="Suggested saved answer" value={suggestion.answer} rows={3} readOnly />
                </div>
                <button type="button" className="ds-btn" disabled={confirming} onClick={() => void confirmReuse()}>Use saved answer</button>
                {confirming && <Spinner label="Saving…" />}
              </div>
            </div>
          )}
          {editable && (
            <div className="ds-field">
              <fieldset role="radiogroup" aria-label={`Response options for ${item.id}`}>
                <legend>Your answer</legend>
                {choices.map(choice => (
                  <label key={choice} className="ds-choice">
                    <input type="radio" name={`response-${item.id}`} checked={!isCustom && !draft.dontKnow && draft.answer === choice} onChange={() => select(choice, false, false)} />
                    {choice}
                  </label>
                ))}
                <label className="ds-choice">
                  <input type="radio" name={`response-${item.id}`} checked={isCustom} onChange={() => select('', false, true)} />
                  {choices.length ? 'Other' : 'Write an answer'}
                </label>
                <label className="ds-choice">
                  <input type="radio" name={`response-${item.id}`} checked={draft.dontKnow} onChange={() => select('', true, false)} />
                  I don't know
                </label>
              </fieldset>
              {isCustom && (
                <textarea
                  aria-label={`Answer to ${item.id}`}
                  value={draft.answer}
                  rows={2}
                  placeholder="Your answer…"
                  onChange={(e) => setDraft({ answer: e.target.value, dontKnow: false })}
                />
              )}
              <div className="ds-savebar">
                <button type="button" className="ds-btn ds-btn--primary" disabled={!canSave} onClick={save}>Save answer</button>
                <span role="status">{status}</span>
                {saveError && <p className="ds-callout" role="alert"><Icon name="warn" />Couldn't save the answer: {saveError}</p>}
                {(submitted.answer.trim() !== '' || submitted.dontKnow) && <button type="button" className="ds-btn ds-btn--text" onClick={() => void clear()}>Clear response</button>}
              </div>
            </div>
          )}
          {canEditWorksheet && question?.scope && item.answer.trim() && !!draft.answer.trim() && !draft.dontKnow && !item.reusedFrom && item.status !== 'sent' && item.status !== 'locked' && (
            <ReuseScope key={question.scope.id} scope={question.scope} saved={item.answerScope} onSave={scope => void submit(draft, scope)} />
          )}
          {item.reusedFrom && <p className="ds-meta">Reused from {item.reusedFrom.fromQuestionId} · {item.reusedFrom.scope.source}</p>}
          {item.reuseNeedsReview && <p className="ds-callout"><Icon name="warn" />The source answer or question scope changed. Review or replace this response before sending it.</p>}
          <p className="ds-meta">
            {tries}{!located && ' No location on the drawing.'}
            {canEditWorksheet && item.status === 'locked' && <> <button type="button" className="ds-btn" onClick={() => onEditByHand(item.id)}>Edit by hand</button></>}
          </p>
        </div>
      </details>
    </section>
  )
}
