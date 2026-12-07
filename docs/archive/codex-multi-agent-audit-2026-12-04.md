# Codex Multi-Agent Performance Audit — 2026-12-04

## Scope and method

- Read-only inspection of `%USERPROFILE%\.codex\sessions\2026\12\04` rollout JSONL files, plus `state_5.sqlite` and `thread_history_1.sqlite`.
- Cross-checked thread metadata, spawn edges, `turn_context` model/effort fields, response-level `token_usage_record` entries, and concise agent completion/review messages. No source, configuration, or session files were changed.
- Found 14 thread records: one empty root placeholder, one active main thread, and 12 subagent threads. All 14 have `archived=0`. No separate archived session records for today were found. Subagent rollouts are present and readable.
- Three substantial work streams: Phase 2 Q2; Q3 H2/H9 decision-card UI; Q3 D9 persistent node IDs.

## Main-thread model and effort

- 29 turn-context records: GPT-6.2 Sol on 24, GPT-6 Luna on 5.
- Effort: medium 26, high 2, xhigh 1. The one xhigh turn was a short DG-004 H2 test-answer/expected-outcome exchange.
- The root thread was active 08:31–16:51 local. Luna contexts began around 14:41, during D9 implementation. This differs from the declared Main=Sol architecture.

## Parallelism

- **Q2:** HT1 and HT2 planning started together at 08:56. HT2 implementation began at 08:59; HT2 review and merge implementation started at 09:05 and 09:07 while other work was still running. These were genuinely overlapping threads.
- **D9:** Astra planning ran 13:45–14:50. Registry coding and one explorer audit overlapped near 14:49; the first reviewer followed at 15:06. Worksheet and review-target coders overlapped 16:12–16:14; the final reviewer started after both finished at 16:22.
- The main thread continued Q2 live checks and Q3 UI work while subagents handled independent implementation and review slices.

## A. Task → Main model → Agents → Outcome

| Task | Main model observed | Agents | Outcome |
|---|---|---|---|
| Q2 / Phase 2: HT1, HT2a/b, HT3, H1, setpoint merge behavior | Primarily GPT-6.2 Sol | coder_sol ×3; planner_astra ×1; reviewer_astra ×1 | Q2 marked complete. HT3/H1 live checks passed; HT1 passed on a fresh DG-004 job; HT2a produced N1–N3 cards and N2 accept/undo worked; recorded HT2b follow-up passed scope/confirmation checks. |
| Q3 UI: H2 grouped node decisions and H9 before/after arrow preview | GPT-6.2 Sol | None | Both were reported built and verified. H2 groups independent node decisions; H9 previews the same traced arrow at source/destination with the card-description callout. |
| Q3 D9: persistent node IDs across graph, harness, review, worksheets, merge/undo | GPT-6.2 Sol for planning; GPT-6 Luna in later implementation turns | planner_astra ×1; coder_sol ×3; explorer ×1; reviewer_astra ×2 | Implementation completed and final static review reported no remaining findings. Type/syntax checks passed; full pipeline and user hand checks remain pending. |

## B. Agent → Invocation count → Model/effort → Purpose

| Invocation | Agent | Model / effort recorded | Purpose |
|---|---|---|---|
| `/root/ht1` | coder_sol | GPT-6.2 Sol / medium | Persist reviewer answer choices, custom answers, and “I don't know”; Send/try behavior. |
| `/root/ht2plan` | planner_astra | GPT-6.2 Astra / medium | Separate HT2a setpoint work from HT2b confirmed answer reuse and define scope rules. |
| `/root/ht2a` | coder_sol | GPT-6.2 Sol / medium | Implement HT2a setpoint validation, cards, worksheet input, and viewer details. |
| `/root/ht2review` | reviewer_astra | GPT-6.2 Astra / high | Review reuse lifecycle; found stale pending cards and stale donor-scope issues. |
| `/root/ht2merge` | coder_sol | GPT-6.2 Sol / medium | Preserve setpoints through manual/nested/reduced merges and undo. |
| `/root/persistent_node_ids` | planner_astra | GPT-6.2 Astra / medium | Cross-layer D9 architecture and rollout plan. |
| `/root/node_identity_registry` | coder_sol | GPT-6.2 Sol / medium | Implement job-scoped registry, cache recovery rules, and atomic publication. |
| `/root/node_identity_audit` | explorer (extra role) | GPT-6.2 Sol / medium | Trace graph, import, and review identity boundaries. |
| `/root/node_identity_review` | reviewer_astra | GPT-6.2 Astra / high | Review cache recovery/cross-job UUID reuse. |
| `/root/worksheet_uuid` | coder_sol | GPT-6.2 Sol / medium | Add worksheet UUID ownership and migration/read/write paths. |
| `/root/review_uuid_targets` | coder_sol | GPT-6.2 Sol / medium | Add canonical target/affected UUID metadata to review cards. |
| `/root/d9_integrity_review` | reviewer_astra | GPT-6.2 Astra / high | Review integrated D9 data integrity across multiple follow-up review rounds. Usage records are Astra; one initial context entry is Luna/medium. |

**Custom-agent invocation totals:** coder_luna 0; coder_sol 6; planner_terra 0; planner_astra 2; reviewer_astra 3. Extra explorer invocation: 1. All Astra planning/review invocations had distinct purposes; no clearly unnecessary Astra invocation appears in the records.

## C. Potential usage waste → Evidence → Suggested optimization

| Potential waste | Evidence | Suggested optimization |
|---|---|---|
| One xhigh turn on a routine test instruction | One GPT-6.2 Sol xhigh context at about 09:08 local; surrounding task was giving the DG-004 H2 answer and expected result. | Default routine test instructions and status checks to medium; reserve high/xhigh for unresolved architecture or difficult failure analysis. |
| Main-model drift | Main thread used GPT-6 Luna for 5 medium-effort contexts from about 14:41, during D9 persistence work, although the declared main model is Sol. No coder_luna invocation occurred. | Pin the main thread to Sol for cross-layer integrity work; route small cosmetic/code-format tasks to coder_luna explicitly. |
| Repeated inherited context | Child rollouts start with the same long parent/repository instruction context; this repeats across 12 children. Cached input is large (see usage note). | Use a compact task brief, acceptance criteria, relevant file paths, and `fork_turns=none` where context is not needed. Preserve only D9/Q2 decisions that affect the assigned slice. |
| Overlapping HT2 work and test suites | HT2a and HT2 merge coding overlapped about 09:07–09:13 and touched shared review/effective/UI areas. Their reports cite 78 and 66 focused tests plus repeated TypeScript checks. | Assign exclusive modules first, then integrate once and run one combined targeted suite; avoid rerunning the same broad checks in each slice. |
| Small duplicate D9 discovery window | D9 planner, registry coder, and explorer audit overlapped near 14:49; planner and explorer both mapped identity boundaries. | Have the planner deliver its boundary map before starting a second broad exploration; keep concurrent work to independent owned modules. |

Astra was not used gratuitously: HT2 planning/review involved answer scope and stale acceptance; D9 planning/review crossed persistence, cache, review, and worksheet ownership. Reviewers found meaningful bugs. Terra was never invoked. Terra was not misused, but an independent visual pass could have helped the H2/H9 card/overlay UX if visual uncertainty remained high.

## D. Code quality → Tests → Review findings → Rework

| Area | Tests / checks recorded | Review findings and rework |
|---|---|---|
| HT1 | 7 focused Python regressions; build/typecheck; 23 review-browser cases passed in the root closeout. | One separate legacy browser scenario did not run: it expected more than 40 questions, but its fixture produced 9. |
| HT2a/b and merge | Root closeout: 147 targeted Python checks and all 23 review-browser cases passed. Agent reports include 78 HT2a focused tests; HT2b offline suite 61 plus final 11; merge slice 66 focused tests, TypeScript, and 4 server tests. These suites overlap, so do not sum them as unique tests. | HT2 reviewer found stale cards could still be accepted after reused-answer scope changed and donor scope could be lost on reseed. Version/scope checks and Send gating were added. Windows fixture line endings once changed an expected PDF hash; the original fixture was restored for server checks. |
| H2/H9 Q3 UI | Live DG-004 H2 and DG-010 H9 validations plus drawing/UI checks. H2 call recorded at $0.0586; H9 at $0.0182. These are app model-call costs, not Codex token costs. | H9 confirmed the actual arrow move and destination color; H2 confirmed one independent decision per node. |
| D9 persistent IDs | No runtime tests or full pipeline run recorded. Python AST parsing, diff checks, and `npx tsc --noEmit` passed. | Three review passes surfaced ownership/replay issues: unsafe historical ID/label backfill, stale-tab writes, empty/ambiguous UUID fallback, ordinal-based reduced/merge identity, move-source validation, undo/replay consistency, and legacy-row visibility. Fixes were applied; final re-review reported no remaining findings. User hand checks remain the validation gate. |

## Usage recorded (not estimated)

- Summed unique `response_id` values in today's `token_usage_record` entries: **128,445,398 total tokens across 918 response records**. Input: 128,051,766, including 125,292,032 cached input; generated output: 393,632, of which 159,226 is reasoning output. Cached input is included in input/total; do not add it again.
- Main thread: GPT-6.2 Sol **67,831,222** total tokens / 305 response records; GPT-6 Luna **34,333,191** / 260 records. Agent totals: coder_sol 18,507,062; planner_astra 1,554,335; reviewer_astra 5,535,462; explorer 684,126.
- These are recorded usage counters, not a price estimate. No Codex cost total was present. App-level H2/H9 call costs above are separate.

## Five highest-impact recommendations for tomorrow

1. Keep the main model pinned to GPT-6.2 Sol for the full pipeline and D9 validation; use Luna only for explicitly small, bounded tasks.
2. Reduce child context inheritance: send only the relevant plan slice, owned files, acceptance criteria, and targeted command list.
3. Run the six D9 disposable-copy hand checks before the full pipeline, especially stale-tab rejection, merge/undo, repeated migration, and ambiguous legacy ownership.
4. Use exclusive file ownership for parallel coders; merge their slices before one coordinator-run focused suite.
5. Use medium effort by default. Reserve Astra/high for genuinely cross-layer architecture and independent high-risk review; avoid xhigh for routine test instructions.
