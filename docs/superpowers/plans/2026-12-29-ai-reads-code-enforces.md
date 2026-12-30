# Plan: the AI reads, code enforces (stages 0-4)
Decisions 1 and 2 use the bold defaults below; the validation set is the validation drawing (marked PDF, correct and incorrect worksheets, answer key xlsx), kept outside the repo.

Spec: `../specs/2026-12-29-ai-reads-code-enforces-design.md`.

Paths are relative to `C:\Apoorav\inklayer-pid-node-reviewer\agent\`; `cr/` = `src\hazop_agent\client_review\`. Start only when the judge-filters coder has finished, because this touches the same files. I ran today's code on both fixtures and read the modules.

## Decisions for the user (answered, see the line under the title)
1. **Should new stages be on in the server before they are measured?** The design says a stage "stays only if it does better", and no validation files exist here. **Default: on**, switched off by removing a name from `ASKS` in `cr/api.py`.
2. **Does the AI also read in `mode=drawing`?** **Default: yes for stages 1-2.** This changes `test_drawing_only_never_calls_the_model`. `judge=false` still means no model at all.
3. **Validation files.** Downloads holds `the validation drawing planned test - answer key.xlsx` and `the validation drawing worksheet - correct.xlsx` / `- incorrect.xlsx`. I saw the names only and did not open them. Are these the validation set, and which PDF goes with them?

## Shared mechanism (built in stage 1, reused by 2-4)
The child process has no keys and the server never opens client files. So `prepare` writes questions, the server answers them, and `prepare` runs again.

- **`core.Run.ask(name, pdf_print, questions, draw)`** writes `run/<name>/questions.json`:
  - `{stamp, questions: [{id, text, pictures, ...code-only fields}]}`. `stamp` is the sha1 of the PDF fingerprint plus the questions.
  - Returns `{id: answer}` from `reply.json` `{stamp, answers: [{id, ...}], failed: [ids]}` if the stamps match. Otherwise it deletes the reply, calls `draw` for the pictures and adds the name to `run/pending.json` immediately, so it survives a `Stop`.
  - Questions must be in sorted order. Set order differs between processes and would change the stamp.
- **`prepare --ask read,place,...`** (default empty = today's code reading, no tasks). A name not listed is never written. A downstream task is written only when its upstream task is not pending.
- **`prepare --again`** reuses `run/pages.pkl` (pages plus the `read` step's issues and result), so OCR runs once. Without the flag it is ignored and rewritten, so a stale cache can't be used.
- **`ask.answer(folder, name)`** is one generic function:
  - `TASKS[name] = (prompt, schema, pictures_per_call)`; every schema is `{answers: [{id, ...}]}`.
  - Take the batching out of `look()` into `_batches` and reuse it. A failed batch goes through `public_error` and its ids into `failed`. It never raises.
  - Append `UNTRUSTED` to every prompt.
- **`api._prepare(folder, asks, ...)`** loops: prepare, answer everything pending with `asyncio.gather`, prepare `--again`, until nothing is pending (cap 8 rounds; the longest chain is read, read2, place, place2). Re-raise `Stopped` only if the last pass stopped. `asks = ()` without a key or with `judge=false`.
- **Cleanup in `prepare`:** delete `pending.json`; on a drawing-only run also remove `book`, `book2`, `pairs`.
- **`coverage.json`** gains `aiOnly`, `notCertain`, `pairs`, `notRead`. The API already returns coverage. Both report writers show them, escaped. `notRead` states for each stage that the AI did not read, or which parts failed.
- **The rule is enforced in one place:** `checks.add(..., of=items)`. If any item has `doubtful` or `unplaced`, the group becomes `cannot verify`, severity low, and the detail says why. Lumped findings are split first, so one doubtful item does not downgrade the sure ones.

---

## Stage 0: scorer and baseline
**Cause:** `report.score` runs loose patterns over a finding's text *including the quoted cell text*, never looks at which check fired, and takes the first match. A finding that merely cites a cell containing the words counts as a hit. `rated` also matches "operated".

1. **Key format** (`report.load_key`, `report.score`):
   ```
   {"source": "...", "expected": [{"what", "check": ["tag-not-found"], "group": "incorrect", "nodes": [], "tags": [], "cells": ["Sheet!J11"], "words": ["regex"]}],
    "also": [{same fields, "right": true|false}]}
   ```
   - `what` and `check` are required. An unknown field or a missing `check` stops with a message.
   - Match = check listed AND all `nodes` in `f['nodes']` AND all `tags` (by key) among tags parsed from title+detail or drawing labels AND at least one of `cells` cited AND all `words` in title+detail+question. Never search cell text.
2. **Result:** each item gets `found`, `status` and `matches` (count, so an ambiguous key shows). Status is `found`, `unsure` (matches, but the group is can't verify), `set aside` or `missed`. Only `found` counts. Pass `aside` to `score`. Extras split into `right`, `wrong` (known false) and `unjudged`; unjudged is never counted either way.
3. Update the headline and table in `report.write` and the print in `finish`. Convert both `*.key.json`. Judged items use `check: ["judgement", "copied-text"]` plus tags and words.
4. **`cr/measure.py`** (new; `python -m hazop_agent.client_review.measure CASES --label L [--ask ...] [--no-judge] [--times N]`):
   - Each case folder has `marked.pdf`, `worksheet.xlsx`, `key.json`.
   - Load `agent/.env`. Move the body of `api._run` into a helper that both use, so the measured path is the server's path.
   - Write `CASES/_results/<label>/...` and `scores.json`; print found / unsure / missed / wrong / unjudged beside earlier labels. A case whose judge failed is marked invalid.
   - Client cases stay outside the repo. `--ask` starts to matter in stage 1.

**Tests first:** a finding whose *cell* holds the expected words but whose check differs is missed; `N1` does not match `N10`; can't verify gives `unsure`; a set-aside expected finding is reported as such; a bad key field stops; one `measure` run with a fake model.

**Baseline (code only, measured today):** comments 8 of 10 with 9 findings; coloured_pipes 6 of 7 with 8 findings. The new keys must give the same counts. Record it in `ISSUES.md`. The baseline with the judge needs a live run.

---

## Stage 1: drawing text (`read`, `read2`)
Picture pages are done by 2026-12-29-sandbox-ocr.md. Left for Stage 1: tiles on text PDFs, PDF-text-wins merge, `read2`, `as_tag`, `spelled`. Stage 1's `doubtful` must reuse the item flag and `checks.add(of=)`. OCR-only words on pictures are now kept, not dropped.

1. **`reading.py`:** tile every page. `TILE = 1200`, so a tile with its overlap stays under about 1,500 px. Replace the 60-tile error with a cap of 400; tiles over it are listed as unread. Answer: `{id, items: [{text, kind: tag|line|nozzle|node label|drawing number|note, at, bubble, turned}]}`.
2. **Merge**, in this order for each item:
   - The code already has that key at that place: nothing to add.
   - It equals the PDF text at that place (joined tokens): add a token with `source: 'text'` and `kind`. This covers `PSV 1001`.
   - It overlaps different PDF text: PDF text wins, drop it.
   - OCR has the same key there: accepted, two independent readers agree.
   - No ink: refused, as today.
   - Otherwise AI-only: goes to `read2`.
3. **`read2`:** one crop per AI-only tag, line, nozzle, label or drawing number. Do **not** tell the model the first reading. Accept if the same key is among its texts; else `doubtful: true`. AI-only notes are not asked again and stay doubtful. OCR-only words become doubtful once the AI has read that tile; on `small` pages they are dropped, as today.
4. **`core.as_tag(text, kind)`** makes a tag from text `parse_tags` can't read (`21PT1001`). `inventory._tokens_to_tags` uses it for tokens carrying a `kind`, and copies `doubtful` to the item.
5. **`core.spelled(tag)`**: a regex allowing space, `-`, `.`, `/` between letter and digit runs, not inside a longer code or pipe number. Before claiming a tag is absent, `checks` searches the printed lines with it; before "never mentioned" it searches the node's cells. This works without a key.
6. **`checks.py`:** a tag found only in doubtful items goes to the can't-verify lump (its text must no longer always say "the drawing is a picture"). Doubtful items cannot support tag-typo, never-mentioned, duplicate-tag, marked-unlike or wrong-node. `inventory.drawing_refs` ignores doubtful tokens.
7. **`marks._labels`:** skip doubtful tokens, and compute `read` only for picture pages. Otherwise one AI word on a text PDF switches on line-joining and invents labels.
8. `extract.read_from` says when a reading is not certain. `judge.write_task` adds a "not certain" line to `drawing.txt`.

**Tests first** (replies faked; paste a rendered `XV-9xx` image onto `comments.pdf` and name it in the workbook):
- no AI: "not on the drawing"; read + same second look: no finding, listed in `aiOnly`; different second look: can't verify; read on blank paper: refused, finding stays;
- PDF text beats a differing AI reading; `PSV 9001` printed is not reported absent;
- a failed batch leaves today's result and fills `notRead`; the loop ends; `--again` does not re-read;
- the picture merge is tested in-process on hand-built pages (no tesseract here).

Update the two tiny-lettering tests and the `model` fixture (default `{'answers': []}`).

**Risks:** the same model repeats its mistake (the blind second look helps only partly). On picture sheets absence stays "can't verify" by design. Without tesseract a picture still stops before the AI is asked; left as is.

---

## Stage 2: tag in node, node markings (`marks`, `place`, `place2`)
New module `cr/placing.py`.

1. **Node ids first** (`core.node_id`, `NODE_RE`): accept one dotted part, so `Node 1.1` is `N1.1` and `1.0` is still `N1`. Also fix the name-stripping regex in `worksheet.read`. Today `Node 1.1` and `Node 1.2` both become `N1`, and a bare `1.1` is not read. `Node 1-1` stays ambiguous (it may be a range) and is left.
2. **`marks`:** one question per page (overview plus tiles). Answer `{id, nodes: [{label, colour, tile, at}]}`. Ask before `marks.find`, compare after. `label` goes through `node_id` and needs ink at the place.
   - Seen by only one side: append to `unclear`, which already yields `marking-unclear` / can't verify.
   - `node-not-in-worksheet` for a node in `doubtful` is downgraded too (today only `node-not-marked` respects it).
   - Code finds nothing: still `Stop`, but the message names the nodes the AI saw.
3. **`place`:** for each page and node take the shapes' box plus 12 text heights, tiled at 16 px per letter, max 1,500 px. Ask each item once, with the node it is nearest to. Skip items on two markings and items outside every box. Pictures: whole node crop plus tile. Ids and text must be neutral (`place_1`) and never reveal the code's answer. Answer `{id, tags: [{item, node: <listed node>|none|cannot tell, reason}]}`. An unknown node or item, or an empty reason, counts as unanswered.
4. **Decision table:**

   | Code | AI | Result |
   |---|---|---|
   | on / beside N | N | accepted |
   | nearest N (not in it) | N | `how='on its lines'`, placed in N |
   | nearest or none | none | stays unplaced |
   | anything else | differs or cannot tell | `place2`, tighter crop at 24 px per letter |
   | `place2` equals the code | | code's answer accepted |
   | `place2` still differs | | `unplaced: true`, both answers in `notCertain` |
   | unanswered | | today's code result, counted in `notRead` |

5. Add `'on its lines'` everywhere `how` is tested: `extract.build` ("In the node"), `checks` (`where` in wrong-node; excluded from studied-not-marked), `judge.write_task`, `report.write_extraction`.

**Tests first:** each table row as a unit test; `1.1` / `1.2` stay two nodes on both sides; a node only the AI sees gives can't verify, not "not marked"; an `unplaced` item never gives incorrect or missing; no question contains the code's answer.

**Fallback:** the distance rule, unchanged. **Risks:** too many "cannot tell" answers would turn true findings into can't verify; the `unsure` column shows this. `pipeline/network.py` is not used: the design has the AI follow the lines.

---

## Stage 3: workbook (`book`, `book2`)
New module `cr/mapping.py`.

1. **No-key fix first** (`checks.py`): `Existing risk reduction measures` is not recognised today, so every row looks unprotected. If a sheet has no recognised safeguard column, give one can't-verify finding naming the unrecognised headings and skip `no-protection` for that sheet. Do the same for `empty-deviation` (cause, consequence), `not-rated` and `no-owner` when the column is missing *and* the sheet has unrecognised headings.
2. **`book`:** for each visible sheet send the first 40 rows as `cell<TAB>text`. Answer `{id, columns: [{cell, quote, field}]}`; `field` is a key of `worksheet.COLUMNS` or `other`. Code checks that the quote is the whole cell text.
3. **`worksheet.read(..., names)`**, `names = {sheet: {normalised heading: field}}`:
   - `_header` and the META label lookup use the regex first, then `names`. Mapping by text also covers headings repeated further down.
   - A row directly under a heading row whose filled cells are all mapped headings adds its fields (S / L / R under "Risk").
   - Code and AI disagree: keep the code's column, log it, put both fields in `ws['unsure'][sheet]`; findings that rest on them become can't verify.
4. **`book2`:** each node's cells in chunks of about 30,000 characters. Answer `{id, items: [{sheet, cell, quote, kind: tag|line|nozzle|equipment}]}`. The quote must be in that cell with **no letter or digit touching either end** (`PT-100` is not in `PT-1001`).
   - Not parsed by code: `ws['extra'][(sheet, cell)]` via `as_tag`.
   - Parsed by code but not listed by the AI in an answered chunk: doubtful, so "not on the drawing" becomes can't verify (reference numbers that look like tags).
   - `equipment` words are kept for stage 4 and make no finding.
5. **`checks.py`:** move the building of `used` into `mentions(ws)`, which adds `extra`. For a cell split into several safeguards, attach a tag only to the part that contains it.
6. **`ask.judge`:** over 20 pictures or `MAX_TEXT` it fails outright today. In that case call once per node (its `=== N` section, its pictures, the sheet pictures) and merge. Any failed call still raises.

**Tests first:** an unknown safeguard heading without AI gives no `no-protection`; mapped gives the right ones; an invented quote is refused; the boundary case above; `21PT9001` in a cell matches the drawing; disagreement gives can't verify; two-row headings; the judge splits at 21 pictures.

**Left:** own-safeguard and copied-text still use `parse_tags` only, so unusual tag formats are missed there, not misreported. `prepare` re-reads the workbook on each pass; the large-workbook slowness is out of scope.

---

## Stage 4: name pairs (`pairs`)
1. **Tighten `checks.printed_as`** (works without a key). Today `T-1001` on the drawing hides a missing `PT-1001`, because any suffix matches. Allow a leading difference only if it is all digits (area number); a pipe-number fragment must be whole hyphen-separated parts. Use the same helper in the never-mentioned filter. Every non-exact match is recorded as a pair, `by: 'code'`.
2. **`pairs`** question: worksheet names not on the drawing (typo candidates excluded) plus equipment words, and drawing tags no row mentions. Answer `{id, pairs: [{worksheet, drawing, reason}]}`.
3. **Accept** only if both names were in the lists sent, the digits are equal (so a wrong number is never explained away), each name is used once, and the reason is not empty. Equipment words have no digits: they may only silence never-mentioned, never tag-not-found.
4. An accepted pair removes tag-not-found / never-mentioned for those names. The report lists it under "Taken as the same item" with who paired it and why. It is not used for wrong-node.

**Tests first:** `PT-9001` missing beside `T-9001` is reported; `21-PT-9001` pairs with `PT-9001` and is shown; a pair with different digits, a name not sent, or a name used twice is refused; both fixtures keep their HV and PAHH findings; HTML in a reason is escaped.

**Risk:** a wrong pair with equal digits hides a real absence. It stays visible in the report.

---

## Verify
After each stage run `agent/.venv/Scripts/python.exe -m pytest agent/tests/test_client_review.py agent/tests/test_client_review_api.py`. Per the earlier plan, only the 4 tesseract failures may remain. Both fixtures must keep the stage 0 counts with no `--ask`. Prompts and code must not use any tag from the fixtures (`test_no_drawing_is_named_in_the_code`); use 9xxx numbers. Add an `ISSUES.md` row per stage; update `README.md`, the docstrings and `docs/client-review-prompt.md`.

| | Tests here prove | Only a live run shows |
|---|---|---|
| 0 | scoring rules, code-only baseline | baseline with the judge |
| 1 | merging, refusal, fallback | reading accuracy, position accuracy, tile size |
| 2 | decision table | whether the AI follows lines correctly, share of "cannot tell" |
| 3 | quote checks, mapping | unusual workbooks |
| 4 | acceptance rules | pair quality |

**Keep rule:** run `measure` with the previous stages, then with the new one added, `--times 3` each. Keep the stage if `found` rises or `wrong` falls and neither gets worse. Unjudged extras need a person first. Two made-up fixtures can show breakage, not improvement.

**What could break:** steps in the status view restart on each pass; runs get longer; API tests get slower from the extra passes.

**Skipped / not checked:** no live model call; the two suites were not run; Downloads files were not opened. Not planned: letter-size estimation without tesseract, `network.py`, wider tag regexes. **Main risk:** until the validation set has been run, no stage can be shown to be better.
