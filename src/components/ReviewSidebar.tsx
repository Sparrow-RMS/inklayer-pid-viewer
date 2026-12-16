import { useRef, useState } from 'react'
import { DENIED, useRole } from '../lib/role'
import Spinner from '../design/Spinner'
import { isSendableReviewItem, type Box, type Entity, type FocusDrawing, type ReviewItem, type ReviewState } from '../lib/reviewApi'
import type { ZoomRegion } from '../lib/viewportZoom'
import ChatPanel, { type ChatMessage, type NodeStatus, type ReviewedNode } from './ChatPanel'
import ChangesTab from './ChangesTab'
import Icon from './Icon'
import type { AnswerHandler, ReuseHandler } from './QuestionRow'
import QuestionsTab from './QuestionsTab'
import { tip } from '../design/tooltipCopy'
import SelectionPrompt from './SelectionPrompt'

/** Set by the node menu's "Show its questions and changes": only items for that node are listed. */
export interface NodeFilter {
  label: string
  matches: (nodeIds: string[]) => boolean
  onClear: () => void
}

export type SidebarTab = 'chat' | 'questions' | 'changes'

export interface ReviewSidebarProps {
  jobId: string | null
  review: ReviewState | null
  entities: Entity[]
  /** The picked tab; null until the reviewer picks one (then Questions when there is something to review, else Chat). */
  tab: SidebarTab | null
  onTabChange: (tab: SidebarTab) => void
  collapsed: boolean
  onToggleCollapsed: () => void
  // Chat
  messages: ChatMessage[]
  isSending: boolean
  /** One status line in the Chat (a spinner and these words), or null. */
  status: string | null
  /** The review of this job is still loading. */
  reviewLoading: boolean
  onSendMessage: (message: string) => void
  onStopRun: (runId: string) => void
  onZoomPoint: (zoom: ZoomRegion) => void
  onNodeStatusChange: (messageId: string, nodeIndex: number, node: ReviewedNode, status: NodeStatus) => void
  onOpenWorksheet: (node: ReviewedNode) => void
  worksheetCounts: Record<string, number>
  worksheetFlagged: Record<string, number>
  // Questions
  /** "Ask about selection" is on. */
  selecting: boolean
  onToggleSelecting: () => void
  /** The entities the last drawn rectangle hit (page fractions). */
  selection: { ids: string[]; rect: Box } | null
  onAnswer: AnswerHandler
  onReuse: ReuseHandler
  /** Rejects with the reason when the send did not go through. */
  onSendAnswers: () => Promise<void>
  /** A row was opened (its id) or closed (null). */
  onFocusItem: (itemId: string | null) => void
  onEditByHand: (itemId: string) => void
  onAddComment: (text: string) => Promise<void>
  onCancelSelection: () => void
  // Changes
  manualItem: string | null
  onCloseManual: () => void
  onDecide: (id: string, action: 'accept' | 'reject' | 'undo') => Promise<void>
  onFocus: FocusDrawing
  nodeFilter: NodeFilter | null
}

const TABS: [SidebarTab, string][] = [['chat', 'Chat'], ['questions', 'Questions'], ['changes', 'Changes']]

/** Bots' chat panel with the review's Questions and Changes tabs: the panel owns the container, this fills it. */
export default function ReviewSidebar(props: ReviewSidebarProps) {
  const { jobId, review, nodeFilter } = props
  const { isAdmin, canEditWorksheet } = useRole()
  const [openId, setOpenId] = useState<string | null>(null)
  const [jumpTo, setJumpTo] = useState<{ cardId: string; n: number } | null>(null)
  const [sendError, setSendError] = useState('')
  const [sending, setSending] = useState(false)
  const questionsRef = useRef<HTMLDivElement>(null)
  const [shownJob, setShownJob] = useState(jobId)
  if (shownJob !== jobId) { // item ids repeat from job to job: an open row, a jump target or a send error must not follow to the next one
    setShownJob(jobId)
    setOpenId(null)
    setJumpTo(null)
    setSendError('')
  }

  // Nothing to review (or no review for this drawing): start on Chat, where the node cards are. The reviewer's own pick wins from then on.
  const tab = props.tab ?? (review && (review.items.length > 0 || review.cards.length > 0) ? 'questions' : 'chat')
  const nodeOk = (ids: string[]) => !nodeFilter || nodeFilter.matches(ids)
  const items = review ? review.items.filter((i) => nodeOk(i.nodeIds)) : []
  const cards = review ? review.cards.filter((c) => nodeOk(review.items.find((i) => i.id === c.itemId)?.nodeIds ?? [])) : []
  const questionCount = review && review.openCount > 0 ? items.length : 0
  const saved = review ? review.items.filter(isSendableReviewItem).length : 0
  const anySent = review?.items.some((i) => i.status === 'sent') ?? false

  const toggle = (item: ReviewItem, open: boolean) => {
    if (open) {
      setOpenId(item.id)
      const question = item.questionId ? review?.questions.find((q) => q.id === item.questionId) : undefined
      props.onFocusItem(question && !question.located ? null : item.id)
    } else if (openId === item.id) {
      setOpenId(null)
      props.onFocusItem(null)
    }
  }
  const openQuestion = (itemId: string) => {
    props.onTabChange('questions')
    setOpenId(itemId) // the row's own toggle event then focuses its items on the drawing
    window.setTimeout(() => questionsRef.current?.querySelector<HTMLElement>(`section[aria-label="Question ${itemId}"] summary`)?.focus(), 0)
  }
  const jumpToCard = (cardId: string) => {
    props.onTabChange('changes')
    setJumpTo((j) => ({ cardId, n: (j?.n ?? 0) + 1 }))
  }
  const editByHand = (itemId: string) => {
    props.onEditByHand(itemId)
    props.onTabChange('changes') // the form is the top of the Changes tab
  }

  const tabs = (
    <div className="ds-tabs" role="tablist" aria-label="Sidebar tabs">
      {TABS.map(([key, label]) => (
        <button key={key} type="button" role="tab" id={`rail-tab-${key}`} aria-selected={tab === key} aria-controls={`rail-panel-${key}`} className="ds-tab" onClick={() => props.onTabChange(key)}>
          {label}
          {key !== 'chat' && <span className="ds-count">{key === 'questions' ? questionCount : cards.length}</span>}
        </button>
      ))}
    </div>
  )

  return (
    <ChatPanel
      messages={props.messages}
      isSending={props.isSending}
      status={props.status}
      onSend={props.onSendMessage}
      onStopRun={props.onStopRun}
      onZoomPoint={props.onZoomPoint}
      onNodeStatusChange={props.onNodeStatusChange}
      collapsed={props.collapsed}
      badge={questionCount + cards.filter((c) => c.status === 'pending').length}
      onToggleCollapsed={props.onToggleCollapsed}
      onOpenWorksheet={props.onOpenWorksheet}
      worksheetCounts={props.worksheetCounts}
      worksheetFlagged={props.worksheetFlagged}
      tabs={tabs}
      chatHidden={tab !== 'chat'}
    >
      {nodeFilter && (
        <div className="ds-notice">
          <span>Showing questions and changes for {nodeFilter.label}</span>
          <button type="button" className="ds-btn ds-btn--text" onClick={nodeFilter.onClear}>Show all</button>
        </div>
      )}
      {props.selecting && <SelectionPrompt selection={props.selection} onAddComment={props.onAddComment} onCancel={props.onCancelSelection} />}

      <div ref={questionsRef} className="ds-panel ds-sidebar" role="tabpanel" id="rail-panel-questions" aria-labelledby="rail-tab-questions" hidden={tab !== 'questions'}>
        {review && canEditWorksheet && (
          <div className="ds-actions">
            <button
              type="button"
              className="ds-btn"
              aria-pressed={props.selecting}
              data-tip={tip('sidebar.askSelection')}
              onClick={props.onToggleSelecting}
            >
              <Icon name="rect" />Ask about selection
            </button>
          </div>
        )}
        <QuestionsTab loading={props.reviewLoading} review={review} items={items} filtered={!!nodeFilter} openId={openId} onToggle={toggle}
          onAnswer={props.onAnswer} onReuse={props.onReuse} onEditByHand={editByHand} onJumpToCard={jumpToCard} />
      </div>
      <div className="ds-panel ds-sidebar" role="tabpanel" id="rail-panel-changes" aria-labelledby="rail-tab-changes" hidden={tab !== 'changes'}>
        <ChangesTab key={jobId ?? ''} loading={props.reviewLoading} jobId={jobId} review={review} entities={props.entities} cards={cards} manualItem={props.manualItem}
          onCloseManual={props.onCloseManual} onDecide={props.onDecide} onFocus={props.onFocus} onOpenQuestion={openQuestion} jumpTo={jumpTo} />
      </div>

      {tab === 'questions' && review && review.openCount > 0 && (
        <div className="ds-bar" role="region" aria-label="Send answers">
          <span>{saved ? `${saved} saved answer${saved === 1 ? '' : 's'} will be sent.` : anySent ? 'Sent. Replies appear under each question.' : 'No saved answers to send.'}</span>
          <button
            type="button"
            className="ds-btn ds-btn--primary"
            disabled={saved === 0 || !isAdmin}
            data-tip={isAdmin ? undefined : DENIED}
            onClick={() => { setSendError(''); setSending(true); props.onSendAnswers().catch(e => setSendError((e as Error).message)).finally(() => setSending(false)) }}
          >
            Send answers
          </button>
          {sending && <Spinner label="Sending…" />}
          {sendError && <p className="ds-callout" role="alert"><Icon name="warn" />Couldn't send the answers: {sendError}</p>}
        </div>
      )}
    </ChatPanel>
  )
}
