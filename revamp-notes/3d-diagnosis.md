# Item d: 3D drag diagnosis

Scope: "Nodes in 3D" (`PlantNodes3D.tsx` + `lib/plantScene3d.ts`, three r0.186.1) and "3D view" (`Plant3DView.tsx`, a model-written page in a sandboxed iframe).
Method: code reading, plus Playwright on a built `vite preview` (free port) with a mocked 3-tank scene, on the code as it was before the fix. No generated 3D-view page exists in the repo or fixtures, so that one is code-reading only.

## Nodes in 3D (plantScene3d.ts), before the fix

| # | Hypothesis | Verdict | Evidence |
|---|---|---|---|
| H1 | hover label/highlight takes pointer events | No (not here) | There was no hover label at all. Tag labels (`.p3n-label`) sit under `.p3n-labels{pointer-events:none}`. Playwright `elementFromPoint` at the canvas centre returned `CANVAS`; computed `pointer-events` of `.p3n-labels` and `.p3n-label` = `none`. |
| H2 | hover/pick sets `controls.enabled=false`, stopPropagation, autoRotate | No | `rg "enabled =|stopPropagation|autoRotate"` in the 3 files: no hits. |
| H3 | per-move raycast / React state per hit | No | The only raycast ran on pointerup (new `Raycaster` + a flat array rebuilt per click). No pointermove handler. `setPicked` runs once per tap. |
| H4 | flag set on down, cleared only on canvas up | Partly | `pointerDown` was cleared only by canvas `pointerup`. It is overwritten by the next down, so it never blocked rotation, but a cancelled gesture could leave it set. Real gaps: no time limit (a long press selected), threshold 5px not 6, a pinch that ended with small movement could select, no pointercancel/blur/visibilitychange handling. |

Drag test, before the fix: mouse down at screen centre, 30 moves across the three tanks, frames during the drag changed (the scene rotated), no info card after the drag. OrbitControls r186 already does `setPointerCapture` on pointerdown, sets `touch-action:none`, and listens for pointermove/up on `document`, so a drag over a label or machine is not interrupted in this view.

Result: the reported symptom does NOT reproduce in Nodes in 3D, because there is no hover feature to get stuck. The hazards that were real: no tap/drag separation by time or finger count, and no reset on cancel/blur.

## 3D view (Plant3DView.tsx, iframe), most likely source of the report

The page is written by the model (`agent/src/hazop_agent/plant3d.py`: "label each equipment item with its tag (CSS2DRenderer is fine) ... use OrbitControls"). `CSS2DObject` sets only `position:absolute; user-select:none` on its element, so a label has `pointer-events:auto` unless the page's own CSS turns it off. Labels sit right over the machines, so a press that starts on a machine lands on the label, not the canvas the controls listen on, and the orbit never starts. That is H1 and matches "stuck when the cursor is over a machine". Not verified (no generated page to inspect).

## Fix applied

- `plantScene3d.ts`: separate hover / drag / tap. Hover: mouse only, no button, no press, one raycast per animation frame, label `.p3n-hover` is `pointer-events:none`. Tap = under 6px and under 400ms, single pointer, picked on pointerup only. Press state cleared on pointerup, pointercancel, lostpointercapture, blur, visibilitychange. `controls.enabled` is never touched; exposed as `data-controls-enabled` (and `data-azimuth`) on `.p3n-canvas`. Touch: ONE rotate, TWO dolly+pan. `touch-action:none` on the canvas. A user drag cancels a running fly-to. Render loop skips when hidden. Pixel ratio cap 2 kept.
- `PlantNodes3D.tsx/.css`: four 44px buttons (Top view, Reset view, Zoom in, Zoom out).
- `Plant3DView.tsx`: injects `canvas{touch-action:none}` and `pointer-events:none` for CSS2D-style label divs (inline `user-select`) into the iframe page.
- Extra bug found and fixed: the first camera framing ignored the root's offset (world matrices were stale until the first render), so the plant was framed off-centre. `updateMatrixWorld` added in `load()`.
