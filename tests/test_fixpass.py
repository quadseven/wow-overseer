"""The bridge reads the fix probes, keeps their verdicts and says a bad one once
(#4453). The store's SQL runs over SQLite; the pass runs in the real bridge."""

import asyncio
import json
import re
import sqlite3
import threading
import time
import types
import unittest
from unittest import mock

import fixpass
import fixproof
from fixproof import at_least, at_most
from _stub_modules import PYMYSQL, fresh_import

HOUR = 3600
START = 1_000_000.0


def probe(pr, **changes):
    return fixproof.Probe(
        **{
            "pr": pr,
            "ticket": pr + 1000,
            "what": "stacks sold twice",
            "covers": "the sale rung alone",
            "chances": "SELECT id, member, at FROM chance",
            "effects": "SELECT id, member, at FROM effect "
            "WHERE at >= {since} AND at < {until}",
            "expect": at_most(0),
            "hours": 6,
            "before": 30,
            "before_chances": 30,
            **changes,
        }
    )


class Cursor:
    """A MySQL cursor's calls, over SQLite."""

    def __init__(self, db):
        self.cur = db.cursor()

    def execute(self, sql, params=()):
        sql = sql.replace("INSERT IGNORE", "INSERT OR IGNORE").replace("%s", "?")
        self.cur.execute(sql, params)

    def _dict(self, row):
        return dict(zip([c[0] for c in self.cur.description], row, strict=True))

    def fetchall(self):
        return [self._dict(r) for r in self.cur.fetchall()]

    def fetchone(self):
        return self._dict(self.cur.fetchone())


class Realm(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(self.db.close)
        self.db.create_function("UNIX_TIMESTAMP", 1, lambda at: at)
        self.db.executescript(
            "CREATE TABLE overseer_bridge_memo (kind, subject, value, since, expires,"
            " PRIMARY KEY (kind, subject));"
            "CREATE TABLE chance (id, member, at); CREATE TABLE effect (id, member, at);"
        )
        self.cur = Cursor(self.db)

    def add(self, table, *rows):
        self.db.executemany("INSERT INTO %s VALUES (?, ?, ?)" % table, rows)  # noqa: S608 - a fixture's own table name

    def prove(self, one, hours, started=START, commit="aaa"):
        """One probe's part of a pass, `hours` after START: (entry, warned)."""
        now = START + hours * HOUR
        record = fixpass.start(self.cur, [one], started, now)[one.pr]
        found = fixpass.read(self.cur, one, record.live_since, now)
        entry, warn = fixpass.entry(one, record, found, now, commit)
        fixpass.save(self.cur, one, entry, now)
        return entry, warn


class TheClock(Realm):
    def test_a_fix_goes_live_when_a_bridge_first_starts_with_its_probe(self):
        found = fixpass.start(self.cur, [probe(1)], START, START + 60)
        self.assertEqual(found[1].live_since, START)

    def test_a_restart_and_a_later_deploy_keep_it(self):
        fixpass.start(self.cur, [probe(1)], START, START + 60)
        later = START + 40 * HOUR
        found = fixpass.start(self.cur, [probe(1), probe(2)], later, later + 60)
        self.assertEqual(found[1].live_since, START)
        self.assertEqual(found[2].live_since, later)

    def test_saving_a_verdict_keeps_it(self):
        self.prove(probe(1), 1)
        self.prove(probe(1), 9, started=START + 8 * HOUR)
        since, expires = self.db.execute(
            "SELECT since, expires FROM overseer_bridge_memo"
        ).fetchone()
        self.assertEqual(since, START)
        self.assertEqual(expires, START + 9 * HOUR + fixpass.KEEP_SECONDS)

    def test_a_fix_rolled_back_starts_again_when_it_returns(self):
        fixpass.start(self.cur, [probe(1), probe(2)], START, START)
        # The build without fix 1 starts, then a build with it.
        fixpass.start(self.cur, [probe(2)], START + HOUR, START + HOUR)
        back = START + 2 * HOUR
        found = fixpass.start(self.cur, [probe(1), probe(2)], back, back)
        self.assertEqual(found[1].live_since, back)
        self.assertEqual(found[2].live_since, START)

    def test_other_memo_kinds_are_left_alone(self):
        self.db.execute(
            "INSERT INTO overseer_bridge_memo VALUES ('deploy', 'bridge', '{}', 5, 9)"
        )
        fixpass.start(self.cur, [probe(1)], START, START)
        self.assertEqual(
            self.db.execute(
                "SELECT since FROM overseer_bridge_memo WHERE kind = 'deploy'"
            ).fetchall(),
            [(5,)],
        )


class OnePass(Realm):
    def setUp(self):
        super().setUp()
        self.add("chance", *((n, "Amber", START) for n in range(9)))

    def test_no_effect_keeps_the_newest_rows_and_warns_once(self):
        self.add("effect", (7, "Birch", START + 60), (8, "Cedar", START + 90))
        entry, warn = self.prove(probe(1), 6)
        self.assertEqual(entry["verdict"], "NO EFFECT")
        self.assertEqual(
            entry["rows"],
            [
                {"id": 8, "member": "Cedar", "at": START + 90},
                {"id": 7, "member": "Birch", "at": START + 60},
            ],
        )
        self.assertTrue(warn)
        self.assertEqual(self.prove(probe(1), 6.01)[1], False)

    def test_live_then_no_effect_after_a_later_deploy_warns_again(self):
        self.assertEqual(self.prove(probe(1), 6)[0]["verdict"], "LIVE")
        self.add("effect", (7, "Birch", START + 8 * HOUR))
        entry, warn = self.prove(probe(1), 9, started=START + 7 * HOUR, commit="bbb")
        self.assertEqual((entry["verdict"], warn), ("NO EFFECT", True))
        self.assertEqual(entry["commit"], "bbb")
        self.assertEqual(entry["last_live"], START + 6 * HOUR)

    def test_a_fix_that_recovers_and_breaks_again_warns_a_second_time(self):
        self.add("effect", (7, "Birch", START + HOUR))
        said = [self.prove(probe(1), 6)]
        # Eight hours in, the six hour window has left the first fault behind.
        said.append(self.prove(probe(1), 8))
        self.add("effect", (8, "Cedar", START + 9 * HOUR))
        said.append(self.prove(probe(1), 10))
        self.assertEqual(
            [(entry["verdict"], warn) for entry, warn in said],
            [("NO EFFECT", True), ("LIVE", False), ("NO EFFECT", True)],
        )

    def test_a_failed_read_between_two_no_effects_does_not_warn_again(self):
        one = probe(1)
        self.add("effect", (7, "Birch", START + 60))
        self.assertTrue(self.prove(one, 6)[1])
        now = START + 6.1 * HOUR
        record = fixpass.start(self.cur, [one], START, now)[1]
        found = fixpass.unread(START, now, RuntimeError("1267 mix of collations"))
        entry, warn = fixpass.entry(one, record, found, now, "aaa")
        fixpass.save(self.cur, one, entry, now)
        self.assertEqual((entry["verdict"], warn), ("UNREAD", False))
        self.assertIn("1267 mix of collations", entry["why"])
        self.assertEqual(self.prove(one, 6.2)[1], False)

    def test_only_a_no_effect_reads_the_rows(self):
        self.assertEqual(self.prove(probe(1), 6)[0]["rows"], [])

    def test_the_warning_names_the_ticket_the_path_and_the_rows(self):
        self.add("effect", (7, "Birch", 0 + START))
        entry, _ = self.prove(probe(1), 6)
        line = fixpass.warning(entry)
        self.assertNotIn("\n", line)
        # START is 1970-01-12 13:46:40 UTC.
        for part in (
            "#1001",
            "#1 ",
            "NO EFFECT",
            "the sale rung alone",
            "7 Birch 1970-01-12 13:46:40",
        ):
            self.assertIn(part, line)


class Report(Realm):
    """What GET /api/v2/live-proof is built from."""

    def rows(self):
        return self.db.execute(
            "SELECT subject, value, since FROM overseer_bridge_memo"
        ).fetchall()

    def report(self, probes, hours):
        rows = [
            dict(zip(("subject", "value", "since"), r, strict=True))
            for r in self.rows()
        ]
        return fixpass.report(probes, rows, START + hours * HOUR)

    def test_each_verdict_is_listed_with_when_its_fix_went_live(self):
        self.add("chance", (1, "Amber", START))
        self.prove(probe(1, before=30, before_chances=1), 6)
        found = self.report([probe(1)], 6.1)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["verdict"], "LIVE")
        self.assertEqual(found[0]["live_since"], START)
        self.assertEqual(found[0]["ticket"], 1001)
        self.assertEqual((found[0]["chances"], found[0]["effects"]), (1, 0))

    def test_a_verdict_no_pass_has_renewed_is_unread_not_live(self):
        self.add("chance", (1, "Amber", START))
        self.prove(probe(1, before_chances=1), 6)
        found = self.report([probe(1)], 6 + fixpass.STALE_SECONDS / HOUR + 0.1)
        self.assertEqual(found[0]["verdict"], "UNREAD")
        self.assertIn("LIVE", found[0]["why"])

    def test_a_probe_no_pass_has_read_is_unread(self):
        self.assertEqual(self.report([probe(1)], 1)[0]["verdict"], "UNREAD")
        fixpass.start(self.cur, [probe(1)], START, START)
        found = self.report([probe(1)], 1)[0]
        self.assertEqual((found["verdict"], found["live_since"]), ("UNREAD", START))

    def test_a_fix_newer_than_the_sites_own_image_is_listed(self):
        self.prove(probe(2), 1)
        found = self.report([], 1)
        self.assertEqual([(f["pr"], f["verdict"]) for f in found], [(2, "NO CHANCE")])

    def test_a_value_that_does_not_parse_is_unread(self):
        fixpass.start(self.cur, [probe(1)], START, START)
        self.db.execute("UPDATE overseer_bridge_memo SET value = 'not json'")
        self.assertEqual(self.report([probe(1)], 1)[0]["verdict"], "UNREAD")


class BridgePass(Realm):
    """The pass in bridge.py, with its connections over SQLite."""

    def setUp(self):
        super().setUp()
        discord = types.ModuleType("discord")
        discord.Client = type("Client", (), {"__init__": lambda self, *a, **k: None})
        self.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)
        self.said = []
        lock = threading.Lock()
        realm = self

        class Connection:
            def __enter__(self):
                lock.acquire()
                return self

            def __exit__(self, *exc):
                lock.release()

            def cursor(self):
                return self

        class Guarded(Connection):
            def __init__(self):
                self.guards = []

            def cursor(self):
                outer = self

                class Session(Cursor):
                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        return None

                    def execute(self, sql, params=()):
                        if sql.startswith("SET "):
                            outer.guards.append(sql)
                            return
                        if "FROM slow" in sql:
                            # Only a bounded read-only session may run a probe.
                            time.sleep(0.4)
                            raise realm.bridge.pymysql.err.OperationalError(
                                3024, "maximum statement execution time exceeded"
                            )
                        if "AS found" in sql:
                            realm.assertEqual(outer.guards, list(fixpass.GUARDS))
                        super().execute(sql, params)

                return Session(realm.db)

        self.enterContext(mock.patch.object(self.bridge, "_connect", Guarded))
        self.enterContext(
            mock.patch.object(self.bridge.deployinfo, "PROCESS_STARTED", START)
        )

    def run_pass(self, probes, hours):
        """One pass at START + hours: (the log lines, ticks of another task)."""
        ticks = []

        async def beside():
            while True:
                ticks.append(1)
                await asyncio.sleep(0.02)

        async def both():
            other = asyncio.ensure_future(beside())
            await self.bridge.Bridge._fix_proof_once(object())
            other.cancel()

        with (
            mock.patch.object(self.bridge.fixprobes, "PROBES", tuple(probes)),
            mock.patch.object(
                self.bridge.time, "time", return_value=START + hours * HOUR
            ),
            self.assertLogs("wow-overseer", level="INFO") as logs,
        ):
            asyncio.run(both())
        return logs, len(ticks)

    def stored(self):
        return {
            int(pr): json.loads(value)
            for pr, value in self.db.execute(
                "SELECT subject, value FROM overseer_bridge_memo"
            )
        }

    def test_a_slow_and_a_failing_probe_stop_neither_the_others_nor_the_bridge(self):
        self.add("chance", *((n, "Amber", START) for n in range(9)))
        slow = probe(1, chances="SELECT id, member, at FROM slow")
        failing = probe(2, chances="SELECT id, member, at FROM no_such_table")
        logs, ticks = self.run_pass([slow, failing, probe(3)], 6)
        found = self.stored()
        self.assertEqual(
            {pr: e["verdict"] for pr, e in found.items()},
            {1: "UNREAD", 2: "UNREAD", 3: "LIVE"},
        )
        self.assertIn("maximum statement execution time exceeded", found[1]["why"])
        self.assertIn("no_such_table", found[2]["why"])
        # The slow read held 0.4 s; a task beside it ran every 0.02 s meanwhile.
        self.assertGreater(ticks, 10)

    def test_no_effect_is_one_warning_and_the_next_pass_says_nothing(self):
        self.add("chance", *((n, "Amber", START) for n in range(9)))
        self.add("effect", (7, "Birch", START + 60))
        logs, _ = self.run_pass([probe(1)], 6)
        warned = [r for r in logs.records if r.levelname == "WARNING"]
        self.assertEqual(len(warned), 1)
        self.assertIn("#1001", warned[0].getMessage())
        logs, _ = self.run_pass([probe(1)], 6.01)
        self.assertEqual([r for r in logs.records if r.levelname == "WARNING"], [])

    def test_a_store_that_cannot_be_read_moves_no_clock(self):
        self.run_pass([probe(1)], 1)
        with (
            mock.patch.object(fixpass, "start", side_effect=RuntimeError("store down")),
            self.assertRaises(RuntimeError),
        ):
            asyncio.run(self.bridge.Bridge._fix_proof_once(object()))
        (since,) = self.db.execute("SELECT since FROM overseer_bridge_memo").fetchone()
        self.assertEqual(since, START)

    def test_the_pass_is_declared_once_and_runs_at_most_every_half_hour(self):
        names = [p.name for p in self.bridge.PASSES]
        self.assertEqual(names.count("_fix_proof_loop"), 1)
        self.assertGreaterEqual(fixpass.CYCLE_SECONDS, 30 * 60)

    def test_a_probe_runs_read_only_and_with_a_time_limit_under_the_sockets(self):
        said = " ".join(fixpass.GUARDS)
        self.assertIn("SET SESSION TRANSACTION READ ONLY", said)
        limit = re.search(r"max_execution_time = (\d+)", said)
        # bridge._connect gives up on a read after 10 seconds.
        self.assertLess(int(limit[1]), 10_000)


class Expectations(unittest.TestCase):
    def test_the_entry_says_what_was_expected_and_what_came_before(self):
        one = probe(1, expect=at_least(4), before=2, before_chances=8)
        found = fixpass.Found(
            fixproof.Reading(START, START + 6 * HOUR, 9, 5),
            fixproof.Verdict("LIVE", "why"),
            (),
        )
        entry, _ = fixpass.entry(
            one, fixpass.Record(START, {}), found, START + 6 * HOUR, "aaa"
        )
        for key, value in (
            ("expected", "at least 4"),
            ("before", 2),
            ("before_chances", 8),
            ("hours", 6),
            ("pr", 1),
            ("covers", "the sale rung alone"),
        ):
            with self.subTest(key=key):
                self.assertEqual(entry[key], value)


if __name__ == "__main__":
    unittest.main()
