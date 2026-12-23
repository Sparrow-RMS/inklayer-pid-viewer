# Handoff to frontend: Grasim

Not part of the connector work. Design: `docs/superpowers/specs/2026-12-23-grasim-connector-design.md`.
The routes for these are in "Connecting to the service" below, each marked with whether it is built.

## Connecting to the service
Grasim routes are served by the AI service under `/agent/grasim`, on the same base URL as every other call
(`VITE_AGENT_URL`; empty means same site). `{studyId}` is the drawing's job id, as in `/agent/hazop/studies/{studyId}`.

**Authentication:** the existing session token, nothing new. Call with `agentFetch(agentUrl('/agent/grasim/…'))`
(`src/lib/agentClient.ts`). It sends `Authorization: Bearer <token>` (the token from `POST /agent/auth/login`, kept in
`localStorage` as `inklayer.session`) and, when `VITE_AGENT_API_KEY` is set, `X-API-Key`. The browser never holds or
sends a Grasim token.

| Method, path | Body | Response | Who | State |
|---|---|---|---|---|
| GET `/agent/grasim/hazops?page=1&pageSize=50` (max 200) | - | `{count, items: [{id, name, pidNumber, site, department, state, revision}]}` | any signed-in user | built |
| GET `/agent/grasim/studies/{studyId}` | - | status | any signed-in user | built |
| PUT `/agent/grasim/studies/{studyId}/link` | `{hazopId}` | 200 status; the push starts | admin, member | built |
| POST `/agent/grasim/studies/{studyId}/sync` (Retry) | - | 202 status | admin, member | built |

Built and tested against a stand-in for Grasim only. Nothing has been tried against the live Grasim API.

**Set `GRASIM_*` only on a server with a single organisation.** Until sign-in exists there is one token, so anyone
signed in to the server, of any organisation, can list the client's Hazops and send to them with it.

### List the Hazops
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
- Show the Hazop's name and P&ID number and ask for confirmation first (see "Wrong Hazop picked" below).
- Poll the status while `state` is `syncing`.
- A push is queued just after a write answers, so the first status read after a save can still show the last `synced`.
  Keep polling for a few seconds after any write, then while `syncing`.
- One Hazop takes one drawing. That includes a revised PDF of the same drawing, which is a new drawing here.
- After linking there is nothing more to call. A push follows each Workflow run or reopening of the drawing, Generate,
  chat or Bot node change and undo, worksheet edit, accepted proposal, and study document upload or delete.
- Not sent: Harness results, changes made in the review of open questions (Harness), edits drawn on the drawing.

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
- GET hazops and link, when Grasim itself fails: 403 and 404 passed through; anything else 502, including a missing or
  expired Grasim token (`Sign in again to reach Grasim.`), or `Grasim could not renew the sign-in. Try again.`
- A failed push never fails the person's own save. It shows in the status (`state: "failed"`).

**Grasim sign-in is not built.** For testing only, the service uses one account for everyone, from the server's
settings:
- `GRASIM_REFRESH_TOKEN`: the account's refresh token. The service renews the access token itself (`POST /auth/refresh`).
  A replacement refresh token, if Grasim sends one, is kept in `<data directory>/grasim-token.json`; a new value in the
  setting overrides it.
- `GRASIM_TOKEN`: only an access token, which stops working when it expires. Ignored when the refresh token is set.

So `signInNeeded` and the 502 above mean the server's token has to be replaced; signing in again in the app does not
help. It is 502 and not 401
because `agentFetch` treats any 401 as an ended session and goes to `/login`. The sign-in work may change it to 401,
and will then continue a person's unfinished pushes after they sign in.

### Recommendation fields (built)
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

## Recommendation fields Grasim needs
The screens have no inputs for these today. Collect them on each recommendation and send them to the AI service
(it accepts them, see above).
Until then the service sends placeholders, and says so in the Grasim remarks:
- target date: 90 days after it is first sent
- residual severity and probability: the cause's current ratings, nothing if unrated
- responsible user: nothing (not yet tested against Grasim)

**Grasim locks a recommendation once its CAPA is raised, so a placeholder left at that point stays.**

| Field | Grasim name | Rule |
|---|---|---|
| Target date | `targetDate` | required; placeholder today |
| Person responsible (a Grasim user, not free text) | `responsibleUserId` | user id; which endpoint lists users is not confirmed |
| Residual severity | `residualSeverity` | 1 to 5 |
| Residual probability | `residualProbability` | 1 to 5 |

## Also needed on screen
- Pick the Grasim Hazop for a drawing (created beforehand in Grasim). Nothing is pushed until it is picked.
- Sign-in with the Grasim login. It replaces our own sign-in, signup and invitations.
- Sync status per drawing: what was held back or failed, and Retry.

## Sign-in (someone else's work; not built by the connector)
Decided with the client owner on 2026-12-23:
- The Grasim login replaces our own sign-in.
- Only Grasim administrators may run the pipeline. Otherwise our existing role rules apply.
- One shared organisation in our app for all Grasim users.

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

## Wrong Hazop picked for a drawing (for the application to handle; not built by the connector)
Example: the Pump House drawing is linked to the Boiler Hazop by mistake, so the Boiler Hazop gets the Pump House
nodes and worksheet.
- As planned, the connector refuses to change a drawing's Hazop once anything has been sent.
- The application needs to handle this: make the choice hard to get wrong (show the Hazop's name and P&ID number and
  ask for confirmation before linking) and decide how a wrong link is corrected.
- If switching is to be allowed, the link route must be changed to permit it, and the entries already in the wrong
  Hazop must be removed by hand in Grasim.

## Parameters and guide words
Grasim's lists are the source of truth; nothing is added to them. A deviation whose parameter or guide word Grasim
does not have is not sent and appears in `held`. Our More and Less are sent as High and Low where Grasim's parameter
has no More or Less. On the dev server on 2026-12-23 the lists were: Flow (Less, More, Reverse, Other than) and
Pressure (High, Low).

**A wrong link also blocks the right drawing.** A Hazop can be linked to only one drawing, and there is no unlink
route. If Pump House is linked to the Boiler Hazop and has been sent, linking the Boiler drawing to it is refused
(409), even after the wrong entries are removed in Grasim. Today only a database edit frees it. An unlink route for
administrators would solve this.
