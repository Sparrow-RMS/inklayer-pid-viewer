# Question quality and review workflow

Status: draft. Decisions D1–D13 made by the user on 2026-12-01 (below); D14 open. This extends the existing open-questions review rather than replacing it. Document retrieval and Jev are later investigations, not dependencies of this workflow.

## Decisions (user, 2026-12-01)

Decided on `.lavish/question-quality-decisions/index.html`. Where a decision is more specific than the text below, the decision wins.

| ID | Priority | Decision |
|---|---|---|
| D1 | P1 | **The model labels** each question "Needed for the study" or "Helps clarify". **No code check** of the label. |
| D2 | P1 | **Reuse an earlier answer** when it covers the same items or interlocks and the same source document. **Never reuse across a different data block or operating mode.** Example: on DG-004, one HSD answer covers N1–N3 (TK-01..03 share a data block); TK-04/05 (MS) are asked again. |
| D3 | P1 | **Worksheet rows record their origin and an edited flag. Regeneration proposes changes instead of deleting rows, and `replace` is retired.** A reviewer's manual edit is never removed by regeneration. This fixes a data-loss risk that exists today (`worksheets.py` `generate_node_worksheet` runs `DELETE … WHERE node_id` with `replace`). |
| D4 | P2 | **The model writes 2–4 suggested choices** with each question, plus "Other" and "I don't know". |
| D5 | P2 | **"I don't know" is held back.** It isn't sent, uses no try, and stays open with an "I don't know" mark. |
| D6 | P2 | **Keep the 3-try lock and add no-repeat.** A rejected proposal is not proposed again unless the answer or context changes; after 3 unresolved tries the item locks and is edited by hand. |
| D7 | P2 | **Add `no_change(reason)` as a card type**, used for "understood, nothing to change". The answer is kept. |
| D8 | P2 | **v1 conflicts are the drawing against the answer only.** Supporting documents become a conflict source once document retrieval (embeddings) is implemented. |
| D9 | P2 | **Each node gets a persistent uuid at import**; `p0-node-N` stays for display. Worksheet rows and accepted changes key on the uuid. |
| D10 | P3 | **One history log** for all drawing and worksheet decisions; `node-edits` moves into it. |
| D11 | P3 | **Existing review records are upgraded on read.** Missing fields get defaults, and nothing is lost. |
| D12 | P3 | **The drawing never changes, only the node overlay does.** Show the node overlay with a **Both / A (before) / B (after)** selector, each in its own colour, with accept and reject on the change. This replaces synchronized side-by-side viewers. |
| D13 | P3 | **An answer that affects several nodes is one card, with a row per node** and an accept per row. |
| D14 | P3 | **Open:** what "Jev" is (model, service or library) and where its docs are. |

## Goal

Ask reviewers for information that has a clear purpose, reduce repeated and documentation-only questions, and use their answers to propose understandable changes to drawing nodes and existing worksheets. Node-only review remains useful without generating a worksheet.

## Questions

After drawing analysis, ask about missing information needed to understand connections, boundaries, equipment or interlock behavior, including where its worksheet impact is not yet known. Also ask about shared drawing and worksheet needs at this stage. Once a worksheet is generated, automatically present additional questions tied to significant gaps in the actual draft. Reuse applicable earlier answers; ask again only when the scope or operating context is materially different.

Each question explains what the answer might change or clarify. Show **Needed for the study** when the answer could change a boundary, credible scenario, consequence, or safeguard assessment. Show **Helps clarify** in a collapsed optional section when it improves understanding but no specific study effect is known. Record-only gaps do not appear in the main question list. Do not fabricate an impact to justify a question. These labels express potential impact, not proof that an answer will change the outcome.

Worksheet relevance includes credibility, safeguard assessment, and consequence severity or timing. Qualitative judgment is often sufficient; do not categorically prohibit underlying data when it is needed to support a judgment. Never treat missing information as proof that equipment or a safeguard is absent. Do not ask reviewers to select guidewords: draft applicable deviations from available evidence. Show deviations considered not credible in a collapsed section with the reason.

## Answers and processing

Provide suggested choices where useful, plus Other for a custom answer and I don't know. There is one answer input, not a separate notes field; a reviewer can include context or a source in their answer. I don't know stays unresolved and does not block work. Preserve answers even if the reviewer rejects resulting changes. Show conflicting evidence and its sources for reviewer resolution; do not silently choose between them.

The reviewer answers questions and explicitly sends the answered questions together. Processing is a batch rather than a model call per answer. Show an outcome for each answer, including why no change was proposed. Include every affected node, while allowing the reviewer to review each proposed change. Do not repeat rejected proposals unless relevant answers or context change. Distinguish reviewer answers from system explanations and never treat a model's proposed interpretation as accepted evidence.

## Change review

The drawing itself never changes; only the node overlay does (D12). Show the current and proposed node selections as overlays on the one drawing, with a **Both / A (before) / B (after)** selector, additions and removals distinguished by colour, outlines and a legend. A compact change list navigates to each region and identifies which nodes gain or lose sections. The existing selection stays active until accepted.

Review node changes first. When an existing worksheet is affected, prompt for its corresponding review using the accepted node decisions. Compare current worksheet content with proposed text, preserving manually edited content until the reviewer decides. For each proposal allow accept, adjust or reject; provide accept all and reject all. A review can be left partially undecided and resumed later.

If an existing worksheet may not match accepted node changes, mark the affected entries review needed and prompt the reviewer. Clear the status when all applicable proposals are accepted, adjusted or explicitly rejected, but keep any separate known mismatch visible. No worksheet is created solely for node review. When no worksheet exists, accepted node changes and answers are available for a later draft.

## History and consistency

Record who made decisions, the associated answers, evidence, affected nodes and worksheet entries, before/after values, and rejected or pending proposals. Group accepted drawing and related worksheet changes into a coherent history action for undo and redo. Restoring an older version retains history. Detect later dependent edits and warn or require conflict resolution before undo or restore. A paused review must make its current accepted state and pending worksheet review visible; it must not silently present an outdated worksheet as matched.

## Existing system and implementation considerations

The review store already has answers, batches, per-change cards, decisions and card-level undo; the fix-up pass already processes a batch. Effective node changes mark worksheet deviations as needing review. These are starting points, not yet the requested coordinated node-and-worksheet history, redo, comparison views, or worksheet change review. Preserve touched answers and existing study data. Define stable identifiers, compatibility for existing review records, and safe behavior when a proposal is stale before implementing.

Worksheet questions should link to specific affected entries and deduplicate against earlier drawing questions without merging distinct scope or operating modes. A generated answer or applicability inference must not silently update an engineering conclusion. Test unresolved answers, no-change outcomes, rejected proposals, conflicts, partial review, manual worksheet edits, multi-node effects, stale proposals, and undo/redo with later dependent edits. Evaluate question quality on engineer-reviewed examples, measuring missed necessary questions as well as noise; do not use a question-count target as a substitute for coverage.

## Later investigations

- **Document retrieval:** investigate searchable supporting documents using semantic and exact tag/table-aware retrieval, provenance and location references. Preserve C&E row/column relationships and account for unreadable scans and document revisions. Current ingestion supplies extracted text directly to prompts with a per-document length limit.
- **Jev:** evaluate as an optional classifier for bounded decisions such as question purpose or priority. Compare against engineer-reviewed examples, including false negatives, uncertainty, latency and total cost; it does not generate explanations or replace reviewer judgment. Do not suppress study-critical questions solely based on an unevaluated model.
