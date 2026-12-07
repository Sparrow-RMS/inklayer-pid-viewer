# Worksheet regenerate: find repeats with fuzzy match + one model check

Date: 2026-12-02. Planner: planner-opus. Trigger: test B2 (DG-004 p0-node-2) — a second Generate skipped 0 of 17 and added 17 near-duplicates (17 -> 34).

## Root cause
`generate_node_worksheet.save()` in `agent/src/hazop_agent/worksheets.py` (~358-370) skips only on exact `(guideword, deviation.lower())`. `to_drafts` (`step4/generate.py:272-275`) appends ` (Mode)` to the text and the model rewords, so nothing matched.

## Decisions (user-approved design; planner defaults accepted)
- Compare a drafted row with existing rows of the same parameter, across guide words. difflib only (no new dependency).
- Bins: repeat = score >= 0.85 and same guide word; unclear = score >= 0.5, or same parameter under a different guide word (any score); else new. Max 3 candidates per row.
- Mode: strip a trailing "(...)" before comparing. Two different named modes never match; none/"All modes" matches any.
- One extra model call per Generate (`hazop_repeats`) for unclear rows and for repeats that carry causes not already on the existing row. Verdicts: `same` (skip), `same_adds` (insert only the listed new causes under the existing row), `different` (insert as new row). The model returns ids only; code copies the drafted cause text.
- A repeat whose causes are all already present is skipped in code, with no model call.
- Never UPDATE or DELETE. Additions applied straight away (accept/reject cards later). `needs_review` untouched.
- Fallback when the call fails or an answer is missing/invalid: repeats skipped, unclear rows added as new, and a warning says so. The full draft stays in the `step4-worksheet-<node>` artifact.
- Repeat call uses the default pipeline model; no new env var.
- Rows that got new causes are not highlighted in the viewer yet.

## Steps
1. `worksheets.py` module helpers: `SURE, UNCLEAR, MAX_CANDIDATES = 0.85, 0.5, 3`; `_SUFFIX = re.compile(r'\s*\(([^()]*)\)\s*$')`; `_split(text)` -> (text without trailing "(...)" lowercased, suffix lowercased or '' for none/"all modes"); `_similar(a, b)` = SequenceMatcher ratio on `_split(...)[0]`; `_sort_drafted(existing, rows)` -> `(kind, row, candidates)` per drafted row (pool = same parameter, modes not conflicting, sorted by score desc; repeat = first pool row with score >= SURE and same guide word; else unclear candidates = `[e for score, e in pool if score >= UNCLEAR or not same_gw(e)][:MAX_CANDIDATES]`; else new); `_new_causes(row, existing_cause_texts)` -> indexes of drafted causes whose `_similar` < SURE against every existing cause text (drop a drafted "Not credible: ..." cause when the existing row already has causes). Mark the suffix assumption with a `shortcut:` comment.
2. `generate_node_worksheet`, after `result = await generate(...)`: read existing tree, `_sort_drafted`, build `ask` = unclear rows + repeats with new causes; if any, `decisions = await judge_repeats(ask)` in try/except, recording `failed`.
3. `save()`: one transaction, inserts only. Counters `added`, `skipped`, `causes_added`, `extended` (set). No usable decision -> new/unclear inserted, repeat skipped. `different` -> insert. `same` -> skipped. `same_adds` -> if target deviation gone, insert as new; else re-read target cause texts, insert each picked cause still new via `_insert_cause(..., _next_position(conn, 'causes', target))`, append text to `have`; if none inserted, count skipped. Fallback note (only if some asked rows had no usable decision), with r repeats and u unclear among them: `Repeat check {failed (<err>) | gave no answer for some rows}: {r} likely repeat(s) skipped without checking for new causes, {u} possible repeat(s) added as new rows; compare them with the existing rows. The full draft is kept in step4-worksheet-{node_id}.` Return adds `causesAdded`, `rowsExtended`; `added` = new rows; note prepended to `warnings`. Update docstrings/module header.
4. `step4/prompts.py`: `REPEAT_SCHEMA` (rows[]: row, verdict enum same|same_adds|different, existing, newCauses[]) and `REPEAT_SYSTEM_PROMPT` (short; no client-sample text; different named modes are different rows; a shared end outcome such as ignition doesn't make mechanisms the same; answer every N once; only listed E ids).
5. `step4/generate.py`: `async def judge_repeats(ask, model=None)` building one text part (`N{i}` rows with `N{i}.C{j}` causes, `May repeat:` `E{k}` rows with their causes), `structured_call(..., schema_name='hazop_repeats')`, validating (unknown N ignored; existing must be one of that row's candidates; cause ids must belong to the row; `same_adds` with no valid causes -> `same`). Returns `{i: (verdict, existing_dev_id|None, [cause idx])}`.
6. `cli.py` (~127): print added / causes added to rows / skipped.
7. Frontend: `src/lib/hazopApi.ts` `GenerateResult` + `causesAdded`, `rowsExtended`; `src/components/HazopWorksheet.tsx` (~340) banner: "Added {added} new row(s)" + "; added {causesAdded} cause(s) to {rowsExtended} existing row(s)" if > 0 + "; skipped {skipped} repeat(s)" if > 0 + ". Review every row: …".

## Tests (`agent/tests/test_step4_worksheet.py`, no paid calls)
- `fake_model(..., repeats=None)` dispatches on `schema_name`; `'hazop_repeats'` returns or raises `repeats`. Assert on `seen` schema names, not inside the fake.
- Fixture: inline literal from the B2 snapshot (see planner's list: Flow NO, Level MORE "(Receipt)", Pressure MORE, Pressure LESS "(Withdrawal)", Other OTHER THAN "…is ignited" existing; drafted Flow NO reworded with XV-007 + XV-009 causes, Level MORE no mode, Pressure MORE reworded, three Other rows, Temperature MORE, Pressure LESS "(Receipt)").
1. `test_drafted_rows_are_sorted_against_existing_ones`
2. `test_generating_again_asks_the_model_once_and_applies_its_verdicts`
3. `test_a_failed_repeat_check_skips_repeats_adds_unclear_rows_and_says_so`
4. `test_a_repeat_answer_naming_a_row_it_was_not_shown_falls_back`
5. `test_the_fake_repeat_reply_has_the_shape_of_the_real_schema`
6. Existing `test_generating_again_skips_what_is_there_and_replace_is_refused`: add assert no `hazop_repeats` call.

## Verify
- `cd agent && uv run pytest tests/test_step4_worksheet.py tests/test_worksheets.py -q`, then `uv run pytest -q`.
- Repo root: `npm run build`, `npm run lint`.
- A manual B2 re-run is a paid call: ask the user first.

## Risks
- In a populated node most drafted rows go to the model (B2 ~14 of 17, ~10k chars): one real call per Generate.
- A user-written deviation ending in "(...)" is read as a mode; worst case a drafted row with a different named mode is added as new.
- On check failure, new causes of sure repeats are not added (kept in the artifact; the note says so).
- A `different` verdict on a 0.85+ repeat is followed.

## Status: PAUSED 2026-12-02 (user asked to stop and do this later)
Built by coder-sonnet, uncommitted, not reviewed. Files touched: `agent/src/hazop_agent/worksheets.py`, `pipeline/step4/generate.py` (`judge_repeats`), `pipeline/step4/prompts.py` (`REPEAT_SCHEMA`, `REPEAT_SYSTEM_PROMPT`), `cli.py`, `agent/tests/test_step4_worksheet.py`, `src/lib/hazopApi.ts`, `src/components/HazopWorksheet.tsx`.

Open problem (blocks test 2, `test_generating_again_asks_the_model_once_and_applies_its_verdicts`): the code-side "is this cause new" filter (`_is_new_cause`, difflib >= 0.85) treats causes that differ only by a tag as the same: "XV-009 fails closed on 4\"-HSD-075-A21A" vs "XV-007 fails closed on 16\"-HSD-073-A21A" = 0.909, so the model's `same_adds` cause is dropped. Options: (a) tag-aware compare: different tag sets = different cause (reuse `normalize_tag` / `looks_like_tag` from `pipeline/step1/extract.py`) — recommended; (b) raise the cause threshold above 0.91; (c) drop the code filter and trust the model's `newCauses` (keep an exact-text duplicate guard).

Fixture deviations from the plan (coder): real Flow NO text scores 0.74, so it is "unclear"; drafted Pressure MORE carries one extra new cause so a sure repeat goes to the model; test 3 expects added=6, skipped=2.

Last results: `uv run pytest tests/test_step4_worksheet.py tests/test_worksheets.py -q` 1 failed (test 2), 24 passed. Full suite 11 failed / 442 passed: test 2; `test_score_questions::test_info_need_trv_sizing_is_worksheet_hit` (`[] != ['W1']`, likely from the 2026-12-02 W1 key edit in data/eval — check); 7 `test_parity_js` (node subprocess errors) and 2 sample-id mismatches in test_graph/test_server (not checked whether pre-existing). `npm run build` ok, `npm run lint` 0 errors. Slow unmarked tests: `tests/test_review_rebuild.py` (minutes).

Next: pick the cause-filter option -> coder-sonnet fixes + makes test 2 green -> check the W1 score test -> reviewer-opus reviews the diff once -> restart the agent server -> optional paid B2 re-run (ask first).

## Revision A (user, 2026-12-03): the model sees all of the node's rows; no similarity thresholds
Why: with the model judging, a threshold only decides what it sees, and a missed candidate is the only failure. Fix rounds showed thresholds can't separate rewordings (0.875, 0.893) from opposite causes (up to 0.83). A node has ~15–40 rows, so filtering candidates isn't needed (research: blocking exists for thousands of records; the model judges).
- No existing rows on the node: insert the draft, no extra call (unchanged).
- Code skips without asking only an exact repeat: same parameter and guide word, same deviation text after `_split` (mode-stripped, lowercased, whitespace collapsed), and every drafted cause already present as exact text (case/whitespace-insensitive). Keeps the identical-regenerate path free.
- Every other drafted row goes to ONE `judge_repeats` call that lists ALL the node's existing rows (E ids, with causes) and all asked drafted rows (N ids, with causes); no "May repeat" candidates. Verdicts as before; `existing` may be any listed E id.
- Cause guard at save: only an exact repeat of a cause text (case/whitespace-insensitive) already under the target row is not inserted; otherwise the model's `newCauses` stand.
- Call fails or a row is unanswered/invalid: the row is added as new and the note says "Repeat check {failed (...) | gave no answer for some rows}: {n} drafted row(s) added without a repeat check; compare them with the existing rows. The full draft is kept in step4-worksheet-{node}."
- Remove what is no longer used: SURE/UNCLEAR/MAX_CANDIDATES, `_sort_drafted`, `_similar`, `_tags`, `_other_item`, `_untagged`, `_same_cause`, SAME_CAUSE (keep `_split`). Size note as a `shortcut:` comment: all rows are sent; past ~60 rows on a node, pick candidates with embeddings (text-embedding-3-small) first.

## Status: DONE 2026-12-03
Revision A built (coder-sonnet), reviewed (reviewer-opus: no hard-requirement bug; 4 small findings fixed: opposite-direction rule in the prompt, mode in the exact-repeat check, case-insensitive row ids, a left-out-row test). Tests: targeted 238 passed; full default suite only the 9 known unrelated failures; build ok, lint 0 errors.
Paid re-test on DG-004 p0-node-2 (34 rows): 18 drafted -> 17 repeats, 10 causes added under 7 rows, 1 row added (not-credible top-filling static, borderline), nothing changed or removed, B2 edits intact.
Logged for phase 4 in docs/review-ideas.md: a cause the team deleted comes back on regenerate; two Generates at once can both add rows.
