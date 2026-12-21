# Tour UI map

## Current tour targets

The [tour spec](../SPEC-tour.md) describes the shipped paths and [the project guidance](../../CLAUDE.md) explains how to keep this map current. The walk below is the original evidence. Selector proposals and line numbers there describe the UI at the time of that walk.

| Surface | Owning component | Stable target and current behavior |
|---|---|---|
| Navigation rail | `src/Portal.tsx` | `rail`, `rail-viewer`, `rail-drawings`, `rail-team`, `rail-help`. The tour reveals the overlay at 760 px and below. The overlay slides in over 0.2 s, so the tour measures again when the slide ends. |
| Upload screen | `src/components/UploadScreen.tsx` | `upload` highlights the **Open a P&ID drawing** section and explains **Choose PDF** and **Recent drawings**. From Team, the closing card highlights `rail-drawings`. |
| Drawing stage | `src/App.tsx`, `src/components/ViewerToolbar.tsx` | `drawing-dock`, `drawing`, `toolbar`, `run-menu`, `toolbar-more`. Run and More are highlight-only. |
| Nodes | `src/components/DrawingDock.tsx` | `nodes-dock`, `node-first`. The first chip can use its existing zoom action and advance the card. Below 520 px the card is a bottom sheet and moves to the top when it would cover this dock. |
| Worksheet entry | `src/components/ChatPanel.tsx` | `worksheet-entry` marks each node's worksheet button. The tour presents Chat, resolves the first visible button, and highlights it without opening the worksheet. Any worksheet redesign should check this entry point. |
| Chat and Reasoning | `src/components/ChatPanel.tsx`, `src/components/ReviewSidebar.tsx`, `src/components/ReasoningCard.tsx` | `chat-panel`, `chat-tabs`, `zoom-point`. Chat is a drawer below 1100 px. The zoom step requires a chat-renderable Reasoning trace. The highlighted zoom chip uses its existing zoom action (`ReasoningCard.tsx:48`) and advances the card, like `node-first`. The Sparrow gem is hidden whenever Questions or Changes is the visible sidebar tab (`App.tsx`, `hideTourGem`). |
| Help mode | `src/design/Tooltip.tsx` | `help-mode` highlights the **?** toggle on the final card when a drawing is open. |

Current behavior was checked with mocked Playwright paths at 1180 × 820, 820 × 1180, 744 × 820 (offer start, rail slide) and 480 × 820 (rail overlay and node step). The original walk used a signed-in browser. Its raw captures and screenshots are kept locally because they contain drawing data.

## Original read-only walk (2026-12-18, branch feat/tour)

Method: Playwright headed, dev app, 1180x820 and 820x1180, signed in by the user. Clicked only: Help and tour (open, Esc), sidebar tabs, Run options (open, Esc), chat edge tab, scrim. Never Run, Generate, Export, Accept, Reject, Delete, Submit, Drawings. Raw facts: `facts-fresh.json` (landscape + Team), `facts-port.json` (portrait). Shots: `shots/` (real drawing data: review before sharing).

**Limit of this walk.** `effluent-evaporation-flowsheet-b.pdf` was NOT fresh: it reopened with 8 nodes, 8 node cards, worksheet counts and old chat ("Reopened ... with the nodes from its last HAZOP run"). So I saw the **analysed (Workflow run)** state live. I did **not** see a never-analysed drawing, and no Harness reasoning card, so zoom-point tags are **code only**. "Never analysed" below is from code.

## A. The real rail

| id | label | route / action | icon | note |
|---|---|---|---|---|
| viewer | P&ID Viewer | `/viewer` (section Application) | schema | `Portal.tsx:332` |
| drawings | Drawings | no route: opens the upload screen (`inklayer:new-file`) | folder_open | **missed by the Help tour prompt.** Pressing it from an open drawing leaves the drawing (code only): the tour must never press it |
| team | Team (+count) | `/team` | groups | `Portal.tsx:334` |
| help | Help and tour (foot) | Popover menu; today one item: "About Sparrow RMS" | help | `Portal.tsx:382-391`. Take the tour / Show tooltips / Replay not there yet |

Widths: >=1100 labelled rail (203x48 items). 760-1099 icon-only rail (47x48, tooltips via `data-tip`), still visible at 820. Below 760 the rail is an overlay behind the header `menu-button` (aria "Open navigation"); the menu button is also in the DOM at 820 (verified).

## B. The UI graph (in tour order)

Legend: F = fresh (never analysed), A = analysed. Live = verified in the browser; code = file only. Hook = a stable selector exists today, no `data-tour` yet.

| id | what the user sees | file / component | proposed `data-tour` | F | A | requires | checked | hook today |
|---|---|---|---|---|---|---|---|---|
| 1 rail | left rail | `Portal.tsx` `aside#main-rail` | `rail` | yes | yes | none | live | `#main-rail` |
| 1.1 viewer | P&ID Viewer item | `Portal.tsx:336` railItem | `rail-viewer` | yes | yes | none | live | `aria-label` |
| 1.2 drawings | Drawings item (missed) | same | `rail-drawings` | yes | yes | none | live | `aria-label` |
| 1.3 team | Team item | same | `rail-team` | yes | yes | none | live | `aria-label` |
| 1.4 help | Help and tour item | `Portal.tsx:382` Popover trigger | `rail-help` | yes | yes | none | live | `aria-label="Help and tour"` |
| 2 dock | drawing area + toolbar + node tray | `App.tsx:1595` `.ds-stage`, `DrawingDock.tsx` | `drawing-dock` | yes | yes | drawing open (`pdfData`) | live | `.ds-stage` |
| 2.1 toolbar | header row: Jump to node, Run, More | `ViewerToolbar.tsx` | `toolbar` | yes | yes | drawing open | live | `.viewer-toolbar` |
| 2.1a run | Run split button ("run this first") | `ViewerToolbar.tsx:150` SplitButton | `run-menu` (on `.viewer-toolbar-split`) | yes | yes (still shown) | drawing open | live | `.viewer-toolbar-split` |
| 2.1b more | "More" menu (Recommendations, Study package, Export, 2D/3D live here) | `ViewerToolbar.tsx:177` | `toolbar-more` | yes | yes | drawing open | live | `.tb-more`, aria "More" |
| 2.1c nodesmenu | "Jump to node" list | `ViewerToolbar.tsx:84` | `toolbar-nodes` | **no** (only if nodes) | yes | nodes exist | live | aria "Jump to node in chat" |
| 2.2 drawing | the PDF + engine controls (zoom, Fit sheet, page, tools) | `PdfAnnotator` (inklayer-react) in `.ds-stage-draw` | `drawing` (on `.ds-stage-draw`) | yes | yes | drawing built* | live | `.ds-stage-draw` |
| 2.2a zoom | Zoom in / out / Fit sheet / readout | inklayer-react | none reachable | yes | yes | drawing | live | aria "Zoom in", "Zoom out", "Fit sheet" (engine-owned) |
| 2.3 nodes | node tray: "Nodes N" toggle + N1..N8 buttons | `DrawingDock.tsx` `.sp-dock` | `nodes-dock` | yes (tray says "No nodes yet. Run the analysis to propose them.") | yes (8) | nodes exist | live (A) / code (F) | `.sp-dock`, `.sp-tray` |
| 2.3a first node | first N chip | `DrawingDock.tsx:34` `.sp-tn` | `node-first` | no | yes | nodes exist | live | `.sp-tn:first-child` |
| 2.4 worksheet | "HAZOP worksheet (n)" button on each node card in the chat | `ChatPanel.tsx:336` `.node-card-worksheet` | `worksheet-entry` (first one) | no | yes | nodes exist AND chat visible | live | `.node-card-worksheet` |
| 3 chat | right panel: Chat / Questions / Changes | `ChatPanel.tsx:412` `aside.chat-panel`, `ReviewSidebar.tsx` | `chat-panel` | yes | yes | none | live | `.chat-panel` |
| 3.1 tabs | Chat, Questions, Changes tabs (**missed by prompt**) | `ReviewSidebar.tsx:70` Tabs `idBase="rail"` | `chat-tabs` | yes | yes | none | live | `#rail-tab-chat/questions/changes` |
| 3.1a questions | Questions tab (empty "0" here) | `QuestionsTab.tsx` | `tab-questions` | yes, empty | content only after a Harness run | harness review exists | live (empty) | `#rail-tab-questions` |
| 3.1b changes | Changes tab ("0" here) | `ChangesTab.tsx` | `tab-changes` | yes, empty | content only after review | review exists | live (empty) | `#rail-tab-changes` |
| 3.2 nodecards | node cards in Chat | `ChatPanel.tsx` | none | no | yes (8) | nodes | live | `[data-node-number]` |
| 3.3 zoom tags | blue zoom-point chips in a Reasoning card | `ReasoningCard.tsx:44` `.reasoning-chip` | `zoom-point` (first) | no | **only after a Harness run** (0 here) | reasoning exists | **code only** | `.reasoning-chip` |
| 3.4 composer | "Message the assistant" | `ChatPanel.tsx` | `chat-input` | yes | yes | none | live | aria/placeholder |
| 3.5 edge tab | green round "Open chat" button, only when chat is closed or a drawer | `ChatPanel.tsx:401` | `chat-open` | yes | yes | chat closed | live (820) | `.chat-edge-tab` |

\* Prompt said "drawing built". See C: there is no separate "built" state; a PDF is either open or not.

**Missed by the Help tour prompt:** Drawings rail item; Chat/Questions/Changes tabs; the toolbar (Jump to node, Run options, More); engine zoom controls and Quick guide card; the header "?" Help mode toggle and profile menu (`Portal.tsx:366`).
**In the prompt but absent today:** "Take the tour / Replay" menu items (to be built); a separate "worksheet entry" outside the chat (it is per node card).

## C. The three situations (skip rule: failed `requires` skips the step and its children)

Today's toolbar shows only Jump to node, Run, Run options, More at both widths (the engine header is narrow; Recommendations, Study package, Export, 2D/3D sit under **More**, verified live).

**1. No drawing open** (upload screen, `App.tsx:1569`; or on Team)
1. Left panel (rail): viewer, drawings, team, help.
2. Skipped: drawing dock (+ toolbar, run, drawing, nodes, worksheet), chat panel (the chat is part of the viewer, not mounted). Tour says nothing more, or offers "Open a drawing to continue".
Note: on `/team` the viewer, if mounted earlier, is inside a `hidden` wrapper (`Portal.tsx:316`), so its targets measure 0x0: treat hidden as missing.

**2. Drawing open, never analysed** (code only)
1. Rail (+ children).
2. Chat panel (top level), tabs child: Chat, Questions, Changes (empty).
3. Drawing dock: toolbar, **Run this first** (run-menu), drawing (zoom controls out of reach).
4. Skipped: nodes dock + first node, worksheet entry, zoom tags, "jump to node".
Order per SPEC-tour: 1, 3, 2 ("Run first" last).

**3. Drawing analysed** (live, Workflow run: 8 nodes, no zoom tags)
1. Rail. 2. Drawing dock: toolbar, run, drawing, nodes dock, node-first, worksheet entry (must open the chat drawer first below 1100 px, see E). 3. Chat: tabs, node cards.
4. Zoom tags: skipped unless a Harness run exists (`ctx.zoomtag`). In this drawing it is skipped.

## D. "Run this first"

Target: the Run split button wrapper `.viewer-toolbar-split` (`ViewerToolbar.tsx:150`) at 46+34 px: main button (aria "Run HAZOP pipeline") + caret (aria "Run options"). Live bbox: x472,y65 (1180) / x312,y65 (820), 80x34. Proposed attribute: `data-tour="run-menu"` on the wrapper `div`. The tour **highlights only**: the cut-out must not capture presses (use `pointer-events:none` on the cut-out and never forward the click); it never calls `onClick`, and step "Next" must not be the Run button. While running, the wrapper is replaced by a "Running…" Button (`ViewerToolbar.tsx:143`): the target disappears, so the tour should skip the step during a run. For non-admins the button is disabled but present (live not tested: user is admin).
Run options menu contains two items (live): "Workflow: The normal pipeline run", "Harness run: Agents read the drawing step by step and ask questions." Never open it from the tour.

## E. Problems

1. **Below 1100 px the node cards and worksheet buttons are not in the DOM** until the chat drawer is opened (live: portrait 0 cards closed, 8 open). `worksheet-entry` and node cards have no target; the tour would have to open the drawer (navigation only, `setDrawerOpen`, `App.tsx:1716`) and wait for it. Also `chatTextSample` is empty while closed.
2. **Chat panel itself** is `aside.chat-panel` at >=1100, but at 820 it is a drawer with `.chat-scrim`; the edge tab `.chat-edge-tab` is the way in. The scrim blocks pointer events on everything else: do not open it during steps that point at the drawing.
3. **inklayer-react**: the engine's own header (search, comments, page, zoom, Fit sheet, tool buttons) cannot take `data-tour`. Wrap with our own element (`.ds-stage-draw`, `.ds-stage`) and point at that. **11 tool buttons have no accessible name** (class `rt-BaseButton`, no aria-label, no text; seen live). Not ours to fix, report to the engine owner; avoid targeting them.
4. **Quick guide card** (`quickGuide.ts`) overlays the top-left of the drawing (live, both widths) and may collide with tour cards; the tour card must clear it or the card should be hidden while touring.
5. **Hidden viewer on Team**: `applicationOpened && hidden={section!=='Application'}` keeps the viewer in the DOM, so selectors match but have size 0. Use a visibility test (`getBoundingClientRect` > 0 and not inside `[hidden]`), not `querySelector` alone.
6. **Toolbar items depend on width and role**: Recommendations/Study package/Export/2D-3D are `tb-hide-s` and, with the narrow engine header, show only under **More** even at 1180. Point at **More**, not at them. Nodes menu button only exists when nodes exist.
7. **Duplicates**: `.node-card-worksheet` x8 (use first visible), "Fit sheet" x2 (engine, one in the Quick view bar), `.reasoning-chip` per card. `data-tour` must go on one element; use "first visible" resolution.
8. **Rail hides labels at 760-1099** (icon-only) but keeps `aria-label`; tooltip-only text. Fine for targets. Below 760 the rail is an overlay: opening it means pressing the header `menu-button` (navigation only).
9. **Target moves**: node tray scrolls horizontally (`sp-tray`, 8 chips fit at 1180 and at 820 only 3 are in view); `node-first` stays at the left edge. Drawing zoom changes do not move dock targets.
10. **Drawings item** replaces the viewer with the upload screen (code only): never target it with a press, only highlight.
11. **Help mode "?" toggle** and the header profile menu are not in the prompt; not needed for the tour, but the "Help and tour" Popover will need its new items.

## F. `ctx` checks (do not implement)

State lives in `App.tsx` (`PidViewer`), `Portal.tsx` cannot see it, so expose it through a tiny store or a window event.

| ctx | compute | where |
|---|---|---|
| `ctx.drawing` | `pdfData != null` (`App.tsx:68`; the upload screen renders when it is null, `App.tsx:1569`). From the DOM: `!!document.querySelector('.viewer-shell')` and not inside `[hidden]` | `App.tsx:68`, `Portal.tsx:316` |
| `ctx.analysed` | `reviewedNodes.length > 0` (`App.tsx:507`), same as the node dock showing chips. DOM: `.sp-tn` count > 0. "Never analysed" = tray shows `.sp-tray-empty` | `App.tsx:507`, `DrawingDock.tsx:31` |
| `ctx.running` | `isBusy` (`App.tsx` toolbar `isAnalyzing`) or `pipelineRun?.open` / `harnessCard?.open`; also DOM: `[role=dialog]` open | `App.tsx:1640-1660` |
| `ctx.zoomtag` | `messages.some(m => m.kind==='reasoning' && m.items.some(i => i.kind==='zoom'))` (`ReasoningCard.tsx` counts `run.items.length - steps.length`). DOM: `.reasoning-chip` count > 0 (needs the Chat tab visible and the drawer open under 1100) | `ReasoningCard.tsx:79`, `ChatPanel.tsx:444` |
| `ctx.chatShown` | wide: `!chatCollapsed`; narrow: `drawerOpen` (`App.tsx:74-75, 1547`). DOM: `.chat-panel` bbox visible | `App.tsx` |
| `ctx.narrow` | `matchMedia('(min-width:1100px)')` false (`WIDE_QUERY`, `App.tsx:56`) | `App.tsx:56` |

Rule suggestion: evaluate `requires` against the DOM (visible, nonzero, not `[hidden]`) so the tour needs no new React state, except `ctx.zoomtag`/`analysed` which are also DOM-visible once the drawer is open.

## Recommended changes to the Help tour prompt
1. Add **Drawings** to the rail list; keep the tour from pressing it.
2. Add the three chat tabs and **More** (and Jump to node) to the tree; note Recommendations/Export/3D are under **More**.
3. `worksheet-entry` and `node-first`: the worksheet button is per node card in the chat; under 1100 px the tour must open the drawer first.
4. "Drawing not built" should read "drawing open, no nodes": the code has no separate "built" state.
5. Zoom-point tags exist only after a **Harness** run (a Workflow run gives none): the `zoom-point` step is skipped for most drawings.
6. Add a rule: a target that is hidden (zero size or inside `[hidden]`) counts as missing.

## Addendum 2026-12-18: second drawing (Harness state, live)
Drawing "New Ammonia Scrubber P & ID test run-copy.pdf" (opened by the user; files `facts-harness.json`, `shots/harness-*`): reopened with 8 nodes, **Questions tab = 35**, Changes 0, same dock and toolbar as before at 1180 and 820. **No Reasoning card and no `.reasoning-chip` in the chat** (0 at both widths). Reopening only adds "Reopened ... with the nodes from its last HAZOP run"; reasoning cards are built from run events in the session (`App.tsx:852`, `:909`). So `zoom-point` exists only in a session that ran or followed a Harness run, and is folded (an Accordion titled "Reasoning") once the run ends (`ReasoningCard.tsx:70`). Treat `zoom-point` as skipped on any reopened drawing; to see it live a run must be followed in the session (not done: no run started). Never-analysed drawing: still not walked.

## Addendum 2: never-analysed drawing, verified live (2026-12-18)
Drawing `pid-sample.pdf` (files `facts-never.json`, `shots/never-*`), both viewports. Verified:
- Dock shows the toggle "Nodes" (no count) and the text **"No nodes yet. Run the analysis to propose them."** (`.sp-tray-empty`); 0 `.sp-tn`.
- Toolbar has **only** Run HAZOP pipeline (46x34), Run options, More. **No "Jump to node" button** (it needs nodes). Run enabled for admin. Run options menu: Workflow, Harness run (read only).
- Chat is visible at 1180 with the empty state "No messages yet. Run the HAZOP pipeline to get this drawing's nodes..."; tabs Chat, Questions 0, Changes 0. At 820 the chat is a drawer with the edge tab (1).
- 0 node cards, 0 worksheet buttons, 0 zoom chips. Quick guide card shows over the drawing.
So scenario 2 in section C is now **live-verified**: steps skipped = nodes dock chips, first node, worksheet entry, zoom tags, Jump to node. Still present and targetable: rail, toolbar, Run (highlight), More, drawing, chat panel, tabs (all empty), the empty-state dock ("Nodes" toggle, `.sp-dock`).
