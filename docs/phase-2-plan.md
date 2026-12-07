# Phase 2 plan · 2026-12-03

> **Status 2026-12-07: history.** Plan 1 (HT4) was built and passed live on 2026-12-03. Plan 2 (HT3, HT1, HT2a, HT2b) was carried out afterwards; the ROADMAP Q2 section records each result and says Q2 is done. Use this file for the reasoning and the live-test steps only. Where to continue: `docs/phase-2-handoff.md`.

Today: HT7 (preview isolation) and HT6 (reject memory) are done (tests in `agent/tests/test_review_store.py`), HT4 is Plan 1. Tomorrow: HT3, HT1, HT2 (Plan 2). Live runs use an isolated copy of DG-004, never `data/`.

## Plan 1 · HT4 (today)

**Root cause.** (1) The DG-010 H6 cards that failed the C9 hand test were made before group preview and `needsCards` existed (UI-B, 2026-12-02); old cards keep `needsCards=[]`. (2) The current logic in `fixup._cards` (the group-preview loop) is all-or-nothing: if any solo check code is missing from the group preview, a card is told it needs every sibling, so "Accept together with" recommends the very set that creates `[V2-duplicate]`. Matching on check code also hides fixes in large groups.

**Fix: partners pair by pair.** Sibling `o` is a partner of `c` when previewing `[c, o]` removes one of `c`'s solo check codes and adds no error code that neither card has alone. Prototype on DG-010 H6: add I-10 ↔ N2/N3, add I-12 ↔ N3/N4/N5, N3 has none (needs two cards; the selection check covers it). About 2.3 s per pair rebuild.

1. Failing test first (`agent/tests/test_review_fixup.py`, slow): fixture `tests/fixtures/review/replies/interlock_conflict.json` = `interlock_pair.json` + `set_node_interlocks` N2 add `["I-01"]`; `test_conflicting_sibling_is_not_a_partner` (accept an I-02 row first so V2-unknown fires). Expect N1 → [add], N2 → [add], add → [N1, N2].
2. `fixup._cards` group loop only: save solo codes before `c['findings'] = group`; for each pair in `itertools.combinations(real, 2)`, preview inside try/except + `log.warning`; skip pairs that add a new error code; add partner ids to `needsCards`. Cap `# shortcut: pairs only for items with <= 6 real cards`. Keep the existing tests green (`two_rows`, `group_only_finding`, `failing_group_preview_falls_back_to_solo`, `any_group_preview_error`, `single_card`, `node_card_needs_the_add_card`, `group_preview_hides`).
3. Viewer wording: `src/components/ChangeCard.tsx` shows `Accept together with one of:` when more than one partner; keep `Accept together with:` for one (`e2e/review.spec.ts:176`).
4. Selection check, backend. Test first `test_preview_selection_warns_before_accept` (`tests/test_review_api.py`): POST `/review/preview` `{changeIds}`; `[add, n1]` has no `[V2-`; `[add, n1, n2]` has `[V2-duplicate]`; cards stay pending; no `step3-reviewed`; unknown id 404; accepted/unresolved/no_change 409. Route in `review/api.py` under `job_lock` + `asyncio.to_thread`, returns `{findings: effective.preview(job, changes)[1]}`, catches `Exception` → 409.
5. Selection check, viewer: `previewSelection` in `src/lib/reviewApi.ts`; "Check with others" checkbox on pending cards (`ChangeCard.tsx`); in `ChatPanel.tsx` a "Check N selected together" button and the result (use the `review-warning` class). Clear the result when the selection changes. e2e mock for `**/review/preview`. Run `npm run build`, `npm run lint`.
6. Docs: root cause into ROADMAP Q2 and review-ideas C8; record the HT4 result.

**Live check (DG-004 isolated copy, paid ~ $0.03-0.10).** Answer H1 with the TEST ONLY text: "Test values only, not from the approved C&E. For 350-TK-01, I-01 is the level high-high trip: LI-001 and LI-002 high-high (2oo2) close XV-001; manual reset from the control room, no bypass. Add I-01 to the C&E table and assign it to the TK-01 node. I don't have I-02, I-03 or I-04 yet, so leave them open." Expect `add interlock I-01`, `set node interlocks N1 +I-01`, one `unresolved`. Pass: the add card shows "Accept together with …". Tick add + N1 → no new errors; add an N2 card (model or `POST …/review/manual`) and tick all three → `[V2-duplicate]` before accepting, nothing applied. Accept add + N1, reject N2, reload: one I-01 row, N1 only. Undo the add card: both undone. Record batch id, cost, whether the live model produced the pair.

Open decisions (defaults used unless the user says otherwise): "Accept together with one of" counts as identifying the relationship; old pending cards are not recomputed.

## Plan 2 · tomorrow

Order: HT3 (S), HT1 (M), HT2a (M), HT2b (L, needs decisions).

### HT3: tagged equipment in the fix-up context (S)
Root cause: `fixup._texts` sends only pinned items, one-hop neighbours and their nodes, so the model cannot see a distant item (`check_change` already accepts any real id).
- Add a context block "Tagged equipment elsewhere on the sheet (link targets only)": `{id, tag, type}` for tagged `category == 'equipment'` entities not in `near` (5 on DG-004, 7 on DG-010). One line in `review/prompts.py`: use these ids only when the answer names that equipment; never guess.
- Tests (slow): pin `tk02-e75`, assert `350-TK-03` appears only in the new block; fixture `far_connection.json` gives a valid `set_connection` card, network unchanged until accepted.
- Live: pinned comment on TK-02 N7: "Test only: TK-02's N7 draw-off is piped to 350-TK-03." Pass: one `set_connection` from `tk02-e75` adding `tk03-e1`; reject, reload, network at baseline.
- Decision: equipment only (default) or all tagged items (~8k tokens). Example drawing: `docs/ht3-example.png`.

### HT1: choices, Other, I don't know (M)
- Choices come from the harness model (D4): `choices` (2-4 short plausible answers, never invented numbers) in `harness/TASK.md` (~line 164) and `harness/REGION.md` (line 44); `Question.choices` and `load_harness_questions` in `review/questions.py`. Identity questions get code-written "One item" / "Different items".
- Store: item field `dontKnow` (default False on read); `set_answer(..., dont_know)`; `sendable` excludes it; `_untouched` treats it as touched; tries stay 0. API: `AnswerBody.dontKnow`.
- Viewer: `reviewApi.ts` types; `ReviewAccordion.tsx` `Row` radios + Other + "I don't know"; its local `sendable` excludes `dontKnow`.
- Tests: store → questions → api → e2e. Live (no model call): H4 "I don't know", reload, mark persists, 0 tries, not in `/review/estimate`; H2 Other → in estimate.
- **Decided 2026-12-03: re-run the full harness pipeline on DG-004** (paid, long) after `choices` is added to `harness/TASK.md` and `REGION.md`, so the questions carry real choices. Run it as a new job; never touch the existing one. Still open: should `answeredCount` include "I don't know"?

### HT2a: level setpoint node field (M)
- **Decided 2026-12-03:** one node card (N1, N2 …) holds all that node's setpoints. Field `levelSetpoints: [{point, value, unit, source, mode}]`, one `set_node_value` card per node.
- `review/changes.py`: `NODE_FIELDS`, validation (value and unit per entry, source required), update-or-insert by `(point, mode)`. `pipeline/step3/build.py` (~202): copy into `hazop` only when present (keeps `test_parity_js`). `step4/generate.py` `NODE_FIELDS` (line 33) + `step4/prompts.py`. `review/prompts.py`: one card per covered node only.
- Undo and "worksheet flagged for review" already work via replay + `mark_needs_review`.
- Live (paid): H2 TEST ONLY answer, HSD receipt mode, TK-01/02/03, LAH 15.8 / LAHH 16.4 / LAL 1.2 / LALL 0.8 / overflow 17.6 m, source "test level schedule rev T1". Pass: exactly three cards (N1-N3), none for N4/N5, H7 still open; accept N2, reload, values persist and its worksheet is `needs_review`; undo restores.

### HT2b: answer reuse (L, decide first)
Nothing creates follow-up questions today. Proposed: model writes `scope: {dataBlock, source, mode}` per question; `store.seed_items` copies an earlier answer when scope matches exactly and records `reusedFrom`; different source/mode asks again. Decisions: fill in for the reviewer to confirm (proposed) or auto-resolve; scope from model label or from code; where live follow-up questions come from (fixture, harness re-run, or an unbuilt worksheet pass).
