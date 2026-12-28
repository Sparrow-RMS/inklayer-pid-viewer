# Roadmap and progress

The one place for phases and status. Edit it by hand: tick boxes, change a status, add a line.
Plans hold the detail. This file links to them and only says where each one stands.

Last updated: 2026-12-10 (work now lives on `feat/bots-harness`, built on the Sparrow `bots` branch; plans `docs/superpowers/plans/2026-12-10-*.md`; P0-P7 done and committed, nothing pushed)

**Status words:** Not started · In progress · Done · Open (waiting on a decision) · Paid (ask before running)

## Now / next

- [x] **Q1 Questions**: completed 2026-12-03.
- [x] **Q2 Answering** completed 2026-12-04. The card UI findings from Q1 and Q2 feed the R2.7 revamp.
- [x] **Q3 Node differences** completed 2026-12-08: overlay (D12), multi-node card (D13) and persistent node UUIDs (D9).
- [ ] D14 (what Jev is) is still open. It doesn't block anything.
- [x] **Saved-job matching on open: flow LOCKED 2026-12-09** (hand-tested by the user with screenshots; uncommitted): file name first, then a background byte-hash / content-key match (`pipeline/content_key.py`, `POST /agent/jobs/match`); a same-name changed file shows a toast offering a new run (`src/design/ActionToast.tsx`). Opus-reviewed, findings fixed. Decision tree: `.lavish/pdf-identity/index.html`. Locked flow: (1) file name first, as before; (2) in the background, byte hash then content key (words + positions, line style, rounded geometry, page size; no key for scans or hybrid scans); same bytes under any name or same content loads that harness job with a note in Chat; (3) same name but changed content shows the toast 'Same name, file has changed' with 'Start a new run' (10 s, pauses on hover/focus, green on accept, grey on timeout); (4) choosing Workflow stops the match. Risk accepted by the user: not tried on a real scan or another CAD tool/markup save; a reviewer-markup save counts as changed. Hand-tested on a copy of DG-010 (4 cases).

## How the two tracks fit

The work has two numbered tracks. Each is kept with its own prefix, so "phase 2" is never ambiguous.

- **Q track: review quality.** Order set by the user on 2026-12-01: Q1 → Q2 → Q3 → Q4 → Q5. It came out of R0, when the live review run showed noisy open questions.
- **R track: product roadmap.** Order set by the user on 2026-12-01: R0 → R1 → R2 → R3, with R4 as the final cleanup.

Overlaps (do them once):
- Q5's one history log (D10) is the same work as R3.0.
- The card UI problems from Q1/Q2 belong in the R2.7 revamp.
- Q4's "regenerate proposes changes" is the worksheet half of D3. R1's export must carry its results.

Not settled: where the Q track falls between R1 and R2. Decide here when you pick the next phase.

---

## Q track: review quality

Spec: `docs/superpowers/specs/2026-12-01-question-quality-and-review-design.md` (decisions D1–D14, M1, M2).
Problem write-up: `docs/problems/2026-12-01-open-questions-noise.md`.
Backlog of ideas from the checks: `docs/review-ideas.md`.

### Q1 · Questions: Done 2026-12-03
Plan: `docs/superpowers/plans/2026-12-01-phase1-question-quality.md`. The "Phase 1 in detail" section of that plan holds the test results. Ledger: `.superpowers/sdd/2026-12-01-phase1-question-quality/progress.md`.
- [x] Purpose labels (needed / clarify / record), needed vs clarify split in the viewer
- [x] Worksheet "Information needed" vs "Actions to verify" (B3)
- [x] Question key and scorer. DG-004 scored: 7/7 required topics, 0 noise, 0 wrong worksheet needs (B4)
- [x] Regenerate never deletes (B1). Regenerate skips repeats (B2), via `docs/superpowers/plans/2026-12-02-worksheet-regenerate-dedupe.md`
- [x] Fix-up prompt lists the allowed fields. An unknown field gives a clear reason (C7)
- [x] Hand checks A1–A6, B1–B4, C5–C7, C9 passed
- [~] C6/C8 pass on tests only. The live model hasn't produced a connection or group card. **C8 fails on live cards**, moved to Q2.

### Q2 · Answering: Done 2026-12-04
Starting state, DG-010 test job `hw037-350-e-pr-dg-010-rev-b-clean-2-d6b400884b94-h20261201t105619z` (checked against its `review.json` on 2026-12-03):
- 7 of 23 questions are answered and sent: H3, H6, H7, H10, H14, H15, H18. The answers are invented test values, so this job's study must never be issued. Answer texts: `.lavish/dg010-answers/index.html` (T1–T6), and H15 from the C6 check.
- Cards: 28 in total.
  - Accepted: 2 (H6: add I-10, N2 holds I-10).
  - Rejected: 2 (H15 manual-1, H18 N8).
  - Undone: 1 (H18 N3).
  - Pending: 23.
- Tries used: 1 on each question, except H15, which has used 2.

- [x] Fix the group check: the I-10 interlock pair showed no "Accept together with" (C8 live). Root cause: the DG-010 H6 cards predate the group check (2026-12-02), and the old logic was all-or-nothing, so it pointed at the set that creates the duplicates. Partners are now found pair by pair (`fixup._cards`). Live HT4 on DG-004 (batch `d48feaf8`, $0.055): the add-I-01 card said "Accept together with: set node interlocks N1".
- [x] Warn when accepting cards together creates errors (all six H6 cards → duplicate I-10 / I-12). New `POST /review/preview` plus "Check with others" in the viewer. Live HT4: add + N1 → no new errors; adding an N2 probe card (manual, the model did not propose one) → `[V2-duplicate] I-01 assigned to N1, N2`; nothing applied. Accept add + N1 left N1 as the only node with I-01; undo of the add card undid both. Old pending cards keep their stored `needsCards`; the selection check covers them.
- [x] **HT3:** The fix-up context includes distant tagged equipment as connection destinations. Live DG-004 batch `q2-live-ht3` ($0.0164) produced one proposal from `tk02-e75` to `tk03-e1`. Rejection and readback preserved the baseline network. A separate local API check exercised the connection preview.
- [x] **Q2 answer-scope bug.** The reviewer’s answer determines the requested action and affected items. Use the question and drawing context to interpret references and validate the proposal. Leave parts of the question the answer does not cover open for review. Live DG-004 H17 (batch `15b036d0`) named the TK-02 draw-off and nearby drains. The model created check flags for N1–N5 because all five tanks were in the question context. The N2 flag matched the request. The three live retests below cover the original, ambiguous and explicitly multi-tank answers.
  - **H17 passed the live Chrome retest** (batch `d100e4dd`). The exact original answer yielded one flag for TK-02’s N7 and one unresolved outcome asking for the drain drawing or operating procedure. Accepting the flag in the isolated copy left H17 unresolved.
  - **Ambiguous H17 target failed live** (batch `f2e8f282`). The answer asked to flag an N7 draw-off and explicitly said the tank could not be identified. The model produced the expected unresolved outcome, but also placed an `add_flag` on N1 because the node already held a shared drain issue. Both cards remained pending and nothing was applied. The prompt now requires an identified target for an editable action and rules out using a related node or shared issue as a fallback.
  - **Ambiguous H17 target passed the live retest** (batch `afab53d1`). The same answer kept H17 unresolved and returned one outcome asking for a tank tag, drain identifier, or marked location to identify the draw-off and the drain drawing or procedure to verify its routing and containment. Zero flags, edits, and drops.
  - **The explicit two-tank H17 follow-up passed live** (batch `f915ac1f`). It proposed exactly two flags, on TK-02 N7 (`tk02-e75`) and TK-03 N7 (`tk03-e33`), and left the drain destinations and containment unverified. No connection edits or dropped proposals. Both flags are pending in the isolated run.
- [x] No repeat of rejected proposals (D6): done 2026-12-03 (`changes.signature`; a repeat goes to `dropped`). Live HT6 on DG-004 H17: flag on TK-02 N7 rejected, answer reworded, resent (batch `ht6-b`) → the flag was dropped with "Rejected earlier: not proposed again"; a corrected answer naming TK-03 N7 (batch `ht6-c`) produced a new flag. Known limit: a reworded flag on the same target is always a repeat. Observed: a resend leaves the earlier `unresolved` card pending next to the new one. Add a `no_change(reason)` card (D7): done, see below.
  - **D7 bug, reproduced on DG-004 D1 (batch `6058ac0d`).** The prompt requires an output change per answer and the schema lacks an outcome for confirmed existing data. The reply correctly identified two separate N9 records, then used an N5 flag to record the confirmation. The preview rendered it as a warning. Fix the prompt, schema, review state and read-only outcome card together. Retest the original D1 answer against the same drawing in an isolated copy. Keep D2 (batch `d0425280`) as the control for a tag-check flag explicitly requested by the reviewer.
  - **D1 passed live on the staged fix** (batch `2e191758`). The exact original answer produced one recorded `no_change` outcome, resolved D1, and left the decision log and drawing artifacts unchanged. The baseline N5 flag is still pending in the original job.
  - **Missing-evidence control passed on DG-004 H2 (batch `c757a06c`).** The model distinguished the 18 m tank height from overflow elevation. It saved the answer, left the alarm, trip and overflow values unresolved, and requested the approved level schedule and tank data. Preserve this behavior when adding the no-change outcome.
- [x] **H1 redundant flag:** Live DG-004 retest `q2-live-h1` ($0.0504) used the original `01faefb4` answer and returned one unresolved outcome requesting the approved TK-02 I-04 cause-and-effect entry. The valve links and other fields stayed at baseline.
- [x] **HT1:** Suggested choices, Other and I don't know. DG-004 fresh harness run `B-20261204T033246Z` ($1.922) gave H4 three generated choices. Chromium verified the choices and I don't know after reload on the imported isolated job. The API confirmed that the question stayed open at zero tries, outside the answered count and Send estimate. The custom answer was eligible. The browser review suite also covered replacing and clearing responses.
- [x] **HT2a:** Node cards carry scoped setpoints and overflow elevation. Live DG-004 batch `q2-live-ht2a` ($0.0561) produced one card for each of N1–N3 and left H7 open. Accepting N2 persisted the five supplied values and flagged its worksheet; undo restored the baseline. Tests also cover the original node attribution and worksheet review flag through manual and cached reduced merges.
- [x] **HT2b:** A saved answer with reviewer-confirmed coverage, source revision and mode can prefill a matching question after confirmation. An isolated DG-004 check using recorded follow-up questions verified exact matching, confirm before Send, and stale-source invalidation. Automatic follow-up generation has no production entry point.
- [ ] Optional: Pydantic model per change type, so wrong field names can't be produced
- [x] Wrap the single-card preview in `make_card` in try/except (bug risk). A failed preview now drops only that proposal into the batch's `dropped` with "preview failed". Unit-tested only; a live forced failure is not possible without injecting an error (HT7).
- [x] **Q2 regression checks:** 147 targeted Python tests passed; 5 slow tests were deselected. The review browser spec passed all 22 cases, followed by the added HT2b confirmation case. The legacy all-answered scenario still expects more than 40 questions from a fixture that now returns 9.

### Q3 · Node differences: Done 2026-12-08

Three-part plan and interactive examples: `.lavish/q3/index.html`.

- [x] Both / A (before) / B (after) overlay selector on pending node-move cards (D12). The preview includes the source and destination memberships, and the node list jumps to the changed region. Targeted API and browser tests passed.
  - **Live arrow test, DG-010 H9:** Batch `q3-h9-real` ($0.0211) proposed moving `4"-SWS-002-A25A` from N3 to N1 and left operating release criteria unresolved. Accepting the test move on an isolated copy transferred directional span `p0-span-11` to N1 with the same geometry and direction. The reviewer explicitly named the destination node; the fix-up context now provides that node when it falls outside the local question context.
- [x] One multi-node card with an accept per node (D13)
  - DG-004 H2 groups proposals from the same answer batch, with one independently actionable row per node. Keep existing proposal IDs and decision history, and retain accepted rows beside pending siblings.
  - DG-010 H9 shows the source and destination together with a single decision for the move. The two drawing layers are previews of that one decision.
- [x] Persistent UUID per node (D9) - **validated 2026-12-08**. Implementation plan: `docs/superpowers/plans/2026-12-04-persistent-node-ids.md`. Base and reduced identity, worksheet UUID ownership, canonical review targets, stale-tab write checks, and merge/undo ownership are wired. Legacy rows without lineage remain unbound and appear in the reconciliation list. Validated on disposable copies: all six checks passed through the API (rename/rebuild, accept then rename, merge/undo, same drawing imported twice, migration run twice, ambiguous legacy row), and checks 1, 2 and 6 again in Chrome. Found and fixed one bug (`resolve_harness_node_alias` returned the local ID, not the UUID) and updated three stale test fixtures. Not covered: the UI Accept button for check 2 (accepted through the API), and the viewer does not show the needs-review flag yet (Q4).

### Q4 · Worksheets: done 2026-12-08 (13 of 14 hand tests; test 13 not run)

Merged plan and decisions: `docs/superpowers/plans/2026-12-08-q4-worksheets.md`. Overview and hand-test results with screenshots: `.lavish/q4/index.html`.

Built and checked: backend (`worksheets.py`, `locks.py`, `step4/generate.py`), viewer (`HazopWorksheet.tsx`, `useWorksheetGeneration.ts`, sidebar counts), an Opus review with every finding fixed, `pytest -m "not slow"` 554 passed with the 9 known failures, viewer e2e 10 passed, and a Chrome run on a disposable copy of `data/jobs` with three paid Generates on one node. Test 13 (a workflow job adds rows directly, with no proposals section) is only covered by unit tests: no workflow job was available.

- [x] Row origin and edited flags (D3). A legacy row (no origin) shows no pill even when edited; "Team" appears on rows a person creates.
- [x] Regenerate respects rows and causes the team deleted. Harness jobs propose cards; a first Generate on an empty node writes directly. Rejected, undone and deleted items are not proposed again by exact text; a reworded one comes back flagged "Near a cause the team deleted earlier" (known limit).
- [x] Per-node lock on Generate (`agent/src/hazop_agent/locks.py`, HTTP 423). One server process only.
- [x] Show the `needs review` flag in the viewer, and let the user clear it (button for the node, an edit for one row). A review change re-flags the whole node and marks its waiting cards out of date.
- [x] Put the "Information needed / Action to verify" notes in rows, with Dismiss (counts as an edit).

Not in Q4: re-check affected nodes (R3.1 to R3.3), the history log (Q5), CSV export columns for origin and notes (R1).

### Q5 · Both together: Not started
- [ ] One history log (D10), the same as R3.0
- [ ] End-to-end test across questions, answers, nodes and worksheets

---

## R track: product roadmap

Snapshot page from 2026-12-01: `.lavish/progress-2026-12-01.html`. It has the goals, the R2 mock-up and the risks, and is not updated. This file is current.
The deliverable is the **HAZOP worksheet**. The R phases serve that, or the reviewer's trust in it.

### R0 · Close out the review loop: In progress
Plan: `docs/superpowers/plans/2026-11-30-open-questions-review.md` (its checkboxes were never ticked).
- [~] 0.1 Paid live run (Task 17). Live batches have run since then (C7 69198428, C6 2dde274f, both DG-010), but Task 17 itself isn't recorded as done.
- [ ] 0.2 Fix failing tests. Run the E2E suite twice on recorded replies (Task 16). Tick the plan's boxes. Known failures today: 7 `test_parity_js`, `test_graph::test_new_pdf_runs_every_step_and_builds_rules_based_nodes`, `test_server::test_upload_runs_the_whole_graph_and_returns_the_consolidated_document`.
- [ ] 0.3 Mark H1, H3, H5, H8 and H9 done in `.lavish/pipeline-checklist.html` (not checked since 2026-12-01)
- [x] Question quality: see the Q track (Q1 done)

### R1 · Export the HAZOP worksheet: Not started
- [ ] 1.1 Server: `GET /studies/{id}/export?format=xlsx`, the whole study, built from effective nodes, so accepted changes and merges are included
- [ ] 1.2 Viewer: one "Export worksheet" button replaces the markup Export Excel / PDF. The per-node CSV stays.
- [ ] 1.3 Excel only for now
- [ ] 1.4 Test: an accepted change and a merge both show in the export. Add this to the E2E happy path.

### R2 · Live harness view, the model's thinking, UI revamp: Not started
- [ ] 2.0 Paid test: one DG-010 harness run with `summary: 'detailed'` vs round 2 (8.5 min, $1.27). Keep it only if time and cost stay close.
- [ ] 2.1 Stream the trace live, grouped by sub-agent
- [ ] 2.2 Drawing: each sub-agent's region with its state, and its zooms as dashed boxes
- [ ] 2.2a **Chat shows the run in two layers (decided 2026-12-10).** (1) All the agent's thinking and tool calls go into one **Thinking accordion** per run: collapsed, latest line in the summary, every step inside, "Worked for 11m, $1.03 · n steps" when it ends. (2) A **chat bubble** appears only when it is worth the reviewer's attention: when the agent **zooms into a region** (bubble with the zoomed crop and a dashed box on the drawing, tied to the node) or when its thinking says something useful (a finding, a doubt, a connection it chose). Plain tool calls (`ls`, `read_file`, `render.py`) never get a bubble. Built first, 2026-12-10: the accordion and the error callout for the live harness stream (`handleRunHarness`); the bubbles need the harness to report zooms and "worth showing" notes as typed events, which is the open part of 2.1.
- [ ] 2.2b A failed run is an **error callout**, never a chat bubble (done 2026-12-10, with a plain line for OpenAI 429 / no credits and the raw text under Details).
- [ ] 2.3 Sub-agent tabs with collapsible Thinking blocks and tool calls
- [ ] 2.4 The same Thinking view for the main, chat and fix-up agents
- [ ] 2.5 Item inspector: source sub-agent, zoom, text anchor, connections, node, question, history
- [ ] 2.6 Worksheet rows show the model's notes and reason
- [x] 2.7 **Built 2026-12-08** (uncommitted; plan `docs/superpowers/plans/2026-12-08-ui-redesign.md`, screenshots `docs/ui-screenshots/INDEX.md`): app bar, start screen and sign-up placeholder, dock, node chips and menu, arrows with halo and chevrons, Questions / Changes / Chat sidebar, worksheet view. `npm run e2e:ui` 52 passed, worksheet e2e 10, `e2e/review.spec.ts` 25. Open: V4 (change a node on any item, needs Q5), node rename endpoint (menu shows 'Rename (soon)'), sent-answer history, an unchanged answer is re-sent after 'unresolved' (needs `sendable()` in `agent/.../review/store.py`), per-row Mark reviewed, restyle of the Both/A/B overlay, zoom spec not run here. Design agreed 2026-12-08 (tabs Questions / Changes / Chat, explicit Save, thread under each question, Changes grouped by question, no JSON, no cost estimate; light and dark). Sample: `.lavish/r27/sidebar.html`. Design system built: `src/design/` (tokens, components, icons, README) and `.lavish/design-system/index.html`. Not yet built into the viewer. Viewer design doc (agreed in the Lavish samples, V1 to V4): `docs/superpowers/specs/2026-12-08-viewer-redesign-design.md`. Worksheet design doc (W1 to W4, waiting for approval): `docs/superpowers/specs/2026-12-08-worksheet-redesign-design.md`. No plans written yet. Original scope: redesign the full left review sidebar, including the run view, questions, proposals, decisions, inspector and chat. Inputs from Q1 and Q2:
  - decided cards show the current check, not their stale solo-preview errors;
  - plain-sentence findings instead of raw codes ("ERROR [V2-unassigned] …");
  - a connection card to a far-away item fits both ends in view, or draws a line between them;
  - node card labels sit at the main equipment;
  - review cards show the full change in plain language, with affected item, location, reason and decision status, in place of the raw Before and Proposed JSON panels (DG-004 D2);
  - add an explicit **Save** beneath each review answer and show when it is ready for the separate **Send answers** action;
  - show the agent’s response under the originating question, with the reason, missing information or proposed changes linked to the cards;
  - keep submitted answers visible under the question in order, alongside their agent responses when available. Give reviewers a separate blank field for their next answer, with its own Save action;
  - design a new home for change cards, with a way to find pending proposals and prior decisions and trace them back to their question and answer.

### R3 · Edit from the drawing, re-check: Not started
- [ ] 3.0 One edit history: merge, rename and undo move into the review store, and old `node-edits` are converted (the same as Q5 / D10)
- [ ] Click an item's box to open a tool menu. New change types: `remove_from_node`, `remove_entity`, `delete_node`, `split_node`.
- [ ] Rename from the drawing (user, 2026-12-08): the same click menu also renames the node, and hovering a node's element shows its name. Today rename exists only as a chat tool (`edits.rename_node`); it changes the label only, so the UUID, worksheet rows and accepted changes stay with the node (D9 checks 1 and 2).
- [ ] 3.1 After an edit, re-run the node checks and mark changed nodes stale, with a banner on their worksheet
- [ ] 3.2 "Re-check affected nodes" button, showing the cost estimate first
- [ ] 3.3 Nothing re-runs automatically

### R4 · Final cleanup: Not started
- [ ] 4.1 Open checklist items: N9, N1/N5, W8/W9, then T1/T2/T5 and R1–R4 (`.lavish/pipeline-checklist.html`)
- [ ] 4.2 Settle nodes A (harness) or B (pipeline). Then run gates A1–A3 on DG-004, DG-010 and HSD. Paid.
- [ ] 4.3 Run 5977 last, once the pipeline is final
- [ ] 4.4 Commit when asked
- [ ] 4.6 **Before deployment: remove cost from the UI (user decision 2026-12-11).** The chat's finished line ("Worked for 13m, $1.09"), the live Run button and progress events show dollars while we test. Remove every cost figure users can see (chat summary, stopped/failed lines, progress events, Recent chips if any); keep it in the server log only. Test: no `$` amount anywhere in the UI after a run.
- [ ] 4.5 **Before deployment: provider errors must never reach the user raw (user decision 2026-12-11).** Today a run that hits OpenAI's 429 / `credit_balance_exhausted` shows a friendly line in the chat but also the raw provider message under 'Details' (the viewer matches the raw text to pick the friendly line). Fix: the agent returns **HTTP 500** with a plain error message and a stable error code (e.g. 'provider_out_of_credits': 'The model service has no credits left. Ask an admin to add credits, then run again.'), **logs the full raw error on the server** (agent log, with run id), and the viewer shows only that message: no raw system or provider text, no 'Details' with the raw error, no string-matching on provider messages. Applies to every model path (harness run, workflow run, review Send, generate worksheet, chat, 3D). Test: a mocked 429 gives a 500 with the friendly message, the raw text appears only in the server log and never in the response body.

---

## Other plans and logs
- Small viewer fixes, 2026-12-02: `docs/superpowers/plans/2026-12-02-card-zoom-fix.md`, `docs/superpowers/plans/2026-12-02-change-labels.md`
- Harness extraction results log: `docs/PROGRESS.md`
- Ideas not yet planned: `docs/review-ideas.md`
- Nothing has been committed since 98fc11e.
