# Persistent node identities (D9)

Status: **Done 2026-12-08** (implemented and validated on disposable copies).

Design decision: use a durable UUID scoped to each concrete pipeline/harness job. Keep `id`, `hazop.localId`, worksheet `node_id`, card IDs, and existing payloads available during rollout. Do not use `pdfJob` as the UUID scope: each imported harness run is a separate study even when it shares the same source PDF.

## Goal and current state

Today nodes are addressed using IDs such as `p0-node-2` and labels such as `N2`. Those are useful display and pipeline references, but recomputing node order can reuse a label for a different physical scope. Worksheet deviations persist only `study_id + node_id`; review cards and replay store current local IDs. D9 gives each node a `nodeUuid` that survives a rename and a verified rebuild, and makes worksheets/review decisions follow that UUID.

The first release is additive: old fields and row/card IDs remain readable and are not rewritten. A historical worksheet row is linked only when its evidence resolves to exactly one node. Uncertain records remain accessible with their legacy reference and a reconciliation state.

## Implementation sequence

### 1. Persist node identity at job boundaries

- Add a job-scoped registry and APIs to assign identities once and resolve them read-only.
- Attach base `nodeUuid` at the boundary where a finalized Step 3 document is persisted/served, not inside shared pure node construction or generic artifact writes.
- Hook normal graph `step3` and harness import first. A cached UUID-only upgrade must not count as an upstream engineering change or trigger a model step.
- At harness import, save an immutable page-scoped alias from raw `hazop.localId` to UUID only when it is unique among every raw row (including dropped rows) and among converted nodes. Review rebuilds resolve through this alias, not mutable `step3.json` or renumbered `p0-node-N` IDs.
- Add reduced consolidation after the member lineage contract is explicit: reduced groups need their own identity plus base member UUIDs; pass-through and skipped pages keep the base UUID. Do not publish reduced UUIDs until that rule is implemented.
- Previews and speculative rebuilds are lookup-only. A move preview must neither allocate a UUID nor write to the registry.
- Scope all identity operations to the concrete job ID. Repeated local IDs on different pages and separate harness imports must remain distinct.

### 2. Link worksheet ownership without moving rows

- After the existing flat worksheet migration runs, add nullable `node_uuid` and an index to `hazop_deviations`.
- Keep `node_id` as the legacy/display lookup during compatibility rollout. Populate UUID ownership only from unique node lineage in that exact job.
- Update insert/bulk/generate, reads, summary counts, and `needs_review` marking to accept UUID ownership while returning current display/local ID fields for the viewer.
- Make migration transactional and idempotent. Preserve every deviation/child row ID, content, count, order, and legacy table.
- Update merge/undo to move explicit deviation IDs and restore each row to its saved UUID owner.

### 3. Bind review history to durable targets

- Add canonical UUID target/affected-node metadata beside the current payload, not instead of it. For a node move, record both source and destination UUIDs.
- Preserve existing card IDs, statuses, event order, source answer, and display snapshots. Keep UUID metadata out of legacy fingerprint inputs until fingerprints are deliberately versioned.
- During validation and replay, resolve a UUID to its current local ID. Use UUIDs for dependency/undo ownership so rename and reordering do not redirect a decision.
- Preserve base UUIDs through accepted review rebuilds; a node move changes membership, not identity.
- Merge keeps the first selected node UUID. Undo restores the original member UUID and worksheet ownership. Split semantics remain deferred until split is implemented; do not silently divide existing worksheet rows.

### 4. Backfill, rollout, and fallback

- Run the current flat-row migration before adding/backfilling UUID ownership.
- Backfill only from exact job-scoped source evidence: page + physical entity lineage, and recorded aliases where unique. Do not match by `N1`, `N2`, current display label, or ordinal node number alone.
- Keep unresolved legacy rows available under their old node ID and surface a reconciliation warning; no guessed reassignment.
- Dual read/write during rollout. Switch default ownership only after copied-study checks pass. Preserve a coordinated database and job artifact backup path for rollback.

## Acceptance checks

Automated checks belong with each implementation slice. The user hand-checks listed in the [Lavish D9 walkthrough](../../../.lavish/q3/index.html) are the final product gate, all on disposable job copies: rename/rebuild; accept then rename; merge/undo; same drawing imported twice; run migration twice; ambiguous legacy reference. Expected invariants are stable UUID ownership, unchanged row/card IDs, no duplicate worksheet rows, no cross-study leakage, and no automatic ambiguous assignment.

## Risks and controls

- **Ordinal IDs are not lineage.** Match only using unambiguous job-scoped physical membership/provenance; allocate a new UUID on uncertain new analysis instead of attaching old work.
- **Reviews use IDs in more places than the displayed card.** Keep the card payload intact and add canonical UUID metadata; resolve at replay boundaries and preserve fingerprints.
- **Reduced and reviewed nodes have different shapes.** Key reduced nodes as their own breakdown identities and preserve base member IDs; never allocate while previewing.
- **Partial migration could strand engineering records.** Perform schema changes/backfill transactionally, keep legacy columns and tables, and verify repeat-run idempotence before switching reads.

## Current progress

- [x] Read-only architecture audit identified the safe boundaries in graph, harness import, review rebuild, and worksheet ownership.
- [x] Job-scoped registry, atomic artifact publication, current-job cache recovery marker, unique harness import aliases, base `nodeUuid` decoration, read-only review rebuild, and manual merge propagation. Code is in place; compatibility checks remain.
- [x] Reduced consolidation identity and explicit member UUID references. Pass-through and skipped rows inherit base UUIDs; multi-node groups get a distinct UUID fingerprinted by their base member UUIDs.
- [x] Nullable worksheet `node_uuid` and UUID-aware lookup, summary, generation, review refresh, and merge/undo. Existing rows without historical lineage stay unbound and are listed for reconciliation; ID/label equality alone is not used as a backfill proof.
- [x] UUID-aware review targets and merge/undo ownership. Card payloads and IDs stay intact; replay resolves UUID metadata through immutable aliases and marks an unresolvable canonical target stale.
- [x] Temporary-copy compatibility verification and hand checks, 2026-12-08: all six checks passed (API), checks 1, 2 and 6 repeated in Chrome.

Implementation note: syntax and diff hygiene checks have passed. No pipeline run or user hand check has been performed yet. Run the six disposable-copy checks above before treating D9 as validated. Legacy worksheet rows with no durable lineage are visible in a separate reconciliation list; an operator still needs to confirm their owner manually.
