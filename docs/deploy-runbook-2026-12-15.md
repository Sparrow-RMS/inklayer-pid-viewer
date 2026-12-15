# Deploy runbook: feat/harness (multi-tenant + harness) to dev.sparrowehs.com

Written 2026-12-15. Replaces sections 5-6 of `ai-hazop-deploy-handoff.md` (Desktop). Section 0-2 and 4 of that
handoff (how to connect, server layout, build-time settings) still hold.

**Verified** = seen on the server, or run on a copy of the server's real data (rehearsal, 2026-12-15).
**Not verified** = reasoning only. Nothing below has been run on the server yet.

## What the server has today (verified, read-only look)

- The role/comments version from 12-08..12-12: `auth.py`, comments, Bots, a front end from 12-12. No `tenancy.py`,
  no run queue, no harness.
- Data in `/var/www/projects/ai-hazop/data/jobs/`: `hazop.sqlite3` (329 deviations, 4 comments, 2 users, 2 invitations),
  `chat.sqlite3` (+ WAL), 18 drawing folders. No `.bots-secret.key` (no Bot credentials saved).
- `agent/.env` has no `AGENT_SESSION_SECRET` and no `BOTS_SECRET_KEY`. `LANGSMITH_TRACING=true`.
- 31 GB RAM, about 3.7 GB available. `uv` 0.8.14, aarch64.

## What the first start does (verified on a copy of the data)

1. The 2 users and 2 invitations move into `accounts.sqlite3`; an organisation "Sparrow (internal)" is created.
2. Every drawing folder and both databases are **renamed** into `data/jobs/tenants/<id>/`. Only `accounts.sqlite3` and
   `tenants/` stay at the top. Nothing is copied.
3. Result on the copy: 18 drawings, 329 deviations, 4 comments, 3 threads, integrity ok. 5977 = 116 deviations,
   hw037-1 = 75, hw037-clean = 62 (same as the handoff baselines). A second start changes nothing.
4. Everyone is signed out (new session secret).

**The move is one way.** Rolling the code back is not enough: restore the data folder from the backup (step 9).

## Before you start (decisions)

- [ ] Bots: they are ON in the code. Two gaps are open (no two-organisation test; Bot/MCP URLs are not checked against
      internal addresses). Safe for a single organisation; hold them off before onboarding a second one.
- [ ] Harness on Linux: `harness/sandbox.py` has a Linux sandbox. It uses bubblewrap when that can run, otherwise
      **Landlock** (`harness/landlock_exec.py`, kernel feature, no privileges, no AppArmor change). On the server
      (Ubuntu 24.04, kernel 7.0, Landlock ABI 8) bubblewrap is blocked, so Landlock is used; checked there: writes only
      in the run folder, `/home`, `/proc`, `/tmp`, other projects and `.env` unreadable, TCP blocked when offline,
      Unix sockets blocked, API keys not in the environment. `uv sync --frozen` works on aarch64. Not yet run: a full
      harness run on the server (needs `uv` to create the run's `.venv`, and a go-ahead because it costs $2-3).
      Limits vs bubblewrap: UDP is not blocked and the command shares the host's process list.
- [ ] Tell the team: the service is shared and someone restarts it.

## Procedure (server: `ssh ubuntu@10.1.153.157`, `D=/var/www/projects/ai-hazop`)

**0. Pre-flight**
```bash
curl -s https://ai-hazop.dev.sparrowehs.com/api/agent/health     # "busy": false
free -m | head -2; systemctl is-active ai-hazop-backend.service
```

**1. Back up data and code** (the data move is not reversible by code rollback)
```bash
D=/var/www/projects/ai-hazop; T=$(date +%Y%m%d-%H%M); B=~/backups/ai-hazop-$T; mkdir -p $B && chmod 700 $B
sudo systemctl stop ai-hazop-backend.service            # quiet, consistent copy (WAL files included)
cp -a $D/data/jobs $B/jobs                                # about 220 MB
cp -a $D/agent/src $B/agent-src; cp -p $D/agent/{pyproject.toml,uv.lock,README.md,.env} $B/
cp -a $D/frontend $B/frontend
python3 - <<EOF
import sqlite3; c=sqlite3.connect('$B/jobs/hazop.sqlite3'); print(c.execute('pragma integrity_check').fetchone(), c.execute('select count(*) from hazop_deviations').fetchone())
EOF
sudo systemctl start ai-hazop-backend.service            # old code serves again until step 5
```

**2. Upload the agent** (WinSCP, `.ppk`): `agent/src/`, `pyproject.toml`, `uv.lock`, `README.md` to `$D/agent/`.
Not `.env`, `.venv`, `tests/`, `data/`. First: `mv $D/agent/src $D/agent/src.old`.

**3. `.env` additions** (append; never print values)
```bash
cd $D/agent
printf '\nAGENT_SESSION_SECRET=%s\n' "$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" >> .env
printf 'LANGSMITH_TRACING=false\n' >> .env     # edit the existing LANGSMITH_TRACING line instead if you keep traces on
# BOTS_SECRET_KEY after step 4 (needs `cryptography`):
/opt/slytherin/uv run python -c 'from cryptography.fernet import Fernet;print("BOTS_SECRET_KEY="+Fernet.generate_key().decode())' >> .env
```
Optional, with defaults: `PIPELINE_CONCURRENCY`, `PIPELINE_PER_ORG`, `MODEL_PRICES_FILE`, `CHAT_MODEL`, `REVIEW_MODEL`,
`HARNESS_*` (see `.env.example`). Keep `ANTHROPIC_PIPELINE_MAX_TOKENS=128000` (the new code caps larger values).

**4. Install dependencies with the old service still serving**
```bash
free -m | head -2; cd $D/agent && /opt/slytherin/uv sync --frozen
```
If it fails (lock rejected by uv 0.8.14, or `deepagents` has no aarch64 wheel): stop. Nothing has changed for users.

**5. Restart and let it migrate**
```bash
sudo systemctl restart ai-hazop-backend.service
journalctl -u ai-hazop-backend.service -n 60 --no-pager      # expect: moved 2 users..., moved 22 item(s) ... Sparrow (internal)
ls $D/data/jobs; curl -s https://ai-hazop.dev.sparrowehs.com/api/agent/health
```
Expected: top of `data/jobs` is `accounts.sqlite3` and `tenants/` only.

**6. Admin and operator** (needs a real terminal, it prompts for the password)
```bash
cd $D/agent
/opt/slytherin/uv run hazop-agent list-tenants
/opt/slytherin/uv run hazop-agent add-admin --tenant "Sparrow (internal)" --email <you>
/opt/slytherin/uv run hazop-agent create-operator --email <you>     # for the operator console
```
The two migrated accounts keep their old passwords (one is the email `system`, one is `viewer2@sparrow.in`).

**7. Front end** (your PC, repo root; the key comes from the server owner, do not paste it into chat)
```powershell
$env:VITE_AGENT_URL='https://ai-hazop.dev.sparrowehs.com/api'; $env:VITE_AGENT_API_KEY='<one of AGENT_API_KEYS>'
npm run build
```
Check `dist/assets/index-*.js` has the site URL and no `localhost`. Upload `dist/*` to `$D/frontend.new/`, then
`cd $D && mv frontend frontend.old2 && mv frontend.new frontend`. Hard-refresh in browsers.

**8. Verify**
- Private window: sign in, open 5977 (116 deviations), add a comment.
- `curl -i .../api/agent/jobs` with no session: 401.
- `journalctl -u ai-hazop-backend.service -f`: no tracebacks.
- Operator console loads; Team page lists the two migrated accounts.

**9. Rollback** (data AND code)
```bash
sudo systemctl stop ai-hazop-backend.service
cd $D/agent && rm -rf src && mv src.old src && cp -p ~/backups/ai-hazop-$T/{pyproject.toml,uv.lock,.env} . && /opt/slytherin/uv sync --frozen
rm -rf $D/data/jobs && cp -a ~/backups/ai-hazop-$T/jobs $D/data/jobs
cd $D && mv frontend frontend.bad && mv frontend.old2 frontend
sudo systemctl start ai-hazop-backend.service
```
(Writes made after the deploy are lost with the data restore.)

## After
- `AGENT_ROOT_PATH=/api` so `/api/agent/docs` works (still open from the old handoff).
- Fix the Bots gaps, then onboard organisations. Open items from the review: harness cost is not in per-organisation
  billing and bypasses the run limit; one global lock makes organisations wait on each other's harness run.
