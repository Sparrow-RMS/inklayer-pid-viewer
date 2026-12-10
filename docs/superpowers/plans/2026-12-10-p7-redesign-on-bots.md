# P7: our redesign on bots' UI

Planned 2026-12-10 (planner-opus), for branch `feat/bots-harness` at 65ce80c. Parent plans: `2026-12-10-migrate-onto-bots.md`, `2026-12-10-p6-ui-on-bots.md`. Source specs (in the old worktree/branch): `docs/superpowers/specs/2026-12-08-viewer-redesign-design.md`, `2026-12-08-worksheet-redesign-design.md`, `docs/superpowers/plans/2026-12-08-ui-redesign.md`. Design system: `src/design/README.md` and the `pid-dashboard-taste` skill.

**Status:** Implementation is underway. The recommendations below are the implementation defaults for this pass.

## Implementation progress

The first batch covers S3, the S4 dock color pass, and the NodeMergeMenu portion of S2. The sidebar implementation agent handed off TypeScript and lint results to the coordinator. The default Playwright suite passed 45 tests before and after the batch. The four focused dock checks and all 35 UI tests passed. The execution pass uses the recommended answers recorded below.

## Agent execution and handoffs

The coordinator owns the integration branch, the acceptance decisions, and the final test report. The step sections below define the implementation scope. Use the routing below for Codex. Start with a baseline on `feat/bots-harness` at `65ce80c` or its current descendant, and record the exact commit and suite totals. Reuse the existing redesign backup and test fixtures.

| Order | Owner | Scope and handoff |
|---|---|---|
| Baseline | Coordinator | Record build, lint and Playwright results before feature edits. Carry forward the 11 open product questions below. Start work on steps whose scope is settled. |
| S1?S4 | Coordinator or one implementation agent | Use `coder_luna` for isolated CSS changes when delegation helps. Use `coder_sol` for S1's dependency cleanup or S3's sidebar changes when delegated. S2 and S3 can run in parallel with disjoint file ownership. S8 owns `RecentDrawings`. S4 owns dock color tokens and finishes with idle and busy dock checks at 1280 px. The coordinator inspects the CSS diff for changes to dock geometry. |
| S5?S7 | Worksheet implementation agent | If delegated, use one `coder_sol` across the frame, grid, and spec work. Complete them in order. This agent owns `HazopWorksheet`, worksheet support files, and the worksheet close path in `App.tsx`. Hand back the paths that preserve comment anchors, row permissions, and Excel export, plus the checks for nested Escape handling. |
| S8 | Upload and Recent implementation agent | A second `coder_sol` can work alongside the worksheet agent because this step owns `UploadScreen`, `RecentDrawings`, and `e2e/ui/start.spec.ts`. The coordinator runs its browser checks after integrating both sets of changes. |
| Nodes toggle, if approved | Coordinator or `coder_sol` | Land the drawing-tools toggle after S5 has released `App.tsx`. Use the S4 proposal below. Verify hide/show restores the current PDF viewport and hand-drawn annotations and the dock fits at 1280 px. |
| S9 and independent review | Coordinator and `reviewer_astra` | Inspect the integrated diff, remove dead CSS, and update the design README. Send the independent reviewer this plan, the acceptance criteria, and the integrated diff from the recorded baseline. Give priority to role boundaries, comment anchors, and deferred deletion. Close review findings and verify the fixes before the run check. |

Give each implementation agent its owned files, settled product decisions, the tests to run, and the behaviors those tests protect. Each handoff records changed files, test commands and results, and any unresolved failure. Keep one integration owner for `App.tsx`, `dist`, and Playwright at a time. Agents sharing a worktree run TypeScript and lint. The coordinator runs browser suites serially against the integrated diff. Keep each step independently revertible.

The implementation gates cover the Workflow and Harness entry points, the PDF match and Recent behavior, the Chat / Questions / Changes role rules, worksheet comments and recommendations, and the existing Excel export. The worksheet display may have eight columns while the spreadsheet keeps the existing Bots column contract.

## Facts that drive the plan
- **The dock is tight.** The viewer at 1280 is 1280 - 248 (Portal nav) - 360 (sidebar) = 672 px. The toolbar gets 672 - 120 = 552 px and the idle margin is 4.47 px. Any size, padding or font change in the dock breaks `toolbar.spec`. Only colour changes are safe.
- **The locked dock is newer than the viewer spec** (lock 2026-12-09, spec 12-08). The lock already removed what our AppBar carried: file name, Max nodes, developer tools, Save, New file.
- **The design-system CSS is already complete in the branch.** `src/design/components.css` has every class (`ds-appbar`, `ds-dock`, `ds-strip`, `ds-table`, `ds-ws-*`, `ds-start`, `ds-rail`, `ds-toast`). The arrow work (`chevrons.ts`, halo, N-chips) is already in.

## 1. Inventory

**Bots' UI not yet on the design system**

| Area | Files | Problems |
|---|---|---|
| Global type | `src/index.css`, `src/main.tsx` | `:root` uses Inter, `#0b1c30` on `#f8f9ff`; `@fontsource/inter` (4 weights) and `material-symbols` imported. |
| Portal (login, signup, Team, header, left nav) | `Portal.tsx`, `Portal.css` | 105 hex values; own palette (indigo `#5b5cf6`, violet, teal, amber); glow, gradients, `backdrop-filter`; Material Symbols; font sizes 8-32 px. No spec covers it. |
| Upload and Recent | `UploadScreen.tsx/.css`, `RecentDrawings.tsx/.css` | Material icons, a marketing steps list, sizes 9.5-28 px, light only, 32 + 9 hex. |
| Dock | `ViewerToolbar.css` | Drawing-office values but hard-coded as `--vt-*` and hex. Light only. 36 px buttons (locked). |
| Sidebar | `ChatPanel.css` | 60 uses of `--chat-*`; blue `#2563eb` (a second accent); sizes 11, 12.5, 16, 18. Node cards show status by colour only. |
| Worksheet | `HazopWorksheet.tsx/.css` | 37 hex; own `--ws-*` and `--risk-*`; blue accent; modal with dim backdrop; 10 columns; banners for package and legacy rows; orange `.ws-flag`; `window.confirm` on delete and on Mark reviewed. |
| Other panels (no spec) | `NodeMergeMenu.css` (10 hex), `NodeChip.css`, `StudyPackage.css` (28), `RecommendationsModal.css` (32, already Plex), `BotsPanel.css` (26), `Plant3DView`, `PlantNodes3D` (20, 19), `PipelineRunDialog.css` (48, Material font), `ConstructionSite.css` (76, Inter inside SVG text) | Hard-coded colours and fonts. |
| Comments (LOCKED, leave alone) | `WorksheetComments.css` | 27 hex, system-ui. |

Already on the design system: ReviewSidebar tabs and panels, QuestionsTab, QuestionRow, ChangesTab, ChangeCard, ManualChangeForm, SelectionPrompt, Pill, CardPill, Icon, ActionToast, `worksheet/{ProposalCard,Messages,Cells(OriginPill, Notes)}`.

**Our redesign not yet in this branch:** `AppBar.tsx`, `Popover.tsx`; `Dock.tsx` (bottom-left drawing tools with a Nodes show/hide toggle, `nodesVisible`); `StartScreen.tsx` (`SignUpPage.tsx` and `Root.tsx` are dropped for good); ReviewSidebar's own `ds-rail` container and phone-width `ds-rail--stacked`; `WorksheetView.tsx` and `worksheet/WorksheetTable.tsx` plus `Cells` (EditableText, Rating, RiskPill, RowMenu) and `model.layout/without` (header with Back to drawing, node chip and context popover; action bar with a ... menu holding Mark node reviewed and Export CSV; the Needs attention strip; an 8-column grid with parameter group rows and a sticky Deviation column; "Medium · 12" risk pill and per-row ... menus; delete with an Undo `ds-toast` (8 s wait, a pending delete is sent once on `pagehide`); the "Generate missing rows" label; `flashNode` on going back); the `ds-menu` NodeMergeMenu with "Rename (soon)"; specs `e2e/ui/appbar`, `start`, `before`, `ui/worksheet`.

## 2. Adopt, adapt or skip

| Our element | Decision | Reason / what it touches |
|---|---|---|
| Tokens and IBM Plex | **Adopt** | Set the workspace and upload surfaces to `font: 14px/1.4 var(--ds-font)` with ink on paper. Inter stays available for the Portal. |
| AppBar | **Skip** | The locked dock is the app bar (Run with Run options, Study package with count, Recommendations, Bots, 3D, Export PDF). A third bar costs drawing height. Everything the AppBar had was removed by the lock or superseded (Export Excel replaces "Export worksheet"). Q2. |
| Run settings popover (mode radios, Max nodes) | **Skip** | P6 put Workflow and "Harness run (paid)" in the Run options menu; the lock removed Max nodes. |
| Popover.tsx | **Adopt** (copy from backup) | Needed for worksheet ... menus. Not used in the Toolbar (its menu is `position: fixed` so the header row cannot clip it). |
| Dock.tsx (bottom-left drawing tools) | **Adapt, if Q8 is yes** | Rename `DrawingTools.tsx` ("the dock" means bots' Toolbar). Nodes toggle only. "Ask about selection" stays in the Questions tab. Sits absolutely inside a `.ds-stage` wrapper around PdfAnnotator, never touching `toolbar.spec`. |
| StartScreen | **Adapt into UploadScreen** | Keep the drop zone and "Choose PDF" from `ds-start`/`ds-drop`. Keep everything bots has: role gating (non-admin gets a disabled button with `DENIED`), `input[type=file]`, dragging state, RecentDrawings with the Harness chip, `openingSaved`/`openSavedError`, the Bots link. Drop the "Sign up" link (invite-only). Steps list: Q7. |
| ReviewSidebar container vs ChatPanel | **Adapt** | ChatPanel stays the container: `aside.chat-panel[aria-label=Sidebar]`, `data-node-number`, `.node-list`, `.node-card`, `.chat-bubble-folded` (comments.spec), placeholder `Message the assistant…`, "Send message", "Collapse chat" / "Open chat". Restyle is CSS only, on tokens. Add `ds-sidebar` to the aside. Node card swatch becomes `ds-node-chip` N{n}; status becomes a pill (icon + word). Our ChatTab turn DOM is not adopted. |
| Phone-width stacked sidebar | **Skip for now (Q9)** | Bots' viewer layout is `100vw - 248 - 360`; it does not work at phone width anywhere. |
| WorksheetView vs HazopWorksheet | **Adapt: restyle HazopWorksheet, do not swap** | HazopWorksheet hosts the locked comment layer: `CommentsLayer` wraps the table, its scroller is `div.hazop-table-wrap`, needs `data-anchor` cells, `.ws-text` and `<Pins>`. Also Recommendations focus (`.hazop-table [data-anchor]`), owner/status on recommendations, RecommendationAdder (`.ws-adder mark`), Export Excel, `onSendToAgent`. Move our view pieces in; keep bots' data and comment DOM. |
| Worksheet placement | **Adapt (Q4)** | Overlay sized to the drawing area: `top: var(--viewer-top-offset,0)`, `left: var(--viewer-sidebar-width,0)`, `right: rightOffset`, no dim, no click-outside close. Esc still closes. Keep `role="dialog"` and the name `HAZOP worksheet for …`; drop `aria-modal`. "Back to drawing" replaces the X "Close worksheet". Drawing stays mounted underneath. |
| "Generate missing rows" | **Skip (Q5)** | Keep "Generate worksheet" (viewer, admin, member and worksheet specs use it). |
| Export CSV in ... | **Skip** | Bots' decision stands: one "Export Excel" button in the action bar. |
| Mark node reviewed under ... | **Adopt** | Keep its `confirm`: it cannot be undone. |
| Needs attention strip | **Adopt** | "1 legacy row needs an owner" matches the existing spec. Keep the summary text "· n need review". |
| 8-col grid, group row, sticky column, guide-word pill, risk pill | **Adopt** | Keep `data-anchor` on the same cells and `<EditableText>` with `.ws-text`. Keep class `hazop-table`. Sticky CSS on `.hazop-table-wrap` in `HazopWorksheet.css`. Preserve the comment anchors and scroller. The integration adjusts Escape priority and suspends the portal overlays while a higher dialog is open. |
| Row ... menus and delete with Undo | **Adopt if Q6 is yes** | Replaces `window.confirm` on cascading deletes. Keep the "+ recommendation" label (recommendations.spec). |
| flashNode on Back | **Adopt with the W1 placement** | In `App.tsx`, `onClose` boxes the node using the `drawingFocus` helpers. |
| NodeMergeMenu ds-menu | **Adapt, CSS only** | Keep its DOM and labels (`ui/nodes.spec` uses `.node-merge-menu` and button names) and admin gating. Skip "Rename (soon)" (no endpoint). |
| Specs `appbar`, `before` | **Skip** | `toolbar.spec` already covers Esc and focus return. |
| Specs `start`, `ui/worksheet` | **Re-add, rewritten** | See steps S7 and S8. |

## 3. Steps
Each step is its own commit (revert alone with `git revert <sha>`).

**Gate for every step:**
1. From PowerShell, check listeners with `Get-NetTCPConnection -State Listen -LocalPort 5199,5173 -ErrorAction SilentlyContinue`. Resolve a port collision before running the affected suite. The default config can reuse a preview on 5199, so verify the suite serves the current build.
2. `npm run build && npm run lint && npx playwright test` (default config, baseline 45 passed).
3. Where the step says so, also `npx playwright test -c e2e/worksheet.config.ts` (14) and/or `npm run e2e:ui` (35). These configs only run `vite preview` and do not build, so always build first.
4. Record the result against the current commit. Keep temporary QA captures outside the worktree while reviewing the run, and clear the generated screenshot folder from the working tree.

Implementation agents sharing a worktree run `npx tsc -b && npm run lint` before handing back. The coordinator owns the Playwright gate.

**S1. Type and global tokens.** `src/index.css` (scope IBM Plex and ink/paper to `.application-workspace, .upload-screen`), `ConstructionSite.css` (replace explicit Inter with the shared font). Keep the global form defaults and the Portal's Inter and Material Symbols imports. Apply the light default through `data-theme="light"` and exercise dark explicitly in UI fixtures. Gate: default config; `toolbar.spec` must stay green.

**S2 and S3 run in parallel (disjoint files).**

**S2. Small components, tokens only (scope depends on Q10).** `NodeMergeMenu.css` (hex to `--ds-*`, swatch like `ds-node-chip`), `NodeChip.css` (`var(--ds-mono)`), `RecommendationsModal.css`, `StudyPackage.css`. If Q10 declines the sweep, this step covers only `NodeMergeMenu.css`. No DOM or label changes, no size changes on targets. Gate: default config, then e2e:ui (nodes.spec).

**S3. Sidebar and NodeCards.** `ChatPanel.css`: map every `--chat-*` to `--ds-*`; user bubble `--ds-selected-f` with ink text, assistant bubble `--ds-panel` with a hairline border; input row like `ds-field`; send button like `ds-btn--primary` (flat when disabled); font sizes only 12/13/14/17; `.chat-panel-readonly` like `ds-callout`. `ChatPanel.tsx`: `className="chat-panel ds-sidebar"`; NodeCard swatch becomes `<span className="ds-node-chip" style={{'--c': color}}>N{n}</span>`; add a status `ds-pill` for accepted/rejected (icon + word). Must stay: `.node-list`, `.node-card`, `[data-node-number]`, `.chat-bubble-folded`, placeholder `Message the assistant…`, `aria-label="Send message"`, "Collapse chat" / "Open chat", the Accept/Reject button names, role gating. New pill text must not clash with `getByText('Accepted', {exact:true})` in `reviewRoles.spec` (scope the spec if it does; never loosen it). Update the README line "Only the node cards … --chat-*". Gate: default config (comments, commentPrompt, toolbar, reviewRoles), then e2e:ui (sidebar, arrows, nodes).

**S4. Dock.** See section 4. Gate: default config, then e2e:ui.

**Coordinator checkpoint after S1?S4.** Inspect the diff against the recorded baseline. Check that the dock changes affect colors only, and verify the selected theme and contrast pairs.

**S5. Worksheet W1, the frame.** `HazopWorksheet.tsx/.css`, `src/components/Popover.tsx` (from the backup branch; in `onKey` add `e.preventDefault()`), `App.tsx` (worksheet `onClose` also flashes the node). The worksheet's Esc handler must skip `e.defaultPrevented` so Esc in a popover does not close the worksheet. Placement as in section 2 (Q4). Header `ds-ws-head`: "Back to drawing", `ds-node-chip`, `ds-title`, "Page n"; context becomes a closed `ds-disclosure`. Action bar `ds-ws-bar`: Add deviation (primary), Generate worksheet, Export Excel, the summary (keep "· n need review"), and a ... Popover "More worksheet actions" with the menuitem "Mark node reviewed (n)". Strip `ds-strip` "Needs attention" with 4 chips: needs-review filter, "n proposals waiting" (opens the proposals panel), "n legacy row(s) need an owner" (opens the legacy panel), "Study package: n missing" (`onOpenPackage`); this removes `hazop-package-warning` and the legacy/proposals banners. Panels stay outside `.hazop-table-wrap`, no `data-anchor`; keep the heading "Proposed by Generate (n)". Check StudyPackage (z 20) opens above the worksheet (z 20); raise it if not. Specs: `admin`, `member`, `viewer` 'Close worksheet' to 'Back to drawing'; `worksheet.spec` `markReviewed` helper opens "More worksheet actions" then the menuitem; `comments.spec:161` still expects dialog count 0 after Back. Gate: default config, worksheet config (14), e2e:ui.

**S6. Worksheet W2, the grid (after S5).** `HazopWorksheet.tsx/.css`, `worksheet/Cells.tsx` (add `RiskPill` and `RowMenu` from the backup), `worksheet/model.ts` (add `layout`/`without` if used). Columns: Deviation | Cause | Consequence | Safeguards | S | L | Risk | Recommendations. When the parameter changes insert `<tr class="ds-group-row"><td class="ds-sticky">{parameter}</td><td colSpan=7/></tr>` using `Fragment`. Parameter input (aria "Parameter", datalist) and Guide word select (aria "Guide word", `ds-gw` pill) move into the deviation cell's meta line. Keep cell classes `ws-dev`, `ws-cause`, `ws-cons`, `ws-item` and their `data-anchor`s, and bots' `EditableText` (`.ws-text`). `.ws-flag` becomes `ds-pill ds-pill--pending` with an icon and "Needs review"; remove the orange row bar. Risk shows as `ds-pill`, "Medium · 12". Sticky header and column: CSS on `.hazop-table-wrap` and `.ws-grid`; rewrite the `th:nth-child` widths. If Q6 is yes: deviation ... = Add cause, Delete deviation; cause ... = Add consequence, Delete cause; a consequence's delete in its ...; delete with an Undo `ds-toast` (port `remove`, `undoDelete`, `sendDelete` and the pagehide flush from the backup's `WorksheetView.tsx` lines 48-230); after the real delete do what bots' `remove` does now (reload, including `comments.reload()` if present); hide all ... when `readOnly`; **RowMenu must render to `document.body` with `position: fixed`** (Popover is absolute and the scroller would clip it at the bottom rows); update `viewer.spec` ('+ cause', `/^Delete /`) to open ... first. Gate: worksheet config, default config (comments, recommendations, viewer), e2e:ui.

**S7. Worksheet W3/W4, specs.** Port `e2e/ui/worksheet.spec.ts` from the backup onto `openJob` and `sheet = getByRole('dialog', {name: /HAZOP worksheet for/})`. Keep: header, action bar, strip, proposals Accept/Undo/Reject, legacy chip, grid with group rows and pills, sticky column, notes Dismiss, delete with Undo, expired delete, pagehide delete, empty worksheet, "Back to drawing boxes the node". Drop: phone width (Q9). Replace "Generate missing rows" with "Generate worksheet". The 423 "busy Generate" test becomes the P6 "second request waits" behaviour or is dropped. Add one test: clicking a cause's `.ws-text` opens a comment draft, while ... and Dismiss do not. Gate: worksheet config, e2e:ui (35 + about 14).

**S8. Upload and Recent (can run in parallel with S5-S7).** Files `UploadScreen.tsx/.css`, `RecentDrawings.tsx/.css`, new `e2e/ui/start.spec.ts`. Upload uses the `ds-start-body` / `ds-drop` look with the ds `Icon` (`doc`); "Choose PDF" is `ds-btn--primary`, disabled with the `DENIED` title for non-admins; RecentDrawings becomes `ds-group` rows with `ds-pill` chips; the Bots link is `ds-link`. `start.spec`: admin sees the drop zone, Choose PDF and Recent; a member sees Choose PDF disabled with the reason and a drop does nothing; picking a PDF opens the viewer; a Recent harness row shows the "Harness run" chip. Must keep: `input[type=file]`, button name 'Choose PDF', `getByText('plant.pdf')`, openFromRecent / reviewRoles. Gate: default config, e2e:ui.

**S9. Close-out.** Delete dead CSS (unused `hazop-*` and `--ws-*` rules, `--chat-*` once S3 is in); update the design README component table (the worksheet is HazopWorksheet, not WorksheetView; the drawing tools); record P7 status in the parent migration plan. Then run the independent review described above with both specs and the integrated diff.

## 4. Dock proposal (keeps `toolbar.spec` green)
- Keep bots' `Toolbar` in `App.tsx` exactly: DOM, labels, the 36 px buttons, 12 px padding, 8 px gap, 13 px/500 Plex, `.viewer-toolbar-label`/`-count` hidden at 1600 and under, the busy "Running… view progress" button (its long label now hides at 1600 and under).
- **The only change** is in `ViewerToolbar.css`: replace `--vt-*` and hex with `--ds-*` tokens that have the same light values: `#d9d4c9` to hairline, `#1f1d1a` to ink, `#1f4e79` to accent, `#17405f` to accent-hover, `#fff` to surface (button background) or `--ds-on-accent` (text on the primary button), `#8c877d` to disabled, `#faf8f4` to paper, `#5e5950` to muted, pill to neutral-t/f, `.warn` to pending-t/f; `#b9b3a6` and `#f3f0ea` (hover) have no token: use `color-mix(in srgb, var(--ds-ink) 20%, var(--ds-hairline))` and `var(--ds-neutral-f)`.
- The light palette is preserved. Q3 determines whether the app follows the OS or uses the light theme during P7.
- **No `ds-btn` class on dock buttons**: its 40 px minimum height and padding would use up the 4.47 px margin.
- **Run options menu unchanged**: Workflow and "Harness run (paid)" menuitems; harness admin only, disabled with the `DENIED` title for members; Esc gives focus back; stays `position: fixed`; only the colours of `.viewer-toolbar-menu-list` change. The AppBar's mode radios and Max nodes are not added. ActionToast still repeats the last-used mode.
- **The Nodes layer toggle (Q8) never goes into the Toolbar.** If wanted: wrap the PdfAnnotator `div` in `.ds-stage` (position relative); render `<DrawingTools nodesVisible onToggleNodes/>`: one `ds-btn` "Nodes" with `aria-pressed`, `role="toolbar"`, `aria-label="Drawing tools"`; filter node annotations in `syncCanvas` (one remount per toggle through the existing `syncCanvas` path); add to `e2e/ui/nodes.spec` that toggling hides the node boxes and the same PDF page renders again (the chip on the drawing is checked by `arrows.spec`).
- Every step touching `App.tsx` or the Toolbar re-runs `toolbar.spec`, idle and busy. If anything new is needed in the dock and does not fit at 1280, escalate; do not shrink the layout.

## 5. Risks and rollback
- **Dock margin 4.47 px.** Only colour changes in `ViewerToolbar.css`; the coordinator checks the diff property by property.
- **Comment layer (locked).** Deferred deletes hide rows whose threads are still open. Sticky cells and group rows must not break `onClickCapture` (pins inside `[data-anchor]`). Row menus must be buttons outside `.ws-text`. `WorksheetComments.tsx` yields Escape to a focused row menu and suspends comment overlays under a higher dialog. Its anchor, pin and thread behavior and stylesheet are preserved.
- **Esc.** Two listeners close on Esc (the worksheet and StudyPackage on top of it); a popover's Esc must not close the worksheet.
- **Overlays at the same z-index.** Package, Bots, 3D and the worksheet are z 20; Recommendations is 30. The worksheet is no longer dimmed, so the Portal nav is clickable while it is open (switching to Team hides the workspace; state survives).
- **Mixed look.** Dark mode: Portal, Upload, comments and PipelineRunDialog are light only. Until Q1/Q10 are answered the Portal keeps indigo.
- **Live specs** (`review.spec`, `scenarios.spec`) use stale 'Run analysis' / 'Run settings' labels; not run without asking.
- **Rollback:** one commit per step; `backup/ui-redesign-2026-12-10` is untouched.
- Not checked by the planner: BotsPanel, Plant3DView, PipelineRunDialog, StudyPackage beyond CSS counts; contrast of the new pill and bubble pairs; the busy-state dock margin (S4 must re-run `toolbar.spec` idle and busy).

## Post-P7 run verification

1. Use the real browser UI with the existing Playwright mock agent and fixture responses. As admin, open a PDF and exercise Workflow and Harness through the dock, then confirm the resulting drawing can be reopened from Recent with its Harness chip and review changes. Use `toolbar.spec.ts`, `reviewRoles.spec.ts`, `openFromRecent.spec.ts`, and `e2e/ui/{matchtoast,workflowAction}.spec.ts` as the coverage map. Verify the role boundaries with the member and viewer fixtures. The `runFlow.spec.ts` smoke checks both completion paths, a saved Harness review decision, and reopening from Recent with no PDF match request.
2. Treat a real DG-004 run as a separate decision. Record the chosen mode and, if it can incur model charges, the spend ceiling before starting. Use copies for `PIPELINE_JOBS_DIR` and `HAZOP_DB`. Check the live specs against current dock labels before using them. Capture the terminal status, resulting job ID, reopen result, and model spend when available. If the progress stream drops, check the existing run status before retrying.

## Product decisions used for implementation
1. Portal (login, signup, Team, header, left nav): restyle to drawing-office, or leave bots' look? [rec: leave it; no spec]
2. AppBar: confirm we drop it (the locked dock is the app bar). [rec: yes]
3. Dark mode: follow the OS now, or force `data-theme="light"` until everything is on tokens? [rec: force light]
4. Worksheet placement: undimmed overlay on the drawing area with "Back to drawing"? [rec: yes]
5. Generate label: keep "Generate worksheet"? [rec: keep]
6. Row actions: per-row ... menus and an 8 s Undo toast instead of the delete confirm? [rec: yes]
7. Upload screen: simple drop zone, dropping bots' steps list and sheet art, keeping Recent, the Bots link and role gating? [rec: yes]
8. Bottom-left Nodes show/hide toggle as a separate drawing-tools box? [rec: yes, small]
9. Phone width: skip in P7? [rec: skip]
10. Panels with no spec (Bots, 3D, Nodes in 3D, run dialog, Study package, Recommendations, Recent): token-only sweep or leave? [rec: sweep the small ones in S2; leave Bots, 3D, run dialog]
11. Screenshots from e2e:ui in `docs/ui-screenshots`: keep per step or delete after each run? [rec: delete]
