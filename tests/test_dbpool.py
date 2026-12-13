"""Unit tests for dbpool and hot-loop batching/parallelization in bridge.py."""

from __future__ import annotations

import asyncio
import os
import threading
import time
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import dbpool
    import orders
    import realmread

import director
import protect
import speakgate
import townerrand
import towntrip
import voice


class _FakeCursor:
    def __init__(self, conn: _FakeRawConnection) -> None:
        self._conn = conn
        self.closed = False
        self.lastrowid = 0
        self.rowcount = 1
        self._rows: list[dict] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.closed = True
        return False

    def execute(self, sql: str, params=None) -> int:
        if self._conn.execute_error is not None:
            raise self._conn.execute_error
        self._conn.executed.append((sql, params))
        self._conn.next_rowid += 1
        self.lastrowid = self._conn.next_rowid
        return self.rowcount

    def executemany(self, sql: str, params) -> int:
        self._conn.executed.append((sql, list(params)))
        return len(params)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def close(self) -> None:
        self.closed = True


class _FakeRawConnection:
    def __init__(
        self,
        conn_id: int,
        *,
        ping_error: Exception | None = None,
        execute_error: Exception | None = None,
    ) -> None:
        self.conn_id = conn_id
        self.open = True
        self.closed = False
        self.ping_calls = 0
        self.ping_error = ping_error
        self.execute_error = execute_error
        self.executed: list[tuple[str, object]] = []
        self.next_rowid = 0
        self.begin_calls = 0
        self.commit_calls = 0
        self.rollback_calls = 0

    def begin(self) -> None:
        self.begin_calls += 1

    def commit(self) -> None:
        self.commit_calls += 1

    def rollback(self) -> None:
        self.rollback_calls += 1

    def cursor(self, *args, **kwargs) -> _FakeCursor:
        return _FakeCursor(self)

    def ping(self, reconnect: bool = False) -> None:
        self.ping_calls += 1
        if self.ping_error is not None:
            raise self.ping_error

    def close(self) -> None:
        self.open = False
        self.closed = True

    def __enter__(self) -> _FakeRawConnection:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False


def _fresh_bridge():
    discord = types.ModuleType("discord")
    discord.Client = type("Client", (), {})
    discord.Intents = types.SimpleNamespace(default=lambda: types.SimpleNamespace())
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


class ConnectionPoolTests(unittest.TestCase):
    def tearDown(self) -> None:
        dbpool.reset_pools()

    def test_checkout_return_reuses_connection_in_lifo_order(self) -> None:
        created: list[_FakeRawConnection] = []

        def factory():
            conn = _FakeRawConnection(len(created) + 1)
            created.append(conn)
            return conn

        pool = dbpool.ConnectionPool(factory, max_size=4)
        with pool.acquire() as c1, pool.acquire() as c2:
            id1, id2 = c1.conn_id, c2.conn_id
        self.assertEqual((id1, id2), (1, 2))
        self.assertEqual(len(created), 2)
        self.assertEqual(pool.idle_count, 2)

        # LIFO: c2 was returned last (actually c2 exits first, then c1 exits last)
        with pool.acquire() as c3:
            self.assertEqual(c3.conn_id, 1)
            self.assertEqual(created[0].ping_calls, 1)
        self.assertEqual(len(created), 2)

    def test_context_manager_and_explicit_close_are_idempotent(self) -> None:
        created: list[_FakeRawConnection] = []
        pool = dbpool.ConnectionPool(
            lambda: created.append(_FakeRawConnection(len(created) + 1)) or created[-1],
            max_size=1,
        )

        # Explicit close twice must not double-return or double-release.
        conn = pool.acquire()
        conn.close()
        conn.close()
        self.assertEqual(pool.idle_count, 1)

        # with-block + explicit close inside must also be idempotent.
        with pool.acquire() as wrapped:
            wrapped.close()
        self.assertEqual(pool.idle_count, 1)
        self.assertEqual(len(created), 1)

        # Compatible with orders.MySqlStore and realmread.Session patterns.
        store = orders.MySqlStore(pool.acquire, strict=True)
        row_id = store.insert(
            orders.Order(target="Alden", command="follow", source="test")
        )
        self.assertEqual(row_id, 1)
        self.assertEqual(pool.idle_count, 1)

        session = realmread.Session(pool.acquire)
        session._run("SELECT 1", None)
        session.close()
        self.assertEqual(pool.idle_count, 1)
        self.assertEqual(len(created), 1)

    def test_stale_connection_ping_recovery_and_discard_on_ping_failure(self) -> None:
        created: list[_FakeRawConnection] = []

        def factory():
            conn = _FakeRawConnection(len(created) + 1)
            created.append(conn)
            return conn

        pool = dbpool.ConnectionPool(factory, max_size=2)
        with pool.acquire():
            pass
        # Healthy ping(reconnect=True) reuses connection #1.
        with pool.acquire() as reused:
            self.assertEqual(reused.conn_id, 1)
            self.assertEqual(created[0].ping_calls, 1)

        # Failed ping discards connection #1 and opens connection #2.
        created[0].ping_error = dbpool.pymysql.err.OperationalError(2006, "gone away")
        with pool.acquire() as replacement:
            self.assertEqual(replacement.conn_id, 2)
        self.assertTrue(created[0].closed)
        self.assertEqual(len(created), 2)

    def test_idle_ttl_evicts_expired_connections(self) -> None:
        now = [100.0]
        created: list[_FakeRawConnection] = []

        def factory():
            conn = _FakeRawConnection(len(created) + 1)
            created.append(conn)
            return conn

        pool = dbpool.ConnectionPool(
            factory, max_size=2, idle_seconds=30.0, clock=lambda: now[0]
        )
        with pool.acquire():
            pass
        now[0] = 131.0
        with pool.acquire() as fresh:
            self.assertEqual(fresh.conn_id, 2)
        self.assertTrue(created[0].closed)

    def test_broken_connection_discarded_on_mysql_error_and_closed_socket(self) -> None:
        created: list[_FakeRawConnection] = []

        def factory():
            conn = _FakeRawConnection(len(created) + 1)
            created.append(conn)
            return conn

        pool = dbpool.ConnectionPool(factory, max_size=2)

        # Case 1: MySQLError raised inside `with pool.acquire():`
        with self.assertRaises(dbpool.pymysql.err.OperationalError):
            with pool.acquire():
                raise dbpool.pymysql.err.OperationalError(2013, "lost connection")
        self.assertTrue(created[0].closed)
        self.assertEqual(pool.idle_count, 0)

        # Case 2: MySQLError raised via cursor.execute() + explicit conn.close()
        conn2 = pool.acquire()
        created[1].execute_error = dbpool.pymysql.err.OperationalError(
            2006, "gone away"
        )
        cur = conn2.cursor()
        with self.assertRaises(dbpool.pymysql.err.OperationalError):
            cur.execute("SELECT 1")
        conn2.close()
        self.assertTrue(created[1].closed)
        self.assertEqual(pool.idle_count, 0)

        # Case 3: Closed socket discarded on release.
        with pool.acquire() as conn3:
            created[2].open = False
            self.assertEqual(conn3.conn_id, 3)
        self.assertTrue(created[2].closed)
        self.assertEqual(pool.idle_count, 0)

    def test_bounded_concurrency_under_thread_contention_and_timeout(self) -> None:
        active = 0
        peak = 0
        lock = threading.Lock()
        created = 0

        def factory():
            nonlocal created
            with lock:
                created += 1
                return _FakeRawConnection(created)

        pool = dbpool.ConnectionPool(factory, max_size=3, wait_timeout=2.0)

        def worker():
            nonlocal active, peak
            with pool.acquire():
                with lock:
                    active += 1
                    peak = max(peak, active)
                time.sleep(0.02)
                with lock:
                    active -= 1

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertLessEqual(peak, 3)
        self.assertLessEqual(created, 3)
        self.assertEqual(pool.idle_count, created)

        # Exhaustion raises TimeoutError after wait_timeout.
        tight = dbpool.ConnectionPool(factory, max_size=1, wait_timeout=0.05)
        held = tight.acquire()
        try:
            with self.assertRaises(TimeoutError):
                tight.acquire()
        finally:
            held.close()

    def test_waiter_woken_after_close_all_gets_no_connection(self) -> None:
        created = []

        def factory():
            raw = _FakeRawConnection(len(created) + 1)
            created.append(raw)
            return raw

        pool = dbpool.ConnectionPool(factory, max_size=1, wait_timeout=2.0)
        held = pool.acquire()
        outcome: list = []

        def waiter():
            try:
                outcome.append(pool.acquire())
            except dbpool.pymysql.err.InterfaceError as exc:
                outcome.append(exc)

        thread = threading.Thread(target=waiter)
        thread.start()
        time.sleep(0.05)
        pool.close_all()
        held.close()
        thread.join(timeout=2.0)

        self.assertEqual(len(outcome), 1)
        self.assertIsInstance(outcome[0], dbpool.pymysql.err.InterfaceError)
        self.assertEqual(len(created), 1)

    def test_separate_pools_per_database_and_disable_switch(self) -> None:
        opened: list[str] = []

        def fake_connect(**kwargs):
            opened.append(kwargs["database"])
            return _FakeRawConnection(len(opened))

        env = {
            "MYSQL_HOST": "db.example.internal",
            "MYSQL_ROOT_PASSWORD": "test-password",
            "MYSQL_POOL_ENABLED": "1",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            with (
                mock.patch.object(
                    dbpool.pymysql, "connect", side_effect=fake_connect, create=True
                ),
                mock.patch.object(
                    dbpool.pymysql,
                    "cursors",
                    types.SimpleNamespace(DictCursor=object),
                    create=True,
                ),
            ):
                with dbpool.connect("acore_characters"):
                    pass
                with dbpool.connect("acore_characters"):
                    pass
                with dbpool.connect("acore_playerbots"):
                    pass
                with dbpool.connect("acore_playerbots"):
                    pass
                self.assertEqual(opened, ["acore_characters", "acore_playerbots"])

                # MYSQL_POOL_ENABLED=0 bypasses the pool and opens each time.
                with mock.patch.dict(os.environ, {"MYSQL_POOL_ENABLED": "0"}):
                    with dbpool.connect("acore_characters") as raw1:
                        self.assertIsInstance(raw1, _FakeRawConnection)
                    with dbpool.connect("acore_characters") as raw2:
                        self.assertIsInstance(raw2, _FakeRawConnection)
                self.assertEqual(
                    opened,
                    [
                        "acore_characters",
                        "acore_playerbots",
                        "acore_characters",
                        "acore_characters",
                    ],
                )


class HotLoopBatchingRegressionTests(unittest.TestCase):
    def test_insert_watcher_lines_batches_5_commands_on_one_connection(self) -> None:
        bridge = _fresh_bridge()
        conns: list[_FakeRawConnection] = []

        def fake_connect():
            conn = _FakeRawConnection(len(conns) + 1)
            conns.append(conn)
            return conn

        commands = [
            "appear Alden",
            "gm visible off",
            "modify speed all 3",
            "appear Bramble",
            "appear Cinder",
        ]
        with mock.patch.object(bridge, "_connect", side_effect=fake_connect):
            ids = bridge._insert_watcher_lines(commands, "watcher:test")

        self.assertEqual(len(conns), 1)
        self.assertEqual(ids, [1, 2, 3, 4, 5])
        self.assertEqual(len(conns[0].executed), 5)
        for (_, params), cmd in zip(conns[0].executed, commands, strict=True):
            self.assertEqual(params, (director.WATCHER_NAME, cmd, "watcher:test"))

    def test_insert_watcher_lines_validates_all_before_writing(self) -> None:
        bridge = _fresh_bridge()
        conns: list[_FakeRawConnection] = []

        def fake_connect():
            conn = _FakeRawConnection(len(conns) + 1)
            conns.append(conn)
            return conn

        commands = ["appear Alden", "gm visible off", "kick Alden"]
        with mock.patch.object(bridge, "_connect", side_effect=fake_connect):
            with self.assertRaises(ValueError):
                bridge._insert_watcher_lines(commands, "watcher:test")

        # Validation ran before opening a connection or writing any rows.
        self.assertEqual(len(conns), 0)

    def test_obey_once_batches_4_members_into_one_thread_hop_and_connection(
        self,
    ) -> None:
        bridge = _fresh_bridge()
        members = ["Alden", "Bramble", "Cinder", "Dusk"]
        decisions = {
            "Alden": voice.Decision(command="co +dps", say="Alden ready."),
            "Bramble": voice.Decision(command="follow", say="Bramble following."),
            "Cinder": voice.Decision(command="stay", say="Cinder holding."),
            "Dusk": voice.Decision(command="attack", say="Dusk charging."),
        }

        conns: list[_FakeRawConnection] = []
        all_sql: list[tuple[str, object]] = []

        class _TrackingConn(_FakeRawConnection):
            def cursor(self, *args, **kwargs):
                cur = super().cursor(*args, **kwargs)
                orig_execute = cur.execute

                def tracked_execute(sql, params=None):
                    all_sql.append((sql, params))
                    return orig_execute(sql, params)

                cur.execute = tracked_execute
                return cur

        def fake_connect():
            conn = _TrackingConn(len(conns) + 1)
            conns.append(conn)
            return conn

        thread_hops: list[str] = []
        real_to_thread = asyncio.to_thread

        async def counting_to_thread(fn, *args, **kwargs):
            thread_hops.append(getattr(fn, "__name__", repr(fn)))
            return await real_to_thread(fn, *args, **kwargs)

        recorded_strategies: list[tuple[str, str]] = []
        gate = speakgate.SpeakGate()

        class _FakeClient:
            _last_overheard_at = 0.0

            async def _answer_as(self, name, directive):
                return decisions[name]

        directive = types.SimpleNamespace(speaker="Operator", text="move out")

        with (
            mock.patch.object(
                bridge.dbpool,
                "connect",
                side_effect=lambda database="acore_characters": fake_connect(),
            ),
            mock.patch.object(bridge, "_authored_lines", return_value=set()),
            mock.patch.object(bridge, "_roster_leads", return_value=set()),
            mock.patch.object(bridge, "_SPEAK_GATE", gate),
            mock.patch.object(bridge.overhear, "hear", return_value=directive),
            mock.patch.object(bridge.overhear, "audience", return_value=list(members)),
            mock.patch.object(
                bridge.bonds, "speaking_order", return_value=list(members)
            ),
            mock.patch.object(
                bridge,
                "_record_strategy",
                side_effect=lambda cmd: recorded_strategies.append(
                    (cmd.target_name, cmd.command)
                ),
            ),
            mock.patch.object(
                bridge.asyncio, "to_thread", side_effect=counting_to_thread
            ),
        ):
            asyncio.run(bridge.Bridge._obey_once(_FakeClient(), []))

        # Only 1 connection checkout and 1 write thread hop for all 4 members (instead of 16).
        self.assertEqual(len(conns), 1)
        self.assertEqual(len(thread_hops), 3)
        self.assertEqual(thread_hops[-1], "_write_answers")
        # Strategy recorded for all 4 commands in speaking order.
        self.assertEqual(
            recorded_strategies,
            [
                ("Alden", "co +dps"),
                ("Bramble", "follow"),
                ("Cinder", "stay"),
                ("Dusk", "attack"),
            ],
        )
        # 16 SQL inserts in exact per-member speaking order: command, thought(command), thought(chat), speak.
        self.assertEqual(len(all_sql), 16)
        for idx, name in enumerate(members):
            base = idx * 4
            cmd_sql, cmd_params = all_sql[base]
            t1_sql, t1_params = all_sql[base + 1]
            t2_sql, t2_params = all_sql[base + 2]
            spk_sql, spk_params = all_sql[base + 3]
            self.assertIn("INSERT INTO overseer_command", cmd_sql)
            self.assertEqual(cmd_params[0], name)
            self.assertEqual(cmd_params[1], decisions[name].command)
            self.assertIn("INSERT INTO overseer_thought", t1_sql)
            self.assertEqual(t1_params, (name, "command", "move out"))
            self.assertIn("INSERT INTO overseer_thought", t2_sql)
            self.assertEqual(t2_params, (name, "chat", decisions[name].say))
            self.assertIn("INSERT INTO overseer_command", spk_sql)
            self.assertEqual(spk_params[0], name)
            self.assertEqual(spk_params[1], decisions[name].say)

    def test_obey_once_respects_speak_gate_and_voice_silent_fallback(self) -> None:
        bridge = _fresh_bridge()
        members = ["Alden", "Bramble"]
        conns: list[_FakeRawConnection] = []

        def fake_connect():
            conn = _FakeRawConnection(len(conns) + 1)
            conns.append(conn)
            return conn

        # Case 1: VOICE_SILENT when nobody answers.
        class _SilentClient:
            _last_overheard_at = 0.0

            async def _answer_as(self, name, directive):
                return None

        directive = types.SimpleNamespace(speaker="Operator", text="regroup")
        gate = speakgate.SpeakGate()
        with (
            mock.patch.object(
                bridge.dbpool,
                "connect",
                side_effect=lambda database="acore_characters": fake_connect(),
            ),
            mock.patch.object(bridge, "_authored_lines", return_value=set()),
            mock.patch.object(bridge, "_roster_leads", return_value=set()),
            mock.patch.object(bridge, "_SPEAK_GATE", gate),
            mock.patch.object(bridge.overhear, "hear", return_value=directive),
            mock.patch.object(bridge.overhear, "audience", return_value=list(members)),
            mock.patch.object(
                bridge.bonds, "speaking_order", return_value=list(members)
            ),
        ):
            asyncio.run(bridge.Bridge._obey_once(_SilentClient(), []))

        self.assertEqual(len(conns), 1)
        self.assertEqual(len(conns[0].executed), 1)
        self.assertEqual(conns[0].executed[0][1][0], "Alden")
        self.assertEqual(conns[0].executed[0][1][1], bridge.VOICE_SILENT)

        # Case 2: _SPEAK_GATE suppresses duplicate speech.
        conns.clear()
        suppressed_gate = mock.MagicMock()
        suppressed_gate.check.return_value = "duplicate"
        suppressed_gate.suppressed = {"duplicate": 1}

        class _OneClient:
            _last_overheard_at = 0.0

            async def _answer_as(self, name, directive):
                return voice.Decision(command="follow", say="On it.")

        with (
            mock.patch.object(
                bridge.dbpool,
                "connect",
                side_effect=lambda database="acore_characters": fake_connect(),
            ),
            mock.patch.object(bridge, "_authored_lines", return_value=set()),
            mock.patch.object(bridge, "_roster_leads", return_value=set()),
            mock.patch.object(bridge, "_SPEAK_GATE", suppressed_gate),
            mock.patch.object(bridge.overhear, "hear", return_value=directive),
            mock.patch.object(bridge.overhear, "audience", return_value=["Alden"]),
            mock.patch.object(bridge.bonds, "speaking_order", return_value=["Alden"]),
        ):
            asyncio.run(bridge.Bridge._obey_once(_OneClient(), []))

        # Command + 2 thoughts written, speak suppressed -> 3 statements on 1 connection.
        self.assertEqual(len(conns), 1)
        self.assertEqual(len(conns[0].executed), 3)

    def test_write_randomize_guards_batches_10_guids_on_one_playerbots_connection(
        self,
    ) -> None:
        bridge = _fresh_bridge()
        conns: list[_FakeRawConnection] = []

        def fake_playerbots():
            conn = _FakeRawConnection(len(conns) + 1)
            conns.append(conn)
            return conn

        guids = list(range(1001, 1011))
        now = 1_800_000_000
        with mock.patch.object(
            bridge, "_connect_playerbots", side_effect=fake_playerbots
        ):
            bridge._write_randomize_guards(guids, now)

        self.assertEqual(len(conns), 1)
        self.assertEqual(conns[0].begin_calls, 1)
        self.assertEqual(conns[0].commit_calls, 1)
        self.assertEqual(conns[0].rollback_calls, 0)
        self.assertEqual(len(conns[0].executed), 20)
        for i, guid in enumerate(guids):
            del_sql, del_params = conns[0].executed[i * 2]
            ins_sql, ins_params = conns[0].executed[i * 2 + 1]
            self.assertIn("DELETE FROM playerbots_random_bots", del_sql)
            self.assertEqual(del_params, (guid,))
            self.assertIn("INSERT INTO playerbots_random_bots", ins_sql)
            self.assertEqual(ins_params, (guid, now, protect.PROTECT_HORIZON_SECONDS))

    def test_write_randomize_guards_rolls_back_on_mid_loop_error(self) -> None:
        bridge = _fresh_bridge()
        conn = _FakeRawConnection(1)
        conn.execute_error = dbpool.pymysql.err.OperationalError(1213, "deadlock")

        with mock.patch.object(bridge, "_connect_playerbots", return_value=conn):
            with self.assertRaises(dbpool.pymysql.err.OperationalError):
                bridge._write_randomize_guards([1001, 1002], 1_800_000_000)

        self.assertEqual(conn.begin_calls, 1)
        self.assertEqual(conn.commit_calls, 0)
        self.assertEqual(conn.rollback_calls, 1)

    def test_town_errand_start_gathers_reads_and_reuses_free_slots(self) -> None:
        bridge = _fresh_bridge()
        free_slots_calls = 0
        gather_calls: list[int] = []
        real_gather = asyncio.gather

        async def tracking_gather(*coros, **kwargs):
            gather_calls.append(len(coros))
            return await real_gather(*coros, **kwargs)

        def fake_free_slots(names):
            nonlocal free_slots_calls
            free_slots_calls += 1
            return {n: 10 for n in names}

        class _FakeFamily:
            _claims = None

        names = ["Alden", "Bramble"]
        state = townerrand.State()
        with (
            mock.patch.object(bridge.asyncio, "gather", side_effect=tracking_gather),
            mock.patch.object(bridge, "_fetch_gearup_facts", return_value=[]),
            mock.patch.object(bridge, "_mail_gear_holders", return_value=[]),
            mock.patch.object(bridge, "_fetch_free_slots", side_effect=fake_free_slots),
            mock.patch.object(bridge, "_campaign_waiting", return_value=False),
            mock.patch.object(bridge, "_queue_stall_floor", return_value=0.0),
            mock.patch.object(
                bridge, "_mail_gear_reachable", side_effect=lambda n, m, f: m
            ),
            mock.patch.object(bridge, "_bag_errand_needed", return_value=False),
            mock.patch.object(bridge, "_fetch_town_worn", return_value=[]),
            mock.patch.object(bridge, "_fetch_town_carried", return_value=[]),
            mock.patch.object(bridge, "_fetch_town_spells", return_value=[]),
            mock.patch.object(towntrip, "members_from_rows", return_value=[]),
            mock.patch.object(towntrip, "shop_supply_gaps", return_value=[]),
        ):
            asyncio.run(
                bridge.Bridge._town_errand_start(
                    _FakeFamily(), state, names, "Alden", False, 1000.0, ""
                )
            )

        # Stage 1 gathered 4 reads, Stage 2 gathered 3 reads (reusing free_slots).
        self.assertEqual(gather_calls, [4, 3])
        self.assertEqual(free_slots_calls, 1)


if __name__ == "__main__":
    unittest.main()
