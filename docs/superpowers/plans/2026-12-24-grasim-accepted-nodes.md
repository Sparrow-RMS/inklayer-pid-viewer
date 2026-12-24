# Grasim: only accepted nodes are sent

Paths are under `agent/`. Test-first, one commit per task. No test calls the live Grasim.

**Goal.** Only accepted nodes go to Grasim; rejecting a sent node deletes it there. Before this, `grasim/sync.py`
pushed every node when a run ended.

## Rules
- Accepted: sent, with its worksheet.
- No decision (pending) and never sent: not sent, not listed in `held`.
- No decision (pending) but already in Grasim: stays and keeps updating (old nodes, and undo). It is **never** deleted
  for lacking a decision.
- Rejected: deleted from Grasim if it was sent. Our own worksheet rows stay, so accepting again recreates it.
- A decision is keyed by `nodeUuid`.

## Tasks
1. `worksheets.py`: `node_statuses(study_id, node_uuid, status, PRIMARY KEY(study_id, node_uuid))` in `_SCHEMA`;
   `node_statuses(study_id) -> {uuid: status}`, `{}` without a database file.
   `PUT /agent/hazop/studies/{study_id}/nodes/{node_uuid}/status` `{"status": "accepted"|"rejected"|"pending"}`; pending
   deletes the row; 409 when the uuid is not in `_current_nodes(study_id)`.
   `GET /agent/hazop/studies/{study_id}/node-statuses`. No extra auth or push code: the router already has
   `writes_need('admin', 'member')` and `after_write`, and `sync.study_of` resolves the path (tests show it).
2. `pipeline/edits.py` `merge_nodes`: `ValueError` when a member is rejected.
3. `grasim/sync.py` `sync()`: drop rejected nodes from the nodes, and tree rows with a rejected `nodeUuid`, before
   `mapping.rows`. After `at` is built, `undecided` = nodes with a uuid where neither it nor any `mergedFrom` uuid is
   accepted or in `at`. At the top of the row loop, a row that is undecided, or whose parent is, goes to `undecided` and
   `waiting`. It stays in `rows`: a row missing there counts as deleted.
4. `_delete_gone`: a branch for a rejected node item, after the lost-create block and before the `waiting` check. It
   skips the waiting, view, complete, `_foreign` and `_someones` checks, but reads the status again just before deleting
   (no longer rejected: keep), holds a node that is `_matched` (we cannot prove we created it), and holds one with any
   `KEPT` field under it. A rejected node that is kept, held or refused goes to `kept`, so its deviations are not deleted
   one by one. A node that is not rejected and left the breakdown is kept while undecided nodes exist, unless it is in a
   current `mergedFrom`. A delete never touches a Grasim node we did not create.
5. Tests: `test_grasim_sync.py` (`publish()` accepts every node, and the new cases), `test_grasim_run.py`,
   `test_grasim_routes.py`, `test_grasim_sign_in.py`, `test_edits_and_chat.py`.
6. `docs/handoff-grasim-frontend.md` and the Grasim section of `agent/README.md`.

## Changes after review (these win over the above)
Rule: when in doubt, keep in Grasim and say why in `held`.
1. A rejected node is held while an item under it is in `waiting`.
2. A merged member is kept while the node it was merged into is in `waiting` or `failed`.
3. Before a merged member is deleted (survivor not rejected) it is recorded accepted (`INSERT OR IGNORE`), so undoing the
   merge sends it again. An undecided row that is already in Grasim is listed in `held`.
4. A node is undecided unless its own uuid is accepted or in `at`; a merged-in member's acceptance does not count.
5. An accepted node that left the breakdown other than by a merge is kept and listed, never deleted.
