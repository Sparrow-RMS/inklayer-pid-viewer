# 3D build animation: inventory (read before the change; no run was made)

## What drew the waiting picture, and where it is now

| Place | Before | Now |
| --- | --- | --- |
| Run card ("Analysing", 3D strip pressed), left column | `Plant3dBuild` in `src/components/PipelineRunDialog.tsx`: tilted sheet (`rc-bld*` CSS in `PipelineRunDialog.css`, showing `run.preview`), caption "Reading the drawing and raising the plant". Used only there. | `Plant3dBuild` renders `BuildAnimation variant="dialog"` in a 450 x 300 box plus the caption. The tilted-sheet CSS and its two keyframes are removed. `run.preview` is no longer used by the 3D view (still used by the drawing map). |
| "3D plant view" window, while building | `ConstructionSite.tsx` + `ConstructionSite.css` (cartoon scene, "Building your 3D shop floor" panel beside it). Imported only by `Plant3DView.tsx`; no other asset, image or SVG. | `BuildAnimation variant="banner"` (560 x 176) above the unchanged build panel. `ConstructionSite.tsx/.css` deleted, with the state only they used (`activity`, `latestTag`, the `TAG` regex). `src/lib/constructionProgress.ts` stays: the stage list and the stage signal still use it. |

## What the 3D build reports to the UI

Source: `src/lib/plant3dApi.ts` (`Plant3dEvent`, lines 9-17). One stream, used by both screens.

| Signal | Event | Where it is read |
| --- | --- | --- |
| started (cached or not) | `start` | ignored by both |
| model reasoning text | `thinking` | `Plant3DView.tsx` (`thinking`); `App.tsx` `startRunPlant3d` (`thoughts`) |
| characters written (no total) | `progress {chars}` | `Plant3DView.tsx` (`chars`); `App.tsx` `startRunPlant3d` -> `Plant3dProgress.chars` |
| whole build done | `result`, or the stream ending | `status: 'done'` |
| failure | `error`, or a thrown fetch error | `status: 'failed'`, `error` |
| **current stage (1 of 5)** | **none** | derived, see below |
| a stage completing | none | derived |
| 0..1 progress inside a stage | none | none (`chars` has no total) |

There is no stage signal from the backend, in either place. The 3D plant view derives its stage list from the characters written: `siteStage(progressFor(chars))` in `src/lib/constructionProgress.ts` (progress = 1 - exp(-chars / 35000), stage boundaries at fixed fractions). The run card has the same `chars`, so both places feed `BuildAnimation` the same derived stage. It is the app's own existing approximation, not a measured stage. The animation treats it as "the reported stage": the running zone holds at 85% and finishes only when the derived stage moves on, or the build is done.

Time-paced mode (`stage={null}` with `startedAt`) exists in the component and the dev page, but neither place needs it because both have `chars`.

## Reduced motion and shared helpers

- Existing: CSS `@media (prefers-reduced-motion: reduce)` rules in several stylesheets, and `src/lib/useMediaQuery.ts` (a `matchMedia` hook over `useSyncExternalStore`). `BuildAnimation` uses that hook, unless the `reducedMotion` prop says otherwise.
- No shared visibility helper existed; the component listens to `visibilitychange` and an `IntersectionObserver` itself.
