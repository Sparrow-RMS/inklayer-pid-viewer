# Live harness view: numbered Thinking headings and zoom bubbles

Planned 2026-12-11 (planner-opus), decisions by the user the same day. Roadmap item: `docs/ROADMAP.md` R2 2.2a. Branch `feat/bots-harness`.

## Decisions (user, 2026-12-11)
1. **One zoom bubble per region, updated in place** (not one per zoom). Each bubble lists that region's zooms (thumbnail, coordinates, dpi, "Show on drawing"). Zooms with no region go in one "the drawing" bubble.
2. **Every agent text message becomes a chat bubble** (about 9 per run), titled by its heading with the full text folded under it. Reasoning summaries stay in the accordion only.
3. **Headings are numbered:** "1. Checking the pump discharge header", counted in the order they appear. About 20 per run is enough for now.
4. **The raw `tool: ...` progress lines leave the accordion.** Elapsed time and cost stay in the summary line.
5. **The saved-run view (opening an old run and seeing its accordion and zooms) is the next iteration.** Live stream only now.
6. **Tie a zoom to a node later** (live runs have no nodes yet); for now to the region.
7. **First paid test: HSD** (the page is rotated 270 degrees, so it also checks the dashed box lines up with the crop).
8. **"Create a key": B first** (record the paid run as an e2e fixture, kept out of git, it holds client content), then A (a questions answer key).

## What the traces hold (evidence, 6 real runs; nothing about a client drawing may go into tests or commits)
- `trace/events.jsonl` line: `{t, namespace, node:'model'|'tools', message:{type:'ai'|'tool', data}}`. AI `data.content` is a list of blocks (`function_call`, `reasoning`, `text`); `data.tool_calls` is set.
- Reasoning summaries are already requested (`harness/__main__.py:141`, `summary:'auto'`) but only 2-4 per run come back, as `**Bold title**\n\nbody`. Raw reasoning is always empty. The agent's own `text` blocks (8-10 per run) are the richer source.
- `render.py` calls: `render\.py\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)((?:\s+--\w+\s+\S+)*)`; 41 of 179 commands chain several with `;`; paths use `\` or `/`; numbers can start with a dot. The execute result `"scratch/x.png: 1600x1132px at 34 dpi (...)"` proves the PNG exists and gives the real dpi.
- Region boxes come from `task` descriptions: `^Region\s+([\w-]+)[\s,:]*(?:box\s*)?[\[(]?\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)`.
- Crops live in `<data>/jobs/harness-runs/<key>/runs/<stamp>/scratch/*.png` and are never deleted.

## Event contract (backend -> client), additive; `progress`, `started`, `result`, `error` unchanged
```
{type:'step', id, heading, text /*cap 4000*/, source:'reasoning'|'text'|'region', agent:'main'|<region>|'sub-agent', notable:boolean /*source=='text'*/, box?:[x0,y0,x1,y1], elapsedS}
{type:'zoom', id, box:[x0,y0,x1,y1] /*clamped 0..1, x1>x0, y1>y0*/, dpi, image:string|null /*basename in scratch matching ^[\w.-]+\.png$*/, label, region:string|null, agent, elapsedS}
```
Headings: reasoning = the bold title (body is the text); text block = first sentence, markdown stripped, cut at 80 chars (text = whole message); `task` = "Region <name> started" (text = the task description). A zoom is emitted when the execute RESULT arrives and contains `<out>:`; a zoom's region is the region box that contains its centre. Routes: `GET /agent/harness/runs/{runId}/files/{name}` (PNG only, any signed-in user), `GET /agent/harness/runs/{runId}/trace` -> `{events}` (re-parse of events.jsonl, 404 when the run has no recorded runDir).

## Steps (each shipped on its own)
**B1 backend** (`agent/src/hazop_agent/harness_runner.py`): class `TraceEvents` beside `describe_event` (keep `describe_event`); `_watch` records `st['runDir']` and feeds a parser per run into `st['events']` (excluded from `_save`); `_stream` flushes new events each tick and all remaining events BEFORE `result`/`error`; `_load(run_id)`; the two routes (file route: name regex, runDir must resolve inside `jobs_root()/'harness-runs'`, file must be a direct child of `<run>/scratch`, `FileResponse` image/png with `X-Content-Type-Options: nosniff`); `agent/tests/fixtures/fake_harness.py` copies `scratch` when present. Tests with SYNTHETIC jsonl lines shaped like the real ones (3 region formats, chained renders, a render with no out in the result, a box with x1<x0, ls and read_file giving nothing), stream order test, file route tests (200; 404 for traversal, non-png, runDir outside harness-runs; member allowed), trace route test.
**C1 client API** (`src/lib/harnessApi.ts`): `HarnessStep`, `HarnessZoom` in the event union; `getHarnessTrace(runId)`; `harnessImage(runId, name)` (agentFetch, then a blob URL forced to image/png; revoke on unmount).
**C2 accordion** (`ChatPanel.tsx` kind 'thinking' -> `{steps:{id,n,heading,text}[], latest?, done, summary?}`; `ChatPanel.css`; `App.tsx handleRunHarness`): outer `<details class="chat-thinking">` (summary: "Thinking · <latest heading>" / "Starting the harness run..." / final summary); inside `<ol>` of `<li><details><summary>{n}. {heading}</summary><p>{text}</p></details></li>`; plain text only, never HTML; autoscroll only when the user is within ~80 px of the bottom; `progress` only counts steps and updates elapsed and cost; `step` appends (cap 300); a notable step also adds one text bubble (`display` = heading).
**C3 zoom bubbles and overlay** (`ChatMessage` kind 'zoom' keyed by region, updated in place as zooms arrive; `src/lib/drawingFocus.ts`): a bubble "Zoomed into <region>" listing its zooms (thumbnail max-height ~140 px, `alt="Crop <label>"`, coordinates, dpi) with a "Show on drawing" `ds-btn` (not role gated). `showZoomBox(box,label)`: `clearFocus(); zoomViewerTo(box,0); outlineBox(box,0,'2px dashed var(--ds-accent)',label)`, no timer, `dataset.focusOverlay='zoom'`, DOM overlay (not a Konva annotation: no syncCanvas, PDF export or comments involvement). Pull flashNode's overlay body into `outlineBox`.
**C4 tests** (frontend, `e2e/mockAgent.ts` answers `/files/` with a 1x1 PNG and `/trace`; `e2e/harnessThinking.spec.ts` rewritten): one accordion, headings numbered and listed with the text hidden until clicked, no `tool:` lines, summary shows the latest heading, a notable step gives one bubble, zooms of one region share one bubble that grows, "Show on drawing" gives `[data-focus-overlay="zoom"]` with a dashed border, a progress-only stream gives no bubble and still ends "Worked for ..., n steps".
**Later:** reattach after a reload rebuilds the accordion from `/trace`; saved-run view; tie a zoom to its step3 node.

## Locked, must not change
Dock layout (`e2e/toolbar.spec.ts`), comment UI (`WorksheetComments`), PDF match flow (`matchSavedJob`, `restoreHarnessJob`, content key, toast). Only `handleRunHarness` (and later `reattachHarness`) change in `App.tsx`.

## Cost and risks
No new model calls and no prompt change: a paid run costs what it did ($1.24-2.04, 10-16 min, cap $2.50 and 15 min), harness baselines stay valid. Risks: 20-36 zooms per run (one bubble per region keeps the chat short; blob URLs must be revoked); runs from before this change have no `runDir` (trace/files 404); the user's agent on :4002 must be restarted for backend changes; do not stop the user's servers (the e2e:ui config has run fine next to them).

## Paid verification (after the steps)
One paid HSD harness run as admin: accordion collapsed with a growing numbered list, no bubbles for ls/read_file/probes, one zoom bubble per region with thumbnails, "Show on drawing" dashed box over the same area as the crop (check the 270 degree rotation), text bubbles for region reports and the final summary, ends "Worked for ..., $...". Then record the run as a fixture (B), draft the questions key (A), then the full flow (answer, Send, Changes, accept/reject/undo, worksheet rows); `scenarios.spec` must be ported to the bots shell first.
