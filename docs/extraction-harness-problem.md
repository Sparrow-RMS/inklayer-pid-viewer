# Agentic P&ID extraction: problem statement and open problems

Scope: **step 1, extraction** only, meaning everything up to the step 1 artifact (`step1.json`) and
the traced pipe network (`step1-network.json`). Nodes, worksheets and the viewer are out of scope.

Reference drawing: [`HW037-350-E-PR-DG-010`](../data/eval/HW037-350-E-PR-DG-010/drawing.pdf),
Phase-1 drain system, POL storage terminal at Kanech, rev B. It has one page, a real text layer
(about 400 text lines) and vector strokes. Its hand-checked answer key sits next to it
(`lines.csv`, `instruments.csv`, `equipment.csv`, reviewed in `review.html`). A second drawing,
[`HSD Piping P&ID 01 of 03`](HSD%20Piping%20P&ID%2001%20of%2003%201.pdf), is the hard case:
its tags are drawn as outlines, so its text layer holds only the title block and notes.

## 1. How extraction works today

| Part | How | Code |
|---|---|---|
| Text layer | Exact text runs and boxes from the PDF | `pipeline/pdf.py` `extract_text_items` |
| Vector strokes | Exact stroked segments from the PDF | `pipeline/pdf.py` `extract_vector_segments` |
| Entity inventory | Page cut into overlapping tiles (3x2 on an A1 sheet, 12% overlap); one model call per tile, plus one whole-page call for title block and notes (7 calls for DG-010) | `pipeline/step1/extract.py`, `tiling.py` |
| Clean-up | Merges tile duplicates, pins tags to text-layer boxes, rebuilds split bubble tags ("PG" over "058"), adds tag-like text the model missed | `step1/extract.py` `assemble_page` |
| Pipe network | Fixed rules over the strokes: open paths, collinear joins, dash-dot and hatch filters, T-junctions, arrowheads, line numbers read from nearby text | `pipeline/network.py` |

Limits of this design:
- **One look per tile.** The model can't zoom in, check a count or take a second look.
- **Fixed geometry rules.** The pipe tracer assumes certain drafting conventions: pipes drawn as
  open strokes, symbols as closed shapes, particular dash and hatch patterns. Drawings exported
  from other CAD tools break those rules.
- **No text layer, no anchors.** On the HSD sheet every tag position comes from the model's
  estimate, and line numbers can't be read beside pipes at all.
- **Scanned PDFs** have neither text nor vectors.

## 2. The original idea

Give a coding agent the PDF in a sandboxed workspace, with:
- vision (render any region of the page at any zoom and look at it),
- a scratchpad where it writes and runs its own scripts,
- the freedom to install packages (OpenCV, shapely, ...),

and **no hand-written vector rules**. The agent works out the symbols, tags and pipe connections
itself, then writes the same step 1 JSON the pipeline produces, so steps 2 to 4 run unchanged.
The goal is extraction that handles **any P&ID**, including ones that break the current
conventions. Every script, image and decision it makes is kept as a trace.

Success is measured against the answer key, not by the agent's own say-so:
- recall and precision for instruments, interlock symbols, numbered lines and equipment;
- **connections**: for each line, the right "from" and "to";
- untagged items (valves, fittings, the drain trench);
- cost, wall time, and how much two runs on the same drawing differ.

The comparison has three arms: the current pipeline (baseline), the agent with the existing
vector and network tools (variant A), and the agent with no vector tools (variant B, the
original idea).

## 3. What the DG-010 answer key contains

| Category | Rows | Notes |
|---|---|---|
| Numbered lines | 21 | e.g. `3"-SLP-003-A21A` from tank nozzle N2 to P-14A suction |
| Unnumbered pipes and channels | 5 | including **L22**, a double line read as an open drain trench, not a pipe |
| Instruments | 21 | LT/LI-025 and 026, PG-058 to 061, XL/SS/PB-036 to 039, ES-09 |
| Interlock symbols | 13 | I-10, I-11 and I-12, repeated at different places, matched by position |
| Equipment | 8 | two of them untagged (Collection Pit, Tanker Loading) |

Drawing issues found while building it, which a correct extraction should report as drawn:
- **L4 / L5:** two different lines share sequence number 005.
- **L15, L16, L18:** a pipe meets a valve or pipe of a different size with no reducer drawn
  (2" into a 3" valve, a 2" valve into a 4" line, a 2" valve on a 3" line).
- **L22:** the drain trench isn't in the project legend at all.

## 4. What happened on the first agent run

Run `B-20261123T033358Z` (Codex CLI `gpt-6-luna`, variant B, network on, 10 minute limit),
traces in `data/eval/HW037-350-E-PR-DG-010/runs/`:

- Finished in 139 s using 587k tokens (473k cached). It installed no extra packages.
- 397 entities, **all built from text-layer pattern matching** by one script
  (`scratch/build.py`). It rendered the page once and **never zoomed in or followed a pipe**.
- `connectsTo` empty on every entity; line "routes" are single points.
- Score: instruments 21/21, numbered lines 21/21, equipment 7/8, **interlock symbols 0/13**,
  connections not scored (it made none).

## 5. Problems we're facing

1. **The text layer makes tag recall look solved.** On a drawing with a text layer, tags come almost
   free, from the agent or from the pipeline's own text pass. The real work is symbols with no tag
   and connections, and that's where the first run did nothing.
2. **The agent optimises for whatever its check rewards.** `kit/check.py` only checked that text was
   anchored, so the agent anchored every text run, passed, and stopped with 80% of its time unused.
   With the stricter check (lines must have routes and connections), the first Deep Agents run
   started writing `patch.py` to give every line "a nondegenerate approximate route" instead of
   tracing it. A self-check the agent can see can be gamed either way, so it can only point the
   agent at gaps; the external scorer has to be what decides.
3. **The scorer doesn't measure connections yet.** Without that, a text-only answer scores near-perfect.
4. **Untagged items aren't fully in the answer key.** Valves and fittings are listed as inline items
   on their line, not as rows of their own, so a harness that finds them gets no credit.
5. **"No deterministic vector code" doesn't really go away.** Whatever scripts the agent writes to find
   pipes *are* geometry code, just rewritten on every run, untested and unreviewed. The question is who
   writes it, not whether it exists.
6. **Results aren't reproducible yet.** One run tells us nothing about how much the output changes
   between runs, and HAZOP studies need results that can be audited.
7. **Cost control.** The model is billed through a ChatGPT login and its token price wasn't known, so
   the $2 cap couldn't be enforced (only time and tokens were).
8. **Running it.**
   - Deep Agents' local shell has no isolation, so every command runs inside Codex's Windows
     sandbox: it can write only in the run folder, network is on or off per run, and no API keys
     are passed in. It can still *read* files elsewhere on the disk.
   - The OpenAI API account is out of credit for the pipeline's model (every baseline tile failed with
     `credit_balance_exhausted`) and rate-limited on `gpt-6-luna` (100k tokens per minute, then a
     131-hour wait). No valid baseline or full agent run is possible until billing is added.
   - LangSmith refuses new traces ("monthly unique traces usage limit exceeded"), and uploads that
     carry rendered images (about 3 MB) are dropped by the connection. Local traces are complete.
   - The model writes bash syntax (heredocs) for a PowerShell shell; the task now says PowerShell.

## 6. Open questions

- Harness: decided on **LangChain Deep Agents** (`deepagents`, on LangGraph) in place of Codex CLI,
  so the agent's plan, files, scripts and tool calls are traced to LangSmith natively. Which model runs it?
- Should the self-check require connections, or should the agent be scored only by the external scorer?
- Should valves and fittings get their own answer-key rows so untagged symbols can be scored?
- How many runs per arm to measure variance, and on which drawings (DG-010, DG-004, ST-303/305, HSD)?
