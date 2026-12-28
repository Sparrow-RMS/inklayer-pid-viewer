# Viewer part 2: drawing, node dock, toolbars (pre-complete)

Status: pre-complete. Checked with `tsc -b`, `vite build` and the dev page only (desktop mouse). No Playwright, no pipeline run, nothing committed.
Dev page: http://localhost:5173/dev-drawing.html (real PdfAnnotator, real toolbar, 6 sample nodes, no agent).

## Verified by the user on the iPad
Zoom engine, Fit sheet, node dock, floating cards (region tag, Quick guide), chat chip zoom. Not reworked.

## Toolbar (v5 hbtns and tbar)
- `div.hbtns` row = `ViewerToolbar` in the engine's header row: Nodes menu | Chat (only while the chat is closed or collapsed) | Recommendations | Study package n/7 | Bots | Export PDF | 2D / 3D `.seg` | Run HAZOP pipeline split button. No file-name heading, no steps bar.
- The 3D segment opens a small menu (3D view, Nodes in 3D) so both stay reachable; 2D closes the 3D windows. The old Review menu is gone (its three items are buttons now).
- `div.tbar` = the engine's own tool row, restyled (`#F7F7F9`, 1px `#E4E4E8`, 5px 20px, flat 32px tools, green pressed state, v5 dividers). Our pieces are portalled into its right end: Previous/Next page with "Page n / N", Legend toggle, zoom group (out, readout, in, Fit sheet).
- Duplicates removed: the engine's zoom out / in / page-fit dropdown are hidden (CSS), the engine's bottom page pill is hidden, the floating bottom-right zoom group is gone. One zoom group, driven by `viewportZoom`.
- Legend dialog kept (`#sp-legend`), now opens under the toolbar at top right.
- Labels: icons first; Run label from 780px of toolbar width; all labels from 1180px. Under 620px of toolbar width only Nodes, Run and More are left (was: stage under 520).
- New: when the view is the fitted sheet and the viewer resizes (toolbar rows wrap, sidebar toggles, rotation) it fits again instead of showing "Custom view 0.96x".

## Hand-test checklist (new pieces only)
1. Toolbar shows Chat only when the chat is closed or collapsed; it opens the chat (wide and narrow screens).
2. Recommendations, Study package (1/7 badge), Bots open their dialogs. Run, Run options (Workflow, Harness run (paid)), Export PDF still work.
3. 2D | 3D: 3D opens the menu; both items open. 2D closes the 3D windows. Pressed state follows.
4. Tool row looks like v5; each tool still draws; active tool has the green tint; engine zoom out/in and the page-fit dropdown are not visible.
5. Page prev/next move between pages (multi-page PDF); "Page n / N" follows scrolling; buttons disable at the ends.
6. Zoom -, +, readout, Fit sheet work from the tool row and match the pinch/wheel readout. Legend toggle opens and closes (Esc, outside tap).
7. Narrow stage (iPad portrait): rows wrap, nothing scrolls sideways; below 620px toolbar width the More menu holds the rest.
8. Fit sheet after a zoom-in sometimes reads 98% (inside the 2% tolerance); a second tap reads 100%.
9. Mouse: with Select, dragging empty drawing area pans (grab/grabbing cursor, "Custom view" after a region); a click on a node or annotation, the merge menu and the toolbar still work; draw tools still draw; wheel zoom unchanged; Pencil and touch unchanged (`src/lib/viewerGestures.ts`, `src/design/components.css`).

## Files
`src/components/ViewerToolbar.tsx/.css`, `src/components/StageOverlay.tsx/.css`, `src/lib/viewportZoom.ts` (goToPage, refit on resize), `src/App.tsx` (onOpenChat, is3dOpen, on2d), `src/design/dev/DrawingPage.tsx`. e2e edited, not run: `toolbar.spec.ts`, `viewportZoom.spec.ts`, `ui/nodes.spec.ts`, `mockAgent.ts`, `recommendations.spec.ts`.
