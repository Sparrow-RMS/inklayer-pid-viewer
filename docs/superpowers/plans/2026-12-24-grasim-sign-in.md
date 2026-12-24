# Grasim sign-in, Owner rights, reopening a drawing (service only)

Paths are under `agent/`. One commit per task, with its tests. `uv run pytest -q` must pass. Never open `agent/.env`. No new dependency, no schema change, no frontend change.

## Design
- Grasim's frontend sends its access token as `Authorization: Bearer`. `auth.current_user` tries our own JWT first; only `jwt.DecodeError` (bad signature, opaque) or `jwt.InvalidAlgorithmError` goes to Grasim, and only when Grasim is configured. Our expired token or an operator token stays a plain 401 and is never sent to Grasim.
- Verify by `GET /profile`, cached 60 s per SHA-256 of the token. Never just decode.
- User row: id `grasim-<id>`, `password_hash='grasim'` (never verifies), role `admin` if `isAdmin is True` else `viewer`. Owner is never stored; it is checked per drawing on each write.
- Organisation: `meta` key `grasim_org:<org id>` -> our tenant id, set by CLI `map-grasim-organisation --org-id 1 --tenant "Grasim"`. Unmapped -> 403 naming the id. No matching by name.
- `access.py` unchanged: with `AGENT_API_KEYS` set the proxy must still add `X-API-Key`.

## Task 1: per-person tokens and Grasim calls
- `grasim/client.py`: optional `timeout` on `Client.__init__` (default as today). `owners(hazop_id) -> set[int]`: GET `/resources/{id}/assignments`, params `resourceType=Hazop`, `Filter=workflowRole=Owner`; accept list or `{data:[...]}`; re-check `workflowRole=='Owner'`; skip null `appUser`; return `appUser.id`s. (Verified live: these ids equal `/profile` `id`.)
- `grasim/accounts.py`: `PREFIX='grasim-'`, `is_grasim(user_id)`, `CHECK_SECONDS=60`. Memory only, own lock (not `_lock`): `_checked` digest->(user_id,until); `_tokens` user_id->token; `_owners` (user_id,hazop_id)->until. `known(token)`, `profile(token)` (timeout=10; on SignInNeeded `forget` and re-raise), `remember(token,user_id)->bool` (prune expired; True if the held token changed), `forget(token)`, `owns(user_id,hazop_id)` (positive answers cached only).
- `client_for`: a Grasim person gets a Client reading `_tokens` at each call (SignInNeeded if none, `rejected=forget`), NEVER the env tokens. Others: today's env fallback unchanged.
- `tests/fake_grasim.py`: `owners()`.
- Tests: with env tokens set, `grasim-5` without a token -> SignInNeeded and no request; 401 part-way uses a newer token if any; `owners` both shapes, null appUser, non-Owner row.

## Task 2: sign-in
- `auth._grasim_sign_in(token) -> (user_id, fresh)`: empty/non-ASCII -> 401; cache hit; `SignInNeeded` -> 401 `invalid or expired session`; other `GrasimError` -> 502 with a FIXED text; `id` int not bool else 502; `isActive is True` else 403; `account.organization.id` mapped else 403; upsert in one `BEGIN IMMEDIATE` (tenant_id, email, name from account.firstName/lastName, role, password_hash). If another row holds the email, store `'<user_id>:<email>'` and leave that row untouched.
- `current_user`: the token split above; skip `tid`/revoked checks for Grasim; refuse our own JWT whose `sub` is a Grasim id; keep tenant-open and API-key checks; if `fresh`, call `sync.resume(tenant_id,user_id)` (import inside the function). Token never in the user dict.
- `logout`: Grasim person -> `accounts.forget` and return.
- `local_admin` dependency (admin and not Grasim, else 403 `accounts are managed in Grasim`) on POST/DELETE invitations and PATCH/DELETE users.
- `map_grasim_organisation(org_id, tenant_name)` using `_tenant_by_name`; `cli.py` command in `_ACCOUNT_COMMANDS`, parser, docstring.
- `sync.resume` logs and swallows its own errors.
- `grasim/routes._ask`: SignInNeeded -> 401 for a Grasim person, 502 for a local account.
- Tests (`tests/test_grasim_sign_in.py`, `httpx.MockTransport` via `accounts.Client`, override `admin_user` like `tests/test_auth.py`, clear module caches): admin/viewer mapping and demotion after cache expiry; one `/profile` call for repeats; rejected token 401; Grasim off -> 401, no call; expired local and operator tokens never sent; outage 502; inactive 403; unmapped org 403; local account with same email unchanged and can log in; mapped tenant sees existing drawings; two orgs isolated; suspended tenant 401; with `AGENT_API_KEYS` Bearer alone 401, with `X-API-Key` 200; failed push resumes on a new token only; token in no file under the data dir, not in `AGENT_OUT_LOG`, not in `caplog`.

## Task 3: Owner may edit only the linked drawing
- `sync.hazop_of(study_id)`; extend `sync.study_of` with notes (via deviation), comment-threads, comments (via thread), `/agent/jobs/{job}/...`.
- `auth.may_edit(user, study_id)`: True for admin/member; Grasim viewer: Grasim on, study linked, `accounts.owns`. SignInNeeded -> 401; Grasim 403/404 -> False; other -> 502. Never grants on error.
- `require` / `writes_need`: role not listed but `'member'` listed -> allow if `may_edit(user, sync.study_of(request.scope['path']))`. Do not change `user['role']`. Run, generate, chat, documents, review send stay admin only.
- `grasim/routes.link`: 403 unless stored role is admin or member. Retry (`/sync`) stays open to the Owner.
- Tests: Owner writes deviations, causes, notes, comments, proposals, review answers, Retry on own drawing; 403 on another and on an unlinked drawing; 403 on run, generate, chat, documents, review send, link; cannot edit another's comment; lost ownership after 60 s; outage 502 and nothing written. `tests/test_roles.py` passes unchanged.

## Task 4: reopen route
- `GET /agent/grasim/hazops/{hazop_id}/drawing` (>=1), signed in. First `_ask(user, c.detail(hazop_id))`; then look up `grasim_studies` in the caller's tenant DB. 200 `{"jobId":..., "canEdit": may_edit}` or `{"jobId": null, "canEdit": false}`.
- Tests in `tests/test_grasim_routes.py`: linked/unlinked; Grasim 403/404 passed through with no job id; other org's link -> null; canEdit for admin, Owner, viewer.

## Task 5: docs
`docs/handoff-grasim-frontend.md`, for the frontend developer: (1) send the current Grasim `access_token` as `Authorization: Bearer` on every `/agent` call (their `getAuthToken()` instead of `inklayer.session`); no dev sign-in; (2) on 401 refresh the Grasim token, retry once; 403/502 are not sign-in problems; (3) pass `hazopId` to `/agent/run`; (4) on opening a Hazop call the new route; if `jobId`, load `/agent/jobs/{id}/source.pdf` and `/nodes` (404 = run not finished); (5) `canEdit` for worksheet controls, admin role for Run/Generate; (6) keep polling during a run with the current token; (7) proxy adds `X-API-Key` when keys are set. Operator step: the mapping command. Replace the old "Sign-in" section; correct lines saying the browser never sends a Grasim token, the roles table, the 502 explanation and "Blocks production" items 1-2. Note: every Grasim user of the organisation can read all its drawings; this depends on Grasim's token login (cookie login would break it). Update the Grasim parts of `README.md`, `.env.example` (env tokens serve local accounts only; empty in production) and docstrings.
