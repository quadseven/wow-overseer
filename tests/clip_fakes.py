"""A fake overseer_clip table behind `map_server._connect`, and a real
localhost server over `map_server.Handler`, for the clip tests.

No database: the fake answers the few statements the clip routes send, by the
text of the statement, so a reworded or widened query fails a test instead of
reading as an empty answer.
"""

import contextlib
from datetime import datetime
import http.client
import re
import threading
from http.server import ThreadingHTTPServer
from unittest import mock

import map_server

# The tests' own stub of the driver (see _stub_modules), which raises the real
# library's error classes.
from _stub_modules import PYMYSQL


def clip_row(**over):
    row = {
        "id": 1,
        "kind": "loot",
        "character": "Testchar",
        "stream_path": "cam1",
        "event_key": "loot:1",
        "event_at": None,
        "window_start": None,
        "window_end": None,
        "state": "ready",
        "file_name": "clip-1-loot.mp4",
        "detail": "",
        "created_at": None,
        "updated_at": None,
    }
    row.update(over)
    return row


def fact_row(**over):
    """One row of the shelf's item read, with exactly the columns the real
    statement selects (the fake refuses a row that lacks one and drops one the
    statement does not select, so the test cannot hand the shelf a field the
    query would never return)."""
    row = {
        "event_id": 1,
        "subject_id": 4242,
        "subject_quality": 4,
        "map": 0,
        "zone": 0,
        "first_seen": datetime(2026, 11, 12, 10, 0, 0),
        "displayid": 777,
    }
    row.update(over)
    return row


def _selected(sql):
    """The column names a SELECT statement returns: the alias after AS, else
    the name after the last dot, split on the top level commas."""
    head = sql[len("SELECT ") :]
    depth, start, parts = 0, 0, []
    for i, ch in enumerate(head):
        depth += ch == "("
        depth -= ch == ")"
        if depth:
            continue
        if ch == ",":
            parts.append(head[start:i])
            start = i + 1
        elif head[i : i + 6] == " FROM ":
            parts.append(head[start:i])
            break
    names = []
    for part in parts:
        part = part.strip()
        alias = re.search(r" AS (\w+)$", part)
        names.append(alias.group(1) if alias else part.split(".")[-1].strip("`"))
    return names


def run_row(**over):
    """One row of the shelf's run read (see fact_row)."""
    row = {
        "id": 41,
        "map_id": 0,
        "started_at": datetime(2026, 11, 12, 9, 0, 0),
        "ended_at": datetime(2026, 11, 12, 11, 0, 0),
    }
    row.update(over)
    return row


class FakeLedger:
    """overseer_clip behind `_connect`. Every statement is kept in `asked`.

    `facts` are the rows of the shelf's overseer_event read (fact_row) and
    `runs` those of its overseer_dungeon_run read (run_row), kept apart from
    the ledger rows; `no_runs` answers the run read the way a realm without
    that table does (1146)."""

    def __init__(self, rows=(), facts=(), runs=(), no_runs=False):
        self.rows = [dict(r) for r in rows]
        self.facts = [dict(f) for f in facts]
        self.runs = [dict(r) for r in runs]
        self.no_runs = no_runs
        self.asked = []
        self._answer = []

    def connect(self):
        return self

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def execute(self, sql, params=()):
        params = tuple(params or ())
        self.asked.append((sql, params))
        if "FROM overseer_dungeon_run" in sql:
            if self.no_runs:
                raise PYMYSQL.err.ProgrammingError(1146, "no overseer_dungeon_run")
            names = _selected(sql)
            maps = params[:-1]
            self._answer = [
                {n: r[n] for n in names} for r in self.runs if r["map_id"] in maps
            ]
            return
        if "FROM overseer_event e" in sql:
            names = _selected(sql)
            self._answer = [
                {n: f[n] for n in names} for f in self.facts if f["event_id"] in params
            ]
            return
        rows = list(self.rows)
        shelf = (
            "ORDER BY event_at DESC, id DESC LIMIT" in sql and "state = 'ready'" in sql
        )
        if "state = 'ready'" in sql:
            rows = [r for r in rows if r["state"] == "ready"]
        if "state IN ('no_view', 'failed')" in sql:
            rows = [r for r in rows if r["state"] in ("no_view", "failed")]
        if "file_name = %s" in sql:
            rows = [r for r in rows if r["file_name"] == params[0]]
        if "event_key IN" in sql:
            rows = [r for r in rows if r["event_key"] in params]
        if "ORDER BY event_at DESC" in sql:
            rows.sort(key=lambda r: r["event_at"], reverse=True)
        if shelf:
            names = _selected(sql)
            rows = [{n: r[n] for n in names} for r in rows]
        self._answer = rows

    def fetchall(self):
        return list(self._answer)

    def fetchone(self):
        return self._answer[0] if self._answer else None


@contextlib.contextmanager
def serving(ledger, clips_dir):
    """The map server's Handler on a localhost port, over `ledger`, reading
    clips from `clips_dir`. Yields a `get(path, headers)` helper."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), map_server.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def get(path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        try:
            conn.request("GET", path, headers=headers or {})
            resp = conn.getresponse()
            return (
                resp.status,
                {k.lower(): v for k, v in resp.getheaders()},
                resp.read(),
            )
        finally:
            conn.close()

    with (
        mock.patch.object(map_server, "_connect", ledger.connect),
        mock.patch.object(map_server, "CLIPS_DIR", clips_dir, create=True),
    ):
        try:
            yield get
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
