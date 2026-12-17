# UI-flow map for the open multi-tenant test cases

Built 2026-12-14 by a read-only planner pass on branch `multi-tenant/phase-3`. Nothing was run. Paths are relative to the repo root. Line numbers drift: if a reference is off, grep the symbol.
Case IDs refer to `Hazops-multitenant-testing(Test cases).csv`.

## Operator console

### OP-1 Sign-in `/operator/login` (Operator.tsx:542)
1. `#op-email`, `#op-password`, button "Sign in" (Operator.tsx:55-60) -> POST `/agent/operator/login` (operators.py:152-162).
2. OK: `/operator`, heading "Organisations". Bad: `role=alert` "wrong email or password" (operators.py:160). Many failures: 429 "too many failed sign-in attempts; try again later" (auth.py:451).
3. Token in localStorage `inklayer.operator.session`, 8 h (operators.py:47, operatorApi.ts:27). Any 401 -> `/operator/login` (operatorApi.ts:42-46).

### OP-2 Organisations list and search `/operator` (Operator.tsx:543)
1. Load: GET `/agent/operator/tenants` (operators.py:170-174, ordered by name); "Loading…" meanwhile.
2. Stat cards "Organisations / Active / Suspended or ended / Users" (Operator.tsx:456-461).
3. Search box "Search organisations" (Operator.tsx:488): **client-side only** (Operator.tsx:455), matches name and region, no API call. Empty: "No organisation matches that search"; footer "Showing N of M".
4. Row: status pill Active/Suspended/Contract ended (Operator.tsx:291-295); "Users / seats"; "HAZOP runs" `runsUsed / runLimit|∞` plus "None left" (Operator.tsx:497).

### OP-3 Create organisation
1. "New organisation" (Operator.tsx:473). Fields: "Organisation name", "First admin's email", "Seats", "Contract end", "HAZOP pipeline runs" (`#op-runs`), "Region" (Operator.tsx:120-132).
2. "Create and get link" -> POST `/agent/operator/tenants` (operators.py:177-192). Shows read-only "Admin invite link" and "<name> created.". Duplicate name / email with an account: 409 in `role=alert`.
3. Admin opens `/signup?token=`, "Name", "Password", "Create account" (Portal.tsx:164-175) -> POST `/agent/auth/signup` (auth.py:532).

### OP-4 Seats, runs, contract end
Row menu "Actions for <org>" (Operator.tsx:501) -> "Seats, runs and contract" (Operator.tsx:504). `#op-edit-seats`, `#op-edit-end`, `#op-edit-runs`, "Save" -> PATCH `/agent/operator/tenants/{id}` (operators.py:195-218). Client always sends all three (Operator.tsx:184): last save wins. Notice "<name> updated.".

### OP-5 Suspend / reactivate
Row menu "Suspend"/"Reactivate" (Operator.tsx:507-509), `window.confirm`. PATCH `{status}` (operators.py:195). User's next request: 401 CLOSED (auth.py:352-354); next login 403 (auth.py:476-477).

### OP-6 API keys dialog
1. Row menu "API keys" (Operator.tsx:505) -> GET `.../tenants/{id}/api-keys` (operators.py:245).
2. "New key name" + "Make key" -> POST (operators.py:252); secret in "New API key", once.
3. "Revoke" (confirm) -> DELETE `.../api-keys/{key_id}` (operators.py:261). Last key with shared key off: 409.
4. Checkbox "Accept the shared app key" -> PATCH `{sharedKey}` (Operator.tsx:245-255). Off with no own key: 409 (operators.py:212-213).
5. Close: "Close" and "Close dialog" X (Operator.tsx:73, 287). F95 (dialog off-screen at 1280x720) fixed in src/Portal.css, unverified in browser.

### OP-7 Billing `/operator/billing` (tab "Billing", Operator.tsx:302)
1. "Month" input (type=month, Operator.tsx:389) -> GET `/agent/operator/billing?month=YYYY-MM` (operators.py:323-327; SQL 303-320). Cards "Cost, <Month YYYY>", "Model calls", "Drawings run", "Organisations using AI". Unpriced warning "N call(s) went to a model with no price" (Operator.tsx:401-402); rows "+N unpriced".
2. "CSV" (Operator.tsx:390) -> GET `/agent/operator/billing.csv?month=` (operators.py:330-345), file `inklayer-billing-YYYY-MM.csv`, columns per-feature USD, "calls without a price", "cost (USD)" (4 decimals).
3. "Six-month history for <org>" (Operator.tsx:414) -> GET `.../tenants/{id}/billing?months=6` (operators.py:348-378); "By model" table; unpriced shows "No price".

### OP-8 Operator sign-out
"Sign out" (Operator.tsx:307): clears localStorage only (operatorApi.ts:31-34, 69); no server call.

## Client app

### CL-1 Sign-in `/login` (Portal.tsx:370)
"Email", "Password", "Sign in" (Portal.tsx:117-124) -> POST `/agent/auth/login` (auth.py:465-480). Wrong: 401 "wrong email or password". Suspended or contract ended: 403 "your organisation's access is suspended; contact your admin or Sparrow support" (auth.py:288; same text for both, F2/3/11). Own key needed: 403 OWN_KEY_NEEDED (auth.py:289). OK -> `/team`; JWT 12 h (auth.py:67, 319-322); every request re-reads user, role, org (auth.py:337-362).

### CL-2 Sign-out
Profile menu "Sign out" (Portal.tsx:318-319) -> `signOut` (Portal.tsx:362-366) -> `clearToken` (authApi.ts:41). **No server call; token valid until exp.** Other tabs follow via `storage` event (Portal.tsx:351).

### CL-3 Role gating
- Team `/team` (Portal.tsx:254-302). Admin: "Invite member", stats, "Search team members", "Filter by role", row menu "Set role"/"Remove member". Member/viewer: "What each role can do".
- Admin-only APIs: GET `/agent/users` (auth.py:583), PATCH/DELETE `/agent/users/{id}` (600, 616), POST `/agent/invitations` (552).
- Disabled-button tooltip: "Viewers/Members can't do this" (role.tsx DENIED): Run HAZOP pipeline (App.tsx:88), Upload (UploadScreen.tsx:54,70), Chat send (ChatPanel.tsx:383,394), Node Accept/Reject/Undo (ChatPanel.tsx:276-278), Worksheet draft (HazopWorksheet.tsx:346,351), Node merge (NodeMergeMenu.tsx:55), 3D (Plant3DView.tsx:182, PlantNodes3D.tsx:189,203), Study package (StudyPackage.tsx:47).
- Server: `require('admin')` 403 "your role (member) can't do this" (auth.py:373-379); `writes_need` (auth.py:382-388): worksheets/comments admin+member (server.py:117-118); study package/3D/library admin (server.py:119-120); run/chat admin (server.py:132, 254).
- Client: 403 fires FORBIDDEN_EVENT -> re-read `/auth/me` (agentClient.ts:53; Portal.tsx:349); generic "Your role can't do this." (agentClient.ts:68).

## Run pipeline and queue

### RUN-1 Fresh run `/viewer`
1. Upload PDF. Optional "Max nodes" (App.tsx:73-81, placeholder "auto"): set -> `step3-consolidated`, empty -> `step3` (run_queue.py:54-55).
2. "Run HAZOP pipeline" (App.tsx:88) -> POST `/agent/run?fileName=&maxNodes=` (server.py:130-149). Non-PDF: 400 "request body must be a PDF".
3. `run_queue.enqueue` (run_queue.py:121-140): `runs.claim` takes a slot (runs.py:41-53), PDF saved to `<tenant>/.queue/<runId>/`, row added, `queued` event. Status text "Queued: N of your organisation's run(s) ahead. It starts on its own; you can keep working." / "Queued: waiting for a free slot…" (App.tsx:601-604).
4. Worker `_start_what_fits`/`_pick` (run_queue.py:188-219): `PIPELINE_CONCURRENCY` (default 2), `PIPELINE_PER_ORG` (default 1), least-recently-served org first. Events: `started`, "Starting the HAZOP pipeline…", `run{cached:false}` (progress panel, button "Running… view progress"), "Pipeline running… <step> <status>" (App.tsx:605-616).
5. Done: "Pipeline finished." + rule-check report, nodes painted. Error: "HAZOP pipeline failed: <msg>…" (App.tsx:630-632).
6. Same drawing + options while queued/running follows the existing run; no second slot (run_queue.py:125-128).

### RUN-2 Cached reopen
Re-upload of a drawing with artifact: replayed without queue or model calls (server.py:142-144); no `queued` event, no run counted. Saved drawing: App.tsx:571-579.

### RUN-3 Cancel a queued run (API only, no UI)
DELETE `/agent/runs/{id}` (admin; server.py:166-170) -> run_queue.cancel (run_queue.py:143-157). 204, slot given back (`runs.finish(produced=False)`); followers get "the run was cancelled before it started", viewer shows "HAZOP pipeline failed: the run was cancelled before it started…". Started run: 404 "no queued run with this id; a run that has started runs to its end".

### RUN-4 List and follow runs
GET `/agent/runs` (any user, own org; server.py:152-155, run_queue.active 160-166) -> `[{runId, jobId, fileName, maxNodes, state, queuedAt, startedAt, ahead}]`. GET `/agent/runs/{id}/events` replays (server.py:158-163); other org or ended >600 s: 404. Viewer reconnect: runPipeline.ts:100-110.

### RUN-5 Run limit and refund
`runs.claim` (runs.py:41-53, BEGIN IMMEDIATE); at limit 429 NO_RUNS_LEFT (runs.py:29-30) "your organisation has used all the HAZOP pipeline runs in its contract; drawings already run still open. Contact Sparrow to add more runs"; nothing queued, no numbers. Counting (`runs.used`, runs.py:34-38): `done`, plus `running` younger than 1 day (STALE_AFTER runs.py:31); console runsUsed same rule (operators.py:124-125).

### RUN-6 Restart recovery
`ensure_worker` -> `recover()` at startup (run_queue.py:253-266, 282-292; lifespan server.py:81-89): `running` -> `queued`; row with missing PDF deleted and slot returned; run id kept so it counts once.

## Worksheets, comments, chat

### WS-1 Worksheet rows
"HAZOP worksheet (n)"; dialog aria-label "HAZOP worksheet for <node>", close "Close worksheet". Load GET `/agent/hazop/studies/{study}/worksheet?nodeId=` (worksheets.py:367). "Add deviation" (HazopWorksheet.tsx:277-278, 340) -> POST `.../deviations/bulk` (worksheets.py:407-411; insert only, position max+1, 265-271). Text cells are `role=button` with placeholders ("Describe the deviation", "Describe the cause", "Safeguard", "Recommendation", "Owner") -> `textarea.ws-edit`, save on blur. Selects "Guide word", "Status", ratings. Each save PATCH `/agent/hazop/{kind}/{id}` (worksheets.py:522-535, routes 547-555); client merges reply into its own copy (HazopWorksheet.tsx:224-233). Delete "Delete deviation N" (confirm) -> DELETE (worksheets.py:538-542). Viewer role: read-only.

### WS-2 Comments
comments.py:5-12 (handlers 125-244); writes admin + member (server.py:118).

### CH-1 Chat
Admin only (server.py:254): POST `/agent/chat {threadId, message}` streams; history GET `/agent/chat/{threadId}` (server.py:275). Model `ChatOpenAI(chat_model_name())` (chat.py:212); usage recorded chat.py:243-248.

## Cross-cutting

### CE-1 Contract end
Set in OP-3/OP-4. Checked only by `auth._tenant_open` (auth.py:292-294) from `current_user` (352), login (476), invite/signup (527, 539), console `open` flag (operators.py:137, 316). **Not checked in run_queue.py.**

### BILL-1 Cost per call
One row per model call: `usage.record` (usage.py:96-112); `cost_usd` NULL when no price (usage.py:86-93). Callers: Claude pipeline/llm.py:156 (after `get_final_message`, so a call that throws mid-stream records nothing); OpenAI llm.py:254; chat chat.py:248 via `record_langchain` (provider hard-coded 'openai', usage.py:148). Feature tags: queued run `usage.begin('pipeline', job_id)` run_queue.py:231; replay server.py:186; worksheet draft worksheets.py:454. Claude prices built in (usage.py:35-40); `gpt-6.1-terra` has none unless `MODEL_PRICES_FILE`. Failed run keeps its call cost while the slot is returned. **Case 92:** Billing "Drawings run" counts distinct pipeline job_ids in usage_records (operators.py:294), so a failed run that made calls shows as a drawing run in Billing but not in runsUsed.

### DATA-1 Restart and data move
`storage.move_shared_data` (storage.py:28-54, logs "moved %d item(s)…"). Legacy accounts import once (meta `legacy_import`, auth.py:212-252). Sessions survive restart only with `AGENT_SESSION_SECRET` (auth.py:308-316).

## Test hooks
- Ports: live runs agent :4092, viewer :5193 (playwright.live.config.ts, baseURL 127.0.0.1:5193); mocked e2e :5199 (playwright.config.ts:7-8); `hazop-agent serve` default :4002 (server.py:3).
- Agent env (run-all.sh): `AGENT_API_KEYS=shared-test-key`, `PIPELINE_CONCURRENCY=1` (**109/110 need 2**), `PIPELINE_JOBS_DIR`/`LIVE_DATA_DIR` (throwaway), invalid test keys (every fresh run fails and gives its slot back). Others: `PIPELINE_PER_ORG`, `AGENT_SESSION_SECRET`, `ACCOUNTS_DB`, `MODEL_PRICES_FILE`, `CHAT_MODEL`, `PIPELINE_TIMEOUT`.
- Viewer env: `VITE_AGENT_URL`, `VITE_AGENT_API_KEY` (= `shared-test-key`), `VITE_AGENT_RUN_URL` (runPipeline.ts:10).
- Credentials: operator `op1@test.local` / `operator-pass-123` (`hazop-agent create-operator`); users `long-enough-password`; header `X-API-Key: shared-test-key`.
- Seeding: `e2e-live/seed.py <dataDir> <srcJobDir> <out.json>` makes "Seed Org <hex>", admin `seed-admin-<hex>@example.com`, finished drawing `seed-d1.pdf` (cached, free). Output `{org, admin, tenantId, jobId, pdf}`. `e2e-live/run-all.sh` runs it all.
- Helpers: live.spec.ts:11-50 (`operatorLogin`, `createOrg`, `signUp`, `token`, `openMenu`); live2.spec.ts:12-42, 73-82 (`login`, `invite`, `signIn`, `openDrawing`, `userPage`, `openSheet`, `reopenSheet`, `editText`, `addDeviation`); live3.spec.ts:16-35, 79-104 (`freshPdf`, `runPdf`, `setRuns`, cancel pattern); live4.spec.ts:9-19 (`seedOrg`, `post`, `list`); e2e/mockAgent.ts.
- Failed run returns its slot: `runs.finish(run_id, produced)` (runs.py:56-60) marks `failed` unless the artifact exists; called in `finally` (run_queue.py:239-246), cancel (151), recover with missing PDF (263). Unfinished run stops counting after 1 day (runs.py:31-38).

## Likely bug spots
- **F9 contract end does not stop a run going.** `_tenant_open` is checked only per request (auth.py:352); worker never re-checks. `_pick` (run_queue.py:188-203) also starts queued runs of a suspended/ended org; `_execute` (222-246) streams to the end. Fix: skip such orgs in `_pick`; optionally check between events (run_queue.py:234). Stopping mid-run is a product decision (user: should be stopped).
- **F16 operator search is client-side.** Filter at Operator.tsx:455; `list_tenants` (operators.py:170-174) takes no query; `listTenants` (operatorApi.ts:71). Fix: optional `q` on `list_tenants`, pass from operatorApi.ts:71. Open: should stat cards (Operator.tsx:456-461) still count all orgs?
- **F28 sign-out does not revoke the token.** `logout = clearToken` (authApi.ts:41), `operatorLogout = forget` (operatorApi.ts:69); JWTs stateless (auth.py:319-322, operators.py:52-55); no revocation check in `current_user` (auth.py:337-362) or `current_operator` (operators.py:62-79). Fix: logout route storing a per-user "tokens valid after" time, checked against `iat` at auth.py:350; same for operators.
- **F73 stale member page overwrites admin's row.** Server add is insert-only (worksheets.py:401-411); PATCH is last-write-wins with no version check (522-535). Client merges replies into its own stale copy (HazopWorksheet.tsx:224-233) and fetches only on open (199-213). The test may be wrong: `editText` clicks `.first()` "Describe the deviation" (live2.spec.ts:75), and an empty row from the banner test (live2.spec.ts:183-189) may be hit first. **Verify the test before treating this as an app bug.** Fix: reload the list after an add (HazopWorksheet.tsx:229-232); for same-field conflicts add an `updated_at` precondition in `_update` (worksheets.py:530-534) returning 409.
- **Case 58:** after restart the run's event log starts empty (no `queued`); reconnect drops the first `seen` replayed events (runPipeline.ts:104-108), so the viewer can miss `result`. Fix: runPipeline.ts:100-110.

## Cases to flows
| Case | Flows | Note |
|---|---|---|
| 49 | RUN-1 (Max nodes), RUN-2 | |
| 55 | RUN-1 step 6, RUN-5 | check runsUsed in OP-2 |
| 56 | RUN-1, RUN-4, RUN-2 | |
| 57 | RUN-4 (reconnect) | |
| 58 | RUN-6, RUN-5 | see case 58 bug |
| 59 | RUN-3 | no UI; viewer error shows only if uploader's tab follows the run |
| 61 | RUN-1, CH-1, WS-1 | |
| 62, 63, 65, 67, 70 | RUN-5, OP-4, OP-2 | |
| 66 | RUN-5, BILL-1 | fails with an invalid key |
| 84, 92 | BILL-1, OP-7 | |
| 89, 90 | OP-7 | |
| 104, 105, 106, 108 | DATA-1 | |
| 107 | DATA-1, CL-1 | |
| 109, 110 | RUN-1 | needs `PIPELINE_CONCURRENCY=2` |
| 111 | CH-1 | both users must be admins |
