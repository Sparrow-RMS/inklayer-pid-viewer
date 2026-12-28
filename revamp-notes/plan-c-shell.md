# Plan: item c, navigation shell

Read-only planning pass, 2026-12-16. Line numbers are from the working tree on that date. **App.tsx and Portal.tsx are being edited by other agents (item a already changed Portal.tsx), so line numbers drift. Before every edit, find the code by its text, not by the line number. On shared files use the Edit tool only, never Write the whole file.**

Sources: `revamp-notes/SPEC.md` (Item c), reference page tab c (mock CSS/JS + "Width classes" table), `ipad-audit/code-findings.md` §2, §5-9, §11, `ui-audit/code-audit.md` §2, §7.

---

## 0. Decisions with evidence

### 0.1 Toolbar location: restyle it inside the engine header (do NOT move it out)
Evidence:
1. `actions` is the only place the app gets `exportToPdf` and `getAnnotations` (App.tsx:1692-1693, `annotatorApiRef`). Types: `node_modules/inklayer-react/dist/index.d.ts:591-596`.
2. The engine header (`index.es.js:1172-1195`) also holds the engine's own controls: the navigation-sidebar toggle (`:1174-1187`) and the sidebar-panel buttons (search etc., `Q`, `:1152-1164`, rendered next to our actions at `:1191-1194`). No prop hides the header, so moving our toolbar out still leaves a 45px engine row = two header rows.
3. The header height is a CSS variable on the engine root: `._InkLayerViewer_1ief7_1{--header-height:45px;--toolbar-height:40px}` (inklayer-react.css). `layoutStyle` is passed as the inline `style` of that same root (`index.es.js:1169` `style: s`, `:11429/11464` `style: a`), so `layoutStyle={{'--header-height':'56px'}}` raises it through a public prop, with no hashed class name.
4. Row order already matches the mock: our page head + steps (new, above PdfAnnotator) → engine header = our toolbar row → engine tool row (`viewerContainer-header`, `:1207`, select/rect/... tools, already scrolls sideways) → drawing.
Remaining restyle needs hashed class names (pinned by `inklayer-react ^1.2.3`, caret, see risks). Use substring selectors scoped to `.ds-stage`, e.g. `.ds-stage [class*="_viewerHeader-title-name_"]{display:none}` (the file name moves to the page head), `[class*="_viewerHeader-title-left_"]{flex:0 0 auto}`, `[class*="_viewerHeader-title-actions_"]{flex:1 1 0;min-width:0}`, `[class*="_viewerHeader-title-actions_"] > .rt-Flex{width:100%}`, `.viewer-toolbar{flex:1 1 auto;min-width:0}`. If a selector stops matching (after a package upgrade) the toolbar falls back to its natural width, as it is today. Write this into REPORT.md.

### 0.2 No `container-type` on shell elements: use media queries for the shell and a ResizeObserver class for the main column
`container-type: inline-size` applies layout containment, and that makes the element the containing block for `position:fixed` descendants. Inside `.dashboard-main` / `.application-workspace` / `.ds-stage` these are fixed: chat panel (`ChatPanel.css:1-14`), NodeMergeMenu (`NodeMergeMenu.css:2`), toolbar menus (`ViewerToolbar.css:53`), all dialogs/backdrops, toasts. A container there would move all of them.
- Shell width classes (1100 / 760 / 520) → `@media (min-width/max-width)`. The shell is the full viewport, so viewport width = shell width, and JS `matchMedia` uses the same numbers exactly.
- Main-column classes for the toolbar (labels >=720, "More" <520) → App puts `data-w="s|m|l"` on `.ds-stage`, set by a `ResizeObserver` on `drawingStage` (stores the class, not the pixel width, so App only re-renders when the class changes). CSS: `.ds-stage[data-w=l] .viewer-toolbar-label{display:inline}` etc.
This is a deviation from the wording "container queries" (the intent, sizing from container width rather than device, is kept). Orchestrator/user to ack (Q11).

### 0.3 Chat: same component at every width, only props and CSS change
`ReviewSidebar` → `ChatPanel` is always rendered while a PDF is open. `ChatPanel` keeps `draft` in `useState` (ChatPanel.tsx:357) **above** its `collapsed` early return (:386-391), so the draft survives collapse/drawer close. Rule for every step: never render a different tree per width (no `isWide ? <A/> : <B/>` around ReviewSidebar, PdfAnnotator, HazopWorksheet).

---

## 1. Target structure

```
div.dashboard-shell.v6               grid rows: var(--topbar-h) minmax(0,1fr); height:100dvh   [data-nav-open]
  header.dashboard-header            60px: [menu btn <1100][SparrowLockup][breadcrumb >=900][spacer][help-mode slot][account]
  div.dashboard-body                 grid cols: var(--rail-w) minmax(0,1fr); min-height:0
    aside.dashboard-sidebar#main-rail  position:fixed; top:var(--topbar-h); left:0; bottom:0; width:var(--rail-w) (240 when nav open)
    div.nav-scrim                    only <1100 and nav open (CSS shows it)
    div.dashboard-main               grid-column:2; min-height:0; overflow:auto (Team scrolls here)
      main.team-content | div.application-workspace.pdf-application  height:100%; overflow:hidden
        App (PDF open):
        div.viewer-shell             grid rows: auto minmax(0,1fr); height:100%; [data-chat-docked] -> margin-right: var(--chat-w)
          div.viewer-pagehead        file name + "N nodes · P pages" (real data only) + StepsBar
          div.ds-stage[data-w]       PdfAnnotator (width/height 100%), ViewportZoomLabel, ds-dock
        ReviewSidebar (aside.chat-panel, fixed: top var(--topbar-h), right 0, bottom 0, width var(--chat-w))
        div.chat-scrim               only when drawer open (<1100)
        dialogs/menus as today (rightOffset = dockW)
```

CSS variables (Portal.css, on `.dashboard-shell.v6`):
| var | >=1100 | 760-1099 | 520-759 | <520 |
|---|---|---|---|---|
| `--topbar-h` | 60px | 60px | 60px | 60px |
| `--rail-w` | 228px | 72px | 0px | 0px |
| `--chat-w` | 340px (docked) | 340px drawer | 340px drawer | 100vw sheet |
Bridges (keep the names so `HazopWorksheet.css:3-4,166` keeps working; that file has the user's uncommitted edits, do not touch it): `.application-workspace.pdf-application{--viewer-sidebar-width:var(--rail-w);--viewer-top-offset:var(--topbar-h)}`.
Colours for the rail (decision 9, no token swap): active `background:#E6F4EC; color:#0F6B3A; box-shadow: inset 3px 0 0 #1F9A55`.
z-index: top bar 13, rail 12, nav scrim 11, chat drawer 36, chat scrim 35, edge tab 34 (above dialog backdrops 20-30, below toasts 40).

Flag: `export const SHELL_V6 = true` in `src/lib/features.ts` (next to BOTS_ENABLED). It gates (a) the `v6` class on `.dashboard-shell` in Portal.tsx, (b) in App: fluid `layoutStyle` vs the old vw maths, page head render, `isWide` (`SHELL_V6 ? matchMedia : true`). New CSS is scoped under `.dashboard-shell.v6`; old 760px block gets `:not(.v6)`. Step C9 removes the flag and the old rules after the hand test.

---

## 2. Steps (ordered; each one small)

### C1a Touch/16px/dvh/overscroll/safe-area: CSS only (INDEPENDENT, can start now)
Files: `src/index.css`, `src/design/components.css`, `src/components/ChatPanel.css`, `src/components/UploadScreen.css`, `src/Portal.css` (only the `100vh` tokens).
- 16px fields: one rule in index.css: `@media (pointer: coarse){ input:not([type=checkbox]):not([type=radio]):not([type=range]), select, textarea { font-size: max(16px, 1em) !important } }` (Q5: everywhere or touch only). Also add `textarea` to the reset at `index.css:32`.
- `100vh` → `100dvh`: Portal.css:29,63,109,146,147,170,293,328; UploadScreen.css:3 (change `min-height:100vh` to `min-height:0`: it is inside the fixed-height workspace and today clips its bottom); components.css:303 (`.ds-rail--stacked`, no users). HazopWorksheet.css:161 → change that one line only, with Edit (user's file). App.tsx:1678 goes away in C3b. The inklayer CSS `.radix-themes{min-height:100vh}` is counted by `__sparrowTouchAudit` and cannot be removed → "explained".
- overscroll: one rule in components.css: `.chat-panel-messages, .ds-panel, .ds-ws, .recs-body, .pkg-body?, .bots ... { overscroll-behavior: contain }`. The coder reads the real class names at StudyPackage.css:85, BotsPanel.css:110,174,415, PlantNodes3D.css:140 (PipelineRunDialog belongs to item f).
- safe-area: `.chat-panel-input-row.ds-field{padding-bottom:max(10px, env(safe-area-inset-bottom))}` (ChatPanel.css:187), `.ds-toast`, `.ds-corner-loading` bottom `calc(var(--ds-s4) + env(safe-area-inset-bottom))` (components.css:197,339), `.ds-dock` bottom.
- 44px: `.node-card-actions button{min-height:44px}` (ChatPanel.css:298), `.chat-panel-icon-btn{min-width:44px;min-height:44px}` (:47), `.ds-dock .ds-btn{min-height:44px;min-width:44px}` (components.css:168), send button 44 (ChatPanel.css:204-212).
Verify: `npm run build`; at 1280 the dock layout still fits (`npx playwright test e2e/toolbar.spec.ts`); `__sparrowTouchAudit` at 820x1180: `inputs.fontUnder16px` 0 (with touch emulation), `rulesUsing100vh` = only the inklayer rule.

### C1b Viewport meta (after item a has finished index.html)
`index.html:6` → `width=device-width, initial-scale=1.0, viewport-fit=cover, interactive-widget=resizes-content`. Verify: build, page loads, no zoom change on desktop.

### C1c mousedown → pointerdown (independent per file; skip App.tsx here)
Swap the outside-press closers: `NodeMergeMenu.tsx:35`, `WorksheetComments.tsx:754`, `Operator.tsx:68`, `Portal.tsx:200` (InviteDialog; Portal.tsx only after item a is done with it), `BotsPanel.tsx:560`, `RecommendationsModal.tsx:74`, `StudyPackage.tsx:177`. Leave alone: `WorksheetComments.tsx:246,336,943` (they `preventDefault` to keep a text selection, they are not closers), `PipelineRunDialog.tsx:104` (item f), App.tsx:102/105 (done in C6), App.tsx:1654 (done in C3b: `onPointerDownCapture`, which fires before Konva's mousedown/touchstart, so the merge-menu coordinates are still ready).
**Backdrop ghost-click (Q6):** on touch, closing on `pointerdown` removes the backdrop before the tap's click, so the click lands on whatever is under it (e.g. a toolbar button). Proposed backdrop pattern: `onPointerDown={e => (downOnBackdrop.current = e.target === e.currentTarget)}` + `onClick={e => downOnBackdrop.current && e.target === e.currentTarget && onClose()}`. Document-level menu closers can use plain `pointerdown`.
Verify: e2e specs that close dialogs (recommendations, comments, loading) stay green; in WebKit touch emulation, tap a backdrop above the toolbar: the dialog closes and no toolbar action runs.

### C2 Move Toolbar out of App.tsx (pure move, cuts conflicts)
Move `Toolbar` (App.tsx:55-215, incl. `ICON`) verbatim to `src/components/ViewerToolbar.tsx` (default export), plus its imports (useRole/DENIED, exportFlatPdf, Spinner, pickNodeColor, BOTS_ENABLED, ViewerToolbar.css). App imports it. No behaviour change. Needs a quiet window on App.tsx:1-215 (item b must not be converting Toolbar titles at the same time, see §6).
Verify: `npm run build`, `npx playwright test e2e/toolbar.spec.ts` green.

### C3a Shell grid + rail (Portal only; RISKY, behind SHELL_V6; after item a is done with Portal.tsx/Portal.css)
- `features.ts`: add `SHELL_V6`.
- Portal.tsx `DashboardFrame` (~:313-343): `className={'dashboard-shell' + (SHELL_V6 ? ' v6' : '')}`; `const [navOpen, setNavOpen] = useState(false)` → `data-nav-open`; rail `id="main-rail"`; wrap each nav label in `<span className="nav-label">` (today it is a bare text node, :330); icon-only items get `aria-label` (item b adds `data-tip`). Close the nav on item click, on `pointerdown` on `.nav-scrim`, on Esc (keydown listener only while open; focus back to the menu button).
- Portal.css (new block, all under `.dashboard-shell.v6`): grid from §1, top bar 60px (`--header-h:60px`), `.dashboard-header{position:relative}` (no sticky needed), rail fixed with widths per class, items `min-height:48px`, `.nav-label`/`.nav-hint`/`.sidebar-section-label`/`.sidebar-card` hidden below 1100 unless nav open; <760 rail `transform:translateX(-100%); visibility:hidden` unless open (so Tab skips it); remove the violet tile: override `.selected .nav-icon` gradient and `::before` (Portal.css:155-158) with the green active style. Prefix the old 760px rules (Portal.css:310-319, 328) with `.dashboard-shell:not(.v6)`.
- Rail items included: Team, P&ID Viewer (the only routes, Portal.tsx:380-381). Excluded: Drawings, Worksheets (no route), Help and tour (no tour exists; About is in the profile menu). Q2. Note in REPORT.md.
Verify: Team page at 1280/1000/700/400: rail 228/72/hidden; menu button opens the overlay, scrim tap and Esc close it; Team roster still scrolls (inside `.dashboard-main`); no horizontal page scroll.

### C3b Fluid drawing (App.tsx; RISKY, behind SHELL_V6; after item f's App.tsx edits)
- App.tsx:1654 wrap: `<div className="viewer-shell" data-chat-docked={dockW ? '' : undefined}> <div className="viewer-pagehead">…</div> <div ref={drawingStage} className="ds-stage" data-w={stageClass} onPointerDownCapture=…>`.
- `layoutStyle` (App.tsx:1672-1679) → `SHELL_V6 ? { width:'100%', height:'100%', '--header-height':'56px' } as CSSProperties : <old object>`. Keep the old comment's warning in one line: percentages need a parent with a definite height.
- components.css:225 → `.ds-stage .radix-themes{min-height:0;height:100%}` (the engine's Theme root sits between `.ds-stage` and `#InkLayer`).
- `stageClass` via one ResizeObserver effect on `drawingStage` (deps `[pdfData]`), stores `'l'|'m'|'s'` (>=720 / >=520 / less).
- Delete `TOOLBAR_LEADING_PX` (:44) and the `maxWidth` prop (:77, :112, :1713) under the flag; set `CHAT_WIDTH_PX = 340` (:49).
- `const dockW = isWide && !chatCollapsed ? CHAT_WIDTH_PX : 0`; replace the 6 `chatCollapsed ? 0 : CHAT_WIDTH_PX` (:1794, :1809, :1855, :1866, :1875, :1883). Components keep their `rightOffset: number` prop (no edits to the 6 dialog files, which item b is also editing).
- Engine-header restyle selectors from 0.1 in `ViewerToolbar.css`.
- Page head content: file name (h1-level, ellipsis) + only real counts: node count (`reviewedNodes.length`) and page count (`Object.keys(pageDims).length`). Nothing else (rule 6). Steps bar slot left empty until C7.
Verify: open a drawing at 1180x820, 820x1180, 1280x720, 1920x900: the page fits on first load (compare with the old build), drawing >=480 wide at 760+ (measure `.ds-stage` width), toolbar `Export PDF` right edge <= chat left edge at 1280; Nodes toggle (remount via `annotatorKey`) keeps the scale; zoom-point chip zoom works (`e2e/viewportZoom.spec.ts`); the worksheet opens below the top bar and right of the rail.

### C4 Top bar contents (Portal.tsx; after C3a)
- Menu button (44x44, `aria-label="Open navigation"`, `aria-expanded`, `aria-controls="main-rail"`), CSS-hidden >=1100.
- Breadcrumb `Workspace › Drawings › <file>`: replace Portal.tsx:320's breadcrumb. File name comes from App: new optional prop `onFileName?: (name: string) => void` on App, called in an effect with `pdfData ? fileName : ''` (App.tsx:217 signature + one effect). Portal holds `fileName` state in `Dashboard` and passes it to `DashboardFrame`. Links: Workspace → `/team` (Q8), Drawings → `navigate('/viewer')` + `window.dispatchEvent(new Event('inklayer:new-file'))` (existing event, App.tsx:347-354), file → `aria-current="page"`. On Team: `Workspace › Team`. Hidden <900.
- Help-mode slot: `<span className="topbar-help-slot" />` between spacer and account; item b mounts its `?` toggle there (44x44).
- Account: keep `profile-button`; hide its name/role text below 900 (existing rule at Portal.css:312 moves into the v6 block).
Verify: breadcrumb shows the open file and updates on reopen; Drawings returns to the upload screen; Tab order: menu, lockup link (if any), breadcrumb links, help, account, then rail.

### C5 Chat drawer (App.tsx + ReviewSidebar.tsx + ChatPanel.tsx/.css; after C3b)
- New `src/lib/useMediaQuery.ts` (useSyncExternalStore over `matchMedia`, ~10 lines). App: `const isWide = SHELL_V6 ? useMediaQuery('(min-width: 1100px)') : true`.
- New state `const [drawerOpen, setDrawerOpen] = useState(false)` next to `chatCollapsed` (:223). ReviewSidebar gets `collapsed={isWide ? chatCollapsed : !drawerOpen}` and `onToggleCollapsed={isWide ? toggle chatCollapsed : toggle drawerOpen}` (:1761-1762).
- The 4 auto-open sites: `jumpToNode` (:642) opens both (`setChatCollapsed(false); setDrawerOpen(true)`); handleOpenSaved (:780), handleRunPipeline (:808), handleRunHarness (:994) only `setChatCollapsed(false)` (do not cover the drawing on narrow screens). Q4.
- Scrim: `{!isWide && drawerOpen && <div className="chat-scrim" onPointerDown={() => setDrawerOpen(false)} />}`; Esc closes the drawer (keydown listener while open, `stopPropagation` not needed; add `!(!isWide && drawerOpen)` to the worksheet `escapeEnabled` list at :1824 so one Esc does not close both). Focus back to the edge tab on close.
- Edge tab: ChatPanel.tsx:386-391 collapsed button becomes `<button className="chat-edge-tab" aria-label="Open chat"><span>Chat</span>{badge>0 && <em>{badge}</em>}</button>` (keep the aria-label: `e2e/ui/sidebar.spec.ts:190`). New ChatPanel prop `badge?: number`; ReviewSidebar passes `questionCount + cards.filter(c => c.status === 'pending').length` (ReviewSidebar.tsx:93-94). Keep "Collapse chat" button (:405) at all widths (Q1).
- ChatPanel.css: `.chat-panel.ds-sidebar` `top: var(--topbar-h, 0px)`; width `var(--chat-w, 340px)`; <1100 drawer z 36 + shadow; <520 `width:100vw`; `.chat-edge-tab` (right:0, top:50%, 48x96, vertical text, from the mock `.m-fab`), safe-area aware.
- Docked layout: `.viewer-shell[data-chat-docked]{margin-right:var(--chat-w)}` >=1100 only.
Verify: 1180: docked, collapse/open still work (`e2e/ui/sidebar.spec.ts` at 1600); 820: closed by default, edge tab shows count, opens over the drawing, scrim tap and Esc close it; typed draft is still there after close/open and after resizing 1180↔820; Jump to node (toolbar) opens the drawer at 820.

### C6 Toolbar groups (ViewerToolbar.tsx/.css only; after C2; can run beside C5)
- Order: Run HAZOP pipeline (split, primary) · Nodes (count) · spacer · Review ▾ (menuitems: Recommendations, Study package `n/m`, Bots if BOTS_ENABLED) · 3D ▾ (as today) · Export PDF (icon) · More (only `data-w=s`): Recommendations, Study package, Bots, 3D view, Nodes in 3D, Export PDF.
- Extend the `menu` union to `'3d'|'jump'|'run'|'review'|'more'`; `mousedown` → `pointerdown` (today App.tsx:102,105). Close open menus on window `resize` (their fixed position is from the button rect at open time).
- CSS: buttons `height:44px`, gap 8px, split arrow 44 wide; labels hidden by default, shown with `.ds-stage[data-w=l]`; `.ds-stage[data-w=s] .tb-hide-s{display:none}` and More shown only there. Delete the `@media (max-width:1600px)` rule (:83-85).
- Tooltips: titles in this file become `data-tip` + `aria-label` with keys from item b's `src/design/tooltipCopy.ts` (if item b has not shipped it yet, keep `title=` and leave it to item b).
- Update e2e that clicked the old loose buttons: `e2e/mockAgent.ts:279` (Study package), `:284` (Bots), `e2e/recommendations.spec.ts:7` → open "Review tools" then the menuitem.
Verify: at 1280, 1180, 820, 694, 380: every action reachable by tap, nothing clipped, no scrollbar in the header row; Esc returns focus to the trigger (`toolbar.spec.ts:27-36`).

### C7 Steps bar (new `src/components/StepsBar.tsx` + `.css`; App.tsx page head; after C3b)
Props are booleans + handlers computed in App; the bar is dumb. Proposed mapping (Q3 decides the open parts):
| Step | done | enabled / click | disabled reason (tooltip) |
|---|---|---|---|
| Upload | drawing open | Q3: go to upload screen? | |
| Analyse | `reviewedNodes.length > 0` and `!isBusy` | if `pipelineRun`: open its progress | "Run the HAZOP pipeline from the toolbar first." (never start a run from here) |
| Review nodes | nodes exist and none `pending` | nodes exist → open chat (drawer below 1100), Chat tab, `jumpToNode(first pending ?? first)` | "No nodes yet." |
| Worksheet | Q3 (no "complete" signal exists) | >=1 accepted node → `openWorksheet(first accepted)` | "Accept a node first." |
| Export | Q3 | Q3 | Q3 |
Current = Worksheet if `worksheetNode` is open, else the first step not done. `aria-current="step"`. Buttons 44px, `overflow-x:auto` row. `role="list"` per the mock.
Verify: states change as you open a drawing → open a saved run → accept a node → open a worksheet; disabled steps show why.

### C8 e2e (few)
`e2e/toolbar.spec.ts`: keep tests 1-4 (1280 assertions still valid; the `title` check at :43 changes when item b lands). Add ONE test: at 820x1180 and 1180x820, Run, Nodes, Review tools, 3D, Export PDF are visible and inside the viewport; at 820 the chat is closed (`complementary 'Sidebar'` count 0), the edge tab opens it, Esc closes it.
Verify: `npx playwright test` (main config) and `npm run e2e:ui` for `e2e/ui/sidebar.spec.ts`, `exportPdf.spec.ts`.

### C9 Cleanup (only after the user's hand test)
Remove `SHELL_V6`, the old layoutStyle branch, the `:not(.v6)` rules, `--sidebar-w`, `.ds-rail*`/`.ds-appbar` dead CSS only if unused. Write REPORT.md section c (toolbar decision, rail included/excluded, hashed selectors, audit numbers).

---

## 3. State across resize/rotation
| State | Where | Why it survives |
|---|---|---|
| Open drawing, zoom | `pdfData` App state; pdf.js scale | No width-dependent keys; PdfAnnotator `key=annotatorKey` only. Engine refits only on window `resize` when scale is auto/page-fit (`index.es.js:1141-1150`); `viewportZoom.ts:218-240` ResizeObserver re-applies an active zoom region |
| Selected node / node filter / merge menu | `worksheetNode`, `reviewNode`, `mergeMenu` (App.tsx:275-296) | App state. Close `mergeMenu` and toolbar menus on resize (position is stale) |
| Chat draft, open Questions row | `ChatPanel.tsx:357` hook above the early return; ReviewSidebar `openId` | ReviewSidebar/ChatPanel never unmount while a PDF is open |
| Chat open | `chatCollapsed` (>=1100), `drawerOpen` (<1100) | Independent; crossing 1100 switches which one applies. Rotating 1180→820 shows a closed drawer (Q7) |
| Open worksheet / dialogs | App state; only `rightOffset` (style) changes | |
| Nav overlay | Portal `navOpen` | CSS ignores it >=1100; close it on route change |

## 4. Risks
- **Flag (SHELL_V6): C3a, C3b, C5.** C3b is the riskiest: `App.tsx:1667-1671` says a percentage size once gave a bad initial page-fit scale. The fix is a definite height chain (`.viewer-shell` grid → `.ds-stage` → `.radix-themes{height:100%}` → `#InkLayer`). Verify first load at 4 sizes before moving on.
- Hashed engine classes (`_1ief7_`), `inklayer-react` is `^1.2.3` (caret): an upgrade can change them; the fallback is today's layout. Pinning the version is a package.json change (that file has uncommitted user edits) → Q10.
- Engine refit only on window resize: collapsing the docked chat at >=1100 does not refit (same as today).
- Backdrop ghost click with pointerdown (C1c), see Q6.
- Moving Study package/Bots/Recommendations into a menu breaks e2e helpers (`mockAgent.ts:279,284`, `recommendations.spec.ts:7`); fixed in C6.
- `__sparrowTouchAudit` cannot reach `rulesUsing100vh 0` (it counts inklayer's own `.radix-themes` 100vh rule) and the engine's own buttons are Radix size 2 (32px), so `targets.under44` will not be 0 unless they are restyled with `.ds-stage .rt-BaseButton` (Q9).
- `interactive-widget` is ignored by iPad Safari (it works in Chrome); real-device check.

## 5. Parallel work and safe order
Who touches what:
| Area | item a (lockup) | item b (tooltips) | item f (run dialog) | item c steps |
|---|---|---|---|---|
| Portal.tsx header/frame (~:313-343, :200, :320) | YES (already edited) | `title=` at :320 breadcrumb; mounts `?` toggle | | C1c(:200), C3a, C4 |
| Portal.css | maybe (brand rules :112-114) | | | C1a (vh), C3a |
| index.html | YES (title, favicon) | | | C1b |
| App.tsx Toolbar :55-215 | | 9 of its 11 `title=` | | C2, C6 |
| App.tsx render :1649-1790, state :223 | | | :19, :1642, :1737-1739 | C3b, C5, C7 |
| ChatPanel.tsx :386-407 | | `title=` at :388, :405 | | C5 |
| ReviewSidebar.tsx | | `title=` :160 | | C5 (badge) |
| Bots/Recs/StudyPackage/Operator .tsx | | `title=` | | C1c (one line each) |
Rules: item b skips the Toolbar block, the Portal breadcrumb and ChatPanel :386-407 (c converts those in C6/C4/C5 with b's copy file), OR b finishes those files before c starts on them. Everyone: Edit tool only, re-read before each edit.
Order:
1. Now, in parallel with a, b, f: **C1a**; **C1c** on files b is not editing at that moment.
2. After item a is done with Portal.tsx/Portal.css/index.html: **C1b**, **C3a**, then **C4**.
3. After item f has finished its App.tsx edits and b has left App.tsx: **C2** → **C3b**.
4. Then **C5** and **C6** in parallel (separate files; C5 owns App.tsx).
5. **C7** (App.tsx again, after C5), **C8**, user hand test, **C9**.

## 6. Questions only the user can answer
1. At 1100+ px, keep a "Collapse chat" button on the docked chat? (Spec table says "collapsible", the mock hides the close button.) Default: keep it.
2. Rail: leave out Drawings, Worksheets and "Help and tour" (no route, no tour), or add Drawings (opens the upload screen) and Help (opens About)?
3. Steps bar: what makes a worksheet "complete" (for Worksheet done / Export enabled)? Should Upload close the drawing and go to the upload screen? Does Export mean Export PDF (toolbar) or the worksheet Excel?
4. Below 1100, which events open the chat drawer by themselves: jump to node only (proposed), or also run start, opening a saved drawing, harness run (all 4 open the chat today)?
5. 16px text fields on every device, or only on touch screens (desktop worksheet cells stay 13px)?
6. Backdrops: OK to close on a click that started on the backdrop instead of a bare pointerdown (avoids taps going through to the toolbar on iPad)?
7. Rotating landscape→portrait: the docked chat becomes a closed drawer (draft kept). OK, or keep it open?
8. Breadcrumb "Workspace" goes to Team (`/team`)?
9. The engine's own buttons (sidebar toggle, search, drawing tools) are 32px. Enlarge them to 44 with CSS, or list them as explained exceptions?
10. Pin `inklayer-react` to exactly 1.2.3 so the header restyle selectors cannot change on an upgrade?
11. (Orchestrator) OK to use media queries for the shell and a ResizeObserver class for the toolbar instead of `container-type` (see 0.2)?
