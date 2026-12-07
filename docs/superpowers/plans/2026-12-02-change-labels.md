# Change labels: show what a card changes on the drawing

> For the implementer (Sonnet): follow the steps in order, test first. Viewer only (`src/`, `e2e/`). Do not edit `agent/`, do not write to `data/`, make no git changes, and do not stop, restart or call the user's servers (agent on 127.0.0.1:4002, vite on 5173). Do not change `zoomViewerTo`'s maths. Do not redesign the Before/Proposed JSON panel (`.review-diff`); a separate plan covers it.

## The problem (confirmed live on DG-010, and in its `review.json`)

1. A `set_field` card (H18, `tank-e11`, nozzle N3, new `description`) draws a red dashed box and a blue box on the same rectangle. The new value is not shown on the drawing.
2. The H6 `add_interlock` and `set_node_interlocks` cards (and `set_interlock`, `set_node_value`) draw cyan boxes on the question's 20 items. They show no red or blue, and never box the changed node's own `entityIds`.

## Root cause

- `src/components/ChangeCard.tsx:33`: every card type that is not a connection and not "data only" gets `[{id, role:'before'}, {id, role:'after'}]` for the **same** id. `src/App.tsx:944-951` draws one box per item and role, so both land on one bbox and read as one box.
- `src/components/ChangeCard.tsx:11` and `:39`: `onFocus(label, items)` carries only ids and roles. `handleFocusEntities` (`src/App.tsx:931`) has no input for text, so the old and new values never reach the drawing. They appear only in the JSON panel (`ChangeCard.tsx:49`).
- `agent/src/hazop_agent/review/fixup.py:225` (`make_card`) builds `pipelineIds` from `touched(change)` (`review/changes.py:234-242`), mapped with `entity_to_pipeline`. For node and interlock changes, `touched` holds node localIds and interlock refs, not entities, so `pipelineIds` is `[]`. On DG-010 all of these cards have `[]`: 4 × `set_node_interlocks`, 2 × `add_interlock`, 2 × `set_interlock`, 2 × `set_node_value`. `src/components/ChatPanel.tsx:370` then falls back to the question's `entityIds`, which for H6 is 20 items.
- `ChangeCard.tsx:27` and `:33` box those fallback items cyan (`about`). `ChangeCard.tsx:47` says "It changes data, not the drawing".
- The node's own `entityIds` are already sent to the client. The preview route (`agent/src/hazop_agent/review/api.py:216-223`) returns `{before, after}`, each as `{entities, nodes, interlocks}` rows for the touched ids. The card fetches this preview (`ChangeCard.tsx:20-25`) but uses it only for the JSON panel.

## Decision: compute the diff on the client, from the preview

The preview already holds the before and after rows, paired by id. Computing the diff on the client:
- needs no change to `agent/` and no agent restart;
- works for the cards already stored on DG-010, which would keep `pipelineIds: []` even after a server change;
- sits next to the JSON panel that will reuse it.

A server-side diff would need a new route field, a Python test and a restart of the user's agent, so it was not chosen.

Every diff lives in one new file, `src/lib/changeDiff.ts`. `fieldDiff` is the reusable part for the JSON-panel work. `changeLines` turns that diff into the label's lines.

### Diff rule (`fieldDiff`), the same for every change type

- Missing arrays are read as `[]`. A preview that is not row-shaped, such as the `{tag:'OLD'}` mock in the first review test, gives no changes.
- For each of `entities` (keyed by `id`), `nodes` (`localId`) and `interlocks` (`ref`), pair the before row and the after row by key.
- A row that exists only in `after` is one change: path `''`, `before: undefined`, `after: row`. A row only in `before` is the reverse.
- For a paired row, walk both values together:
  - recurse into objects and arrays (arrays by index);
  - an array of strings is a leaf (`[]` counts as one);
  - any leaf whose `JSON.stringify` differs is one change `{kind, id, path, before, after}`.
  - So the paths come out as, for example, `description`, `designConditions.pressure`, `attributes.2.value`, `boundaryTo.0.tag`, `interlockRefs`.

What this gives, per change type:

| Type | Changed paths, in the label |
|---|---|
| `set_field` | `description` / `type` / `category`, or `attributes.N.value`. A new attribute is `attributes.N` with `before` undefined. |
| `set_tag` | `tag` |
| `add_flag` (entity) | `attributes.N` (the new `reviewFlag`). A node flag changes no row, so it has no label. |
| `set_node_value` | `designIntent`; `designConditions.<name>` and `designConditions.source`; `reliefDevices.N.setPressure`; `boundaryFrom/To.N.tag` and `.note`, or a new `boundaryFrom/To.N` |
| `set_node_interlocks` | `interlockRefs` (a string array) |
| `move_to_node` | `entityIds` of the target node (a string array) |
| `add_interlock` | the new interlock row (path `''`) |
| `set_interlock` | `kind` / `text`, or `causeTags` / `finalElementTags` (string arrays) |
| `set_connection` | `connectsTo` (not drawn as a label: connection cards keep their boxes) |
| `unresolved` | nothing |

### Label lines (`changeLines(preview): ChangeLine[]`)

`ChangeLine` is `{ role: 'before' | 'after'; text: string }`.
- **A new row:** one `after` line, `+ ${ref ?? localId ?? id} ${kind ?? ''}`, trimmed. For example, `+ I-10 level interlock`.
- **A removed row:** one `before` line, `− ${id}`.
- **A string array:** one `before` line per removed item and one `after` line per added item.
  - For `interlockRefs` the line is `+ I-10`, with that interlock's `kind` added when the preview carries its row, giving `+ I-10 level interlock`.
  - For other arrays the line names the path: `+ finalElementTags P-14A`.
- **Anything else:** a `before` line `${path}: ${old}` when the old value is not `undefined`, `null` or `''`, then an `after` line `${path}: ${new}`. Strings are shown as they are; other values with `JSON.stringify`.

## Anchor rule: which items a card boxes, and where its label sits

This goes in a new local function `anchorIds(preview)` in `ChangeCard.tsx`. It returns the pipeline ids of entities that have a bbox on page 0, the same filter as `App.tsx:936`.

| Type | Anchor |
|---|---|
| `set_tag`, `set_field`, `add_flag` with `target.entity` | the entity whose `agentId === target.entity` |
| `set_node_value`, `set_node_interlocks`, `add_flag` with `target.node`, `move_to_node` (`value.node`) | the node's own `entityIds` (agent ids), taken from the preview's `after.nodes` row with that `localId` (or `before` when that row is missing), mapped through `agentId` |
| `add_interlock`, `set_interlock` | every entity whose normalised tag is `target.ref`, or a tag in that row's `causeTags` / `finalElementTags` (before and after rows). That covers the drawn `interlock_ref` items (on DG-010, I-10 is drawn 4 times) and the instruments and valves it acts on. Normalise as `normalize_tag` does: upper case, then remove `[\s\-_./\\]`. |
| `set_connection` | unchanged: red removed, blue added, cyan subject (`ChangeCard.tsx:31-35`), no label |
| `unresolved`, or when no anchor is found | fall back to `focusIds` (today's behaviour) |

- Anchors are boxed once each, in cyan (`about`). The red and blue live in the label, so the doubled red-and-blue box on one rectangle goes away.
- The label is one block for the card. It sits just above the top-left corner of the union of the card's boxes, and moves below the top edge when there is no room above it (`top = max(0, …)`). The card zoom already fits that union (`fitAll`), so the label is on screen.
- For an entity change the union is the entity itself; for a node change it is the node.

## Files and functions to change

1. **`src/lib/reviewApi.ts`**
   - Add `PreviewRows { entities; nodes; interlocks: Record<string, unknown>[] }` and `CardPreview { before: PreviewRows; after: PreviewRows }`. `cardPreview` returns `CardPreview`.
   - Next to `FocusItem`, add `ChangeLine { role: 'before' | 'after'; text: string }`.
2. **`src/lib/changeDiff.ts`** (new, about 40 lines): `fieldDiff(preview: CardPreview): FieldChange[]` and `changeLines(preview: CardPreview): ChangeLine[]`, as described above. Add one comment line saying that `fieldDiff` is the shared diff for the JSON panel.
3. **`src/components/ChangeCard.tsx`**
   - Remove the "both roles" branch and the `dataOnly` list.
   - `focusItems(p)`:
     - connection cards: today's `own` and `about`;
     - otherwise `(anchorIds(p) || focusIds).map(id => ({id, role:'about'}))`, falling back to `focusIds` when `anchorIds(p)` is empty.
   - Move the preview fetch from the `useEffect` into the heading's click handler, so the card focuses **once**, after the preview, and the anchor and label are right on the first zoom. A second focus would restart the zoom mid-wheel.
     - **On close:** `onFocus(null, [])`.
     - **On open, card not pending:** `onFocus(itemId, focusItems(null))`.
     - **On open, card pending:** fetch the preview.
       - On success, `setPreview(p)` and then `onFocus(itemId, focusItems(p), changeLines(p))`.
       - On failure, `setError` and then `onFocus(itemId, focusItems(null))`.
     - Guard against a late reply (closed or re-clicked meanwhile) with a `useRef` click counter. This replaces the effect's `cancelled` flag, and avoids the exhaustive-deps warning that `onFocus` in an effect would add.
   - `onFocus` prop type: `(label, items, lines?: ChangeLine[]) => void`.
   - Legend for cards that are not connections: `On the drawing: cyan = the items this change is about. Label: red struck through = before, blue = after.` The connection legend is unchanged. The "It changes data, not the drawing" sentence goes.
4. **`src/components/ChatPanel.tsx:153`**: the same `onFocus` type, with `lines?: ChangeLine[]`.
5. **`src/App.tsx`**, `handleFocusEntities` (`:930-974`):
   - **Signature and caller.**
     - Signature: `(label, items, lines: ChangeLine[] = [], fitAll = true)`.
     - `handleFocusItem` (`:979`) passes `[], false`.
   - **Building the label.** When `lines.length` is not 0, after the box loop, append one `div` with `data-focus-label={label}` to `overlay`. It goes after the boxes, so that `overlay.children[i]` stays index-aligned with `boxed`.
     - The label: `position:absolute; pointer-events:auto` (so its `title` tooltips work inside the `pointer-events:none` overlay); `max-width:360px`; white background; 1px cyan border; `12px` system font.
     - One child `div` per line, with `data-change={role}`. Set `textContent = text` and `title = text`: never `innerHTML`, since the text is model output.
     - Line style: `white-space:nowrap; overflow:hidden; text-overflow:ellipsis`, which truncates long text while `title` keeps the full value.
     - Line colour: `before` is `#c62828` with `text-decoration:line-through`; `after` is `#1f5fd1`. These are darker than the box colours, so 12px text keeps at least 4.5:1 contrast on white.
   - **Positioning.** In `updateOverlay`, after the box loop, place the label in the same page-to-overlay coordinates as the boxes. Use `left` = the union's x, and `top = max(0, y(unionTop) - label.offsetHeight - 4)`. Compute the union's `x` and `y` once, from `boxed`.
   - **Pan and zoom.** The boxes follow pan and zoom because `updateOverlay` runs on the page/container `ResizeObserver`, on container `scroll` and on window `resize` (`:961-966`). The label is positioned in the same function, so it follows the same way. `clearFocus` (`:81-86`) removes the whole overlay, and the label with it.
6. **`e2e/zoom.spec.ts:167`**: the `add_flag` card now draws one cyan box. Change `toHaveCount(2)` to `1`, and the comment to `add_flag: the item boxed once, cyan`. No other zoom change: its preview is a 404, so the spread card falls back to the question's items, as it does today.

Out of scope (skipped): labels on connection cards; mapping agent ids to tags inside `move_to_node` lines; any change to `pipelineIds` on the server.

## Test-first steps

The review spec runs as before (`.superpowers/sdd/2026-12-01-phase1-question-quality/review-ui-a.md`, "Runs"):
- Use a temporary copy of `e2e/zoom.config.ts` saved as `e2e/review.config.ts`, with `testMatch: 'review.spec.ts'`. Keep the same `baseURL` 127.0.0.1:5173, `reuseExistingServer: true`, and every `/agent` call mocked in the browser.
- Delete the temporary config when done.
- Never use `playwright.config.ts`: it starts a real agent on 4002 with `reuseExistingServer: false`.

1. **Mock the preview.** In `e2e/review.spec.ts`, give `openMockedReview` a 5th optional parameter `preview?: object`. Serve it with `if (preview && u.pathname.endsWith('/preview')) return route.fulfill({json: preview})`, placed before the 404. Existing callers are unchanged.
2. **Add two tests** after `a data-only card boxes its items cyan`. Use the existing `cardOf`, `entities`, `entity`, `reviewState` and `overlayBoxes`.
   - **`a field change card boxes its item once and labels the old and new value`**
     - The card is `cardOf('f1', 'set_field', {field: 'description', value: LONG}, {pipelineIds: ['p0-h1']})`. `LONG` is a sentence of more than 120 characters.
     - The preview is `{before: {entities: [{id: 'e1', tag: 'T1', description: 'Nozzle'}], nodes: [], interlocks: []}, after: {entities: [{id: 'e1', tag: 'T1', description: LONG}], nodes: [], interlocks: []}}`.
     - Wait for the sheet as the other tests do, then click `/set field/`.
     - Expect `overlayBoxes` to have count 1, and `[data-focus-entity="p0-h1"]` to have `data-role` `about`.
     - Expect `[data-focus-label] [data-change="before"]` to have text `description: Nozzle`, CSS `text-decoration-line` `line-through` and colour `rgb(198, 40, 40)`.
     - Expect `[data-focus-label] [data-change="after"]` to have colour `rgb(31, 95, 209)` and `title` `description: ${LONG}`.
     - Expect the text `Label: red struck through = before, blue = after.` to be visible.
     - Today it fails: the item gets 2 boxes (`before` and `after`), and there is no label.
   - **`a node card boxes the node's own items and labels the added interlock`**
     - Use entities `[...entities, entity(3, 'e3')]`. The card's default `pipelineIds` `['p0-h1', 'p0-h2']` stand in for the question's items.
     - The card is `cardOf('n1', 'set_node_interlocks', {add: ['I-10'], remove: []}, {change: {id: 'n1', itemId: 'D1', type: 'set_node_interlocks', target: {node: 'N2'}, value: {add: ['I-10'], remove: []}}})`.
     - The preview is `{before: {entities: [], nodes: [{localId: 'N2', entityIds: ['e3'], interlockRefs: []}], interlocks: [{ref: 'I-10', kind: 'level interlock'}]}, after: {…the same, with interlockRefs: ['I-10']}}`.
     - Click `/set node interlocks/`.
     - Expect `overlayBoxes` to have count 1, and `[data-focus-entity="p0-h3"]` to be attached.
     - Expect `[data-focus-label] [data-change="after"]` to have exact text `+ I-10 level interlock`, and `[data-focus-label] [data-change="before"]` to have count 0.
     - Today it fails: there are 2 cyan boxes, on p0-h1 and p0-h2, and no label.
3. **RED.** Run `npx playwright test --config e2e/review.config.ts --grep "labels the"` and expect **2 failed**, for the reasons above. Record the output.
4. **Implement.** Make changes 1 to 6.
5. **GREEN.** Run the checks below.

## Verification

| Command | Expected |
|---|---|
| `npm run build` | passes (only the existing chunk-size notice) |
| `npm run lint` | 0 errors, the same 2 existing warnings (`ChatPanel.tsx` only-export-components, `App.tsx` exhaustive-deps) |
| `npx playwright test --config e2e/review.config.ts` (temporary config, deleted afterwards) | 11 passed: the 9 existing tests and the 2 new ones. The first test's `{tag:'OLD'}` preview gives no label, so `getByText('OLD')` stays unique. The data-only test still sees its 2 cyan fallback boxes and its legend prefix. |
| `npx playwright test --config e2e/zoom.config.ts` | 2 passed, with the line 167 change. This config reuses a vite already on 127.0.0.1:5173 and only reads from it. |

Hand check, left to the user, in Chrome on DG-010:
- Open the H18 `set_field tank-e11` card. Expect one cyan box on N3, with a red struck `description: …` line above a blue one.
- Open an H6 `set_node_interlocks N3` card. Expect N3's own items boxed and the label `+ I-10`.
- Pan and zoom: the label follows.
- Close the card: the label goes.
