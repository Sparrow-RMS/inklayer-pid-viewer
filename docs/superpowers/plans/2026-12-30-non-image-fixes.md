# Plan: fix what is not caused by a poor picture

Code: `agent/src/hazop_agent/client_review/`. Tests: `agent/tests/test_client_review.py` (T), `agent/tests/test_client_review_api.py` (TA).
Build on the uncommitted work; do not commit. General rules only: use made-up tags (`QQ-901`) in code, tests and docs, never a client's.
For each step write the failing test first, then the fix. Steps 1 to 5 in this order; 6 to 9 stand alone.

## Baseline for every step (no model or E2B call)
Copy each saved `look-rules` run folder to a scratch folder and run `python -m hazop_agent.client_review prepare COPY/marked.pdf COPY/worksheet.xlsx --run COPY`
**without** `--sandbox`. It reuses `ocr/reply.json` and `read/reply.json`. Checked: today this gives a `code_findings.json` identical to the saved one in all four runs.
After each step compare `code_findings.json` and `judge/drawing.txt` with the baseline. Any change not listed under "Expect" is a regression.

## 1. Markings: labels and the "logo" nodes (`marks.py`, `checks.py`)
**Cause of the logo nodes (traced).** Two faults together:
- Red instrument boxes hold a tag the AI read whole ("letters + number"). The text reader read only the number and its train letter. That word came back from
  `page['replaced']`, and `node_id(bare=True)` made a node of it.
- No marking has the box's red, so the hue fallback in `find` took the red company logo as its paint. The logo is a few text heights wide.

**Rules**
- a. `_labels`: collect labels from `page['tokens']` + `lines(page)` first. A word (or joined line) from `page['replaced']` is then
  - skipped if its key is a proper part of the key of a model token at the same place (`reading._over`);
  - not used as a label if a label was already found at the same place (same holder box, or `_over`). If it names another node, put that node in the existing label's `maybe` set;
  - otherwise used as today (this keeps `test_a_misreading_by_the_model_does_not_lose_a_node_label`).
- b. Hue fallback: only pens in `far` (reach >= `SPREAD`). Iterate over `far`; do not test `p in far` (that compares whole dicts).
- c. `find`: copy `maybe` to `nodes[id]['maybe']`. `run_checks`: a `node-not-marked` finding for a node in some node's `maybe` gets `of=[{'doubtful': True}]`.

**Tests**: AI "NODE 4" + OCR "NODE 1" in one box gives only N4, doubtful, `maybe == {'N1'}`, nothing unclear, and N1 not marked is "cannot verify"; a red box with AI "QQ-041A" and
OCR "041A" plus a small red patch elsewhere gives no node and nothing unclear; a paler, long marking still matches its label by hue.
**Expect**: in both set 2 runs the `marking-unclear` finding goes. Nodes stay N4 (7 shapes) and N1 (1 shape). (Rule b alone was tried on the saved state and gives this.)
**Risk**: new miss: a picture whose label and paint differ in colour and whose marking is under 20 text heights becomes "label without a marking" instead of a node.

## 2. Keep both readings (`reading.py`, `inventory.py`, `checks.py`, `judge.py`)
Do **not** add the text reader's version to `items`: each misreading would become a "never mentioned" finding. Use it only to withhold a claim or to inform the judge.
- a. `reading.compare`: `page['differ'] = [{tag, key, kind, bbox, ai}]`. Entries: the tags of `inventory._tokens_to_tags` run on `page.get('replaced', [])`, and replaced
  words that `inventory._cited` accepts as a number. Leave out those whose key the model also read near there (`4 * h`, as in `agreed`). `ai` = texts of the model tokens at that place.
- b. `run_checks`, presence: pass `{**{d['key']: () for all differ}, **places}` to `printed_as`, so a train letter, area number or short line number also matches the text reader's version.
  `places` itself stays as it is (near-miss and wrong-node must not use `differ`).
- c. `run_checks`, `silent`: drop a doubtful item if a `differ` entry, or another doubtful item, at the same place (`_over`) has a key in `said`.
- d. Drawing-number detail: after an unsure ref, add "(or X)" with the `differ` tag whose `ai` contains that ref.
- e. `write_task`: after the "read by one reader only" line add `=== the two readers differ, either may be right: X (the AI read Y); ...`. Include drawing numbers.

**Tests**: with `two_readers` (extend it to fill `replaced`): AI "QQ-61", OCR "QQ-01" at one place, worksheet has QQ-01: no `never-mentioned`; worksheet has neither: exactly one, "cannot verify";
`drawing.txt` names both; OCR-only `differ` tags never appear as findings.
**Expect**: no new finding in any run. **Risk**: new miss when a misreading happens to equal a tag the worksheet uses. Accepted: it was already only "cannot verify".

## 3. Alarm letters reach the judge (`judge.py`)
- `write_task`: from `page['tokens'] + page.get('replaced', [])` take texts that are only H, HH, HHH, L, LL, LLL (also joined by space or slash). Give each to the **nearest** `bubble` item on the page if the gap is
  <= 2 text heights. Skip a letter whose middle lies inside the item's own box (a misread part of the tag). Write `=== alarm letters beside an instrument: QQ-901: L; ...`, with `(one reader)` where `reading.agreed` is false.
- `PROMPT`, `drawing.txt` bullet: these letters are alarms drawn at that instrument; the list may miss some, so an alarm not listed is not proof that none is drawn: look at the picture.

**Tests**: L at 0.5 h goes to the nearer of two bubbles; frame letters 30 h away and a letter inside the bubble's box are left out.
**Expect**: saved gaps are 0.1 to 0.6 h for real alarm letters; the next bubble is 1.6 h or more away and frame letters over 30 h. Set 2: L at the pressure indicator, HH at the level alarm (incorrect run). **Risk**: a stray H or L near a bubble; it is only evidence, not a finding.

## 4. Drawing numbers (`inventory.py`, `worksheet.py`, `checks.py`)
**Per-row column.** `worksheet.read`: for every table row with a `drawing` cell, once `current` is known, append `{'sheet', 'cell', 'text', 'label': 'drawing', 'node': current}` to the list that becomes `loose`.
Skip the cell already stored in `n['cells']['drawing']`. In `run_checks`, `long_refs` uses `u.get('node')`.

**`checks.numbers(text, refs)` -> `(right, part, wrong)`**; `cites` = `bool(right) or bool(part) and not wrong` (`elsewhere` keeps using it).
1. Upper case, `QUOTES`; blank out revision, sheet, page, issue and date words with their value ("Rev. 2", "Sheet1", "12/05/2024").
2. Split into words at spaces, `, ; : ( ) &`, line breaks and `/`. From each word on, try the longest run of words first (compare `key` of the joined run):
   - **right**: equal to a ref, or (6+ characters) one ends with the other, or the citation starts with the whole ref;
   - **part**: the ref only starts with or contains it (6+ characters);
   - a cut between two digits counts only at a hyphen of the longer one, so `-001` never matches `-0018`.
3. No match and `_codes` or `_cited` accepts the word: **wrong**.
4. A shorter word with 3+ digits directly after a number shares its beginning ("...-001B/030"): replace the last part of that number (after a `part`: append), then test again.
5. When the field has a right number, another is judged only if it has 3+ hyphen parts or starts with the same letters as a right one ("Unit-300A" is not a drawing). Other words are ignored.

**The finding.** One per wrong number, not per field text, with all its cells; put the number in the id (`where` in `add`), because two findings with this title and node share an id today and the second is lost.
- Pool the right numbers per node (its field and its rows); the cover is its own pool.
- Nothing right in the pool: "incorrect" as today (doubtful rule unchanged).
- Something right in the pool: "incorrect" only if the wrong number is a `near_miss` of a printed ref that nobody in the pool cites. Otherwise "cannot verify", low: "It may be a sheet that was not supplied."
- If the pools disagree about one number, "incorrect" wins.
- No judgeable number at all: no finding; add one "not checked" line.

**`drawing_refs`**: a cited word counts as printed only if a reading **ends with** it (`x.endswith(k)`), not `k in x`; the start of a number, or a code nearby, no longer satisfies it.
`finding['cited'] = [{tag, key, kind: 'drawing'}]` for step 5.

**Tests** (table for `numbers`; printed `AB-100-CD9-001B` and `AB-100-CD9-003`): right + `...-030` split by comma, slash, space or line break: 030 wrong; `...-001B/003`: both right; `...-001B/030`: wrong;
`AB-100/CD9-002A` and `AB-100-CD9 / 002A`: wrong and nothing right; `CD9-001B`: right; `..., Unit-300A` and `(Area 300)`: nothing wrong. A row cell alone wrong is found with its cell; a third sheet that is not
printed is "cannot verify"; two wrong numbers in one node give two findings. All existing drawing-number tests stay green unchanged.
**Expect**: set 2 incorrect: one new "incorrect" `drawing-number` finding with the cover cell, the node's field and its rows. Set 2 correct and set 1 correct: none. Set 1 incorrect: unchanged group.
**Risk**: false alarm where the printed number has a suffix, no hyphens, and the workbook leaves the suffix out.

## 5. What may set a finding aside (`judge.py`, `checks.py`)
- a. `_disproved`: a `drawing` entry is cleared only if `checks.cites(entry['tag'], [x])` for some `x` in `read`. A corrected misreading of the drawing's own number then no longer clears it.
- b. `LOOK`: `read` lists "the tags or drawing numbers the item says are not on the drawing, or cites wrongly"; a drawing-number item is `wrong` only if the cited number is printed as this drawing's own number and is in `read`.
  Correcting how this drawing's number was read does not make it wrong. Change "without reading the tag it cites" in `set_aside` to "tag or number".
- c. `_same_tag(t, s)` with `s` = `{tag, key, kind}`: from `parse_tags(x)`, or `{'tag': x, 'key': key(x), 'kind': 'raw'}` when nothing parses. Do not add `key(x)` when something parses.
  - `t` is a line: same key, or `s` is a line whose hyphen parts start with all of `t`'s parts. The full number clears the short one, never the other way.
  - `t` is a tag: an `s` of kind `line` never clears it. The rest stays (digit area prefix, train letter).
- d. Short metric line numbers look like tags. In `run_checks`, before the presence test: if a cited tag is the first hyphen parts of a line number **written in full in the worksheet** (line without a size in front), use `{**t, 'kind': 'line'}` for `printed_as` and `cited`.

**Tests**: drawing-number + "wrong" + `read: []` stays, with `read` = the cited number goes; `P-901` against read `6"-P-901-A1A` stays; `6"-P-1001` against read `6"-P-1001-A1A` goes, the reverse stays;
`WX-901` with `WX-901-DN80-A1` in the worksheet's equipment list and printed: no `tag-not-found`. The existing parametrised cases stay green.
**Expect**: with 2b, one tag fewer in "could not be found" in both set 2 runs. **Risk**: a pump missing from the drawing is not reported if the worksheet also writes a metric line with the pump's exact letters and number.

## 6. A local gauge is its own instrument (`checks.py`, own-safeguard)
Leave prefixes ending in `G` (2+ letters: gauge, glass) out of `loop` and out of the loop match. The very same tag failing (`t['key'] in mine`) still counts.
**Tests**: `QT-901 fails` with safeguard `QG-901`: none; with `QI-901` or `QAH-901`: found; `QG-901 fails` with `QG-901`: found.
**Expect**: the finding goes in set 2 correct; the three in the two incorrect runs stay. **Risk**: a remote reading written as a gauge is missed.

## 7. Studied twice (`checks.py`)
Compare content words, for the deviation (>= .5) and for the causes (>= .35): remove the `worksheet.GUIDE` and `PARAM` words and a short filler list
(of the to in from at on for and or by with is an than; not "a", which may name a train). If both sides have words with a digit or of one letter and these differ, the overlap is 0. Two equal sets, also two empty ones for the deviation text, count as 1; empty causes count as 0. Keep `_overlap` only if it still has a caller.
**Tests**: "No flow of X to the Y" / "No flow of Z to the W": none; the same deviation twice: found; "No flow" twice: found; "High level in T-901" / "T-902": none.
**Expect** (tried on the saved runs): set 2 correct 4 -> 0; set 2 incorrect 5 -> 1, the planted one (1.0); set 1 none. **Risk**: a repeat written in quite different words is left to the judge.

## 8. Large picture sets (`core.py`, `sheet.py`, `sandbox.py`)
- Move `MAX_SENT` to `core.py`; import it in `sandbox.py` (the test patches it there) and `sheet.py`.
- `_send`: build `pages.pdf` lossless as today. If it is over `MAX_SENT`, build it again with each page as JPEG quality 90 (`insert_image(view, stream=pix.tobytes('jpeg', jpg_quality=90))`), `Interpolate` still set. If still too large, `TOO_BIG` as today.
- `sandbox.read`: `files.write(..., request_timeout=300)` (the default is 60 s); VM lifetime `limit + 600`, so the upload does not eat the reading time (at most 3600 s).

**Tests**: T: `sheet.MAX_SENT` patched below the lossless size gives `/DCTDecode` images, otherwise none. TA: the fake `write` takes `**kwargs`, and `request_timeout` is checked; the lifetime becomes 1200.
**Risk**: JPEG may blur tiny lettering; only sets that fail completely today get it.

## 9. Small pictures beside the drawing (`sheet.py`, `checks.py`)
- `_pictures(page, least=.25)`; the **view** uses `least=.02`, so a title block is read. `_native` and `_painted` keep a quarter: a sharp logo must not set the scale, and its colours are not markings.
- Smaller pictures left out of the view: log a `read` note, set `page['left_out']` to their number, and add "Page 1: 2 small pictures beside the drawing were not read." to `skipped`.

**Tests**: a picture of 10% of the largest is inside `view`; one of 0.1% is not, and is named in `notChecked`; `native` unchanged. **Risk**: a far-off logo of 2% or more widens the view, so the sheet picture is a little smaller.

## 10. Finish
- `ISSUES.md`: one row per fix (53 on), without client tags. Update the docstrings that change.
- `uv run pytest tests/test_client_review.py tests/test_client_review_api.py -q` in `agent/` (before this plan: 177 passed in about 13 minutes, so run it in the background), then the baseline comparison of all four runs.
- Needs a live run, because the questions change and saved answers are then dropped: steps 3, 5b and 8. Run `measure` with a new label on both sets, and only after the user agrees.

## Not in this plan
Near-miss matching against the text reader's version (would only turn one "cannot verify" into another); judging a second number from page order; sizes above 100 MB as JPEG.
