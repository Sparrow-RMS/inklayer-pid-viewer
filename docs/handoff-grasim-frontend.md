# Handoff to frontend: Grasim

For the developer of the Grasim frontend (`Sparrow-RMS/esg`, branch `deepika-grasim`). Its viewer is in
`src/components/HAZOP/hazop-viewer/` (file names below are relative to that folder unless they start with `src/` or are
at the repo root). The service is `agent/` in this repo, branch `grazim-service`.
Design of the connector: `docs/superpowers/specs/2026-12-23-grasim-connector-design.md`.

How it fits together: the viewer calls only the AI service (`/agent/...`), with the person's Grasim access token; the
service asks Grasim who that is, and writes the results to Grasim as that person.

Every `/agent` route the viewer's `lib/*.ts` clients call exists in the service with the same method and parameters
(checked by reading both, not by running them together). Sign-in, the Owner check and reopening a drawing have only
run against a stand-in for Grasim.

## Only accepted nodes are sent (new, needs frontend work)
**Until the frontend calls the PUT below, no new node or worksheet row reaches Grasim.** The P&ID file is still attached
when a run ends, and nodes sent before this change stay there and keep updating.

| Method, path | Body | Response |
|---|---|---|
| PUT `/agent/hazop/studies/{studyId}/nodes/{nodeUuid}/status` | `{"status": "accepted"}`, `"rejected"` or `"pending"` | 200, the drawing's decisions |
| GET `/agent/hazop/studies/{studyId}/node-statuses` | - | 200, `{"<nodeUuid>": "accepted" or "rejected"}` |

- `nodeUuid` is the field of that name on each node, not its `id`. A node missing from the answer is pending.
- Who may PUT: admin, member, the Hazop's Owner (as for worksheet edits). Anyone signed in may GET.
- PUT answers 409 when the drawing has no such node any more (reload the nodes), 422 for another status.
- **Call GET every time a drawing opens, and again after a run or a replay of it.** A re-run can give a changed node a new
  `nodeUuid`, which starts as pending.
- **After a PUT, poll the status** (section 5) as after any save: the push follows it.
- **Accepted:** the node and its worksheet are sent. **Pending:** a node never sent is not sent and not listed in `held`;
  one already in Grasim stays and is still updated, so going back to `pending` removes nothing.
- **A merged node needs its own acceptance.** It keeps the first member's `nodeUuid`, so it counts as accepted only when
  that one is (or is already in Grasim); accepting another member does not carry over. Until the merged node is in
  Grasim, the members already there stay and are listed in `held`, as are their rows.
- A node that a merge removed from Grasim is recorded as accepted, so that undoing the merge sends it again:
  `node-statuses` can show `accepted` for a node the person never pressed Accept on.
- **Rejected: a node in Grasim is deleted there, with everything under it, including rows typed in Grasim.** Warn first.
  No route says which nodes were sent, so warn whenever the drawing is linked (status `linked`). The worksheet here
  stays, and accepting the node again creates it anew in Grasim (without what was typed there).
- A rejected node is not deleted when Grasim holds a CAPA, an applied action, an updated risk or a reference under it,
  when we only matched it by its contents (see "What is held back"), while rows that moved to another node (a merge
  undone) could not be sent there yet, or when Grasim refuses: it is listed in `held`.
- A rejected node cannot be merged (the chat answers `Not merged: …`).

## What the frontend does
1. **Send the token.** On every `/agent` call send the person's current Grasim `access_token` as
   `Authorization: Bearer <token>`: your `getAuthToken()` (`src/client/core/authToken.ts`) in place of
   `inklayer.session` in `lib/agentClient.ts`. No development sign-in (`design/dev/DevAgentSignIn.tsx`) is needed.
   This needs Grasim's token login, `VITE_USE_COOKIE_AUTH=false`: with cookie login there is no token to send.
2. **On 401** refresh the Grasim token and retry once. 403 (no right to do this, an inactive account, an organisation
   not set up on the service) and 502 (Grasim not reachable) are not sign-in problems: show `detail`.
3. **Pass `hazopId`** to `POST /agent/run` (section 3 below).
4. **On opening a Hazop** call `GET /agent/grasim/hazops/{hazopId}/drawing` -> `{"jobId": "…", "canEdit": true}`, or
   `{"jobId": null, "canEdit": false}` when no drawing is linked. With a `jobId`, load
   `GET /agent/jobs/{jobId}/source.pdf` and `GET /agent/jobs/{jobId}/nodes` (404 from `nodes`: the run has not
   finished). Grasim's own 403 and 404 for the Hazop are passed through.
5. **Controls:** show the worksheet's editing controls (rows, comments, proposals, review answers, Accept/Reject,
   Retry) when
   `canEdit` is true, and Run and Generate only to the role `admin` (`GET /agent/auth/me`). A Hazop's Owner has the
   role `viewer` and `canEdit: true`, so do not decide the editing controls by role.
6. **Keep polling during a run** with the current token (the status in section 5). The service pushes with the newest
   token it has seen from the person, and holds it in memory only: if it has expired by the end of a run, or the
   service restarted, the push fails and goes on at that person's next request with a new token.
7. **API key:** if the service has `AGENT_API_KEYS`, your proxy still adds `X-API-Key`; the token does not replace it.

**Every Grasim user of the organisation can read all of its drawings** in the service; only editing is limited.

**Operator step, once per Grasim organisation** (until then its people get 403, which names the id):
```bash
uv run hazop-agent map-grasim-organisation --org-id 1 --tenant "Grasim"   # --org-id: account.organization.id in Grasim's /profile
```

## What to do to connect

### 1. Get the service running locally
You need Python 3.12 and `uv`, and the `grazim-service` branch (**not pushed yet: ask for it**).

```bash
cd agent
uv sync
cp .env.example .env
```
Set these in `agent/.env` (names only here; get the values from the team, never commit them):

| Variable | Needed for |
|---|---|
| `OPENAI_API_KEY` | runs, Generate worksheet, chat |
| `AGENT_SESSION_SECRET` | keeps local accounts signed in across restarts (any long random string) |
| `AGENT_API_KEYS` | optional locally; if set, step 2 needs one of them |
| `PIPELINE_JOBS_DIR` | where everything is stored (default `data/jobs` in the repo) |
| `ANTHROPIC_API_KEY` | only the 3D view |
| `E2B_API_KEY` | only Harness runs |
| `GRASIM_BASE_URL` | turns Grasim sign-in and the push on. **Use the same Grasim your frontend talks to**, or your token is refused and `hazopId` means another Hazop |
| `GRASIM_REFRESH_TOKEN` (or `GRASIM_TOKEN`) | local accounts only (testing): the Grasim account they write as. **Empty in production** |

Leave `AGENT_PORT` unset: your `vite.config.ts` proxies `/agent` to port 4002.

Make the organisation your Grasim users go to, and map it (the password needs 10 characters; you are asked for it):
```bash
uv run hazop-agent create-operator --email operator@example.test
uv run hazop-agent create-tenant --name "Grasim" --admin-email admin@example.test --operator operator@example.test
uv run hazop-agent map-grasim-organisation --org-id 1 --tenant "Grasim"
uv run hazop-agent serve
```

### 2. Environment of the frontend
None of these are in your `.env.example` yet.

| Variable | Value |
|---|---|
| `VITE_HAZOP_AGENT_ENABLED` | `true`; otherwise the viewer makes no `/agent` call (`lib/features.ts`) |
| `VITE_AGENT_URL` | empty: same origin, through your vite proxy in development |
| `HAZOP_AGENT_API_KEY` | only if the service has `AGENT_API_KEYS`; your vite proxy adds it as `X-API-Key`, it stays out of the bundle |

Sign in to Grasim as usual, then open the pidViewer page and a drawing.

In a deployment, either:
- **same origin (recommended):** a reverse proxy sends `/agent/` to the service, adds `X-API-Key` if keys are set, does
  not buffer (runs and chat are streamed; the service sends `X-Accel-Buffering: no` and a keep-alive every 15 s) and
  accepts PDF-sized uploads (nginx stops at 1 MB unless `client_max_body_size` is raised); or
- **another origin:** set `VITE_AGENT_URL` to the service and `AGENT_CORS_ORIGINS` on the service to your app's origin.
  CORS is off until that is set. This works only without `AGENT_API_KEYS`, because the viewer sends no key.

Neither has been tried behind a real proxy.

### 3. Send `hazopId` with the run
`HazopViewer.tsx` and `HazopViewerApp.tsx` already receive `hazopId` from the route. It stops at `<App>`.

- `HazopViewerApp.tsx`: `<App embedded sample={sample} hazopId={sample ? undefined : hazopId} />` (so the development
  sample is never sent to a Hazop).
- `App.tsx`: accept `hazopId`, pass it to `runPipeline` in `handleRunPipeline`, and add it to that callback's
  dependencies.
- `lib/runPipeline.ts`: take `hazopId?: number` and `if (hazopId) params.set('hazopId', String(hazopId))`.

The service then links the drawing before the run and attaches the P&ID when it ends, even if the tab is closed; the
nodes follow as they are accepted. A
refused Hazop refuses the whole run before any model work; `agentError` already shows the reason. A drawing that is not
linked can still be run without sending: leave `hazopId` out. A drawing that is already linked is pushed to its Hazop
whether or not the run carries `hazopId`.

Ask the user to confirm before a run that carries `hazopId` ("this drawing will be sent to <Hazop name>"): the viewer
accepts any PDF, and a wrong one cannot be taken back (see "Wrong drawing on a Hazop").

### 4. Drawings that already have results (opened from Recent or matched, no run)
Call `PUT /agent/grasim/studies/{studyId}/link` with `{"hazopId": …}`.

**Which `studyId`:** the `studyId` state in `App.tsx`, the job the viewer is showing. After a Workflow run it equals
`studyIdFor(fileName, pdf)` (`lib/hazopApi.ts`, the same rule as the service's job id) and the run's `jobId`. For a
drawing opened from Recent, or matched to a saved job under another file name, it can differ from `studyIdFor`, so do
not recompute it.

Do not link just because a drawing was opened: Recent lists every drawing of the organisation, so that could send
another plant's drawing to this Hazop. Read the status, and if it is `unlinked` offer a "Send to this HAZOP" button.
A Harness job (id ending `-h…`) cannot be linked (422).

### 5. Show status, held rows and Retry (recommended)
Without this nobody sees that something was not sent. A small client next to the others
(`agentFetch(agentUrl('/agent/grasim/studies/…'))`):
- read the status when a drawing opens and after a run or a save; poll while it is `waiting` during a run or `syncing`;
- show `error` and every `held` row; offer Retry when `state` is `failed` or `held` has a file;
- a 404 `Grasim is not set up on this server` means hide all of it.

### 6. Recommendation fields
Grasim needs more than your model has: `Recommendation` in `lib/hazopApi.ts` has `text`, `owner` and `status` only. Add
`targetDate`, `responsibleUserId`, `residualSeverity` and `residualProbability` there, with inputs where
recommendations are edited (`components/HazopWorksheet.tsx`, `components/RecommendationsModal.tsx`). `updateItem` can
send them as they are. Until then placeholders are sent (see "Recommendation fields").

## Result of the first live run (dev Grasim, 2026-12-23)
One Workflow run with `hazopId` against an empty draft Hazop. Read back from Grasim:
- **Worked:** 2 nodes, the P&ID attachment, and the worksheet of one node (7 of 15 deviations, with 13 causes).
- **Held, expected:** 8 deviations whose parameter or guide word Grasim does not have (Composition, Level,
  Temperature, Flow "No").
- **Held, not yet solved: every recommendation (6 of 6).** Grasim answers 422 unless `responsibleUserId` is a real
  user and `residualSeverity` and `residualProbability` are 1 to 5. A recommendation is therefore sent only once
  your screen supplies those three. They are required, whatever the Swagger suggests.

## Blocks production
1. **Sign-in not yet tried against the real Grasim API** (only against a stand-in).
2. **The server's own tokens.** `GRASIM_REFRESH_TOKEN` and `GRASIM_TOKEN` must be empty: a local account, of any
   organisation, would reach the client's Hazops with them.
3. **Storage must persist.** `PIPELINE_JOBS_DIR` holds the drawings, worksheets, accounts and the record of what was
   sent to which Grasim row. If it is lost, the next push creates everything again beside the old rows. Run one service
   process: the run queue and the push are not shared between processes.
4. **The branch must be pushed and deployed**, and tried against the real Grasim API.

## Behaviour to know

### The main HAZOP screens and the viewer do not stay in step
Your HAZOP screens edit Grasim directly. **Those edits never come back into the viewer's copy:** its nodes, worksheet
and Excel export keep the old values. The service writes to Grasim only after a change made through the service, and
compares with **what it last sent**, not with what Grasim holds now:
- A value edited in Grasim stays, until the same value is changed in the viewer. Then the viewer's value replaces it.
- A cause's consequences and safeguards are one text field each in Grasim. Changing any one of them in the viewer
  rewrites the whole field.
- Not written over when changed in Grasim: placeholder dates and ratings, a recommendation's remarks, and a deviation
  text reworded there while ours is blank or cleared.
- A row added in Grasim is never changed, and does not appear in the viewer. It is deleted only when the node above it is
  rejected in the viewer.
- A row deleted in Grasim is not created again. If it is then changed in the viewer, it is listed in `held`.
- A row deleted in the viewer is deleted in Grasim only if nothing was done to it there (see "What is held back").
  Rejecting a node is stronger: see "Only accepted nodes are sent".

### Revisions
The service writes to the Hazop's **working revision**, whatever `revisionId` the page shows. Once something was sent,
the drawing stays on that revision: after it is published or a new revision is started, nothing more is sent
("The Hazop moved to another revision"), linking again does not move it, and no other drawing can take that Hazop.
Today only a database edit frees it.

### Harness
The viewer offers Harness runs. Their results cannot be sent to Grasim, and neither can changes made in the review of
open questions, or edits drawn on the drawing.

### Roles
The service takes a Grasim person's role from Grasim, whatever `lib/grasimUser.ts` says: `isAdmin` makes an `admin`,
everyone else a `viewer`. A viewer who is an Owner of a Hazop (asked of Grasim, kept for a minute) may edit the drawing
linked to that Hazop, and no other.

| Who | May |
|---|---|
| admin | everything: run, Generate, chat, documents, send review answers, worksheet edits, node decisions, link |
| member (local accounts only) | worksheet edits, node decisions, comments, review answers, link and Retry |
| viewer who is the Hazop's Owner, on its drawing | worksheet edits, node decisions, comments, review answers, Retry |
| viewer | read |

Accounts of Grasim people are managed in Grasim: the service's invitation and user-change routes answer them 403,
and no admin of the service can change or remove them.

## Reference

### Connecting to the service
Grasim routes are served by the AI service under `/agent/grasim`, on the same base URL as every other call
(`VITE_AGENT_URL`; empty means same site). `{studyId}` is the drawing's job id, as in `/agent/hazop/studies/{studyId}`.

**Authentication:** the person's Grasim access token as `Authorization: Bearer <token>`, and no cookies. The service
checks it with Grasim's `GET /profile` (asked again after a minute). A local account's session token (from
`POST /agent/auth/login`) still works. `POST /agent/auth/logout` makes the service drop a Grasim token it holds.

| Method, path | Body | Response | Who | State |
|---|---|---|---|---|
| POST `/agent/run?fileName=…&maxNodes=…&hazopId=…` | the PDF | the run's event stream; links the drawing first | admin | built |
| GET `/agent/grasim/hazops?page=1&pageSize=50` (max 200) | - | `{count, items: [{id, name, pidNumber, site, department, state, revision}]}` | any signed-in user | built |
| GET `/agent/grasim/hazops/{hazopId}/drawing` | - | `{jobId, canEdit}` | any signed-in user Grasim shows the Hazop to | built |
| GET `/agent/grasim/studies/{studyId}` | - | status | any signed-in user | built |
| PUT `/agent/hazop/studies/{studyId}/nodes/{nodeUuid}/status` | `{status}` | the decisions | admin, member, the Hazop's Owner | built |
| GET `/agent/hazop/studies/{studyId}/node-statuses` | - | the decisions | any signed-in user | built |
| PUT `/agent/grasim/studies/{studyId}/link` | `{hazopId}` | 200 status; the push starts | admin, member | built |
| POST `/agent/grasim/studies/{studyId}/sync` (Retry) | - | 202 status | admin, member, the Hazop's Owner | built |

Built and tested against a stand-in for Grasim only.

### List the Hazops
Not needed by the viewer: it has the `hazopId` from its route.

`GET /agent/grasim/hazops?page=1&pageSize=50` -> 200
```json
{"count": 1, "items": [{"id": 7, "name": "HAZOP-7", "pidNumber": "PID-1", "site": "Nagda", "department": null,
  "state": "InProgress", "revision": "Rev-01"}]}
```
`count` is the total across pages. `pidNumber`, `site`, `department`, `state` and `revision` can be null.

### Status
`GET /agent/grasim/studies/{studyId}` -> 200. Before the drawing is linked:
```json
{"linked": false, "state": "unlinked", "hazop": null, "error": null, "signInNeeded": false, "held": [], "syncedAt": null}
```
After a push that left one row out:
```json
{"linked": true, "state": "synced", "hazop": {"id": 7, "name": "HAZOP-7", "revisionId": 70}, "error": null,
 "signInNeeded": false, "syncedAt": "2026-12-23T09:04:47.328Z",
 "held": [{"kind": "deviation", "id": "e9b384ab…", "label": "no flow p0-node-1", "reason": "Grasim has no parameter \"Colour\""}]}
```
- `state`: `unlinked`, `waiting`, `syncing`, `synced`, `failed`. `synced` can still have held rows, so show them.
  `waiting`: linked, but there are no results to send yet (the run that linked the drawing is queued, running or failed).
- `held` lists what was not sent or not deleted, and what to check, with the reason. `kind`: node, deviation, cause, recommendation or file. `id` is ours:
  the node's `nodeUuid`, the row id, the document id (`pid` for the drawing itself).
- `error` is why the last push stopped; show it as it is. `Not sent yet.` means the service restarted before the push
  finished: Retry.
- While `syncing`, `error` is null and `held` and `syncedAt` are those of the last successful push.

### What is held back
When in doubt the service changes nothing in Grasim and lists the row in `held`:
- A value Grasim would refuse or has refused (empty, too long, unknown parameter or guide word).
- A row whose create got no answer and was later found in Grasim by its contents: it is updated, but never deleted
  there. If the person deletes it in our app, or rejects such a node, they are told to remove it in Grasim.
- Deleting a row someone changed in Grasim, or that has a CAPA, an applied action, an updated risk or a reference
  there, or that has rows added by someone under it. A rejected node is held only for the CAPA and the like: changes
  and added rows are deleted with it.
- An accepted node that left the breakdown other than by a merge (a re-run gave it a new identity) is never deleted:
  someone has to remove it in Grasim. It stays beside the new one.
- A node without a decision that left the breakdown, while some node is neither accepted nor already in Grasim. It goes
  once the new nodes are decided.
- A node merged into another, while Grasim does not have that one as it should (not accepted, or refused).
- A merge or undo moves rows by creating them again under the other node. Values set in Grasim go along. A row with a
  CAPA, an applied action, an updated risk or a reference is not moved, so it stays where it was.
- When a row could not be updated, nothing under it is deleted; only the first row left undeleted is listed under it.
- Nodes not accepted and never sent, and their rows, are not sent and **not listed**.
- Rows under a row Grasim does not have yet (a held node or deviation) are not sent and **not listed**. They follow
  once the listed row is fixed.
- Switching between the full and the reduced breakdown deletes no node in Grasim. The nodes of the view now shown are
  sent, once accepted, beside those of the other one, which stay and are listed. Someone has to remove the extra ones in Grasim.
- A file Grasim refused (`kind: file`). It is not uploaded again until its contents change or Retry is pressed. So show
  Retry when `held` has a file, not only when `state` is `failed`.
- A deviation with no text of ours (never typed, or cleared here) shows the text Grasim writes from the parameter, guide
  word and reason. If someone reworded the text in Grasim, a change that would make Grasim write it again is not sent.
- Clearing the text of a "Not credible" deviation changes nothing Grasim writes its text from, so the old text stays
  there and the row is listed until its parameter, guide word or reason changes.

### Linking a drawing
`PUT /agent/grasim/studies/{studyId}/link` with `{"hazopId": 7}` -> 200
```json
{"linked": true, "state": "syncing", "hazop": {"id": 7, "name": "HAZOP-7", "revisionId": 70}, "error": null,
 "signInNeeded": false, "held": [], "syncedAt": null}
```
- **With a Workflow run:** `POST /agent/run?fileName=…&hazopId=7` links the drawing before the run, and a push follows
  the finished run with no other call, even if the browser has gone. It attaches the P&ID; of the nodes it sends only
  those accepted or already in Grasim, so `synced` does not mean that every node is there. A refusal answers the run request itself, before any
  model work, with the same statuses and texts as this route (except 404 no such drawing and 422). If the run then fails,
  the link stays and the state stays `waiting`; run again. Without Grasim on the server, `hazopId` is ignored.
- **For a drawing that already has results:** call this route. Before that the drawing must exist (a run, finished or
  linked by `hazopId`). Nothing is pushed until it is linked.
- Show the Hazop's name and ask for confirmation first (see "Wrong drawing on a Hazop").
- Poll the status while `state` is `syncing`.
- A push is queued just after a write answers, so the first status read after a save can still show the last `synced`.
  Keep polling for a few seconds after any write, then while `syncing`.
- One Hazop takes one drawing. That includes a revised PDF of the same drawing, which is a new drawing here.
- After linking there is nothing more to call but the node decisions. A push follows each Workflow run (also the replay
  of a drawing already run), node decision, Generate, chat or Bot node change and undo, worksheet edit, accepted
  proposal, and study document upload or delete. Opening a saved drawing pushes nothing.

### Retry
`POST /agent/grasim/studies/{studyId}/sync`, no body -> 202 with the status. Unlinked:
409 `{"detail": "this drawing is not linked to a Hazop"}`.

### Errors and refusals
Errors carry `{detail: "…"}` (`agentError` reads it).
- Every route: 404 `Grasim is not set up on this server` when the connector is off. Hide the Grasim controls then.
- A viewer calling PUT or POST: 403, except the Hazop's Owner calling Retry.
- Link: 404 no such drawing; 422 a Harness result (only Workflow results can be sent); 409
  `this drawing was already sent to another Hazop` (also while its first push is still running),
  `another drawing is already linked to this Hazop`, `this Hazop has no working revision`, or
  `this Hazop's revision is Published, so nothing can be sent to it` (or Superseded). Linking the same Hazop again is 200.
- `POST /agent/run` with `hazopId` answers the same 409s, before any model work.
- GET hazops, link and a run with `hazopId`, when Grasim itself fails: 403 and 404 passed through; anything else 502, including a missing or
  expired server token for a local account (`Sign in again to reach Grasim.`), or
  `Grasim could not renew the sign-in. Try again.` When it is the person's own Grasim token that Grasim refuses: 401.
- A failed push never fails the person's own save. It shows in the status (`state: "failed"`).

**Whose account writes:** the person's own, with their Grasim token, so Grasim records who did it. `signInNeeded` in
the status means the service has no working token for them: their next request with a new one sends what was left.
Only local accounts (testing) use the server's `GRASIM_REFRESH_TOKEN` (renewed by the service with `POST /auth/refresh`,
a replacement kept in `<data directory>/grasim-token.json`) or else `GRASIM_TOKEN`; for them the same failure is 502
and the server's token has to be replaced.

### Recommendation fields
| Field | Rule |
|---|---|
| `targetDate` | `YYYY-MM-DD`, or null |
| `responsibleUserId` | integer, 1 or more, or null |
| `residualSeverity`, `residualProbability` | 1 to 5, or null |

- Send them on `POST /agent/hazop/consequences/{id}/recommendations`, `PATCH /agent/hazop/recommendations/{id}`, or
  inside `recommendations` when adding a deviation, cause or consequence.
- They are optional. In a PATCH, a field left out stays as it is and null clears it. An empty string is refused: send null.
- Anything else (another date format, a rating of 6) is 422. Who may call: admin, member, the Hazop's Owner.
- The worksheet returns all four under the same names, null until filled.
- **A responsible user cannot be cleared in Grasim** (its update takes no empty user). null clears it here; Grasim keeps
  the last one sent, and it can be changed there but not removed by us.
- A recommendation with the same text under one cause (under several consequences) is sent once, with the values
  entered on any copy. Where copies differ, the first one entered is sent and the row is listed in `held`.
- There is no route yet that lists Grasim users.
- In Grasim, a cleared target date keeps the last one sent and a cleared rating falls back to the cause's rating, both
  marked as placeholders. A value someone changed in Grasim is not overwritten by a placeholder.

`POST /agent/hazop/consequences/{id}/recommendations`
```json
{"text": "add a low-flow trip", "targetDate": "2027-06-30", "residualSeverity": 2, "residualProbability": 1}
```
201, the whole deviation (as for every worksheet write), shortened here to the recommendation inside it:
```json
{"causes": [{"consequences": [{"recommendations": [{"id": "a7283115…", "text": "add a low-flow trip", "owner": "",
  "status": "open", "targetDate": "2027-06-30", "responsibleUserId": null, "residualSeverity": 2, "residualProbability": 1}]}]}]}
```
`PATCH /agent/hazop/recommendations/{id}` with `{"targetDate": null, "responsibleUserId": 12}` answers 200 with the
same shape, `"targetDate": null, "responsibleUserId": 12`.

Until the screens collect them, the service sends placeholders, and says so in the Grasim remarks:
- target date: 90 days after it is first sent
- residual severity and probability: the cause's current ratings, nothing if unrated
- responsible user: nothing. **Grasim refuses this** (tested 2026-12-23), so the recommendation stays held

**Grasim locks a recommendation once its CAPA is raised, so a placeholder left at that point stays.**

| Field | Grasim name | Rule |
|---|---|---|
| Target date | `targetDate` | required; placeholder today |
| Person responsible (a Grasim user, not free text) | `responsibleUserId` | user id; which endpoint lists users is not confirmed |
| Residual severity | `residualSeverity` | 1 to 5 |
| Residual probability | `residualProbability` | 1 to 5 |

### Parameters and guide words
Grasim's lists are the source of truth; nothing is added to them. A deviation whose parameter or guide word Grasim
does not have is not sent and appears in `held`. Our More and Less are sent as High and Low where Grasim's parameter
has no More or Less. On the dev server on 2026-12-23 the lists were: Flow (Less, More, Reverse, Other than) and
Pressure (High, Low).

### Wrong drawing on a Hazop
The viewer accepts any PDF on any Hazop's page. Once a wrong one has been sent:
- The drawing's Hazop cannot be changed, and the Hazop cannot take another drawing: the right one is refused (409),
  even after the wrong entries are removed by hand in Grasim. There is no unlink route; today only a database edit frees
  it. An unlink route for administrators would solve this.
- A revised or renamed PDF of the same drawing is a new drawing here, so it is refused the same way.
- So confirm before sending. Before anything was sent (the run failed or has not ended) the Hazop can still be changed
  with the link route.

## Sign-in (built)
Decided with the client owner: the Grasim login replaces our own sign-in; only Grasim administrators run the pipeline;
a Hazop's Owners edit its drawing.

- A token the service did not sign is shown to Grasim's `GET /profile`; it is never only decoded.
- The person's row is `grasim-<their Grasim id>`, in the organisation mapped to `account.organization.id`, with the
  name and email from the profile. It has no password. A local account with the same email is left as it is.
- Their token is held in memory only (never written or logged) and used for the calls and pushes made as them.
- It depends on Grasim's token login. With cookie login the browser has no token to send, and this would break.
