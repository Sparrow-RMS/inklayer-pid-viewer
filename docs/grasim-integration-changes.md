# Grasim integration: what changed (24 December 2026)

Branch `grazim-service`, commits `b83f1b4` to `9a64d10`. Service only (`agent/`): the Grasim frontend was not edited.
The frontend developer's steps are in [handoff-grasim-frontend.md](handoff-grasim-frontend.md).

## Summary

| Problem | What the service does now | Still needed in the frontend |
|---|---|---|
| Login asked on every drawing | Accepts Grasim's access token; no second sign-in | Send `getAuthToken()` as `Authorization: Bearer` |
| Drawing lost when a Hazop is reopened | Returns the drawing linked to a Hazop | Pass `hazopId` on the run; call the drawing route on open |
| Every node reached Grasim as soon as a run ended | Sends only accepted nodes; rejecting deletes | Make Accept and Reject call the status route |
| No record of what the service answered | Optional response log | None |

## Sign-in and roles

- The token is checked with Grasim's `GET /profile` (answer kept for 60 s). It is never trusted by decoding it.
- Each person gets a user row `grasim-<id>`. Their token is held in memory only, never on disk or in logs.
- Pushes to Grasim use that person's token. After a restart or an expired token, a push waits for their next request.
- Only Grasim people sign in (changed 28 December 2026): our own login, signup and invitations answer 403, the role is
  Grasim's answer and never a stored one, and the `GRASIM_TOKEN` settings are gone. Sparrow's operator console keeps its
  own sign-in. Without `GRASIM_BASE_URL` nothing changes.

| In Grasim | In the service |
|---|---|
| Admin | Everything, including running the pipeline |
| Hazop Owner | Edits that Hazop's linked drawing: worksheet, comments, review answers, accept/reject, retry |
| Anyone else in the organisation | View only, all the organisation's drawings |

Grasim accounts are managed in Grasim: the service refuses to change or remove them, and they use no seats.

## Accept and reject

| Decision | In Grasim |
|---|---|
| Accepted | Node and worksheet sent at once, and kept up to date |
| Rejected | Node and worksheet deleted, **including anything typed under it in Grasim** |
| None or pending, never sent | Not sent |
| None or pending, already there | Stays and keeps updating |

The push keeps a node, and says why in `held`, when it is unsure. For example: Grasim tracks something on it (CAPA,
applied action, updated risk, reference), a merged node was not accepted, or a re-run gave an accepted node a new identity.

## New API

| Route | Who | Answer |
|---|---|---|
| `PUT /agent/hazop/studies/{studyId}/nodes/{nodeUuid}/status` with `{"status": "accepted"\|"rejected"\|"pending"}` | admin, Hazop Owner | the drawing's decisions; 409 if the node no longer exists |
| `GET /agent/hazop/studies/{studyId}/node-statuses` | signed in | the drawing's decisions |
| `GET /agent/grasim/hazops/{hazopId}/drawing` | signed in, and Grasim shows them the Hazop | `{jobId, canEdit}`; `jobId` is null when nothing is linked |

## Setup on a server

1. Set `GRASIM_BASE_URL` to the same Grasim the frontend uses. Delete `grasim-token.json` from the data directory if an
   earlier version left one: it holds a refresh token and is no longer read.
2. Run once: `uv run hazop-agent map-grasim-organisation --org-id 1 --tenant "Grasim"` (check the organisation id).
3. If `AGENT_API_KEYS` is set, the proxy must add `X-API-Key`.
4. Optional: `AGENT_OUT_LOG=out.log` records each request and response. Headers and sign-in bodies are left out, but
   drawing data is written and the file grows without limit.
5. Restart the service.

Stored data: a new table `node_statuses` in each organisation's `hazop.sqlite3`, created automatically.

## What was tested

- Test suite: 1088 passed, 72 skipped, 28 deselected.
- Real dev Grasim, through the APIs, with an admin login: sign-in, the drawing route, and accept, reject, accept on
  Hazop 3. The node already there was not touched.
- Stand-in only: Hazop Owner and view-only roles, token expiry, merges and re-runs.
- Not tested: the Grasim dashboard calling these routes (the frontend changes are not made).

## Known limits

- The viewer inside Grasim's app (branch `deepika-grasim`) does not send this token yet, so its users cannot reach the service. Our own UI has no Grasim sign-in.
- Sign-in needs Grasim's token login. If Grasim switches to cookie login, the frontend has no token to send.
- Node numbers come from the drawing, so a new `N1` can sit beside an existing `N1` on the Hazop.
- After a re-run gives an accepted node a new identity, the old one must be removed in Grasim by hand.
- An accept that lands while a delete is in progress is applied by the next push, without what was typed in Grasim.
- A Grasim admin row written before 28 December 2026 says `admin` until that person signs in again. Until then, with
  `GRASIM_BASE_URL` removed, it counts as an admin, so the last local admin could be removed; `add-admin` restores one.
