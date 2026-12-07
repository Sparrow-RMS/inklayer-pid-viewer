# Review answering: ideas for later

Ideas from the Phase 1 checks (2026-12-02). Not planned or built yet.

## Answer box
- **Add a Save button beneath each answer** (confirmed during the DG-004 review). Keep edits in the answer field until the reviewer clicks **Save**. Show when the answer is saved and ready for the batch. **Send answers** remains the separate action that submits saved answers to the model. Today an answer autosaves after typing pauses or on blur. Track this under R2.7.

## Model proposals that get dropped (C7 batch 69198428, DG-010)
- **List the allowed field names in the fix-up prompt** (`review/prompts.py`), built from `NODE_FIELDS` / `ENTITY_FIELDS` / `INTERLOCK_FIELDS` in `review/changes.py`, and say which fields need a `key`. All 9 drops in that batch were wrong field names (`attributes` vs `attribute`, made-up `levelSetpoints`, `overflowLevel`).
- **Pydantic models per change type** that generate the model's reply schema (field as an enum) and validate the reply, so a wrong field name cannot be produced. Complex change: planner-opus, coder-sonnet, reviewer-opus.
- **Clearer error:** "unknown field levelSetpoints" instead of "needs a string value and a source".
- **Merge repeated drop reasons** on the question row ("… ×4").
- **Node field for level setpoints and overflow level** (Phase 2, answering).
- **The fix-up model can't connect to an item outside the question's neighbourhood** (C6 batch 2dde274f, DG-010 H15, 2026-12-03): the answer "the gauge drains are hard-piped into 350-PIT-01" gave 4 correct `attribute` cards and one unresolved card, because the pit (pit-e1) wasn't in its context (pinned items + one-hop neighbours only, `review/fixup.py` ~86). Fix idea: add the sheet's tagged equipment list (id, tag, type) to the context, so answers that name equipment can link to it.

- **Bug risk:** the single-card preview in `make_card` (`review/fixup.py`) is not wrapped in try/except, unlike the group preview, so one failing preview would fail the whole paid batch. Found while planning the explainer; not reproduced.
- **H6 interlock cards:** accepting all six together creates duplicate-interlock errors (I-10 on N2 and N3; I-12 on N3, N4, N5). Only "add I-10" + "attach I-10 to N2" is clean. The group check does not catch this today (`needsCards` stays empty).

## Worksheet (D3 is only partly built)
- Rows have no origin or edited marker; only `needs_review` exists. Regenerate skips exact repeats only and the model never sees existing rows, so a reworded row comes back as an extra original row.
  - **Fixed 2026-12-03 (plan 2026-12-02-worksheet-regenerate-dedupe.md, Revision A): re-test skipped 17 of 18, added 10 causes, 1 borderline row.** Before the fix, measured in B2 (2026-12-02, DG-004 N2): the second Generate skipped 0 of 17 and added 17 near-duplicates (17 → 34 rows). Every topic was reworded ("No receipt into or withdrawal from 350-TK-02" vs "No receipt or withdrawal flow"), and the mode suffix differed between runs ("… (Receipt)" vs none), so the exact guideword + text match (`step4/generate.py:273-275`) never hit. Fix idea: match on parameter + guideword (+ mode), or show the model the existing rows and let it propose changes, as D3 says.
- The `needs review` flag set by accepted cards is not shown in the viewer and nothing clears it.
- **Regenerate re-adds a cause the team deleted** (review of the repeat check, 2026-12-03): once a drafted cause is removed from an existing row, the next Generate sees it missing and the model answers `same_adds`, so it comes back. Needs a record of deleted/rejected items (origin flags, D3/D6) before regenerate can respect deletions.
- **Two Generates on one node at the same time can both add rows** (the repeat check reads the existing rows before its model call). The viewer disables its button per panel only; a per-node lock (`agent/src/hazop_agent/locks.py` exists) would close it.
- The "Information needed / Action to verify" notes live only in the post-generate banner, not in the rows.

## Drawing overlay

- **Cluster review highlights by zoom** (DG-004 H2, N3, observed at 45%). Opening a setpoint card outlines much of the node in cyan, which helps locate the affected node but crowds out linework and symbols at overview scale. Show a restrained cyan region for nearby highlights at low zoom. Split it into smaller groups and then individual boxes as the reviewer zooms in. Recombine the highlights on zoom-out and keep the clusters tied to the focused card and node. Compare the same area at 45% and 100% and check that zooming preserves the selected proposal and any meaningful before/after colors.
- **Use the card explanation in the drawing callout** (DG-004 H2). The drawing currently shows serialized setpoint JSON. Place the same reviewer-facing explanation from the card above the affected area, as in the DG-010 H9 arrow preview. Keep the callout readable on the drawing when zooming. Keep detailed values available in the review card.
- **Connection cards to a far-away item** (manual-1 on DG-010 H15, 2026-12-03): the card zooms to the changing item, so the added item (350-PIT-01, a fifth of a page away) is off screen and the card reads as "link removed" only. Fit both ends in view, or draw a blue line from the changing item to the added one. Phase 2.
- On node cards, put the change label at the node's main equipment (e.g. the pit), not the top-left of the union of its boxes.

## Question list
- M3: sent, locked or unresolved "Helps clarify" items are hidden in the collapsed group (H15 after its drops).

## Card UI (C9 hand test, DG-010, 2026-12-03) — for the Phase 2 UI revamp
- **Accepted cards keep stale errors.** Each card shows the findings of its solo preview; after "add interlock I-10" and "N2 holds I-10" were both accepted, both still showed "C&E rows in no node: I-10" / "N2 cites I10, not in the C&E table", although the current check has neither. Show the current result on decided cards (or "fixed together with …").
- **C8 fails on live cards:** the I-10 pair only works together, but `needsCards` stayed empty on both, so no "Accept together with" appeared. The group check misses this dependency (the e2e test passes only on its fixture). Related: accepting all six H6 cards creates V2-duplicate errors and nothing warns.
- **Raw check codes** ("ERROR [V2-unassigned] C&E rows in no node") should read as plain sentences ("Interlock I-10 isn't assigned to any node yet").

## Future card UI fixes from the live DG-004 review

- **Replace raw JSON with a complete, readable change message** (D2, 2026-12-03, batch `d0425280-5aff-453c-a5a2-b711f19bdd6a`). The review tab currently shows raw **Before** and **Proposed** payloads. Show the proposed action, the affected item and its location, the full reviewer-facing message, and why the change was proposed. Use status-appropriate wording when a proposal has been applied or rejected. For the D2 card, show **Flag FA-004 on TK-05 for a tag check**, followed by the full flag text explaining that TK-01 and TK-05 are separate occurrences and retain their drawn tags pending verification. Track this under R2.7.
- **Redesign the entire left review sidebar and give change cards a home** (DG-004 D1/D2 hand test). Decide how pending proposals, accepted or rejected changes, and outcomes such as **No change needed** are organized and retrieved. Keep each outcome traceable to its question, saved answer and batch. Determine whether this needs a storage change when the sidebar design is settled. Track this under R2.7.
- **Show findings on the cards or selections they belong to** (DG-004 H17, batch `15b036d0`). The five pending cards each displayed the same five validation warnings, for 25 displayed warning lines. Show card-specific findings on each card and findings for the selected group once. Track this under R2.7.
- **Show the agent’s response inside the originating question.** Keep the reviewer’s answer visible and show an adjacent agent response that explains the outcome, what is still missing, or which proposal the answer produced. Link to the corresponding cards from the question. Track this under R2.7.
- **Give follow-up answers a blank field** (DG-004 H17). Show each submitted answer in order under the same question, with the agent’s response and card links when available. Provide a separate blank field with **Save** for the next answer so reviewers can see what they already sent while composing the follow-up. **Send answers** submits the saved follow-up. Track this under R2.7.

