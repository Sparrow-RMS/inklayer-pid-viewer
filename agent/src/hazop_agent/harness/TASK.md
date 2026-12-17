# Task: inventory every item on this P&ID, then divide it into HAZOP nodes

You are reading ONE engineering drawing, a piping and instrumentation diagram (P&ID), in
`input/drawing.pdf` (one page). You produce four files; other programs turn them into the
pipeline's artifacts, so their shapes matter:
1. `output/entities.json`: every item on the drawing and its connections (shape below);
2. `output/interlocks.json`: the cause-and-effect / interlock table (shape below);
3. `output/nodes.json`: the HAZOP nodes, made by the rules in `/input/node_rules.md` (shape below);
4. `output/questions.json`: your open questions for the reviewer (shape below).

You have at most {minutes} minutes; that is a cap, not a target. The inventory is scored first:
write a complete `output/entities.json` before you start on nodes. An unfinished run with no
output scores zero. Stop as soon as both checks pass (step 6): extra passes after that have not
improved the scored result and cost time and money.

## What you have
Your file tools (`ls`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`) see this folder as `/`.
`execute` runs a **bash** command in this folder, inside a sandbox that can only write here, with a
2 minute limit per command; `python` there is this folder's own environment. File tools take paths like `/scratch/x`, but shell commands, and the scripts you write, run inside the run folder: use relative paths there (`scratch/x`, `kit/render.py`, `input/page.json`), never a leading slash.
For anything longer than one line, write a script to `/scratch/` with `write_file` and run it.
Use `write_todos` to keep your plan.

- `/input/drawing.pdf`: the drawing. Page size and rotation are in `/input/page.json`.
- `/input/text_items.json`: every text run in the PDF's text layer, each with an `id`, its text
  (`str`) and an exact `bbox` in page fractions (0-1, top-left origin). These ids are how you
  pin an item to its printed tag (see `textAnchorIds`). The text layer gives you tags, not
  symbols or pipes: valves, fittings, interlock diamonds and every connection must be found on
  the drawing itself. Some PDFs draw their lettering as strokes, so the text layer may hold few
  or no tags: then read every tag from the renders and leave `textAnchorIds` empty.
- `/input/legend.md`: the symbol and abbreviation legend from this project.
{variant_inputs}
- `kit/render.py`: renders part of the page to a PNG; then `read_file` the PNG to look at it:
  `python kit/render.py X0 Y0 X1 Y1 --dpi 200 --out scratch/name.png` (page fractions).
  Zoom in wherever symbols are small; tags are only a few points tall. Every image reaches you
  at most 1600 px on its long side, so for small text render a smaller box, not a higher dpi.
- `/input/node_rules.md`: the HAZOP node-creation rules. Every node decision follows them.
- `/input/revised.json`: the new / modified scope, read exactly from the PDF: ids of text items
  printed in red (`redTextIds`), revision clouds (`revisionClouds`, page-fraction boxes) and the
  number of red strokes anywhere on the page (`redSegments`; logos and title blocks can be red, so
  render where they are before reading them as scope). No red text and no clouds, with the red
  strokes outside the process area, means the sheet has no new scope (rule R6 then makes no node).
- `kit/texts.py`: lists the text items inside a box: `python kit/texts.py X0 Y0 X1 Y1`.
- `/REGION.md`: the instructions every `region` sub-agent gets, including **what counts as an
  item** and the **entity shape**. They apply to `output/entities.json` too; read it once.
- `kit/check.py`: checks `output/entities.json` and lists problems: `python kit/check.py`.
- `kit/check_nodes.py`: checks `output/interlocks.json` and `output/nodes.json` with the
  pipeline's own Step 7 checks (coverage, interlock assignment, loops kept whole, relief with its
  equipment, R6, size) and prints exact facts computed from your entities (control loops, relief
  devices, off-page connectors, duplicate trains): `python kit/check_nodes.py`. It reads
  `output/entities.json` too, so run it after that file exists.
- You may install packages with `python -m pip install <pkg>` if they help (OpenCV, numpy,
  shapely, ...). pymupdf is installed.
- `/scratch/`: put every script, image and note you make here. Keep the scripts; they are part of
  the record of how you worked.

## Output: `output/entities.json`
What counts as an item, and each entity's fields, are in `/REGION.md`.
```json
{
  "drawingMeta": {
    "titleBlock": [{"key": "drawingNumber", "value": "..."}],
    "notes": [{"ref": "1", "text": "..."}],
    "legend": [{"key": "GV", "value": "gate valve"}],
    "revisions": [{"key": "B", "value": "12.10.2021 issued for approval"}],
    "referencedDrawings": ["..."],
    "overallDescription": "2-4 sentences on what the sheet covers"
  },
  "entities": ["... one object per item, in the entity shape from /REGION.md ..."],
  "notes": "what you found hard, what you are unsure of, what you would do with more time"
}
```

## Output: `output/interlocks.json`
The cause-and-effect / interlock table, row by row, exactly as printed. When the sheet has no
printed table but defines interlocks elsewhere (general notes, a note beside a symbol, a legend
row), transcribe each defined interlock as a row and set `tablePresent` to false. Interlock
symbols drawn on the sheet whose action is written nowhere are not rows: list their numbers in
`notes` as "action not defined on this sheet".
```json
{
  "tablePresent": true,
  "tableTitle": "heading as printed, or \"\"",
  "modes": ["ST-V305 FILLING MODE"],
  "interlocks": [
    {
      "ref": "I-10",
      "mode": "ST-V305 FILLING MODE or null",
      "kind": "trip | permissive | auto-close | auto-open | alarm | other",
      "text": "the full row text, verbatim",
      "causeTags": ["LT-025"],
      "finalElementTags": ["P-13A"],
      "requiredStates": [{"tag": "XV-101", "state": "open | closed | running | stopped | not-started | inline | other"}],
      "markedRevised": false,
      "unverified": false,
      "unverifiedReason": ""
    }
  ],
  "notes": "unreadable rows, numbering gaps, interlocks drawn but not defined"
}
```

## Output: `output/nodes.json`
One node per operation, made by `/input/node_rules.md` (Steps 0-6; Step 7 is what
`kit/check_nodes.py` runs). `entityIds` are your own ids from `output/entities.json`: every
equipment item, valve, line and connector belongs to exactly one node (or to `outOfScope`, with
the note that supports it), instruments and interlock symbols too. `processIds` is always `[]`.
```json
{
  "sheetPatterns": ["P1", "P2"],
  "nodes": [
    {
      "localId": "N1",
      "name": "short and functional, e.g. Slop pumps P-14A/B to tanker loading",
      "processIds": [],
      "entityIds": ["pumps-e1", "pumps-e2"],
      "boundaryFrom": [{"tag": "exact tag / line no. / connector, or UNVERIFIED", "kind": "valve | flange | nozzle | connector | equipment | line | other", "note": ""}],
      "boundaryTo": [{"tag": "...", "kind": "nozzle", "note": "e.g. 3\" GV at outlet nozzle N2"}],
      "equipmentTags": ["P-14A", "P-14B"],
      "designIntent": "To <verb> <material> from <X> to <Y> at <P, T, flow>",
      "designConditions": {"pressure": "...", "temperature": "...", "material": "...", "source": "data block it came from, or UNVERIFIED"},
      "controlLoops": ["LT-026"],
      "interlockRefs": ["I-11"],
      "reliefDevices": [{"tag": "PSV-101", "setPressure": "as printed, or UNVERIFIED"}],
      "parameters": [{"parameter": "flow | level | pressure | temperature | composition | mixing | phase | reaction | other",
                      "name": "what exactly", "highSafeguards": ["tags / interlock refs"], "lowSafeguards": ["..."]}],
      "vacuumProtection": "vent tag, \"NONE SHOWN\", or null when there is no atmospheric tank",
      "keyDeviations": [{"guideword": "NO | MORE | LESS | REVERSE | AS WELL AS | PART OF | OTHER THAN | EARLY | LATE | BEFORE | AFTER",
                         "parameter": "flow", "detail": "what deviates", "credibleCause": "the cause in this node, or not credible: <why>",
                         "safeguards": ["tags / interlock refs"]}],
      "operatingModes": ["C&E modes this node covers"],
      "utilitiesAsSafeguards": [],
      "typicalOf": null,
      "differencesFromTypical": [],
      "revisedScope": false,
      "justification": [{"rule": "O1 | O2 | O3 | O4 | O5 | R1-R6 | G1-G6 | D1-D5 | S", "reason": "why THIS grouping / boundary follows from the rule, citing tags"}],
      "unverified": ["Each missing value that passes the three tests, with the test it affects (credibility / safeguard / severity). Other gaps go in notes. A gap shared by typical items is listed once, on the first node, with \"(also N2, N3)\"."]
    }
  ],
  "consistencyFindings": [{"check": "tag-not-on-drawing | tag-not-in-table | open-and-closed | permissive-trip-mismatch | copy-paste | unprotected-new-scope | protection-gap | other",
                           "interlockRefs": [], "tags": [], "detail": "..."}],
  "outOfScope": [{"entityIds": ["..."], "reason": "cites the drawing note that supports it"}],
  "notes": "what a reviewer should know: judgement calls, and how each check_nodes warning is answered"
}
```
`justification` is the record of why each node is grouped the way it is: one entry per rule that
decided its membership or a boundary, naming the items it moved. A reviewer reads it instead of
re-deriving the node.

## Output: `output/questions.json`
Where you would assume, ask instead, and record the assumption you used. Use your own ids
(`entityIds` from `output/entities.json`, `nodeIds` as `N1`..). Write it in the same pass as
`nodes.json`.

Decide whether a missing value is a study input with three tests: it changes **credibility** (can
the deviation happen?), **safeguard credit** (does a safeguard count?), or **severity / time**
(how bad, how fast?). Name the document that would answer each question (C&E, the referenced
P&ID, tank datasheet, F&G layout).

Label every question with a `purpose`:
- `needed`: the answer could change a node boundary, a credible scenario, a consequence, or a safeguard assessment (the three tests). `clarify`: it improves understanding, but you can name no specific study effect. `record`: a drafting or documentation gap (line numbers, XX sizes, note leaders, nozzle numbers repeated on typical tanks, materials, civil details). Write it in `notes`, or as a `record` question, never as `needed`. Never invent an effect to justify a question. Ask one question per gap per data block or source document: tanks with different data blocks get separate questions.
- `effect`: what the answer would change: a boundary, a credible scenario, a consequence or a safeguard assessment (`needed`); what it would clarify (`clarify`); `""` (`record`).
- `choices`: suggest 2–4 distinct, short, plausible answers when useful. Preserve these choices when merging region questions, and add them for new questions. Never invent numeric values. For example, vent capacity choices can describe whether capacity is sufficient or insufficient for the maximum credible flow. Use `[]` when plausible choices would require guessing, and for `record` or `identity` questions. The viewer supplies “Other” and “I don't know.”

Parameter rule: Flow: ask only for the maximum filling / emptying rate, and only where it sets the time from an alarm to a consequence or the load on a vent. Temperature: do not ask for a value for storage at ambient temperature with no heat source; judge it qualitatively (fire exposure, solar). Pressure: ask whether the vent or relief device can pass the maximum credible flow (its capacity against that flow), not the operating pressure of an atmospheric tank; the sizing calculation, test certificates and set-pressure records are actions to verify, not questions. Level: ask for alarm and trip setpoints and the overflow level when an alarm or trip is to be credited.
```json
{"questions": [{"id": "Q1", "kind": "identity | connection | interlock | data | boundary | node",
  "purpose": "needed | clarify | record",
  "effect": "what the answer would change (needed), what it would clarify (clarify), '' (record)",
  "question": "plain words, one question", "whyItMatters": "...",
  "choices": ["...", "..."],
  "assumedMeanwhile": "what the output assumes until answered",
  "entityIds": ["tk01-fa4", "tk05-e44"], "nodeIds": ["N1", "N5"], "interlockRefs": []}]}
```

For a question with a known information need, data block, operating mode and identified targets, add an optional
`scope` object with string fields `need`, `dataBlock`, `source` and `mode`. Name the specific fact in `need`
and the exact data block in `dataBlock`. Give the requested document identity and revision in `source`
when both are known. Use an empty source when the reviewer must supply the document or revision. Put every
target in the question's three ID/reference arrays, with empty arrays where appropriate. Omit `scope` when
the information need, data block, mode or targets are uncertain. When merging region questions, retain scope
only when those fields still apply to the full merged target list.

## How to work: split the sheet, work the parts in parallel, join, then make the nodes
1. Survey: render the whole page, read `/input/text_items.json`, the legend, `/input/revised.json`
   and `/input/node_rules.md`. Decide how the sheet divides into **regions**, one per major unit
   (a tank with its nozzles, instruments and outlet piping; a pump set; a header area). Give each
   region one box (never two separate windows); neighbouring boxes may overlap by at most 0.02
   of the page. The slowest region sets the pace for the whole run, so aim for similar numbers of
   text items per region (count them from `/input/text_items.json`) and split a crowded unit
   rather than giving one region far more than the others. Find where the C&E / interlock table, the general notes
   and the title block are. Write the plan (each region's name and box in page fractions, and the
   table/notes box) to `/scratch/plan.md` with `write_todos` items.
2. Start every sub-agent **in parallel**: issue all of these `task` calls **in the same message**
   so they run at the same time (one call per message would run them one after another).
   - **One `region` sub-agent per region** (`task` with `subagent_type: "region"`). It already
     has the region rules, the entity shape, the item rules and the legend (`/REGION.md`), so its
     task message only needs: the region's name, its box, its neighbours, and which shared pipes
     at its edges it owns. Do not repeat the rules in the message. It writes
     `/scratch/regions/<region>.json` and returns a short summary.
   - **One table sub-agent.** Give it the table/notes box and the `output/interlocks.json` shape.
     It zooms into the C&E / interlock table (if any), the general notes and the title block,
     writes `output/interlocks.json`, and writes `/scratch/regions/meta.json` with the
     `drawingMeta` block (title block, notes, legend, revisions, referenced drawings). It reads
     interlock definitions from notes as well as tables, and records the interlock symbols drawn
     on the sheet that nothing defines. It returns a short summary of what each interlock does.
3. Join (after every sub-agent has returned): merge the region files into
   `output/entities.json`.
   - The same item can appear in two regions where they overlap: merge entities that share a
     `textAnchorIds` entry, or that are the same untagged symbol at the same place; keep the
     better-supported one and union their connections.
   - Connect pipes that cross region edges, using each region's "continues beyond" notes and
     your own renders of the edge.
   - Take `drawingMeta` from `/scratch/regions/meta.json`.
   - Merge the regions' questions into `output/questions.json`, one per gap per data block or
     source document, keeping each question's `purpose` and `effect` and applying the rules in
     the `output/questions.json` section.
4. Check the inventory: run `kit/check.py`. It fails until every line has a route and
   connections. Fix what it reports from what you see on the drawing. Never make up routes or
   connections to satisfy it: your answer is scored against a hand-checked key of the real pipes,
   so invented connections count against you, and a line you could not trace is better left with
   low confidence and a note. Write `output/entities.json` now, before nodes.
5. Make the nodes: follow `/input/node_rules.md` Steps 0-6, starting from the regions' node
   candidates. A region is not a node: merge candidates that are one operation (O2, Step 5),
   split one that holds two, move boundaries to positive isolation points (R4), give the transfer
   node its suction (R2), and assign every interlock to the node where its final action happens
   (G2), using `output/interlocks.json`. Write `output/nodes.json`.
6. Check the nodes: run `kit/check_nodes.py`. Fix every ERROR from the drawing, not by moving
   items to silence it. Answer every warning in the node's `justification` or in `notes`. If a
   fix changes an entity (a missed item, a wrong connection), fix `output/entities.json` too and
   re-run both checks.
7. When both checks pass, make sure `output/questions.json` lists the assumptions that follow the
   rules in its section (documentation gaps go in `notes` or as `record`), write
   your final notes and stop. Do not start review sub-agents or
   extra audit passes.

Explain your decisions briefly as you go; your messages are kept as the record of the run.
