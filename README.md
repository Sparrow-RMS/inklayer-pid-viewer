# InkLayer P&ID Viewer

A P&ID review app for HAZOP studies. Open a P&ID PDF in the viewer, run the
agent to divide it into HAZOP nodes (painted on the drawing as whole pipe
runs), review and edit the nodes (by hand or through the chat assistant), and
draft each node's HAZOP worksheet: deviations, causes, consequences,
safeguards and recommendations.

The viewer is built on [inklayer-react](https://github.com/Laomai-codefee/inklayer-react).
The full manual (architecture, API, pipeline, node rules, worksheets, chat,
storage, debugging) is the project's documentation manual.

## Layout

```
inklayer-pid-viewer/
├── src/       React + Vite viewer: PDF, painted nodes, node cards, worksheet, study package, chat
├── agent/     Python agent server (FastAPI + LangGraph): the pipeline, worksheets, study package, chat
└── data/      Created on first run (not in git): accounts.sqlite3, and one folder per organisation
               (data/jobs/tenants/<id>/) with its drawings' results, worksheets, chats and study packages
```

## Running it

In two terminals:

```bash
cd agent
cp .env.example .env    # then set OPENAI_API_KEY
uv sync
uv run hazop-agent serve   # http://127.0.0.1:4002 (AGENT_PORT in .env changes it)
```

```bash
npm install             # from the repo root
npm run dev             # http://localhost:5173
```

Vite forwards `/agent/*` to the agent server. Restart the agent server after
changing any Python code: it keeps the code it started with.

## Organisations, sign-in, roles and comments

The app serves several client organisations from one deployment. Every user
belongs to exactly one organisation, and an email belongs to one user only.
Only platform operators (Sparrow's sales and ops team) create organisations, in
the **operator console** at `/operator` or from the agent's command line; nobody can
create one from the client app. Admins see and manage only their own organisation's people.

### Operator console (`/operator`)

A separate sign-in for operators (not a user account: a user's password and session
don't open it, and an operator's session doesn't open the app). Operators can:

- create an organisation (name, first admin's email, optional seats, contract end, region).
  The first admin gets a **single-use invite link** (7 days) and picks their own password,
  so operators never handle client passwords. The link is shown once: copy it then.
- make another admin invite link for an organisation, or a fresh one if the first expired
  (the older link for that email stops working).
- change seats and the contract end date (empty means no limit / no end).
- set how many **HAZOP pipeline runs** the organisation may make in its contract, in all
  (when creating it, or later under *Seats, runs and contract*; empty means no limit). Only
  fresh runs that produce the drawing's nodes count: opening a drawing it has already run is
  free and always allowed, and a run that fails gives its slot back (a run in progress holds
  one, so two can't take the last). At the limit, new runs are refused with "your organisation has used all the HAZOP
  pipeline runs in its contract" (the client never sees the numbers). To sell more runs,
  raise the limit. The list shows runs used against the limit.
- suspend an organisation (its users are signed out at once; nothing is deleted) and reactivate it.
- manage an organisation's **API keys**. By default every organisation uses the shared app
  key (`AGENT_API_KEYS`, carried by the viewer build). An operator can make keys of its own
  (`inkl_...`, shown once, kept only as a hash; for its integrations or an app built just for
  it), revoke them, and switch the shared key off for it once it has one: its users then
  need one of its own keys, and the shared viewer stops working for them. A key of its own
  works only with that organisation's users.

Every operator action is recorded, with who did it, in `operator_events` in `accounts.sqlite3`.
Operator accounts themselves are still made from the command line (below).

### Billing (`/operator/billing`)

What each organisation's AI use costs Sparrow, per month (UTC): cost in US dollars, model calls,
drawings run, tokens, and the split by feature (HAZOP pipeline, worksheet drafts, chat, 3D view,
3D nodes, survey). The clock icon on a row shows that organisation's last six months and the
models its cost went to; **CSV** downloads the month for invoicing.

Every model call is recorded (`usage_records` in `accounts.sqlite3`) with its organisation,
feature, drawing, tokens and cost at the model's list price when it was made. Claude's prices
are built in; for OpenAI's models (or to change a price) put them in a JSON file and set
`MODEL_PRICES_FILE` in `agent/.env`, in US dollars per million tokens:

```json
{"gpt-6.1-terra": {"input": 1.0, "output": 8.0, "cacheRead": 0.1}}
```

(Example numbers only: use OpenAI's current price list. A price of 0 really means free.)

Calls on a model without a price are still counted, without a cost; the billing page warns
about them. This is the cost to Sparrow, not what a client is charged: plans and invoices are
worked out from it.

Every `/agent` route needs a signed-in user. Roles are enforced on the server:
**Admin** has full control and manages people, **Member** can edit the worksheet
and comment but cannot chat, upload, run HAZOP or save drawing changes,
**Viewer** is read-only (CSV export allowed, no comments).

- From the agent folder (each prompts for a password):
  - `uv run hazop-agent create-operator --email you@sparrow.example`: an operator account,
    which signs in to the operator console. Run it again to reset an operator's password.
  - `uv run hazop-agent create-tenant --name "Acme" --admin-email boss@acme.example --operator you@sparrow.example`:
    an organisation and its first admin. Optional `--seats`, `--region`, `--contract-end YYYY-MM-DD`.
  - `uv run hazop-agent add-admin --tenant "Acme" --email ...`: another admin, or reset an admin's password.
  - `uv run hazop-agent set-tenant-status --tenant "Acme" --status suspended` (or `active`), and `list-tenants`.
- Accounts from before organisations existed are moved, on the agent's first start, into
  the organisation **Sparrow (internal)**, keeping passwords and roles. Everyone signs in again once.
- Bots are switched off for now (parked during the multi-tenant rollout).
- Set `AGENT_SESSION_SECRET` in `agent/.env` (long random string), or sessions
  end on every restart.
- Admins invite people on the Team page (`/team`); the invite link lasts 7 days.
  The invitee signs up from the link, then logs in.
- Worksheet comments are threads anchored to rows or cells, with replies.
  Deleting a row deletes its comment threads.
- Production: `VITE_AGENT_URL` is baked into the build (empty = same-origin
  `/agent`); with a separate backend host also set `AGENT_CORS_ORIGINS`.

## Data

Everything is stored under `data/jobs/` (set `PIPELINE_JOBS_DIR` in `agent/.env` to move it):

```
data/jobs/
├── accounts.sqlite3            organisations, users, invitations, operators (shared)
└── tenants/<organisation id>/  one folder per organisation, nothing shared between them:
    ├── <jobId>/                a drawing's pipeline results, source PDF and 3D view
    ├── hazop.sqlite3           worksheets, comments, study package
    ├── chat.sqlite3            chat threads
    └── studies/                study package files
```

Each organisation only ever reads and writes its own folder: the folder comes from the
signed-in user's organisation, and there is no default. The same drawing uploaded by two
organisations is two separate jobs. On the first start of this version, the data from
before (everything at the top of `data/jobs/` except `accounts.sqlite3`) moves into
**Sparrow (internal)**'s folder; the agent logs what it moved.
Back up `data/` — the worksheets in it are the team's work.

See [`agent/README.md`](agent/README.md) for the pipeline's command line.
