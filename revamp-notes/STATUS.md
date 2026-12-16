# Revamp status (update when resuming)

Branch `feat/sparrow-v6`. Spec: SPEC.md. Shell plan: plan-c-shell.md. Baseline: baseline.md + before/.

| Item | State |
|---|---|
| Baseline | done (127/128 pass; toolbar.spec.ts:46 failed before changes) |
| d 3D drag | done, reviewed, review fixes in progress; needs hand test (touch, iframe 3D view) |
| a branding | done, reviewed; open: About link URL, Poppins not loaded (needs @fontsource/poppins) |
| b tooltips | part 1 done (Tooltip.tsx, tooltipCopy.ts); part 2 title= migration in progress; "?" toggle/pill/info buttons not placed yet (item c top bar) |
| c shell | plan done; C1a+C1c done; C1b, C2..C9 not started (order in plan) |
| f card | run-events inventory + src/lib/runModel.ts in progress; card UI not started |

Next, in order: commit a, d, C1 (explicit paths only; user has unrelated uncommitted edits) -> C2 -> C3a/C4 -> C3b -> C5/C6 -> C7/C8 -> f UI -> review -> after-capture (tools/capture.mjs) -> REPORT.md.
Questions open for the user: steps-bar definitions (complete worksheet, Upload closes drawing?, Export = PDF or Excel), chat auto-open below 1100, About link, Poppins.
