// SAMPLE DATA, hand-written, for the dev-only review page /dev-chat.html. It is not from a real run and is never imported by the app.
import type { ChatMessage, ReviewedNode } from '../../components/ChatPanel'
import type { Entity, ReviewState } from '../../lib/reviewApi'
import type { ReasoningItem } from '../../lib/reasoningTimeline'

const zoom = (order: number, id: string, label: string, agentKey: string, region: string): ReasoningItem =>
  ({ type: 'zoom', order, id, label, region, page: 0, bbox: [0.1, 0.1, 0.3, 0.3], agentKey })
const step = (order: number, id: string, heading: string, text: string, extra: Partial<ReasoningItem> = {}): ReasoningItem =>
  ({ type: 'step', order, id, heading, text, ...extra }) as ReasoningItem

export const SAMPLE_ITEMS: ReasoningItem[] = [
  step(1, 's1', 'Looking at the whole sheet', 'SAMPLE: a short step with no extra text.', { agentKey: 'main' }),
  zoom(2, 'z1', 'whole', 'main', 'Whole sheet'),
  step(3, 's2', 'Starting sub-agents', 'SAMPLE: a longer step. '.repeat(14), { agentKey: 'main' }),
  step(4, 's3', 'Reading the feed section', 'SAMPLE: nested under the step above.', { agentKey: 'a1', parentId: 's2', agentName: 'Feed section' }),
  ...['PT-101', 'PT-102', 'V-2201', 'FIC-301', 'TK-02', 'P-1104', 'XV-007', 'LT-88'].map((t, i) => zoom(5 + i, `z${i + 2}`, t, 'a1', 'Feed section')),
  step(13, 's4', 'Checking the tank outlets', 'SAMPLE', { agentKey: 'a2', parentId: 's2', agentName: 'Tank outlets' }),
  zoom(14, 'z10', 'TK-03', 'a2', 'Tank outlets'),
]

export const RUNNING = { runId: 'sample-run-1', items: SAMPLE_ITEMS.slice(0, 6), status: 'running' as const }
export const DONE = { runId: 'sample-run-2', items: SAMPLE_ITEMS, status: 'done' as const, answer: 'SAMPLE answer: 3 nodes found on page 1.', elapsedS: 74, costUsd: 0.42 }
export const STOPPED = { runId: 'sample-run-3', items: SAMPLE_ITEMS.slice(0, 4), status: 'stopped' as const }

const base = { pageIndex: 0, colorIndex: 0 }
const hazop = (name: string) => ({
  localId: 'n1', name, boundaryFrom: [{ tag: 'V-101', kind: 'valve', note: 'SAMPLE' }], boundaryTo: [], equipmentTags: ['TK-02', 'P-1104'],
  designIntent: 'SAMPLE', designConditions: { pressure: '4 barg', temperature: '60 C', material: 'CS', source: 'SAMPLE' }, controlLoops: ['FIC-301'],
  interlockRefs: [], reliefDevices: [{ tag: 'PSV-9', setPressure: '5 barg' }], parameters: [], vacuumProtection: null,
  keyDeviations: [{ guideword: 'No', parameter: 'flow', detail: 'flow to TK-02', causes: [{ cause: 'XV-007 fails closed', tags: ['XV-007'], consequences: [{ consequence: 'Tank runs dry', safeguards: ['LAL-88'] }] }] }],
  operatingModes: ['Normal'], utilitiesAsSafeguards: [], typicalOf: null, typicalOfName: null, differencesFromTypical: [], revisedScope: true,
  justification: [{ rule: 'Rule 4', reason: 'SAMPLE' }], unverified: [],
})
export const NODES: ReviewedNode[] = [
  { ...base, shapeType: 'rect', bbox: { x: 0.1, y: 0.1, width: 0.2, height: 0.2 }, label: 'Feed line (SAMPLE pending)', description: 'SAMPLE: feed from the day tank to the reactor.', nodeNumber: 1, colorIndex: 0, status: 'pending' },
  { ...base, shapeType: 'hazop', bbox: { x: 0.3, y: 0.3, width: 0.2, height: 0.2 }, categories: ['equipment'], routes: [], entityCount: 6, processCount: 2, hazop: hazop('Tank outlet'), label: 'Tank outlet (SAMPLE accepted, with node sheet)', description: 'SAMPLE: outlet of TK-02 to P-1104.', nodeNumber: 2, colorIndex: 1, status: 'accepted' },
  { ...base, shapeType: 'rect', bbox: { x: 0.5, y: 0.5, width: 0.2, height: 0.2 }, label: 'Vent header (SAMPLE rejected)', description: 'SAMPLE: rejected by the reviewer.', nodeNumber: 3, colorIndex: 2, status: 'rejected' },
]

export const VALIDATION_TEXT = [
  'Pipeline finished.',
  'Node-rules validation, page 1: 1 error, 3 warnings, 1 note.',
  '• [error] boundary-missing: Node 3 has no boundary tag on its outlet.',
  '• [warning] tag-unreadable: PT-1O4 looks like PT-104 with a letter O.',
  '• [warning] relief-set-pressure: PSV-9 has no set pressure on the drawing.',
  '• [warning] mode-missing: Node 2 does not say which operating mode it covers.',
  '• [info] typical-node: Node 2 looks like Node 1 with one extra valve.',
].join('\n')

export const MESSAGES: ChatMessage[] = [
  { id: 'm1', role: 'user', kind: 'text', text: 'SAMPLE: what does node 2 cover?' },
  { id: 'm2', role: 'assistant', kind: 'text', text: 'SAMPLE: node 2 covers the outlet of TK-02 up to the suction of P-1104.' },
  { id: 'm3', role: 'user', kind: 'text', text: 'SAMPLE long word: ' + 'PIPE-LINE-16-HSD-065-A21A-'.repeat(3) },
  { id: 'm4', role: 'user', kind: 'text', text: 'SAMPLE row context sent to the model.\nRow 3 / deviation No flow', display: 'Comment on worksheet row 3' },
  { id: 'r1', role: 'assistant', kind: 'reasoning', ...RUNNING },
  { id: 'r2', role: 'assistant', kind: 'reasoning', ...DONE },
  { id: 'r3', role: 'assistant', kind: 'reasoning', ...STOPPED },
  { id: 'n1', role: 'assistant', kind: 'nodes', nodes: NODES },
  { id: 'v1', role: 'assistant', kind: 'text', text: VALIDATION_TEXT },
  { id: 'a1', role: 'assistant', kind: 'text', text: 'SAMPLE with a button.', action: { label: 'Open the HAZOP worksheet', onClick: () => {} } },
  { id: 'e1', role: 'assistant', kind: 'text', tone: 'error', text: 'SAMPLE: the agent could not be reached.', detail: 'SAMPLE detail: 502 Bad Gateway from /agent/chat' },
  { id: 't1', role: 'assistant', kind: 'text', text: 'Tip: see these nodes on a 3D model of your shop floor with "Nodes in 3D". (SAMPLE)' },
]

export const ENTITIES: Entity[] = [{ id: 'e1', agentId: 'e1', pageIndex: 0, tag: 'PT-104', category: 'instrument', type: 'transmitter', bbox: { x: 0.1, y: 0.1, width: 0.05, height: 0.05 }, routes: null }]

const empty: ReviewState = { questions: [], items: [], batches: [], cards: [], log: [], effectiveNodes: null, nodeIds: {}, openCount: 0, answeredCount: 0, recordedCount: 0 }
const question = { id: 'q1', source: 'SAMPLE', kind: 'data' as const, question: 'SAMPLE: what is the set pressure of PSV-9?', whyItMatters: 'SAMPLE: it sets the relief case.', assumedMeanwhile: 'SAMPLE: 5 barg', entityIds: ['e1'], nodeIds: [], interlockRefs: [], located: true, purpose: 'needed' as const, effect: 'SAMPLE: the relief row of node 2', choices: ['5 barg', '6 barg'] }
const item = { id: 'Q1', kind: 'question' as const, questionId: 'q1', text: question.question, answer: '', entityIds: ['e1'], nodeIds: [], area: null, tries: 0, status: 'draft' as const, updatedBy: null, updatedAt: null }
const card = { id: 'c1', batchId: 'b1', itemId: 'Q1', change: { id: 'ch1', type: 'set_tag' as const, itemId: 'Q1', reason: 'SAMPLE: the drawing shows PT-1O4, the answer says PT-104.', target: { entity: 'e1' }, value: { tag: 'PT-104' } }, status: 'pending' as const, findings: [{ severity: 'warning' as const, text: 'SAMPLE check: tag also used on page 2.' }], warnings: [], pipelineIds: ['e1'], decidedBy: null, decidedAt: null }

export const REVIEW = {
  empty,
  row: { ...empty, questions: [question], items: [item], openCount: 1 } satisfies ReviewState,
  card: { ...empty, questions: [question], items: [{ ...item, status: 'sent' as const, answer: '5 barg' }], cards: [card], openCount: 0, answeredCount: 1 } satisfies ReviewState,
}
