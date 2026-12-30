# HAZOP node agent (LangGraph, Python)

P&ID → HAZOP nodes as a LangGraph graph, one node per pipeline step. It
started as a port of `server/src/pipeline/`. Step 3 now applies the HAZOP
node-creation rules in `src/hazop_agent/pipeline/step3/node_rules.md`.

```
START → ingest → extract → classify → sheet_data → cluster → [consolidate] → END
                 (step 1)   (step 2)   (sheet)      (step 3)   (reduced option, only with max_nodes)
```

- **sheet** reads what the rules need beyond the entity inventory:
  - the cause-and-effect / interlock table, row by row and grouped by mode;
  - the new or modified scope, found in code from the drawing's red strokes,
    red text and revision clouds;
  - the C&E checks that can be done exactly (V3): tags missing from the
    drawing, a valve required both OPEN and CLOSED, a permissive and its trip
    checking different valves, new equipment with no interlock.
- **step 3** proposes the whole sheet's nodes in one call, with every Step 6
  field. Code then validates the answer against Step 7: coverage (V1),
  interlock map (V2), protection gaps (V4), boundary sanity (V5), revised
  scope kept separate (R6), and size (Step 5). If a check fails with an
  error, the model gets one repair pass with the findings (`--no-repair`
  turns this off). The report is in each page's `validation`.
- **consolidate** is the rules' "reduced option". It never merges revised
  scope into existing scope, even when that leaves the target unmet.

To change the rules, edit `node_rules.md`. It is the step 3 system prompt.
A job with cached raw responses picks up rule-check changes for free with
`--replay`; prompt changes need `--force-from step3`.

Every edge after a step checks `failure` first. A step whose output is
unusable (no entities, no processes) ends the run before the next step
spends money.

## Run

```bash
uv sync
cp .env.example .env            # then set OPENAI_API_KEY
# Commands on drawings name the organisation (its name or id; `list-tenants` shows them).
uv run hazop-agent run drawing.pdf --tenant "Sparrow (internal)"
uv run hazop-agent run <jobId> --tenant Acme --max-nodes 9       # add or retarget consolidation
uv run hazop-agent run <jobId> --tenant Acme --replay            # re-apply deterministic rules, no model calls
uv run hazop-agent run <jobId> --tenant Acme --force-from step2  # redo step 2 and everything after it
uv run hazop-agent list --tenant Acme
uv run hazop-agent graph                           # Mermaid diagram
uv run hazop-agent serve                           # HTTP endpoint for the viewer (AGENT_PORT, default 4002)
uv run pytest
```

From Python:

```python
from hazop_agent.graph.builder import graph

state = await graph.ainvoke({"pdf_path": "drawing.pdf", "max_nodes": 9})
async for mode, chunk in graph.astream({"job_id": "..."}, stream_mode=["custom", "updates"]):
    ...  # "custom" carries tile-by-tile progress events
```

## From the viewer

Run `uv run hazop-agent serve` next to `npm run dev`. Vite proxies `/agent`
to port 4002. Open a PDF, set **Max nodes** (leave it empty to skip
consolidation) and click **Run HAZOP pipeline**. The viewer uploads the PDF to
`POST /agent/run`, shows progress in the chat, and paints the nodes when the
run finishes. The endpoint streams newline-delimited JSON; see
`src/hazop_agent/server.py`. It uses the same job directory as the CLI, so
opening the same drawing again reuses its cached steps.

### The run queue

A fresh run waits its turn in a queue (`src/hazop_agent/run_queue.py`) instead of being
refused while another runs. The viewer shows "Queued" until it starts. Capacity, in `.env`:

- `PIPELINE_CONCURRENCY` (default 2): runs at once, for everyone. Set it from your model
  rate limits and the server's CPU.
- `PIPELINE_PER_ORG` (default 1): runs at once for one organisation, so no client takes
  every slot.

When there is room, the next run comes from the organisation that started one least
recently, so one client queueing ten drawings doesn't hold up another's single drawing.
Two runs of the same drawing never run at once, and uploading a drawing that is already
queued or running follows that run. A drawing already run replays its saved steps and
skips the queue.

A run belongs to the queue, not to the browser: it carries on if the tab closes, and the
viewer reconnects if the connection drops (`GET /agent/runs/{id}/events`). `GET
/agent/runs` lists the organisation's queued and running runs; an admin can take a queued
one out with `DELETE /agent/runs/{id}`, which gives its run-limit slot back. A run that was
running when the server stopped is queued again when it starts.

The queue's progress logs are kept in this process, so it supports one agent process for
now; running several behind nginx needs them shared first.

## Exposing the agent (API keys, other origins, API docs)

The agent's HTTP API can be called by the viewer from another site and by
other systems. Settings in `.env` (see `.env.example`):

- `AGENT_HOST` / `AGENT_PORT`: where `serve` listens (default `127.0.0.1:4002`).
- `AGENT_API_KEYS`: comma-separated keys. Once set, every `/agent` request
  needs one, as `X-API-Key: <key>`; `/agent/health` and the docs stay open.
  A key only identifies the app: every route except health, docs, sign-in,
  sign-up and invitation checks **also needs a signed-in user**
  (`Authorization: Bearer <session token>` from `POST /agent/auth/login`).
  There is no service account, so a key alone no longer works for server-to-server calls.
  These shared keys work for every organisation by default. An organisation can also be
  given keys of its own in the operator console (`api_keys.py`), sent the same way; such a
  key works only with that organisation's users, and an operator can switch the shared keys
  off for that organisation so only its own keys work.
- `AGENT_SESSION_SECRET`: signs the session tokens. Set it to a long random string,
  or everyone is signed out whenever the agent restarts.
- Organisations and their first admins are made by platform operators, in the operator
  console (`operators.py`, routes under `/agent/operator`, its own token with `aud=operator`)
  or from the CLI (`create-operator`, `create-tenant`, `add-admin`, `set-tenant-status`,
  `list-tenants`; see `cli.py`). Operator accounts are made from the CLI only. Everyone else joins an organisation by invitation. The session token
  carries the user's organisation (`tid`), and `auth.signed_in` sets it for the request
  (`tenancy.py`); code that needs it calls `tenancy.current_tenant_id()`, which raises
  when none is set.
- `AGENT_CORS_ORIGINS`: browser origins allowed to call it from another site.

Interactive API docs are at `/agent/docs` (OpenAPI: `/agent/openapi.json`).
The viewer finds the agent through `VITE_AGENT_URL` and sends
`VITE_AGENT_API_KEY` (the repo root's `.env.example`). Serve the agent over
HTTPS (a reverse proxy in front of it) whenever it is reachable from outside.

```bash
curl -H "Authorization: Bearer $KEY" https://agent.example.com/agent/chat/<jobId>
curl -H "X-API-Key: $KEY" -H "Content-Type: application/pdf" \
     --data-binary @drawing.pdf "https://agent.example.com/agent/run?fileName=drawing.pdf"
```

## OpenAI or Claude

`PIPELINE_PROVIDER=anthropic` in `.env` (or `--provider anthropic` on `run`)
sends every pipeline call to Claude instead of OpenAI; see `.env.example` for
its settings. Each provider's results live in their own place in the job
(OpenAI's at the top of the job directory, Claude's under `anthropic/`), so
switching never replays the other's cached answers. To check one against the
other on a drawing, run it on both and compare:

```bash
uv run hazop-agent run drawing.pdf --tenant Acme                       # OpenAI
uv run hazop-agent run <jobId> --tenant Acme --provider anthropic      # Claude, same drawing
uv run hazop-agent compare <jobId> --tenant Acme                       # side by side
```

`compare` lines the two node breakdowns up by tag and reports, per page, the
tags each read (and how many match the PDF's text layer), node counts, Step 7
validation findings, and each node pairing with the tags only one put in it.
It measures agreement, not correctness: there is no answer key.

The viewer uses whichever provider the server was started with
(`GET /agent/health` says which); restart it after changing it. Worksheets are
stored by node id (`p0-node-1`, ...), which both providers use, so draft
worksheets on one provider at a time.

## Client review

`/agent/client-review` (`src/hazop_agent/client_review/api.py`) checks a client's node-marked P&ID against their own
HAZOP workbook. Writes are admin-only, like the other runs.

    POST /agent/client-review?fileName=marked.pdf          the PDF as the body -> {"id": ...}
    PUT  /agent/client-review/{id}/worksheet?fileName=     the .xlsx as the body
    POST /agent/client-review/{id}/run?mode=compare        or mode=drawing: only lists what the drawing shows
    GET  /agent/client-review/{id}                         status and steps, then the findings or the extraction
    GET  /agent/client-review/{id}/files/report.html       also extraction.xlsx (mode=drawing) and marked.pdf

Two steps need the pipeline's model (`PIPELINE_PROVIDER`), and a third when the drawing is only a picture. Without a key the run still finishes with the code checks
and says that nothing was judged.

A picture drawing is read twice: by RapidOCR in an E2B cloud sandbox (`E2B_API_KEY`; no OCR model runs on the server) and by
the model. A tag either one saw counts as printed; only what both read can support an "incorrect" finding, the rest is
"can't verify". The sandbox gets the picture pages and nothing else, without internet or keys, and is killed after the run.
Without the key, or when the sandbox fails, `tesseract` is used if the server has it; else the run stops and says why.
A sandbox that stops part way keeps the pages it finished; the report names the others as not read.
Drawings with text never go to E2B. Build the sandbox image once per E2B team with
`python -m hazop_agent.client_review.ocr_template`.
`CLIENT_REVIEW_CONCURRENCY` (default 1) and `CLIENT_REVIEW_TIMEOUT` (seconds, default 600) limit the file reading.
Results are in `<organisation>/.client-reviews/<id>/`. The same steps run from the command line:
`python -m hazop_agent.client_review --help`. The judge also checks the code findings on the drawing: what is wrong, or
belongs to a node that is not on this drawing, is listed under "Set aside" (`setAside`) with the reason, not counted and
not deleted. What to build next: `docs/client-review-prompt.md`.

To measure a change, give each case a folder with `marked.pdf`, `worksheet.xlsx` and `key.json`, outside the repository,
and run `python -m hazop_agent.client_review.measure CASES --label L` (`--no-judge` for the code checks alone, `--times N`
to repeat). It runs the server's steps with the settings of `agent/.env` and prints each label's result beside the earlier
ones. A key is `{"expected": [{"what", "check": [...], "group", "nodes", "tags", "cells": ["Sheet!J11"], "words": [regex]}],
"also": [{same, "right": true|false}]}`; only `what` and `check` are required.

## 3D plant view

**3D view** in the viewer's toolbar sends the open PDF to Claude
(`src/hazop_agent/plant3d.py`, `POST /agent/plant3d`), which writes the plant
as one self-contained Three.js page: equipment, piping coloured by service,
tags, legend, click-to-inspect. It needs `ANTHROPIC_API_KEY` in `.env`
(`PLANT3D_MODEL` overrides the default `claude-opus-5-5`). The page is cached
as `plant3d.html` in the drawing's job directory, so reopening the drawing
shows it again for free; **Regenerate** redraws it. The viewer shows it in an
iframe sandboxed to scripts only.

## Nodes in 3D

**Nodes in 3D** in the toolbar shows the HAZOP nodes on a 3D model built from
the pipeline's own results (`src/hazop_agent/plant_scene.py`,
`/agent/plant-scene/{jobId}`), separate from the 3D view above. Every item is a
step 1 entity and every pipe a traced span, laid out where the drawing puts
them, so a node's `entityIds` and route spans are exactly its objects: the
viewer (`src/lib/plantScene3d.ts`) colours them like the 2D nodes, follows
merges, and flies to a node when it is picked. Claude only sizes the
equipment (shape, real size, elevation; one call per page, cached as
`plant-scene-forms` for that step 1 run); until it has, sizes come from the
type text. It needs the pipeline to have run on the drawing first.

`langgraph.json` is included, so `langgraph dev` opens the graph in LangGraph Studio.

## Bots

**Parked.** Bots and MCP servers are switched off during the multi-tenant rollout:
`server.py` doesn't mount their routes and the viewer hides them (`src/lib/features.ts`),
because their store and secret key are shared by every organisation. The code and its
tests (`tests/test_bots.py`, on an app of its own) stay for when Bots are made per
organisation. What follows describes them as they were.

The members of a HAZOP team, made and changed in the viewer (**Bots** in the
toolbar, or **Manage Bots** before a drawing is open). The standard team is
there from the start: HAZOP Lead, Process Engineer, Operations, PSM Expert,
EHS Expert and I&C Engineer. Code in `src/hazop_agent/bots/`.

A Bot is either **built-in** (instructions and a model, run here) or **your own
agent**, any framework, reached at an AG-UI endpoint. Either kind gets exactly
the tools it is granted:

- **drawing tools**, this app's own: nodes, inventory, C&E table, pipe links,
  study documents, worksheet. Those that change the study are marked;
- **MCP tools**, from remote MCP servers (streamable HTTP or SSE) registered
  once and granted tool by tool.

A remote agent is offered its tools in each AG-UI run and its calls come back
here to be run, so it never reaches the drawing or an MCP server itself, and a
call to a tool it was not granted is refused. Credentials (authorization
headers) are stored encrypted with `BOTS_SECRET_KEY`, or a key generated into
the jobs directory when that is unset, and never sent back to the viewer.
Built-in Bots run on the pipeline's provider and model (PIPELINE_PROVIDER); a
model named on a Bot picks its own (`claude-*` on Anthropic, others on OpenAI).
The routes sit behind the same API keys as the rest of /agent (access.py).

**Try it** in the Bot editor runs the Bot on the open drawing. Any AG-UI agent
works as "your own agent"; OpenBot's `examples/pydantic-ai-bot` is a 60-line one.

```
GET/POST           /agent/bots              PATCH/DELETE /agent/bots/{id}
POST               /agent/bots/{id}/try     {message, history?, studyId?} -> newline-delimited events
GET/POST           /agent/mcp-servers       PATCH/DELETE /agent/mcp-servers/{id}
GET                /agent/mcp-servers/{id}/tools   connection test: what the server offers
```

## Grasim

With `GRASIM_BASE_URL` set, a drawing linked to a Grasim Hazop (`/agent/grasim/...`) has its accepted
nodes, their worksheet rows and its files pushed there after every change. Unset, nothing changes. Harness results
are not sent.

A node is accepted or rejected with `PUT /agent/hazop/studies/{study}/nodes/{nodeUuid}/status`. One not accepted is not
sent; one already there stays without a decision; a rejected one is deleted there with everything under it, unless Grasim
tracks something on it (a CAPA, a reference).

People sign in with their Grasim access token as the `Authorization: Bearer` session token (with `AGENT_API_KEYS`,
`X-API-Key` is still needed). Say first which organisation here a Grasim organisation's people go to:
`uv run hazop-agent map-grasim-organisation --org-id 1 --tenant "Grasim"`. A Grasim admin is an `admin`, everyone else
a `viewer`, who may edit only the drawing linked to a Hazop they are an Owner of; every one of them can read all the
organisation's drawings. Each push is made with that person's own token, which is held in memory only.
Grasim is the only source of roles: our own login, signup and invitations are off (403) and our session tokens are
refused, while Sparrow's operator console keeps its own sign-in. The viewer in this repo has no Grasim sign-in: Grasim
people come in through Grasim's app.
Code: `src/hazop_agent/grasim/` and `auth.py` (what was never tried against the live API is in `assumptions.py`).
Routes for the frontend: `../docs/handoff-grasim-frontend.md`.

## Tracing

Tracing is on whenever `LANGSMITH_API_KEY` is set in `.env` (optionally
`LANGSMITH_PROJECT`); `LANGSMITH_TRACING=false` switches it off. Each graph run becomes one
trace, with a run per step node and the model calls nested under it: OpenAI's through
`wrap_openai`, Claude's (pipeline, 3D view) through `tracing.traced_claude` with their token use.
Traces include the rendered drawing images, so they can be large.

Every run is labelled with the organisation (`tracing.py`): metadata `tenant_id` and the tag
`tenant:<id>`. In LangSmith, filter on either to see one organisation's runs and their token
use and cost. Chat threads appear as `<organisation id>:<jobId>`. LangSmith is for watching,
not billing (runs go missing when it is off or unreachable), and everyone in the LangSmith
workspace sees every organisation's traces: keep that access to Sparrow's team.

## How each step node decides what to do

Every step keeps the JS pipeline's split: a paid **collect** half that
renders the PDF and calls the model, and a free, pure **assemble** half. The
raw model responses are cached as `<step>-raw.json`. Each node then:

1. **computes** (paid) if it is forced, or if an earlier step changed its
   output during this run, which makes this step's artifact stale;
2. **replays** the assemble half over the raw cache when `replay` is set or
   the artifact is missing. No model calls. Later steps recompute only if
   the replay actually changed the artifact;
3. **reuses** the artifact otherwise.

Consolidation always replays when it can, because its scores don't depend on
the target. Retargeting `max_nodes` is free once a page has been scored,
provided the scores were computed for the nodes step 3 has now.

State carries references and summaries, never the artifacts themselves.
`step1.json` is megabytes, and a checkpointer would copy it after every node.

## Relation to the JS pipeline (retired)

The agent started as a port of the JS pipeline (`server/src/pipeline`), which was
removed in phase 2 of the multi-tenant rollout: it wrote straight to the shared data
directory and knew nothing of organisations. It is in the git history. Jobs it wrote
keep the same content-hash job id and step 1 and step 2 artifacts, so the agent still
reuses them; a pairwise `step3.json` or consolidation it left is rebuilt.

The PDF layer uses PyMuPDF instead of pdfjs. On the real tank-farm sheet,
text runs match pdfjs to about 1e-8 of the page, and all 6,737 stroked
segments match too. Text ids are numbered differently (pdfjs counts blank
separator items). Ids only need to be consistent within one job, so this
doesn't matter.

## Layout

```
src/hazop_agent/
  graph/      state.py, nodes.py (one node per step), builder.py
  pipeline/   pdf.py (PyMuPDF), llm.py, jobs.py, geometry.py, dsu.py, tiling.py
              step1/ extract, step2/ classify
              sheet/ revisions (red markup), extract (C&E table + V3 checks)
              step3/ node_rules.md, build (rules builder), rules (facts + Step 7 checks),
                     consolidate (reduced option); cluster, candidates (legacy pairwise)
  cli.py, server.py
tests/        ports of the JS unit tests, PDF-layer, JS-parity, rule-check, graph and server tests
```

The step 1 and 2 prompts and schemas are verbatim copies of the JS ones.
The consolidation prompt adds the rules' merge criteria. The sheet and
step 3 builder prompts exist only here.
# Using a harness run for worksheets

Register a completed harness run as a pipeline study before generating a worksheet:

```powershell
uv run hazop-agent import-harness <run-directory> <drawing.pdf> --tenant <organisation> [--artifacts-dir <rebuilt-artifacts-directory>]
```

The drawing must match the run's `input/drawing.pdf` byte for byte. Use the same
PDF filename in the viewer: the study ID includes the filename and content hash.
The optional artifacts directory supplies `step1.json`, `step1-network.json`,
and `step3.json`; the sheet data comes from the run. Existing jobs are not
overwritten. Load that same `step3.json` in the viewer, review a node, open its
HAZOP worksheet, and choose **Generate worksheet**. The draft is saved with
warnings for review. This is a separate, on-demand step after the node graph.

