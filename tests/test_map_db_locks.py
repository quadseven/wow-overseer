"""Cross-replica MySQL advisory locks for map_server decree and spectate recovery.

Two map_server instances sharing one database must not interleave a decree
plan+apply or duplicate a watcher recovery request. Each critical section holds
a MySQL GET_LOCK on one dedicated connection for its whole duration and refuses
with HTTP 503 if the lock cannot be acquired within its timeout.
"""

import io
import json
import logging
import threading
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import decree
    import director
    import map_server

map_server.log.propagate = False
map_server.log.addHandler(logging.NullHandler())

_OPERATOR_ON = mock.patch.dict("os.environ", {"OVERSEER_OPERATOR_ACTIONS": "1"})


def setUpModule():
    _OPERATOR_ON.start()


def tearDownModule():
    _OPERATOR_ON.stop()


class FakeSharedMySQL:
    """In-memory MySQL GET_LOCK / RELEASE_LOCK coordinator shared across connections.

    Each connection owns a distinct session id; releasing requires the owning
    session, and closing a connection drops any lock that session held, matching
    MySQL advisory lock semantics.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._owners = {}  # lock_name -> conn_id
        self._next_id = 1
        self.connections = []

    def connect(self):
        with self._cond:
            cid = self._next_id
            self._next_id += 1
        conn = _FakeLockConn(self, cid)
        self.connections.append(conn)
        return conn

    def acquire(self, cid, name, timeout):
        with self._cond:
            if self._owners.get(name) == cid:
                return 1
            if name not in self._owners:
                self._owners[name] = cid
                return 1
            if timeout <= 0:
                return 0
            # Wait up to `timeout` seconds for the current owner to release.
            deadline = map_server.time.monotonic() + timeout
            while name in self._owners and self._owners[name] != cid:
                remaining = deadline - map_server.time.monotonic()
                if remaining <= 0:
                    return 0
                self._cond.wait(timeout=remaining)
            self._owners[name] = cid
            return 1

    def release(self, cid, name):
        with self._cond:
            if self._owners.get(name) == cid:
                del self._owners[name]
                self._cond.notify_all()
                return 1
            return 0

    def release_all(self, cid):
        with self._cond:
            held = [k for k, v in self._owners.items() if v == cid]
            for k in held:
                del self._owners[k]
            if held:
                self._cond.notify_all()

    def owner(self, name):
        with self._cond:
            return self._owners.get(name)


class _FakeLockCursor:
    def __init__(self, conn):
        self._conn = conn
        self._row = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self._conn.queries.append((sql, params))
        if "GET_LOCK" in sql:
            name, timeout = params
            val = self._conn.db.acquire(self._conn.cid, name, timeout)
            self._row = {"acquired": val}
        elif "RELEASE_LOCK" in sql:
            (name,) = params
            val = self._conn.db.release(self._conn.cid, name)
            self._row = {"released": val}
        else:
            raise AssertionError(f"unexpected SQL in lock connection: {sql!r}")

    def fetchone(self):
        return self._row


class _FakeLockConn:
    def __init__(self, db, cid):
        self.db = db
        self.cid = cid
        self.closed = False
        self.queries = []

    def cursor(self):
        if self.closed:
            raise RuntimeError("cursor called on closed connection")
        return _FakeLockCursor(self)

    def close(self):
        if not self.closed:
            self.closed = True
            self.db.release_all(self.cid)


class _StaticLockConn:
    """Single-connection fake returning a fixed row for GET_LOCK."""

    def __init__(self, row):
        self._row = row
        self.closed = False
        self.queries = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.queries.append((sql, params))

    def fetchone(self):
        return self._row

    def close(self):
        self.closed = True


class FakeHandler(map_server.Handler):
    def __init__(self, path, body):
        raw = json.dumps(body).encode()
        self.path = path
        self.rfile = io.BytesIO(raw)
        self.headers = {
            "Content-Length": str(len(raw)),
            "Content-Type": "application/json",
        }
        self.sent = []

    def _send(self, code, ctype, body):
        self.sent.append((code, ctype, body))

    @property
    def code(self):
        return self.sent[-1][0]

    @property
    def payload(self):
        return json.loads(self.sent[-1][2])


def _roster():
    return [
        {
            "name": name,
            "enabled": 1,
            "lead": 1 if name == "Og" else 0,
            "job": "quest",
            "drive_quest": 0,
            "travel_npc": "",
            "learn_skill": 0,
            "dungeon_runs_wanted": 30,
            "dungeon_runs_done": 0,
        }
        for name in ("Og", "Bork", "Grog", "Grug", "Ugga")
    ]


class MySQLLockPrimitives(unittest.TestCase):
    def test_timeout_below_connect_read_timeout(self):
        # _connect() sets read_timeout=10; GET_LOCK timeout must stay strictly
        # below 10 s so MySQL returns 0 cleanly instead of racing the socket.
        self.assertLess(map_server._DB_LOCK_TIMEOUT_SECONDS, 10)
        self.assertGreater(map_server._DB_LOCK_TIMEOUT_SECONDS, 0)

    def test_keeps_one_connection_open_until_release_on_exit(self):
        db = FakeSharedMySQL()
        observed_closed = []
        observed_owner = []
        with map_server._mysql_lock("wow_map_test", timeout=1, connect=db.connect):
            self.assertEqual(len(db.connections), 1)
            observed_closed.append(db.connections[0].closed)
            observed_owner.append(db.owner("wow_map_test"))
        self.assertEqual(observed_closed, [False])
        self.assertEqual(observed_owner, [1])
        self.assertTrue(db.connections[0].closed)
        self.assertIsNone(db.owner("wow_map_test"))
        self.assertEqual(
            [sql for sql, _ in db.connections[0].queries],
            ["SELECT GET_LOCK(%s, %s) AS acquired", "SELECT RELEASE_LOCK(%s)"],
        )

    def test_releases_and_closes_when_body_raises(self):
        db = FakeSharedMySQL()
        with self.assertRaises(RuntimeError):
            with map_server._mysql_lock("wow_map_test", timeout=1, connect=db.connect):
                raise RuntimeError("boom")
        self.assertTrue(db.connections[0].closed)
        self.assertIsNone(db.owner("wow_map_test"))
        self.assertEqual(len(db.connections[0].queries), 2)

    def test_refuses_without_entering_or_releasing_on_zero_none_or_missing_row(self):
        for bad_row in ({"acquired": 0}, {"acquired": None}, None):
            conn = _StaticLockConn(bad_row)
            entered = False
            with self.assertRaises(map_server.LockNotAcquiredError):
                with map_server._mysql_lock(
                    "wow_map_test", timeout=1, connect=lambda c=conn: c
                ):
                    entered = True
            self.assertFalse(entered, repr(bad_row))
            self.assertTrue(conn.closed, repr(bad_row))
            self.assertEqual(
                [sql for sql, _ in conn.queries],
                ["SELECT GET_LOCK(%s, %s) AS acquired"],
            )


class TwoServersOnOneDatabase(unittest.TestCase):
    """Simulate two separate map_server replicas sharing one MySQL database."""

    def test_decree_orders_from_two_replicas_serialize_without_interleaving(self):
        db = FakeSharedMySQL()
        events = []
        a_in_plan = threading.Event()
        release_a = threading.Event()

        def fetch_roster():
            name = threading.current_thread().name
            events.append((name, "plan"))
            if name == "replica-a":
                a_in_plan.set()
                release_a.wait(timeout=5)
            return _roster()

        def apply_order(order):
            events.append((threading.current_thread().name, "apply"))
            return len(order.rows)

        results = {}

        def run_replica(label):
            # Each replica has its own process-local lock; only the shared
            # MySQL advisory lock serializes across replicas.
            h = FakeHandler("/api/decree", {"section": decree.JOB, "mode": "dungeon"})
            with mock.patch.object(map_server, "_DECREE_LOCK", threading.Lock()):
                h.do_POST()
            results[label] = h.code

        with (
            mock.patch.object(map_server, "_connect", side_effect=db.connect),
            mock.patch.object(
                map_server, "_fetch_roster_rows", side_effect=fetch_roster
            ),
            mock.patch.object(map_server, "_apply_order", side_effect=apply_order),
        ):
            t_a = threading.Thread(target=run_replica, args=("a",), name="replica-a")
            t_b = threading.Thread(target=run_replica, args=("b",), name="replica-b")
            t_a.start()
            self.assertTrue(a_in_plan.wait(timeout=5))
            t_b.start()
            # Give replica-b time to enter GET_LOCK and wait on replica-a.
            map_server.time.sleep(0.05)
            self.assertEqual(events, [("replica-a", "plan")])
            release_a.set()
            t_a.join(timeout=5)
            t_b.join(timeout=5)

        self.assertEqual(results, {"a": 200, "b": 200})
        self.assertEqual(
            events,
            [
                ("replica-a", "plan"),
                ("replica-a", "apply"),
                ("replica-b", "plan"),
                ("replica-b", "apply"),
            ],
        )
        self.assertIsNone(db.owner(map_server._DECREE_DB_LOCK))

    def test_decree_returns_503_and_never_plans_when_other_replica_holds_lock(self):
        db = FakeSharedMySQL()
        holder = db.connect()
        self.assertEqual(db.acquire(holder.cid, map_server._DECREE_DB_LOCK, 0), 1)
        try:
            h = FakeHandler("/api/decree", {"section": decree.JOB, "mode": "dungeon"})
            with (
                mock.patch.object(map_server, "_connect", side_effect=db.connect),
                mock.patch.object(map_server, "_DB_LOCK_TIMEOUT_SECONDS", 0),
                mock.patch.object(map_server, "_fetch_roster_rows") as fetch_mock,
                mock.patch.object(map_server, "_apply_order") as apply_mock,
            ):
                h.do_POST()
            self.assertEqual(h.code, 503)
            self.assertEqual(h.payload, {"error": "order busy, retry"})
            fetch_mock.assert_not_called()
            apply_mock.assert_not_called()
        finally:
            holder.close()

    def test_spectate_recover_from_two_replicas_queues_once_and_coalesces_second(self):
        db = FakeSharedMySQL()
        stream_rows = []
        a_in_read = threading.Event()
        release_a = threading.Event()
        queued_calls = []

        def fetch_streams():
            if threading.current_thread().name == "replica-a":
                a_in_read.set()
                release_a.wait(timeout=5)
            return list(stream_rows)

        def request_stream(name, mode):
            queued_calls.append((threading.current_thread().name, name, mode))
            stream_rows.append(
                {
                    "character": name,
                    "mode": mode,
                    "state": "requested",
                    "requested_seconds": 1000.0,
                }
            )

        results = {}

        def run_replica(label):
            h = FakeHandler("/api/spectate", {"recover": True})
            with mock.patch.object(
                map_server, "_SPECTATE_RECOVER_LOCK", threading.Lock()
            ):
                h._spectate_post()
            results[label] = (h.code, h.payload["queued"])

        with (
            mock.patch.object(map_server, "_connect", side_effect=db.connect),
            mock.patch.object(map_server, "_fetch_streams", side_effect=fetch_streams),
            mock.patch.object(
                map_server, "_request_stream", side_effect=request_stream
            ),
            mock.patch.object(map_server.time, "time", return_value=1000.0),
        ):
            t_a = threading.Thread(target=run_replica, args=("a",), name="replica-a")
            t_b = threading.Thread(target=run_replica, args=("b",), name="replica-b")
            t_a.start()
            self.assertTrue(a_in_read.wait(timeout=5))
            t_b.start()
            map_server.time.sleep(0.05)
            release_a.set()
            t_a.join(timeout=5)
            t_b.join(timeout=5)

        self.assertEqual(results, {"a": (200, True), "b": (200, False)})
        self.assertEqual(
            queued_calls, [("replica-a", director.WATCHER_NAME, map_server.stream.CAM)]
        )
        self.assertIsNone(db.owner(map_server._SPECTATE_RECOVER_DB_LOCK))

    def test_spectate_recover_returns_503_when_other_replica_holds_lock(self):
        db = FakeSharedMySQL()
        holder = db.connect()
        self.assertEqual(
            db.acquire(holder.cid, map_server._SPECTATE_RECOVER_DB_LOCK, 0), 1
        )
        try:
            h = FakeHandler("/api/spectate", {"recover": True})
            with (
                mock.patch.object(map_server, "_connect", side_effect=db.connect),
                mock.patch.object(map_server, "_DB_LOCK_TIMEOUT_SECONDS", 0),
                mock.patch.object(map_server, "_fetch_streams") as fetch_mock,
                mock.patch.object(map_server, "_request_stream") as req_mock,
            ):
                h._spectate_post()
            self.assertEqual(h.code, 503)
            self.assertEqual(h.payload, {"error": "recovery busy, retry"})
            fetch_mock.assert_not_called()
            req_mock.assert_not_called()
        finally:
            holder.close()


class BackgroundTimersOnOneDatabase(unittest.TestCase):
    """Two replicas ticking or starting together must not double-sweep or double-delete."""

    def test_stream_sweep_only_holder_runs_when_two_replicas_tick_together(self):
        db = FakeSharedMySQL()
        a_in_sweep = threading.Event()
        release_a = threading.Event()
        fetch_callers = []
        expire_callers = []

        def fetch_streams():
            name = threading.current_thread().name
            fetch_callers.append(name)
            if name == "replica-a":
                a_in_sweep.set()
                release_a.wait(timeout=5)
            return [{"character": "Grug", "last_seen_seconds": 0.0, "state": "live"}]

        def stream_expire(rows, now):
            expire_callers.append(threading.current_thread().name)
            return ["Grug"]

        results = {}

        def run_sweep(label):
            results[label] = map_server.sweep_quiet_streams(clock=lambda: 10_000.0)

        with (
            mock.patch.object(map_server, "_connect", side_effect=db.connect),
            mock.patch.object(map_server, "_fetch_streams", side_effect=fetch_streams),
            mock.patch.object(map_server, "stream_expire", side_effect=stream_expire),
        ):
            t_a = threading.Thread(target=run_sweep, args=("a",), name="replica-a")
            t_b = threading.Thread(target=run_sweep, args=("b",), name="replica-b")
            t_a.start()
            self.assertTrue(a_in_sweep.wait(timeout=5))
            # Replica B ticks while Replica A holds the non-blocking lock.
            t_b.start()
            t_b.join(timeout=5)
            self.assertEqual(results["b"], [])
            release_a.set()
            t_a.join(timeout=5)

        self.assertEqual(results, {"a": ["Grug"], "b": []})
        self.assertEqual(fetch_callers, ["replica-a"])
        self.assertEqual(expire_callers, ["replica-a"])
        self.assertIsNone(db.owner(map_server._STREAM_SWEEP_DB_LOCK))

    def test_clip_tick_only_holder_scans_and_deletes_when_two_replicas_start_together(
        self,
    ):
        db = FakeSharedMySQL()
        a_in_scan = threading.Event()
        release_a = threading.Event()
        scan_callers = []
        sweep_callers = []

        def scan_clips():
            name = threading.current_thread().name
            scan_callers.append(name)
            if name == "replica-a":
                a_in_scan.set()
                release_a.wait(timeout=5)
            return {"written": 1, "expired": 0, "timed_out": 0}

        def sweep_clips(*, sweep_partials=True):
            sweep_callers.append(threading.current_thread().name)
            return {"timed_out": 0, "deleted": 1, "partial": 0}

        results = {}

        def run_tick(label):
            results[label] = map_server.clip_tick()

        with (
            mock.patch.object(map_server, "_connect", side_effect=db.connect),
            mock.patch.object(map_server, "scan_clips", side_effect=scan_clips),
            mock.patch.object(map_server, "sweep_clips", side_effect=sweep_clips),
        ):
            t_a = threading.Thread(target=run_tick, args=("a",), name="replica-a")
            t_b = threading.Thread(target=run_tick, args=("b",), name="replica-b")
            t_a.start()
            self.assertTrue(a_in_scan.wait(timeout=5))
            # Replica B starts its clip tick concurrently and must skip cleanly.
            t_b.start()
            t_b.join(timeout=5)
            self.assertEqual(results["b"], {})
            release_a.set()
            t_a.join(timeout=5)

        self.assertEqual(
            results,
            {"a": {"written": 1, "expired": 0, "timed_out": 0}, "b": {}},
        )
        self.assertEqual(scan_callers, ["replica-a"])
        self.assertEqual(sweep_callers, ["replica-a"])
        self.assertIsNone(db.owner(map_server._CLIP_SCAN_DB_LOCK))

    def test_clip_tick_releases_lock_and_still_sweeps_when_scan_raises(self):
        db = FakeSharedMySQL()
        swept = []

        def sweep_clips(*, sweep_partials=True):
            swept.append(db.owner(map_server._CLIP_SCAN_DB_LOCK))
            return {"timed_out": 0, "deleted": 0, "partial": 0}

        with (
            mock.patch.object(map_server, "_connect", side_effect=db.connect),
            mock.patch.object(
                map_server, "scan_clips", side_effect=RuntimeError("boom")
            ),
            mock.patch.object(map_server, "sweep_clips", side_effect=sweep_clips),
        ):
            with self.assertRaises(RuntimeError):
                map_server.clip_tick()

        self.assertEqual(swept, [1])
        self.assertIsNone(db.owner(map_server._CLIP_SCAN_DB_LOCK))
        self.assertTrue(db.connections[0].closed)

    def test_clip_tick_sweeps_partial_uploads_when_database_is_down(self):
        calls = []

        def sweep_partials(root):
            calls.append(root)
            return 2

        with (
            mock.patch.object(
                map_server, "_connect", side_effect=RuntimeError("db down")
            ),
            mock.patch.object(map_server, "_clips_root", return_value="/clips"),
            mock.patch.object(
                map_server.clipcutter, "sweep_partials", side_effect=sweep_partials
            ),
            self.assertLogs(map_server.log, level="INFO") as seen,
            self.assertRaises(RuntimeError),
        ):
            map_server.clip_tick()

        self.assertEqual(calls, ["/clips"])
        self.assertEqual(
            [r.getMessage() for r in seen.records],
            [
                "clip sweep after a failed scan: timed out 0, files deleted 0, "
                "partial uploads removed 2"
            ],
        )

    def test_mysql_lock_logs_warning_when_get_lock_returns_null(self):
        conn = _StaticLockConn({"acquired": None})
        with (
            self.assertLogs(map_server.log, level="WARNING") as seen,
            self.assertRaises(map_server.LockNotAcquiredError),
        ):
            with map_server._mysql_lock(
                "wow_map_clip_scan", timeout=0, connect=lambda: conn
            ):
                pass
        self.assertTrue(
            any("wow_map_clip_scan" in r.getMessage() for r in seen.records),
            [r.getMessage() for r in seen.records],
        )


if __name__ == "__main__":
    unittest.main()
