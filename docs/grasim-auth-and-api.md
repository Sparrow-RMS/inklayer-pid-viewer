# AI service and Grasim: authentication and API connection

Written 24 December 2026 from the code on branch `grazim-service`. Service code: `agent/src/hazop_agent/`.

## Grasim API reference (Swagger)

**[S]** `https://grasim.dev.sparrowehs.com/api/swagger/hazop/swagger.json` (v1.1.0, read 23 December 2026). API base:
`https://grasim.dev.sparrowehs.com/api`.

How to read the citations:

- **[S] `METHOD /path`** is the operation to look up in that document.
- The document needs its own Swagger login. On 24 December it answered 401 without one, so **the citations below were
  not re-checked against it for this page**. They come from the requests the code sends.
- [S] is the `hazop` group. `/profile`, `/auth/refresh`, `/files` and `/resources/...` may be published under another
  Swagger group. Check this once signed in.
- "Live" says whether the call has worked against the real dev Grasim.

## 1. The picture

```mermaid
sequenceDiagram
    participant F as Grasim frontend
    participant S as AI service
    participant G as Grasim API
    F->>S: /agent/... + Authorization: Bearer (Grasim access token)
    S->>G: GET /profile (answer kept 60 s)
    G-->>S: who this is, admin or not, organisation
    S->>S: role check, pick the organisation's data
    S-->>F: response
    S->>G: push accepted nodes, with the same token
```

The frontend calls only the AI service. The service calls Grasim.

## 2. Authentication

### 2.1 What the frontend sends

| Header | When |
|---|---|
| `Authorization: Bearer <Grasim access_token>` | every `/agent` call |
| `X-API-Key: <key>` | only if `AGENT_API_KEYS` is set; added by the proxy, never in the browser bundle |

This needs Grasim's token login. With cookie login the browser has no token to send.

Open without any of this: `/agent/health`, `/agent/docs`, `/agent/openapi.json`.

### 2.2 How the service checks a token (`auth.py`, `current_user`)

1. The API key is checked first (`access.py`).
2. A token signed by this service is refused (401): only Grasim people sign in. Our own login, signup and invitation check
   answer 403 `sign in through Grasim`. Sparrow's operator console keeps its own email and password sign-in.
3. Any other token is sent to Grasim, **[S] `GET /profile`** (live: yes, admin). The token is never only decoded.
4. The fields used from the answer:

| Field | Use |
|---|---|
| `id` | the user is stored as `grasim-<id>` |
| `isActive` | not `true` gives 403 |
| `isAdmin` | `true` gives role `admin`, otherwise `viewer`; never stored |
| `account.organization.id` | must be mapped to an organisation here, otherwise 403 |
| `account.firstName`, `account.lastName`, `email` | display only |

5. The answer is reused for 60 seconds, so a change in Grasim (role, deactivation) can take that long to apply.

### 2.3 What is stored

| Item | Where |
|---|---|
| User row (`grasim-<id>`, name, email; the role column always says `viewer` and is not read) | `accounts.sqlite3`, written on each check; no password |
| The role from `/profile` | memory only, with the check, for 60 seconds |
| Organisation mapping | `accounts.sqlite3`, set once by the operator |
| The person's token | memory only; never on disk or in logs |

`POST /agent/auth/logout` makes the service drop the token. Grasim accounts cannot be changed or removed from here, and
use no seats.

### 2.4 Roles

| Who | May |
|---|---|
| Grasim admin | everything: run, Generate, chat, documents, edits, node decisions, link, Retry |
| Hazop Owner, on that Hazop's linked drawing only | worksheet edits, comments, review answers, node decisions, Retry |
| Anyone else in the organisation | read all of the organisation's drawings |

Ownership comes from **[S] `GET /resources/{hazopId}/assignments?resourceType=Hazop&Filter=workflowRole=Owner`**
(live: no, stand-in only). A "yes" is kept for 60 seconds. An error is never treated as "yes".

There is no `member` role: it belongs to our own accounts, which cannot sign in. The accounts, invitations and roles
stored here give nobody any right. A comment's author has `role: null`.

### 2.5 Errors

| Status | Meaning | Frontend should |
|---|---|---|
| 401 | token missing, expired or refused; organisation suspended; bad API key | refresh the Grasim token, retry once |
| 403 | role not allowed, inactive account, or organisation not mapped | show `detail` |
| 502 | Grasim could not be reached or could not check | show `detail`, try again |

### 2.6 Setup, per server

1. `GRASIM_BASE_URL` = the same Grasim the frontend uses. This turns on both sign-in and the push.
2. Once per Grasim organisation: `uv run hazop-agent map-grasim-organisation --org-id <id> --tenant "<name>"`.
3. Restart the service.

## 3. Service routes for Grasim

Base path is the AI service. All need the headers in 2.1. Full schema: `/agent/openapi.json`.

| Method and path | Body | Answer | Who |
|---|---|---|---|
| `POST /agent/run?fileName=&maxNodes=&hazopId=` | PDF | event stream; links the drawing first | admin |
| `GET /agent/grasim/hazops?page=&pageSize=` | | `{count, items}` | signed in |
| `GET /agent/grasim/hazops/{hazopId}/drawing` | | `{jobId, canEdit}` | signed in, and Grasim shows them the Hazop |
| `GET /agent/grasim/studies/{studyId}` | | link and push status | signed in |
| `PUT /agent/grasim/studies/{studyId}/link` | `{hazopId}` | status; push starts | admin |
| `POST /agent/grasim/studies/{studyId}/sync` | | 202, status (Retry) | admin, Owner |
| `PUT /agent/hazop/studies/{studyId}/nodes/{nodeUuid}/status` | `{status}` | the decisions | admin, Owner |
| `GET /agent/hazop/studies/{studyId}/node-statuses` | | the decisions | signed in |

Request and response examples: [handoff-grasim-frontend.md](handoff-grasim-frontend.md).

## 4. Calls the service makes to Grasim (`grasim/client.py`)

Every call carries the person's token as `Authorization: Bearer`. `{h}` = Hazop id, `{r}` = working revision id.

### 4.1 Reading

| [S] operation | Used for | Live |
|---|---|---|
| `GET /profile` | who is calling | yes |
| `GET /resources/{h}/assignments` | Owner check | no |
| `GET /hazops?Page=&PageSize=` | list Hazops | not recorded |
| `GET /hazops/{h}/detail` | working revision, its status, current nodes and rows | yes |
| `GET /hazop/parameters?Page=1&PageSize=1000` | parameter and guide word ids | yes |

### 4.2 Writing the worksheet

| [S] operation (under `/hazops/{h}/revisions/{r}`) | Row |
|---|---|
| `POST /nodes`, `PATCH` / `DELETE /nodes/{id}` | node |
| `POST /nodes/{nodeId}/deviations`, `PATCH` / `DELETE .../deviations/{id}` | deviation |
| `POST /deviations/{deviationId}/causes`, `PATCH` / `DELETE .../causes/{id}` | cause |
| `POST /causes/{causeId}/recommendations`, `PATCH` / `DELETE .../recommendations/{id}` | recommendation |

`PATCH` is sent as `application/merge-patch+json`.

Live: node, deviation and cause creates worked; node delete on rejection was exercised. **Recommendation create is
refused (422)** without `responsibleUserId`, `residualSeverity` and `residualProbability`. Not every update and delete
has been confirmed live.

### 4.3 Fields sent

| Row | Fields | Required on `PATCH` |
|---|---|---|
| node | `nodeNumber`, `description`, `designIntent` | all three |
| deviation | `hazopParameterId`, `hazopGuidewordId`, `description`, `isNfh`, `deviation` | `deviation` |
| cause | `description`, `consequences`, `existingSafeguards`, `severity`, `probability` | `description` |
| recommendation | `description`, `targetDate`, `residualSeverity`, `residualProbability`, `responsibleUserId`, `remarks` | `description`, `targetDate` |

Text is limited to 2048 characters.

### 4.4 Files

| [S] operation | Used for |
|---|---|
| `POST /files` (multipart `file`) | upload the P&ID or a study document |
| `POST /hazops/{h}/attachments` with `[{fileId, category}]` | attach; category `PidDrawing` or `ReferenceDocument` |
| `DELETE /hazops/{h}/attachments` with `[attachmentId]` | detach a removed document |

The P&ID attachment worked live.

## 5. When things are pushed, and failures

- A push follows each Workflow run, node decision, Generate, chat or Bot node change, worksheet edit, accepted proposal
  and document upload or delete, once the drawing is linked to a Hazop. Opening a drawing pushes nothing.
- Only **accepted** nodes are sent. Rejected ones are deleted in Grasim, unless something there depends on them.
- A failed push never fails the person's own save. It shows in the status (`state`, `error`, `held`).

| Grasim's answer | What the service does |
|---|---|
| 401 | drops that token, tries once with a newer one if it has one, else waits for the next request |
| 400, 404, 409, 413, 415, 422 | that row is listed in `held`, the push continues |
| other error or no answer | the push stops; what was sent is recorded, so Retry continues |

Timeouts: 10 s for sign-in and Owner checks; 30 s (120 s to read) for pushes.

## 6. Limits

- Tokens are held by one process. Run a single service process.
- After a restart or an expired token, unfinished pushes wait for that person's next request.
- Sign-in was tried live with an admin only. Owner, view-only and token expiry were tested against a stand-in.
- The service writes only to the Hazop's working revision it was linked to.
