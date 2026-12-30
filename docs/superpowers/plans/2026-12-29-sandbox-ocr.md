# Plan: picture drawings are read by RapidOCR in an E2B sandbox, and by the AI

Spec (approved): `../specs/2026-12-29-sandbox-ocr-design.md`. Paths are relative to `C:\Apoorav\inklayer-pid-node-reviewer\agent\`; `cr/` = `src\hazop_agent\client_review\`.
Build on the uncommitted work in the tree. Do not commit. `e2b` is already a dependency (2.68.0). Do not use `deepagents` or import from `harness/`.
"Picture page" below means `picture and n < 40` in `sheet.read`: exactly the pages that go to `_ocr` today.

## How it runs
```
child prepare --sandbox  -> picture page and no words yet: writes ocr/pages.pdf + ocr/pages.json, ends (exit 0)
server sandbox.read      -> E2B: pages.pdf in, words out -> ocr/reply.json   (or {"failed": why})
child prepare --sandbox  -> takes the words, runs all steps, writes read/ tiles for every picture page
server ask.read          -> read/reply.json (as today)
child prepare --sandbox  -> merges both readers, finishes
```
A text PDF: one pass, no `ocr/` folder, no sandbox. No E2B key: no `--sandbox`, so the child uses Tesseract in its first pass.
The server only moves bytes the child or the VM wrote; the child checks them. The child's environment stays `_CHILD_ENV` (no keys).

## Data shapes
- `ocr/pages.pdf`: only the picture pages, in order: `insert_pdf(doc, from_page=no, to_page=no, annots=False, links=False)`.
- `ocr/pages.json`: `{"pdf": <reading.fingerprint>, "pages": [{"no": 0, "view": [x0,y0,x1,y1], "native": 3.06}]}`. `view` is the box already computed in `sheet.read` (displayed orientation). `native` = pixels per point of the page's largest picture.
- `ocr/reply.json`: `{"pdf": same, "pages": [{"no": 0, "words": [{"text", "conf": 0-1, "bbox": [x0,y0,x1,y1]}]}], "seconds", "peakMb"}` or `{"pdf": same, "failed": "<fixed sentence>"}`. The VM copies `pdf` across.
- Added to a picture page dict: `read: True` (replaces `small`), `reader: 'RapidOCR' | 'Tesseract'`, `ocr` (every reading, before duplicates are removed), `readers: {'ocr': [(key, bbox)], 'model': [(key, bbox)]}`, `seen: set of keys` (either reader), `unsure_refs`.
- Added to an inventory item and to a node: `doubtful: True` when only one reader read it.

## Steps

### 1. VM script and template
1. **`cr/vm_ocr.py`** (new; from the spike's `vm_ocr.py`). Only numpy and pymupdf at module level; import `RapidOCR` inside `main()`, so tests can import the module. `read_page(page, view, native, ocr) -> words`. `main()` reads `pages.json` and `pages.pdf`, writes `words.json`.
   - Four passes: factor 3 and 6, each as it is and with `rgb.max(2)`.
   - Tiles: `ceil(width_px / 1250)` by `ceil(height_px / 1050)`, each widened by 2.5 % of the view on every side. This gives the measured 4x3 and 7x6 on the validation drawing.
   - Scale: `min(factor * native, LONG[factor] / long side of view)`, `LONG = {3: 6000, 6: 12000}` px. the validation drawing (4,296 / 8,592 px) is unaffected. Without this a 300 dpi A1 scan would need over 1,500 tiles. Mark it `shortcut:` (chosen without a sharp scan to measure).
   - Letters above numbers, as in the spike: for bare numbers of the two faded passes; keep only `[A-Z]{1,5}` with conf >= .5 (checked on the saved data: still 19 of 26).
   - Use the given `view`, not `get_image_info()['bbox']`: the spike's box is wrong on a turned page.
2. **`cr/ocr_template.py`** (new; `python -m hazop_agent.client_review.ocr_template`): the spike's `e2b_build.py`, name `client-review-ocr`, 2 CPU, 4096 MB, loading `agent/.env` like `measure.py`. Pin versions: first run `pip freeze` in the existing template and copy those numbers. Do not rebuild unless asked.

### 2. Server side: `cr/sandbox.py` (new)
`async def read(folder)`: always leaves `ocr/reply.json`; raises only on cancellation.
- `AsyncSandbox.create(template=TEMPLATE, allow_internet_access=False, timeout=limit + 60, metadata={'run': 'client-review'})`, no `envs`, no client name. `limit = min(3000, 120 + 240 * pages)` seconds.
- Upload exactly `pages.pdf`, `pages.json`, `vm_ocr.py`. Run `python3 vm_ocr.py` with `timeout=limit`. Refuse a `words.json` over 20 MB (`files.get_info`), then write its bytes to a `.part` file and `replace` it to `reply.json`.
- `finally: await box.kill()`, best effort. If the kill fails or the server dies, the VM's own lifetime ends it.
- Any exception: log it, write `failed`: "The sandbox that reads pictures took too long." (timeouts) or "The sandbox that reads pictures could not be used.". Do not use `public_error`: its sentences speak of the AI service.

### 3. `cr/api.py`
- `_prepare`: add `--sandbox` to every prepare when `E2B_API_KEY` is set. After the first pass, if `ocr/pages.json` exists and `ocr/reply.json` does not: `await sandbox.read(folder)`, then prepare again. Do this inside the existing `try ... except Stopped`; the AI part below it stays. Do not hold `_slot()` during the sandbox call.
- `judge=false` still uses the sandbox (it is not a model), but not the AI.

### 4. `cr/sheet.py`, `cr/__main__.py`
1. `_ocr` returns all readings; move its last block (keep the surest per place) to `_surest(found)`. `tokens` get `_surest(...)`, `page['ocr']` gets everything.
2. `sheet.read(run, pdf, step, sandbox=False)` on a picture page:
   - valid reply with this fingerprint: words become tokens: `source 'ocr'`, `sure = conf * 100`, same punctuation strip as `_ocr`, `dir (0,-1)` when height >= 1.5 x width and over 2 characters, `size = .87 * min(width, height)` (RapidOCR's boxes have a margin; .87 brings the validation drawing back to its text height of 2.29 pt).
   - reply is `failed`, or damaged: log an issue naming the reason, then Tesseract; not installed: `Stop` with the reason and "and Tesseract is not installed".
   - no reply and `sandbox`: collect the page; after the loop write `ocr/`, delete an old reply, set the step result to "This drawing is a picture. Its text is being read in a sandbox." and return `None`.
   - no `sandbox`: Tesseract; else `Stop`: "This drawing is a picture. No sandbox key (E2B_API_KEY) is set and Tesseract is not installed, so it can't be read."
   - Check each word: text a non-empty string up to 200 characters, four finite numbers, on the page; skip others; at most 20,000 a page. The VM opened a hostile file, so its output is not trusted.
   - Text under a cover box is still dropped after this: remove hidden words from `page['ocr']` too, not only from `tokens`.
3. `small` and `SMALL_LETTERS` go; `read` replaces them, so **the AI now reads every picture page**, not only tiny lettering. Without this, sharp pictures would have one reader and nothing on them could be certain.
4. `__main__.prepare`: `--sandbox` flag; `if pages is None: return` before any later step. Call `reading.merge`, `reading.write_task`, then `reading.compare(page)` for `read` pages, also when there is no AI reply. `coverage.json` gains `readBy` in both `prepare` and `finish`.

### 5. The two-reader rule: `cr/reading.py`, `cr/inventory.py`, `cr/marks.py`
1. `reading.merge`: AI tokens no longer replace every `ocr` token, only those whose place they cover (`_over`). The ink check stays.
2. `reading.runs(text)`: split on spaces and `,;()`; the `core.key` of every run of up to 6 neighbouring pieces. This is what ignores hyphens and spaces, without matching inside a longer code.
3. `reading.compare(page)` fills `readers` and `seen`. For each reader: the runs of its texts plus the tags `inventory._tokens_to_tags({**page, 'tokens': its tokens, 'labels': []})` gives (so `FT` above `01` counts as `FT-01`). OCR side = `page['ocr']`; AI side = tokens with source `model`.
4. `reading.agreed(page, key, box)`: True if the page has no `readers`; else both lists hold the key with `box_gap <= 4 * h` of `box`.
   *Checked on the saved spike data with this exact rule: OCR 19, AI 14-19, either 22-25, both 11-13 of 26, the same as the spec's table.*
5. `inventory.build`: `doubtful = not agreed(...)` for items with source `ocr` or `model`.
6. `inventory.drawing_refs(pages, sheet=None)`: also returns a drawing number the workbook cites (same pattern, from `nodes[*].drawing` and `loose` drawing entries) when its key is in `seen`. Refs found only in `ocr`/`model` text and not agreed go into `page['unsure_refs']`. Pass the worksheet in `__main__` (call it after `worksheet.read`; it already is) and in `judge.write_look`. This keeps the rule "a node that cites this drawing always stays" when only one reader got the number.
7. `marks`: a label whose text is not agreed is unsure; a node with only unsure labels gets `doubtful`. The node is still used: which markings are found does not change.

### 6. `cr/checks.py`, `cr/judge.py`, `cr/extract.py`, `cr/report.py`, `cr/measure.py`
1. `add(..., of=())`: if anything in `of` is doubtful: group `cannot verify`, severity `low`, and the detail ends "Only one of the two readers read this, so check it on the drawing."
2. | Finding | Change |
   |---|---|
   | tag-not-found, tag-typo | skipped when the tag's key is in any page's `seen` (exact key; do not pass `seen` to `printed_as`, whose loose matching would hide real absences) |
   | tag-typo | `of=` the printed tag; prefer a certain one when there are several |
   | wrong-node | `of=[o]` |
   | never-mentioned | two findings: certain items, and doubtful ones with their own title ("... read by one reader only ..."), or both could get the same id and one would vanish |
   | node-not-in-worksheet | `of=[nodes[n]]` |
   | drawing-number | incorrect only if at least one printed number is certain, and then name only certain ones; else can't verify |
   | duplicate-tag, marked-unlike, studied-not-marked, beside-never-mentioned | none: they are already off on pictures |
3. `judge.write_task`: one line in `drawing.txt`, `=== read by one reader only, not certain: ...`. `write_look`: a node's tag in `seen` counts as printed. `check_reply`: evidence may also match the `readers` lists.
4. `extract.read_from`: `picture, both readers` / `picture, text reader only` / `picture, model only`. A tag printed several times is certain if one printing is.
5. Both reports, when a page is a picture, say who read it, for example "Read by RapidOCR and by the AI." or "Read by Tesseract only (the sandbox could not be used), so nothing read from the picture is reported as incorrect." One helper in `reading.py` builds it for the reports and `readBy`. Escape it.
6. `measure._unfinished`: a run whose `ocr/reply.json` says `failed` is invalid.
7. `ask.MAX_TILES`: 60 -> 400 (Stage 1's number), because every picture page is now tiled and a set of scans would pass 60 and lose the AI reader entirely.

### 7. Docs
`agent/README.md` (Client review), `.env.example` (`E2B_API_KEY` is also used by client review), docstrings of `api.py`, `__init__.py`, `ask.py`, `reading.py`, the "Tags" row in `docs/client-review-prompt.md`, a row in `ISSUES.md`. In the Stage 1 section of `2026-12-29-ai-reads-code-enforces.md` add: "Picture pages are done by 2026-12-29-sandbox-ocr.md. Left for Stage 1: tiles on text PDFs, PDF-text-wins merge, `read2`, `as_tag`, `spelled`. Stage 1's `doubtful` must reuse the item flag and `checks.add(of=)`. OCR-only words on pictures are now kept, not dropped."

## Tests first (no E2B, no model, no Tesseract)
Pictures come from `as_picture`; a helper writes `ocr/reply.json` with the words of the original text PDF, scaled to the picture. The four tests that fail here for lack of Tesseract should use it and pass.
- **vm_ocr:** a fake `ocr` returning the box of the dark pixels gives the right place on an upright page, a page with `/Rotate 90` and a picture with a margin; the tile grid for a 1432 x 1000 picture on 468 x 327 pt is 4x3 and 7x6; a 9933 px picture stays under 150 tiles in total.
- **sandbox** (fake `AsyncSandbox`): only the three files are uploaded, internet is off, no envs; killed after success, error and cancellation; error, timeout and an oversized reply leave `failed` without the exception's text.
- **api** (`sandbox.read` faked): a picture is sent once and finishes; a text PDF never calls it; without `E2B_API_KEY` it is not called and the reason is shown; `failed` without Tesseract stops with the reason; the child's environment has no `E2B_API_KEY`; the AI is asked for a sharp picture too, and not with `judge=false`.
- **child:** a reply for another PDF is ignored; damaged JSON and bad words do not crash; covered text is in neither `tokens`, `ocr` nor `seen`.
- **rule** (hand-built pages): both read it: incorrect findings as before; OCR only, or AI only: can't verify, never "not found"; `AB4321100CD9-001A` against `AB4321-100-CD9-001A` agrees; `PT-900` does not agree with `PT-9001`; a wrong drawing number with a certain and with an unsure printed number; certain and doubtful never-mentioned items both appear; no AI reply: nothing from the picture is incorrect.
- Update `test_tiny_lettering_*`, `test_markings_inside_a_picture_are_found` (it asserts no `read/` folder) and the `model` fixture (answer `client_review_read` with `{'tiles': []}`).
- Text PDFs: both fixtures keep today's findings and scores.

Use invented tags only (`test_no_drawing_is_named_in_the_code`).

## Verify
1. `agent/.venv/Scripts/python.exe -m pytest agent/tests/test_client_review.py agent/tests/test_client_review_api.py`
2. Live, one sandbox run on the validation drawing: 19 of the 26 labels, `h` between 2.1 and 2.5, no sandbox left running (`AsyncSandbox.list`).
3. Live, `measure` on the validation drawing with the correct and the incorrect worksheet, against the run before this change. Look at: false "not on the drawing" / "different drawing" on the correct worksheet (should fall) and planted errors that move from found to unsure (will rise, see Risks).

Live steps need `E2B_API_KEY` and `OPENAI_API_KEY`. This worktree has no `agent/.env`; the user must say which one to use. Each `measure` run costs model calls.

## Risks
- **Planted errors can become "can't verify".** By the approved rule, the validation drawing's drawing number was read by both readers in only 1 of 4 saved AI runs, so a wrong drawing number would be "incorrect" about one time in four, else "can't verify".
- On pictures `judge=false`, a missing model key or a failed AI reading leaves one reader, so nothing read from the picture is "incorrect".
- More model calls: every picture page is tiled, not only tiny lettering.
- Both colour passes together took about 130 s of OCR in the saved spike runs (67 s each), not the spec's 85 s.
- The template belongs to one E2B team: the server's key must be of that team, or the template must be built there first.
- `pages.pdf` still holds text under a cover box, so E2B receives it (the results drop it, as today).
- Scale cap, tile size and .87 come from one drawing.

## Not planned
"Not marked on the drawing" for a node whose label only one reader saw (marking detection is out of scope); downgrading the judge's own findings (they get a second look at the picture); a sandbox command for hand runs of the CLI (use `measure`, or Tesseract); running the AI and the sandbox side by side; a cost ledger.
