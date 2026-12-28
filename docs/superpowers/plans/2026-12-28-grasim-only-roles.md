# Grasim is the only source of roles when GRASIM_BASE_URL is set

Approved by the user 2026-12-28. Do not commit. `SRC` = `agent/src/hazop_agent`.

Decisions: with `grasim.enabled()`, only Grasim people sign in; the role comes from Grasim's `/profile` answer, never from
`users.role`; with it empty, nothing changes. Admin-only work stays Grasim admins only. Sparrow's operator console keeps its
own email/password sign-in. Our own React UI having no Grasim sign-in is accepted: Grasim users come in through Grasim's app.

Design: keep the role in memory beside the token check (60 s) and put it on the request's user. SQLite stores the constant
`'viewer'` for Grasim people. No schema change.

## Steps
1. `SRC/grasim/accounts.py`, `client.py`, `routes.py`
   - `_checked` holds `(user_id, role, until)`; `remember(token, user_id, role)`; `known(token)` returns `(user_id, role, again)` (fix its default tuple).
   - `client_for`: a non-Grasim id raises `SignInNeeded()`. Delete `_lock`, `_access`, `_forget`, `_renewed`, both env tokens (`GRASIM_TOKEN`, `GRASIM_REFRESH_TOKEN`), unused imports; update the docstring.
   - `client.py`: delete `Client.refresh`, `RENEW_FAILED`, the datetime import.
   - `routes.py` `_ask`: status is `err.status if err.status in (401, 403, 404) else 502`; drop `own`, its comment, the unused import.
2. `SRC/auth.py`
   - `_grasim_sign_in` returns `(user_id, role, fresh)` on cached and fresh paths. INSERT stores `'viewer'`; keep `role = excluded.role` so old admin rows reset.
   - `current_user`: in the final refusal use `(grasim.enabled() or accounts.is_grasim(user_id))`, still inside `claims and (...)`. After `user = dict(row)`: `if claims is None: user['role'] = role`. Never fall back to the stored role.
   - A small dependency raising 403 `'sign in through Grasim'` when `grasim.enabled()`, on `/auth/login`, `/auth/signup`, `/invitations/check` (before the rate limiter).
   - `list_users`, `list_invitations`: `Depends(local_admin)`.
   - `people()`: `'role': None if grasim.enabled() else r['role']`.
   - Update the module and `local_admin` docstrings.
3. `SRC/operators.py`, `src/Operator.tsx`, `src/lib/operatorApi.ts`
   - `invite_admin`: 409 `'people sign in through Grasim; make them an admin there'` when on.
   - `create_tenant`: still creates the organisation, returns `invitation: null`, issues none. `CreateDialog` calls `onClose()` when null.
   - `_tenant_out`: `admins` null when on; UI shows `t.admins ?? 'In Grasim'`. Types: `admins: number | null`, `invitation: AdminInvitation | null`.
4. `SRC/server.py`, `src/lib/authApi.ts`, `src/Portal.tsx`
   - `/agent/health` also returns `'grasim': grasim.enabled()`.
   - `Portal` reads it once on load (default false, failed call false). When true, `/login` and `/signup` render one `AuthShell` notice instead of the forms: "Sign in through Grasim. Open the drawing from your Hazop in Grasim."
   - Nothing else in the UI. Do not wire `canEdit`.
5. `e2e/env.ts`: add `GRASIM_BASE_URL: ''` to `agentEnv`.
6. Tests
   - `agent/tests/test_grasim_sign_in.py` new: `grasim-6` set to `admin` in SQLite still gets viewer on `/auth/me` and 403 on `POST /agent/run`; `grasim-5` stored `viewer` still says admin. A local token issued while Grasim was off gets 401 once on (no call to Grasim) and works again when off. Login, signup, invitation check answer 403 when on.
   - Same file, change: same-email test (local sign-in now refused, local row unchanged); managed-in-Grasim test (both GET lists 403, drop local part); "no admin of ours", "takes no email", "no seats" tests (Grasim sign-ins first, including `tok-cara`, then `delenv('GRASIM_BASE_URL')` for the local part); stopped-token test (drop last local-account 502 line).
   - `test_grasim_accounts.py`: delete refresh and plain-token tests and their server helper; update `remember`/`known` calls; add: a local id raises `SignInNeeded` even with both env tokens set.
   - `test_grasim_routes.py` `test_errors_and_limits`: `SignInNeeded` is now 401.
   - `test_operators.py`: with Grasim on, create returns null invitation, inviting an admin is 409, `admins` null.
   - `test_comments.py`: author role null with Grasim on.
   - `e2e/signup.spec.ts`: health mocked `{grasim: true}`: `/login`, `/signup` show the notice and no password field.
7. Docs: `docs/grasim-auth-and-api.md` (2.2, 2.3, 2.4, 2.6, section 3 "Who", remove 4.5), `docs/handoff-grasim-frontend.md` (env table, "Blocks production" 2, Roles, Authentication, Errors, "Whose account writes"), `docs/grasim-integration-changes.md` ("Local accounts keep working", setup step 1, last-local-admin limit), `agent/README.md` Grasim section, `agent/.env.example` (remove both token settings). Leave older `docs/superpowers` files alone.

Do not edit `agent/.env`.

## Verify
- `agent/`: the five test files above, then `uv run pytest -q`. Root: `npm run build`, `npm run lint`, `npm run test:e2e`.
- No `GRASIM_(REFRESH_)?TOKEN` left in `agent/src` or `agent/.env.example`.
