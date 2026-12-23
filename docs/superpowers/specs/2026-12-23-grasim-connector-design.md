# Grasim connector in the AI service

Status: **approved 2026-12-23.** Branch `grazim-service` (from `feat/harness`).
API read on 2026-12-23: `https://grasim.dev.sparrowehs.com/api/swagger/hazop/swagger.json` (v1.1.0).
Nothing here has been tried against the live API: the Swagger login does not work for the API itself.
Field mapping page: `.lavish/grasim-mapping/index.html`.

## Intent

Grasim is the client. Their backend is where the HAZOP must end up. Our UI keeps calling our AI service
(`agent/`), which does the AI work, keeps its own copy, and pushes the result to Grasim.

## Goals
- After a **Workflow** run, the nodes are in Grasim.
- After worksheet generation, the deviations, causes and recommendations are in Grasim.
- Later changes made in our UI (chat or Bot node edits, undo, worksheet row edits) reach Grasim.
- A rerun updates the nodes it created. It never adds them twice.
- A Grasim outage loses nothing and can be retried.

## Non-goals
- Harness runs (later).
- Reading changes made inside Grasim back into our app.
- Saving manual edits on the drawing (they are not saved today, `src/App.tsx:1700`).
- Creating a Hazop. Someone creates it in Grasim; this service fills its nodes and worksheet.
- Creating Grasim master data (parameters, guide words, sites, users).
- Frontend screens. They are listed in `docs/handoff-grasim-frontend.md`.

## Approaches
1. **Connector inside the AI service (chosen).** Same UI calls; a push follows each save.
2. Separate service in front of the AI service. Rejected: it would re-handle every call, sign-in and the live
   progress stream, and add a deployment.
3. Fill Grasim's Excel template and attach it. Rejected: nodes import only when the Hazop moves to
   In Progress, and it gives no way to update one node.

## Design

**Module** `agent/src/hazop_agent/grasim/`
- `client.py`: login, token refresh, the HTTP calls.
- `mapping.py`: pure functions from our node and worksheet tree to Grasim bodies.
- `sync.py`: one function, `sync(study_id)`, plus two tables.

**Tables**
- `grasim_studies(study_id, hazop_id, revision_id, last_error, synced_at)`
- `grasim_items(study_id, kind, our_id, grasim_id, payload_hash)`

**Sync by comparison.** `sync` builds what Grasim should hold from our current data and compares it with
`grasim_items`: missing → POST, hash changed → PATCH, gone → DELETE. Every trigger (run finished, Generate,
chat or Bot edit, undo, row edit) calls the same function, so there is no per-route translation.
- Order: create and update first, delete last. A merge moves deviations to the survivor node; they are
  created there before the old node (and its worksheet) is deleted.
- `grasim_items` is written after each successful call, so a retry continues where it stopped.
- One sync per study at a time.
- Rows we did not change are never patched, so edits made inside Grasim to them survive.

**Keys.** Node: `nodeUuid`. Worksheet rows: their row id.

**Linking a drawing.** Someone creates the Hazop in Grasim. In our app they pick it for the drawing (the service
lists Hazops with `GET /hazops` and reads the working revision from `GET /hazops/{id}/detail`). Nothing is pushed
until the drawing is linked; after that the push is automatic. Nodes and rows already in the Hazop that we did
not create are never changed or deleted, so ours are added alongside them.

**Failures.** The save in our database succeeds regardless. The error is stored on the study and shown with a
Retry button. A value Grasim would refuse (empty design intent, text over 2048 characters, unknown parameter,
recommendation Grasim rejects) is **held back and listed**, never cut or invented.

**Accounts.** Every call is meant to be made with the signed-in person's Grasim token (Grasim has roles). Sign-in
supplies it. A Grasim 403 is shown as a sync error. `GRASIM_BASE_URL` unset means the connector is off.

**Sign-in.** Not part of this work; someone else builds it (see the handoff). The connector gets a person's client
from one function, served for now by a test token in `GRASIM_TOKEN`.

**UI.** Built by the frontend, not in this work. The service only accepts the values and reports sync status.

**Tests.** `mapping.py` and `sync.py` against a fake client. No test calls the live API.

## Decisions (review of 2026-12-23)
| # | Question | Decided |
|---|---|---|
| Q1 | Whose Grasim account? | Each person's own (Grasim has roles). |
| Q2 | Several consequences under one cause? | One Grasim cause; consequences numbered one per line; the highest-risk rating. |
| Q3 | Parameter or guide word not in Grasim's lists? | Hold that deviation and list it. |
| Q4 | Recommendation target date, owner, residual risk? | The frontend will collect them (handoff). Until it does, see Placeholders. |
| Q5 | A "not credible" deviation? | Set Grasim's "no foreseeable hazard" flag, keep the reason as text. |
| Q6 | Send the P&ID PDF? | Yes, as `PidDrawing`; other study documents as `ReferenceDocument`. |

## Placeholders until the frontend collects real values
- Target date: 90 days after the push (the number is our choice).
- Residual severity and probability (confirmed): the cause's current ratings (confirmed), meaning no reduction
  claimed; left out while unrated.
- Responsible user: left out. To test whether Grasim accepts that.
- `remarks` says which values are placeholders. Grasim locks a recommendation once its CAPA is raised, so a
  placeholder still there at that point cannot be corrected.

## Unknowns to test with a real login
- Which recommendation fields are really required (the schema marks only description and target date).
- Whether writes are refused once a revision is published (expected; shown as a sync error).
- Which endpoint lists users for the recommendation owner.
- Grasim marks entries `Manual` or `Ai`, but no create call accepts it, so ours may appear as `Manual`.

## Left to the builder
Retry timing, the form's layout, and the internal shape of `mapping.py`.
