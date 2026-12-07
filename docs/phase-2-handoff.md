# Handoff · refreshed 2026-12-08 (after Q4)

Read this first in a new chat. It replaces the 2026-12-07 version of this file and `docs/q2-testing-handoff.md` (kept only as history). The status file is `docs/ROADMAP.md`; this file says where to pick up and how.

## Docs to give the new chat (in this order)
1. `docs/phase-2-handoff.md` (this file)
2. `docs/ROADMAP.md`: the one status file (Q track, R track, what is ticked)
3. `docs/superpowers/plans/2026-12-04-persistent-node-ids.md` and `.lavish/q3/index.html`: Q3 plan and examples (history; Q3 is done)
4. `docs/superpowers/specs/2026-12-01-question-quality-and-review-design.md`: decisions D1-D14, M1, M2
5. `docs/review-ideas.md`: UI backlog that feeds the R2.7 revamp
6. `docs/phase-2-plan.md` and `docs/phase-2.html`: the Q2 hand tests and plans (history; all items done)
7. `CLAUDE.md`, `agent/CLAUDE.md`, and the global routing policy (planner-opus -> coder-sonnet -> reviewer-opus for complex work; coder-haiku for cosmetic; never Fable)

## Where the project stands (nothing is committed; last commit `98fc11e`, many changed and new files)
- **Q1 Questions: done 2026-12-03.**
- **Q2 Answering: done 2026-12-04** (per ROADMAP). Includes, from the 2026-12-03 session: general fix-up prompt rules (9 of 10 live outcomes as expected), HT4 pair-by-pair "Accept together with" plus the `POST /review/preview` "Check with others" selection check, HT6 reject memory (`changes.signature`), HT7 `make_card` try/except, HT5 no-change card, and an Opus review whose four findings were fixed (checked by reading the code). Recorded as done afterwards, not verified by the 2026-12-03 session: HT3 distant tagged equipment, HT1 choices / Other / "I don't know" (harness run `B-20261204T033246Z`), HT2a node card with all setpoints, HT2b answer reuse with confirmation.
- **Q3 Node differences: done 2026-12-08.** Both/A/B overlay (D12), multi-node card (D13), persistent node UUIDs (D9). D9 was validated on disposable copies: all six plan checks passed through the API, and checks 1 (rename), 2 (accept then rename) and 6 (ambiguous legacy row, shown as a "legacy worksheet row need owner reconciliation" banner) again in Chrome. Bug found and fixed: `resolve_harness_node_alias` returned the local ID instead of the UUID (`node_identity.py`). Three stale test fixtures updated (`test_review_api`, `test_review_effective`, `test_review_reuse`). Not covered: the UI Accept button for check 2 (accepted through the API), and the viewer does not show the needs-review flag yet (Q4). Tests: `pytest -m "not slow"` gives 505 passed, 9 failed (the known R0.2 failures only).
- **Q4 Worksheets: done 2026-12-08** (13 of 14 hand tests; test 13, a workflow job adds rows directly, was not run). Row origin and edited flags, per-node Generate lock (423), the needs-review flag with clear-by-node and clear-by-edit, notes inside rows with Dismiss, and "Proposed by Generate" cards (Accept / Reject / Undo) for harness jobs. A first Generate on an empty node writes directly. Results with screenshots: `.lavish/q4/index.html`. Plan: `docs/superpowers/plans/2026-12-08-q4-worksheets.md`. Known limits: exact-text memory only (a reworded rejected or deleted cause returns flagged); the lock covers one server process; legacy rows show no origin pill. The migration alters `data/jobs/hazop.sqlite3` on first start: a backup is `data/jobs/hazop.pre-q4.sqlite3.bak`. Tests: `pytest -m "not slow"` 554 passed, 9 known failures; viewer e2e `npx playwright test -c e2e/worksheet.config.ts` 10 passed.
- **Rename is chat-only today** (`edits.rename_node`, label only; UUID, rows and accepted changes stay). The user wants rename in the click-on-element menu with the node name on hover: recorded under R3.

## What remains (in the order the roadmap lists it)
- **Q5:** one history log (D10, same as R3.0); end-to-end test across questions, answers, nodes and worksheets.
- **R0:** record or redo the paid live run (0.1); fix the known failing tests, 7 `test_parity_js`, `test_graph::test_new_pdf_runs_every_step_and_builds_rules_based_nodes`, `test_server::test_upload_runs_the_whole_graph_and_returns_the_consolidated_document` (0.2); tick the checklist (0.3).
- **R1:** export the HAZOP worksheet as xlsx from effective nodes (the actual deliverable).
- **R2:** live harness view, the model's thinking, item inspector, and the review-sidebar revamp (R2.7 inputs are listed in the ROADMAP and `docs/review-ideas.md`).
- **R3:** edit from the drawing (including rename and a name on hover), re-check affected nodes (nothing re-runs automatically).
- **R4:** final cleanup, settle node approach A or B and run the gates (paid), run 5977 last, commit when asked.
- **Small open items:** D14 (what Jev is) unanswered; optional Pydantic model per change type; legacy e2e scenario expects more than 40 questions from a fixture that now returns 9; a resend leaves the earlier `unresolved` card pending beside the new one; a reworded flag on a rejected target is always treated as a repeat (known limit). Where the Q track falls between R1 and R2 is not settled: ask the user which phase is next.

## Working rules the user set
- Live tests, not replay fixtures, except where a failure cannot be forced. Reviewer answers are written like a real reviewer's, never tuned to the prompt; fix the cause generally, never put the test case in the prompt.
- Ask before paid steps (a review batch is ~$0.02-0.06, a harness run ~$1-2). Test answers are labelled TEST ONLY and run on isolated copies of a job, never on `data/`.
- Do not run slow tests (`-m slow`) unless asked; check code by reading instead.
- Show drawing crops (render with `hazop_agent.pipeline.pdf.render_region`) when explaining a drawing or result.
- Don't commit or push unless asked. Never read or edit `agent/.env`.

## Test environment (rebuild in a new session; none of it is in git)
- No test servers or temp copies are left running. Disposable copies were removed on 2026-12-08, and the vite test configs were deleted.
- To test on a copy: copy `data/jobs` (skip `harness-runs/*/runs/*/.venv`, its paths are too long for Windows copy) to a temp folder and run `cd agent; PIPELINE_JOBS_DIR=<copy>\jobs uv run hazop-agent serve --port <port>` (restart after any Python change). Import a harness run with `... uv run hazop-agent import-harness <run dir>`; the job id comes from the run folder name, so copy the run under a new name for each import. Worksheet API: `/agent/hazop/...`; review API: `/agent/jobs/...`.
- Viewer on a spare port: a vite config in the repo root (it needs the repo's `node_modules`) with `root`, `server.port`, `server.fs.allow` for the temp folder, and a `/agent` proxy to the agent port. Delete it afterwards.
- Opening a saved job in Chrome: the file input rejects files outside the session, so fetch the PDF from the dev server (`/@fs/<temp path>/source.pdf`), build a `File` **named like the original PDF** (the saved job is keyed by the file name's slug, e.g. `HW037-350-E-PR-DG-010 Rev B clean (2).pdf`), set it on `input[type=file]` with a `DataTransfer` and dispatch `change`. Set `localStorage['harnessJob:<slug>']` to the job id and reload first. The first dev-server load takes 1 to 2 minutes and the PDF 40 to 60 s.
- `npm run e2e:fast` needs ports 4002 and 5173 free (the Playwright config hardcodes them).

## First steps for the next session
1. Read this file and the ROADMAP; confirm with the user which phase is next (Q5, or R0/R1: the order between the Q track and R1 is not settled).
2. For each task: failing test first, coder-sonnet builds, reviewer-opus reviews the final diff once, live check in Chrome on an isolated copy, show the proposed result to the user.
3. Update `docs/ROADMAP.md` as items change (it is the one status file) and refresh this handoff at the end of the session.
