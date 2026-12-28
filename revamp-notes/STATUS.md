# Sparrow RMS v6 revamp: change log and status (updated 2026-12-16)

Branch `feat/sparrow-v6`. Spec: SPEC.md. Shell plan: plan-c-shell.md. Baseline: baseline.md + before/. Notes: 3d-diagnosis.md, branding-hits.md, tooltip-gaps.md, run-events.md.
No tests were written for the second build wave (user hand-tests; hardening later).

## What changed, by item

| Item | Changes | Commit / state |
|---|---|---|
| Baseline | 127/128 e2e pass before changes (toolbar.spec.ts:46 failed already); before/ screenshots + audit JSON; tools/capture.mjs, tools/live-view.mjs | committed |
| d 3D | plantScene3d.ts hover/drag/tap split, pointer state cleared on cancel/blur, touch rotate + pinch, 4 view buttons (Top, Reset, Zoom in/out), iframe label click-through (FRAME_FIX), e2e/plant3d.spec.ts | 9b0fce5; needs hand test (touch, iframe 3D) |
| a branding | SparrowLockup + AboutDialog (V4.2 only there), title, favicon/touch icon, exports (PDF creator, xlsx properties/footer, billing CSV name) | 9a7f9f4; PDF creator edit in exportFlatPdf.ts NOT committed |
| b tooltips | src/design/Tooltip.tsx, tooltip.css, tooltipCopy.ts (all wording "proposed"); 61 title= -> data-tip; Help mode "?" + pill; info popovers on Nodes and Study package | engine+migration in 9a7f9f4; toolbar part (App.tsx) uncommitted |
| c shell | C1a/C1c touch sizes, 16px fields, dvh, pointerdown backdrops (9a7f9f4). Uncommitted: viewport meta, Poppins, ViewerToolbar.tsx, SHELL_V6 flag, fluid layout + dockW, Portal rail/top bar/breadcrumb, chat drawer + edge tab with badge, toolbar groups (Run split, Nodes, Review, 3D, Export PDF, More <520) | uncommitted |
| f card | runModel.ts + run-events.md + fixture (2abda0a). Uncommitted: new PipelineRunDialog card (map, counters, log tabs, copy log; no cancel, no time-left) | partly uncommitted |
| Steps bar | built, then REMOVED at the user's request (StepsBar files deleted; page head removed) | gone |

## Uncommitted files that mix in the removed commit 7d82da0
src/App.tsx, package.json, package-lock.json, src/components/HazopWorksheet.css (plus untracked exportFlatPdf.ts, nodeHoverFade.ts). Open question: commit them on this branch (recommended) or split.

## Still to do
- Hand tests: iPad touch, iframe 3D view, Help mode, drawer, processing card with a real run, worksheet open.
- Known gaps: toolbar "Export PD" clipped at 1920 wide; toolbar labels only from ~900px stage; engine's own buttons under 44px; 5 unnamed engine buttons; risk-matrix info text not wired; focus not returned to edge tab; 3D build panel keeps old dark log styling; Warnings tab vs tile naming in the card; e2e helpers (mockAgent.ts:279,284, recommendations.spec.ts:7) and pipelineError.spec.ts need updating for the Review menu / new card.
- Backend asks: server timestamps on events, tile + node boxes before result, pipe progress, cancel for started runs (see run-events.md).
- Opus review of b, c, f; after-capture and REPORT.md.

## Decisions (user, 2026-12-16)
1. Worksheet step complete once sheet/nodes are ready (steps bar since removed).
2. Upload goes to the upload screen.
3. Two exports: viewer PDF, worksheet Excel.
4. Below 1100px chat drawer opens only when an action completes; closed otherwise.
5. About link stays https://infinity.sparrowrms.in/.
6. Poppins added.
7. "Cancel run" hidden for started runs.
8. Steps bar and file-name heading removed (user did not like it).
