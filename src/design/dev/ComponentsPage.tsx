import { useState, type ReactNode } from 'react'
import { Accordion, Button, Card, Chip, Composer, EmptyState, Icon, ICON_NAMES, IconButton, NeedChip, NodeChip, Pill, SplitButton, Tabs } from '..'

const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section style={{ margin: '0 0 28px' }}>
    <h2 style={{ font: '600 16px var(--disp)', margin: '0 0 10px' }}>{title}</h2>
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>{children}</div>
  </section>
)

export default function ComponentsPage() {
  const [tab, setTab] = useState('chat')
  const [pressed, setPressed] = useState(true)
  const [msg, setMsg] = useState('')
  const [sent, setSent] = useState('')
  return (
    <main style={{ maxWidth: 760, margin: '0 auto', padding: '20px 16px calc(40px + env(safe-area-inset-bottom))', font: '14px/1.45 var(--font-ui)', color: 'var(--ink)' }}>
      <h1 style={{ font: '600 22px var(--disp)' }}>Shared components (pre-complete, sample data)</h1>

      <Section title="Button">
        <Button>Default</Button>
        <Button variant="pri">Primary</Button>
        <Button variant="acc" icon="check">Accept</Button>
        <Button variant="lime">Lime</Button>
        <Button variant="flat">Flat</Button>
        <Button size="sm">Small</Button>
        <Button disabled>Disabled</Button>
        <Button count={3}>Review</Button>
        <Button count={2} countTone="amber">Questions</Button>
        <Button variant="pri" count={7}>Run</Button>
        <SplitButton variant="pri" menuLabel="More run options" onMenu={() => {}}>Run</SplitButton>
      </Section>

      <Section title="Icon button">
        <IconButton icon="panel" label="Collapse chat" />
        <IconButton icon="search" label="Search" pressed={pressed} onClick={() => setPressed((p) => !p)} />
        <IconButton icon="comment" label="Open chat" badge={4} />
        <IconButton icon="more" label="More" disabled />
      </Section>

      <Section title="Chip, node chip, pill, needs chip">
        <Chip pressed={pressed} onClick={() => setPressed((p) => !p)}>PT-104</Chip>
        <Chip pressed={false} onClick={() => {}}>V-2201</Chip>
        <Chip>Static tag</Chip>
        <Chip more onClick={() => {}}>+4 more</Chip>
        <NodeChip>N1</NodeChip>
        <NodeChip color="var(--node-2)">N2</NodeChip>
        <NodeChip color="var(--node-3)" onClick={() => {}}>N3</NodeChip>
        <NodeChip color="var(--node-4)" pressed onClick={() => {}}>N4</NodeChip>
        <Pill>Neutral</Pill>
        <Pill tone="ok" icon="check">Accepted</Pill>
        <Pill tone="bad" icon="x">Rejected</Pill>
        <Pill tone="amber" icon="alert">Pending</Pill>
        <Pill tone="quiet">p. 3</Pill>
        <NeedChip>2 need review</NeedChip>
        <NeedChip onClick={() => {}}>Review</NeedChip>
      </Section>

      <Section title="Card and empty state">
        <Card variant="chat" style={{ width: 240 }}>Chat card, 10px radius</Card>
        <Card pad style={{ width: 240 }}>Page card, 12px radius</Card>
        <Card style={{ width: 300, display: 'flex' }}><EmptyState icon="list" title="No open questions">Questions the agent needs answered appear here.</EmptyState></Card>
      </Section>

      <Section title="Tabs">
        <div style={{ width: 360, background: '#fff', borderBottom: '1px solid var(--line)', display: 'flex', height: 62 }}>
          <Tabs idBase="dev" label="Dock" value={tab} onChange={setTab} tabs={[{ id: 'chat', label: 'Chat' }, { id: 'questions', label: 'Questions', count: 3 }, { id: 'changes', label: 'Changes', count: 0 }]} />
        </div>
      </Section>

      <Section title="Accordion">
        <div style={{ width: 360, display: 'grid', gap: 10 }}>
          <Accordion variant="card" icon="spark" title="Reasoning" sub="Sample · 3 steps · 4 zoom points">
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}><Chip pressed onClick={() => {}}>Zone A</Chip><Chip pressed={false} onClick={() => {}}>Zone B</Chip></div>
          </Accordion>
          <Accordion variant="card" icon="check" tone="ok" title="Done" sub="Sample" defaultOpen>Open by default.</Accordion>
          <Card variant="chat"><Accordion title="HAZOP node sheet">Plain header, link style.</Accordion></Card>
        </div>
      </Section>

      <Section title="Composer">
        <div style={{ width: 360 }}>
          <div className="sp-comp"><Composer value={msg} onChange={setMsg} onSend={() => { setSent(msg); setMsg('') }} placeholder="Ask about this drawing" /></div>
          {sent && <p style={{ color: 'var(--mut)' }}>Last sent: {sent}</p>}
        </div>
      </Section>

      <Section title="Icons">
        {ICON_NAMES.map((n) => <span key={n} title={n} style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 2, width: 64, font: '10.5px var(--mono)', color: 'var(--mut)' }}><Icon name={n} />{n}</span>)}
      </Section>
    </main>
  )
}
