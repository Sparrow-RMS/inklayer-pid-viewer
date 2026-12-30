# Plan: the judge filters the code findings
Spec: `../specs/2026-12-29-judge-filters-findings-design.md`. Code: `agent/src/hazop_agent/client_review/`.

`marked.pdf` is the client's untouched upload; the "marked drawing" is the picture in `report.html`. Nothing in `src/`
reads findings, so no UI work.

## Design
Two new kinds of question in the second look:
1. One per foreign node (workbook node not marked here; exactly the `node-not-marked` findings), id = node id.
   Verdict `not on this drawing` sets the node aside and with it every finding whose nodes are all set aside.
2. One per code finding that claims something about the drawing and has boxes, id = finding id. Only `wrong` sets it aside.
Everything else stays without a model call. A node marked here is never asked about.

## Steps
1. `checks.py`: `add(..., nodes=None)` stores `f['nodes']` (default `[node]` or `[]`); id formula unchanged. Pass `nodes`
   where `node` may be None: `tag-not-found` (`a['nodes']`), `drawing-number` (hit nodes, or `[]` if any is None),
   `risk-wrong`, `not-rated`. Split the picture-only `unread` lump into foreign-node tags and the rest; the foreign lump's
   title names its nodes (equal counts would otherwise give equal ids and `add` drops one). Constant `ON_SHEET`:
   marking-unclear, node-not-in-worksheet, drawing-number, tag-typo, tag-not-found, wrong-node, beside-never-mentioned,
   never-mentioned, studied-not-marked, duplicate-tag, marking-bridges-gap.
2. `judge.py` `write_look(run, pdf_path, pages, kept, found, items, sheet)`: build questions
   `{id, kind: judged|node|code, text, pictures, boxes}`, text starting `## {id}`.
   - judged: as today.
   - node: name, scope (300 chars), cited drawing, node tags split into printed here / not found (max 40), note on picture
     pages that tags may be unread. Pictures: crops of up to 3 printed tags plus sheet pictures (copy `judge/sheet*.png`
     into `look/`).
   - code: only if check in ON_SHEET, nodes not all foreign, and has boxes. Boxes: `f['drawing']`; if empty, for
     tag-not-found up to 3 items with the same number, for drawing-number tokens holding a ref from
     `inventory.drawing_refs(pages)`. `len(f['drawing']) >= 12` is not asked (list is capped; add `shortcut:` comment).
     Group boxes per page while the union is within 100 text heights; one crop per group, 12-height margin.
   - Write `look/questions.json` `{pdf: reading.fingerprint(pdf), questions}`, keep `TASK.md`. Delete `look/reply.json`
     when content differs or there was no old file; unchanged rerun keeps it. Always delete old `look/*.png` first.
3. `LOOK` prompt: add verdict `not on this drawing` (node questions only; `confirmed` there means the node is here).
   `wrong` only when the picture clearly shows it, and for a lumped item only if wrong for every entry. A tag reported
   missing is `wrong` only if that exact tag is readable; not seeing it is never a reason. Equipment drawn but unmarked
   means the node is here; a tag only in a to/from connector does not count. Unsure: `cannot verify`. `seen` is the reason
   in one sentence.
4. `apply_look`: for judged findings any verdict other than confirmed/wrong counts as cannot verify. New
   `set_aside(run, findings, questions, reply, step) -> (kept, aside)`: a verdict counts only if the id was asked, the
   kind matches (node: not on this drawing; code: wrong) and `seen` is not empty. A code finding goes if its own verdict
   is wrong, or its non-empty `nodes` are all set aside. A judged finding goes only if its node is set aside and it has no
   drawing evidence. Aside item: `{**f, 'reason': seen}`. `cannot verify` changes nothing. Log one issue with the number
   of unanswered questions; add asked / set-aside counts to `step['result']`.
5. `ask.py`: add the verdict to `LOOK_SCHEMA`; `look()` reads `questions.json`; batch whole questions (max `MAX_IMAGES`
   distinct pictures, max `MAX_IMAGES` questions, text within `MAX_TEXT`), never mixing judged with others, via
   `llm.map_limit(..., 3, ...)`. A failed judged batch raises; a failed node/code batch is logged with `public_error` and
   left unanswered. A question that alone exceeds a limit is not asked.
6. `__main__.py`: `prepare` cleanup adds `set_aside.json`; `verify` passes new args; `finish` calls `set_aside` on
   `st['found'] + kept` only in the judged branch, before `report.score`. If nodes were set aside, append to `skipped`
   "N4: studied in the worksheet, set aside as not on this drawing, so not checked against one." and save `coverage` again.
7. `report.py`: `write(..., aside=())` always saves `set_aside.json`; counts, numbering, picture, `findings.json` use kept
   only; headline sentence naming set-aside nodes; `<details><summary>Set aside (n)</summary>` with title, detail, cells,
   reason, all escaped.
8. `api.py`: return `setAside` (from `run/set_aside.json`, default `[]`) when done.
9. Docs: `api.py` and `__init__.py` docstrings, `agent/README.md`, the `ask.py` line in `docs/client-review-prompt.md`,
   an `ISSUES.md` row.

## Tests first
test_client_review.py (extend `run` helper to call `verify`, `report`): (1) coloured_pipes, `N4` answered not on this
drawing moves all N4 findings including V-105 to set_aside.json, N1-N3 stay, reason in report, N4 in notChecked;
(2) `set_aside` unit: cannot verify, no reply, empty seen, unasked id, marked node, tag in marked and foreign node all stay;
(3) comments: HV-210 and E-201 asked with a picture; no-protection, own-safeguard, no-owner not asked; (4) unchanged rerun
keeps look/reply.json, changed PDF or findings delete it, `report` without `verify` sets nothing aside; (5) equal-count
lumps get different ids; (6) HTML in a reason is escaped.
test_client_review_api.py: (7) fake model takes ids from `## id` lines, allow more than one look call; (8) wrong on a code
finding lands in setAside; judge=false, no key, failed model give []; (9) failing code batch keeps judged findings,
judged == 'done'; (10) batching limits hold, no question split, shared sheet pictures counted once.

Verify: `agent/.venv/Scripts/python.exe -m pytest agent/tests/test_client_review.py agent/tests/test_client_review_api.py`
(about 5 min). Only the 4 known tesseract failures may remain.
