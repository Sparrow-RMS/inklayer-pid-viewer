# Card zoom fix: spread-out cards zoom out to 22%

> For the implementer (Sonnet): follow the steps in order, test first. Do not edit `data/`, make no git changes, and do not stop or restart the user's servers (agent on 127.0.0.1:4002, vite on [::1]:5173).

## The bug

The user reported: "When I click on H6, the page zooms out to 22%, this is the same page width problem."

The job is DG-010 `hw037-350-e-pr-dg-010-rev-b-clean-2-d6b400884b94-h20261201t105619z`, item H6 ("What actions do I-10/I-11/I-12 implement…").

## Root cause (measured)

The bug comes from the change cards, not the question row, and it is not a page-width race. It is a design error in `zoomViewerTo` (`src/App.tsx`). That function only ever zooms so that its box fills `ZOOM_FILL = 0.3` of the view. The in-flight UI-A change passes it the union of all of a card's boxes. When the union is large, "make it fill 30%" means zooming out, and with nothing to stop it, it goes far below page width.

### The chain

1. None of H6's 7 cards has its own `pipelineIds`. `ChatPanel.tsx:370` therefore falls back to the question's 20 `entityIds`, for every card, including the `add_interlock I-10` card.
2. `handleFocusEntities(label, items, fitAll = true)` boxes all 20 items and passes their union to `zoomViewerTo`. In page fractions the union is x 0.287, y 0.188, w 0.352, h 0.514, spanning N2–N5.
3. `zoomViewerTo` computes `factor = min(ctW*0.3 / (0.352*pageW), ctH*0.3 / (0.514*pageH))`.
   - The "keep current scale when ≥ 64 px" rule only blocks zooming in (`factor > 1`).
   - There is no floor on zooming out apart from the per-step clamp of 1/8.
4. Because the union's height is set to 30% of the view, the resulting scale depends only on the view height: displayed % ≈ ctH × 2.6e-4.

### Measurements

These come from the live app, read-only, using `.lavish/zoom-h6/measure.mjs`. Non-GET `/agent` calls were stubbed.

| Click | Viewport (container) | Before | Logged factor | After |
|---|---|---|---|---|
| H6 card from page width | 1920×930 (1560×845) | 0.499 css, 37% | ×0.6 | page 681 px, 0.293 css, **22%** (toolbar text "22%") |
| H6 card from page width | 1600×1000 (1240×915) | 0.503 css, 38% | ×0.6 | page 745 px, 0.320 css, **24%** |
| H6 question row | 1600×1000 | 38% | ×8.0 (cap) | 302%, centred on LT-025. Correct. |
| H6 card after the question row | 1600×1000 | 302% | ×0.1 (really 1/8, clamped) | 37%. The 1/8 clamp lands by chance near page width; the next card click from there goes to 24%/22%. |

Screenshot of the 22% state: `.lavish/zoom-h6/card-direct-1920x930.png`. The whole sheet sits small in the middle of the grey view, with the cyan boxes in about 30% of its height.

### Ruled out

- **Page-width or settle race.** The factor was computed from the settled, fitted page in every run (×0.6 logged each time). No page-size changes were seen after the zoom.
- **Inklayer's 0.1 clamp.** The final scale is 0.22, well above it.
- **Question rows.** They zoom in to the first item (302%), as designed.

### Is 22% "correct" for the union?

It is correct for the formula, but wrong for the design. At page width (37%) all 20 boxes are already visible: the union is 412×423 px in a 1560×845 view. A fill target of 30% is meant to make a small item readable. Used as a fit target for a large union, it zooms out past what is needed to see all the boxes.

### Side finding (test flake)

On some loads, the stability poll that `zoom.spec.ts` uses to find the fitted width ("two equal reads 1.5 s apart") read the actual-size width (3161 px at css 1.333) as stable, before inklayer's late page-width fit was applied. This likely explains the earlier "page width not settling" flakes (2 of 5 runs). The new test's settle wait must also require `pageWidth < container width`.

## Chosen fix: zoom out only as far as needed to fit the boxes

When `factor < 1` in `zoomViewerTo`, use the factor that fits the box in 90% of the view (`FIT_FILL = 0.9`), capped at 1. So:
- if the boxes already fit at the current scale, the view only centres;
- otherwise it zooms out just enough to show them all;
- it never shrinks them to 30% of the view.

Zooming in is unchanged, and so are the 1/8 step clamp and the 64 px rule.

Expected results:
- **H6 card from page width:** `fill(0.9)` = 1.8 → factor 1 → the view centres and stays at 37% (instead of 22%).
- **H6 card after the question row (302%):** `fill(0.9)` = min(0.331, 0.237) = 0.237 → about 72%, with all 20 boxes filling about 90% of the view height.
- **Single-item cards and question rows:** the new factor is always ≥ the old one, because `fill(0.9) = 3·fill(0.3)`. These clicks never zoom out further than before, so the existing `zoom.spec.ts` assertions (> 2× page width) still hold.

Why this option rather than the alternatives:
- **Zoom to the first or primary item.** It throws away UI-A's intent that a card shows all its boxes. H6 cards have no primary item, because they fall back to the question's 20 ids.
- **A fixed floor at page width.** This needs the page-width scale, which inklayer does not expose, so it would mean guessing margins. It also still zooms out to the floor when the boxes already fit.
- **Cluster or step-through.** These add new UI and state, which is not justified for a one-function bug.

The chosen option is about three lines in one function, and it fixes every caller at the root.

## Files and functions

- `src/App.tsx`, `zoomViewerTo(box, pageIndex)` (around lines 116–145), and one new constant next to `ZOOM_FILL` (line 46). Nothing else in `App.tsx` changes: `handleFocusEntities` and `handleFocusItem` stay exactly as the UI-A diff left them.
- `e2e/zoom.spec.ts`:
  - add a spread-out data-only card to `fixtures()`;
  - move the settle poll into a helper;
  - add one new test.

### Code change

Replace the factor computation in `zoomViewerTo` with the code below. Keep the existing odd indentation of the body only if you are not touching it, and keep CRLF line endings.

```ts
// A focused item is zoomed until it fills about this share of the view.
const ZOOM_FILL = 0.3
// Zooming out stops once the boxes fit in this share of the view: a card's union box must not shrink to ZOOM_FILL.
const FIT_FILL = 0.9
```

```ts
    const c = container.getBoundingClientRect()
    const fill = (share: number) => Math.min(
      (c.width * share) / (Math.max(box.width, 0.004) * page.clientWidth),
      (c.height * share) / (Math.max(box.height, 0.004) * page.clientHeight))
    let factor = fill(ZOOM_FILL)
    // Keep the current scale when the next item is already large enough to inspect.
    if (factor > 1 && Math.max(box.width * page.clientWidth, box.height * page.clientHeight) >= 64) factor = 1
    // Zoom out only as far as needed to show the whole box (H6's 20-item card went to 22% with ZOOM_FILL).
    if (factor < 1) factor = Math.min(1, fill(FIT_FILL))
    factor = Math.max(1 / MAX_ZOOM_STEP, Math.min(MAX_ZOOM_STEP, factor))
    markZoom(`current zoom, adjustment ×${factor.toFixed(2)}`)
```

`toFixed(2)` makes the badge show ×0.13 instead of the misleading ×0.1 for a clamped step. The rest of the function (the 0.9–1.1 "centred" branch, the wheel dispatch and `whenPageSettled`) is unchanged.

## Test-first steps

### 1. RED: write the test

In `e2e/zoom.spec.ts`, inside `fixtures()`, add a second card. It copies H6's data-only shape: no `pipelineIds`, so the card falls back to its question's `entityIds`. Use DG-004's H1, which has 40 entities spanning 0.58 × 0.60 of the page.

```ts
const h1 = questions.find((q: { question: string }) => /approved causes, actions, voting/.test(q.question))
// A data-only card with no ids of its own boxes all of its question's items, like DG-010 H6's cards.
const spread = { ...card, id: 'b1-2', itemId: h1.id, pipelineIds: [],
  change: { id: 'b1-2', itemId: h1.id, type: 'set_node_interlocks', reason: '', evidence: '', drawingDisagrees: false, target: { node: 'N1' }, value: {} } }
```

Then:
- put both cards into `cards`;
- return `spread` and `h1`;
- move the existing settle poll into a helper that both tests use:

```ts
/** The page width once inklayer's late page-width fit has been applied and held for 1.5 s. */
async function fittedWidth(page: Page) {
  let last = 0
  await expect.poll(async () => {
    const s = await page.evaluate(() => {
      const pg = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')
      return { w: pg?.clientWidth ?? 0, cw: pg?.parentElement?.parentElement?.clientWidth ?? 0 }
    })
    const same = s.w > 0 && s.w < s.cw && s.w === last // actual size (wider than the view) is not the fit
    last = s.w
    return same
  }, { timeout: 20000, intervals: [1500] }).toBe(true)
  return last
}
```

Add a helper that checks every box is inside the view:

```ts
const boxesInView = (page: Page) => page.evaluate(() => {
  const ov = document.querySelector('[data-focus-overlay]')!.getBoundingClientRect()
  return [...document.querySelectorAll('[data-focus-entity]')].every(b => { const r = b.getBoundingClientRect(); return r.left >= ov.left - 1 && r.right <= ov.right + 1 && r.top >= ov.top - 1 && r.bottom <= ov.bottom + 1 })
})
```

The new test, `'a spread-out card fits its boxes and never zooms out past page width'`:
1. Use the same routing, `goto`, upload and `fittedWidth` steps as the existing test. Factor the shared setup into a small `open(page)` helper if that is cleaner, without changing what the first test asserts.
2. Click the button `new RegExp(\`set node interlocks · ${spread.itemId} · pending\`)`. Wait for `[data-focus-overlay] [data-focus-entity]` to have a count of 40 and for the `zoom-timing` badge to appear. Then:
   - `expect(pageWidth).toBeGreaterThanOrEqual(start * 0.95)`. **RED today: about 0.54 × start.**
   - `expect(await boxesInView(page)).toBe(true)`.
3. Click the same card button again (this closes it and clears the focus).
4. Open the vent question: the `summary` with `${h6.id} ·`, the same `h6` the first test uses. Poll until the page width is greater than `start * 2`.
5. Click the spread card again (this opens it). Poll until the `zoom-timing` badge is visible, then:
   - `expect(pageWidth).toBeGreaterThan(start * 1.3)`. **RED today:** the 1/8 clamp lands at about 1.0 × start. The fix gives about 1.6 × start.
   - `expect(await boxesInView(page)).toBe(true)`.

Run the test and confirm that it fails on the two RED assertions for the stated reason, not on a timeout or a selector. Record the failing numbers in the report.

### 2. GREEN: make the change

Make the `zoomViewerTo` change above, then rerun. Both tests must pass.

## Verification commands (repo root)

1. `npx playwright test -c e2e/zoom.config.ts`
   - `zoom.config.ts` is already vite-only: every `/agent` call is mocked, and it uses 127.0.0.1:5173 with `reuseExistingServer`. The user's vite listens on [::1] only, so this config starts its own vite on 127.0.0.1:5173 without a conflict, as in the UI-A run. It never touches 4002.
   - Expected: 2 passed.
   - Run it 3 times. Report each result. The first test was flaky 2 of 5 before this change; if it still flakes, report it and do not hide it.
2. `npm run build`. Expected: passes.
3. `npm run lint`. Expected: the same 2 warnings and 0 errors as before.
4. Live check, read-only. This probe stubs all non-GET `/agent` calls:
   - `node .lavish/zoom-h6/measure.mjs card-direct 1920 930`: expect "after card" to show 37% (unchanged from page width) instead of 22%.
   - `node .lavish/zoom-h6/measure.mjs single 1600 1000`: expect about 71–72% after the card, instead of 37%.
   - `node .lavish/zoom-h6/measure.mjs question 1600 1000`: expect 302%, unchanged.
   - Look at the screenshots each run writes to `.lavish/zoom-h6/`.

Do not run `review.spec.ts` or the agent tests. Neither touches `zoomViewerTo`'s factor (CLAUDE.md: only run checks for the part you touched).

## Interaction with the in-flight UI-A review

- UI-A (under Opus review) changed `handleFocusEntities` and `handleFocusItem`, ChangeCard's `FocusItem`s, and the box count in `zoom.spec.ts` (line 135: 1 → 2). It left `zoomViewerTo` itself unchanged. This plan:
  - edits only the body of `zoomViewerTo` and adds one constant;
  - adds a card, two helpers and a test to `zoom.spec.ts`.
- Keep UI-A's `toHaveCount(2)` line and the union and `fitAll` logic as they are. This fix is what makes UI-A's "fit the union" design safe for spread-out cards.
- If the UI-A review asks for cards to stop using the union, this fix is still correct: it only ever zooms out less than before.
- Land this fix after UI-A, or fold it into UI-A's fix round. Either way, the Opus reviewer of this change should diff against the post-UI-A tree.

## Out of scope (name only)

- **Every H6 card boxes the same 20 items.** Cards without `pipelineIds` fall back to the question's `entityIds`, so `add_interlock I-10` shows N2–N5 as well. Pointing a card at its own target (I-10's loop, or the node's members) is a separate data question for the server (UI-B).
- **Zooming in to make a union fill the view** when it is already visible at page width. The existing 64 px rule keeps the scale, and the user did not ask for this.
