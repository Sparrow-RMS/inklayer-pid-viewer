# Handoff to frontend: Grasim

For the developer of the Grasim frontend (`Sparrow-RMS/esg`, branch `deepika-grasim`). Its viewer is in
`src/components/HAZOP/hazop-viewer/` (file names below are relative to that folder unless they start with `src/` or are
at the repo root). The service is `agent/` in this repo, branch `grazim-service`.
Design of the connector: `docs/superpowers/specs/2026-12-23-grasim-connector-design.md`.

How it fits together: the viewer calls only the AI service (`/agent/...`); the service writes the results to Grasim.

Every `/agent` route the viewer's `lib/*.ts` clients call exists in the service with the same method and parameters
(checked by reading both, not by running them together). Nothing has been tried against the live Grasim API.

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
| `AGENT_SESSION_SECRET` | keeps people signed in across restarts (any long random string) |
| `AGENT_API_KEYS` | optional locally; if set, step 2 needs one of them |
| `PIPELINE_JOBS_DIR` | where everything is stored (default `data/jobs` in the repo) |
| `ANTHROPIC_API_KEY` | only the 3D view |
| `E2B_API_KEY` | only Harness runs |
| `GRASIM_BASE_URL` | turns the push to Grasim on. **Use the same Grasim your frontend talks to**, or `hazopId` means another Hazop |
| `GRASIM_REFRESH_TOKEN` (or `GRASIM_TOKEN`) | the Grasim account that writes (testing only). It must be able to edit the Hazop |

Leave `AGENT_PORT` unset: your `vite.config.ts` proxies `/agent` to port 4002.

Make a development account (the password needs 10 characters; you are asked for it):
```bash
uv run hazop-agent create-operator --email operator@example.test
uv run hazop-agent create-tenant --name "Grasim" --admin-email admin@example.test --operator operator@example.test
uv run hazop-agent serve
```

### 2. Environment of the frontend
None of these are in your `.env.example` yet.

| Variable | Value |
|---|---|
| `VITE_HAZOP_AGENT_ENABLED` | `true`; otherwise the viewer makes no `/agent` call (`lib/features.ts`) |
| `VITE_AGENT_URL` | empty: same origin, through your vite proxy in development |
| `HAZOP_AGENT_API_KEY` | only if the service has `AGENT_API_KEYS`; your vite proxy adds it as `X-API-Key`, it stays out of the bundle |

Open the pidViewer page and a drawing. The first call that needs a session shows "P&ID service sign-in needed" with the
development sign-in form (`design/dev/DevAgentSignIn.tsx`): sign in with the admin email above.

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

The service then links the drawing before the run and pushes the result when it ends, even if the tab is closed. A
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
1. **Sign-in.** Only `design/dev/DevAgentSignIn.tsx`, which exists in development builds only, writes
   `inklayer.session`. A production build has no way to sign in, so every call but the health check answers 401.
   Owner: whoever builds sign-in (see "Sign-in" at the end). Not the connector.
2. **One organisation and a test token.** Until sign-in exists the service writes to Grasim as one account, and anyone
   signed in to the server, of any organisation, reaches the client's Hazops with it. Set `GRASIM_*` only on a server
   with a single organisation.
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
- A row added in Grasim is never changed or deleted, and does not appear in the viewer.
- A row deleted in Grasim is not created again. If it is then changed in the viewer, it is listed in `held`.
- A row deleted in the viewer is deleted in Grasim only if nothing was done to it there (see "What is held back").

### Revisions
The service writes to the Hazop's **working revision**, whatever `revisionId` the page shows. Once something was sent,
the drawing stays on that revision: after it is published or a new revision is started, nothing more is sent
("The Hazop moved to another revision"), linking again does not move it, and no other drawing can take that Hazop.
Today only a database edit frees it.

### Harness
The viewer offers Harness runs. Their results cannot be sent to Grasim, and neither can changes made in the review of
open questions, or edits drawn on the drawing.

### Roles
`lib/grasimUser.ts` makes a Grasim admin an `admin` and everyone else a `viewer`, so in the viewer only admins can
change anything. The service does not read that: it enforces the role of the service account that is signed in.

| Service role | May |
|---|---|
| admin | everything: run, Generate, chat, documents, worksheet edits, link |
| member | worksheet edits, comments, link and Retry |
| viewer | read |

Nobody is a `member` today (the TODO in that file). With the development sign-in the service therefore allows what the
signed-in development account may do, whoever the Grasim user is; only the viewer's hidden controls follow the Grasim
user.

## Reference

### Connecting to the service
Grasim routes are served by the AI service under `/agent/grasim`, on the same base URL as every other call
(`VITE_AGENT_URL`; empty means same site). `{studyId}` is the drawing's job id, as in `/agent/hazop/studies/{studyId}`.

**Authentication:** the service's session token. `lib/agentClient.ts` sends it as `Authorization: Bearer <token>` from
`localStorage` `inklayer.session` (from `POST /agent/auth/login`), and no API key and no cookies. The browser never
holds or sends a Grasim token.

| Method, path | Body | Response | Who | State |
|---|---|---|---|---|
| POST `/agent/run?fileName=…&maxNodes=…&hazopId=…` | the PDF | the run's event stream; links the drawing first | admin | built |
| GET `/agent/grasim/hazops?page=1&pageSize=50` (max 200) | - | `{count, items: [{id, name, pidNumber, site, department, state, revision}]}` | any signed-in user | built |
| GET `/agent/grasim/studies/{studyId}` | - | status | any signed-in user | built |
| PUT `/agent/grasim/studies/{studyId}/link` | `{hazopId}` | 200 status; the push starts | admin, member | built |
| POST `/agent/grasim/studies/{studyId}/sync` (Retry) | - | 202 status | admin, member | built |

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
  there. If the person deletes it in our app, they are told to remove it in Grasim.
- Deleting a row someone changed in Grasim, or that has a CAPA, an applied action, an updated risk or a reference
  there, or that has rows added by someone under it.
- A merge or undo moves rows by creating them again under the other node. Values set in Grasim go along. A row with a
  CAPA, an applied action, an updated risk or a reference is not moved, so it stays where it was.
- When a row could not be updated, nothing under it is deleted; only the first row left undeleted is listed under it.
- Rows under a row Grasim does not have yet (a held node or deviation) are not sent and **not listed**. They follow
  once the listed row is fixed.
- Switching between the full and the reduced breakdown deletes no node in Grasim. The nodes of the view now shown are
  sent beside those of the other one, which stay and are listed. Someone has to remove the extra ones in Grasim.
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
- **With a Workflow run:** `POST /agent/run?fileName=…&hazopId=7` links the drawing before the run, and the finished
  result is pushed with no other call, even if the browser has gone. A refusal answers the run request itself, before any
  model work, with the same statuses and texts as this route (except 404 no such drawing and 422). If the run then fails,
  the link stays and the state stays `waiting`; run again. Without Grasim on the server, `hazopId` is ignored.
- **For a drawing that already has results:** call this route. Before that the drawing must exist (a run, finished or
  linked by `hazopId`). Nothing is pushed until it is linked.
- Show the Hazop's name and ask for confirmation first (see "Wrong drawing on a Hazop").
- Poll the status while `state` is `syncing`.
- A push is queued just after a write answers, so the first status read after a save can still show the last `synced`.
  Keep polling for a few seconds after any write, then while `syncing`.
- One Hazop takes one drawing. That includes a revised PDF of the same drawing, which is a new drawing here.
- After linking there is nothing more to call. A push follows each Workflow run (also the replay of a drawing already run),
  Generate, chat or Bot node change and undo, worksheet edit, accepted proposal, and study document upload or delete.
  Opening a saved drawing pushes nothing.

### Retry
`POST /agent/grasim/studies/{studyId}/sync`, no body -> 202 with the status. Unlinked:
409 `{"detail": "this drawing is not linked to a Hazop"}`.

### Errors and refusals
Errors carry `{detail: "…"}` (`agentError` reads it).
- Every route: 404 `Grasim is not set up on this server` when the connector is off. Hide the Grasim controls then.
- A viewer calling PUT or POST: 403.
- Link: 404 no such drawing; 422 a Harness result (only Workflow results can be sent); 409
  `this drawing was already sent to another Hazop` (also while its first push is still running),
  `another drawing is already linked to this Hazop`, `this Hazop has no working revision`, or
  `this Hazop's revision is Published, so nothing can be sent to it` (or Superseded). Linking the same Hazop again is 200.
- `POST /agent/run` with `hazopId` answers the same 409s, before any model work.
- GET hazops, link and a run with `hazopId`, when Grasim itself fails: 403 and 404 passed through; anything else 502, including a missing or
  expired Grasim token (`Sign in again to reach Grasim.`), or `Grasim could not renew the sign-in. Try again.`
- A failed push never fails the person's own save. It shows in the status (`state: "failed"`).

**Grasim sign-in is not built.** For testing only, the service uses one account for everyone, from the server's
settings:
- `GRASIM_REFRESH_TOKEN`: the account's refresh token. The service renews the access token itself (`POST /auth/refresh`).
  A replacement refresh token, if Grasim sends one, is kept in `<data directory>/grasim-token.json`; a new value in the
  setting overrides it.
- `GRASIM_TOKEN`: only an access token, which stops working when it expires. Ignored when the refresh token is set.

So `signInNeeded` and the 502 above mean the server's token has to be replaced; signing in again in the app does not
help. It is 502 and not 401 because a 401 makes the viewer say "P&ID service sign-in needed", which is about the
service session. The sign-in work may change it, and will then continue a person's unfinished pushes after they sign in.

### Recommendation fields
| Field | Rule |
|---|---|
| `targetDate` | `YYYY-MM-DD`, or null |
| `responsibleUserId` | integer, 1 or more, or null |
| `residualSeverity`, `residualProbability` | 1 to 5, or null |

- Send them on `POST /agent/hazop/consequences/{id}/recommendations`, `PATCH /agent/hazop/recommendations/{id}`, or
  inside `recommendations` when adding a deviation, cause or consequence.
- They are optional. In a PATCH, a field left out stays as it is and null clears it. An empty string is refused: send null.
- Anything else (another date format, a rating of 6) is 422. Who may call: admin, member.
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

## Sign-in (someone else's work; not built by the connector)
Decided with the client owner on 2026-12-23:
- The Grasim login replaces our own sign-in.
- Only Grasim administrators may run the pipeline. Otherwise our existing role rules apply.
- One shared organisation in our app for all Grasim users.

In the Grasim frontend the person is already signed in to Grasim, so what is missing is a way to get a service session
from that. The design below was written for the service's own viewer.

What the connector needs from it: `grasim.accounts.client_for(user_id)` returns a client using that person's token
(today a stand-in reads `GRASIM_REFRESH_TOKEN` or `GRASIM_TOKEN`; remove it), and `grasim.sync.resume(tenant_id, user_id)` is called after sign-in (nothing
calls it yet). `grasim/routes.py` answers a missing token with 502; change that to 401 if the viewer should show sign-in.

### A starting design (a suggestion from planning, not reviewed or approved)
- **Which sign-in:** `GET /agent/health` -> `signIn: "own" | "grasim"`. With `grasim`, hide signup, invitations and role changes; those routes answer 404. `GET /agent/users` still works.
- **Sign-in:** `POST /agent/auth/login` `{email, password, twoFactorCode?}` -> `{token, user}` as today.
  - `email` also takes a Grasim user name, so the input must not be `type="email"`.
  - 401 with detail `two-factor code required`: ask for the code and send all three again.
  - 502: Grasim is not reachable; show the detail.

#### Sign in with Grasim
**Modify** `grasim/accounts.py`, `tests/test_grasim_accounts.py`, `grasim/client.py` (it has `refresh`, but no login call yet),
`auth.py`, `server.py`.

**Table** (add to `auth._SCHEMA`):
```sql
CREATE TABLE IF NOT EXISTS grasim_sessions (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, access_token BLOB NOT NULL, access_expires_at TEXT NOT NULL,
    refresh_token BLOB, updated_at TEXT NOT NULL);
```

**`accounts.py`**
```python
sign_in(who, password, code=None, transport=None) -> str   # our user id
forget(user_id)
token_for(user_id, transport=None) -> str                  # needs the organisation set; SignInNeeded when impossible
client_for(user_id) -> Client
```
- **User row:** id `grasim-<id>`, `password_hash='grasim'` (never verifies). Upsert `ON CONFLICT (id)` updates email, name, role. If another id already holds the email, store `'<user_id>:<email>'`; never merge or change the other row.
- **Organisation:** one for the whole deployment. Its id is kept in `meta` under `grasim_tenant`, so renaming it in the console is safe. First time: use the organisation named `TENANT_NAME`, or create it.
- **Encryption:** `bots.secrets.encrypt/decrypt`, inside `tenancy.acting_for(tenant_id)`.
- **`token_for`:** return the stored token if it has more than 60 s left. Otherwise refresh under one lock, re-reading the row inside the lock. Treat an expiry without a timezone as UTC. A refused refresh -> `SignInNeeded`; an outage -> plain `GrasimError`.

**`auth.py`** (import `accounts` inside functions; it imports `auth`)
- `LoginIn` gets `twoFactorCode: str | None = None`.
- `login`: when enabled, `accounts.sign_in(body.email.strip(), …)` replaces the password check. The existing organisation-open and API-key checks and `make_token` still run after it.
  - `TwoFactorNeeded` -> 401 `'two-factor code required'`
  - `SignInNeeded` -> 401 `'wrong email or password'`
  - other `GrasimError` -> 502 with its text, after `attempt_succeeded(key)`, so an outage locks nobody out
- `logout`: also `accounts.forget(user['id'])` when enabled.
- New dependency `own_accounts()` raises 404 `'accounts are managed in Grasim'` when enabled. Add `dependencies=[Depends(own_accounts)]` to: `invitations/check`, `auth/signup`, the three `/invitations` routes, and PATCH and DELETE `/users/{id}`. `GET /users` stays.

**`server.py`** health: add `'signIn': 'grasim' if grasim.enabled() else 'own'`.

**Tests.** Patch `grasim.client.httpx.Client` to use an `httpx.MockTransport` server. Replace conftest's `admin_user` fixture as `test_auth.py` does. Fake people: `admin` (id 5, isAdmin, Asha Rao, email `Asha@Grasim.example`) and `op@grasim.example` (id 6).
```python
def test_a_grasim_login_gives_our_session_with_a_mapped_role_and_one_shared_organisation(server):
    assert (a['id'], a['email'], a['name'], a['role']) == ('grasim-5', 'asha@grasim.example', 'Asha Rao', 'admin')
    assert m['role'] == 'member' and a['organisation'] == m['organisation'] and a['organisation']['name'] == 'Grasim'
    assert [r.url.path for r in logins] == ['/api/auth/login/username', '/api/auth/login/email'] and logins[0].url.params['useCookies'] == 'false'
    server.people['admin']['isAdmin'] = False
    assert sign_in().json()['user'] == {**a, 'role': 'member'}
def test_an_own_account_with_the_same_email_is_not_taken_over(server):
    make_org(admin='asha@grasim.example')
    assert sign_in().json()['user']['id'] == 'grasim-5'      # and the old users row is unchanged
def test_our_own_passwords_invitations_and_signup_are_off(server):
    # an own account's right password -> 401; each of the 7 closed routes -> 404; GET /agent/users -> 200; health signIn == 'grasim'
def test_refusals(server):
    # 2fa -> 401 'two-factor code required', with twoFactorCode -> 200; LOGIN_FAILURES+1 outages -> all 502; then wrong passwords -> 5 x 401, then 429
def test_tokens_are_encrypted_refreshed_and_dropped_at_sign_out(server, caplog):
    # raw columns lack b'access-admin'; an ending token is refreshed once for two calls; after logout token_for raises SignInNeeded; no token or password in caplog
def test_a_refused_refresh_asks_for_sign_in_and_an_outage_does_not(server):
```
**Run** `uv run pytest tests/test_grasim_accounts.py tests/test_auth.py tests/test_roles.py tests/test_tenants.py -q` -> all pass.
**Commit** `Sign in with Grasim when GRASIM_BASE_URL is set`
