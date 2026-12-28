# Sparrow RMS v6 revamp: report (finish-up, 2026-12-16)

Branch `feat/sparrow-v6`. Not pushed. No pipeline or Harness run was started. `node_modules` untouched. Emulation only (WebKit + touch with a mocked agent); no real iPad yet.

## Before / after (revamp-notes/before vs after; WebKit, mocked agent)

| Metric | 1180x820 before | after | 820x1180 before | after |
|---|---|---|---|---|
| `targets.under44` (of interactive) | 63 of 71 | 50 of 71 | 60 of 66 | 22 of 37 |
| `overflow.cutOffByOverflowHidden` | 4 | 1 | 9 | 0 |
| `inputs.fontUnder16px` | 5 | 0 | 5 | 0 |
| `viewportUnits.rulesUsing100vh` | 0 | 0 | 0 | 0 |
| controls without accessible name | 5 | 0 | 5 | 0 |
| drawing width | not measured | 612 (rail 228 + chat 340) | about 180 | 748 (icon rail, chat closed) |
| `lowContrastText` | not reported by the capture tool | not reported | | |
| native tooltip `title=` in src/*.tsx | about 61 | 0 tooltips (10 left: `PdfAnnotator title`, `ActionToast title`, Dialog `title` props, iframe title, InfoPopover `title` prop) | | |

Notes: the "after" tap counts include the invisible 44px `::after` areas on engine buttons, which the audit does not measure (it measures the box), so `under44` overstates what a finger sees. What is left under 44: 14 checkbox/radio inputs at 16px (1180) and six engine `button.rt-reset` at 24-32px (820). `rulesUsing100vh` cannot reach a "fixed" state: it was 0 here, but inklayer-react ships its own `.radix-themes{min-height:100vh}`. `__sparrowAudit` does not exist in the supplied audit script; the capture tool uses a fallback accessible-name check.
`rg -i inklayer dist`: 9 hits in the last build, all internal (CSS class names, `id="InkLayer"`, storage keys, `inklayer:*` events, a PDF key, two console strings from inklayer-react).

## Per item

**a, branding** (9a7f9f4, 61076ce): SparrowLockup, About dialog (V4.2 only there, link `https://infinity.sparrowrms.in/`), title, favicon and touch icon, PDF creator/producer, xlsx properties and footer, billing CSV name. Not done: Poppins in the PDF; real PDF export properties not inspected.

**b, tooltips** (9a7f9f4, 471fdb8): `src/design/Tooltip.tsx`, `tooltipCopy.ts` (all copy "proposed"), 61 `title=` -> `data-tip`, Help mode toggle and pill, info popovers on Nodes and Study package. Engine buttons: named by `src/lib/engineA11y.ts` behind `ENGINE_A11Y_PATCH` (matches by order, acts only when exactly five are unnamed). Not done: risk-matrix info text (moved to the worksheet task, see out-of-scope.md); tooltips on disabled controls may not fire on iPad Safari (tooltip-gaps.md).

**c, shell** (9a7f9f4, 471fdb8, uncommitted fixes): fluid grid layout behind `SHELL_V6`, rail (228 / 72 / overlay), 60px top bar with breadcrumb, Help-mode toggle and account, chat drawer with "Chat" edge tab and badge below 1100, grouped toolbar (Run split, Nodes, Review, 3D, Export PDF, More below 520), Poppins, 16px fields, dvh, safe-area, 44px buttons, backdrops via `backdropClose`. Rail items: P&ID Viewer, Drawings (opens the upload screen; kept by the user), Team, Help and tour (menu with About). Left out: Worksheets (no route). Steps bar and page head: built then removed at the user's request. Deviations: container queries not used on the shell (a container would re-anchor every `position:fixed` child); labels show from a 730px toolbar (not 720px main column) because the engine's Search/Comments buttons take about 104px of the same row.

**d, 3D** (9b0fce5): see 3d-diagnosis.md. Stuck drag not reproduced in "Nodes in 3D"; probable cause is CSS2D labels in the model-written "3D view" iframe (`FRAME_FIX`). Needs a hand test.

**f, processing card** (2abda0a, 471fdb8, uncommitted fixes): `runModel.ts` + fixture; new card as `RunShell` (with `mode`) + `WorkflowBody`; counters only when defined; entities "so far" until the result; Warnings tab and tile share one number; no Cancel for started runs; Close minimises; no time-left; no pipe animation or node outlines (no data). Backend asks (run-events.md): server timestamps on every event, tile and node boxes before the result, pipe-tracing progress, cancel for started runs, declare `summaries` in `PipelineEvent`.

## Review (Opus, medium effort) and what was fixed
Found and fixed: missing shell/body-slot split; focus stolen on every stream event; scrims tapping through on iPad; Help item not "Help and tour"; Esc closing the drawer and a dialog together; tooltip suppress-click and keyboard auto-hide. Not changed: `setDrawerOpen(true)` after a Harness job paints (one line, matches the "opens when an action completes" decision).

## e2e (full suite was NOT re-run after the last fixes, by the user's decision)
One full run before the spec edits: 120 of 134 passed, 14 new failures caused by our changes. Specs updated since for the Review menu, `data-tip`, breadcrumb and the new card (not re-run). Still open and undiagnosed: `plant3d.spec.ts:47` (Nodes in 3D menu click hung in `beforeEach`) and `harnessThinking.spec.ts:588` (chat list reported 0 scroll distance; could be a real docked-chat layout regression: check chat scrolling by hand). `review.spec.ts` and `worksheet.spec.ts` (outside the default config) still use `title`.

## Hand-test checklist for the user (nothing below was checked on a real device)
- [ ] iPad portrait and landscape: every toolbar action reachable by tap; rail and chat drawer open and close (outside tap and Esc) without the tap falling through; nothing cut off; rotating keeps the open drawing and zoom. (Emulated only: layout at 1180, 820, 1920, 600, 400 looked right.)
- [ ] Chat drawer below 1100 px: closed by default; opens when an action completes; edge tab badge shows. Chat list scrolls in the docked chat (see harnessThinking.spec.ts:588).
- [ ] 3D view: drag from a machine rotates; across machines never sticks; release over a label ends the drag; one-finger rotate and two-finger pinch; four view buttons; the iframe 3D view too. Revert `FRAME_FIX` in Plant3DView.tsx if label clicks break.
- [ ] Tooltips: hover shows; press-and-hold on touch shows and does not run the action; Help mode shows cards without running actions; Tab shows; Esc hides; disabled controls on iPad.
- [ ] Branding: no "Inklayer" on screen; tab title and favicon Sparrow; Help and tour > About shows V4.2 and the link; exported PDF and Excel properties say Sparrow.
- [ ] Exports: viewer Export PDF and worksheet Export Excel both work; annotations are in the PDF.
- [ ] Processing card (a real Workflow run, run by the user): stages, counters, map, log tabs, Copy log (check no secrets in copied error text); Close minimises and the run continues; no Cancel; Warnings tab and tile agree; 3D build panel (light log) still looks right.
- [ ] Worksheet still opens from a node card and its top edge is right (the `--pagehead-h` leftover was reverted).
- [ ] Toolbar at 1920/1600 shows the full "Export PDF"; at 1280/820 icons only; engine buttons named.

---

# Viewer 1 and 2 update (2026-12-16, branch `feat/viewer-chat`, pushed)

Status words: **pre-complete** = built and checked by agents, not yet hand-tested by the user. **complete** = the user hand-tested and verified.

| Piece | Status |
|---|---|
| Foundation: tokens, Poppins/Inter/JetBrains Mono, one icon set, focus ring, shared Button/Chip/Card/Tabs/Accordion/Composer (`src/design`) | pre-complete |
| Chat dock: Chat/Questions/Changes, Reasoning card, node cards, validation report, composer (`/dev-chat.html`) | look approved by the user on the dev page; iPad behaviour pre-complete |
| Drawing: zoom engine (measured scale), node dock, region tag, legend, Fit sheet | **complete** (user tested zoom and Fit sheet) |
| `hbtns` action row and `tbar` drawing toolbar, one zoom group | pre-complete |
| Mouse drag-to-pan (Select tool) and touch pan | pre-complete |

Checks run: `tsc -b`, `vite build`, a few dev-page browser looks. **Not run:** Playwright and the e2e suite (by the user's decision), `__sparrowTouchAudit`, `__sparrowAudit`, any pipeline or Harness run. No real iPad.

Commits: `d0d3e67` (viewer source), `b49b7a7` (edited e2e specs, not run, and the reports). Detail: `viewer-chat-report.md`, `viewer-drawing-report.md`, `viewer-baseline.md`.

Known gaps: chat validation lines group by page and severity, not node (no node field); Fit sheet can read 98% right after a zoom-in (a second tap reads 100%); unused `toolbar.review` tooltip key; drag-to-pan not tried on painted nodes, draw tools or the merge menu; e2e selectors changed (question rows, folded bubbles, reasoning head, edge tab, `.ds-card`, empty-state text) and some specs are untouched and will fail until updated.

Next: run card (`feat/run-card`), then a Workflow run by the user, then the e2e hand test.
