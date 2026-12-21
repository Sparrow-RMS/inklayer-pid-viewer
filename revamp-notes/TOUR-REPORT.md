# Help tour report

## Local preview

The viewer runs at http://127.0.0.1:5173/viewer. Sign in with your own account. Open a drawing for the first-run offer, or choose **Help and tour → Take the tour** or **Replay the tour**. The app and agent health endpoints returned HTTP 200.

## Implementation

- `src/tour/` contains the approved copy, conditional tree, target measurement, cards, first-run invitation, and optional gem. It reuses the Sparrow gem reference component. The processing-card gem is outside the agreed scope.
- `src/Portal.tsx` owns the tour, rail overlay, Help menu, and per-user preferences. `src/App.tsx` publishes the viewer state and temporarily presents chat for tour steps. The original drawer and tab settings stay in their existing state.
- Stable `data-tour` targets cover `rail`, `rail-viewer`, `rail-drawings`, `rail-team`, `rail-help`, `drawing-dock`, `toolbar`, `run-menu`, `toolbar-more`, `drawing`, `nodes-dock`, `node-first`, `worksheet-entry`, `chat-panel`, `chat-tabs`, and `zoom-point`. Repeated worksheet entries and zoom chips resolve to the first visible match.
- A false condition removes the branch. A conditional target that stays missing after a bounded wait is skipped with its descendants. An unconditional target gets the **Do this first** card and **Skip step** omits its descendants. Hidden and zero-size targets count as missing.
- Upload and Team show the rail-only path. A fresh drawing shows chat before the dock and omits node and worksheet steps. Zoom tags require a chat-renderable Reasoning trace. Reopened drawings without a trace skip that step.
- With a drawing open, the closing card highlights the Help mode toggle and turns Help mode on. **Done** leaves it on for trying tooltips. **Turn off and finish** closes the tour and turns Help mode off. The upload-screen closing card instead highlights the P&ID upload section and points out **Choose PDF** and **Recent drawings**. From Team, it points to the Drawings entry.
- The drawing highlight uses the viewer wrapper. The tour map records inaccessible engine-owned controls. The tour adds no engine hooks inside the dependency and no analytics.
- Starting from the Help menu on upload or Team is allowed. The automatic offer requires a ready drawing. Opening a node from the highlighted first chip uses the original zoom handler. The highlighted zoom chip likewise uses its own zoom handler. Other targets are highlight-only.

## Verification

- `npm run build` includes the type check. The thirteen mocked tests in `e2e/tour.spec.ts` cover the rail, missing targets, first-run dismissal and replay, fresh and analysed drawing paths, protected controls and chat submission, portrait chat restoration, and active trace guards in the viewer and on Team. Seven were added for the 2026-12-21 review fixes: offer start at 744 px, a dialog ending the tour with focus returned, Esc on a wide chat step, Accept, Reject, worksheet and More inert, the zoom chip acting and advancing, the node chip clear of the sheet at 480 px, and no gem with Questions or Changes.
- Review fixes (2026-12-21). Conclusions from code: the rail is measured again on `transitionend`; focus returns to Help for every way the tour ends; the zoom chip passes through like the node chip; the bottom sheet moves to the top over a covered target; the gem is hidden for any step while Questions or Changes is visible. Observations from the mocked browser: in headless Chromium the unfixed code corrected itself roughly 0.3 s after the slide (the highlight was off-screen until then), so the 744 px test slows the slide to 1 s and checks the settled highlight within 0.5 px; with the fixes the 480 px node chip is not under the card and the focus, zoom and gem tests fail on the previous code. Export is client-side, so its test asserts only that no download starts. Send answers and Generate are not pressed: with no saved answer Send answers is disabled, and the mock has no Generate control.
- The reference gem check passed all 13 checks. On the 1180 × 820 mocked fresh drawing, `__sparrowAudit` found 2 unnamed controls before and 2 during the Run step. `__sparrowTouchAudit` found 20 existing targets below 44 px both times.
- Three existing toolbar failures reproduced in an isolated checkout of the unchanged branch HEAD. The 1280 px assertion loses its Running button when the mock run ends, and the node jump and member Run options checks time out.
- Verification used mocked runs and the read-only local viewer. It required no paid run or dependency changes.

## Acceptance checklist

- [x] First visit with a ready drawing offers the tour. Not now persists, and Replay works. Skip uses the same per-user seen flag.
- [ ] Confirm launcher guards with a Workflow run, 3D processing, another dialog, or a worksheet. The mock verifies an active trace blocks the offer and replay even after switching to Team.
- [x] Mocked landscape and portrait tours use the expected branches and targets.
- [ ] Rotate and verify every card stays on screen on an iPad.
- [x] Missing targets show the fallback or skip their branch.
- [x] Mocked tests exercise protected Run, Run options, Drawings, and worksheet activation. No action endpoint was called.
- [ ] Check 44 px controls and pan and pinch on a real iPad. Playwright checks a tour button's size and both audits check for new undersized targets.
- [x] Keyboard Enter, Escape, and focus return pass on the rail. Check the full tab order on a real device.
- [x] Gem off creates no element. Gem on passes 13 checks. Manually confirm worksheet and sign-off screens keep it out.
- [ ] Check the still gem and card under Reduce Motion on a real device.
- [x] Reference audits show no increase in unnamed or undersized controls for the tested step. Existing controls account for the remaining counts.

## Branch history before the tour

```text
ded74fe 3D build: point-cloud animation in the run card and the 3D window, stages shown one at a time, 3D stages on the card's bar
8e24805 3D view while the run's model builds opens the run card on its 3D build, not a second window
e4419fa Toolbar: '3D processing' button after the Workflow ends while the 3D model builds
```
