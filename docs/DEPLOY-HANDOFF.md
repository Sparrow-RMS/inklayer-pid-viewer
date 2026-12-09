# ai-hazop: deployment handoff (branch `feat/role-based-control-comments`)

Written 2026-12-08 from a read-only look at the dev server and the repo. **Verified** = seen on the server or in
the code. **Not verified** = reasoning only. Nothing here has been deployed yet.

## 0. How to connect to the server

The server is private: it is only reachable over **Netmaker**, and it accepts **SSH keys only** (no passwords).

| Setting | Value |
|---|---|
| Address | `10.1.153.157` (the name `dev.sparrowehs.com` resolves to it, but the IP is more reliable: the name also has an IPv6 record that can time out) |
| Port / user | 22 / `ubuntu` |
| Key | `dev-vm-key.ppk` (WinSCP/PuTTY) or `dev-vm-key.pem` (OpenSSH). Get them from the team; currently in `C:\Users\apoorav\Downloads\server-keys\`. Keep them out of git, chat and OneDrive. |
| Host key (first connection) | ED25519 `SHA256:5O3HblWnDDvwpZVBPbPRbIrcWfFCkVIfzLf0DABZTYs`. If it differs, stop and ask. |

**Steps**
1. Start the Netmaker client and make sure it shows connected. Your mesh address is in `100.81.243.x`.
2. Test the route (ping is blocked, so do not use it):
   `Test-NetConnection 10.1.153.157 -Port 22` should say `TcpTestSucceeded : True`.
3. Connect, one of:
   - **Terminal:** `ssh -i C:\path\to\dev-vm-key.pem ubuntu@10.1.153.157`
   - **WinSCP** (file upload, and Ctrl+T for a console): protocol SFTP, host `10.1.153.157`, port 22, user `ubuntu`,
     Advanced > SSH > Authentication > Private key file = the `.ppk`. The WinSCP console cannot answer prompts, so use
     SSH/PuTTY (WinSCP: Commands > Open in PuTTY) for anything interactive such as `create-admin`.
   - **Scripted WinSCP** (what was used to explore): write a script file and run
     `"C:\Program Files (x86)\WinSCP\WinSCP.com" /ini=nul /script=file.txt`, where the script has
     `open sftp://ubuntu@10.1.153.157/ -hostkey="ssh-ed25519 255 5O3HblWnDDvwpZVBPbPRbIrcWfFCkVIfzLf0DABZTYs" -privatekey="C:\path\dev-vm-key.ppk"`
     then `call <command>` lines. Use a script file, not command-line arguments (PowerShell strips the quotes).
4. `sudo` works without a password for `ubuntu`.

**If it fails**
- *Connection timed out*: Netmaker is not connected, or your peer is not allowed to reach `10.1.x.x`. Ask the Netmaker admin.
- *Permission denied (publickey)*: no key was offered. Pass `-i`, or set the key file in WinSCP.
- *Host key does not match*: do not accept; confirm the fingerprint above with the team.

## 1. What is being deployed

- Branch `feat/role-based-control-comments`, 21 commits ahead of `main`, no merge conflicts. Only the last one
  (`d64f0d9`) is the role/comments work; the other 20 are earlier unmerged work by Sourav and Deepika (Bots + MCP
  servers, drawing library, 3D plant views, survey agent, streaming heartbeat, login page). **All of it goes live**,
  because the agent on the server is from Oct 23.
- **Agent** (Python/FastAPI, `agent/`): sessions (JWT), roles admin/member/viewer enforced on every `/agent` route,
  invite-only signup, `create-admin` CLI, worksheet comment threads.
- **Viewer** (React/Vite, `src/`): real sign-in and team screens, role-aware UI, comments panel.
- The old login screen did no authentication (it accepted any text and stored a name in React state).
  The only protection before was the shared API key.

## 2. How the server is laid out (verified)

| Item | Value |
|---|---|
| Host | Ubuntu 24.04 **aarch64**, `ubuntu@10.1.153.157` (`dev.sparrowehs.com` resolves to it). **SSH key only** (`dev-vm-key.ppk/.pem`), reachable **only over Netmaker**. Passwordless `sudo` works for `ubuntu`. |
| Shared box | About 70 projects. Disk 63 GB free. **Memory: 31 GB total, about 2.5 GB available** (29 GB used). |
| Public site | `https://ai-hazop.dev.sparrowehs.com`, nginx `/etc/nginx/sites-available/ai-hazop.conf` |
| `/api/...` | nginx `proxy_pass http://localhost:4224/;` (prefix stripped) = **Python agent**, `ai-hazop-backend.service`, `uv run hazop-agent serve`, cwd `/var/www/projects/ai-hazop/agent`, user `ubuntu`, `AGENT_PORT=4224` |
| `/agent/...` | `proxy_pass http://localhost:4217/;` = **.NET API** `backend@ai-hazop.service` (not part of this deploy). The names are reversed: public `/api/agent/x` is the Python agent. |
| `/` | static files in `/var/www/projects/ai-hazop/frontend/` (SPA fallback: unknown paths return `index.html` with 200) |
| Data | `/var/www/projects/ai-hazop/data/jobs/` (181 MB, 14 drawings, `hazop.sqlite3`, `chat.sqlite3`). `PIPELINE_JOBS_DIR` is empty, so this is the default. |
| Tools | `uv` 0.8.14 at `/opt/slytherin/uv`, Python 3.12. No git on the server, no CI, no cron: **deploy = upload files, restart.** |
| Server `agent/.env` keys | `OPENAI_API_KEY PIPELINE_PROVIDER PIPELINE_TIMEOUT PIPELINE_JOBS_DIR LANGSMITH_* ANTHROPIC_API_KEY AGENT_API_KEYS AGENT_CORS_ORIGINS AGENT_PORT ANTHROPIC_PIPELINE_MAX_TOKENS`. `AGENT_API_KEYS` and `AGENT_CORS_ORIGINS` are **set**. **Missing: `AGENT_SESSION_SECRET`, `BOTS_SECRET_KEY`.** |
| Deployed code age | agent source uploaded **Oct 23**, `.env` edited Nov 24, front end **Oct 26**. The live agent has no auth, comments or invitation routes. |
| Activity today | `ai-hazop-backend` was last (re)started **Dec 8 09:29 IST**; the .NET `backend/` was updated **09:41**. Someone else is working on this app: check with the team first. |

## 3. Caveats: code

1. **Front end and agent must go live together.** New front end on old agent: `POST /api/agent/auth/login` is 404, nobody
   can sign in. Old front end on new agent: every call is 401 (no session). Deploy the agent first, the front end right after.
2. **Auth model changed.** Every route except health, docs, login, signup and invitation-check needs a signed-in
   user (`Authorization: Bearer <session token>`). `X-API-Key` is the **app key** and is checked in addition.
   There is **no service account**: an integration that calls the agent with only a key now gets 401.
3. **The API key sits in the public JS bundle** (it is baked in at build time), so it is not a secret. Real
   protection is now the user session. The key is still required while `AGENT_API_KEYS` is set on the server.
4. **First admin only via CLI:** `uv run hazop-agent create-admin --email you@x.com` (it prompts for a password,
   so it needs a real terminal: SSH/PuTTY, not the WinSCP console). Until that runs, nobody can sign in. Invitations and
   PATCH can only create `member` or `viewer`.
5. **`AGENT_SESSION_SECRET` is required in practice.** Unset = random secret per process, everyone is signed
   out at every restart.
6. **`BOTS_SECRET_KEY`** (Fernet key) encrypts Bot/MCP credentials. If unset, a key file `.bots-secret.key` is created in the
   jobs dir on first use. **Set it before any Bot credential is saved**: changing it later makes stored credentials
   unreadable (the bots then ask for them again).
7. **New dependencies** (`pyproject.toml`): `pyjwt`, `cryptography`, `httpx`, `langchain-anthropic`,
   `langchain-mcp-adapters`; the lock file grew by 329 lines. ARM (aarch64) wheels and the server's older `uv` 0.8.14
   (the project's build backend is `uv_build 0.10.x`) are **not verified**; the same build backend works there today.
   `README.md` must be uploaded too (it is `readme` in `pyproject.toml`; the build needs it).
8. **Database:** only additive (`CREATE TABLE IF NOT EXISTS`: `users`, `invitations`, `comment_threads`, `comments`,
   `comment_anchors`). No existing `hazop_*` table is altered. A reviewer ran the new code on a database built from the old
   schema: old rows intact. **Not tested on a copy of the real server database.**
9. **Everyone sees everything.** `GET /agent/jobs` lists every drawing folder on the machine; there are no owners.
   Run history is shared, including viewers.
10. **Local runs are not on the server.** The four studies tested locally (`...cca3b9742e1b-h20261201t110608z`,
    `...d6b400884b94-h20261201t105619z`, `drawing-cca3b9742e1b-h20261201t040253z`, `drawing-173fcd949052`) exist only in your
    gitignored `data/`. The server has other studies. Deploying does not move them.
11. **Known low findings from the review (not fixed):** login rate limit is per (email, IP), so behind a proxy on another host an
    attacker can lock out the admin, and spraying across emails is not limited; a password reset does not end existing
    sessions (12 h tokens); deleting a worksheet item silently deletes its comment threads; a 403 on someone else's
    comment shows a generic message; a reply to a thread deleted at that moment gives 500, not 404.
12. **Not run:** the Playwright e2e specs, and 7 `test_parity_js.py` tests (they shell out to `node` against local
    data and fail on this machine). Agent suite otherwise: 437 passed. `tsc` clean; lint has warnings only.

## 4. Caveats: server and deployment

- **Swagger page is broken (separate, after this deploy).** `/api/agent/docs` loads `/agent/openapi.json`, which
  nginx sends to the .NET app, so it says "does not specify a valid version field". The spec works at
  `/api/agent/openapi.json`. Fix: set FastAPI `root_path` to `/api` (via an env var). Not done.
- **Memory is tight (2.5 GB available).** Run `free -m` before `uv sync`. The agent service has no memory cap.
- **A restart kills a running pipeline.** One process, one run at a time. Check `GET /api/agent/health`
  first and deploy when `"busy": false`.
- **Build-time front-end settings:** `VITE_AGENT_URL` must be `https://ai-hazop.dev.sparrowehs.com/api`
  (the app appends `/agent/...`). A build without it calls `/agent/...` on the same host, which is the .NET API (404).
  `VITE_AGENT_API_KEY` must be one of the server's `AGENT_API_KEYS` (it is secret-ish, so take it from whoever
  owns the server `.env`; do not paste it into chat or commit it).
- **Hash-named assets:** users with the old page cached need a hard refresh after the front-end swap.
- **Rollback is cheap.** The DB change is additive and the old code ignores the new tables, so rolling back
  means restoring `src/`, `pyproject.toml`, `uv.lock` and `uv sync` + restart. Restore the database only if you
  need to drop writes made after the deploy.

## 5. Procedure

Run server commands over SSH/PuTTY (key login via Netmaker). `D=/var/www/projects/ai-hazop`.

**0. Pre-flight**
```bash
curl -s https://ai-hazop.dev.sparrowehs.com/api/agent/health      # want "busy": false
free -m | head -2                                                 # note available memory
systemctl is-active ai-hazop-backend.service backend@ai-hazop.service
```
Tell the team you are deploying (someone restarted this service today).

**1. Back up (data and code)**
```bash
D=/var/www/projects/ai-hazop; T=$(date +%Y%m%d-%H%M); B=~/backups/ai-hazop-$T
mkdir -p $B && chmod 700 $B
for f in hazop chat; do
  python3 -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()" \
    $D/data/jobs/$f.sqlite3 $B/$f.sqlite3
done                                                              # online-safe copy (the DB is in WAL mode)
python3 -c "import sqlite3; c=sqlite3.connect('$B/hazop.sqlite3'); print(c.execute('pragma integrity_check').fetchone(), c.execute('select count(*) from hazop_deviations').fetchone())"
cp -a $D/agent/src $B/agent-src; cp -p $D/agent/pyproject.toml $D/agent/uv.lock $D/agent/README.md $D/agent/.env $B/
cp -a $D/frontend $B/frontend
```
Baseline for later: 5977-ua-flowsheet... has 116 deviations, hw037-...-clean-1 has 75, hw037-...-clean has 62.

**2. Upload the agent** (WinSCP, `.ppk` key). Upload to `$D/agent/`: `src/`, `pyproject.toml`, `uv.lock`, `README.md`.
Do **not** upload `.env`, `.venv`, `tests/`, `data/`. For a clean swap: `mv $D/agent/src $D/agent/src.old` first, then upload the new `src/`
(the old files in `src.old` are also your rollback).

**3. Add the two missing settings to the server `agent/.env`** (append; never print or paste values):
```bash
cd $D/agent
printf '\nAGENT_SESSION_SECRET=%s\n' "$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" >> .env
/opt/slytherin/uv run python -c 'from cryptography.fernet import Fernet;print("BOTS_SECRET_KEY="+Fernet.generate_key().decode())' >> .env   # run after step 4 if cryptography is not installed yet
```

**4. Install dependencies with the old service still serving**
```bash
cd $D/agent && /opt/slytherin/uv sync --frozen      # if the lock is rejected by uv 0.8.14: uv sync (it re-locks), or ask before upgrading uv
```
Stop here if it fails: nothing is changed for users yet (the running process keeps its loaded code).

**5. Restart the agent**
```bash
sudo systemctl restart ai-hazop-backend.service
sudo systemctl status ai-hazop-backend.service --no-pager | head -12
journalctl -u ai-hazop-backend.service -n 40 --no-pager
curl -s https://ai-hazop.dev.sparrowehs.com/api/agent/health
curl -s https://ai-hazop.dev.sparrowehs.com/api/agent/openapi.json | python3 -c "import sys,json; print(sorted(p for p in json.load(sys.stdin)['paths'] if 'auth' in p))"
```
Expect `/agent/auth/login` etc. in the list.

**6. Create the first admin** (needs a terminal that can prompt)
```bash
cd $D/agent && /opt/slytherin/uv run hazop-agent create-admin --email <your email>
```

**7. Build and upload the front end** (on your PC, repo root)
```powershell
$env:VITE_AGENT_URL = 'https://ai-hazop.dev.sparrowehs.com/api'
$env:VITE_AGENT_API_KEY = '<one of the server AGENT_API_KEYS>'
npm run build
```
Process environment variables override `.env` files in Vite. Check the bundle: `dist/assets/index-*.js` contains
`https://ai-hazop.dev.sparrowehs.com/api` and no `localhost`. Upload `dist/*` to `$D/frontend.new/`, then on the server:
`cd $D && mv frontend frontend.old && mv frontend.new frontend`.

**8. Verify**
- Open the site in a private window, sign in as the admin, and open a study. The 5977 worksheet still has 116 deviations.
- Add a comment; invite a member from `/team` and sign up with the link.
- A request with no session returns 401: `curl -i https://ai-hazop.dev.sparrowehs.com/api/agent/jobs` (with the app key).
- `journalctl -u ai-hazop-backend.service -f` shows no tracebacks.

**9. Rollback**
```bash
cd $D/agent && rm -rf src && mv src.old src && cp -p ~/backups/ai-hazop-$T/{pyproject.toml,uv.lock} . && /opt/slytherin/uv sync --frozen
sudo systemctl restart ai-hazop-backend.service
cd $D && mv frontend frontend.bad && mv frontend.old frontend
```
Restore `hazop.sqlite3` from the backup only if needed (service stopped first, then copy the file back).

## 6. After the deploy

1. Add `root_path` (env `AGENT_ROOT_PATH=/api`) so `/api/agent/docs` works; add it to `.env.example`.
2. Decide whether to keep `AGENT_API_KEYS` (the user session now protects the API).
3. Fix the low review findings (section 3, item 11).
4. Open the PR; describe it as "includes earlier commits, review `d64f0d9`". GitHub also reports 60 Dependabot alerts on `main`.
5. Decide whether to copy the four local studies to the server (needs a database merge; back up first).
