# Migrate our work onto `sparrow/bots`

Status: planned 2026-12-10, nothing executed. Planner: planner-opus. Update `docs/ROADMAP.md` when a phase starts or ends.

## Decisions (user, 2026-12-10)
1. Bring in **everything from bots first** (auth, roles, comments, Portal, Upload, Recent, Bots panel, 3D, xlsx, survey), run it as-is, then **replace piece by piece** with our redesign. Nothing from bots is dropped (comments, auth and the other features must survive the redesign).
2. The `ds-` worksheet redesign is still wanted, after Q4 is in bots' `HazopWorksheet`. It may touch the comment cells' DOM only if the comment UI keeps working (`data-anchor="kind:id"`, `.ws-text`, scroller ref).
3. Sidebar becomes tabs: **Chat (bots' ChatPanel) / Questions / Changes**. `e2e/toolbar.spec.ts` measures `.chat-panel`: update its selector, keep its intent (no scroll at 1280).
4. Export: bots' revamped export is the correct direction. Copy its decisions as they are (Export Excel, the dock's export icon). This supersedes the 2026-12-01 "export = HAZOP worksheet only" rule.
5. Review loop roles: Send and harness runs = admin; answer questions, Accept/Reject = admin + member; viewer = read.
6. Recent drawings lists harness runs, labelled with a chip, opened with review changes applied.
7. Anthropic provider: harness and worksheets are OpenAI-only for now.
8. xlsx export keeps bots' columns (no notes, no needs-review flag).
9. Rename the review loop's "Comment on selection" to **"Ask about selection"** (avoids clashing with worksheet comments).
10. `docs/HSD Piping P&ID 01 of 03 1.pdf` stays out of the WIP commit.

## Facts that shape the plan
- Merge base with bots: `98fc11e`. A dry-run merge of our committed HEAD conflicts in 22 files (see rules below); the uncommitted tree adds more.
- The locked dock is **not** on `sparrow/bots`: it is commit `09786ac` on `feat/dock-cleanup-recommendations` (one ahead of bots, fast-forward). It brings `e2e/toolbar.spec.ts`, `ViewerToolbar.css`, Recommendations, NodeChip, `fuzzy.ts`. New branch = bots + `09786ac`.
- Roles/comments/auth are already in bots (PR #12). Our `SignUpPage.tsx`, `Root.tsx`, `src/lib/reviewer.ts` are dropped; `docs/DEPLOY-HANDOFF.md` stays removed.
- Our Q4 `_tree` shape is a superset of bots': keep ours as the one canonical shape. Only `worksheet_xlsx.build_xlsx` changes (group by `nodeUuid or nodeId`, label `currentNodeLabel or nodeLabel`).
- With the default OpenAI provider `results_dir == job_dir`, so existing `data/` needs no migration. The merged worksheet DB migrates whatever it opens, irreversibly: **never point merged code at the team's `data/`**; use copies via `PIPELINE_JOBS_DIR` and `HAZOP_DB`.

## Phases
"Ours" = the WIP commit from P0. Each phase is its own commit on the new branch (if commits are allowed) and ends with its check.

**P0 Safety (main session).** Commit "WIP ui-redesign" on `feat/ui-redesign` (PDF excluded), `git branch backup/ui-redesign-2026-12-10`. New worktree: `git worktree add C:/Apoorav/inklayer-pid-viewer-bots -b feat/bots-harness sparrow/bots`, then `git merge --ff-only 09786ac`. Check: `git log --oneline -3` shows 09786ac on 628771d. Rollback: delete worktree and branch.

**P1 Baseline.** No edits. Record bots' passing tests: `cd agent && uv sync && uv run pytest -q`; `npm ci && npm run build && npm run lint && npx playwright test e2e/toolbar.spec.ts`.

**P2 Backend infrastructure (coder-sonnet).** `pipeline/{jobs,llm,pdf,network}.py`, `graph/nodes.py`, `pipeline/step4/generate.py`, `node_identity.py`, `pipeline/content_key.py`, `locks.py`, `pipeline/edits.py`, `pyproject.toml`, `uv.lock` (`uv lock`), `.env.example`, `.gitignore`. Files bots never touched: `git checkout backup/ui-redesign-2026-12-10 -- <files>`. Check: `uv run pytest tests/test_pdf.py test_network.py test_graph.py test_jobs.py test_job_match.py test_content_key.py test_node_identity.py test_llm_usage.py test_providers.py test_step3_*.py test_edits_and_chat.py test_library.py test_plant_scene.py test_survey.py`.

**P3 Worksheets (coder-sonnet).** `worksheets.py`, `worksheet_xlsx.py`, `cli.py`, worksheet tests. Check: `uv run pytest tests/test_worksheets.py test_worksheet_q4.py test_step4_worksheet.py test_comments.py test_worksheet_xlsx.py test_roles.py test_streaming.py`.

**P4 Harness, review, server (coder-sonnet, after P3).** `harness/**`, `harness_runner.py`, `review/**`, `server.py`, fixtures, tests. `review/effective.py` imports `worksheets.mark_needs_review`, so after P3. Check: `uv run pytest tests/test_review_*.py test_harness_*.py test_score_questions.py test_server.py test_auth.py test_access.py test_bots.py`, then full `uv run pytest`. **One reviewer-opus pass over P2-P4**: list every route in `review/api.py`, `harness_runner.py`, `worksheets.py` with its role.

**P5 Frontend libs and configs (coder-sonnet; parallel with P2-P4).** `package.json` (+ scripts `e2e`, `e2e:fast`, `dev2`, `e2e:ui`), `package-lock.json` (via `npm install`), `playwright.config.ts` (bots' mock config + `testIgnore` for real-agent specs and `ui/**`; ours moves to `e2e/live.config.ts`, global-setup creates and signs in an admin), `src/main.tsx` (+ `design/*.css` imports), `src/lib/{hazopApi,reviewApi,harnessApi}.ts` (use `agentFetch`; stop sending `user`), delete `reviewer.ts`, add `src/design/*` and our `src/lib/*` helpers. Check: `npm install && npm run build && npm run lint`.

**P6 Review and Q4 UI in bots' shell (coder-sonnet, after P5).** Bots' shell stays as it is (Portal, Upload, Recent, locked Toolbar, Bots, 3D, comments). `App.tsx` base is 09786ac; port from the WIP: harness run, match flow (locked, do not change), review state, zoom/focus helpers, `drawNodeRoutePreview`, selection, `useWorksheetGeneration`, nodeUuid plumbing; hide run/review controls by role via `useRole`. Sidebar = tabs Chat / Questions / Changes (decision 3). `HazopWorksheet.tsx` base is 09786ac; add Q4 pieces (ProposalCard, notes, "Mark node reviewed", row edits, legacy attach). Rename "Ask about selection". Recent drawings: harness runs with a chip. Mocks for `/agent/jobs/*`, `/agent/harness/*`, proposals in `e2e/mockAgent.ts`. Check: `npm run build && npm run lint && npx playwright test e2e/toolbar.spec.ts comments.spec.ts commentPrompt.spec.ts admin.spec.ts member.spec.ts recommendations.spec.ts`, then `npx playwright test -c e2e/worksheet.config.ts` and `npm run e2e:ui`. **One reviewer-opus pass over P5-P6.**

**P7 Replace with the redesign, step by step (after P6 is green).** Order: tokens and `ds-` components, sidebar, AppBar, Dock, StartScreen, worksheet restyle (W1-W4). After each step bots' features (auth, comments, Bots, 3D, Recent, xlsx) must still work. Gate every step: `toolbar.spec` green at 1280, `comments.spec` green. Detail to be planned when P6 is done.

Live e2e (`review.spec`, `scenarios.spec`) need the real agent and a copy of `data/`: ask before running.

## Per-file resolution rules
Backend
- `pdf.py`: take bots; keep both tests in `test_pdf.py`.
- `llm.py`: bots base (multi-provider) + re-add `structured_call(..., with_usage=True)` returning `(parsed, usage)`; Anthropic usage `{'input', 'cached', 'output'}` summed over the repair turn. `review/fixup.py` needs it.
- `jobs.py`: combine. Use `results_dir` + `write_json_atomic`; `read_manifest(job_id, provider_name=None)` via `_read_json`; `list_jobs` via bots' `read_manifest`. A harness job id (`{slug}-{sha12}-h{run}`) always resolves to `job_dir` (regex on the id).
- `graph/nodes.py`: keep bots' `usable()` branches; inside them skip `write_artifact` for step3/consolidate; then our identity block; then `if status == 'computed': ensure_job(..., model=llm.model_name())`. Keep bots' ingest fallback and trace `failedPages`.
- `network.py`: combine. Bots' `_visible`, SHX lettering skip, `HAIRLINE_WIDTHS`, `trace_document` try/except; ours `PIECE_MIN`, `ARROW_SLENDER`, `_title_tables`, vertical pentagon skip, `node_routes`. If a count assertion shifts, escalate; never loosen it.
- `step4/generate.py`: take ours, add bots' no-network-page guard (`_links` returns `[]`; skip "Pipe links" text).
- `server.py`: bots base + ours. `RUN_LOCK` replaces `_run_lock` (health too). Mount `review_router` with `writes_need(<admin, member>)`, `harness_router` with `writes_need('admin')`, `/agent/jobs/match` with `current_user`. Keep `apply_saved_edits` inside bots' `_stream`.
- `worksheets.py`: ours base + bots'. Comment tables in `_SCHEMA`, `executescript(_USERS_SCHEMA + _SCHEMA)` before our migration; `sweep_anchors(conn)` after every `DELETE FROM hazop_*` (`_delete`, `_revert`, grep for more); add xlsx routes; generate = our synchronous preflight (real 422/404/409) then bots' `_drafts` task share keyed by `(study, uuid or node_id)` around `_generate_locked`, returned as `StreamingResponse(json_when_done(task))` with `require('admin')`; drop the 423; `DecideIn.user`/`AttachIn.user` become `Depends(current_user)` storing `{id, name}`.
- `cli.py`: call `_generate_locked`, not the route.
- `node_identity.py`: DB at `jobs.results_dir(job_id) / 'node-identities.sqlite3'`.
- `review/api.py`: `current_user` replaces body user.
- `.gitignore`, `.env.example`: union. `pyproject.toml`: bots' deps + `deepagents` + our pytest `addopts`/`markers`. `uv.lock`: take bots', run `uv lock`.
- `test_step4_worksheet.py`: union; our 423 test becomes "second request waits"; a 409 during save now arrives as HTTP 200 `{"error": {"status": 409, ...}}`; bots' replace tests are void.

Frontend
- `hazopApi.ts`: union (`agentFetch`, `agentError`, `downloadWorksheetXlsx`, `addRecommendation(owner)` + our Q4 types/calls); `generateWorksheet` turns body `{error: {status, detail}}` into `ApiError(status)`.
- `ChatPanel.tsx`: take 09786ac (role gating, `display`, `data-node-number`), now hosted as the Chat tab.
- `App.tsx`, `HazopWorksheet.tsx`: as in P6.
- `package-lock.json`: take bots', `npm install`.

## Risks
- Routes added without an auth dependency are open. Reviewer lists every route with its role.
- Stacked `network.py` heuristics can shift counts on real sheets; unit tests will not show it; check against a copy of `data/eval`.
- Generate semantics change (423 becomes "wait"; 409 inside HTTP 200).
- Worksheet DB migration is in place and irreversible (see Facts).
- Bots' `library.saved_nodes`, `plant_scene`, `bots/tools` read raw step3, so harness jobs show without accepted review changes there.
- Each provider mints its own node uuids (identity DB is per `results_dir`), so worksheet rows saved under one provider are invisible under the other, not shared (accepted, decision 7: OpenAI-only; review Send and estimate refuse under another provider).

## Not checked
Auto-merged tests (`test_graph`, `test_step3_*`), `vite.config.ts`, `index.css`.
