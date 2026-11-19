"""Bots and MCP servers, kept in the worksheet database beside the studies.

Lists (contributes, tools, MCP grants) are JSON columns: they are read and
written whole with their Bot, never queried on their own. Credentials are
encrypted (secrets.py) and never returned; a record says only whether it has one.

The standard HAZOP team is added the first time the table is made, once: a
deleted default stays deleted.
"""
import json
import re
import sqlite3
import uuid
from contextlib import closing

from ..pipeline import jobs
from ..worksheets import db_path
from . import secrets

KINDS = ('built-in', 'remote-ag-ui')
TRANSPORTS = ('streamable_http', 'sse')
# The parts of a HAZOP a Bot can take, in the order a study runs them.
CONTRIBUTIONS = ('nodes', 'causes', 'consequences', 'safeguards', 'recommendations', 'review')

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bots (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
    contributes TEXT NOT NULL DEFAULT '[]', tools TEXT NOT NULL DEFAULT '[]', mcp TEXT NOT NULL DEFAULT '[]',
    endpoint TEXT NOT NULL DEFAULT '', auth BLOB, enabled INTEGER NOT NULL DEFAULT 1, builtin_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mcp_servers (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, transport TEXT NOT NULL DEFAULT 'streamable_http',
    auth BLOB, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bots_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

_RULES = (' Name the tag, line number or C&E row for everything you state, exactly as the tools give it; never invent one. '
          'Write "UNVERIFIED" for a value you cannot find. Keep answers short and in plain text.')
_READ = ['list_nodes', 'show_node', 'node_inventory', 'interlock_table', 'pipe_links', 'study_package', 'read_worksheet']

# The standard team, as a HAZOP is staffed: a chair, and one member per discipline.
DEFAULT_TEAM = [
    {'id': 'hazop-lead', 'name': 'HAZOP Lead', 'title': 'Chair', 'contributes': ['nodes', 'recommendations', 'review'],
     'tools': [*_READ, 'validation_report', 'list_edits', 'merge_nodes', 'rename_node', 'undo_last_edit'],
     'instructions': 'You chair the HAZOP study of this drawing. You fix the nodes (each one operation with one design intent), '
                     'take the team through each node deviation by deviation, settle disagreements by the evidence on the drawing, '
                     'and write a recommendation wherever the safeguards are missing or not enough. You do not rate risk; the '
                     'human team does that with its own matrix.' + _RULES},
    {'id': 'process-engineer', 'name': 'Process Engineer', 'title': 'Process', 'contributes': ['nodes', 'causes'], 'tools': _READ,
     'instructions': 'You are the process engineer. You know the design intent of each node and find the credible causes of each '
                     'deviation: equipment failure, a valve wrongly open or closed, a control loop failing, loss of a utility, '
                     'an upset arriving from upstream or downstream. One cause per item, each naming where it happens.' + _RULES},
    {'id': 'operations', 'name': 'Operations', 'title': 'Operations & maintenance', 'contributes': ['causes', 'review'], 'tools': _READ,
     'instructions': 'You are the operations and maintenance representative. You find the causes that come from how the plant '
                     'is run: operator error, line-up mistakes, start-up, shutdown, draining and maintenance. You check that '
                     'every recommendation could actually be carried out on the plant.' + _RULES},
    {'id': 'psm-expert', 'name': 'PSM Expert', 'title': 'Process safety', 'contributes': ['consequences', 'review'], 'tools': _READ,
     'instructions': 'You are the process safety management specialist. For each cause you judge the process consequences as if '
                     'no safeguard acts: overpressure or rupture, overfill, loss of containment, fire and explosion, pumps running '
                     'dry or dead-headed, off-spec product. Name what is affected and how bad it gets.' + _RULES},
    {'id': 'ehs-expert', 'name': 'EHS Expert', 'title': 'Environment, health & safety', 'contributes': ['consequences', 'review'],
     'tools': _READ,
     'instructions': 'You are the environment, health and safety specialist. For each cause you judge the harm to people on and '
                     'off the site, to the environment (spills, drains, emissions) and what regulations it touches, as if no '
                     'safeguard acts.' + _RULES},
    {'id': 'ic-engineer', 'name': 'I&C Engineer', 'title': 'Instrumentation & control', 'contributes': ['safeguards'], 'tools': _READ,
     'instructions': 'You are the instrumentation and control engineer. For each consequence you list the safeguards the drawing '
                     'and the C&E table really show against it: alarms, trips and interlocks with their final elements, relief '
                     'devices, check valves, stated procedures. Write each as "<tag or C&E row> - <what it does>". Say plainly '
                     'when there is none.' + _RULES},
]


def _connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    _seed(conn)
    return conn


def _seed(conn):
    if conn.execute("SELECT 1 FROM bots_meta WHERE key = 'seeded'").fetchone():
        return
    now = jobs.now_iso()
    for b in DEFAULT_TEAM:
        conn.execute('INSERT OR IGNORE INTO bots (id, name, title, kind, instructions, contributes, tools, builtin_default, created_at, '
                     "updated_at) VALUES (?, ?, ?, 'built-in', ?, ?, ?, 1, ?, ?)",
                     (b['id'], b['name'], b['title'], b['instructions'], json.dumps(b['contributes']), json.dumps(b['tools']), now, now))
    conn.execute("INSERT INTO bots_meta (key, value) VALUES ('seeded', ?)", (now,))
    conn.commit()


def _slug(name, taken):
    base = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'bot'
    slug, n = base, 2
    while slug in taken:
        slug, n = f'{base}-{n}', n + 1
    return slug


def _bot(row, with_secret=False):
    out = {
        'id': row['id'], 'name': row['name'], 'title': row['title'], 'kind': row['kind'], 'instructions': row['instructions'],
        'model': row['model'], 'contributes': json.loads(row['contributes']), 'tools': json.loads(row['tools']),
        'mcp': json.loads(row['mcp']), 'endpoint': row['endpoint'], 'enabled': bool(row['enabled']),
        'isDefault': bool(row['builtin_default']), 'hasAuthorization': row['auth'] is not None,
        'createdAt': row['created_at'], 'updatedAt': row['updated_at'],
    }
    if with_secret:
        out['authorization'] = secrets.decrypt(row['auth'])
    return out


def _server(row, with_secret=False):
    out = {'id': row['id'], 'name': row['name'], 'url': row['url'], 'transport': row['transport'],
           'hasAuthorization': row['auth'] is not None, 'createdAt': row['created_at'], 'updatedAt': row['updated_at']}
    if with_secret:
        out['authorization'] = secrets.decrypt(row['auth'])
    return out


def list_bots():
    with closing(_connect()) as conn:
        return [_bot(r) for r in conn.execute('SELECT * FROM bots ORDER BY builtin_default DESC, created_at, rowid')]


def get_bot(bot_id, with_secret=False):
    with closing(_connect()) as conn:
        row = conn.execute('SELECT * FROM bots WHERE id = ?', (bot_id,)).fetchone()
    if not row:
        raise KeyError(bot_id)
    return _bot(row, with_secret)


def _auth_value(value):
    """None keeps the stored credential (the caller did not send one); '' clears it."""
    return secrets.encrypt(value) if value else None


def create_bot(fields):
    now = jobs.now_iso()
    with closing(_connect()) as conn:
        taken = {r['id'] for r in conn.execute('SELECT id FROM bots')}
        bot_id = _slug(fields['name'], taken)
        conn.execute('INSERT INTO bots (id, name, title, kind, instructions, model, contributes, tools, mcp, endpoint, auth, enabled, '
                     'created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                     (bot_id, fields['name'], fields['title'], fields['kind'], fields['instructions'], fields['model'],
                      json.dumps(fields['contributes']), json.dumps(fields['tools']), json.dumps(fields['mcp']), fields['endpoint'],
                      _auth_value(fields.get('authorization')), int(fields['enabled']), now, now))
        conn.commit()
    return get_bot(bot_id)


_BOT_COLUMNS = {'name': 'name', 'title': 'title', 'kind': 'kind', 'instructions': 'instructions', 'model': 'model',
                'endpoint': 'endpoint', 'enabled': 'enabled', 'contributes': 'contributes', 'tools': 'tools', 'mcp': 'mcp'}


def update_bot(bot_id, patch):
    get_bot(bot_id)
    sets, args = [], []
    for key, column in _BOT_COLUMNS.items():
        if key in patch:
            value = patch[key]
            sets.append(f'{column} = ?')
            args.append(json.dumps(value) if isinstance(value, list) else int(value) if isinstance(value, bool) else value)
    if 'authorization' in patch and patch['authorization'] is not None:
        sets.append('auth = ?')
        args.append(_auth_value(patch['authorization']))
    with closing(_connect()) as conn:
        conn.execute(f"UPDATE bots SET {', '.join([*sets, 'updated_at = ?'])} WHERE id = ?", [*args, jobs.now_iso(), bot_id])
        conn.commit()
    return get_bot(bot_id)


def delete_bot(bot_id):
    get_bot(bot_id)
    with closing(_connect()) as conn:
        conn.execute('DELETE FROM bots WHERE id = ?', (bot_id,))
        conn.commit()


def list_servers():
    with closing(_connect()) as conn:
        return [_server(r) for r in conn.execute('SELECT * FROM mcp_servers ORDER BY created_at, rowid')]


def get_server(server_id, with_secret=False):
    with closing(_connect()) as conn:
        row = conn.execute('SELECT * FROM mcp_servers WHERE id = ?', (server_id,)).fetchone()
    if not row:
        raise KeyError(server_id)
    return _server(row, with_secret)


def create_server(fields):
    now = jobs.now_iso()
    server_id = uuid.uuid4().hex[:12]
    with closing(_connect()) as conn:
        conn.execute('INSERT INTO mcp_servers (id, name, url, transport, auth, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                     (server_id, fields['name'], fields['url'], fields['transport'], _auth_value(fields.get('authorization')), now, now))
        conn.commit()
    return get_server(server_id)


def update_server(server_id, patch):
    get_server(server_id)
    sets, args = [], []
    for key in ('name', 'url', 'transport'):
        if key in patch:
            sets.append(f'{key} = ?')
            args.append(patch[key])
    if 'authorization' in patch and patch['authorization'] is not None:
        sets.append('auth = ?')
        args.append(_auth_value(patch['authorization']))
    with closing(_connect()) as conn:
        conn.execute(f"UPDATE mcp_servers SET {', '.join([*sets, 'updated_at = ?'])} WHERE id = ?", [*args, jobs.now_iso(), server_id])
        conn.commit()
    return get_server(server_id)


def delete_server(server_id):
    """Removes the server and every Bot's grant of it."""
    get_server(server_id)
    with closing(_connect()) as conn:
        for row in conn.execute('SELECT id, mcp FROM bots').fetchall():
            grants = json.loads(row['mcp'])
            kept = [g for g in grants if g['serverId'] != server_id]
            if len(kept) != len(grants):
                conn.execute('UPDATE bots SET mcp = ?, updated_at = ? WHERE id = ?', (json.dumps(kept), jobs.now_iso(), row['id']))
        conn.execute('DELETE FROM mcp_servers WHERE id = ?', (server_id,))
        conn.commit()
