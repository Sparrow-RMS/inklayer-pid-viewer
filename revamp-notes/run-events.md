# Pipeline run events (item f data rules)

Read from code and recorded data only; no run was started. Fixture: `e2e/fixtures/run-events.json` = the events of recorded job `pid-sample-8c299cdeb0b7` (pid-sample.pdf), rebuilt from its step artifacts (`data/jobs/tenants/*/pid-sample-8c299cdeb0b7/step1-raw.json, step1.json, step1-network.json, step2.json, step1b-sheet.json, step3.json`) through the real `describe_progress`. Not recorded and so not in the fixture: timestamps, the live order of tile lines (concurrent; plan order used), `queued`, chunk lines (not on this path).

## Where the stream is made and read

| Part | File:line |
|---|---|
| Graph emits `custom` events `{step, phase, ...}` | `agent/src/hazop_agent/graph/nodes.py:52-57` (`_progress`), emitters listed below |
| One text line per event (`describe_progress`), plus failure dedupe | `agent/src/hazop_agent/cli.py:136-166`, `server.py:233-246` |
| `step` events from `step_status` (sent AFTER a step finished) | `server.py:243-246`, `graph/nodes.py:167`, `:276` (network) |
| `run`, `error`, `result` events | `server.py:228`, `:250/:256`, `:269-281` |
| `queued`, `started` events (a run in the queue), replay log | `run_queue.py:141`, `:275`, `RunLog` `:64` |
| Empty heartbeat line every 15 s | `streaming.py` (client skips empty lines: `runPipeline.ts:61`) |
| Client NDJSON parse, reconnect + replay from `/agent/runs/{id}/events` | `src/lib/runPipeline.ts:51-120` |
| Client reduction into `PipelineRun {lines, steps}` (fresh run / followed run) | `src/App.tsx:824-850`, `:1494-1500` |
| Dialog: stage list from `steps`, `[tag]` split of the string, percent | `PipelineRunDialog.tsx:42-49, 61-68, 99-103` |
| Chat "Node-rule checks: N errors, M warnings" (reopen) / full validation text (after run) | `App.tsx:797`, `runPipeline.ts:149-161` |

The client keeps only the message STRING of `progress` events; no time is stored. Model + parser: `src/lib/runModel.ts` (regexes mirror `describe_progress`).

## Event types

| type | Source | Example (fixture / real) |
|---|---|---|
| `queued` | run_queue.py:141 | `{"type":"queued","runId":"..","jobId":"..","ahead":1}` (shape from the e2e mock, `e2e/mockAgent.ts:177`; not in the recorded fixture) |
| `started` | run_queue.py:275 | `{"type":"started","runId":"cd45cb5d4657439db1559b14df816d2e"}` |
| `run` | server.py:228 | `{"type":"run","jobId":"pid-sample-8c299cdeb0b7","cached":false}` |
| `progress` step1 page | step1/extract.py:134 | `[step1] page 0: 6 tiles, 59 text items, 101 vector segments` |
| `progress` tile | step1/extract.py:151 | `  p0-tile-0-0: 16 entities` |
| `progress` tile failed | step1/extract.py:155 (+`page-meta-failed` :145) | `  ! Step 1: some parts of the drawing could not be read. <error>` (e2e/pipelineError.spec.ts:8), once per step |
| `progress` step2 | step2/classify.py:66, :81 | `[step2] page 0: classifying 31 entities` / `  -> 10 processes proposed` |
| `progress` sheet | sheet/extract.py:49, :66 | `[sheet] page 0: reading the C&E table; 0 red strokes, 0 red text runs` / `  -> 0 C&E rows` |
| `progress` step3 | step3/build.py:115, :130, :137 | `[step3] page 0: building nodes from 10 processes and 0 C&E rows` / `  -> 3 nodes proposed, 0 validation errors` (+ ` — repairing`) / `  -> N nodes after repair` |
| `progress` consolidate | step3/consolidate.py:58, :67, :86 | `[consolidate] page 0: N nodes -> scoring M pairs` / `[consolidate] page 0: already <= T nodes` / `  chunk 0: K answers` (shape from code, not recorded) |
| `progress` network | none | the pipe tracing emits NO progress line (nodes.py:252-282); only its `step` event |
| `step` | server.py:246 | `{"type":"step","step":"step1","status":"computed"}`; status `computed`/`replayed`/`cached`; steps `step1, network, step2, sheet, step3, consolidate` |
| `result` | server.py:269 | `jobId, threadId, fileName, consolidated, document, validation[{pageIndex,counts{error,warning,info},findings}], summaries, issues` (fixture trims `document` and `findings`) |
| `error` | server.py:250, :256, run_queue.py:163/:279/:284 | `{"type":"error","message":"..."}` (public text) |

`summaries` is in the stream but the TS type `PipelineEvent` (runPipeline.ts:34) does not declare it and no client code reads it today. Fixture values: `step1 {entities:37}`, `network {spans:6,pipes:4,spansWithFlow:0}`, `step2 {processes:10}`, `sheet {interlocks:0}`, `step3 {nodes:3,errors:0,warnings:12}` (consolidate: `{nodes, targetMaxNodes, forcedMerges}`).

Not part of this card: the harness stream (`harnessApi.ts`: `step/zoom/progress{elapsedS,costUsd}/result/error/cancelled`), 3D plant stream (`plant3dApi.ts`), chat stream.

## Field -> source -> shown / hidden

"Live" = while the run goes; "final" = from the `result` event. Counters match the chat when they use the final source. Caveats are real data, not guesses.

| Card field | Source (file:line) | Live? | Shown? |
|---|---|---|---|
| Pages | count of `[step1] page N:` lines (step1/extract.py:134). Total page count not streamed (only `summaries.step1.pages`, final) | live | shown (count seen); hide until first page line |
| Tiles read / of | tile lines (extract.py:151) / `tiles` on the page line (:134) | live | shown |
| Text items | page line `text items` (:134), sum over pages | live | shown |
| Vector segments | page line `vector segments` (:134), sum over pages | live | shown |
| Entities | live: sum of tile lines (67 in the fixture: tile overlaps are counted twice). Final: `summaries.step1.entities` (37 in the fixture) | live + final | shown; MUST switch to the final value at the result (they differ: 67 vs 37). The model sets `entitiesFinal`; show "so far" until then |
| Tile map (id -> entities) | tile lines (extract.py:151). Tile box (row, col) = parsed from the id `p0-tile-R-C`; real boxes are in the page plan, not streamed | live | shown (grid from id) |
| Lines traced | `summaries.network.pipes` (graph/nodes.py:277, network.py:1003); no live line | final only | shown at the result, hidden before |
| Pipe runs drawing in as traced | not streamed (tracing emits nothing; geometry only in `step1-network.json`) | no | HIDDEN (request below) |
| Processes | live: `-> N processes proposed` per page (step2/classify.py:81, sum). Final `summaries.step2.processes` | live + final | shown |
| C&E rows | `-> N C&E rows` (sheet/extract.py:66); final `summaries.sheet.interlocks` | live + final | shown (not in the spec's counter list; optional) |
| Nodes | `-> N nodes proposed` (build.py:130) has no page id and a later `after repair` line replaces it, so it cannot be summed safely. Final: `summaries.step3.nodes` (or `consolidate.nodes` if `consolidated`) | final only | shown at the result; node boundaries on the map need the node boxes from `result.document` |
| Warnings | node-rule checks only: `result.validation[].counts.warning` (the chat's "M warnings", App.tsx:797). Missing field -> undefined -> no tile | final only | shown only when the result carries it; the `! ...` failure lines and `error` go to the Warnings tab (`summary.warnings`) and are not counted as "warnings" |
| Errors (node rules) | `result.validation[].counts.error`; live only as `N validation errors` in the nodes-proposed line | final | optional |
| Per-stage duration | client arrival time of the first line of a stage -> arrival of its `step` event; a step with no lines (network, cached) is timed from the end of the previous step | derived | shown. Caveat: after a reload `followRun` replays all old events at once, so their times collapse (request below) |
| Elapsed | client `startedAt` (App.tsx:834) / `finishedAt` | live | shown |
| Progress 5 segments / % | `step` events (done stages / stages in scope); consolidate only when `consolidating` | live | shown (stage-based, not time-based) |
| Time left | not streamed | no | HIDDEN |
| Stage status chip, "reused" | `step` event status (`computed` vs `replayed`/`cached`) | live | shown |
| Queue position | `queued.ahead` | live | shown (existing) |
| Engine version, rule set, junctions, traced length | not streamed | no | HIDDEN |
| Cancel run | backend cannot stop a started run (`server.py:180-183`, only queued runs); a client abort only stops listening | no | do NOT show a working Cancel for a started run; "Cancel run" there = stop following, label it so, or hide it (open question) |

## Wanted event shapes (requests; nothing invented in the model)

Each would let a hidden item show. Today none exists.

1. Time on every event: `{"t": <ms since the run started>}` added in `RunLog.add` (run_queue.py:70). Fixes durations after a reload/replay and lets the card show real stage times. (Today the client stamps arrival.)
2. Page id on the nodes lines and a structured payload next to the text: `{"type":"progress","message":"...","data":{"step":"step3","phase":"nodes-proposed","pageIndex":0,"nodes":3,"errors":0}}` (the dict `describe_progress` already receives, server.py:240). Removes the text parsing and makes live "nodes" summable per page.
3. Page and tile geometry: on the step1 page event `{"pageIndex":0,"tiles":[{"id":"p0-tile-0-0","region":{x,y,width,height}}]}` (it is in `plan.tiles`, step1/extract.py:132) so the map draws real tile boxes.
4. Pipe tracing: `{"type":"progress","data":{"step":"network","phase":"page-done","pageIndex":0,"pipes":4,"spans":6}}` and optionally the traced paths (normalised polylines) so pipes can draw in.
5. Nodes: `{"phase":"nodes-proposed", "nodes":[{"id","label","bbox"}]}` (or send boxes in the existing `result.document`, which already has them) so boundaries can show on the map before the result.
6. Time left: an estimate field only if the backend can compute one, e.g. `{"type":"eta","remainingS":N}`. Otherwise stays hidden.
7. Cancel for a started run: `DELETE /agent/runs/{runId}` on a started run (today 404, server.py:183) with a `cancelled` end event.
8. Declare `summaries` in `PipelineEvent` (runPipeline.ts:34) so the client may read it with a type.

## Where the dialog should call the module (PipelineRunDialog.tsx / App.tsx, not edited here)

- State: replace `PipelineRun.lines: string[]` + `steps` by `events: RunEvent[]` (keep `lines` until the dialog is swapped).
- `App.tsx:835-840` and `:1497-1498`: in the existing `progress`/`step` branches (and in `error`, `result`, `queued`, `started`, `run`) call `const ev = parseRunEvent(event, Date.now())` and `updateRun(r => ({ events: [...r.events, ev] }))` when `ev` is non-null. The `result` branch must also append (it carries the final counters; today only `outcome.result` is kept).
- New card: `const s = summarize(run.events, run.consolidating)` once per render; stage list = `s.stages` (hide `consolidate` unless `run.consolidating`; `durationMs`, `reused`, `status`), counters = `s.counters` (render a tile only when the value is not `undefined`; entities shows "so far" while `!entitiesFinal`), map = `s.tileMap`, Warnings tab = `s.warnings`, log tab = `run.events` (`time`, `tag`, `text`, `warn`). Phase/chip may still come from `run.phase`; `s.phase` is the stream's own view.
- Copy log: `events.map(e => `${hh:mm:ss(e.time)} ${e.tag} ${e.text}`).join('\n')`; texts are the same strings the log already shows (no tokens in the stream).
- A reloaded/followed run replays old events instantly: durations of those stages read ~0 until request 1 lands. Hide per-stage durations when `run.followed`.

## Observed live Workflow run (2026-12-16, hand-test Part B, run by the agent in Chrome)

Drawing: `pid-sample.pdf` plus one comment line (new hash, so not cached), admin account, mock-free local agent. 2:48 from Run to Done, 182 one-second samples recorded. The first attempt with the unmodified file was a cache replay (finished in seconds), so it showed no live card.

- Card: opens at once, no Paid chip, no Cancel at any time, progress 0/20/40/60/80/100 % in five segments, chip Running -> Done. Close minimises; the toolbar button read "Running… view progress" and reopened the card on the live state.
- Tiles lit one by one (6 of 6); Entities showed "so far" 17 -> 64 live and 35 at the end (the live sum counts tile overlaps twice, as noted above). Final tiles: Pages 1, Tiles 6 of 6, Text items 59, Vector segments 101, Entities 35, Lines traced 4, Processes 9, Nodes 3, Warnings 14. Chat after the run: 3 node cards, "14 warnings, 1 note": the tile, the Warnings tab and the report agree.
- The drawing thumbnail (new) shows under the map. The activity log had 20 lines, none with tokens or keys.
- No Reasoning card appeared in the chat at any sample.
- Drawing: the zoom label stayed "Custom view · 1.0×" and scroll stayed 0-3 px, but the page width changed 923 -> 1017 px at the start of the last stage (122 s) and 1017 -> 1002 -> 950 px when the nodes were painted (175-177 s). Cause not found (probably the viewer's own refit when the page is rebuilt for painting); nothing in the run code zooms.
- Stale tooltip: the "Run HAZOP pipeline" tooltip stayed on screen over the card after the click (it was hovered when the card opened). Cosmetic; to fix: hide tooltips when a dialog opens.
- Not checked: Copy log button press, chat tab switching and dock collapse during the run, a Failed run, reload during the run.
