// Dev-only review page for the chat dock: open /dev-chat.html on `npm run dev`. Not in the production build (vite builds index.html only), nothing imports it.
// Everything here is SAMPLE data (chatSample.ts); no agent, no run, no network (except "Show on drawing" on a change card, which asks the real API and shows its error).
import { useState } from 'react'
import { Button } from '..'
import ReasoningCard from '../../components/ReasoningCard'
import ReviewSidebar, { type SidebarTab } from '../../components/ReviewSidebar'
import type { ChatMessage, NodeStatus } from '../../components/ChatPanel'
import { RoleContext } from '../../lib/role'
import { DONE, ENTITIES, MESSAGES, REVIEW, RUNNING, STOPPED } from './chatSample'

const noop = () => {}
type Role = 'admin' | 'viewer'

export default function ChatPage() {
  const [tab, setTab] = useState<SidebarTab>('chat')
  const [collapsed, setCollapsed] = useState(false)
  const [messages, setMessages] = useState<ChatMessage[]>(MESSAGES)
  const [typing, setTyping] = useState(true)
  const [status, setStatus] = useState<string | null>(null)
  const [role, setRole] = useState<Role>('admin')
  const [review, setReview] = useState<keyof typeof REVIEW>('row')
  const [manual, setManual] = useState<string | null>(null)
  const [last, setLast] = useState('nothing yet')
  const [wide, setWide] = useState(false)

  const setNodeStatus = (messageId: string, i: number, _node: unknown, s: NodeStatus) => {
    setLast(`node ${i + 1} -> ${s}`)
    setMessages((ms) => ms.map((m) => (m.id === messageId && m.kind === 'nodes' ? { ...m, nodes: m.nodes.map((n, j) => (j === i ? { ...n, status: s } : n)) } : m)))
  }
  const pick = (r: keyof typeof REVIEW, t: SidebarTab, m: string | null = null) => { setReview(r); setTab(t); setManual(m); setCollapsed(false) }
  const sh = (id: string) => <div style={{ width: 340 }}><ReasoningCard isAdmin run={{ ...(id === 'run' ? RUNNING : id === 'stop' ? STOPPED : DONE) }} defaultOpen={id !== 'doneClosed'} onStop={() => setLast('Stop pressed')} onZoom={(z) => setLast(`zoom handler called: ${z.label}`)} /></div>

  return (
    <RoleContext.Provider value={{ id: 'sample', email: 'sample@example.com', name: 'Sample', role }}>
      <div style={{ ['--chat-w' as string]: wide ? '480px' : '340px', ['--topbar-h' as string]: '60px' }}>
        <header style={{ position: 'fixed', inset: '0 0 auto 0', height: 60, display: 'flex', alignItems: 'center', padding: '0 16px', background: '#fff', borderBottom: '1px solid var(--line)', font: '600 15px var(--disp)', zIndex: 5 }}>
          Chat dock review page: pre-complete, SAMPLE data, hand-written (not from a run)
        </header>
        <main style={{ padding: '76px calc(var(--chat-w) + 24px) 40px 24px', font: '14px/1.45 var(--font-ui)', color: 'var(--ink)', maxWidth: 1000 }}>
          <h2 style={{ font: '600 16px var(--disp)' }}>Jump to a state</h2>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
            <Button onClick={() => pick('row', 'chat')}>Chat (all bubbles, cards)</Button>
            <Button onClick={() => pick('empty', 'questions')}>Questions: empty</Button>
            <Button onClick={() => pick('row', 'questions')}>Questions: one row</Button>
            <Button onClick={() => pick('empty', 'changes')}>Changes: empty</Button>
            <Button onClick={() => pick('card', 'changes')}>Changes: one card</Button>
            <Button onClick={() => pick('card', 'changes', 'Q1')}>Changes: card + manual form</Button>
          </div>
          <h2 style={{ font: '600 16px var(--disp)' }}>Switches</h2>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
            <Button aria-pressed={collapsed} onClick={() => setCollapsed(!collapsed)}>{collapsed ? 'Dock is collapsed (press to open)' : 'Collapse the dock'}</Button>
            <Button aria-pressed={typing} onClick={() => setTyping(!typing)}>Typing dots: {typing ? 'on' : 'off'}</Button>
            <Button aria-pressed={!!status} onClick={() => setStatus(status ? null : 'Pipeline running… step 3 computed')}>Status line (spinner): {status ? 'on' : 'off'}</Button>
            <Button onClick={() => setRole(role === 'admin' ? 'viewer' : 'admin')}>Role: {role} (press to switch)</Button>
            <Button onClick={() => setWide(!wide)}>Dock width: {wide ? '480' : '340'}</Button>
            <Button onClick={() => setMessages(MESSAGES)}>Reset sample messages</Button>
            <Button onClick={() => setMessages([])}>Chat: empty</Button>
          </div>
          <p>Last handler call (zoom, stop, node status): <b>{last}</b>. Zoom tags only call the handler here: their pressed look follows the real drawing zoom, which this page has no drawing for (see /dev-components.html for the pressed chip).</p>
          <h2 style={{ font: '600 16px var(--disp)' }}>Reasoning card, each state at dock width</h2>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
            <div><small>Running (open)</small>{sh('run')}</div>
            <div><small>Done, open</small>{sh('doneOpen')}</div>
            <div><small>Done, closed</small>{sh('doneClosed')}</div>
            <div><small>Stopped (open)</small>{sh('stop')}</div>
          </div>
        </main>
        <ReviewSidebar
          jobId="sample-job" review={REVIEW[review]} entities={ENTITIES} tab={tab} onTabChange={setTab} collapsed={collapsed} onToggleCollapsed={() => setCollapsed(!collapsed)}
          messages={messages} isSending={typing} status={status} reviewLoading={false} onSendMessage={(t) => { setLast(`sent: ${t}`); setMessages((ms) => [...ms, { id: `u${ms.length}`, role: 'user', kind: 'text', text: t }]) }}
          onStopRun={() => setLast('Stop pressed')} onZoomPoint={(z) => setLast(`zoom handler called: ${z.label}`)} onNodeStatusChange={setNodeStatus}
          onShowNode={(n) => setLast(`show node ${n.nodeNumber} on the drawing`)} onOpenWorksheet={(n) => setLast(`open worksheet of node ${n.nodeNumber}`)}
          worksheetCounts={{}} worksheetFlagged={{}} selecting={false} onToggleSelecting={noop} selection={null}
          onAnswer={async () => { setLast('answer saved (sample, not sent)') }} onReuse={async () => null} onSendAnswers={async () => {}} onFocusItem={noop}
          onEditByHand={(id) => { setManual(id); setTab('changes') }} onAddComment={async () => {}} onCancelSelection={noop}
          manualItem={manual} onCloseManual={() => setManual(null)} onDecide={async (id, a) => { setLast(`${a} ${id} (sample)`) }} onFocus={noop} nodeFilter={null}
        />
      </div>
    </RoleContext.Provider>
  )
}
