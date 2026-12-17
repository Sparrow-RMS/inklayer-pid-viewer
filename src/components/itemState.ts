import { isEditableReviewItem, type ReviewItem } from '../lib/reviewApi'
import type { PillTone } from './Pill'

export type ItemState = 'draft' | 'dontKnow' | 'saved' | 'waiting' | 'sent' | 'replied' | 'done' | 'unresolved' | 'locked'
export const ITEM_STATE: Record<ItemState, { tone: PillTone; icon: 'dash' | 'check' | 'clock' | 'reply' | 'warn'; label: string }> = {
  draft: { tone: 'neutral', icon: 'dash', label: 'Draft' },
  dontKnow: { tone: 'neutral', icon: 'dash', label: "I don't know" },
  saved: { tone: 'selected', icon: 'check', label: 'Saved' },
  waiting: { tone: 'pending', icon: 'clock', label: 'Sent, waiting for the pass' },
  sent: { tone: 'pending', icon: 'clock', label: 'Sent' },
  replied: { tone: 'selected', icon: 'reply', label: 'Agent replied' },
  done: { tone: 'accepted', icon: 'check', label: 'Done' },
  unresolved: { tone: 'pending', icon: 'warn', label: 'Needs another answer' },
  locked: { tone: 'neutral', icon: 'dash', label: 'Locked' },
}

/** Where a question or comment is in its life: one word for its pill and for the summary line. */
export function itemState(item: ReviewItem, hasCards: boolean, passRunning: boolean): ItemState {
  if (item.status === 'resolved') return 'done'
  if (item.status === 'locked') return 'locked'
  if (item.status === 'sent') return passRunning ? 'waiting' : hasCards ? 'replied' : 'sent'
  const editable = isEditableReviewItem(item)
  if (item.status === 'unresolved') return editable ? 'unresolved' : 'locked'
  if (item.dontKnow) return 'dontKnow'
  return (item.kind === 'question' ? item.answer : item.text).trim() ? 'saved' : 'draft'
}
