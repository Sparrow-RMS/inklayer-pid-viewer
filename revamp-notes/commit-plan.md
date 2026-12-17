# Commit plan (finish-up, step 1). Nothing committed yet. Branch `feat/sparrow-v6`, HEAD `2abda0a`.

## Finding that decides the plan
The revamp now **depends on files from the removed commit `7d82da0`**:
- `src/components/ViewerToolbar.tsx` (item c, moved out of App.tsx) calls `exportFlatPdf` (`src/lib/exportFlatPdf.ts`, untracked, from 7d82da0, which imports `@cantoo/pdf-lib`).
- `src/App.tsx` calls `installNodeHoverFade` (`src/lib/nodeHoverFade.ts`, untracked, from 7d82da0).
So the revamp cannot build without them. Leaving them out gives an unbuildable branch. `App.tsx` also interleaves b, c and f changes in the same hunks, so it cannot be split per item (`git add -p` is interactive and not available here).

## Every changed file

| File | What changed | Belongs to |
|---|---|---|
| `agent/src/hazop_agent/pipeline/step3/build.py`, `agent/tests/test_network.py`, `src/lib/annotationFromNode.ts`, `src/lib/drawNodeRoutePreview.ts` | route-arrow work, already modified at session start | **user's unrelated edit: leave alone** |
| `docs/handoff-*.md` (2), `docs/ui-screenshots/`, `ipad-audit/`, `ui-audit/` | user's handoffs and audit folders | **user's: leave alone** |
| `docs/sparrow-build/` | user's build docs | excluded locally via `.git/info/exclude` |
| `src/lib/exportFlatPdf.ts` (new) | flat PDF export with arrows; Creator/Producer set to Sparrow RMS | removed commit 7d82da0 (+ item a edit) |
| `src/lib/nodeHoverFade.ts` (new) | node chips fade on hover | removed commit 7d82da0 |
| `scripts/exportFlatPdf.check.mjs` (new) | check script for the export | removed commit 7d82da0 |
| `package.json` | `+ @cantoo/pdf-lib` | removed commit 7d82da0 |
| `package.json` | `+ @fontsource/poppins` | item c (Poppins) |
| `package-lock.json` | lock entries for both packages above | mixed: 7d82da0 + c |
| `src/components/HazopWorksheet.css` | light cell seams (2 rules) | removed commit 7d82da0 |
| `src/components/HazopWorksheet.css` | `100vh` -> `100dvh` | item c |
| `src/components/HazopWorksheet.css` | `top: calc(... + var(--pagehead-h))` | **leftover of the removed steps bar: revert to `top: var(--viewer-top-offset, 0px)`** (also `--pagehead-h` was already stripped from Portal.css) |
| `src/App.tsx` | imports + `exportFlatPdf(...)` call in the toolbar + hover-fade `useEffect` | removed commit 7d82da0 (the export call moved with the Toolbar into ViewerToolbar.tsx) |
| `src/App.tsx` | toolbar moved out, `data-tip` migration, fluid layout, `dockW`, `drawerOpen`, `data-w`, `onFileName`, scrim, `pointerdown` | b + c (interleaved) |
| `src/App.tsx` | `parseRunEvent` wiring, `PipelineRun.events`, dialog props | f |
| `src/components/ViewerToolbar.tsx` (new), `ViewerToolbar.css`, `src/lib/useMediaQuery.ts` (new) | toolbar groups, More menu, engine header restyle | c |
| `src/design/tooltipCopy.ts` | toolbar ids, `INFO.nodes`, `INFO.riskMatrix` | b |
| `src/Portal.tsx`, `src/Portal.css` | rail, top bar, breadcrumb, Help-mode toggle slot | c |
| `src/components/ChatPanel.tsx/.css`, `ReviewSidebar.tsx`, `src/design/components.css` | edge tab + badge, scrim z-index | c |
| `index.html`, `src/main.tsx`, `src/lib/features.ts` | viewport meta; Poppins imports; `SHELL_V6` | c |
| `src/components/PipelineRunDialog.tsx/.css` | new processing card | f |
| `revamp-notes/STATUS.md` | change log | notes |
| `revamp-notes/SPEC.md` | **deleted in the working tree** (not by me). The newer copy is `docs/sparrow-build/SPEC.md`. | notes: confirm it should be deleted |
| `revamp-notes/tools/live-view.mjs` (new) | headed viewer with mock agent | notes |
| `revamp-notes/before/` | screenshots | not committed (large images) |

Steps bar / page head: `StepsBar.*` are deleted and `rg -i "StepsBar|steps-bar|pagehead|page-head" src` finds only the one `--pagehead-h` leftover above.

## Proposed commits
Per-item commits are not possible without unbuildable intermediate states, because `App.tsx` is shared by b, c and f. Recommended (all on `feat/sparrow-v6`):

1. **Carried from 7d82da0 + item a creator edit:** `src/lib/exportFlatPdf.ts`, `src/lib/nodeHoverFade.ts`, `scripts/exportFlatPdf.check.mjs`. Message: "PDF export draws arrows into the page; node labels fade on hover; PDF creator says Sparrow RMS (restores 7d82da0, split from the revamp)". Dead code until commit 2, builds fine.
2. **Items b, c, f together (shell, tooltips on the toolbar, processing card) + the dependencies and the carried hunks they need:** `src/App.tsx`, `package.json`, `package-lock.json`, `src/components/HazopWorksheet.css` (after reverting the `--pagehead-h` line), `ViewerToolbar.tsx/.css`, `useMediaQuery.ts`, `tooltipCopy.ts`, `Portal.tsx/.css`, `ChatPanel.*`, `ReviewSidebar.tsx`, `components.css`, `index.html`, `main.tsx`, `features.ts`, `PipelineRunDialog.tsx/.css`.
3. **Notes:** `revamp-notes/STATUS.md`, `revamp-notes/commit-plan.md`, `revamp-notes/tools/live-view.mjs` (+ the `SPEC.md` deletion only if you confirm).

Never staged: the four unrelated edits, `docs/handoff-*`, `docs/ui-screenshots/`, `ipad-audit/`, `ui-audit/`, `revamp-notes/before/`, `docs/sparrow-build/`.

Alternative (not recommended): leave 7d82da0's files out and commit the rest. The branch then fails to build.
