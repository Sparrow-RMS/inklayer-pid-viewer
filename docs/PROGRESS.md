# Step 1 extraction: harness vs baseline, progress log

Status as of 2026-11-24. The goal: find out whether an agentic harness (LangChain Deep Agents in a
sandbox, splitting the sheet into regions handled by parallel sub-agents) extracts P&ID items and
their pipe connections better than the live pipeline's step 1, and at what cost. The problem
statement is in [extraction-harness-problem.md](extraction-harness-problem.md).

## Answer keys (hand-checked, reviewed by the user)

All under `data/eval/<sheet>/` (git-ignored): `lines.csv`, `instruments.csv`, `equipment.csv`,
`drawing.pdf`, `review.html` (built by `build_review.py`).

| Sheet | Folder | Key size | What makes it hard |
|---|---|---|---|
| DG-010 | `HW037-350-E-PR-DG-010/` | 21 lines, 21 instruments, 13 interlocks, 8 equipment; 24 scored line ends | Text layer present |
| DG-004 TK-01 crop | `HW037-350-E-PR-DG-004/tk01/` | 6 lines, 24 instruments, 8 interlocks, 3 equipment; 6 line ends | One tank, cropped from DG-004 (`make_crop.py`) |
| DG-004 full | `HW037-350-E-PR-DG-004/` | 35 lines, 120 instruments, 40 interlocks, 13 equipment; 38 line ends | Five tanks, ~1150 text runs; key built in parts 1-5 (one per tank) |
| HSD P&ID 01 | `HSD-PID-01/` | 17 numbered + 6 unnumbered lines, 4 instruments, 6 equipment; 12 line ends | No text layer for tags; 13 lines share the number `HSDS-AF-50`; page rotated 270° |

Reviewer decisions are recorded in each row's `notes` column ("confirmed by reviewer <date>").
Open items left in the keys: DG-004 I-04 is ambiguous (needs the C&E); DG-004 part 6 (shared
headers) is not keyed.

## Methods compared

- **Baseline pipeline**: the live step 1 (`agent/src/hazop_agent/pipeline/step1/`). It splits the page into fixed tiles, makes one model call per tile and one for the whole page, then merges entities by tag. It runs through `data/eval/run_step1.py` (ingest, extract, trace only) with the CLI defaults. The model is chosen with `PIPELINE_MODEL`.
- **Harness B**: `python -m hazop_agent.harness <pdf> --variant B --model gpt-6.2-sol`. The agent renders and zooms into the drawing and writes its own scripts. Per `TASK.md`, it plans regions and runs one sub-agent per region in parallel, then joins their output and checks it with `kit/check.py`. The output is assembled into the same step 1 artifact the pipeline produces.
- **Harness A**: Harness B plus the pipeline's vector segments and traced network as inputs. Tried once, with gpt-6-luna only.

Prices used (per 1M tokens, input / cached / output):

| Model | Input | Cached | Output | Note |
|---|---|---|---|---|
| gpt-5.6-sol | $4 | $0.40 | $20 | |
| gpt-6.2-sol | $2 | $0.10 | $10 | Harness also pays $2.50 per 1M for cache writes |
| gpt-6-luna | $0.10 | $0.01 | $0.50 | |

How time is measured:
- Baseline: wall time of ingest + extract + trace.
- Harness: the whole agent run.

## Results

**Scoring.** Each cell is key rows found / key rows, scored by `data/eval/score_step1.py`.
- **Connections:** numbered line ends that reach the right tank, pump or line through the extracted connections, within 8 hops. The path may not pass through another key line or key equipment item.
- **Extras:** items extracted in a scored category that are not in the key.

| Sheet | Method | Model | Run | Lines | Instruments | Interlocks | Equipment | Connections | Extras | Cost | Time (min) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| DG-010 | Baseline | gpt-5.6-sol | | 21/21 | 21/21 | 7/13 | 8/8 | 23/24 | 5 | $1.15 | 1.6 |
| DG-010 | Baseline | gpt-6.2-sol | | 19/21 | 21/21 | 7/13 | 8/8 | 16/24 | 7 | $0.63 | 3.5 |
| DG-010 | Harness A | gpt-6-luna | A-20261123T055458Z | 21/21 | 21/21 | 0/13 | 6/8 | 14/24 | 14 | $0.06 | 10.2 |
| DG-010 | Harness B | gpt-6-luna | B-20261123T054440Z | 21/21 | 21/21 | 13/13 | 8/8 | 18/24 | 0 | $0.03 | 4.6 |
| DG-010 | Harness B | gpt-6.2-sol | B-20261123T061238Z | 21/21 | 21/21 | 13/13 | 8/8 | 24/24 | 5 | $0.53* | 10.4 |
| DG-010 | Harness B | gpt-6.2-sol | B-20261123T063643Z | 21/21 | 21/21 | 13/13 | 8/8 | 24/24 | 4 | $1.31 | 13.4 |
| DG-010 | Harness B | gpt-6.2-sol | B-20261123T063659Z | 21/21 | 21/21 | 13/13 | 8/8 | 24/24 | 5 | $0.99 | 7.3 |
| DG-010 | Harness B + nodes | gpt-6.2-sol | B-20261124T080430Z | 21/21 | 21/21 | 13/13 | 8/8 | 23/24 | 6 | $2.33 | 12.6 |
| DG-004 TK-01 | Baseline | gpt-5.6-sol | | 5/6 | 20/24 | 8/8 | 3/3 | 4/6 | 17 | $1.42 | 2.7 |
| DG-004 TK-01 | Baseline | gpt-6.2-sol | | 5/6 | 20/24 | 8/8 | 3/3 | 4/6 | 10 | $0.80 | 4.1 |
| DG-004 TK-01 | Harness B | gpt-6.2-sol | B-20261123T081138Z | 6/6 | 24/24 | 8/8 | 3/3 | 6/6 | 11 | $0.81 | 10.5 |
| DG-004 full | Baseline | gpt-5.6-sol | | 35/35 | 100/120 | 40/40 | 13/13 | 31/38 | 1 | $2.00 | 2.8 |
| DG-004 full | Baseline | gpt-6.2-sol | | 28/35 | 110/120 | 40/40 | 11/13 | 16/38 | 5 | $0.81 | 50.2** |
| DG-004 full | Harness B | gpt-6.2-sol | B-20261123T100510Z | 35/35 | 120/120 | 40/40 | 13/13 | 36/38 | 7 | $2.53 | 17.0 |
| HSD P&ID 01 | Baseline | gpt-5.6-sol | | 1/17 | 3/4 | – | 5/6 | 0/12 | 4 | $0.74 | 1.2 |
| HSD P&ID 01 | Baseline | gpt-6.2-sol | | 1/17 | 3/4 | – | 5/6 | 0/12 | 1 | $0.39 | 2.2 |
| HSD P&ID 01 | Harness B | gpt-6.2-sol | B-20261124T045001Z | 17/17 | 4/4 | – | 5/6 | 11/12 | 1 | $1.48 | 7.6 |

\* Cost too low: this run predates the fix that counts sub-agent tokens.
\** Incomplete: 2 of 6 tiles timed out at the SDK's 10-minute call limit. A rerun with
`PIPELINE_TIMEOUT=1800` was stopped after 35 minutes with the same two dense tiles unfinished.

The page `data/eval/summary/summary.html` shows the same data (rebuild with `summary.py`). The
per-sheet side-by-side pages are `compare.html` in each sheet folder, and `HSD-PID-01/compare/compare.html`
for HSD.

## Findings

1. **The harness with gpt-6.2-sol is the most accurate method on every sheet.**
   - It found every tagged item on DG-010, the TK-01 crop and the full DG-004.
   - Connections: 24/24, 6/6, 36/38 and 11/12.
   - Its cost is close to the gpt-5.6-sol baseline: $0.81 vs $1.42 on the TK-01 crop, $2.53 vs $2.00 on DG-004 full, $1.48 vs $0.74 on HSD.
   - It is 3-6× slower: 7-17 minutes against 1-3 minutes.
2. **Parallel region sub-agents work.** On DG-004 full the harness ran 5 region sub-agents plus a join. On HSD it ran 6 regions, all finished within 4.4 minutes, and the whole run took 7.6 minutes.
3. **The baseline's merge-by-tag is its biggest weakness.** Items drawn twice with the same tag (field bubble plus DCS box), and lines that share one number, are merged into one entity.
   - On HSD it collapsed all 13 `HSDS-AF-50` lines into one entity with 20 routes. The result was 1/17 lines and 0/12 connections with either model.
   - This also accounts for most of its 20 missed instruments on DG-004 full.
4. **gpt-6.2-sol does not help the baseline.**
   - About half the cost, but slower and never more accurate.
   - DG-010 dropped from 23/24 to 16/24 connections.
   - On dense DG-004 tiles (about 170-190 items per call), single calls ran past 10 and then past 35 minutes. The baseline's one-big-call-per-tile design needs a fast model.
5. **gpt-6-luna is cheap ($0.03-0.06) but misses connections** (14-18 of 24 on DG-010). Harness A (vectors plus network as input) did worse than B.
6. **Remaining harness misses.**
   - DG-004: two leak-detection pipes are not linked to TK-02 and TK-05.
   - HSD: the tanker hose connection (E6) is typed as a fitting or connector rather than equipment, which also loses the L1 connection. It also labelled the unnumbered LP discharge header (L7) as `HSDS-AF-50`; the reviewer confirmed that header has no label.
   - The harness over-reports schematic glyphs, such as the spray marks on DG-004.

## HAZOP nodes in the same harness run (2026-11-24)

One run now also writes the interlock table and the HAZOP nodes (step 3), so the pipeline's step 2,
sheet and step 3 calls are not needed after a harness run.

**How it runs:**
- One message starts every sub-agent in parallel: one per region, plus a table sub-agent for the
  C&E / interlock table, the general notes and the title block. Each region sub-agent also drafts
  a `nodeCandidate` for its unit: operation, equipment, loops, relief and hand-over points.
- Deep Agents sub-agents cannot wait for each other. So the main agent waits for all of them,
  then:
  1. joins the regions and writes `output/entities.json`, so step 1 is scored even if time runs out;
  2. builds `output/nodes.json` with the interlock table in hand;
  3. runs `kit\check_nodes.py` and fixes its errors.
- `kit\check_nodes.py` runs the pipeline's own Step 7 checks (`rules.validate`). It assembles the
  agent's files with the pipeline's free halves (sheet `assemble_page`, step 3 `assemble_page`),
  in the host Python, since the sandbox venv has no pipeline.
- The harness writes `sheet.json` and `step3.json` beside `step1.json`, the same shapes the
  pipeline writes.

**Node answer key:** `data/eval/HW037-350-E-PR-DG-010/nodes.csv`, shown in that folder's
`review.html` (HAZOP nodes section).
- It has 5 nodes: N1 the Collection Pit; N2a PIT-01 (receive and hold); N2b the P-13A/B transfer
  (with the storm branch); N3 TK-06; N4 P-14A/B with tanker loading and recycle.
- **Node decisions confirmed by the reviewer on 2026-11-24** (recorded in `nodes_decisions.json` and
  on the review page):
  - D1: split the pit from P-13;
  - D2: the Collection Pit stays its own node. Only the dyke drains pass through it, and it has its
    own storm-or-OWS outlet (G6, Note 12);
  - D3: loading and recycle stay with P-14 as a valve lineup on one header. The N4 worksheet must
    cover tanker overfill, static/earthing and hose failure or drive-away;
  - D4: I-10 and I-12 are unscored (`?`), since the sheet doesn't define them;
  - D5: N4 owns I-11, scored on the Note 8 action only (tanker earthing permissive via ES-09).
  N3 and the member lists were not part of that review.
- The sheet never defines I-10, I-11 or I-12; only Note 8 (tanker earthing permissive) defines an
  interlock.
- Reviewer's suggestion, not applied: tighten rule O4 in `node_rules.md` to "a different destination
  with its own hold-up or equipment". As written, O4 makes a header "with its own routing valves,
  interlocks or misrouting hazards" its own node, which is what led the harness to split the
  distribution header.
- Scored by `data/eval/score_nodes.py`:
  - key nodes are paired with predicted nodes by Jaccard over the key items step 1 found;
  - placement = found key items in their key node's pair;
  - interlock refs marked `?` are not scored;
  - unnumbered lines are not scored.
- The key's own nodes, put on run B-20261123T063659Z's entities, score 63/63 and 1/1 interlocks. The
  only rule error is V1-orphan: the key lists no valves or connectors.

**First run, B-20261124T080430Z (gpt-6.2-sol, 25 min limit):**
- It finished in 12.6 min for $2.33.
- The 5 region sub-agents and the table sub-agent all started in one message, at 47 s. Every
  region wrote a node candidate.
- `check_nodes` ran at 634 s; the nodes were final at 718 s, so the node work took about 4 minutes.
- Step 1 quality held: every tagged item found, connections 23/24.
- It made 5 nodes, with 0 rule errors and 26 warnings (mostly V4/V6 "no safeguard shown").
- Against the draft key: 46/63 items placed, 0/2 interlocks; against the reviewed key: 50/63, 0/1.
  Its two differences from the key were judgement calls, and the review (D2, D3) went the other way:
  - it put the Collection Pit and PIT-01 in one holding node and made P-13A/B a separate transfer
    node (O3);
  - it split the SLP-005 distribution (tanker loading and recycle to TK-06) from the P-14 pumps
    (O4).
- It transcribed only Note 8 as an interlock (I-11, tanker earthing permissive, assigned to the
  tanker node) and recorded I-10 and I-12 as "action not defined on this sheet", as `TASK.md`
  asks. The draft key scored I-10 and I-12 as known, which caused the 0/2; the review marked them `?`
  (D4).

**Pipeline nodes on the same inputs (2026-11-24).** `data/eval/run_nodes.py` runs the pipeline's
step 2, sheet and step 3 (gpt-6.2-sol, CLI defaults) on an existing `step1.json` copied into a
fresh job under `data/eval/_jobs_nodes_gpt-6.2-sol/`. It ran on the gpt-6.2-sol baseline's step 1
and on run B-20261124T080430Z's step 1, so the pipeline and the harness are compared on the same
step 1. Same scorer for all three, rescored against the reviewed key (5 nodes):

| Step 1 from | Nodes by | Nodes | Placed | Interlocks | Rule errors / warnings | Node cost, time |
|---|---|---|---|---|---|---|
| baseline gpt-6.2-sol | pipeline | 5 | 55/55 | 0/1 | 0 / 17 | $0.29, 5.0 min |
| harness B-20261124T080430Z | pipeline | 5 | 63/63 | 0/1 | 0 / 15 | $0.33, 5.3 min |
| harness B-20261124T080430Z | harness (same run) | 5 | 50/63 | 0/1 | 0 / 26 | in the run's $2.33, ~4 min |

Against the draft 4-node key these were 48/55, 52/63 and 46/63, with 0/2 interlocks.
- The harness's 13 misses are its two calls the review rejected: it merged the Collection Pit into
  PIT-01 (7 items), and it split the tanker/recycle distribution from P-14 (6 items).
- I-11: the pipeline assigned no interlock. The harness put I-11 on its distribution node, which is
  not N4's pair, so its miss follows from the D3 split rather than from misreading Note 8.

- On the baseline's step 1 only 55 key items are scorable: step 1 missed 8 of them.
- All three runs split PIT-01 (receipt and holding) from the P-13A/B transfer, and the review
  adopted that split (D1).
- Same step 1, pipeline vs harness nodes: the P-13 transfer node (Jaccard 0.98), TK-06 (0.87) and
  the P-14 pumps match. They differ on two calls: the harness merges the Collection Pit into the
  PIT-01 node, and it splits the tanker/recycle distribution from the P-14 pumps.
- Interlocks: the pipeline's sheet step found no C&E table and assigned no interlock at all; Note 8
  appears only in its warnings. The harness turned Note 8 into I-11 and put it on its tanker node.
  On the reviewed key only I-11 (Note 8, owned by N4) is scored; I-10 and I-12 are `?`.
- The pipeline's `primaryEquipmentIds` include lines and drain marks (`D`) on DG-010; the harness
  sets them from `equipmentTags`.
- Cost: pipeline nodes add about $0.30 and 5 min after step 1. Harness runs without nodes cost
  $0.53-1.31, so nodes inside the harness add roughly $1-1.8 and 4 min.
- Two fixes to run this: the harness step 1 page now has `diagnostics.failedTiles` (empty), which
  the graph reads (`harness/assemble.py`). Old job artifacts can be cp1252: `jobs.write_artifact`
  and `read_artifact` use the locale encoding, so a job written without `PYTHONUTF8=1` cannot be read
  with it. `run_nodes.py` re-encodes its copy; `jobs.py` is unchanged.

## Changes made

### Live code (agent/)
- `agent/src/hazop_agent/pipeline/pdf.py` `render_region`: fixed cropping on rotated pages. `get_pixmap(clip=...)` takes visible-page coordinates, but the code applied `derotation_matrix`, so rotated pages (HSD) rendered the wrong area. Test: `agent/tests/test_pdf.py::test_render_region_on_a_rotated_page_renders_the_visible_region` failed before the fix and passes after. `pytest tests/test_pdf.py`: 7 passed, 1 skipped.

### Harness (`agent/src/hazop_agent/harness/`, untracked, new)
- `__main__.py`:
  - Per-model prices (`--model` limited to models with a known price).
  - The cost cap uses the chosen model's prices.
  - Sub-agent tokens are now counted (`stream(..., subgraphs=True)`; the trace records each event's `namespace`).
  - The timeline marks sub-agent steps.
- `TASK.md`: the working method is now "split the sheet into regions, run one sub-agent per region in parallel (all `task` calls in one message), join, check". It also says that when the text layer has no tags, the agent reads them from the renders and leaves `textAnchorIds` empty.
- `assemble.py`, `sandbox.py`, `kit/`, `agent/tests/test_harness_assemble.py`: from the earlier harness build.
- Nodes (2026-11-24):
  - `TASK.md`: the table sub-agent, region node candidates, and the steps for building and
    checking nodes.
  - `check_nodes.py` (new): assembles and checks the nodes; also used for the final artifacts.
  - `kit/check_nodes.py` (new): sandbox shim that calls the host Python.
  - `__main__.py`: `prepare` adds `input/node_rules.md` and `input/revised.json`; `assemble` also
    writes `sheet.json` and `step3.json`.
  - Test: `agent/tests/test_harness_nodes.py`. `pytest tests/test_harness_nodes.py tests/test_harness_assemble.py`: 4 passed.

### Evaluation tooling (`data/eval/`, git-ignored)
- `score_step1.py`:
  - JSON loading falls back to cp1252 (old job files).
  - Connection search: only key lines and equipment block a path; up to 8 hops.
  - A line matches at any of its label positions (`alt_xy` column).
  - A line with no text anchor is measured to its nearest route segment, not its box centre.
  - Rescoring the DG-004 runs after these changes gave the same results.
- `compare.py` + `compare.template.html`: side-by-side page for two runs. Drawings are rendered with darkened ink.
- `summary.py` + `summary.template.html`: rescores every run and writes `summary/summary.html`.
- `run_step1.py`: baseline runner (ingest, extract, trace only, with token usage).
- `score_nodes.py` (new): scores `step3.json` against `nodes.csv`. `summary.py` has a Nodes column.
- DG-010 `nodes.csv` (new draft key); `build_review.py` and `review.template.html` gain the HAZOP
  nodes section.
- Answer-key builders: `*/build_review.py`, `HW037-350-E-PR-DG-004/merge_parts.py` and `make_crop.py`, `HSD-PID-01/write_key.py`.

## Known problems not fixed
- **`agent/src/hazop_agent/pipeline/jobs.py` writes and reads job files with the Windows default encoding (cp1252).**
  - A model output character that cp1252 can't hold crashes the run. This happened on the TK-01 gpt-6.2-sol baseline.
  - Workaround: `PYTHONUTF8=1`.
  - A real fix must keep reading existing cp1252 job files.
- **The baseline merge-by-tag drops repeated tags** (finding 3).
- **`uv` is not on PATH** in this environment.
  - It is at `C:\Users\apoorav\AppData\Roaming\Python\Python314\Scripts\uv.exe`.
  - The harness needs it through the `UV` environment variable; without it, `prepare` fails.
- **LangSmith's monthly trace limit is used up**, so runs are traced only locally (`runs/*/trace/`).
- **Two empty run folders from a failed harness start remain:** `HSD-PID-01/runs/B-20261124T044313Z`, `B-20261124T044945Z`.

## How to reproduce
```powershell
# baseline (from data/eval); a separate jobs dir keeps data/jobs untouched
$env:PYTHONUTF8='1'; $env:PIPELINE_MODEL='gpt-6.2-sol'; $env:PIPELINE_JOBS_DIR='<dir>'
..\..\agent\.venv\Scripts\python.exe run_step1.py <sheet>\drawing.pdf <sheet>\baseline_<model>_usage.json

# harness (from agent/)
$env:UV='C:\Users\apoorav\AppData\Roaming\Python\Python314\Scripts\uv.exe'
.venv\Scripts\python.exe -m hazop_agent.harness ..\data\eval\<sheet>\drawing.pdf --variant B --model gpt-6.2-sol --minutes 25 --max-usd 4

# score one run, then rebuild the summary (from data/eval)
..\..\agent\.venv\Scripts\python.exe score_step1.py <step1.json> <sheet> --out <report.json>
..\..\agent\.venv\Scripts\python.exe run_nodes.py <dir with step1.json> <sheet>\drawing.pdf <new job id> <sheet>\nodes_pipeline_on_<source>_usage.json   # pipeline nodes on an existing step 1; set PIPELINE_JOBS_DIR to a new dir
..\..\agent\.venv\Scripts\python.exe score_nodes.py <step1.json> <step3.json> <sheet> --out <nodes_report.json>   # sheets with a nodes.csv
..\..\agent\.venv\Scripts\python.exe summary.py
..\..\agent\.venv\Scripts\python.exe trace_stats.py <run_dir> [<run_dir> ...]   # time and cost breakdown from a run's trace
```

## Efficiency changes (2026-11-30)

An audit of the DG-004, DG-010 and 5977 traces found that:
- the main agent kept working for 2 to 9 minutes after its checks had passed, with no gain in any scored
  result: DG-004's join at 548 s scored the same as its final answer at 1014 s;
- each region sub-agent started without instructions and read 7 to 13 files first;
- renders up to 3600 px wide made images 28 to 31% of all new tokens.

Changes, in the order they were measured (all `gpt-6.2-sol`, variant B, same limits as the baselines; 5977
is left for the finished pipeline). Details and crops are in `.lavish/harness-efficiency/implementation-plan.html`.

| Round | Change | Run | Time | Cost | Connections | Extra equipment | Nodes |
|---|---|---|---|---|---|---|---|
| baseline | – | DG-004 `B-20261123T100510Z` | 16.9 min | $2.53 | 36/38 | 6 | none (older task) |
| baseline | – | DG-010 `B-20261124T080430Z` | 12.5 min | $2.33 | 23/24 | 4 | 50/63 placed, interlock 0/1 |
| 1 | stop when checks pass; item and region rules | DG-004 `B-20261130T032523Z` | 19.7 min | $2.85 | 38/38 | 1 | 5, 0 errors |
| 1 | same | DG-010 `B-20261130T034703Z` | 13.0 min | $2.47 | 24/24 | 5 | 52/63, 1/1 |
| 2 | + declared `region` sub-agent (`REGION.md`), `kit/texts.py` | DG-004 `B-20261130T040124Z` | 12.6 min | $1.88 | 37/38 | 0 | 5, 0 errors |
| 2 | same | DG-010 `B-20261130T041626Z` | 8.5 min | $1.27 | 24/24 | 0 | 56/63, 1/1 |
| 3 | + images capped at 1600 px; check uses step 1's tag rules | DG-004 `B-20261130T055040Z` | 11.3 min | $1.91 | 38/38 | 1 | 5, 0 errors |

Every run found every key line, instrument, interlock and equipment item. What each round showed:
- **Round 1:** the time after the checks passed fell to under a minute. Total time didn't fall, because
  the region phase got longer: the slowest region took 746 s on DG-004, and DG-010 split into 9 sub-agents.
- **Round 2:** region sub-agents made no file reads and needed 7–16 model calls instead of 19–31.
- **Round 3:**
  - Image tokens fell 46%, but the agent read 74 images instead of 44: 17 renders hit the cap, and it
    rendered smaller boxes to get the detail back.
  - So the cap cut time by 10% but not cost.
  - The tag-rule fix changed no connection on any of the 12 saved DG runs, because the agents connect by
    id. DG-004 round 2's one miss was the leak-detection pipe `XX-HSD-076` not connected to TK-02, a
    reading miss that round 3 got right.
- A stray 5977 harness run started by mistake on 2026-11-30 (`5977-UA-FS/runs/B-20261130T040018Z`) was
  stopped after about 2 minutes and ~$0.71, so it is a partial run.

Kept: all four changes. Not built: `kit/vectors.py`, because after round 2 the agents wrote no vector
scripts. Deferred to a later discussion: joining regions in code, and harness vs pipeline nodes.

## Possible next steps
- Repeat runs to measure variance. Most cells come from a single run.
- Fix the baseline merge-by-tag so items that share a tag but sit apart are kept separate.
- Settle whether an untagged inlet such as the HSD tanker hose is scored as equipment or as a connector. (Schematic glyphs: fixed 2026-11-30.)
- Key DG-004 part 6 (shared headers) and score untagged items.
- Reduce harness time further: join the regions in code (the main agent's join takes 1.5–2 min), or a cheaper model for the region sub-agents.
- Tighten node rules O3/O4 so the Collection Pit call on DG-010 stops flipping between runs.
- Run 5977 once the pipeline is final.
