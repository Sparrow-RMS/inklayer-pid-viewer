# Grasim connector: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

## Header

**Goal.** With `GRASIM_BASE_URL` set:
- Nodes and worksheets of a linked drawing reach Grasim and stay in step.

Unset: the app behaves as today.

**Architecture.** New package `agent/src/hazop_agent/grasim/`.
- Sign-in is out of scope. The connector asks `accounts.client_for(user_id)` for a client; a stand-in serves it until sign-in is built.
- Phase B adds `sync(study_id, client)`. It compares our data with what was last sent and sends the difference. It runs in a thread after each save, as the person who made the change.

**Tech stack.** Python 3.12, FastAPI, sqlite3, httpx (already a dependency), pytest. No new dependencies.

**Spec.** `docs/superpowers/specs/2026-12-23-grasim-connector-design.md`

**Global constraints**
- Our own sign-in, roles and organisations are not changed. Tokens are never logged.
- Text over 2048 characters, empty design intent, an unknown parameter or guide word, or anything Grasim refuses: **held and listed**, never cut or invented.
- Create and update first, delete last. Rows we did not create are never changed or deleted.
- Placeholder target date is 90 days after the first push. Residual ratings default to the cause's current ratings and are left out while unrated.
- One sync per study at a time. A push failure never fails our own save.
- No test calls the live API. Harness jobs cannot be linked.
- Everything unverified about Grasim lives in `grasim/assumptions.py`. HTTP paths live in `grasim/client.py`.

**Review focus**

| # | Failure mode | Pinned by |
|---|---|---|
| 1 | A held or refused row looks "gone", so its Grasim copy is deleted | `test_a_held_row_already_in_grasim_stays_there`, `test_a_merge_whose_rows_grasim_refuses_does_not_delete_the_old_node` |
| 2 | A create whose answer was lost is repeated, giving duplicates | `test_a_create_whose_answer_was_lost_is_not_repeated` (all 4 kinds) |
| 3 | A delete cascades over rows people added in Grasim, or a rerun/view change wipes nodes | `test_rows_people_added_in_grasim_are_never_deleted`, `test_a_node_that_left_the_breakdown_with_its_worksheet_is_held_not_deleted` |
| 4 | A push is attributed to the wrong person, or fails silently without a token | `test_every_worksheet_change_is_pushed_as_the_person_who_made_it`, `test_without_a_token_the_push_asks_for_sign_in` |

## File structure

```
agent/src/hazop_agent/grasim/
  __init__.py     base_url(), enabled()
  assumptions.py  everything unverified: limits, required fields, key names
  client.py       HTTP calls and errors
  accounts.py     client_for(user): stand-in until sign-in exists
  mapping.py      our nodes and worksheet -> Grasim bodies     (pure)
  sync.py         tables, start(), sync(), triggers, status
  routes.py       /agent/grasim/*
agent/tests/      fake_grasim.py, test_grasim_{accounts,mapping,sync,routes}.py
```

Run everything in `agent/`, after `uv sync` once (this worktree has no `.venv`). End commit messages with the attribution line from the session. Commit only when the user has asked for it.

---

# Phase A: client and token

## A1. Client and assumptions
**Create** `grasim/__init__.py`, `grasim/assumptions.py`, `grasim/client.py`.
**Modify** `tests/conftest.py`: in the `accounts_db` fixture add `monkeypatch.delenv('GRASIM_BASE_URL', raising=False)`.

**`__init__.py`**
- `base_url()` = env `GRASIM_BASE_URL`, stripped, without trailing `/`. Real value: `https://grasim.dev.sparrowehs.com/api`.
- `enabled()` = `bool(base_url())`.

**`assumptions.py`**
```python
TENANT_NAME = 'Grasim'
PLACEHOLDER_DAYS = 90
TEXT_LIMIT = 2048
CLOSED_REVISIONS = {'Published', 'Superseded'}
REFUSED = {400, 404, 409, 413, 415, 422}   # this item was refused; anything else stops the push
PATCH_REQUIRED = {'node': ('nodeNumber', 'description', 'designIntent'), 'deviation': ('deviation',),
                  'cause': ('description',), 'recommendation': ('description', 'targetDate')}
CHILDREN = {'node': 'hazopDeviations', 'deviation': 'hazopCauses', 'cause': 'hazopRecommendations'}
```

**`client.py`**
```python
class GrasimError(Exception): __init__(message, status=None); refused -> status in REFUSED   # status None: no answer
class SignInNeeded(GrasimError)      # status 401, default message SIGN_IN = 'Sign in again to reach Grasim.'
class Client:                        # context manager around one httpx.Client(base_url=..., timeout 30 s, read 120 s)
    __init__(token: Callable[[], str] | None = None, transport=None)   # token() is asked before every call
```

| Method | Call |
|---|---|
| `profile()`, `detail(hazop_id)`, `hazops(page, page_size)` | GET `/profile`, `/hazops/{h}/detail`, `/hazops?Page=&PageSize=` |
| `parameters()` | GET `/hazop/parameters?Page=1&PageSize=1000` -> its `data` |
| `create(ref, kind, parent, body)` | POST, returns the created row. `ref = (hazop_id, revision_id)` |
| `update(ref, kind, parent, item, body)` | PATCH, `Content-Type: application/merge-patch+json` |
| `delete(ref, kind, parent, item)` | DELETE |
| `attach(hazop_id, name, data, mime, category)` | POST `/files` (multipart `file`), then POST `/hazops/{h}/attachments` `[{fileId, category}]`. Returns the first attachment |
| `detach(hazop_id, attachment_id)` | DELETE `/hazops/{h}/attachments`, JSON body `[id]` |

Paths under `/hazops/{h}/revisions/{r}/`: node `nodes`, deviation `nodes/{parent}/deviations`, cause `deviations/{parent}/causes`, recommendation `causes/{parent}/recommendations`.

Errors:
- Any `httpx.HTTPError` -> `GrasimError('Grasim could not be reached. Try again.')`, raised `from None`.
- 401 -> `SignInNeeded`.
- Other >= 300 -> `GrasimError('Grasim answered <status>: <problem errors, detail or title, max 300 chars>', status)`.

Tested through B4 and B5. Commit: `Grasim: API client and the assumptions it rests on`

## A2. Where the Grasim token comes from (stand-in)
Sign-in is not part of this work (see the handoff). **Create** `grasim/accounts.py`:
```python
client_for(user_id) -> Client   # raises SignInNeeded when there is no token
```
For now it returns `Client(token=lambda: os.environ['GRASIM_TOKEN'])` when `GRASIM_TOKEN` is set, else raises `SignInNeeded`.
Comment it: `shortcut: one token from the environment, for testing only; whoever builds sign-in replaces this with the signed-in person's token`.
```python
def test_without_a_token_the_push_asks_for_sign_in(monkeypatch):   # GRASIM_TOKEN unset -> SignInNeeded
```
**Run** `uv run pytest tests/test_grasim_accounts.py -q`. Commit: `Grasim: stand-in for the signed-in person's token`

---

# Phase B: the connector

## B1. Who the current work is for
**Modify** `tenancy.py`, `auth.py`, `run_queue.py`.
```python
current_user_id() -> str | None
bind(tenant_id, user_id=None)          # sets both; still returns the tenant's token
acting_for(tenant_id, user_id=None)    # restores both afterwards
```
- `auth.signed_in`: `tenancy.bind(user['tenant_id'], user['id'])`.
- `run_queue._execute`: `tenancy.acting_for(tenant_id, row['user_id'])`.

**Run** `uv run pytest tests/test_tenants.py tests/test_isolation.py tests/test_run_queue.py -q`. Commit: `Carry the signed-in person with the organisation`

## B2. Recommendation fields the frontend will send
**Modify** `worksheets.py`.
- New columns through `_COLUMNS['hazop_recommendations'].update(...)`, **not** `_SCHEMA`: `target_date TEXT, responsible_user_id INTEGER, residual_severity INTEGER, residual_probability INTEGER`. Also add them to the editable fields in `KINDS['recommendations']`.
- New `RecommendationFields(BaseModel)`, a base of both `RecommendationIn` and `Patch`:
  - `targetDate: Annotated[str, AfterValidator(lambda v: date.fromisoformat(v).isoformat())] | None = None`. It must stay a `str`: proposals are saved with `json.dumps`.
  - `responsibleUserId` >= 1; `residualSeverity` and `residualProbability` 1 to 5; all nullable.
- Move `COLUMN` above `_insert` and add the four camelCase names. Both recommendation inserts use one helper, `_recommendation_values(r)`.
- In `_update`, `nullable` also includes `RecommendationFields.model_fields`.

Tested in B5. **Run** `uv run pytest tests/test_worksheets.py tests/test_worksheet_q4.py -q`. Commit: `Recommendations take a target date, responsible user and residual rating`

## B3. Mapping
**Create** `grasim/mapping.py`, `tests/test_grasim_mapping.py`.
```python
@dataclass
class Row: kind; our_id; parent; label; body: dict | None = None; held: str = ''; soft: frozenset = frozenset()
catalogue(parameters) -> {name.casefold(): (id, {guide word.casefold(): id})}
rows(nodes, tree, known, sent, today) -> list[Row]     # parents first
```
Inputs:
- `nodes`: from `edits.current_document`
- `tree`: `worksheets.get_worksheet(study)`
- `sent`: `{(kind, our_id): body last sent}`
- `parent`: our id of the parent row

| Row | Body |
|---|---|
| node (`nodeUuid`) | `nodeNumber` and `description` from `edits._split_label(label)`; `designIntent` from `hazop.designIntent` |
| deviation | `hazopParameterId`, `hazopGuidewordId` (None if blank), `description` = our text, `isNfh`, `deviation` = our text (key absent when blank) |
| "not credible" deviation: every cause starts with `Not credible:` | `isNfh` True, `description` = the reasons; its causes are not sent |
| cause | `description`; `consequences` as `1. …` lines; `existingSafeguards` as `1.1 …` lines (inner whitespace collapsed); `severity` and `probability` of the consequence with the highest severity x likelihood, both None if none is fully rated |
| recommendation | `description`; `targetDate` = entered, else the one already in `sent`, else today + 90, as `YYYY-MM-DDT00:00:00Z`; residuals = entered, else the cause's rating, key absent if none; `responsibleUserId` if entered; `remarks` |

- `remarks` = `Action by (as typed): <owner>.` and `Placeholder values, not entered by a person: <field names>.` Key absent if both are empty.
- `soft` = the placeholder field names plus `remarks`.
- A recommendation text repeated under one cause is sent once.
- Held reasons, exact:
  - `the node has no lasting identity; run the Workflow again`
  - `the row is not attached to a node`
  - `its node is not in the current breakdown` (unless that node is in `sent`)
  - `Grasim has no parameter "X"`
  - `Grasim has no guide word "X" for Y`
  - `<field> is empty`
  - `<field> is longer than 2048 characters`
- **A held row still emits its child rows.** The sync treats anything missing from this list as deleted.

```python
def test_a_node(): assert row.body == {'nodeNumber': 'N3', 'description': 'HSD receipt', 'designIntent': 'receive HSD'}
def test_consequences_are_numbered_on_one_line_each_and_the_highest_risk_is_sent():  # ratings (5,1), (3,3), (5,None)
    assert c.body == {'description': 'valve closed', 'consequences': '1. pump damage\n2. spill\n3. unrated',
                      'existingSafeguards': '1.1 PAH-1\n1.2 PG-2\n2.1 bund', 'severity': 3, 'probability': 3}
def test_not_credible_sets_the_flag_and_keeps_the_reason():
    assert (d.body['isNfh'], d.body['description'], d.body['deviation']) == (True, 'Not credible: no pump here', 'No flow')
def test_what_grasim_would_refuse_is_held_with_the_reason():   # each reason; 2048 characters pass, 2049 are held
    assert [r.kind for r in rows(tree=[dev(('c', []), parameter='Colour')])] == ['node', 'deviation', 'cause']
def test_recommendation_placeholders_and_entered_values():
    # TODAY 2026-12-23 -> '2027-03-23T00:00:00Z'; a date already in `sent` is kept; all four entered -> no remarks
def test_a_recommendation_repeated_under_several_consequences_is_sent_once_per_cause():
```
**Run** `uv run pytest tests/test_grasim_mapping.py -q`. Commit: `Grasim: map nodes and worksheet rows`

## B4. The sync
**Create** `grasim/sync.py`, `tests/fake_grasim.py`, `tests/test_grasim_sync.py`.

**Tables**, in the organisation's `hazop.sqlite3` (own `_connect()`, like `study_package.py`):
```sql
CREATE TABLE IF NOT EXISTS grasim_studies (
    study_id TEXT PRIMARY KEY, hazop_id INTEGER NOT NULL, hazop_name TEXT NOT NULL DEFAULT '', revision_id INTEGER NOT NULL,
    pushed_by TEXT, last_error TEXT, held TEXT NOT NULL DEFAULT '[]', synced_at TEXT);
CREATE TABLE IF NOT EXISTS grasim_items (
    study_id TEXT NOT NULL, kind TEXT NOT NULL, our_id TEXT NOT NULL, parent_id INTEGER NOT NULL DEFAULT 0,  -- Grasim parent id
    grasim_id INTEGER,       -- NULL: a create whose answer was lost
    payload TEXT NOT NULL,   -- the body last sent, as JSON
    PRIMARY KEY (study_id, kind, our_id, parent_id));
```

**Interface**
```python
KINDS = ('node', 'deviation', 'cause', 'recommendation'); CHILD_OF = dict(zip(KINDS, KINDS[1:]))
sync(study_id, client) -> list[dict]   # held [{kind, id, label, reason}]; raises GrasimError when it must stop
```

**Helpers**
- `_nodes(study_id)` -> `(nodes, complete)` from `edits.current_document`. `complete` is False if a page has no nodes and is `skipped`, or its `diagnostics` has `skipped` or `modelError`.
- `_index(hazopNodes)` -> `{kind: {id: {**fields, '_parent': parent id}}}`, using `CHILDREN`.
- `_Items(conn, study_id)`: `.all` keyed `(kind, our_id, parent_id)`. `.save(...)` and `.drop(item)` commit at once. `.ids(kind)`. `.tree(item)` = the item and all items under it.
- `_foreign(live, items, item)`: True if any row below it in `live` has an id not in `items.ids(kind)`.

**`sync`, in order**
1. Read nodes. `FileNotFoundError` -> return `[]` and delete nothing.
2. Read the tree, then `client.detail(hazop_id)['currentRevisionDetail']`.
3. Revision id differs from the stored one, or its status is in `CLOSED_REVISIONS` -> raise `GrasimError`.
4. Build `mapping.rows` (ask for the parameters only if there are worksheet rows), then:
```python
at = {('node', i['our_id']): i['grasim_id'] for i in items.all.values() if i['kind'] == 'node' and i['grasim_id']}
for row in rows:
    parent = 0 if row.kind == 'node' else at.get((KINDS[KINDS.index(row.kind) - 1], row.parent))
    old = items.all.get((row.kind, row.our_id, parent)); gid = old['grasim_id'] if old else None
    if row.held: hold(row.kind, row.our_id, row.label, row.held)
    elif parent is not None:
        try: gid = _put(client, ref, items, live, row, parent)
        except GrasimError as err:
            if not err.refused: raise
            hold(row.kind, row.our_id, row.label, str(err))
    if gid: at[row.kind, row.our_id] = gid; used.add((row.kind, row.our_id, parent))
    else: waiting.add((row.kind, row.our_id))
_put_files(...); _delete_gone(...)
```

**`_lost` and `_put`**
```python
def _lost(live, items, kind, parent, payload):   # the row a create made although its answer never came
    for gid, row in live[kind].items():
        if (row['_parent'] == parent and gid not in payload['before'] and gid not in items.ids(kind)
                and (row.get('description') or '').strip() == (payload['description'] or '').strip()): return row

def _put(client, ref, items, live, row, parent):
    item, body = items.all.get((row.kind, row.our_id, parent)), row.body
    if item is None or not item['grasim_id']:
        made = _lost(live, items, row.kind, parent, item['payload']) if item else None
        if made: item = items.save(row.kind, row.our_id, parent, made['id'], {})
        else:
            before = [gid for gid, r in live[row.kind].items() if r['_parent'] == parent]
            item = items.save(row.kind, row.our_id, parent, None, {'before': before, 'description': body['description']})
            try: made = client.create(ref, row.kind, parent, {k: v for k, v in body.items() if v is not None and k != 'deviation'})
            except GrasimError as err:
                if err.refused: items.drop(item)
                raise
            # Grasim writes its own deviation text on create; ours follows as an update, below.
            item = items.save(row.kind, row.our_id, parent, made['id'], {**body, **({'deviation': made.get('deviation')} if 'deviation' in body else {})})
            live[row.kind][made['id']] = {**made, '_parent': parent}
    gid, sent = item['grasim_id'], item['payload']
    changed = {k: v for k, v in body.items() if k not in sent or sent[k] != v}
    if not changed: return gid
    now = live[row.kind].get(gid)
    if now is None: raise GrasimError('it was deleted in Grasim', 404)
    # a placeholder never replaces a value someone set in Grasim
    update = {k: v for k, v in changed.items() if k not in row.soft or (now.get(k) or None) == sent.get(k)}
    if update:
        update |= {k: now.get(k) or body.get(k) for k in PATCH_REQUIRED[row.kind] if k not in update}
        client.update(ref, row.kind, parent, gid, update)
    items.save(row.kind, row.our_id, parent, gid, body)
    return gid
```

**`_delete_gone`**: go through `sorted(worksheet items, key=KINDS.index)`, skipping keys in `used` or already dropped. For each item:
1. No `grasim_id`: use `_lost`. If nothing is found, drop the item and go on; otherwise save the id and continue below.
2. `below = list(items.tree(item))`. If any `(kind, our_id)` in it is in `waiting`: skip silently.
3. If any key in `below` is in `used`: hold, "…still has worksheet rows here…".
4. Node and not `complete`: hold, "a page failed in the last run…".
5. `_foreign`: hold, "someone added rows under it in Grasim…".
6. `client.delete`. 404 counts as done, a refusal is held, anything else raises. Then drop every item in `below`.

**`_put_files`** (kind `'file'`, parent 0):
- `'pid'` = `jobs.source_path`, named by the manifest's `fileName`, category `PidDrawing`.
- Each `study_documents` row of this study: category `ReferenceDocument`.
- Attach what has no item and exists on disk. Detach items whose document is gone; never the PID. A refusal is held.
- Leave this comment: `shortcut: an upload whose answer is lost is attached again on Retry; match detail's hazopAttachments if that happens in practice`.

**`fake_grasim.py`**: `FakeGrasim` has the same data methods as `Client`, in memory. Hazop 7, revision 70.
- `rows[kind][id]`, `files`, `calls`, `writes()` (returns and clears the writes), `texts(kind)`, `add(kind, parent, **body)` (a row made by a person).
- `fail[(verb, kind)]` = an error raised before the change, or `LOST` = the change happens once and then `GrasimError` with no status is raised. The detail read is `('get', 'detail')`.
- `create` asserts no None values and no `deviation` key, and sets `deviation='built by Grasim'`. `update` and `delete` assert the parent. `delete` cascades.
- Parameters: Flow (No, More), Pressure (More).

**Test fixture**: write a `step1` artifact with entities a to d at distinct boxes. Publish nodes with `node_identity.assign_node_uuids(JOB, doc, step1=STEP1, publish=lambda d: jobs.write_artifact(JOB, 'step3', d))`, reusing `_node` and `JOB` from `test_edits_and_chat.py`. Without that publish the nodes have no `nodeUuid`.
```python
def test_the_first_push_creates_everything_and_the_second_does_nothing(grasim):
    assert push(grasim) == [] and grasim.writes() == []                 # the second push
    # after PATCH of the cause's text: grasim.writes() == [('update', 'cause')]
def test_a_rerun_with_the_same_nodes_updates_and_never_adds(grasim):
    assert grasim.writes() == [('update', 'node')] and len(grasim.rows['node']) == 2
def test_a_merge_moves_the_rows_before_the_old_node_is_deleted_and_undo_brings_it_back(grasim):
    assert writes.index(('delete', 'node')) == len(writes) - 1 and writes.count(('delete', 'node')) == 1
    # after undo: two nodes, two deviations under two different parents
def test_a_merge_whose_rows_grasim_refuses_does_not_delete_the_old_node(grasim):   # 422 on create deviation
    assert len(grasim.rows['node']) == 2 and len(grasim.rows['deviation']) == 1    # once it works again: 1 and 1
@pytest.mark.parametrize('kind', KINDS)
def test_a_create_whose_answer_was_lost_is_not_repeated(grasim, kind):
    # a node a person made earlier with the same name is not adopted; after the retry there is one row of each kind (3 nodes)
def test_an_outage_stops_the_push_and_the_next_one_continues(grasim):   # 503 on create cause; the retry creates no node
def test_a_held_row_already_in_grasim_stays_there(grasim):              # parameter -> 'Colour': 1 deviation and 1 cause remain
def test_rows_people_added_in_grasim_are_never_deleted(grasim):         # our deviation deleted: held; texts('cause') == ['their cause']
def test_what_someone_corrected_in_grasim_is_not_reset(grasim):         # their consequences text, target date and residual severity survive our edits
def test_a_node_that_left_the_breakdown_with_its_worksheet_is_held_not_deleted(grasim, monkeypatch):   # and complete=False deletes nothing
def test_no_results_or_another_revision_changes_nothing(grasim, monkeypatch):
def test_the_drawing_and_the_study_documents_are_attached_once(grasim): # 413 is held; a deleted document is detached
```
**Run** `uv run pytest tests/test_grasim_sync.py -q`. Commit: `Grasim: push nodes, worksheet rows and files by comparison`

## B5. Triggers, routes, retry
**Create** `grasim/routes.py`, `tests/test_grasim_routes.py`. **Modify** `sync.py`, `server.py`, `worksheets.py`, `chat.py`, `tests/test_run_queue.py`.

**`sync.py` additions**
```python
start(study_id)              # returns at once; never raises; no-op when disabled, unlinked or no current user
resume(tenant_id, user_id)   # start() for studies with pushed_by = user and last_error set
push(study_id, user_id)      # sync() with accounts.client_for(user_id); writes last_error, held, synced_at
study_of(path) -> str | None
after_write(request, user=Depends(signed_in))   # generator dependency
status(study_id) -> dict
```
- **`start`:** first sets `last_error='Not sent yet.'` and `pushed_by`. No row updated means the drawing is unlinked, so stop. That marker is what makes an unfinished push visible after a restart. Then submit `_run` to a module `ThreadPoolExecutor(max_workers=4)`.
- **One push per study:** `_active: {(tenant, study): user who asked again, or None}` under a lock. If the study is already running, record the user and return. `_run` loops, inside `tenancy.acting_for(tenant, user)`, until nobody asked again.
- **`push`:** a `GrasimError`'s text is stored as is. Any other exception is logged and stored as `Something went wrong while sending to Grasim. Retry, or contact Sparrow support.` On error keep the old `held` and `synced_at`.
- **`study_of('/agent/hazop/<what>/<id>/…')`:** `studies` -> the id; the `worksheets.KINDS` -> up through `_deviation_of`; `proposals` and `documents` -> their `study_id`; otherwise or not found -> None.
- **`after_write`:** for enabled, non-GET requests, look the study up **before** `yield` (a DELETE removes the row) and `start` after it. Wrap each side in `acting_for(user['tenant_id'], user['id'])`; do not hold it across the `yield`.

**Where pushes start**
- `server.py`: `Depends(grasim_sync.after_write)` on `worksheets_router` and on `study_package_router`. Take the latter out of the shared loop and keep `writes_need('admin')`.
- `server.pipeline_events`: `await asyncio.to_thread(grasim_sync.start, job_id)` at the end of the `if job_id:` block. This covers fresh runs and replays.
- `worksheets._draft_locked`: the same call after `_generate_locked` returns, outside the node lock, importing `sync` inside the function. It is needed because Generate finishes even if the browser has gone.
- `chat.py`: `merge_nodes`, `rename_node`, `undo_last_edit`, each after success. Bots use the same tools.
- `sync.resume` is called by nobody yet: whoever builds sign-in calls it after a successful login.

**Routes** (router prefix `/agent/grasim`, included with `writes_need('admin', 'member')`; all answer 404 `Grasim is not set up on this server` when disabled)

| Method, path | Body | Response |
|---|---|---|
| GET `/agent/grasim/hazops?page=1&pageSize=50` (max 200) | - | `{count, items: [{id, name, pidNumber, site, department, state, revision}]}`; each comes from `data[].resource` |
| GET `/agent/grasim/studies/{studyId}` | - | status |
| PUT `/agent/grasim/studies/{studyId}/link` | `{hazopId}` | 200 status; the push starts |
| POST `/agent/grasim/studies/{studyId}/sync` | - | 202 status; 409 if unlinked |

Status:
```json
{"linked": true, "state": "unlinked|syncing|synced|failed", "hazop": {"id": 7, "name": "HAZOP-7", "revisionId": 70},
 "error": null, "signInNeeded": false, "held": [{"kind": "deviation", "id": "…", "label": "…", "reason": "…"}], "syncedAt": "…"}
```
Link refusals:
- 404: no such drawing (no manifest).
- 422: harness job.
- 409: already sent to another Hazop, or no working revision.

Grasim failures in GET hazops and PUT link: `SignInNeeded` -> 401 (the viewer already drops the session on a 401), 403 and 404 pass through, anything else -> 502.

**Tests.** Replace `accounts.client_for` with one that records the user id and returns the fake. Replace `sync._pool.submit` with a direct call.
```python
def test_nothing_is_pushed_until_the_drawing_is_linked(fake):          # unlinked -> no calls; link -> synced; other Hazop -> 409, same -> 200
def test_every_worksheet_change_is_pushed_as_the_person_who_made_it(fake):
    assert fake.asked_as == ['test-member']                            # then safeguard, consequence, recommendation fields and delete
    assert (row['targetDate'], row['residualSeverity']) == ('2027-06-30T00:00:00Z', 2)
def test_chat_edits_are_pushed(fake):                                  # rename, merge, undo through the chat tools
def test_a_failure_is_shown_the_save_stays_and_retry_or_sign_in_finishes_it(fake):   # resume by someone else does nothing
def test_a_change_during_a_push_is_pushed_too(fake, monkeypatch):      # push runs twice and sync._active == {}
def test_errors_and_limits(fake, monkeypatch):                         # 401/403/404/502, unknown drawing 404, harness 422, viewer PUT 403 and GET 200, disabled 404
def test_off_or_unlinked_costs_nothing(fake, monkeypatch):
def test_a_document_upload_and_delete_are_pushed(fake):
def test_a_generated_worksheet_and_an_accepted_proposal_are_pushed(fake, monkeypatch):
# test_run_queue.py
async def test_a_run_is_pushed_to_grasim_as_the_person_who_started_it(monkeypatch):
    assert pushed == [(job_id, TEST_TENANT, 'user-1')]
```
**Run** `uv run pytest -q` -> all pass. If only the plant3d join test fails, run it alone.
**Commit** `Grasim: link a drawing, push after every change, retry`

## B6. Docs
**Modify** `docs/handoff-grasim-frontend.md`, `agent/.env.example`, `agent/README.md`, the `server.py` docstring.

`.env.example`:
```
# The client's Grasim API, e.g. https://grasim.dev.sparrowehs.com/api. Set: linked drawings are pushed there. Empty: nothing is pushed.
GRASIM_BASE_URL=
# Testing only, until Grasim sign-in is built: a Grasim access token used for every push.
GRASIM_TOKEN=
```

Handoff doc: replace "The service routes for these do not exist yet." with the route table and status shape above, plus:
- **Recommendation fields:** `targetDate` (`YYYY-MM-DD`), `responsibleUserId`, `residualSeverity`, `residualProbability`.
  - Send them on `POST /agent/hazop/consequences/{id}/recommendations` or `PATCH /agent/hazop/recommendations/{id}`.
  - null clears a field; the worksheet returns them.
  - There is no route yet that lists Grasim users.
- **Linking:** link after the first Workflow run, because the drawing must exist. Poll the status while `state` is `syncing`. Retry is `POST …/sync`. If `signInNeeded`, ask the person to sign in again; the push then continues by itself.

**Commit** `Docs: Grasim setup and the routes for the frontend`

---

## Verify against the live API

| What | Where to fix |
|---|---|
| Whether PATCH needs the "required" fields when they did not change; whether null clears a rating | `PATCH_REQUIRED` |
| Fields a recommendation really requires; whether the owner can be left out | `mapping._recommendation` |
| `detail` returns the full tree down to recommendations | `CHILDREN`, `sync._index` |
| One page of 1000 parameters is allowed; whether names match ours (`NO/LESS` will not match "No") | `client.parameters`, `mapping.catalogue` |
| Status code when the revision is locked or a CAPA is raised | `REFUSED`, `CLOSED_REVISIONS` |
| Duplicate node numbers, when the Hazop already has an N1 | held if refused |

## Where the spec does not fit the code or API, and my call
1. **`payload_hash` is not enough.** Patching a whole row would reset target dates people correct in Grasim. I store the body sent and patch only changed fields.
2. **`grasim_items` needs `parent_id`.** Every URL needs it, and Grasim cannot move a deviation to another node.
3. **"Gone -> DELETE" is unsafe as written.** Switching the reduced view, a failed page, or rows people added in Grasim would cause wrong deletions. Those cases are held and listed.
4. **"The token of whoever made the change"** holds per push, not per row. If A's push failed and B then edits the same drawing, B's token also sends A's changes.
5. **A new Grasim revision** gets new row ids, so sending stops with an error. Following a Hazop into its next revision needs its own design.
6. **`description`:** the mapping page says "label + description", but in Workflow the node description equals the design intent. I send the name only.
7. **`sortOrder` is not sent.** Create does not accept it, and creation order already matches ours.
8. **Repeated recommendations** under one cause are sent once; each copy would raise its own CAPA.

## Answers (user, 2026-12-23)
- Sign-in, roles and the single shared organisation belong to someone else: handoff only.
- Residual rating placeholder is the cause's current rating.
- Wrong Hazop picked: the link route refuses the change as planned; correcting it is in the handoff.

**Skipped:** Entra sign-in, Hazop search, a user list, automatic retry timing. A push waits for the next change, Retry or sign-in.
**Risk:** until sign-in is built, everything in Grasim is recorded as whoever owns `GRASIM_TOKEN`.