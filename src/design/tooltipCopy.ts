// Tooltip wording keyed by control id. Source: reference page "Sparrow RMS revamp v6", tab b.
// Every line is PROPOSED copy: a product owner confirms it before it ships.
// Add a key hint (third entry) only where the app really has that shortcut; none do today.
type Copy = readonly [title: string, body: string, key?: string]

const COPY = {
  // viewer sidebar and drawing tools
  'sidebar.thumbnails': ['Pages', 'Show page thumbnails and jump between pages.'], // proposed
  'sidebar.search': ['Search drawing', 'Find a tag or text on the drawing.'], // proposed
  'sidebar.comments': ['Comments', 'See every comment pinned to this drawing.'], // proposed
  'tool.select': ['Select', 'Click a node, shape or annotation to select it. Drag to move it.'], // proposed
  'tool.rectangle': ['Rectangle', 'Draw a box to mark an area on the drawing.'], // proposed
  'tool.circle': ['Circle', 'Draw a circle around a vessel, instrument or valve.'], // proposed
  'tool.comment': ['Comment', 'Pin a note to a point on the drawing for your team.'], // proposed
  'tool.arrow': ['Arrow', 'Point from one item to another, for example along a pipe run.'], // proposed
  'tool.cloud': ['Revision cloud', 'Draw a cloud around a change that needs review.'], // proposed
  'tool.pen': ['Pen', 'Freehand mark-up with your finger or Apple Pencil.'], // proposed
  'tool.highlighter': ['Highlighter', 'Highlight text or a line without hiding the drawing.'], // proposed
  'tool.text': ['Text', 'Place a text label on the drawing.'], // proposed
  'zoom.out': ['Zoom out', 'Show more of the drawing.'], // proposed
  'zoom.in': ['Zoom in', 'Look closer. You can also pinch the drawing.'], // proposed

  // toolbar and run menu
  'toolbar.run': ['Run HAZOP pipeline', 'Reads the drawing, traces pipe runs and proposes HAZOP nodes. It takes a few minutes and keeps running if you close the dialog.'], // proposed
  'toolbar.runOptions': ['Run options', 'Choose Workflow or Harness run.'], // proposed
  'toolbar.nodes': ['Nodes', 'Jump to any node on the drawing. The number is how many nodes exist.'], // proposed
  'toolbar.recommendations': ['Recommendations', 'Review the actions the analysis suggests, and add your own.'], // proposed
  'toolbar.studyPackage': ['Study package', 'The documents this study needs. 1/7 means one of seven has been provided.'], // proposed
  'toolbar.bots': ['Bots', 'Choose and set up the assistants that help with this study.'], // proposed
  'toolbar.review': ['Review tools', 'Recommendations, Study package and Bots.'], // proposed
  'toolbar.view3d': ['3D', 'Open the whole drawing as a plant model, or see the HAZOP nodes in 3D.'], // proposed
  'toolbar.exportPdf': ['Export PDF', 'Download the drawing with your marked annotations.'], // proposed
  'toolbar.more': ['More', 'Recommendations, Study package, Bots, 3D and Export.'], // proposed

  // shell
  'shell.menu': ['Menu', 'Show the full navigation.'], // proposed
  'shell.helpMode': ['Help mode', 'Tap any control to see what it does, without using it. Tap this again to leave.'], // proposed
  'rail.viewer': ['P&ID Viewer', 'The drawing, the HAZOP run and the chat.'], // proposed
  'rail.team': ['Team', 'People in this workspace and their roles.'], // proposed
  'rail.help': ['Help and tour', 'Guided tour, what each control does, and About.'], // proposed
  'step.upload': ['1 Upload', 'Drawing is open.'], // proposed
  'step.analyse': ['2 Analyse', 'The HAZOP pipeline has run.'], // proposed
  'step.review': ['3 Review nodes', 'Accept, reject or merge the proposed nodes.'], // proposed
  'step.worksheet': ['4 Worksheet', 'Rate risk and add safeguards for each node.'], // proposed
  'step.export': ['5 Export', 'Download the drawing and the worksheet.'], // proposed

  // chat
  'chat.tab': ['Chat', 'Ask the assistant about the drawing, or see what it found.'], // proposed
  'chat.questions': ['Questions', 'Questions the analysis needs you to answer.'], // proposed
  'chat.changes': ['Changes', 'Changes the assistant proposes. Nothing changes until you accept.'], // proposed
  'chat.close': ['Close chat', 'The conversation stays. Reopen from the Chat tab.'], // proposed
  'chat.zoomPoint': ['Show on drawing', 'Zoom the drawing to where the assistant looked.'], // proposed
  'node.accept': ['Accept node', 'Keep this node as drawn. You can still edit it later.'], // proposed
  'node.reject': ['Reject node', 'Discard this proposal. The drawing is not changed.'], // proposed
  'node.worksheet': ['Open worksheet', "Open this node's deviations, causes and safeguards."], // proposed
  'node.zoom': ['Zoom to node', 'Zoom to this node.'], // proposed

  // run dialog and 3D view
  'run.minimise': ['Minimise', 'The run keeps going. Progress stays in the Chat tab.'], // proposed
  'view3d.top': ['Top view', 'Look straight down at the plant.'], // proposed
  'view3d.reset': ['Reset view', 'Go back to the default angle.'], // proposed
  'view3d.zoomIn': ['Zoom in', 'Or pinch.'], // proposed
  'view3d.zoomOut': ['Zoom out', 'Or pinch.'], // proposed

  // migrated from native title= (wording kept from the old titles where they had any; the rest proposed)
  'toolbar.progress3d': ['3D processing', 'The nodes are done. The 3D model is still being built: open the run card to follow it.'], // proposed
  'toolbar.progress': ['Run in progress', "Open the run's progress."], // proposed
  'dialog.close': ['Close', 'Close this window.', 'Esc'], // proposed; Esc is the real shortcut here
  'shell.upload': ['Back to the upload page', 'Leave this drawing and open another.'], // proposed
  'operator.history': ['Six-month history', 'AI cost for the last six months, newest first.'], // proposed
  'change.needPreview': ['Show it on the drawing first', 'Then you can review its preview and accept.'], // proposed
  'node.undo': ['Undo', 'Put this node back to waiting for review.'], // proposed
  'chat.open': ['Open chat', 'Show the assistant panel.'], // proposed
  'chat.collapse': ['Collapse chat', 'The conversation stays. Reopen it from the chat button.'], // proposed
  'chat.send': ['Send message', 'Send this message to the assistant.'], // proposed
  'sidebar.askSelection': ['Ask about selection', 'Then draw a rectangle with the rectangle tool: the items it touches are attached to your question.'],
  'recent.follow': ['Follow the analysis', 'Watch this drawing\'s run as it goes.'], // proposed
  'recent.open': ['Open drawing', 'Open it with its nodes and worksheets.'],
  'pkg.remove': ['Remove', 'Take this document out of the study package.'], // proposed
  'comment.resolve': ['Resolve', 'Mark this thread as done.'], // proposed
  'comment.reopen': ['Reopen', 'Open this thread again.'], // proposed
  'worksheet.edit': ['Click to edit', 'Click, or press Enter, to change this text.'], // proposed
  'worksheet.generate': ['Generate worksheet', "Draft this node's deviations, causes (with their valve / line tags), consequences, safeguards and recommendations from the drawing, the C&E table and the study package. Deviations already here are kept."],
  'worksheet.exportExcel': ['Export Excel', 'Every node of this drawing, one sheet each.'],
  'worksheet.missing': ['Study package', 'Some documents are missing.'], // body is replaced with the missing list
  'worksheet.severity': ['Severity', 'Scale of 1 to 5.'],
  'worksheet.likelihood': ['Likelihood', 'Scale of 1 to 5.'],
  'worksheet.risk': ['Risk rating', 'Severity × Likelihood (example 5×5 matrix).'],
  'worksheet.needsReview': ['Needs review', 'A reviewer should check this row.'], // body is replaced with the reason
} as const satisfies Record<string, Copy>

export type TipId = keyof typeof COPY

/** The `data-tip` value for a control: "Title||Body||Optional key". Usage: <button data-tip={tip('node.accept')} aria-label="Accept node"> */
export function tip(id: TipId, over?: { title?: string; body?: string }): string {
  const [title, body, key] = COPY[id] as Copy
  return [over?.title ?? title, over?.body ?? body, key].filter((part) => part !== undefined).join('||')
}

/** Longer text for the "i" popovers (InfoPopover). */
export const INFO = {
  studyPackage: ['What is a study package?', 'The set of drawings and data sheets the HAZOP study reads from. Missing items lower the quality of the analysis.'], // proposed
  nodes: ['What is a node?', 'A node is one part of the plant studied on its own, for example a tank with its feed and outlet lines. Each node gets its own HAZOP worksheet.'], // proposed
  riskMatrix: ['How is risk rated?', 'Risk is Severity times Likelihood, each on a scale of 1 to 5. The higher the number, the sooner the row needs a safeguard or an action.'], // proposed (not wired to a control yet)
} as const satisfies Record<string, Copy>
