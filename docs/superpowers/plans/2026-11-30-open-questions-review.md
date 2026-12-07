# Open Questions Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a harness run, the reviewer answers the harness's open questions and pins comments on the drawing, sends them as one batch, gets typed changes back as cards in the chat, and accepts or rejects each one with a red (before) / blue (after) zoom. The run itself is started from the app with a Harness / Workflow selector.

**Architecture:** A new backend package `hazop_agent/review/` holds the questions, the review state, the typed changes, the rebuild of harness-shaped output into pipeline artifacts, and the one-call fix-up pass. Each harness run is imported as its own job, and its harness-shaped output is copied into the job. Accepted changes are applied to a copy and rebuilt with the existing harness assemble and check code into `*-reviewed` artifacts, which step 4, the edits layer and the chat read in place of the originals. The viewer gets an open-questions accordion above the chat input, change cards in the chat, a crop panel for the zoom, and a Run selector. A new `harness_runner` starts the harness as a separate process.

**Tech Stack:** Python 3.12, FastAPI, pytest (asyncio auto), OpenAI Responses API via `pipeline/llm.py`, PyMuPDF; React 19 + Vite + TypeScript, inklayer-react; Playwright for the end-to-end tests (new dev dependency).

**Spec:** `docs/superpowers/specs/2026-11-30-open-questions-review-design.md` (approved 2026-11-30). Mockups: `.lavish/review-mockup/design.html`, `.lavish/review-mockup/review-screen.html`.

## Global Constraints

- **No commits or pushes** unless the user asks (project rule). Where the template has a commit step, stop at "tests pass".
- Never write to `data/` (team data). Tests use `jobs_dir` (tmp `PIPELINE_JOBS_DIR`) and copy anything from `data/` into tmp first. Skip a test, never fail it, when its saved data is absent (`pytest.skip`, as `conftest.copy_job` does).
- Never read or edit `agent/.env`. New settings go in `agent/.env.example`: `REVIEW_MODEL` (default `gpt-6.2-sol`), `REVIEW_REPLAY_DIR`, `REVIEW_RECORD_DIR`, `HARNESS_MODEL` (default `gpt-6.2-sol`), `HARNESS_VARIANT` (default `B`), `HARNESS_MINUTES` (default `15`), `HARNESS_MAX_USD` (default `2.5`), `HARNESS_COMMAND` (test-only override of the harness command).
- **No paid model calls** in any task except Task 17, and Task 17 only after the user says yes. **Nothing runs on 5977.**
- The original harness run folder and the job's base artifacts (`step1`, `step1-network`, `step1b-sheet`, `step3`) are never modified after import.
- Change cards: red dashed = before, blue = after. 3 tries per item; after the 3rd unresolved try the item is `locked`.
- The user identity is the viewer's `REVIEWER` (`src/App.tsx:19`, `{id: 'local-reviewer', name: 'Reviewer'}`). The viewer sends it as `user: {id, name}` on every write.
- Do not change `server/` (the reference JS pipeline).
- Python commands run in `agent/`: `uv run pytest ...` (if `uv` isn't on PATH, use `.venv/Scripts/python.exe -m pytest ...`). Frontend checks run in the repo root: `npm run build`, `npm run lint`.
- Only run checks for the part you touched (project rule): backend tasks run their pytest files; frontend tasks run build and lint.

## Review Focus

1. **The agent's output is untrusted.** `questions.json` or a fix-up reply can name ids that don't exist, or be malformed JSON. The import and the fix-up must turn these into `unresolved` / "no location" entries, never crash or drop them silently. Tests: Task 3 `test_questions_with_unknown_ids_have_no_location`, Task 5 `test_unknown_entity_becomes_unresolved`, Task 8 `test_malformed_reply_marks_batch_failed_and_returns_tries`.
2. **Two sends of the same batch** (double click, retry after a dropped stream) must not call the model twice or count tries twice. Test: Task 8 `test_resend_same_batch_id_returns_saved_result_without_model_call`.
3. **An accepted change makes a merge or rename stale**, or would empty a node. The node must not disappear, and the reviewer is warned before accepting. Tests: Task 5 `test_move_that_empties_node_is_refused`, Task 7 `test_card_warns_when_merge_would_be_set_aside`.
4. **Undo of a change that a later change depends on.** The later change is undone with it and reported. Test: Task 6 `test_undo_takes_dependent_changes_with_it`.
5. **The harness process dies, hangs or exceeds its cap**, or the browser closes during the run. The run status must say so, the lock must be released, and the viewer must be able to reattach. Tests: Task 10 `test_failed_harness_releases_lock_and_reports`, `test_status_survives_client_disconnect`.

---

## Phase 1: Backend foundations (questions, changes, rebuild, store)

### Task 1: `structured_call` can return token usage

**Files:**
- Modify: `agent/src/hazop_agent/pipeline/llm.py:37-53`
- Test: `agent/tests/test_llm_usage.py`

**Interfaces:**
- Produces: `structured_call(*, system, content, schema, schema_name, model=None, with_usage=False)`. With `with_usage=True` it returns `(parsed: dict, usage: {'input': int, 'cached': int, 'output': int})`; otherwise unchanged (parsed dict).

- [ ] **Step 1: Write the failing tests.** `test_structured_call_returns_usage_when_asked` monkeypatches `llm.get_client` with a fake whose `responses.create` returns an object with `output_text='{"a": 1}'` and `usage` (`input_tokens=100`, `input_tokens_details.cached_tokens=40`, `output_tokens=7`). Assert `await structured_call(..., with_usage=True) == ({'a': 1}, {'input': 100, 'cached': 40, 'output': 7})`. `test_structured_call_default_unchanged` asserts the default return is `{'a': 1}`.
- [ ] **Step 2: Run** `uv run pytest tests/test_llm_usage.py -q`. Expected: FAIL (unexpected keyword `with_usage`).
- [ ] **Step 3: Implement** the `with_usage` keyword. A missing `usage` attribute gives zeros.
- [ ] **Step 4: Run** `uv run pytest tests/test_llm_usage.py tests/test_step4_worksheet.py -q`. Expected: PASS.

### Task 2: Import each harness run as its own job

**Files:**
- Modify: `agent/src/hazop_agent/harness/import_job.py` (whole file), `agent/src/hazop_agent/cli.py` (`import-harness` prints the new id)
- Test: `agent/tests/test_harness_import.py` (update the existing first test, add new ones)

**Interfaces:**
- Produces: `import_run(run_dir, pdf=None, artifacts_dir=None) -> str` (job id). `pdf` defaults to `run_dir/'input'/'drawing.pdf'`. The job id is `f"{jobs.job_id_for(pdf_name, data)}-h{run_dir.name.split('-', 1)[-1].lower()}"` (for example `drawing-cca3b9742e1b-h20261130t055040z`). The pdf name comes from `run.json['pdf']` when present, else `pdf.name`.
- Produces: the job folder holds a `harness/` copy, with the same layout `load_step1` and `build_nodes` read: `harness/input/{drawing.pdf,text_items.json,page.json,revised.json}` and `harness/output/{entities,interlocks,nodes,questions}.json` (each copied only if it exists). Manifest keys: `harnessRun` (absolute run path, informational), `source: 'harness'`, `fileName`.
- Produces: `jobs.harness_dir(job_id) -> Path` (= `job_dir(job_id) / 'harness'`), added to `pipeline/jobs.py`.

- [ ] **Step 1: Write the failing tests.**
  - `test_each_run_gets_its_own_job`: two run folders, `B-20261130T010101Z` and `B-20261130T020202Z`, with the same PDF → two different job ids, both ending in their run stamp. Neither equals `jobs.job_id_for(pdf.name, data)`.
  - `test_reimport_same_run_raises`: importing the same run twice raises `FileExistsError`.
  - `test_import_copies_harness_inputs_and_outputs`: after import, `jobs.harness_dir(job)/'output'/'entities.json'` exists and equals the run's file. A missing `questions.json` is simply absent.
  - `test_import_never_touches_existing_pipeline_job`: create a pipeline job `jobs.job_id_for(name, data)` with a `step1` artifact, import a run of the same PDF, and assert that job's files are byte-identical before and after.
  - Update `test_import_links_harness_artifacts_to_worksheet_job` to the new id rule.
- [ ] **Step 2: Run** `uv run pytest tests/test_harness_import.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the new `import_run` and `jobs.harness_dir`. Keep the PDF-mismatch check and its error text "does not match".
- [ ] **Step 4: Run** `uv run pytest tests/test_harness_import.py -q`. Expected: PASS.

### Task 3: Open questions (harness-written and code-derived)

**Files:**
- Modify: `agent/src/hazop_agent/harness/TASK.md` (new output 4 `output/questions.json`, plus one bullet in "How to work" step 7), `agent/src/hazop_agent/harness/REGION.md` (region file gains `"questions": [...]`; the reply lists them), the join step text in TASK.md step 3 ("merge the regions' questions into `output/questions.json`, one per gap")
- Create: `agent/src/hazop_agent/review/__init__.py`, `agent/src/hazop_agent/review/ids.py`, `agent/src/hazop_agent/review/questions.py`
- Test: `agent/tests/test_review_questions.py`

**Interfaces:**
- Produces (`ids.py`): `IdMap.from_step1(step1: dict, step3: dict) -> IdMap` with `.entity_to_agent(pid) -> str|None`, `.entity_to_pipeline(aid) -> str|None`, `.node_to_local(node_id) -> str|None`, `.node_to_pipeline(local_id) -> str|None`. Step 1 entities carry `agentId`; step 3 nodes carry `hazop.localId`.
- Produces (`questions.py`): `Question` TypedDict `{id, source: 'harness'|'derived', kind, question, whyItMatters, assumedMeanwhile, entityIds: list[pipeline id], nodeIds: list[pipeline node id], interlockRefs, located: bool}`. `KINDS = ('identity','connection','interlock','data','boundary','node')`.
- Produces: `load_harness_questions(raw: dict, ids: IdMap) -> list[Question]` (ids `H1..`); `derive_questions(step1: dict, sheet: dict, step3: dict, interlocks_raw: dict) -> list[Question]` (ids `D1..`); `open_questions(job_id) -> list[Question]` (harness first, then derived, deduplicated).
- The questions.json shape in TASK.md is copied verbatim from the spec section 1.

- [ ] **Step 1: Write the failing tests.** They use the saved DG-004 run `data/eval/HW037-350-E-PR-DG-004/runs/B-20261130T055040Z` (`step1.json`, `sheet.json`, `step3.json`, `output/interlocks.json`) via a fixture `dg004_run` that skips if the folder is missing.
  - `test_derived_interlock_without_action`: one `interlock` question per undefined ref, and refs `I-01`..`I-04` all appear. "I-01" lists 4 entity ids (`p0-h200`, `p0-h322`, `p0-h482`, `p0-h595`).
  - `test_derived_duplicate_tags`: a question of kind `identity` for `FA-004` (entities `p0-h34`, `p0-h584`) and one for `FA-005` (`p0-h304`, `p0-h443`).
  - `test_derived_unverified_values_grouped`: node `unverified` entries with the same text before the first ":" (e.g. "Shell material of construction") become **one** `data` question whose `nodeIds` has all 5 nodes.
  - `test_harness_questions_map_ids`: raw `{"questions":[{"id":"Q1","kind":"identity","question":"q","whyItMatters":"w","assumedMeanwhile":"a","entityIds":["tk01-fa4"],"nodeIds":["N1"],"interlockRefs":[]}]}` → `entityIds == ['p0-h34']`, `nodeIds == ['p0-node-1']`, `located is True`.
  - `test_questions_with_unknown_ids_have_no_location`: entity id `nope` → dropped from `entityIds`, `located is False`, the question is kept.
  - `test_derived_duplicate_of_harness_question_removed`: a harness question with kind `interlock` and entities equal to the I-01 set removes the derived I-01 question.
  - `test_malformed_questions_file_is_ignored`: `{"questions": "x"}` → `[]`.
- [ ] **Step 2: Run** `uv run pytest tests/test_review_questions.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `ids.py` and `questions.py`. Undefined interlocks: an `interlock_ref` entity whose tag has no row in the sheet's `interlockTable.interlocks`. Duplicate tags: the same normalized tag (`pipeline/step1/extract.normalize_tag`) on two or more entities of category `equipment|instrument|valve|fitting` that are not each other's `connectsTo`.
- [ ] **Step 4: Edit** TASK.md and REGION.md as listed. Keep the existing rule "Stop as soon as both checks pass". Questions are written in the same pass as nodes.json, not in a new pass.
- [ ] **Step 5: Run** `uv run pytest tests/test_review_questions.py tests/test_harness_check.py -q`. Expected: PASS.

### Task 4: Rebuild harness-shaped output into pipeline artifacts

**Files:**
- Create: `agent/src/hazop_agent/review/rebuild.py`
- Test: `agent/tests/test_review_rebuild.py`

**Interfaces:**
- Consumes: `harness.check_nodes.load_step1(run_dir, file_name, diagnostics)`, `build_nodes(run_dir, doc, step1, network_doc)`, `report(step1, built)`, `harness.check_entities.check(out, text_items)`.
- Produces: `rebuild(work_dir: Path, file_name: str) -> Rebuilt`. `Rebuilt` is a TypedDict: `{step1, network, sheet, step3: dict|None, findings: list[{severity: 'error'|'warning', text}], errors: int}`. `work_dir` has the `harness/` layout from Task 2. `findings` = check_entities errors and warnings + `report` ERROR/WARNING lines.
- Produces: `materialize(job_id, outputs: dict[str, dict], dest: Path) -> Path`. It copies `harness/input` into `dest/input`, writes `outputs` (`{'entities': ..., 'interlocks': ..., 'nodes': ...}`) into `dest/output/`, and returns `dest`.

- [ ] **Step 1: Write the failing tests.** `test_rebuild_matches_saved_run`: on a tmp copy of the DG-004 run, `rebuild(...)['step3']['totals']['nodes'] == 5`, and the entity count equals the saved `step1.json` total. `test_rebuild_reports_new_error`: delete one node's `entityIds` in a copy of `nodes.json` → `errors > 0` and a finding mentions coverage.
- [ ] **Step 2: Run** `uv run pytest tests/test_review_rebuild.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** both functions. Diagnostics passed to `load_step1`: `{'source': 'review'}`.
- [ ] **Step 4: Run** the same command. Expected: PASS.

### Task 5: Typed changes: check and apply

**Files:**
- Create: `agent/src/hazop_agent/review/changes.py`
- Test: `agent/tests/test_review_changes.py`

**Interfaces:**
- Produces: `CHANGE_TYPES = ('set_connection','set_tag','set_field','add_flag','move_to_node','set_node_value','set_interlock','add_interlock','set_node_interlocks','unresolved')`.
- Produces: `Change` TypedDict `{id, type, itemId, reason, evidence, drawingDisagrees: bool, target: dict, value: dict}`, with ids in **agent space** (entity `tk01-fa4`, node `N1`, interlock `I-01`). `target` and `value` per type:
  - `set_connection`: target `{entity}`, value `{add: [ids], remove: [ids]}`
  - `set_tag`: target `{entity}`, value `{tag}`
  - `set_field`: target `{entity}`, value `{field: 'type'|'description'|'category'|'attribute', key?: str, value: str}`
  - `add_flag`: target `{entity}` or `{node}`, value `{text}`
  - `move_to_node`: target `{entities: [ids]}`, value `{node}`
  - `set_node_value`: target `{node}`, value `{field: 'designIntent'|'designConditions.pressure'|'designConditions.temperature'|'designConditions.material'|'boundaryFrom'|'boundaryTo'|'reliefSetPressure', key?: str, value: str, source: str}`
  - `set_interlock`: target `{ref}`, value `{field: 'kind'|'text'|'causeTags'|'finalElementTags', value}`
  - `add_interlock`: target `{ref}`, value `{kind, text, causeTags, finalElementTags}`
  - `set_node_interlocks`: target `{node}`, value `{add: [refs], remove: [refs]}`
  - `unresolved`: target `{}`, value `{reason, needed}`
- Produces: `check_change(change: dict, outputs: dict) -> Change` returns the change, or an `unresolved` change whose `value.reason` names the problem. `apply_change(outputs: dict, change: Change) -> dict` is pure and returns new outputs (deep copy). `touched(change) -> set[str]` is the agent ids the change touches (for dependencies and fingerprints).

- [ ] **Step 1: Write the failing tests** (on a tmp copy of the DG-004 run's outputs):
  - `test_set_connection_adds_and_removes`: `tk01-fa4` connects to `tk01-e7` after add; the remove of a present id works.
  - `test_unknown_entity_becomes_unresolved`: target entity `zz-1` → `type == 'unresolved'`, `value.reason` contains `zz-1`.
  - `test_move_that_empties_node_is_refused`: moving every entity of N2 to N1 → `unresolved` with reason containing "empty".
  - `test_add_interlock_requires_drawn_symbol`: `add_interlock` for `I-01` succeeds (I-01 is a drawn `interlock_ref` entity) and adds a row with `source: 'reviewer'`; `I-99` → `unresolved`.
  - `test_set_node_value_material`: `designConditions.material` set to `CS` on N1 with source → `nodes[0].designConditions.material == 'CS'` and `designConditions.source` contains the source.
  - `test_apply_is_pure`: the input outputs dict is unchanged after `apply_change`.
- [ ] **Step 2: Run** `uv run pytest tests/test_review_changes.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `add_flag` on an entity appends to an `attributes` entry `{key: 'reviewFlag', value: text}`; on a node it appends to `consistencyFindings` with `check: 'other'`. `set_tag` with `{tag: 'as printed'}` keeps the tag (only a flag goes with it).
- [ ] **Step 4: Run** the same command. Expected: PASS.

### Task 6: Review store (items, tries, batches, change log, undo)

**Files:**
- Create: `agent/src/hazop_agent/review/store.py`
- Test: `agent/tests/test_review_store.py`

**Interfaces:**
- Artifact name `review`. Shape: `{items: {id: Item}, batches: {batchId: Batch}, cards: {changeId: Card}, log: [LogEntry]}`.
  - `Item`: `{id, kind: 'question'|'comment', questionId|None, text, answer, entityIds, nodeIds, area|None, tries: int, status: 'draft'|'sent'|'resolved'|'unresolved'|'locked', updatedBy, updatedAt}`
  - `Batch`: `{id, itemIds, status: 'running'|'done'|'failed', startedAt, endedAt, model, usage, costUsd, error|None, cardIds}`
  - `Card`: `{id, batchId, itemId, change: Change, status: 'pending'|'accepted'|'rejected'|'undone'|'stale', findings: [..], warnings: [str], pipelineIds: [str], decidedBy, decidedAt}`
  - `LogEntry`: `{changeId, action: 'accept'|'reject'|'undo', user, at, before, after, fingerprint}`
- Produces: `MAX_TRIES = 3`; `load(job_id) -> dict`; `save(job_id, state)`; `seed_items(job_id, questions)` (one item per question, idempotent); `set_answer(job_id, item_id, text, user)`; `add_comment(job_id, text, entity_ids, area, user) -> Item`; `sendable(state) -> list[Item]` (answered or commented, status draft or unresolved, `tries < MAX_TRIES`); `start_batch(job_id, batch_id, item_ids) -> (Batch, created: bool)`; `finish_batch(job_id, batch_id, cards, usage, cost, model)`; `fail_batch(job_id, batch_id, error)` (gives tries back); `decide(job_id, change_id, action, user) -> Card`; `undo(job_id, change_id, user) -> list[changeId]`; `accepted_changes(state) -> list[Change]` (in order).
- Item status rules are copied from the spec section 2: a try is one send; resolved if at least one card is accepted; unresolved if all cards are rejected or `unresolved`; locked after the 3rd try when not resolved.

- [ ] **Step 1: Write the failing tests** (`jobs_dir` fixture, a fake job with a `review` artifact):
  - `test_start_batch_counts_one_try_per_item`
  - `test_start_batch_same_id_is_idempotent`: the second call returns `created=False`, and tries are unchanged.
  - `test_fourth_send_refused_item_locked`: after 3 batches whose cards are all rejected, the item is `locked` and `sendable` excludes it.
  - `test_resolved_when_any_card_accepted`
  - `test_fail_batch_gives_tries_back`
  - `test_undo_takes_dependent_changes_with_it`: accept A (touches `tk01-fa4`), accept B (touches `tk01-fa4`), undo A → returns `[A, B]`, both `undone`, and the log has two `undo` entries with the user.
  - `test_decide_is_idempotent`: accepting twice gives one log entry.
- [ ] **Step 2: Run** `uv run pytest tests/test_review_store.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Writes go through `jobs.write_artifact`. A module-level `asyncio.Lock` is not needed here (the API serializes per job, Task 9).
- [ ] **Step 4: Run** the same command. Expected: PASS.

### Task 7: Effective result: rebuild on accept, read everywhere

**Files:**
- Create: `agent/src/hazop_agent/review/effective.py`
- Modify: `agent/src/hazop_agent/pipeline/jobs.py` (add `read_effective`), `agent/src/hazop_agent/pipeline/edits.py:123-128` (`current_document` reads `read_effective(job_id, 'step3')`), `agent/src/hazop_agent/pipeline/step4/generate.py:98,109,110,163,164` (use `read_effective`), `agent/src/hazop_agent/worksheets.py` (a `needsReview` flag on deviations of changed nodes; see Step 3)
- Test: `agent/tests/test_review_effective.py`

**Interfaces:**
- Produces: `jobs.read_effective(job_id, name) -> dict` reads `f'{name}-reviewed'` if present, else `name`. `REVIEWED = ('step1','step1-network','step1b-sheet','step3')`.
- Produces: `effective_outputs(job_id) -> dict` (base harness outputs + accepted changes); `refresh(job_id) -> Rebuilt` (materialize into `job_dir/'review'/'effective'`, rebuild, write the four `-reviewed` artifacts; if no change is accepted, delete them); `preview(job_id, changes) -> (Rebuilt, new_findings: list)` (findings not present in the current effective result); `merge_warnings(job_id, change) -> list[str]` ("this will set aside your merge of N2 + N3" for each `node-edits` merge whose fingerprint the change would alter).
- Worksheet marking: `worksheets.mark_needs_review(study_id, node_ids)` sets a new nullable column `needs_review` (text: reason) on `deviations` of those nodes; the existing migration pattern in `worksheets._connect` adds the column.

- [ ] **Step 1: Write the failing tests:**
  - `test_refresh_writes_reviewed_artifacts_and_leaves_base`: accept a `set_node_value` change, then `refresh` → `step3-reviewed` has the new material, and the bytes of `step3.json` are unchanged.
  - `test_read_effective_falls_back_to_base`
  - `test_step4_inputs_use_reviewed_step1`: after accepting `set_field` on an entity description, `node_inputs(...)` text contains the new description.
  - `test_card_warns_when_merge_would_be_set_aside`: create a merge of N2 + N3 via `edits.merge_nodes`, then a `move_to_node` from N2 to N1 → `merge_warnings` returns one warning naming N2 and N3.
  - `test_accept_marks_worksheet_rows_needs_review`
  - `test_stale_change_set_aside`: accept a change, then alter the touched entity in the job's `harness/output/entities.json` copy (simulating a rebuilt base) → `refresh` marks the card `stale`, leaves it out of the effective result, and reports it.
- Fingerprint: `fingerprint(outputs, change) -> str` is the sha256 (first 12 hex) of the JSON of the entities, nodes and interlock rows in `touched(change)`, taken from the outputs the change was accepted on. It's stored on the log entry; `refresh` recomputes it against the base + earlier accepted changes and marks the card `stale` on mismatch.
- [ ] **Step 2: Run** `uv run pytest tests/test_review_effective.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Accept, reject and undo call `refresh` when the accepted set changed.
- [ ] **Step 4: Run** `uv run pytest tests/test_review_effective.py tests/test_edits_and_chat.py tests/test_step4_worksheet.py tests/test_worksheets.py -q`. Expected: PASS.

## Phase 2: Fix-up pass, API, harness from the app

### Task 8: The fix-up pass (one structured call, recorded replies)

**Files:**
- Create: `agent/src/hazop_agent/review/fixup.py`, `agent/src/hazop_agent/review/prompts.py`
- Modify: `agent/.env.example` (`REVIEW_MODEL`, `REVIEW_REPLAY_DIR`, `REVIEW_RECORD_DIR`)
- Test: `agent/tests/test_review_fixup.py`, fixtures `agent/tests/fixtures/review/replies/*.json`

**Interfaces:**
- Consumes: `structured_call(..., with_usage=True)` (Task 1); `pipeline.pdf.render_region`, `to_data_url`; `harness.__main__.PRICES`, `cost_usd`; `IdMap` (Task 3); `check_change` (Task 5); `store` (Task 6); `effective.preview`, `merge_warnings` (Task 7).
- Produces: `FIXUP_SCHEMA` (a strict JSON schema: `{changes: [{itemId, type, reason, evidence, drawingDisagrees, target: {...}, value: {...}}]}`. The free-form `target` and `value` are modelled as `{key, value}` arrays, per the `structured_call` docstring); `build_context(job_id, items) -> {'parts': list, 'estTokens': int, 'crops': int}`; `estimate(job_id, items) -> {'tokens': int, 'usd': float}`; `batch_key(items) -> str` (sha256 of the sorted `(item id, answer or text, entityIds)`, first 16 hex); `async run_pass(job_id, batch_id, user) -> Batch`.
- Behaviour of `run_pass`: `store.start_batch` (if not created, return the saved batch, with no model call) → context → reply = `REVIEW_REPLAY_DIR/<batch_key>.json` if that setting is set (missing file = batch failed, "no recorded reply"), else `structured_call(model=REVIEW_MODEL or 'gpt-6.2-sol')`; if `REVIEW_RECORD_DIR` is set, write the reply there → `check_change` each → `preview` → cards (with `findings`, `warnings`, `pipelineIds`) → `finish_batch`. Any exception → `fail_batch` and re-raise.
- Context per spec section 3: pinned entities + one-hop neighbours + their nodes + related interlock rows + crops (union box of each item's entities, padded by 0.02 of the page, `render_region(page, region, 1600)`), and the legend lines whose key appears in those entities' tags. No chat history.

- [ ] **Step 1: Write the failing tests:**
  - `test_batch_key_is_stable_and_order_free`
  - `test_replay_reply_produces_cards`: fixture reply `fa004_c1.json` (`set_connection` on `tk01-fa4`, plus `add_flag` on `tk05-e44`) → 2 cards `pending` with `pipelineIds` `['p0-h34', ...]`.
  - `test_resend_same_batch_id_returns_saved_result_without_model_call`: monkeypatch `structured_call` to raise; the second `run_pass` with the same id returns the same card ids.
  - `test_malformed_reply_marks_batch_failed_and_returns_tries`: reply `{"changes": "x"}` → batch `failed`, item tries back at 0.
  - `test_context_has_no_whole_sheet`: every crop's region area < 0.25 of the page.
  - `test_drawing_disagrees_flag_kept_on_card`
- [ ] **Step 2: Run** `uv run pytest tests/test_review_fixup.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The system prompt in `prompts.py` states the rules: return only typed changes, one or more per item, or `unresolved` with what is needed; never ask questions; the drawing wins on geometry (set `drawingDisagrees` and explain in `evidence`); use only the ids given.
- [ ] **Step 4: Run** the same command. Expected: PASS.

### Task 9: Review API

**Files:**
- Create: `agent/src/hazop_agent/review/api.py`
- Modify: `agent/src/hazop_agent/server.py` (include router; move `_run_lock` to new `agent/src/hazop_agent/locks.py` as `RUN_LOCK`, used by `/agent/run` and Task 10)
- Test: `agent/tests/test_review_api.py`

**Interfaces:**
- Router `APIRouter(prefix='/agent/jobs')`. Every write body carries `user: {id, name}`. One pass at a time per job: `locks.job_lock(job_id) -> asyncio.Lock`.
  - `GET /{job}/entities` → `[{id, tag, category, type, bbox, routes}]` from `read_effective(job,'step1')`
  - `GET /{job}/review` → `{questions, items, batches, cards, log, openCount, answeredCount}` (seeds items from `open_questions` on first call)
  - `PUT /{job}/review/items/{item}` `{answer, user}` → item (409 if locked)
  - `POST /{job}/review/items` `{text, entityIds, area, user}` → item
  - `POST /{job}/review/estimate` → `{tokens, usd, items}`
  - `POST /{job}/review/send` `{batchId, user}` → NDJSON stream: `{type:'started', batchId, items}`, `{type:'done', batch, cards}` or `{type:'error', message}`. The pass runs in `asyncio.create_task`, held in a module dict, so a dropped client doesn't cancel it.
  - `POST /{job}/review/cards/{change}/accept|reject|undo` `{user}` → `{cards, effectiveNodes: edits.current_document(job)}` (after Task 7 that reads `step3-reviewed` when present, with node-edits on top)
  - `POST /{job}/review/manual` `{itemId, change, user}` → card (for locked items; same check as model changes, `batchId: 'manual'`)
  - `GET /{job}/crop?x&y&w&h` → PNG from `render_region` on `jobs.source_path(job)`

- [ ] **Step 1: Write the failing tests** (FastAPI `TestClient`, `jobs_dir`, a job imported from a tmp copy of the DG-004 run, `REVIEW_REPLAY_DIR` = fixtures):
  - `test_review_lists_derived_questions`
  - `test_send_streams_started_then_done`
  - `test_send_survives_client_disconnect`: start the send, close the response after `started`, await the task, then `GET /review` shows the cards.
  - `test_accept_returns_effective_nodes`
  - `test_put_answer_on_locked_item_is_409`
  - `test_crop_returns_png`
- [ ] **Step 2: Run** `uv run pytest tests/test_review_api.py tests/test_server.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.

### Task 10: Start the harness from the app

**Files:**
- Create: `agent/src/hazop_agent/harness_runner.py`
- Modify: `agent/src/hazop_agent/server.py` (include its router), `agent/.env.example` (`HARNESS_*`)
- Create: `agent/tests/fixtures/fake_harness.py` (stub: copies a given saved run folder into the expected `runs/<variant>-<stamp>/` and replays its `trace/events.jsonl` with short sleeps; exit code from argv)
- Test: `agent/tests/test_harness_runner.py`

**Interfaces:**
- `POST /agent/harness/run?fileName=` (body: PDF) → NDJSON: `{type:'started', runId}`, `{type:'progress', message, elapsedS, costUsd}`, `{type:'result', jobId}` or `{type:'error', message, offerWorkflow: true}`. 409 while `RUN_LOCK` is held.
- `GET /agent/harness/runs/{runId}` → `{runId, status: 'running'|'done'|'failed', startedAt, elapsedS, costUsd, message, jobId|None}`.
- The PDF is saved to `jobs_root()/'harness-runs'/<job_id_for(name,data)>/drawing.pdf`. The command is `HARNESS_COMMAND` split by spaces if set, else `[sys.executable, '-m', 'hazop_agent.harness', pdf, '--variant', V, '--model', M, '--minutes', N, '--max-usd', USD]`, started with `asyncio.create_subprocess_exec`. A watcher task (not tied to the HTTP request) waits for exit, reads `run.json`, calls `import_run` (Task 2), stores the status in memory and in `harness-runs/.../status.json`, and releases `RUN_LOCK`. Progress = new lines of `trace/events.jsonl` turned into short messages (`describe_event(line) -> str|None`); cost from the last usage seen.

- [ ] **Step 1: Write the failing tests** with `HARNESS_COMMAND` = the stub on a tmp copy of the DG-004 run:
  - `test_harness_run_streams_progress_and_imports_job`: the result `jobId` ends with the run stamp, and `GET /agent/jobs/{jobId}/review` works.
  - `test_failed_harness_releases_lock_and_reports`: stub exit code 1 → `error` with `offerWorkflow: true`; a following `/agent/run` isn't 409.
  - `test_status_survives_client_disconnect`: close the stream after `started` → the status reaches `done`.
  - `test_second_run_while_running_is_409`
- [ ] **Step 2: Run** `uv run pytest tests/test_harness_runner.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest tests/test_harness_runner.py tests/test_server.py -q`. Expected: PASS.

## Phase 3: Viewer

### Task 11: API clients

**Files:**
- Create: `src/lib/reviewApi.ts`, `src/lib/harnessApi.ts`

**Interfaces:**
- `reviewApi.ts`: types `Question`, `ReviewItem`, `Card`, `ReviewState`, `Entity` (mirroring Task 6 and Task 9); `getReview(jobId)`, `getEntities(jobId)`, `putAnswer(jobId, itemId, answer)`, `addComment(jobId, text, entityIds, area)`, `estimate(jobId)`, `sendBatch(jobId, batchId, onEvent)` (NDJSON, same reader pattern as `chatApi.sendChat`), `decideCard(jobId, changeId, action)`, `manualChange(jobId, itemId, change)`, `cropUrl(jobId, box)`. Each write adds `user: REVIEWER` (import `REVIEWER` after moving it from `App.tsx:19` to `src/lib/reviewer.ts`).
- `harnessApi.ts`: `runHarness(pdf: ArrayBuffer, fileName, onEvent)`, `getHarnessRun(runId)`.
- [ ] **Step 1: Implement**, then run `npm run build` and `npm run lint`. Expected: both pass.

### Task 12: Harness / Workflow selector next to Run

**Files:**
- Modify: `src/App.tsx` (Toolbar: a `<select>` with `Workflow` and `Harness` next to "Run HAZOP pipeline"; `handleRun` branches; progress lines go to the chat as assistant text messages; on `result` it loads the job: nodes from `GET /agent/jobs/{job}/review` → `effectiveNodes`, or step 3 via the existing paint path; on `error` with `offerWorkflow`, a chat message with a "Run Workflow instead" button)
- [ ] **Step 1: Implement.** Store the last `runId` in `localStorage` (wrapped in try/catch). On load, if that run is `running`, show its status and poll `getHarnessRun` every 5 s until it ends.
- [ ] **Step 2: Run** `npm run build` and `npm run lint`. Expected: pass.

### Task 13: Open-questions accordion above the chat input, and selection

**Files:**
- Create: `src/components/ReviewAccordion.tsx`, `src/components/ReviewAccordion.css`
- Modify: `src/components/ChatPanel.tsx` (render `ReviewAccordion` between the message list and the input; new props `review: ReviewState | null`, `onAnswer`, `onSend`, `onFocusItem`), `src/App.tsx` (load the review for harness jobs; selection)
- Behaviour (spec section 7): one `<details>` row per item; a green tick when it has an answer; "try n of 3"; locked rows show "Edit by hand" (opens the Task 15 form); header "n of m answered" + "Send answers (est. $x)"; "No open questions" when none are open (and the chat says the review is complete, without calling `sendBatch`). Opening a row calls `onFocusItem`: the App paints that item's entity boxes as temporary rect annotations (reusing `annotationFromNode` helpers) and scrolls the viewer to them.
- Selection: a "Comment on selection" toolbar toggle. While it's on, a rectangle the reviewer draws with InkLayer's own rect tool (`onAnnotationAdded`) is turned into page fractions, and entities whose `bbox` or any route segment intersects it become the selection. A prompt row in the accordion takes the comment text and calls `addComment`. The drawn rectangle is then removed.
- [ ] **Step 1: Implement.**
- [ ] **Step 2: Run** `npm run build` and `npm run lint`. Expected: pass.

### Task 14: Change cards in the chat, and the red/blue zoom panel

**Files:**
- Create: `src/components/ChangeCard.tsx`, `src/components/ZoomPanel.tsx`, `src/components/ZoomPanel.css`
- Modify: `src/components/ChatPanel.tsx` (new `ChatMessage` kind `'cards'` with `cards: Card[]`), `src/App.tsx`
- Behaviour: Send → user message "Sent n answers · est. $x" → `sendBatch`. On `done`, an assistant message "Done. k changes to review, u not resolved." plus a `cards` message. Each card shows type, item, affected nodes, before → after (with `<s>` and `<ins>`), new findings, warnings, and Accept / Reject. Clicking a card opens `ZoomPanel`: an `<img src={cropUrl(union box padded 0.02)}>` with an SVG overlay in the crop's coordinates; before = red dashed (`#ff5a52`, dash `10 6`), after = blue (`#3d8bff`). For `set_connection`: before = the routes and boxes of the removed connections, after = the added ones. For entity and node changes: the box. Data-only changes show an old → new table and no image. Accept or reject calls `decideCard` and repaints the nodes from `effectiveNodes`. When no card is `pending`, an assistant message sums up the accepted, rejected and still-open items.
- On load (and after a reconnect), cards come from `GET /review` (`pending` cards render again), so a reload shows the same cards.
- [ ] **Step 1: Implement.**
- [ ] **Step 2: Run** `npm run build` and `npm run lint`. Expected: pass.

### Task 15: Hand-edit form for locked items

**Files:**
- Create: `src/components/ManualChangeForm.tsx`
- Behaviour: for a locked item, a small form: pick a change type (the 9 non-`unresolved` types), the target from the item's own entities and nodes (a select), and the value fields from Task 5's table → `manualChange` → the card appears in the chat like a model card.
- [ ] **Step 1: Implement.**
- [ ] **Step 2: Run** `npm run build` and `npm run lint`. Expected: pass.

## Phase 4: End-to-end tests

### Task 16: Playwright suite for the five scenarios (recorded replies)

**Files:**
- Modify: `package.json` (devDependency `@playwright/test`, script `"e2e": "playwright test"`)
- Create: `playwright.config.ts` (two `webServer`s: `uv run hazop-agent serve` in `agent/` with `PIPELINE_JOBS_DIR=<tmp>`, `REVIEW_REPLAY_DIR=agent/tests/fixtures/review/replies`, `HARNESS_COMMAND=<python> agent/tests/fixtures/fake_harness.py <saved run>`; and `npm run dev`), `e2e/setup.ts` (copies the DG-004 saved run from `data/eval/...` into tmp and imports it with `import_run`; skips the whole suite if it is absent), `e2e/review.spec.ts`, `e2e/run-selector.spec.ts`
- Create: `agent/tests/fixtures/review/replies/<batch_key>.json` for each scripted batch, hand-written valid typed changes (no live call), plus `agent/tests/test_review_scoring.py`
- Scenarios (spec Testing table), each with scripted answers in `e2e/script.ts`:
  1. Happy path: answer the I-01 question ("High-level trip, closes the tank inlet XV-101"), pin a comment on the TK-01 vents, check the estimate is shown → send → confirmation then completion messages; cards present; items `sent`, try 1.
  2. No open questions: a fixture job whose `review` artifact has every item `resolved` → "No open questions", the chat says complete, and no request goes to `/review/send` (assert with `page.on('request')`).
  3. All answered → every row ticked → send → cards in the chat → click a card → the zoom panel shows a red dashed and a blue element → accept one and reject one → the node list repaints, and the closing summary names one accepted and one rejected.
  4. Stream break: close the page as soon as the `started` event arrives, then open it again → the same cards are shown (from `GET /review`). Resending the same batch id (call `sendBatch` from the page with the stored id) returns the saved batch, and `GET /review` still shows `tries == 1` for its items.
  5. 4th answer: answer and send the same item 3 times with replies that are all `unresolved` → the 4th Send is disabled for it, the row shows "Edit by hand", and the manual form creates a card.
  6. Selector: `Harness` streams the stub's progress and opens the new job; `Workflow` calls `/agent/run` (asserted via the request URL).
- `test_review_scoring.py`: for the scripted accepted changes of scenarios 1 and 3, `score_step1.score(read_effective(step1), key_dir)` and `score_nodes` are each ≥ the base scores (the scorers are imported from `data/eval/` by path; the test is skipped if absent).
- [ ] **Step 1: Install** `npm install -D @playwright/test` and `npx playwright install chromium`.
- [ ] **Step 2: Write** the specs and the reply fixtures. Generate the fixture file names by running `batch_key` on the scripted items (a small helper `agent/tests/fixtures/review/make_keys.py`).
- [ ] **Step 3: Run** `npm run e2e` **twice**. Expected: all pass both times with the same results. Then run `uv run pytest tests/test_review_scoring.py -q`. Expected: PASS.

### Task 17: One live run (paid, ask first)

- [ ] **Step 1: Ask the user** for the go-ahead, stating the expected cost (2 batches ≈ $0.20–0.40 on `gpt-6.2-sol`).
- [ ] **Step 2: Run** scenarios 1 and 3 with `REVIEW_REPLAY_DIR` unset and `REVIEW_RECORD_DIR=agent/tests/fixtures/review/live` (`npx playwright test e2e/review.spec.ts -g "happy path|all answered"` with `E2E_LIVE=1`; in live mode the specs assert structure only: at least one card per item, every card's ids exist, and an `add_interlock` or `set_interlock` for I-01 exists).
- [ ] **Step 3: Report** the results to the user with crops (`render_region`, per CLAUDE.md) of each accepted change, boxed and labelled with red before and blue after, and the real cost from the batch records.
