# Open questions and reviewer corrections after a harness run, with harness/workflow choice and E2E tests

Date: 2026-11-30. Status: approved by the user (2026-11-30). Mockup: `.lavish/review-mockup/review-screen.html`.

## Intent

The extraction harness (`agent/src/hazop_agent/harness/`) makes assumptions and acts on them
without telling anyone. On DG-004 run `B-20261130T055040Z` its doubts live only in free text:
`notes` fields, the nodes' `unverified` lists, `consistencyFindings`, and interlock notes such
as "I-01: action not defined on this sheet". Its `confidence` values are no help: 0 of 734
entities scored below 0.6.

We want the harness to turn its assumptions into **open questions** the reviewer answers after
the run. The reviewer can also add **their own comments** pinned to items on the drawing. Both
go to the model **in one batch**. The model returns **typed changes**. The reviewer accepts or
rejects each change after seeing it on the drawing: red for before, blue for after.

Why: better nodes, worksheets and pointers from the reviewer's knowledge, at a small, known cost
per pass, without a chat-style back-and-forth that eats context and money.

## Goals

- The harness writes structured open questions. Each one is tied to entity ids, so the app can
  box them on the drawing.
- The reviewer selects items and pipes on the drawing by their harness boxes and routes, and
  pins comments to them.
- Questions and comments are sent together as one batch. Each batch is one model call with
  bounded context and an estimated cost shown before sending.
- The model returns a list of typed changes. Code checks and applies them to a proposed copy,
  runs the harness checks, and shows each change as a card.
- Each card can be accepted or rejected. Clicking a card zooms the drawing to the change and
  shows before (red, dashed) and after (blue).
- Each tray item (question or comment) can be revised and resent up to **3 times** in a round.
  After that it is locked for the model, and the reviewer edits it by hand.
- Accepted changes carry through to nodes. Worksheet rows built from changed nodes are marked
  "needs review".

## Non-goals (v1)

- Several reviewers, roles or sign-off chains. Only the current user exists.
- Pausing the harness mid-run (`interrupt()`). Questions are answered after the run.
- Re-running the full harness because of answers.
- Regenerating worksheets automatically. That happens only when the reviewer asks.
- Jobs made by the plain pipeline's step 1 (no harness run). The harness is step 1 (decision
  D1). Pipeline-only jobs get code-derived questions in a later version.
- Free-form manual editing of every field. The hand-edit fallback covers the same typed changes
  as the model (see "Typed changes").
- The UI revamp. It comes after this first version works (user decision).

## Anti-goals (a failure even if it works)

- The model asks the reviewer follow-up questions one at a time (a chat loop).
- A change lands on the drawing or in the record without the reviewer accepting it.
- The original harness output is modified.
- The cost of a pass grows with history, or is unknown before sending.
- A change refers to an entity, node or interlock that doesn't exist.

## Constraints

- The original run's `output/*.json` and the job's imported artifacts are never written to.
- Boxes come from `harness/assemble.py`: `bbox` = symbol box (model estimate) ∪ tag box (exact,
  from the text layer). Lines also have `routes`. Gaps: an untagged item without a symbol box
  gets an empty box, and `consistencyFindings` refers to items by tag, not by id.
- The viewer can't zoom to or highlight a box today. It paints node shapes only
  (`src/lib/annotationFromNode.ts`).
- The viewer receives only the step 3 document (nodes with bbox and routes), not the entities.
- **User:** the viewer's identity is `REVIEWER` in `src/App.tsx:19` (`{id: 'local-reviewer',
  name: 'Reviewer'}`). Later it will come from whoever runs the review. The viewer sends it with
  every send, accept, reject, undo and hand edit, and the server stores it in the log. Nothing
  else about identity is built in v1.
- **One job per harness run (user decision):** importing a harness run makes a **new** job and
  never touches an existing job or anything else in `data/`. The job id comes from the PDF and
  the run (e.g. `<pdf job id>-h<run stamp>`). The import copies into the job everything the
  review needs, so the job doesn't depend on the run folder: `output/entities.json`,
  `interlocks.json`, `nodes.json`, `questions.json`, `input/text_items.json`, `page.json`,
  `revised.json`, and the PDF. Re-running the harness gives another new job. The viewer opens
  the job the reviewer picks. Stale detection then guards only against the job's own base being
  rebuilt (e.g. a code change in assemble), not against re-imports.
- Paid model runs on 5977 are not allowed. Eval uses DG-004 and DG-010. Any new harness run is
  paid: ask before running one.
- Crops are rendered with `hazop_agent.pipeline.pdf.render_region`.

## Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | The harness Deep Agent re-runs with a FIXUP.md task on a copy of its output | Can look anywhere on the drawing, reuses the kit. But each pass is a multi-minute agent loop, cost varies, and changes must be reverse-engineered from a file diff | Not chosen |
| **B** | **One structured model call returns typed changes. Code checks and applies them** | **Fast, about the same cost every time, and each typed change becomes one card. Sees only the context we give it, so a missing fact comes back as "unresolved"** | **Chosen by the user** |
| C | The chat agent (`chat.py`) with new tools | Conversational, and cost grows with history: the loop the user wants to avoid | Dropped |

## Design

### 1. Open questions from the harness

- `TASK.md` asks the agent to write `output/questions.json` alongside its other outputs:
  ```json
  {"questions": [{"id": "Q1", "kind": "identity | connection | interlock | data | boundary | node",
    "question": "plain words, one question", "whyItMatters": "...",
    "assumedMeanwhile": "what the output assumes until answered",
    "entityIds": ["tk01-fa4", "tk05-e44"], "nodeIds": ["N1", "N5"], "interlockRefs": []}]}
  ```
  The rule is "where you would assume, ask instead, and record the assumption you used". One
  question per gap: a value missing on every tank is one question with several nodes. `REGION.md`
  asks each region sub-agent to return its open questions in its region file, and the join step
  merges them.
- On import (`harness/import_job.py`), agent ids become pipeline entity ids (as `assemble.py`
  already maps them), and the questions are saved as a `questions` job artifact.
- **Code-derived questions**, for runs without `questions.json` and to catch what the agent
  missed, come from facts that already exist: interlock symbols with no defined action, duplicate
  tags on different entities, check-script warnings that name items, and nodes' `unverified`
  values. Code removes duplicates of the agent's own questions where they share entities and
  kind.
- Every question resolves to at least one box. A question whose items have no box is shown
  without a pin and labelled "no location".

**Why `add_interlock` exists (builder check):** on DG-004, `interlocks.json` has 0 rows and
`tablePresent: false`. "I-01 has no action" is only in its notes. An answer like "I-01 is a
high-level trip closing XV-x" has to create a row, or it can never be applied. The ref must match
an interlock symbol entity on the drawing.

### 2. Review state (per job)

New job artifact `review`:

- `items`: tray items. Each is a question (with the reviewer's answer) or a reviewer comment,
  with `entityIds`, `nodeIds`, the area selected on the drawing (page fractions), text,
  `tries` (0–3), and status: `draft | sent | resolved | unresolved | locked`.

**Item rules (my call, from the user's "3 tries in the same loop"):**
- A **try** is one send of that item in a batch. The counter is per item and never resets.
- After a pass, the item is `sent` with its cards waiting. Once every card is decided:
  - at least one change accepted → `resolved`. The reviewer can reopen it, and the next send
    uses a try.
  - all cards rejected, or only `unresolved` returned → `unresolved`. The reviewer can revise
    and resend while tries are left.
- After the 3rd try, an item that isn't `resolved` becomes `locked`. It can't be sent again, and
  the hand-edit forms are offered.
- A **batch** (stored in `rounds`) is one send. Items from different tries can share a batch.
- `rounds`: each batch sent, with its items, context size, model, token usage and cost, the raw
  response and the proposed changes.
- Accepted and rejected changes live in the change log (section 5).

### 3. The fix-up pass (approach B)

Input, built by code for the items in the batch only:

- the pinned entities, with tag, category, type, description, attributes, connections and routes;
- their neighbours one connection away;
- the nodes that contain them (name, members by id and tag, boundaries, design intent,
  interlocks);
- the interlock rows they reference;
- one crop per item cluster (`render_region` around the union of boxes, with padding), image
  long side ≤ 1600 px;
- the legend and node rules only as far as the change types need them (builder decides how much).

No chat history and no whole sheet. Before sending, code estimates tokens and shows the cost.

Call: `pipeline/llm.structured_call` with a JSON schema whose output is a list of typed changes,
each with `itemId` (the tray item it answers), `reason` and `evidence` (what on the drawing or in
the answer supports it).

**Model and cost (my call):** the pass uses the harness model, `gpt-6.2-sol`, whose prices are in
`harness/__main__.py` `PRICES`. It's configurable via a new `REVIEW_MODEL` setting in
`agent/.env.example`. `structured_call` is extended to return token usage (callers that don't
need it are unchanged), so each batch records its real cost next to the estimate.

### 4. Typed changes

| Type | Fields | Applies to |
|---|---|---|
| `set_connection` | entity, `add` / `remove` connections | entity `connectsTo` |
| `set_tag` | entity, new tag (or "as printed" + flag) | entity `tag` |
| `set_field` | entity, field (`type`, `description`, `category`, attribute key), value | entity |
| `add_flag` | entity or node, flag text (e.g. duplicate tag) | entity flags or node consistency finding |
| `move_to_node` | entity ids, target node | node `entityIds` |
| `set_node_value` | node, field (design condition, intent, boundary, relief set pressure, ...), value, source | node |
| `set_interlock` | interlock ref, field (kind, text, cause, final element), value | interlock rows |
| `add_interlock` | ref (must match a drawn interlock symbol), kind, text, causeTags, finalElementTags | new interlock row with `source: reviewer`; `tablePresent` stays as read |
| `set_node_interlocks` | node, interlock refs to add / remove | node `interlockRefs` |
| `unresolved` | item, reason, what is needed | nothing; drives the next try |

Code checks every change before it becomes a card. Every id must exist, and every value must fit
its field. A failed change becomes `unresolved` with the check's message. It is never dropped
silently.

The hand-edit fallback for locked items uses the same change types through simple forms, so a
manual change is a card like any other.

### 5. Apply, check, show

- Proposed changes are applied to a **copy** of the harness-shaped output (entities, interlocks,
  nodes). The existing harness assemble and check code (`harness/assemble.py`,
  `harness/check_nodes.py`, `kit/check.py` logic) rebuilds step 1, network, sheet and step 3
  from that copy and runs the checks. Each card shows any **new** error or warning its change
  causes.
- **Change log** (job artifact, extending the idea of `pipeline/edits.py`): every accepted change
  records id, user, time, batch and item, before, after, reason, and a fingerprint of the items
  it touched. The effective result = original + accepted changes in order. `merge` and `rename`
  node edits stay in `node-edits` on top of that, with their fingerprints, as today.
- **Node ids and merges (my call):** typed changes always target the **base** nodes (the
  imported step 3, ids `p0-node-N`). Questions' agent localIds (N1) are mapped to those ids on
  import. The model sees base nodes, and each one is labelled with the merged node it now
  belongs to. A change that would **empty a node** is refused by the check (node ids are
  positional and worksheets are keyed by them). Before accepting a change that would make an
  existing merge or rename stale, the card warns: "this will set aside your merge of N2 + N3".
  The reviewer decides.
- **Undo** any accepted change. Later accepted changes that touch the same items are undone with
  it, and the reviewer is told which ones.
- **Stale changes**: if the job's base artifacts are rebuilt and an accepted change's
  fingerprint no longer matches, the change is set aside and reported. It is never reapplied
  blindly. A new harness run is a new job, so it never inherits another job's changes.
- **Effective view everywhere**: the viewer, chat and step 4 worksheet generation read the
  effective step 1, network and step 3, not the raw ones. Today step 4 reads the raw ones
  (`pipeline/step4/generate.py`).
- **Worksheets**: rows of nodes whose content changed are marked "needs review". Regeneration is
  the existing per-node action.

### 6. Safeguards

1. The original run and imported artifacts are read-only. Changes live only in the log.
2. Nothing applies without the reviewer's accept, card by card.
3. Every change is checked against real ids and types before it becomes a card.
4. Harness checks run on the proposed result. New errors are shown on the card.
5. The drawing wins on geometry: if an answer contradicts the drawing, the model must say so in
   `evidence`, and the card shows "drawing shows otherwise". The reviewer may still accept, and
   the change is recorded as the reviewer's call.
6. Fixed context per pass and the cost shown before sending. 3 tries per item, then hand edit.
7. Undo, stale detection, and a full log with user and time.

### 7. Viewer (review inside the chat panel)

- **Entities endpoint**: `GET /agent/jobs/{jobId}/entities` returns the effective entities,
  slimmed to id, tag, category, type, bbox and routes, for selection and highlighting.
- **Select mode** on the drawing: click an item (hit-test its bbox), click a pipe (hit-test its
  routes), or drag a box (everything inside). The selection shows as cyan boxes and routes.
  "Comment on selection" adds a comment item to the accordion.
- **Open-questions accordion above the chat input** (user decision). One row per question or
  comment. Expanding a row shows the question, why it matters and what was assumed, highlights
  and zooms to its items, and has an inline answer box. A row gets a **green tick** once it has
  an answer, and shows tries left. The accordion header shows "n of m answered", and has a
  "Send answers" button with the estimated cost.
- **Chat messages for the flow**: sending posts a confirmation message in the chat ("Sent 4
  answers, est. $0.12"). When the pass completes, a completion message follows with the
  **change cards inline in the chat**: type, item, affected nodes, before -> after, new check
  findings, and Accept / Reject. Clicking a card zooms the drawing to the union of its boxes and
  draws before in red (dashed) and after in blue. Data-only changes show old -> new values.
  When all cards are decided, a closing message summarises what was accepted, rejected and still
  open.
- **No open questions**: the accordion shows "No open questions" and the chat says the review is
  complete. No model call is made.
- **Zoom-to-box** is new in the viewer, built on the inklayer/Konva stage the viewer already
  uses.
- The accordion and cards use the existing `ChatPanel` and its message list. The viewer renders
  them from `/review`; the chat agent doesn't generate them, so they cost no model calls.

### 8. Harness or workflow from the app (user decision)

- A **selector next to "Run"**: `Harness` or `Workflow`.
  - **Workflow** = today's `/agent/run` (LangGraph pipeline). Unchanged.
  - **Harness** = new `POST /agent/harness/run`. The server saves the uploaded PDF under a new
    folder in the jobs directory, then starts `python -m hazop_agent.harness <pdf> --variant B
    --model gpt-6.2-sol --max-usd <cap>` as a **separate process**, not inside the server. A
    crash or a 10-minute run can't take the server down, and the Codex sandbox stays as is.
    Model, variant, minutes and cost cap come from new settings in `agent/.env.example`.
  - Progress streams to the viewer from the run's `trace/events.jsonl` and `run.json` (stage,
    elapsed time, cost so far). When the run ends, the server imports it as a **new job** (one
    job per run) and the viewer opens it, with its open questions in the accordion.
  - If the harness fails or hits its cap, the viewer says so and offers to run Workflow instead.
    This is the user's choice, not automatic, and replaces the automatic fallback planned in
    checklist H9.
- The harness run continues if the browser disconnects. Reopening the drawing shows the run's
  status and attaches to its progress again.
- One run at a time per server, the same as the existing run lock.

### 9. Reliability (the stream can break)

- Every send has a **batch id** created by the viewer. The server records the batch before
  calling the model, finishes the pass even if the HTTP stream drops, and saves the proposed
  changes under that id.
- The viewer always rebuilds its state from `GET /agent/jobs/{id}/review` (items, ticks, tries,
  pending cards). After a reload or reconnect it shows the same cards.
- Resending a batch id that already exists returns the saved result. It never calls the model
  again, and the tries aren't counted twice.
- Accept, reject and undo are idempotent by change id.
- A pass that fails (model error, timeout) marks the batch `failed`, gives back the tries it
  used, and posts the error in the chat.

## API (sketch, builder refines)

- `GET  /agent/jobs/{id}/entities`
- `GET  /agent/jobs/{id}/review`: questions, items, ticks and tries, batches, pending cards, change log
- `PUT  /agent/jobs/{id}/review/items/{itemId}`: answer, comment, selection (draft only)
- `POST /agent/jobs/{id}/review/items`: new comment with selection
- `POST /agent/jobs/{id}/review/estimate`: token and cost estimate for the current drafts
- `POST /agent/jobs/{id}/review/send` `{batchId}`: one pass, idempotent by batchId, streams progress
- `POST /agent/jobs/{id}/review/changes/{changeId}/accept | reject | undo` (idempotent)
- `POST /agent/harness/run`: start a harness run on the uploaded PDF, streams progress
- `GET  /agent/harness/runs/{runId}`: status, progress, resulting job id

All of these carry the viewer's `REVIEWER` identity. One review pass at a time per job, and one
harness or workflow run at a time per server.

## Testing

**Unit tests** (pytest, saved data only, no paid calls): question import and id mapping;
code-derived questions on the DG-004 run (I-01 to I-04 with no action, FA-004 and FA-005
duplicates); change checking (bad ids -> `unresolved`); apply, rebuild and check on a copy; undo
with dependents; stale detection; the try counter and lock; batch idempotency.

**End-to-end tests** (Playwright driving the real viewer and agent server, user decision). They
run on the saved DG-004 harness run, imported as its own job, and never start a harness run. The
model call is served from **recorded replies**: a test-only setting makes the fix-up pass read a
saved reply for the batch instead of calling the model. Each scenario scripts the answers and
states its expected result. Scenarios 1 and 3 are also scored against the `data/eval/` answer
keys (`score_step1.py`, `score_nodes.py`), so a change that makes the result worse fails.

| # | Scenario (user's list) | Expected |
|---|---|---|
| 1 | Answer an open question, add a pinned comment, send (happy path) | Cost estimate shown; confirmation then completion in chat; cards returned; items `sent`, try 1 |
| 2 | No open questions | Accordion says "No open questions", chat says complete, no model call, no cost |
| 3 | All questions answered, cards in chat, click a card | Every row ticked; cards inline in chat; clicking zooms with red before / blue after; accept and reject update drawing, nodes and log; closing summary in chat |
| 4 | Stream breaks mid-pass | Server finishes and saves; reload shows the same cards; resending the batch id doesn't call the model or count tries again |
| 5 | A 4th answer on one item | 4th send refused; item `locked`; hand-edit form offered |

Also covered: picking Harness or Workflow in the selector starts the right endpoint. In tests
the harness process is replaced by a stub that replays the saved run's trace.

**Run order (user decision):** the recorded-reply suite runs **twice** and must pass with
identical results both times. Then **one live run** of scenarios 1 and 3 on DG-004 with the real
model, after asking the user (paid). Nothing runs on 5977.

## Left to the builder

- How much of the legend and node rules goes into the fix-up prompt.
- Crop padding and how items are clustered into crops.
- The exact token-estimate method.
- Viewer component structure, and how select mode coexists with the inklayer annotator.
- Storage format details of the `review` and change-log artifacts.
