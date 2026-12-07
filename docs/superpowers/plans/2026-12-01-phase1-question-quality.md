# Phase 1: Question Quality Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every open question the reviewer sees has a clear purpose. Flow, temperature and pressure are asked only where a value changes the study. The worksheet's "Information needed" keeps only study inputs; everything else becomes "Actions to verify". In the meantime, a worksheet regeneration can no longer delete a reviewer's edits.

**Architecture:** The model labels each question's purpose (`needed | clarify | record`) and states its effect (D1, no code check). The harness and worksheet prompts carry one shared rule: a value is asked for only if it changes credibility, safeguard credit or severity. The viewer splits the accordion into "Needed for the study" and a collapsed "Helps clarify"; record-only gaps are not shown as questions. A small scorer measures the result against an engineer-reviewed DG-004 question key, counting missed necessary questions as well as noise.

**Tech Stack:** Python 3.12 / FastAPI / pytest (`agent/`); React 19 + TypeScript (`src/`); harness prompts (`agent/src/hazop_agent/harness/TASK.md`, `REGION.md`); step 4 prompt and schema (`agent/src/hazop_agent/pipeline/step4/prompts.py`).

**Spec:** `docs/superpowers/specs/2026-12-01-question-quality-and-review-design.md` (decisions D1, D2, D3). The problem and its evidence: `docs/problems/2026-12-01-open-questions-noise.md`. Phase order (user, 2026-12-01): 1 questions → 2 answering → 3 node differences → 4 worksheets → 5 both together.

## Phase status

Phase 1 completed 2026-12-03. The status of every phase (Q1–Q5 and the product roadmap R0–R4) is kept in `docs/ROADMAP.md`. Update it there, not here.

**Phase 1 in detail**
- Tasks 1–7: done (ledger: `.superpowers/sdd/2026-12-01-phase1-question-quality/progress.md`). Fresh DG-004 run (job `…-h20261201t110608z`) scored against the key: required topics 7/7, noise 0, worksheet needs that shouldn't be there 0.
- Hand checks: A1–A6 approved by the user. B1 pass (no Replace button). B3 pass (notes split 10 information needed / 7 actions to verify). B4 pass (0, after key W1 was aligned with decision M1 on 2026-12-03: a pure capacity need is allowed, sizing/set-pressure/back-pressure is not). C5, C7 pass.
- B2 (regenerate keeps edits, skips repeats): first run 2026-12-02 kept every edit but skipped 0 of 17 and added 17 near-duplicates. Fixed by `docs/superpowers/plans/2026-12-02-worksheet-regenerate-dedupe.md` (Revision A: the model sees all of the node's rows; code skips only exact repeats). Re-test 2026-12-03 on the same node (34 rows): 18 drafted → 17 recognised as repeats, 10 new causes added under 7 existing rows, 1 row added (a "not credible" top-filling static row next to the existing static-charge row; judgement: borderline), 0 rows changed or removed, the B2 edits intact. **Pass.**
- Also fixed during Phase 1 checks: the answer fix-up prompt lists the allowed field names and an unknown field is reported as "unknown field X for <type>" (C7 found 9 of 10 proposals dropped for wrong field names).
- Reviews: final reviewer-opus pass on the repeat check and the field list found no hard-requirement bug; its four small findings were fixed. Tests: agent targeted files 238 passed; full default suite 9 known unrelated failures (7 test_parity_js, test_graph and test_server whole-graph sample-id mismatch); `npm run build` ok, `npm run lint` 0 errors / 2 known warnings.

**Left to close Phase 1**
- C9 PASS (user, 2026-12-03, DG-010): H18 N3 accepted then undone, N8 rejected, H6 'add I-10' + 'N2 holds I-10' accepted, manual-1 rejected. The review log and the reviewed data confirm each decision; the I-10 'in no node' error is gone from the current check. UI problems found: accepted cards keep their stale solo-preview errors; the I-10 pair showed no 'Accept together with' (so **C8 fails on live cards**: the group check missed this dependency; it passes only on the e2e fixture); check codes shown raw; nothing warns against accepting all six H6 cards. Logged in docs/review-ideas.md for the Phase 2 UI revamp.
- C6/C8, run 2026-12-03: batch 2dde274f (DG-010 H15, "gauge drains hard-piped into 350-PIT-01", $0.025) gave 4 valid `attribute` cards, 0 dropped (the field-list fix works), and 1 unresolved: the model could not link to the pit because it is outside the question's context (logged in `docs/review-ideas.md`, Phase 2). So C6 was checked with a hand-built connection card (`manual-1` on H15: P-14A gauge drain branch slop-e23, remove D termination slop-e21, add 350-PIT-01 pit-e1; pending, for the owner to view) and the viewer e2e tests: connection cards red dashed / blue / cyan, group "Accept together with", 4/4 passed; server group-error tests 7/7 passed. **C6 and C8 pass on tests; the live model has not yet produced a connection or group card.**
- D14 (what Jev is): open, not blocking.
- Nothing is committed (project rule: commit only when asked).

## Execution (user, 2026-12-01)

Subagent-driven. **Every implementer (task builds, fix rounds) is Sonnet at high effort; Sonnet always writes the code. Every reviewer (task reviews, re-reviews, the final review) is Opus at high effort. Never use Fable.** The controller does not write product code itself.

## Global Constraints

- **No commits or pushes** unless the user asks.
- **Never rewrite or delete anything in `data/`.** Tests copy saved runs into `tmp_path` and skip (with a reason on the same line) when the data is absent. Task 6 *adds* two new files to `data/eval/` (the scorer and the DG-004 key), next to the existing scorers; it changes no existing file.
- **No paid model or harness runs** without asking the user first. Task 7's runs are about $2 each. **Nothing runs on 5977.**
- Never read or edit `agent/.env`. New settings go in `agent/.env.example` (none expected).
- `agent/src/hazop_agent/docs/hazop_samples/` is client data: don't copy from it.
- Python: run commands in `agent/` with `.venv/Scripts/python.exe -m pytest …` (`uv` may not be on the PATH of a fresh shell). Restart `hazop-agent serve` after Python changes.
- Frontend: `npm run build` passes and `npm run lint` stays at its 2 existing warnings.
- **The three tests** (decide whether a missing value is a study input): it changes **credibility** (can the deviation happen?), **safeguard credit** (does a safeguard count?), or **severity / time** (how bad, how fast?). This exact wording is used in both prompts (Tasks 3 and 5).
- **Parameter rule** (the user's flow concern), to be copied verbatim into both prompts:
  > Flow: ask only for the maximum filling / emptying rate, and only where it sets the time from an alarm to a consequence or the load on a vent. Temperature: do not ask for a value for storage at ambient temperature with no heat source; judge it qualitatively (fire exposure, solar). Pressure: ask for vent or relief capacity against the maximum flow, not operating pressure of an atmospheric tank. Level: ask for alarm and trip setpoints and the overflow level when an alarm or trip is to be credited.
- **D1:** purpose is the model's label. Code does not check it. Code assigns purposes only to the questions it derives itself.
- **D2:** one question per gap **per data block or source document**. A gap that spans tanks with different data blocks (on DG-004: TK-01..03 HSD vs TK-04/05 MS) is two questions.

## Review Focus

1. **Old runs without `purpose`.** Questions from runs made before this plan (e.g. the DG-004 job `drawing-cca3b9742e1b-h20261201t040253z`) must still show up. A missing purpose defaults to `needed`, so nothing disappears. Test: Task 2 `test_question_without_purpose_defaults_to_needed`.
2. **A `record` question must never appear as an open item.** It must also not count in `openCount`, or the accordion would never say "No open questions". Test: Task 2 `test_record_questions_are_not_open_items`.
3. **Answers already given to a question whose purpose changes.** Seeding keeps touched items (existing rule). A `record` question with an answer stays visible. Test: Task 2 `test_answered_item_survives_purpose_record`.
4. **Worksheet drafts from before Task 5** have `informationNeeds` without `decides` and no `actionsToVerify`. `notes_text` and the viewer must not crash on them. Test: Task 5 `test_notes_text_reads_old_drafts`.
5. **Replace with no existing rows** must still work: it is a plain first draft. Test: Task 1 `test_replace_on_an_empty_node_still_drafts`.

---

### Task 1: Stopgap: regeneration can no longer delete worksheet rows (D3, risk today)

**Files:**
- Modify: `agent/src/hazop_agent/worksheets.py` (`generate_node_worksheet`, around lines 325–357)
- Modify: `src/components/HazopWorksheet.tsx:316-317` (remove the "Replace with new draft" button and the confirm in `generate`, lines 226–227)
- Test: `agent/tests/test_step4_worksheet.py` (update `test_generating_again_skips_what_is_there_and_replace_starts_over`, add 2 tests)

**Interfaces:**
- Produces: `POST /agent/hazop/studies/{study}/nodes/{node}/generate` with `{"replace": true}` returns **409** with detail `"This node already has worksheet rows. Replacing would delete them, including your edits. Generate without replace to add only new deviations."` when the node has any deviation. When the node has none, it behaves exactly like a plain generate.

- [ ] **Step 1: Write the failing tests.**
  - Rename and change the existing test to `test_generating_again_skips_what_is_there_and_replace_is_refused`. Keep the first two calls and their assertions. Then add: `r = client.post(…, json={'replace': True})`; `assert r.status_code == 409 and 'edits' in r.json()['detail']`; and `len(client.get(f'{API}/studies/{JOB}/worksheet', params={'nodeId': 'p0-node-1'}).json()['deviations']) == 2`, meaning nothing was deleted.
  - Add `test_replace_on_an_empty_node_still_drafts`: `make_job(); fake_model(monkeypatch)`; post with `replace: True`, then `assert r.status_code == 200 and r.json()['added'] == 2`.
- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_step4_worksheet.py -q`. Expected: the two new assertions FAIL.
- [ ] **Step 3: Implement.** In `generate_node_worksheet`, check *before* the model call, so a refused request costs nothing. With `replace`, count the node's deviations (`SELECT COUNT(*) FROM hazop_deviations WHERE study_id=? AND node_id=?`); if more than 0, raise the 409. Keep the existing `DELETE` path only for the zero-row case (where it deletes nothing), or remove it. Add a one-line comment: `# shortcut: replace is refused while rows exist; phase 4 replaces it with proposals the reviewer accepts`.
- [ ] **Step 4: Frontend.** Remove the "Replace with new draft" button and the `replace && !window.confirm(…)` line. `generate()` always calls `generateWorksheet(studyId, nodeId, false)`. Keep `generateWorksheet`'s `replace` parameter (no other caller).
- [ ] **Step 5: Run** the step 4 tests (expected: PASS), then `npm run build` and `npm run lint` (expected: pass, 2 warnings).

### Task 2: Questions carry a purpose and an effect; record-only gaps are not questions (D1)

**Files:**
- Modify: `agent/src/hazop_agent/review/questions.py` (`Question`, `_q`, `load_harness_questions`, `derive_questions`, `open_questions`)
- Modify: `agent/src/hazop_agent/review/api.py` (the `GET /{job}/review` counts)
- Modify: `src/lib/reviewApi.ts` (`Question`)
- Test: `agent/tests/test_review_questions.py`, `agent/tests/test_review_api.py`

**Interfaces:**
- Produces: `Question` gains `purpose: 'needed' | 'clarify' | 'record'` and `effect: str`. `effect` is the model's own words for what the answer changes; it is `''` when unknown.
- `PURPOSES = ('needed', 'clarify', 'record')`. `load_harness_questions`: a missing or invalid purpose gives `'needed'`, and `effect` defaults to `whyItMatters`.
- Derived questions: `interlock` → `needed` (effect `"safeguard credit"`); `identity` → `clarify`; `data` → `clarify`.
- `open_questions(job_id)` returns all questions, including `record`. `GET /review` seeds items **only for `needed` and `clarify` questions**, returns `recordedCount` (the number of `record` questions), and counts `openCount` and `answeredCount` over the seeded items only.

- [ ] **Step 1: Write the failing tests.**
  - `test_question_without_purpose_defaults_to_needed`: `load_harness_questions(RAW, ids)[0]['purpose'] == 'needed'` and its `effect == 'w'`.
  - `test_question_purpose_and_effect_are_read`: raw with `'purpose': 'clarify', 'effect': 'boundary of N2'` maps to exactly those values. An invalid `'purpose': 'urgent'` gives `'needed'`.
  - `test_derived_purposes`: on the DG-004 `parts`, the interlock question is `needed`, and every `identity` question is `clarify`.
  - `test_record_questions_are_not_open_items` (API): write a job `questions.json` with one `needed`, one `clarify` and one `record` question. `GET /review` returns 2 items, `recordedCount == 1` and `openCount == 2`.
  - `test_answered_item_survives_purpose_record`: seed, answer a `needed` item, rewrite its question as `record`, then `GET /review` still lists the answered item.
- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_review_questions.py tests/test_review_api.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** The seeding rule in `store.seed_items` stays unchanged. The API passes it only `needed`/`clarify` questions, so an existing untouched `record` item is dropped by the existing stale-item rule, and a touched one is kept.
- [ ] **Step 4: TypeScript.** Add `purpose` and `effect` to `Question` in `reviewApi.ts`, and add `recordedCount: number` to `ReviewState`.
- [ ] **Step 5: Run** the tests (expected: PASS), then `npm run build`.

### Task 3: The harness asks by purpose, with the parameter rule (D1, D2, flow concern)

**Files:**
- Modify: `agent/src/hazop_agent/harness/TASK.md`. Change the `output/questions.json` section: add the `purpose` and `effect` fields and their rules, and the parameter rule. Change the node shape's `"unverified"` line (around line 136). Change join step 3 and step 7 wording if needed.
- Modify: `agent/src/hazop_agent/harness/REGION.md` (the region file's `questions` field gets the same fields).
- Modify: `agent/src/hazop_agent/pipeline/step3/build_schema.py:118` (the `unverified` description) and `pipeline/step3/build_prompts.py:89` (the same rule for the Workflow path).
- Test: `agent/tests/test_harness_check.py` or a new `agent/tests/test_harness_prompts.py` (wording checks only).

**Interfaces:**
- `questions.json` shape (TASK.md). Every question has:
  - `"purpose": "needed | clarify | record"`;
  - `"effect": "what the answer would change: a boundary, a credible scenario, a consequence or a safeguard assessment (needed); what it would clarify (clarify); '' (record)"`.
- The rules, to put in TASK.md word for word:
  > `needed`: the answer could change a node boundary, a credible scenario, a consequence, or a safeguard assessment (the three tests). `clarify`: it improves understanding, but you can name no specific study effect. `record`: a drafting or documentation gap (line numbers, XX sizes, note leaders, nozzle numbers repeated on typical tanks, materials, civil details). Write it in `notes`, or as a `record` question, never as `needed`. Never invent an effect to justify a question. Ask one question per gap per data block or source document: tanks with different data blocks get separate questions.
  >
  > (plus the **parameter rule** from Global Constraints)
- The node `unverified` rule (TASK.md and `build_schema.py`):
  > Each missing value that passes the three tests, with the test it affects (credibility / safeguard / severity). Other gaps go in `notes`. A gap shared by typical items is listed once, on the first node, with "(also N2, N3)".

- [ ] **Step 1: Write the failing test** `test_harness_prompt_carries_the_question_rules`. Read `TASK.md` and assert that it contains `"purpose"`, `"needed | clarify | record"`, the parameter rule's first sentence and `"per data block or source document"`. Read `build_schema.py`'s `unverified` description and assert that it mentions `"credibility"`.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Edit** the prompts as listed. Keep the existing "Expect fewer than 8 questions per sheet" sentence out: the spec measures coverage, not a count. Remove it.
- [ ] **Step 4: Run** `.venv/Scripts/python.exe -m pytest tests/test_harness_prompts.py tests/test_harness_check.py tests/test_step3_rules.py -q`. Expected: PASS.

### Task 4: The accordion shows "Needed for the study" first and "Helps clarify" collapsed

**Files:**
- Modify: `src/components/ReviewAccordion.tsx`, the row list (around lines 176–198) and `Row` (around lines 60–100)
- Modify: `src/components/ReviewAccordion.css`
- Modify: `e2e/review.spec.ts` (its mocked question gets `purpose: 'needed', effect: '…'`)

**Interfaces:**
- Consumes `Question.purpose`, `Question.effect` and `ReviewState.recordedCount` (Task 2).
- Rendering:
  - The rows of `needed` questions (and every comment item) come first, under the heading **"Needed for the study"**.
  - Then a `<details>` titled **"Helps clarify (n)"**, closed by default, with the `clarify` rows.
  - Each row's body shows **"What it changes:"** `effect` (when not empty) above "Why it matters".
  - The footer line reads **"n documentation gaps recorded, not asked"** when `recordedCount > 0`.
  - The header still shows "n of m answered" over all items.
- [ ] **Step 1: Implement**, reusing the existing `Row` and its classes.
- [ ] **Step 2: Run** `npm run build`, `npm run lint` (2 warnings), and `npx playwright test --config e2e/zoom.config.ts` (the zoom test still passes; its fixture questions have no purpose, which maps to needed). Expected: all pass.

### Task 5: The worksheet asks only for study inputs; everything else is an action (adjustment 2)

**Files:**
- Modify: `agent/src/hazop_agent/pipeline/step4/prompts.py`:
  - `_INFO_NEED` (lines 123–134);
  - `WORKSHEET_SCHEMA` (add `actionsToVerify` next to `informationNeeds`, line 141, and to `required`, line 145);
  - the rule text at lines 183–190 and 229–252;
  - the "Check before you answer" list.
- Modify: `agent/src/hazop_agent/pipeline/step4/generate.py` `notes_text` (line 287)
- Test: `agent/tests/test_step4_worksheet.py` (update `DRAFT` and the `notes_text` assertion; add tests)

**Interfaces:**
- `_INFO_NEED` gains `decides: enum ['credibility', 'safeguard', 'severity']`, which is required.
- `_ACTION = {item: str, source: str, refines: [str]}`; the draft gains `actionsToVerify: [_ACTION]`.
- Prompt rule, replacing "add an information need" at line 248:
  > Add an information need only when the missing input decides credibility, safeguard credit, or severity / time for a row (`decides`). Any other missing detail (sizing of a relief device, inspection or test records, field checks of caps and closures, vendor details) goes in `actionsToVerify`, never in `informationNeeds`.

  Plus the **parameter rule** from Global Constraints, verbatim.
- `notes_text(draft)` lines:
  - notes;
  - then `Information needed ({decides}): {item}; blocks {blocks}; for {refs}; source: {source}`;
  - then `Action to verify: {item}; source: {source}` for each action.

  A missing `decides` prints as `Information needed:` (old drafts). A missing `actionsToVerify` is treated as `[]`.

- [ ] **Step 1: Write the failing tests.**
  - Update `DRAFT` with `'actionsToVerify': []`. `test_the_fake_draft_has_the_shape_of_the_real_schema` must pass against the new schema.
  - Change the existing `notes_text` assertion to include `'decides': 'safeguard'`, giving the line `'Information needed (safeguard): PSV case; blocks relief credit; for D01; source: datasheet'`. Add one action, giving the line `'Action to verify: Earthing records; source: inspection'`.
  - `test_notes_text_reads_old_drafts`: a draft with no `actionsToVerify` and a need without `decides` gives `['n', 'Information needed: PSV case; blocks relief credit; for D01; source: datasheet']`.
  - `test_prompt_carries_the_parameter_rule`: the step 4 prompt text contains the parameter rule's first sentence and `"actionsToVerify"`.
- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_step4_worksheet.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the schema, prompt and `notes_text` changes. No viewer change: the worksheet already shows `notes` as text lines.
- [ ] **Step 4: Run** the step 4 tests. Expected: PASS.

### Task 6: A question scorer and the DG-004 question key (engineer-reviewed)

**Files:**
- Create: `data/eval/score_questions.py` (new file, next to `score_step1.py` / `score_nodes.py`)
- Create: `data/eval/HW037-350-E-PR-DG-004/questions_key.json` (new file; **the user reviews and approves it before Task 7 uses it**)
- Test: `agent/tests/test_score_questions.py` (imports the scorer by path; skipped with a reason when `data/eval` is absent)

**Interfaces:**
- Key shape:
  - `{"sheet": "HW037-350-E-PR-DG-004", "required": [{"id": "Q1", "topic": "…", "any": [regex, …]}], "noise": [{"id": "N1", "topic": "…", "any": [regex, …]}], "worksheetNotNeeded": [{"id": "W1", "topic": "…", "any": [regex, …]}]}`.
  - A required topic is **found** when any regex matches (case-insensitive) the `question` + `effect` text of a `needed` or `clarify` question.
  - A noise topic is **hit** when it matches a `needed` question.
- Draft key content, from the verdicts in `.lavish/dg004-questions/index.html` and the problem doc:
  - **required:**
    - Q1, interlocks I-01..I-04 action: `I-0[1-4]` with `cause|action|C&E|trip`;
    - Q2, vent / vacuum capacity: `vent|breathing|vacuum`;
    - Q3, line-up and tank-to-tank paths: `line-?up|PID-005|N8|receipt and withdrawal`;
    - Q4, drain destinations: `N7|drain`;
    - Q5, fire and gas: `gas detect|F&G|foam`;
    - Q6, maximum filling rate: `(max|maximum|design).{0,20}(receipt|filling|transfer).{0,20}rate`.
  - **noise:**
    - leak-detection pipes;
    - line numbers / XX sizes;
    - note leaders;
    - material of construction asked alone;
    - nozzle numbers repeated across tanks;
    - a temperature value for ambient storage.
  - **worksheetNotNeeded** (must not appear in `informationNeeds`):
    - TRV sizing / back-pressure;
    - trapped liquid volume;
    - earthing records;
    - arrestor inspection;
    - end caps;
    - DH closure.
- `score(questions: list[dict], key: dict, info_needs: list[dict] | None = None) -> dict` returns:
  - `{required: {id: bool}, missed: [id], noise_hits: [{id, question}], counts: {needed, clarify, record}, worksheet_hits: [{id, item}]}`.

  The CLI is `python score_questions.py <questions.json or job dir> <key> [--worksheet <step4-worksheet-*.json>]`. It prints a table and exits 1 if any required topic is missed or any noise or worksheet hit occurs.

- [ ] **Step 1: Write the failing tests** (synthetic, no data needed for the logic):
  - a questions list covering Q1–Q6 with no noise gives `missed == []`;
  - dropping the vent question gives `missed == ['Q2']`;
  - a `needed` question "What are the line numbers of the unlabelled legs?" gives one noise hit;
  - the same text as `record` gives no hit;
  - an info need "TRV-003 sizing basis" gives one worksheet hit.
- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_score_questions.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the scorer, and write the draft key.
- [ ] **Step 4: Baseline (free).** Score the existing DG-004 job's questions (`data/jobs/drawing-cca3b9742e1b-h20261201t040253z/harness/output/questions.json`, read only) and its N2 worksheet (`step4-worksheet-p0-node-2.json`). Record the result in the task report. Expected: required topics mostly found; several noise hits (H8, H9, H13 have no purpose yet, so they read as needed); 6 worksheet hits. This is the "before" picture.
- [ ] **Step 5: Ask the user to review the key** (`questions_key.json`). The key is engineering judgement; per CLAUDE.md, quality checks compare against hand-checked keys. Show it on a Lavish page with each topic and its regexes. Task 7 doesn't run until it is approved.

### Task 7: Measure on fresh runs (paid: ask first)

**Files:** none changed. This task produces a report.

- [ ] **Step 1: Ask the user** to approve the cost:
  - DG-004 and DG-010 harness runs: about $2 each, 15-minute cap, $2.50 cost cap;
  - one N2 worksheet generation on the new DG-004 job.

  Nothing runs on 5977.
- [ ] **Step 2: Run the harness from the command line** (or from the app's Harness option):
  - for each sheet: `uv run python -m hazop_agent.harness <drawing.pdf> --variant B --model gpt-6.2-sol --minutes 15 --max-usd 2.5`, then `hazop-agent import-harness <run_dir>`;
  - then generate the N2 worksheet in the app.
- [ ] **Step 3: Score.**
  - `python data/eval/score_questions.py <new DG-004 job> data/eval/HW037-350-E-PR-DG-004/questions_key.json --worksheet <new step4-worksheet-p0-node-2.json>`.
  - DG-010 has no question key: report its questions grouped by purpose for the user to judge, and offer to draft its key from that review.
- [ ] **Step 4: Report.** Show before and after for DG-004:
  - required found;
  - noise hits;
  - counts by purpose;
  - worksheet hits.

  Include crops for any missed or noisy question, rendered with `render_region`, items boxed and labelled (CLAUDE.md). Say which results are scored against the key and which are judgement (DG-010).

**Pass:**
- DG-004: every required topic found; zero noise hits among `needed`; zero `worksheetNotNeeded` items in `informationNeeds` (they may appear in `actionsToVerify`);
- no question asks for a temperature value;
- flow is asked only as a maximum rate.

A miss or hit means a prompt fix and a re-run (ask first again).
