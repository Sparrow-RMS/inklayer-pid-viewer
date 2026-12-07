# Problem: the open questions and the worksheet's "Information needed" are too noisy

Date: 2026-12-01. Status: open. The user has decided the direction (see "Decision"); implementation not started.
Drawing: DG-004 (`HW037-350-E-PR-DG-004_REV B_clean 1.pdf`), five storage tanks: three HSD (350-TK-01..03), two MS (350-TK-04..05).

## The question that triggered this

A senior engineer reviewing the DG-004 output asked:

1. *"Every node says UNVERIFIED. Should all of it be verified?"*
2. *"The worksheet asks for flow, temperature, pressure. Do we need them or not?"*

**Answer, from HAZOP practice.** A HAZOP is qualitative. For each deviation it asks whether it can happen, what happens, and what stops it. A missing value must be found **only if it changes one of three things** (the "three tests"):

1. **Credibility:** can the deviation happen at all?
2. **Safeguard credit:** can a safeguard be counted?
3. **Severity / time:** how bad, or how fast, is the consequence?

Anything that fails all three tests stays UNVERIFIED and becomes an action ("verify X"). It must not be an open question, and it must not block the study.

**Applied to the parameters on DG-004.** These are ambient-temperature, atmospheric storage tanks (design: full of liquid + 50 mm WC) with no heater.

| Parameter | Studied as a guideword without a number? | Number needed only for | DG-004 |
|---|---|---|---|
| Flow | Yes (overfill, misrouting, reverse flow) | Operator credit (time = (overflow level − alarm level) ÷ max filling rate) and vent load | **Only the max filling / emptying rate**, once per tank type |
| Pressure | Yes (only via inflow beyond the vent, a blocked vent, gas blow-through) | Vent capacity vs max in/outflow | **Vent breathing capacity + vacuum rating** |
| Temperature | Yes (fire exposure, solar). It stays credible because TI-001..005 with alarms are drawn (decision D3) | Nothing on this sheet (no heat source to size) | **No value needed** |
| Level | Yes, the main parameter of a tank | Alarm / trip setpoints, overflow level | **Setpoints + I-01..I-04 logic** |

**So:** flow and temperature should **not** be asked about generally in the open questions. Flow comes in once, as the max filling / emptying rate inside the vent and overfill question. Temperature isn't asked at all on DG-004.

## Decision (user, 2026-12-01)

On the explainer page (`.lavish/dg004-questions/index.html`, section 08), the user chose **"Split the worksheet's Information needed with the three tests, and send the needed ones into the questions accordion."**

## Problem statement

Four separate places tell the reviewer "this is unknown". Each one over-asks, and none of them applies the three tests:

| # | Source | Count on DG-004 | Where it is produced | Why it is noisy |
|---|---|---|---|---|
| 1 | Harness questions (`H1..`) | **14** | `agent/src/hazop_agent/harness/TASK.md` (section `output/questions.json`) | Written before the HAZOP bar was added (see "Already changed"). 3 are pure drafting (H8, H9, H13); 6 are only partly needed |
| 2 | Code-derived questions (`D1..`) | **43 → now 0** | `agent/src/hazop_agent/review/questions.py` `derive_questions` | Duplicate-tag rule fired on nozzle numbers repeated on every typical tank. **Fixed** (see "Already changed") |
| 3 | Node `unverified` lists | **5 identical items × 5 nodes** | `TASK.md:136` (node shape: `"unverified": ["every value marked UNVERIFIED, with what it is"]`); pipeline path `pipeline/step3/build_schema.py:118` | "Every value" means everything missing is listed, relevant or not (tank material, for example). The five typical tanks repeat it five times |
| 4 | Worksheet `informationNeeds` (step 4) | **16 for node N2 alone** | `agent/src/hazop_agent/pipeline/step4/prompts.py:183-190, 229-252`; schema `prompts.py:141`; printed by `pipeline/step4/generate.py` `notes_text` | The rule "TIME only when every input is shown, otherwise UNVERIFIED **and add an information need**" (`prompts.py:248`) turns every unshown input into a need. Of the 16, only 6 are needed, 4 partly, 6 not needed |

The node N2 worksheet (`step4-worksheet-p0-node-2.json`, see "Evidence") has:
- 18 deviations, all credible, with 33 consequences;
- `timeToConsequence` UNVERIFIED on **14 of 33**;
- **29** occurrences of `UNVERIFIED`;
- 16 information needs.

The deviation parameters are flow 7, other 3, level 2, pressure 2, temperature 2, composition 2.

## Evidence

All paths are relative to the repo root. Everything under `data/` is team data: read it, never write it.

**Drawing**
- Uploaded by the user as `HW037-350-E-PR-DG-004_REV B_clean 1.pdf`. The viewer's study id is `hw037-350-e-pr-dg-004-rev-b-clean-1-cca3b9742e1b`.
- Copy used by the harness run: `data/jobs/harness-runs/hw037-350-e-pr-dg-004-rev-b-clean-1-cca3b9742e1b/drawing.pdf`.
- Copy in the imported job: `data/jobs/drawing-cca3b9742e1b-h20261201t040253z/source.pdf`.
- Eval copy with hand-checked answer keys (entities, lines, instruments; **there is no key for questions**): `data/eval/HW037-350-E-PR-DG-004/drawing.pdf`, plus `equipment.csv`, `instruments.csv`, `lines.csv`.

**Harness run (2026-12-01, the run analysed here)**
- Run folder: `data/jobs/harness-runs/hw037-350-e-pr-dg-004-rev-b-clean-1-cca3b9742e1b/runs/B-20261201T040253Z/`
  - `run.json`:
    - `stopReason`: time limit (15 min)
    - `costUsd`: 1.9943
    - `wallSeconds`: 909.7
    - `runId`: `4909bf9a-4f6a-4b6d-aa46-046fcd7e7084`
  - `output/questions.json`: the 14 harness questions (H1..H14 after import).
  - `output/nodes.json`: 5 nodes, each with `unverified` (5 items) and `designConditions` (`materialOfConstruction` and `transferFlow` UNVERIFIED).
  - `output/entities.json`, `output/interlocks.json` (0 rows; `tablePresent: false`).
  - `trace/events.jsonl` (338 events), `trace/timeline.md` (readable trace), `scratch/` (every command and render the agent made; `scratch/commands/NNN.ps1`).
  - `TASK.md`, `REGION.md`: the exact prompts the run used.
- Server-side log of the run: `data/jobs/harness-runs/hw037-350-e-pr-dg-004-rev-b-clean-1-cca3b9742e1b/cd0af1c95444.stdout.log` and `cd0af1c95444.status.json`.
- LangSmith trace (project `hazops-agent`, run name `harness B B-20261201T040253Z`): https://smith.langchain.com/o/346fa689-d3de-431c-a657-3287c2c09bd3/projects/p/25e5cdd3-113e-4ef5-bec1-4e38649a1b5f/r/4909bf9a-4f6a-4b6d-aa46-046fcd7e7084
- Earlier stalled attempt (killed; the OpenAI call never answered; same drawing): folder `runs/B-20261201T033401Z/`, trace `harness B B-20261201T033401Z` (status `pending` in LangSmith).

**Imported job (what the viewer shows)**: `data/jobs/drawing-cca3b9742e1b-h20261201t040253z/`
- `job.json`: `pdfJob` is `drawing-cca3b9742e1b`. That is wrong because of a naming bug, fixed for future runs; see "Already changed".
- `step1.json` (entities with `bbox`), `step3.json` (nodes; each `hazop.unverified`), `step1b-sheet.json`.
- `harness/output/questions.json`, `harness/output/nodes.json`: copies of the run's outputs.
- `review.json`: review state, now 14 untouched question items.
- `step4-worksheet-p0-node-2.json`: the N2 worksheet draft: `draft.informationNeeds` (16), `draft.notes`, `warnings`.

**N2 worksheet review notes as generated** (shown to the user after "create worksheet"; abridged, with full text in the JSON above):
- Warning from `check()`: *Tags not found on the drawing: N18A / N18B*. These are TK-01 vent nozzles cited in the TK-02 node.
- Model notes:
  - TRV-003 mapped to TK-04 by the computed facts, but the drawing puts it on TK-02's N12 leg;
  - N8 called a controlled leg, but only a manual gate valve is drawn;
  - LS-005 vs LS-003/LSA-003.

  In each case the drawing was followed, and the note says it needs validation.
- 16 "Information needed" items. Verdicts from the three tests:

| Information needed (N2) | Verdict | Why |
|---|---|---|
| I-01..I-04 C&E logic | needed | safeguard credit (= H1) |
| Max receipt / withdrawal rates via PID-005 | needed | time to overflow, vent load (= H4/H5) |
| Normal / overflow level, LI-005/006, LSA-003 setpoints | needed | alarm-to-overflow time → operator credit (not in accordion yet) |
| Operator response to alarms | part | only if operator action is credited |
| HSD-055 topology, line-up, levels, hydraulic resistance | part | line-up needed (= H3); hydraulic resistance not |
| FA-003/006 breathing capacities | needed | safeguard credit (= H6) |
| TK-02 allowable vacuum | needed | pairs with vent capacity |
| TRV-003 segment, sizing, back-pressure | not needed | relief-study scope → action |
| Trapped volume, heat input, piping design P | not needed | thermal-relief sizing → action |
| F&G detectors | part | only to credit gas detection (= H14) |
| Fire-water supply | part | only to credit spray rings |
| Earthing jumper records | not needed | inspection → action |
| Arrestor inspection basis | not needed | mechanical integrity → action |
| N7 and D/V destinations | needed | release consequence (= H7) |
| End caps on D terminations | not needed | field check → action |
| DH closure, dipping device | not needed | vendor / field detail → action |

**Analysis already done**
- Explainer page with crops (rendered with `hazop_agent.pipeline.pdf.render_region`, items boxed): `.lavish/dg004-questions/index.html`. It has a verdict for each of the 14 questions, the 5 node UNVERIFIED items and the 16 worksheet needs. Crop images and coordinates are in `.lavish/dg004-questions/*.png` and `crops.json`.
- Independent review of the original 57 questions (14 harness + 43 derived). The result: 5 needed questions, 13 merged into them, 39 dropped. The 5:
  - **Q1** interlocks I-01..I-04 (C&E);
  - **Q2** vent and relief adequacy (max rates, vent and vacuum capacity, emergency-vent openings, FA tag repeats);
  - **Q3** normal line-up and tank-to-tank paths (PID-005);
  - **Q4** drain and draw-off destinations;
  - **Q5** fire and gas (detection, foam pourers, spray rings).

  Per-question verdicts for H1–H14: needed H1, H3, H6, H7, H14; part H2, H4, H5, H10, H11, H12; not needed H8, H9, H13.

## Already changed (uncommitted, on `main`)

- `review/questions.py`, tested in `agent/tests/test_review_questions.py`:
  - duplicate-tag questions only for real tags (`^(\d+-)?[A-Z]{2,5}-?\d{2,4}[A-Z]?$`); nozzle numbers (`N9`, `N22A/B`, `M1`, `CS1`, `PM`) only when repeated inside one node; D/V marks never;
  - one merged question for all undefined interlocks;
  - a derived question is dropped when a harness question of the same kind covers its items or interlocks (subset, not exact match);
  - no derived `data` questions when the harness wrote its own;
  - the `UNVERIFIED:` prefix bug is fixed.

  **DG-004: 43 derived → 0.**
- `review/store.py` `seed_items`, tested in `test_review_store.py`: untouched items whose question disappeared are dropped, and untouched items follow the current wording. Answered or sent items are never touched.
- `harness/TASK.md`: a HAZOP bar for the harness's own questions:
  - ask only if the answer changes a node boundary, the design intent or conditions, a safeguard, an interlock action, relief or vent adequacy, or a credible deviation;
  - drafting goes to `notes`;
  - name the answering document;
  - fewer than 8 per sheet.

  **Not yet measured** (needs a paid run).
- Naming bug, tested in `test_harness_runner.py` and `test_harness_import.py`. The runner saved every upload as `drawing.pdf`, and the import read `run.json['pdf']` instead of `settings.pdf`. Fixed: future jobs are named after the uploaded file, and `pdfJob` points at the real drawing study.

## What to build (proposal for the implementing agent)

1. **Worksheet: split "Information needed" with the three tests** (`pipeline/step4/prompts.py`, the schema at `:141`, `generate.py` `notes_text`, `to_drafts`).
   - Each information need gets `decides: "credibility" | "safeguard" | "severity"`. A gap that decides none of them goes to a new `actionsToVerify` list: item, source document, and the rows it would refine.
   - Rewrite the rule at `prompts.py:248` so it adds an information need only when the missing input passes a test. Otherwise the time stays UNVERIFIED with no need.
   - Rate and time: ask for the **max filling / emptying rate once per node**, and never for an operating flow or temperature value when the guideword can be judged qualitatively. For ambient, unheated storage, a temperature deviation gets no numeric need.
   - The viewer shows "Information needed" and "Actions to verify" separately. Find where the worksheet notes are rendered: `src/components/HazopWorksheet.tsx` and `notes` in `worksheets.py`.
2. **Send the needed worksheet gaps into the questions accordion** (user decision).
   - A third question source, `worksheet` (ids `W1..`), read from each `step4-worksheet-<node>.json` `informationNeeds` where `decides` is set. Add it in `review/questions.py` `open_questions`.
   - Fields: `kind: "data"`, `nodeIds: [node]`, and `entityIds` resolved from the tags named in the item text using `IdMap`/step1 tags, so the question is located.
   - Deduplicate against the harness questions with the same `covered()` rule (same kind and overlapping node/entities), plus matching on the named source document.
   - Answers flow through the existing fix-up pass as `set_node_value` changes. The affected worksheet is then marked `needs_review` (already built in `effective.refresh` / `worksheets.mark_needs_review`), and regenerating it uses the answer.
3. **Node `unverified`: same bar, no repeats** (`TASK.md:136`, `pipeline/step3/build_schema.py:118`, `build_prompts.py:89`).
   - List only values that pass a test, with the test named.
   - Typical tanks that miss the same document should produce one sheet-level gap, not five per-node copies.
4. **Measure.**
   - Re-run the harness on DG-004 and DG-010 (paid, about $2 each: ask the user first). Never run on 5977.
   - Count harness questions, node `unverified` items and N2 worksheet needs.
   - Targets:
     - questions ≤ 8 per sheet, covering Q1–Q5 on DG-004;
     - no "not needed" item from the verdict tables above among the information needs;
     - every needed item from those tables still present, as a question or an information need.

## Constraints

- Never write to `data/`. Tests copy saved runs into `tmp_path` and skip if absent. Keep the `jobs_dir` fixture, which isolates `PIPELINE_JOBS_DIR` and clears `HAZOP_DB`.
- No paid model or harness runs without the user's go-ahead. Nothing on 5977.
- `agent/src/hazop_agent/docs/hazop_samples/` is client data: don't copy it anywhere.
- No commits unless asked. New settings go in `agent/.env.example`; never read `agent/.env`.
- Tests: `cd agent && .venv/Scripts/python.exe -m pytest tests/test_review_questions.py tests/test_step4_worksheet.py -q` (and the related test files you touch). Frontend: `npm run build`, `npm run lint` (2 existing warnings).
- The server keeps the code it started with: restart `hazop-agent serve` after Python changes.

## Acceptance

- On a saved DG-004 run, without a model call (recorded or saved outputs):
  - the accordion shows the harness questions plus only the needed worksheet gaps;
  - no duplicates of H1/H3/H4/H6/H7/H14.
- The N2 worksheet's needs list contains only items that pass a test. The 6 not-needed items from the table appear under "Actions to verify".
- Each change is covered by a test that fails before it.
