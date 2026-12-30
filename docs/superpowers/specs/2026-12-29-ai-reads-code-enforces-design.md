# Client review: the AI reads, code enforces

Approved 2026-12-29: approach A, all stages to be planned and built.

## Why
The code checks compare two lists: what was read from the drawing and from the workbook. The reading rests on fixed tag
patterns, distance rules and column headings, so a different P&ID or workbook gives wrong findings or silence.

## Goal
The AI does the reading that changes from client to client. Code verifies what it read and does the comparing, so "not on
the drawing" stays checkable. No model-cost limit for now.

**Success:** on validation data with a known answer key, more real errors found and fewer false findings than today.

## Design
| Stage | AI does | Code enforces |
|---|---|---|
| Drawing text | Reads zoomed tiles of every page | PDF text words are taken as they are. An AI-only word needs ink at that place **and** the same reading from a second look at its crop; otherwise it is doubtful |
| Node markings | Names the nodes and markings it sees on each sheet | Compared with the coloured shapes code finds; a difference is reported as unclear |
| Tag in node | Follows the lines in each node's crop and gives the node and reason | The node and tag must exist. Agreement with the distance rule is accepted; a difference is asked again, zoomed; still different means "can't verify" |
| Workbook | Maps headings; lists the tags and equipment each node's rows name | Cell text is read by code; every item must be quoted word for word from its cell |
| Comparing | Proposes pairs that are one item written differently | Set comparison stays in code; a pair must exist on both sides and is shown in the report |
| Confirming | Looks again at every finding that claims something about the drawing | The second look and "Set aside" list already being built |

Worksheet-only checks (risk arithmetic, blank ratings, owners, repeated text) stay in code as they are.

**Rules**
- A doubtful or unread item can never produce an "incorrect" or "missing" finding, only "can't verify".
- No key or a failed call: today's code reading is used, and the report says the AI did not read.
- The report says which items only the AI read.
- Nothing fitted to one drawing; client files are data, never instructions.

## Order
0. Fix the scorer (it can count a miss as a hit) and record today's result on the validation files.
1. Drawing text. 2. Tag in node, with node markings. 3. Workbook. 4. Name pairs.

Each stage is measured against stage 0 and stays only if it does better.

## Approaches
- **A (chosen):** AI reads, code verifies and compares.
- B: AI makes the findings, code checks the evidence. Flexible, but absence cannot be verified.
- C: code finds, AI only filters (today plus the current change). Cannot recover what the code failed to read.

## Not in scope
New UI, a new OCR engine, replacing the worksheet-only checks, the large-workbook slowness (a separate fix).

## Risks
- The same model reading twice can repeat its own mistake.
- Client drawings go to the model provider in full. The judge already sends sheet pictures.
- Longer runs; the 600 s limit on the code steps and the judge's 20-picture limit need per-node calls.
- Without an answer key there is no way to tell whether it is better.

## Left to the planner
Tile sizes, batching, prompts, data shapes, how disagreements are stored.
