# Baseline (before the revamp)

Commit: e300378 "Make E2B the only harness sandbox" (detached worktree `C:\Apoorav\inklayer-baseline`, node_modules junctioned from the main tree).
Build: `npm run build` passed (tsc -b + vite build).

## Playwright (`npx playwright test`, playwright.config.ts, port 5199, Chromium)

Result: 128 tests, 127 passed, 1 failed. No fixes made.

| Spec | Pass | Fail |
|---|---|---|
| admin.spec.ts | 4 | 0 |
| agentFailure.spec.ts | 1 | 0 |
| commentPrompt.spec.ts | 8 | 0 |
| comments.spec.ts | 14 | 0 |
| fuzzy.spec.ts | 1 | 0 |
| harnessThinking.spec.ts | 37 | 0 |
| loading.spec.ts | 5 | 0 |
| member.spec.ts | 1 | 0 |
| openFromRecent.spec.ts | 1 | 0 |
| operator.spec.ts | 3 | 0 |
| pipelineError.spec.ts | 1 | 0 |
| reasoningTimeline.spec.ts | 9 | 0 |
| recommendations.spec.ts | 4 | 0 |
| reloadMidRun.spec.ts | 7 | 0 |
| reviewRoles.spec.ts | 8 | 0 |
| session.spec.ts | 4 | 0 |
| signup.spec.ts | 2 | 0 |
| toolbar.spec.ts | 3 | 1 |
| viewer.spec.ts | 1 | 0 |
| viewportZoom.spec.ts | 13 | 0 |

Failing test: `e2e/toolbar.spec.ts:46` "dock never scrolls at 1280 while a run is in progress". Its click on the run menu item "Workflow" times out: a Radix overlay (`div.rt-Flex ... rt-r-inset-0`) intercepts pointer events, so the item is never clickable. This is a pre-existing failure at e300378, not caused by the revamp work.

Not run (by playwright.config.ts): review.spec.ts, scenarios.spec.ts, worksheet.spec.ts, zoom.spec.ts, e2e/ui/**, and the live configs (need a real agent on 4002). The agent refused connections on 4002 during the run (`[WebServer] ECONNREFUSED 127.0.0.1:4002`, a vite proxy message only); the specs use the mocked /agent routes, so this did not fail them.

Untracked files in the main tree (plant3d.spec.ts, _shot.spec.ts, ui-audit/, ipad-audit/) are not in e300378, so they are not in this baseline.

## Screens (WebKit, `revamp-notes/tools/capture.mjs`, build served by `vite preview` on 5201)

Captured into `revamp-notes/before/`: `{WxH}-viewer-idle.png`, `-chat-node-cards.png`, `-run-menu.png`, `-3d-nodes.png`, `-3d-plant.png` for 1180x820, 820x1180 and 1920x900 (3D missing where noted below). Also `{WxH}-touch-audit.json`, `{WxH}-a11y-audit.json`, `capture-report.json`.

- Drawing opened from the Recent list (no upload, no run). Mock /agent answers every call from memory. Writes are answered 404 and listed: POST review/estimate, POST plant-scene, POST plant3d. Nothing reaches a real agent.
- Not captured at 820x1180 and 1180x820: the 3D view and Nodes in 3D (click on the toolbar "3D" menu timed out at 10 s). Not diagnosed. The toolbar is clipped at these widths (see the cut-off counts below), so the 3D button is probably off-screen there.
- 1920x900 has no touch audit (audit runs only on the iPad sizes).
- The 820x1180 viewer-idle shows the review sidebar taking most of the width: the drawing is a strip of about 180 px.
- `window.__sparrowAudit` is NOT defined in `sparrow-ipad-audit.js`. SPEC.md names it as the accessible-name check, so `capture.mjs` injects a fallback (visible interactive controls with no name). Treat `withoutAccessibleName` as that fallback's number.

## Key numbers (before)

| Viewport | under44 / interactive | cutOffByOverflowHidden | fontUnder16px (fields) | rulesUsing100vh | tight pairs (<8 px apart) | withoutAccessibleName / interactive | fixed touching bottom |
|---|---|---|---|---|---|---|---|
| 1180x820 | 63 / 71 | 4 | 5 / 5 | 0 | 13 | 5 / 68 | aside.chat-panel |
| 820x1180 | 60 / 66 | 9 | 5 / 5 | 0 | 16 | 5 / 65 | aside.chat-panel |

Other: no page-level horizontal scroll at either size. The 820x1180 smallest text is 0.87 px and 64 text elements are under 12 px. The smallest touch targets are 16x16 inputs.
