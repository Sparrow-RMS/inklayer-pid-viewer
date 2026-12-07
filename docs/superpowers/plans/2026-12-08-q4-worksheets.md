# Q4 · Worksheets (merged plan)

Status: **Done 2026-12-08** (13 of 14 hand tests; results in `.lavish/q4/index.html`). Merges three read-only Opus plans (P1 data model and regeneration, P2 lock/flag/notes, P3 viewer). Overview page: `.lavish/q4/index.html`. Roadmap items: Q4 in `docs/ROADMAP.md`; design decision D3.

## Decisions

From the user (2026-12-08):
- Regeneration proposals look and work like review cards (Accept / Reject / Undo per proposal).
- `needs review` clears by a button (whole node) and by a person's edit (that row only).
- An edit or accepted change never re-runs the model: the rule-based rebuild flags only changed nodes; Generate stays manual per node.
- **Proposals live in a "Proposed by Generate (n)" section at the top of the node worksheet**, stored in the worksheet database (the review store needs a question behind each card and rebuilds the drawing on accept, so it cannot hold them).
- **First Generate on a node with no rows writes rows directly** (origin `model`). Later Generates on that node use proposals.
- **Any real change to a row or anything under it counts as an edit**: sets `edited = 1` and clears that row's `needs review`. Saving an unchanged value does not. `nodeLabel` and merge/unmerge re-keying never count. (Resolves P1 "text only" vs P2 "any change".)
- **Proposals apply to harness jobs only.** On workflow jobs Generate keeps adding rows directly. This removes the App gate change P3 listed.

Defaults the planners recommended and nobody has objected to (tell me to change any):
- Pressing Generate while the node is already generating is refused (HTTP 423, distinct from the stale-identity 409s). One lock per study + node UUID in `locks.py`, not `job_lock`.
- Pressing Generate again with cards waiting marks the old pending cards out of date (`stale`) and proposes afresh.
- A new deviation with several causes is one card; new causes under an existing row are one card per cause.
- Proposals only add rows and causes; no proposals to reword or remove rows.
- A deleted cause that the model rewords comes back as a card (exact-text memory only). A paid "show deleted causes to the repeat check" step is optional later and needs approval.
- A person can dismiss a row note; dismissing counts as an edit of the row.
- "Mark node reviewed" asks for confirmation and sends the nominal `REVIEWER` user.
- Rejected and undone proposals are remembered and not proposed again.
- Notes are stored in their own table, mapped from the draft's `neededFor` / `refines` refs; no prompt or schema change, no backfill of old rows.

## Data model (`agent/src/hazop_agent/worksheets.py`)

One migration block (`BEGIN IMMEDIATE`, idempotent), driven by a single `_COLUMNS = {table: {col: ddl}}` dict:
- All five row tables: `origin TEXT` (`model` / `person` / NULL = unknown legacy), `edited INTEGER NOT NULL DEFAULT 0` (backfilled once from `updated_at != created_at`).
- `hazop_deviations`: `needs_review_at TEXT` (with `seenAt` clearing, below).
- New tables via `CREATE TABLE IF NOT EXISTS`: `hazop_deleted` (delete memory for deviations and causes, keyed by owner + normalized text), `hazop_proposals` (card records), `hazop_notes` (notes per deviation or cause).
- Run the new `ALTER`s **after** `_migrate_flat_rows` (it inserts into the child tables without column names).
- Copy the team's `data/jobs/hazop.sqlite3` before the first server start on the new code.

One shared helper marks a person's edit (sets `edited`, clears `needs_review` and `needs_review_at`) and is called from every create, `_update` (only when a value changed) and non-deviation `_delete` route. Generate's own writes, bulk create and `edits._move_worksheets` never call it.

## API contract (backend to viewer)

- Rows: `origin`, `edited`, `needsReview`, `needsReviewAt`, `notes: RowNote[]` on Deviation; `origin`, `edited`, `notes` on Cause. Every mutation response returns the refreshed deviation (with the flag cleared when the edit cleared it).
- `GET /agent/hazop/studies/{study}/summary?needsReview=true`: same keys as `/summary`, counting flagged deviations.
- `POST /agent/hazop/studies/{study}/nodes/{nodeId}/needs-review/clear` body `{nodeUuid, seenAt?}`: clears only rows flagged at or before `seenAt` (without `seenAt`, only flags that have no date); 409 when the node identity changed; returns the node's deviations.
- `GET /agent/hazop/studies/{study}/proposals?nodeId=&nodeUuid=&status=` and `POST /agent/hazop/proposals/{id}/accept|reject|undo` body `{user: {id, name}}`, returning `{proposal, deviation | null}`. Card: `{id, nodeId, nodeUuid, runId, status, staleReason, unchecked, decidedBy, decidedAt, createdAt, appliedIds, deletedNearby, change: {type: 'add_deviation' | 'add_cause', target, value}}`.
- Generate: 423 when busy; the result gains `proposedRows`, `proposedCauses`, `suppressed`, `notesAttached`. `replace` returns 422; the CLI drops `--replace`.
- Accept re-checks that the node identity is current and the target deviation still exists (else `stale`, 409). Undo deletes the applied rows only if every row in the subtree is `model`, unedited and has no person-added child, and no other accepted card applied or targets rows inside it (else 409). Undo keeps the accepting person's `decidedBy`/`decidedAt` (who undid it waits for Q5's history log). Accepting twice returns the same result.
- `mark_needs_review` also marks that node's pending proposals `stale` ("node changed by review").
- Race: Generate re-reads the node inside its write transaction; rows drafted from a node that changed mid-call are written with `needs_review = 'changed while generating'`.

## Build order

Backend (one coder, sequential: every step edits `worksheets.py` or its tests). Each step starts with a failing pytest; no model calls (fake `structured_call` as in `test_step4_worksheet.py`); no slow tests.
1. Migration and new tables.
2. `origin` on insert (person from create routes, model from Generate and accepted proposals).
3. Shared edit helper wired into the routes; `edited` and flag clearing.
4. Delete records for deviations and causes.
5. Per-node lock (423) in `locks.py` and Generate.
6. "Changed while generating" flag (node reads inside the transaction).
7. `needs_review_at`, `summary?needsReview`, clear route.
8. Notes table, `NoteIn`, `_tree` attach.
9. Notes mapping in `to_drafts` (ranges like `D08/C20-C22`, deviation-only refs, fallback to the banner).
10. Generate to proposals (needs the job source check: harness only; first Generate on an empty node stays direct); rewrite the `_generate_again` tests; `replace` returns 422.
11. Proposal routes (accept, reject, undo, stale handling).
12. Stale-on-review-change; note dismissal; docs and ROADMAP ticks.

Viewer (a second coder, in parallel with the backend; every new field is optional in TypeScript so steps A to E can merge before the backend lands):
- A types and error status in `hazopApi.ts`; B row badge and header count; C sidebar sync (one `refreshWorksheetCounts`, badge in `NodeCard`, refresh after card decisions); D origin pills; E notes in rows; F busy 423 note, `generating` kept in App, open worksheet refetches after decisions; G "Mark node reviewed"; H `e2e/worksheet.spec.ts` with a stubbed API (the saved-job path is not in git); I proposals section in the worksheet (after step 11 of the backend).
- Rendering stays in `HazopWorksheet.tsx`, `ChatPanel.tsx`, `ChangeCard.tsx`; keep `App.tsx` to state and callbacks (it is already about 1,400 lines). One deviation spans many table rows, so flags and pills go in the deviation cell only.

Then: reviewer-opus reviews the final diff once; live check in Chrome on an isolated copy; never on `data/`.

## Risks to keep in view

- The viewer shows nothing after Generate on a node with rows until step I lands: ship backend step 10 and viewer step I together.
- Both slices touch the same functions; land backend steps one after another with one shared helper.
- The lock covers one server process only (the CLI and multiple workers are not covered): leave a `shortcut:` comment.
- A row edit from a tab opened before the flag was set still clears that row (known limit).
- Each note attaches to about 3.4 causes on average (measured on saved drafts): show notes compactly.
- A paid live Generate (about $0.1 to $0.5, estimate) is only for final validation, and only with approval.

- Deviation-level suppression ignores causes: a deleted or rejected deviation is matched by its exact text only, so a reworded one is proposed again (accepted limit).
- Generate writes rows directly only on a node's very first Generate (no rows, no deleted-row memory, no cards); any later one on a harness job proposes cards, even when every row was deleted. Any Generate marks older pending cards stale.

## Not in Q4

Re-check affected nodes (R3.1 to R3.3), one history log (Q5 / D10), CSV export columns for origin and notes (R1).
