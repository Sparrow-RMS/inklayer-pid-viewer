import type { TourViewer } from './tourContext'

export type TourStep = { id: string; target?: string; title: string; body: string; conditional?: true; children?: TourStep[] }

const rail: TourStep = {
  id: 'rail', title: 'Your workspace', body: 'Move between the drawing viewer, your saved drawings and your team from here.',
  children: [
    { id: 'rail-viewer', title: 'P&ID Viewer', body: 'The drawing, the HAZOP run and the chat all live on this page.' },
    { id: 'rail-drawings', title: 'Drawings', body: 'Your saved drawings. Open another one, or upload a new P&ID. The tour will not open it for you.' },
    { id: 'rail-team', title: 'Team', body: 'See who is in the workspace and what each role can do.' },
    { id: 'rail-help', title: 'Help and tour', body: 'Replay this tour, turn on tooltips, or check which version you are on.' },
  ],
}
const end: TourStep = { id: 'end', target: 'help-mode', title: 'Help mode is on', body: 'Open Help and tour in the left panel to replay this tour anytime.' }
const openDrawing: TourStep = { id: 'end', target: 'upload', title: 'Open a drawing', body: 'Use Choose PDF here to upload a P&ID, or open a saved drawing from Recent drawings.' }
export const helpModeClosing = 'Choose Done to try Help mode. Tap a control to read its tooltip. When you’re finished, use the ? button in the top bar to turn it off.'

function flatten(steps: TourStep[]): TourStep[] {
  return steps.flatMap((step) => [step, ...flatten(step.children ?? [])])
}

export function tourPath(viewer: TourViewer | null, onViewer: boolean) {
  if (!viewer?.drawing) {
    const closing = onViewer ? openDrawing : { ...openDrawing, target: 'rail-drawings', body: 'Open Drawings to upload a P&ID with Choose PDF or reopen one from Recent drawings.' }
    return flatten([rail, closing])
  }
  const { analysed, zoom } = viewer
  const chat: TourStep = {
    id: 'chat-panel', title: 'Chat', body: 'Ask the assistant about the drawing. The nodes it finds and its answers appear here.',
    children: [
      { id: 'chat-tabs', title: 'Chat, Questions, Changes', body: 'Questions are things the analysis needs you to answer. Changes are edits it proposes: nothing changes until you accept.' },
      ...(zoom ? [{ id: 'zoom-point', title: 'Follow the agent', body: 'Blue tags in the chat are places the agent looked. Tap one to fly the drawing there.', conditional: true as const }] : []),
    ],
  }
  const dock: TourStep = {
    id: 'drawing-dock', title: 'The drawing', body: 'Your P&ID sits here. Drag to pan. Scroll or pinch to zoom, and use Fit sheet to come back.', conditional: true,
    children: [
      {
        id: 'toolbar', title: 'Toolbar', body: 'Run the analysis, jump to a node, and reach more tools from this row.',
        children: [
          analysed
            ? { id: 'run-menu', title: 'Run it again', body: 'Run again if the drawing changes. The arrow beside it lets you pick Workflow or Harness run.', conditional: true }
            : { id: 'run-menu', title: 'Run the analysis first', body: 'This button reads the drawing and proposes HAZOP nodes. Press it when you are ready. The tour never presses it for you.', conditional: true },
          { id: 'toolbar-more', title: 'More tools', body: 'Recommendations, study package, 3D views and PDF export are here.', conditional: true },
        ],
      },
      { id: 'drawing', title: 'The drawing', body: 'Your P&ID sits here. Drag to pan. Scroll or pinch to zoom, and use Fit sheet to come back.', conditional: true },
      ...(analysed ? [
        {
          id: 'nodes-dock', title: 'Your nodes', body: 'Each chip is one section of the plant, studied together. The dock stays under the drawing.', conditional: true as const,
          children: [{ id: 'node-first', title: 'Pick a node', body: 'A node is one section of the plant that is studied together. Tap N1 to zoom the drawing to it.', conditional: true as const }],
        },
        { id: 'worksheet-entry', title: 'Open the worksheet', body: 'Review each drafted row and rate its risk. Nothing is signed off until your team does it.', conditional: true as const },
      ] : []),
    ],
  }
  return flatten(analysed ? [rail, dock, chat, end] : [rail, chat, dock, end])
}

export function afterBranch(path: TourStep[], index: number) {
  return index + 1 + flatten(path[index].children ?? []).length
}

export const missingTarget = {
  title: 'Do this first',
  body: 'Open a drawing and run the analysis to see this part.',
}

export const firstOffer = 'New here? Take a 1-minute tour.'
