# P&ID extraction harness

The harness gives one AI agent one P&ID sheet and a sandboxed folder to work in. The agent looks at the
drawing the way an engineer would, by rendering and zooming into regions, and writes three files: an
inventory of every item with its pipe connections, the cause-and-effect (interlock) table, and the HAZOP
node breakdown. The harness then turns those files into the same artifacts the pipeline writes, so the
viewer, the worksheet drafter (step 4) and the scorers read a harness run exactly like a pipeline run.

It replaces the pipeline's steps 1 to 3 (extract, classify, sheet data, nodes) with one agent run. It is
the most accurate extraction method measured so far (see [Results](#results)), at a cost of about 8 to
13 minutes and $1.30 to $1.90 per sheet with `gpt-6.2-sol`, nodes included (DG-010 and DG-004, after
the 2026-11-30 efficiency changes; see [Efficiency changes](#efficiency-changes-2026-11-30)).

![How the harness works](harness-img/flow.svg)

Code: `agent/src/hazop_agent/harness/`. The agent's instructions are in `harness/TASK.md`.

---

## Contents

1. [How it works, step by step](#how-it-works-step-by-step)
2. [Running it](#running-it)
3. [The run folder](#the-run-folder)
4. [What the agent gets](#what-the-agent-gets)
5. [What the agent writes](#what-the-agent-writes)
6. [The checks](#the-checks)
7. [From agent output to pipeline artifacts](#from-agent-output-to-pipeline-artifacts)
8. [From a harness run to a HAZOP worksheet](#from-a-harness-run-to-a-hazop-worksheet)
9. [Measuring quality](#measuring-quality)
10. [Results](#results)
11. [Efficiency changes (2026-11-30)](#efficiency-changes-2026-11-30)
12. [Safety](#safety)
13. [Known limits and open items](#known-limits-and-open-items)
14. [File reference](#file-reference)

---

## How it works, step by step

The images below come from a real run on DG-010 (drain system, run `B-20261124T080430Z`, `gpt-6.2-sol`,
12.6 minutes, $2.33). Every overlay is drawn from that run's own files onto its own copy of the drawing.

### Step 1. Prepare the run folder

The harness makes a new folder beside the PDF, `runs/<variant>-<UTC time>/`, and fills `input/` with
everything the agent may use: the drawing, its text layer (418 text runs on DG-010, each with an id and
an exact box), the symbol legend, the node rules, and the red (new or modified) scope found in the PDF's
colours. It also creates a private Python environment with PyMuPDF and copies in the three kit scripts.

![The text layer the agent anchors tags to](harness-img/1-inputs.png)

*Blue boxes: every text run in the PDF's text layer. The agent pins each item to these ids, so tag
positions come from the PDF, never from the model's guess.*

### Step 2. Survey and plan the regions

The main agent renders the whole page, reads the text layer, legend, red scope and node rules, and splits
the sheet into regions, one per major unit. Each region gets one box, neighbouring boxes overlap by at
most 0.02 of the page, and regions hold similar numbers of text items, because the slowest region sets
the pace of the whole run. It writes the plan to `scratch/plan.md`. On DG-010 it chose five regions and gave the general notes and title block to a
separate table sub-agent.

![The regions the agent planned](harness-img/2-plan.png)

*Dashed boxes: the five regions (inlet, pit, tank, slop, haul) and the two boxes for the table
sub-agent (notes, title block), copied from the run's `scratch/plan.md`.*

### Step 3. Inventory each region in parallel

All sub-agents start in one message, so they run at the same time (on DG-010, all six at 47 s). Each
region sub-agent is the declared `region` sub-agent: its system prompt is `REGION.md` (the region rules,
the item rules, the entity shape and the project legend), so it starts rendering at once, with no file
reads. The main agent's message gives it only the region's name, box, neighbours and the shared pipes it
owns. It lists the text in its box with `kit/texts.py`, zooms in with `kit/render.py`, lists every item
(tagged or not), follows each pipe end to end, and drafts a node candidate for its unit. It writes
`scratch/regions/<region>.json` with ids prefixed by the region name (`pit-e12`), so ids never clash.
The table sub-agent transcribes the C&E table or the interlocks defined in notes, and the title block.

![The pit sub-agent's inventory](harness-img/3-region-pit.png)

*The pit region's 73 items, coloured by category, with its pipes drawn as routes. The dashed box is the
region from the plan.*

![What the pit sub-agent looked at](harness-img/3-agent-pit-over.png)

*One of the pit sub-agent's own zoom renders (`scratch/pit-over.png`). Each region sub-agent makes a grid
of these and reads them as images.*

### Step 4. Join the regions

When every sub-agent has returned, the main agent merges the region files into `output/entities.json`:
the same item seen by two regions is merged (same text anchor, or same untagged symbol at the same
place), and pipes that cross a region edge are joined. It writes this file before starting on nodes, so
the inventory is scored even if time runs out.

![All entities after the join](harness-img/4-join.png)

*277 items after the join, coloured by the region that found them. The main agent's audit added 19 items
the regions had missed (signal lines, pump beds, pit drop inlets) and dropped none, so the pit count grew
from 73 to 88.*

### Step 5. Check the inventory

`kit/check.py` fails until every line has a route and connections, and lists missing fields, bad text
anchors, tag-like text nobody claimed, and connections to ids that do not exist. The agent fixes what it
reports from the drawing; `TASK.md` forbids inventing connections to silence it. Once this check and the
node check both pass, the agent stops: the time limit is a cap, not a target.

![Connections scored against the answer key](harness-img/5-check.png)

*Scored afterwards against the hand-checked answer key: 23 of 24 line ends reach the right item (green).
The miss (red) is the end of `6"-SWS-001-A25A` at the Collection Pit.*

### Step 6. Build and check the nodes

With the interlock table in hand, the main agent applies `node_rules.md` Steps 0 to 6 to the regions'
node candidates: merge candidates that are one operation, split one that holds two, move boundaries to
isolation points, give the transfer node its suction, and assign each interlock to the node where its
final action happens. It writes `output/nodes.json` and runs `kit/check_nodes.py`, which runs the
pipeline's own Step 7 checks and prints exact facts (control loops, relief devices and what they protect,
off-page connectors, duplicate trains). It fixes every error and answers every warning.

![The five nodes](harness-img/6-nodes.png)

*The run's five nodes, each in one colour. Lines are drawn by their route. The node work took about four
minutes of the run.*

### Step 7. Assemble, import and draft worksheets

After the agent stops, the harness assembles its files into `step1.json`, `step1-network.json`,
`sheet.json` and `step3.json`, and writes `run.json` (timings, tokens, cost, why it stopped).
`hazop-agent import-harness` copies these into a new pipeline job; from there the viewer shows the nodes
and step 4 drafts each node's worksheet.

![A drafted worksheet row and what it cites](harness-img/7-worksheet.png)

*A step 4 row on DG-010's tanker node: "no earthing while loading" leads to static ignition. Its
safeguards (ES 09 / I-11 from Note 8) are rated "credit after verification" because no C&E documents the
interlock, and the recommendation is to verify them. (This worksheet was drafted on a pipeline job for
the same drawing; a harness run feeds the same step 4 through `import-harness`.)*

---

## Running it

### Prerequisites

| Need | Why | Check |
|---|---|---|
| `OPENAI_API_KEY` in `agent/.env` | the model | the harness exits if it is missing |
| `codex` CLI on `PATH` | provides the Windows sandbox every shell command runs in | `codex --version` |
| `uv` | creates the run's private Python environment | set `UV` to its path if it is not on `PATH` |
| `agent/.venv` | the harness itself | `uv sync` in `agent/` |

### Command

From `agent/`:

```powershell
$env:UV = 'C:\Users\<you>\AppData\Roaming\Python\Python314\Scripts\uv.exe'   # only if uv is not on PATH
.venv\Scripts\python.exe -m hazop_agent.harness ..\data\eval\<sheet>\drawing.pdf --variant B --model gpt-6.2-sol --minutes 25 --max-usd 4
```

| Option | Default | Meaning |
|---|---|---|
| `pdf` | (required) | the drawing; the run folder is created beside it, under `runs/` |
| `--variant` | (required) | `B`: drawing, text layer and legend. `A`: also the PDF's vector strokes and the pipeline's traced pipe network |
| `--model` | `gpt-6-luna` | one of the priced models; the cost limit needs its price |
| `--effort` | `medium` | the model's reasoning effort |
| `--minutes` | `10` | time limit for the whole run; also written into `TASK.md` |
| `--max-usd` | `2.0` | cost limit, counted from token usage including sub-agents and cache writes |
| `--offline` | off | no network inside the sandbox |
| `--packages` | none | extra Python packages to preinstall in the run environment |

Recommended: `--variant B --model gpt-6.2-sol --minutes 25 --max-usd 4`. Variant A did worse than B in
the one test run, and `gpt-6-luna` is cheap ($0.03 to $0.06) but misses connections.

Run it on a copy under `data/eval/<sheet>/`, not on a PDF inside `data/jobs/`: the run folder is
created beside the PDF.

### Prices used for the cost limit

Per 1M tokens, set in `harness/__main__.py` (`PRICES`):

| Model | Input | Cached input | Cache write | Output |
|---|---|---|---|---|
| gpt-6-luna | $0.10 | $0.01 | $0.125 | $0.50 |
| gpt-6.2-sol, gpt-6.1-sol | $2.00 | $0.10 | $2.50 | $10.00 |
| gpt-6.2-astra | $8.00 | $0.40 | $10.00 | $40.00 |
| gpt-6-astra | $10.00 | $1.00 | $12.50 | $50.00 |

### When it stops

The agent is told to stop as soon as `kit\check.py` passes, `kit\check_nodes.py` reports no errors and
every warning is answered; extra audit passes after that did not improve the scored result.
After every step the harness adds up token usage and checks the limits. It stops when the time or cost
limit is passed, when the agent finishes, or on an error. A failure still leaves the full record:
`run.json` gives `stopReason` (`finished`, `time limit (25 min)`, `cost limit ($4)` or `error`).

---

## The run folder

```
runs/B-20261124T080430Z/
  TASK.md                the agent's instructions, with the time limit and variant inputs filled in
  REGION.md              the region sub-agents' system prompt, with the legend filled in
  input/                 what the agent may read (see below)
  kit/                   check.py, check_nodes.py, render.py, texts.py
  scratch/               every script, render and note the agent made
    plan.md              its plan and to-do list
    regions/<name>.json  each region sub-agent's inventory and node candidate
    commands/NNN.ps1     every shell command it ran, in order
  output/                entities.json, interlocks.json, nodes.json (the agent's answer)
  trace/
    events.jsonl         every step of the run: messages, tool calls, results, with time and sub-agent
    timeline.md          the same, readable: reasoning, messages, tool calls with results
    packages.txt         packages the agent installed itself
  step1.json, step1-network.json, sheet.json, step3.json
                         the agent's output assembled into pipeline artifacts
  run.json               settings, timings, token usage, cost, stop reason, output summary
  .venv/                 the run's private Python environment
```

The folder is the agent's whole workspace and the complete record of the run. Nothing outside it is
written during the run.

---

## What the agent gets

| File | Content |
|---|---|
| `input/drawing.pdf` | the drawing (one page) |
| `input/page.json` | page size and rotation |
| `input/text_items.json` | every text run in the PDF's text layer: `id`, `str`, exact `bbox` in page fractions |
| `input/legend.md` | the project's symbol and abbreviation legend (`docs/nomenclature.md`) |
| `input/node_rules.md` | the HAZOP node rules (`pipeline/step3/node_rules.md`) |
| `input/revised.json` | red text ids, revision clouds and red stroke count: the new or modified scope |
| `input/vectors.json`, `input/network.json` | variant A only: drawn strokes and the traced pipe network |
| `kit/render.py` | renders any region of the page to a PNG: `python kit\render.py X0 Y0 X1 Y1 --dpi 200 --out scratch\name.png`; at most 1600 px on the long side, and it prints the effective dpi |
| `kit/texts.py` | lists the text items inside a box: `python kit\texts.py X0 Y0 X1 Y1` |
| `REGION.md` | the region sub-agents' instructions, including what counts as an item and the entity shape |
| `kit/check.py`, `kit/check_nodes.py` | the checks (below) |

**Image size is enforced.** Every image the agent or a sub-agent opens with `read_file` is scaled down
to at most 1600 px on its long side before it reaches the model (`harness/sandbox.py`, `MAX_IMAGE_PX`),
whatever script made it. Image tokens grow with pixel count, so this caps the largest part of each
context. That's the same cap as the pipeline's own tile renderer (`render_region(target_px=1600)`). To read
small text, the agent renders a smaller box, not a higher dpi.

Tools: the agent's file tools (`ls`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`) see the run
folder as `/`; `execute` runs a PowerShell command in the sandbox (2 minutes per command); `write_todos`
keeps its plan; `task` starts a sub-agent. Page coordinates are page fractions (0 to 1) from the top
left, everywhere.

When a PDF draws its lettering as strokes (no text layer, like HSD P&ID 01), the agent reads every tag
from its renders and leaves `textAnchorIds` empty.

---

## What the agent writes

The exact shapes are in `harness/TASK.md`.

**`output/entities.json`**: every equipment item, instrument, valve (tagged or not), line, fitting,
off-page connector, interlock symbol, note and label. For each: `id`, `category`, `tag`, `type`,
`description`, `attributes` (size, NC/NO, alarm levels, set pressure ...), `textAnchorIds`,
`symbolBbox`, `routes` (lines only, upstream to downstream), `connectsTo` and `confidence`. Plus
`drawingMeta`: title block, notes, legend, revisions, referenced drawings and a short description.

**`output/interlocks.json`**: the C&E or interlock table row by row, as printed. When the sheet has no
table but defines interlocks in notes (DG-010 Note 8), each defined interlock becomes a row with
`tablePresent: false`. Interlock symbols that nothing defines are listed in `notes` as "action not
defined on this sheet", not invented.

**`output/nodes.json`**: the node breakdown in the pipeline's step 3 shape: name, member ids, boundaries,
equipment, design intent and conditions, control loops, interlocks, relief devices, parameters, key
deviations, operating modes, typical-of, revised scope, and a `justification` per rule that decided a
grouping or boundary.

---

## The checks

Both checks run inside the agent's loop; the agent must fix what they report from the drawing.

**`kit/check.py`** (the inventory). Errors: missing fields, duplicate ids, unknown categories, a box not
in page fractions, a text anchor that does not exist or is claimed twice, a line with no route or no
connections. Warnings: equipment or valves that connect to nothing, connections to unknown ids, repeated
tags, and tag-like text (`LT-025`, `4"-OWS-011`) that no item anchors. Exit code 1 while there are errors.
It runs in the host Python (`harness/check_entities.py`) and compares tags with step 1's own rules
(`normalize_tag`, `TAG_PATTERN`, `LINE_NUMBER_PATTERN`). So a connection by tag that the check accepts is
one step 1 can resolve when it assembles the answer. (The earlier copy stripped inch marks, which step 1
keeps.)

**`kit/check_nodes.py`** (the nodes). It hands the run folder to the host Python, which assembles the
agent's files with the pipeline's own code and prints:
- computed facts from the agent's entities: control loops, relief devices and the equipment they protect
  (thermal relief valves are traced through their own pipes, with "needs validation" when one is also
  drawn touching another tank), off-page connectors, duplicate trains, design pressure ratings;
- the red scope and the number of interlocks read;
- the nodes, and the pipeline's Step 7 findings: coverage, interlock assignment, loops kept whole, relief
  with its equipment, boundaries, parameter coverage, design pressure, size;
- errors for entity ids that match nothing and nodes left empty.

It shows the findings in the agent's own ids. Exit code 1 while there are errors; every warning must be
answered in a node's `justification` or in `notes`.

---

## From agent output to pipeline artifacts

`harness/assemble.py` and `harness/check_nodes.py` turn the agent's files into pipeline artifacts with
the pipeline's own code. The agent's output is treated as untrusted:
- **Positions come from the PDF.** An item's tag box (`tagBbox`) and `anchored` come from the text layer
  ids it names, never from the model. Anchor ids that do not exist are dropped and counted.
- **Malformed values are dropped, not guessed.** A box or route that is not numbers in range is ignored.
- **Ids are mapped.** The agent's ids (`pit-e12`) become pipeline ids (`p0-h12`); connections are
  resolved the way step 1 resolves them.
- **The pipe network is traced** by the pipeline (`network.trace_document`) from the drawing and the
  assembled entities, as for a pipeline run.
- **Nodes are checked, not trusted.** A node missing a required field is reported and the step 3
  artifact is not written; unknown entity ids pass through and step 3 reports them.

Output: `step1.json`, `step1-network.json`, `sheet.json` (interlock table and red scope) and
`step3.json` (nodes and their Step 7 validation), with a summary in `run.json` under `output`.

---

## From a harness run to a HAZOP worksheet

1. **Import the run** (from `agent/`):
   ```powershell
   .venv\Scripts\hazop-agent.exe import-harness <run folder> <drawing.pdf> [--artifacts-dir <dir>]
   ```
   The PDF must match the run's `input/drawing.pdf` byte for byte, and should have the file name the
   viewer uses (the job id combines name and content hash). It creates a new job and never overwrites
   one. `--artifacts-dir` supplies rebuilt `step1.json`, `step1-network.json` and `step3.json`.
2. **Review the nodes in the viewer**, open a node's HAZOP worksheet and choose **Generate worksheet**
   (or run `hazop-agent worksheet <job> <node>` for a draft without saving).
3. **Step 4 drafts the worksheet** (prompt `pipeline/step4/prompts.py`, v3.1). The model gets the node,
   its required deviations, its inventory (with display names such as `4" gate valve on 4"-OWS-011-A25A`
   for untagged items, and every attribute), the untagged items elsewhere on the sheet, all equipment
   data blocks, the drawing notes, the C&E table, the computed facts, the other nodes, the traced pipe
   links, the study documents and an image of the node.
4. **The draft follows strict rules**: no assumed values; a time only when every input is on the drawing;
   three-way safeguard credit (credited, credit after verification, not credited); protection known only
   from a note is "credit after verification" at most; spares are never credited; equipment off the
   drawing is never a reason for "not credible"; ignition is studied for flammable or unknown service;
   which equipment an item serves comes from its connections, never its tag number.
5. **Code checks the draft** (`step4/generate.py` `check`): required deviations present, tags exist,
   no internal ids, references resolve, production outcomes carry no time, and a "Needs validation"
   pointer when a credited safeguard belongs to another node. The warnings show beside the draft in the
   viewer.

---

## Measuring quality

Hand-checked answer keys live in `data/eval/<sheet>/` (git-ignored): `lines.csv`, `instruments.csv`,
`equipment.csv`, and for DG-010 `nodes.csv`, each reviewed by the user (decisions in the `notes` column).

| Script (in `data/eval/`) | Scores |
|---|---|
| `score_step1.py <step1.json> <sheet> [--network ...] [--out ...]` | lines, instruments, interlocks, equipment (found / key), extras, and connections: numbered line ends that reach the right item |
| `score_nodes.py <step1.json> <step3.json> <sheet>` | nodes paired with the key's, key items placed in the right node, interlock assignment, rule findings |
| `summary.py` | rescores every run into `summary/summary.html` |
| `compare.py` | side-by-side page for two runs |

Project rule: explain a quality result with crops of the drawing, rendered with
`hazop_agent.pipeline.pdf.render_region`, with the items in question boxed and labelled, and say which
results are scored against a key and which are judgement.

---

## Results

Best harness run per sheet against the hand-checked keys (`gpt-6.2-sol`, variant B), with the pipeline's
step 1 (`gpt-5.6-sol`) for comparison. Full table and every run: `docs/PROGRESS.md`.

| Sheet | Method | Lines | Instruments | Interlocks | Equipment | Connections | Cost | Time |
|---|---|---|---|---|---|---|---|---|
| DG-010 | Harness | 21/21 | 21/21 | 13/13 | 8/8 | 24/24 | $0.99 | 7.3 min |
| DG-010 | Harness + nodes | 21/21 | 21/21 | 13/13 | 8/8 | 23/24 | $2.33 | 12.6 min |
| DG-010 | **Harness + nodes, after 2026-11-30 changes** | 21/21 | 21/21 | 13/13 | 8/8 (0 extra) | **24/24** | **$1.27** | **8.5 min** |
| DG-010 | Pipeline | 21/21 | 21/21 | 7/13 | 8/8 | 23/24 | $1.15 | 1.6 min |
| DG-004 (5 tanks) | Harness | 35/35 | 120/120 | 40/40 | 13/13 | 36/38 | $2.53 | 17.0 min |
| DG-004 (5 tanks) | **Harness + nodes, after 2026-11-30 changes** | 35/35 | 120/120 | 40/40 | 13/13 (1 extra) | **38/38** | **$1.91** | **11.3 min** |
| DG-004 (5 tanks) | Pipeline | 35/35 | 100/120 | 40/40 | 13/13 | 31/38 | $2.00 | 2.8 min |
| HSD P&ID 01 (no text layer) | Harness | 17/17 | 4/4 | – | 5/6 | 11/12 | $1.48 | 7.6 min |
| HSD P&ID 01 | Pipeline | 1/17 | 3/4 | – | 5/6 | 0/12 | $0.74 | 1.2 min |

What these show:
- The harness finds every tagged item on every sheet so far, and the most connections.
- The pipeline's step 1 merges items that share a tag (a field bubble and its DCS box, or 13 lines
  numbered `HSDS-AF-50`), which is where most of its misses come from.
- After the 2026-11-30 changes the harness, with nodes, takes 8 to 12 minutes, against 1.6 to 2.8 for the
  pipeline's step 1 without nodes. Its sub-agents run in parallel (DG-004: 5 to 6 regions; HSD: 6
  regions, all done within 4.4 minutes).
- Nodes: on DG-010 the harness's nodes placed 50 of 63 key items before the changes and 56 of 63 after
  (interlock 1/1, 0 rule errors). The remaining misses are one judgement call that flips between runs:
  whether the Collection Pit shares a node with PIT-01 (rules O3/O4). The pipeline's step 3 on the
  harness's 24-Nov step 1 placed 63 of 63.

Most cells come from a single run; differences of one or two items are within run-to-run variation.

---

## Efficiency changes (2026-11-30)

The traces showed where the time and money went. The main agent kept auditing after its checks had
passed, and each region sub-agent started with no instructions and read 7 to 13 files first. On top of
that, renders up to 3600 px wide made images the largest part of every context. Four changes, each
measured on DG-004 and DG-010 (5977 is left for the finished pipeline):

| Change | Code | Measured effect |
|---|---|---|
| Stop when the checks pass (the time limit is a cap, not a target) | `SYSTEM` in `__main__.py`, `TASK.md` | Time spent after the checks passed: DG-004 about 7.8 min to 0.3 min, DG-010 1.8 to 0.6 min |
| Item rules: spray marks and valve actuators are attributes; small drain and vent branches are items | `REGION.md` | DG-004: 192 spray-glyph items to 0, false equipment 6 to 0–1 |
| Declared `region` sub-agent with a fixed prompt, plus `kit/texts.py` | `REGION.md`, `subagents=[...]`, `kit/texts.py` | 0 file reads before work; 7–16 model calls per region instead of 19–31; slowest region 306 s (DG-004) and 178 s (DG-010), against 746 s and 499 s |
| Images capped at 1600 px on the long side | `sandbox.py` (`cap_image`), `kit/render.py` | DG-004: image tokens −46%, run −10% (12.6 to 11.3 min). Cost unchanged, because the agent read 74 images instead of 44 to get the detail back. Accuracy held: connections 38/38 |
| Inventory check uses step 1's tag rules | `check_entities.py`, `kit/check.py` | Same output on all saved runs; 0 connections were lost to tag normalisation in 12 runs. It stops a silent loss if an agent connects by tag |

Together, against the 24-Nov baselines: DG-004 $2.53 / 16.9 min (no nodes) to $1.91 / 11.3 min (with
nodes); DG-010 $2.33 / 12.6 min to $1.27 / 8.5 min. Every key item is still found on both. Measured with
`data/eval/trace_stats.py <run_dir>` (time, cost split, region spread, images, and time after the checks
passed); the runs are listed in `docs/PROGRESS.md`.

Not done, on purpose: a shared vector tool (`kit/vectors.py`), because after these changes the agents
wrote no vector scripts at all (0 on DG-004, 1 on DG-010, against 5 to 10 before). Joining the regions
in code, and choosing between harness and pipeline nodes, are left for a later discussion.

---

## Safety

- **Sandboxed shell.** Every command the agent runs is saved to `scratch/commands/NNN.ps1` and run by
  `codex sandbox` (`harness/sandbox.py`) with a restricted token that can write only inside the run
  folder. Network access is allowed only without `--offline`.
- **No secrets in the sandbox.** The shell gets a minimal environment (system paths, the run's
  `.venv`, its own `TEMP`); API keys are not passed in.
- **Bounded.** Each command is capped at 2 minutes; the run at its time and cost limits.
- **Untrusted output.** Everything the agent writes is validated when it is assembled (see above).
- **Traced.** Every message, tool call and result is in `trace/events.jsonl`. With `LANGSMITH_TRACING=true`
  in `agent/.env` the run is also sent to LangSmith and read back to confirm it arrived.

---

## Known limits and open items

- **Speed:** 8 to 12 minutes per sheet with nodes, against 1.6 to 3 for the pipeline's step 1 without
  nodes. Options: join the regions in code, or a cheaper model for the region sub-agents.
- **Image cap and cost:** with images capped at 1600 px the agent renders more, smaller boxes, so the
  cap saves time and context but not money. Rendering fewer images in the first place would need a
  prompt change.
- **Node judgement:** the harness flips between runs on whether the Collection Pit (DG-010) shares a
  node with PIT-01; the reviewed key keeps it separate. The pipeline's node rules O3/O4 allow both
  readings; the reviewer suggested tightening O4.
- **Interlocks without a C&E:** only interlocks defined on the sheet (in notes) are transcribed; symbols
  with no defined action are listed, not assigned.
- **Command timeouts** stop only the shell, so a runaway Python child can outlive its 2 minutes
  (noted in `sandbox.py`).
- **`uv` is not on `PATH`** on the development machine; set `UV`.
- **LangSmith's monthly trace limit was used up** in November 2026; runs are traced locally.
- **Variance:** most results are single runs.

Fixed since the first runs:
- job artifacts are written in UTF-8 and old cp1252 files still read (`pipeline/jobs.py`);
- sub-agent tokens count toward the cost limit (`stream(..., subgraphs=True)`);
- relief devices are matched to the equipment their own pipes reach, and every entity attribute (such
  as alarm levels) reaches the checks and the worksheet drafter (2026-11-27, from the DG-004 review);
- schematic glyphs (spray marks on DG-004) are no longer counted as items, and the run stops when its
  checks pass (2026-11-30, see [Efficiency changes](#efficiency-changes-2026-11-30)).

---

## File reference

| File | Role |
|---|---|
| `harness/__main__.py` | command line, run folder preparation, the agent loop with time and cost limits, timeline, assembly, `run.json` |
| `harness/TASK.md` | the main agent's instructions: inputs, output shapes, the region / parallel sub-agent method, checks, when to stop |
| `harness/REGION.md` | the `region` sub-agents' system prompt: region rules, item rules, entity shape, legend |
| `harness/sandbox.py` | the Deep Agents shell backend that runs every command in `codex sandbox` and caps every image read at 1600 px |
| `harness/check_entities.py` | the inventory check, with step 1's tag rules (run through `kit/check.py`) |
| `harness/assemble.py` | `output/entities.json` to the step 1 artifact |
| `harness/check_nodes.py` | interlocks and nodes to the sheet and step 3 artifacts; the node checks |
| `harness/import_job.py` | registers a run as a pipeline job (`hazop-agent import-harness`) |
| `harness/kit/render.py`, `kit/texts.py`, `kit/check.py`, `kit/check_nodes.py` | the scripts the agent runs in its sandbox |
| `pipeline/step3/node_rules.md` | the node rules the agent follows |
| `pipeline/step4/prompts.py`, `step4/generate.py` | the worksheet drafter used after import |
| `tests/test_harness_assemble.py`, `test_harness_nodes.py`, `test_harness_import.py`, `test_harness_check.py`, `test_harness_sandbox.py` | assembly, node checks, import, the inventory check's tag rules, the image cap (11 tests) |
| `data/eval/trace_stats.py` | time and cost breakdown of runs, read from their traces |
| `data/eval/` | answer keys, scorers, runs (git-ignored) |
| `docs/PROGRESS.md` | every run and finding, in detail |
