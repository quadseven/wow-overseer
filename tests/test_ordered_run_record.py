"""The record an ordered run leaves behind (#4623).

The seam is the one the hourly watch reads: GET /api/v2/evidence?name=ordered_runs.
A record test writes an order through the site's own order writer, plays what
the worldserver module records for the run, lets the bridge's queue pass record
the order, and reads the answer back through the evidence endpoint. The last
class covers the pass itself: when it runs, and what a fault does.

Expected states are #4623's words (accepted, grouping, traveling, inside,
finished, failed). Expected outcomes and failure points are the words the test
itself gave the module's rows, unless a comment says otherwise.

The store runs the shipped SQL on sqlite. Its columns are the ones the module
and `campaignqueue.CREATE_SQL` define; only MySQL's date arithmetic and its
clock functions are translated.
"""

import asyncio
import datetime
import re
import sqlite3
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules
from test_campaign_queue import FakeWorld, _queue_pass
from test_guildsocial_bridge import bridge

with stub_modules(pymysql=PYMYSQL):
    import campaignqueue
    import decree
    import map_server
    import realmread
    import spirerun
    import talkorder
    from apiv2 import evidence, run_orders

FAMILY = ("Ada", "Bee", "Cid", "Dov", "Eve")

# Map ids of the game's own Map.dbc.
DEADMINES = 36
BLACKROCK_SPIRE = 229

SCHEMA = """
CREATE TABLE overseer_ordered_run (
 id INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT, keyword TEXT, dungeon TEXT,
 party_json TEXT, extra_json TEXT, order_text TEXT, state TEXT DEFAULT 'accepted',
 outcome TEXT DEFAULT '', failure_point TEXT DEFAULT '', run_id INTEGER,
 source TEXT, created_at TEXT, updated_at TEXT,
 ended_at TEXT);
CREATE TABLE overseer_dungeon_queue (
 id INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT, position INTEGER,
 keyword TEXT, runs_wanted INTEGER, status TEXT DEFAULT 'queued', source TEXT,
 goal_item INTEGER DEFAULT 0, first_kill INTEGER DEFAULT 0,
 created_at TEXT, started_at TEXT, finished_at TEXT);
CREATE TABLE overseer_dungeon_queue_turn (
 family TEXT PRIMARY KEY, finished INTEGER, finished_at REAL);
CREATE TABLE overseer_dungeon_run (
 id INTEGER PRIMARY KEY, leader_name TEXT, family TEXT, map_id INTEGER,
 portal_keyword TEXT DEFAULT '', state TEXT DEFAULT 'active', outcome TEXT DEFAULT '',
 ended_reason TEXT DEFAULT '', started_at TEXT, ended_at TEXT);
CREATE TABLE overseer_dungeon_run_event (
 id INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT, run_id INTEGER DEFAULT 0,
 portal TEXT DEFAULT '', kind TEXT, detail TEXT, created_at TEXT);
"""


class Realm:
    """The realm's tables, with a clock the test moves."""

    def __init__(self):
        self.now = datetime.datetime(2026, 1, 5, 10, 0, 0)
        # A statement holding this text meets a missing column.
        self.unreadable = None
        self.db = sqlite3.connect(
            ":memory:", isolation_level=None, check_same_thread=False
        )
        self.db.row_factory = sqlite3.Row
        self.db.create_function("NOW", 0, self.clock)
        self.db.create_function("UNIX_TIMESTAMP", 0, lambda: self.now.timestamp())
        self.db.create_collation(
            "utf8mb4_unicode_ci",
            lambda a, b: (a.lower() > b.lower()) - (a.lower() < b.lower()),
        )
        self.db.executescript(SCHEMA)

    def clock(self):
        return self.now.strftime("%Y-%m-%d %H:%M:%S")

    def later(self, minutes):
        self.now += datetime.timedelta(minutes=minutes)

    def connect(self):
        return _Connection(self)

    def run(self, sql, params=()):
        if self.unreadable and self.unreadable in sql:
            raise PYMYSQL.err.OperationalError(1054, "Unknown column")
        if sql.startswith("CREATE TABLE"):
            return self.db.execute("SELECT 1 WHERE 0")
        sql = re.sub(r"%s - INTERVAL (\d+) SECOND", r"datetime(%s, '-\1 seconds')", sql)
        sql = re.sub(
            r"TIMESTAMPDIFF\(SECOND, (\w+), NOW\(\)\)",
            r"(julianday(NOW()) - julianday(\1)) * 86400",
            sql,
        )
        found = self.db.execute(sql.replace("%s", "?"), tuple(params))
        if sql.startswith("INSERT"):
            # MySQL's DEFAULT CURRENT_TIMESTAMP: sqlite takes no user function
            # as a column default.
            table = sql.split()[2]
            columns = {
                r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")
            }
            for column in sorted(columns & {"created_at", "updated_at"}):
                self.db.execute(
                    f"UPDATE {table} SET {column} = NOW() WHERE {column} IS NULL"  # noqa: S608
                )
        return found

    # -- what the site, the module and the bridge do ----------------------------

    def order(self, text):
        """Order a run in one sentence, `text`; the order the site wrote."""
        people = {n: {"name": n, "level": 60, "map_id": 0} for n in FAMILY}
        order = decree.plan_order(
            {"section": decree.TALK, "text": text},
            [
                {"name": n, "family": "Ada", "lead": int(n == "Ada"), "enabled": 1}
                for n in FAMILY
            ],
            talk_facts={
                "characters": people,
                "presence": {n: {"online": True, "life": "alive"} for n in FAMILY},
                "active_runs": {},
            },
        )
        assert not order.refusal, order.refusal
        with mock.patch.object(map_server, "_connect", self.connect):
            map_server._apply_order(order)

    def bridge_pass(self):
        with mock.patch.object(bridge, "_connect", self.connect):
            asyncio.run(bridge.Bridge._ordered_runs_pass(None))

    def run_opens(self, run_id, map_id, leader="Ada"):
        self.run(
            "INSERT INTO overseer_dungeon_run "
            "(id, leader_name, family, map_id, started_at) "
            "VALUES (%s, %s, 'Ada', %s, NOW())",
            (run_id, leader, map_id),
        )

    def run_ends(self, run_id, outcome, why):
        self.run(
            "UPDATE overseer_dungeon_run SET state = 'ended', outcome = %s, "
            "ended_reason = %s, ended_at = NOW() WHERE id = %s",
            (outcome, why, run_id),
        )

    def event(self, kind, detail, run_id=0, portal=""):
        self.run(
            "INSERT INTO overseer_dungeon_run_event "
            "(family, run_id, portal, kind, detail, created_at) "
            "VALUES ('Ada', %s, %s, %s, %s, NOW())",
            (run_id, portal, kind, detail),
        )

    def queue_entry(self, status):
        """The bridge starts ('active') or closes the order's queue entry."""
        self.run(
            "UPDATE overseer_dungeon_queue SET status = %s, finished_at = "
            "CASE WHEN %s = 'active' THEN NULL ELSE NOW() END "
            "WHERE id = (SELECT MAX(id) FROM overseer_dungeon_queue)",
            (status, status),
        )

    def spire_pass(self, **standing):
        """The bridge judges the family's standing Upper Spire entry
        (_spire_family). Whether it ended the entry."""
        rows = self.run(campaignqueue.SELECT_PENDING_SQL).fetchall()
        move = spirerun.ending([dict(row) for row in rows], **standing)
        if move is None:
            return False
        self.run(campaignqueue.FINISH_SQL, (move.finish,))
        return True

    def page_reads(self):
        """The orders the operator page reads, newest first."""
        with realmread.Session(self.connect) as rd:
            code, answer = run_orders.run_orders({}, SimpleNamespace(read=rd))
        assert code == 200, answer
        return answer["orders"]

    def watch_reads(self):
        """The rows the hourly watch gets, newest first."""
        with realmread.Session(self.connect) as rd:
            code, answer = evidence.evidence(
                {"name": ["ordered_runs"], "since": ["2026-01-05"]},
                SimpleNamespace(read=rd),
            )
        assert code == 200, answer
        return answer["rows"]


class _Connection:
    def __init__(self, realm):
        self.realm = realm

    def cursor(self):
        return _Cursor(self.realm)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Cursor:
    def __init__(self, realm):
        self.realm = realm

    def execute(self, sql, params=()):
        self.found = self.realm.run(sql, params)
        self.rowcount = self.found.rowcount

    def fetchall(self):
        return [dict(row) for row in self.found]

    def fetchone(self):
        row = self.found.fetchone()
        return dict(row) if row is not None else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheRecordOfAnOrderedRun(unittest.TestCase):
    def setUp(self):
        self.realm = Realm()
        self.addCleanup(self.realm.db.close)

    def test_a_completed_run_reads_finished_complete_with_its_run_id(self):
        # Expected words: the fix's acceptance line on #4623, "state finished,
        # outcome complete, and its run_id".
        self.realm.order("run Deadmines with Ada's family")
        self.realm.later(5)
        self.realm.run_opens(77, DEADMINES)
        self.realm.later(40)
        self.realm.run_ends(77, "complete", "every encounter was credited")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual("finished", record["state"])
        self.assertEqual("complete", record["outcome"])
        self.assertEqual(77, record["run_id"])
        self.assertEqual("2026-01-05 10:45:00", record["ended_at"])

    def test_a_run_named_for_another_member_is_still_the_familys(self):
        # The module names a run row for whoever crossed the door first and
        # stamps the family beside it.
        self.realm.order("run Deadmines with Ada's family")
        self.realm.run_opens(77, DEADMINES, leader="Bee")
        self.realm.run_ends(77, "complete", "every encounter was credited")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual(("finished", 77), (record["state"], record["run_id"]))

    def test_a_raid_is_finished_by_its_cleared_event(self):
        # A raid run writes no 'complete' run row: the module's raid timeline
        # says 'cleared' (RaidTimelineEvents). Corpses released for the run
        # back are part of a raid still going, not its end.
        self.realm.order("run UBRS with Ada's family")
        self.realm.queue_entry("active")
        self.realm.event("phase", "HOLD -> CLEAR: the raid is ready")
        self.realm.event("released", "3 corpses released for the run back")
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("inside", None, ""),
            (record["state"], record["ended_at"], record["failure_point"]),
        )

        self.realm.later(90)
        self.realm.event("cleared", "every encounter the instance keeps is done", 88)
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("finished", "complete", 88, "2026-01-05 11:30:00"),
            tuple(record[k] for k in ("state", "outcome", "run_id", "ended_at")),
        )

    def test_a_raid_order_closed_without_a_clear_names_where_it_stopped(self):
        # 'done' says the queue let go of the entry, not that the raid cleared.
        # "not_cleared" is this record's own word: the module names no outcome
        # for a raid that never got in.
        self.realm.order("run UBRS with Ada's family")
        self.realm.queue_entry("active")
        self.realm.event("phase", "FORM -> ASSEMBLE: the raid is formed")
        self.realm.event("phase", "ASSEMBLE -> RESTAGE: the head did not reach staging")
        self.realm.queue_entry("done")
        self.realm.event("phase", "RESTAGE -> IDLE: no raid is ordered")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual("failed", record["state"])
        self.assertEqual("not_cleared", record["outcome"])
        self.assertEqual("the head did not reach staging", record["failure_point"])
        self.assertIsNotNone(record["ended_at"])

    def test_an_ordered_raid_that_cannot_reach_its_door_ends_by_itself(self):
        # A talk order asks for one run now, so nobody comes back to end it. It
        # ends as the overseer's own Upper Spire order does (spirerun.ending).
        self.realm.order("run UBRS with Ada's family")
        self.realm.queue_entry("active")
        self.realm.event("phase", "FORM -> ASSEMBLE: the raid is formed")
        self.assertFalse(self.realm.spire_pass(cleared=False, age_seconds=600))

        self.realm.event("phase", "ASSEMBLE -> RESTAGE: the head did not reach staging")
        self.assertTrue(
            self.realm.spire_pass(
                cleared=False, age_seconds=900, restages=spirerun.RESTAGES_TO_END
            )
        )
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("failed", "the head did not reach staging"),
            (record["state"], record["failure_point"]),
        )
        self.assertIsNotNone(record["ended_at"])

    def test_a_failed_attempt_is_recorded_and_the_next_one_can_still_finish(self):
        self.realm.order("run Deadmines with Ada's family")
        self.realm.queue_entry("active")
        self.realm.run_opens(77, DEADMINES)
        self.realm.run_ends(77, "stalled", "no movement at Sneed")
        self.realm.event("ended", "stalled: no movement at Sneed", 77)
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("failed", "stalled", "no movement at Sneed", 77, None),
            tuple(
                record[k]
                for k in ("state", "outcome", "failure_point", "run_id", "ended_at")
            ),
        )

        # The entry still stands, so the family goes back in.
        self.realm.later(20)
        self.realm.event("phase", "IDLE -> RESET (deadmines, run 2 of campaign 9)")
        self.realm.run_opens(78, DEADMINES)
        self.realm.event("phase", "ENTER -> CLEARING", 78)
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("inside", "", "", 78),
            tuple(record[k] for k in ("state", "outcome", "failure_point", "run_id")),
        )

        self.realm.run_ends(78, "complete", "every encounter was credited")
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("finished", "complete", "", 78),
            tuple(record[k] for k in ("state", "outcome", "failure_point", "run_id")),
        )

    def test_another_wing_on_the_same_map_is_not_this_order(self):
        # Both Blackrock Spires are map 229. An order resting after a failed
        # try lets the family run something else meanwhile.
        self.realm.order("run UBRS with Ada's family")
        self.realm.queue_entry("active")
        self.realm.event("phase", "FORM -> ASSEMBLE: the raid is formed", portal="ubrs")
        for run_id, outcome in ((77, "complete"), (78, "stalled")):
            self.realm.later(30)
            self.realm.run_opens(run_id, BLACKROCK_SPIRE)
            self.realm.event(
                "ended", outcome + ": over", run_id, portal="lower-blackrock-spire"
            )
            self.realm.run_ends(run_id, outcome, "over")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("traveling", "", None),
            (record["state"], record["outcome"], record["run_id"]),
        )

    def test_a_cleared_dungeon_is_finished_before_the_family_walks_out(self):
        # The module writes 'complete' at the last boss credit. A family that
        # does not walk out together leaves the row to close hours later as
        # 'emptied' on a cold heartbeat, and the dungeon was still cleared.
        self.realm.order("run Deadmines with Ada's family")
        self.realm.queue_entry("active")
        self.realm.run_opens(77, DEADMINES)
        self.realm.event(
            "complete", "every encounter the map credits has been credited", 77
        )
        self.realm.later(120)
        self.realm.run_ends(77, "emptied", "heartbeat cold")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("finished", "complete", 77, "2026-01-05 10:00:00"),
            tuple(record[k] for k in ("state", "outcome", "run_id", "ended_at")),
        )

    def test_a_raid_that_wiped_names_the_wipe_not_the_walk_back(self):
        self.realm.order("run UBRS with Ada's family")
        self.realm.queue_entry("active")
        self.realm.event("phase", "HOLD -> CLEAR: the raid is ready")
        self.realm.event("wipe", "Rend Blackhand: the raid wiped (wipe 1)")
        self.realm.event("phase", "CLEAR -> RECOVER: the raid wiped")
        self.realm.event("phase", "RECOVER -> ASSEMBLE: walking back")
        self.realm.queue_entry("cancelled")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual("failed", record["state"])
        self.assertEqual(
            "Rend Blackhand: the raid wiped (wipe 1)", record["failure_point"]
        )

    def test_a_retry_shows_its_own_steps_and_its_own_failure(self):
        self.realm.order("run Deadmines with Ada's family")
        self.realm.queue_entry("active")
        self.realm.run_opens(77, DEADMINES)
        self.realm.later(30)
        self.realm.run_ends(77, "stalled", "no movement at Sneed")
        self.realm.event("ended", "stalled: no movement at Sneed", 77)
        self.realm.later(5)
        self.realm.event("phase", "IDLE -> RESET (deadmines, run 2 of campaign 9)")
        self.realm.event("phase", "RESET -> GATHERING")
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("traveling", "", None),
            (record["state"], record["outcome"], record["run_id"]),
        )

        # Nobody got inside, so the module's row for it carries no run.
        self.realm.event("ended", "staging_failed: the door never opened")
        self.realm.bridge_pass()
        [record] = self.realm.watch_reads()
        self.assertEqual(
            ("failed", "staging_failed", "the door never opened", None),
            tuple(record[k] for k in ("state", "outcome", "failure_point", "run_id")),
        )

    def test_an_ended_record_keeps_its_words_whatever_the_family_runs_next(self):
        self.realm.order("run Deadmines with Ada's family")
        self.realm.run_opens(77, DEADMINES)
        self.realm.run_ends(77, "complete", "every encounter was credited")
        self.realm.bridge_pass()

        self.realm.later(60)
        self.realm.run_opens(90, DEADMINES)
        self.realm.run_ends(90, "wipe", "wiped at Sneed")
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        [shown] = self.realm.page_reads()
        for answer in (record, shown):
            self.assertEqual(
                ("finished", "complete", 77),
                (answer["state"], answer["outcome"], answer["run_id"]),
            )

    def test_an_order_replaced_before_it_started_is_a_cancelled_record(self):
        self.realm.order("run Deadmines with Ada's family")
        self.realm.queue_entry("cancelled")
        self.realm.bridge_pass()

        # "cancelled" is the queue entry's own status; the failure point is the
        # site's sentence for an order that never started.
        [record] = self.realm.watch_reads()
        self.assertEqual(("failed", "cancelled"), (record["state"], record["outcome"]))
        self.assertEqual("order cancelled before entry", record["failure_point"])
        self.assertEqual("2026-01-05 10:00:00", record["ended_at"])

    def test_a_long_reason_fits_the_failure_point_column(self):
        # talkorder.CREATE_SQL: failure_point VARCHAR(255). The timeline's
        # detail runs to 500, and MySQL refuses the write whole.
        self.realm.order("run Deadmines with Ada's family")
        self.realm.event("ended", "staging_failed: " + "x" * 480)
        self.realm.bridge_pass()

        [record] = self.realm.watch_reads()
        self.assertEqual("x" * 255, record["failure_point"])

    def test_the_extras_named_for_a_raid_stand_until_its_order_ends(self):
        # The raid is seated again on each attempt (_plan_raid_seats).
        self.realm.order("run UBRS with Ada's family")
        self.realm.queue_entry("active")
        self.realm.run_opens(77, BLACKROCK_SPIRE)
        self.realm.run_ends(77, "wipe", "wiped at Rend Blackhand")
        self.realm.bridge_pass()
        extras = (talkorder.ACTIVE_EXTRAS_SQL, ("Ada", "ubrs"))
        self.assertEqual(1, len(self.realm.run(*extras).fetchall()))

        self.realm.event("cleared", "every encounter the instance keeps is done")
        self.realm.bridge_pass()
        self.assertEqual([], self.realm.run(*extras).fetchall())


class TheQueuePassKeepsTheRecord(unittest.TestCase):
    def test_a_pass_with_nothing_queued_still_records_orders(self):
        # The order's own entry has closed by the time its record is due.
        passes = []

        async def record():
            passes.append("recorded")

        _queue_pass(FakeWorld([]), _ordered_runs_pass=record)
        self.assertEqual(["recorded"], passes)

    def test_a_database_fault_is_logged_and_does_not_stop_the_queue(self):
        def refuse():
            raise PYMYSQL.err.OperationalError(2013, "lost connection")

        with (
            mock.patch.object(bridge, "_connect", refuse),
            self.assertLogs(bridge.log, "ERROR") as said,
        ):
            asyncio.run(bridge.Bridge._ordered_runs_pass(None))
        self.assertIn("ordered run", said.output[0])

    def test_an_unreadable_run_table_ends_no_order(self):
        # A verdict is kept for good, so it is never drawn from a read that
        # came back empty because the realm could not answer it.
        realm = Realm()
        self.addCleanup(realm.db.close)
        realm.order("run Deadmines with Ada's family")
        realm.queue_entry("active")
        realm.run_opens(77, DEADMINES)
        realm.bridge_pass()
        realm.queue_entry("done")
        realm.unreadable = "FROM overseer_dungeon_run r"
        with self.assertLogs(bridge.log, "WARNING") as said:
            realm.bridge_pass()

        [record] = realm.watch_reads()
        self.assertEqual(
            ("inside", 77, None),
            (record["state"], record["run_id"], record["ended_at"]),
        )
        self.assertIn("overseer_dungeon_run", said.output[0])

    def test_a_realm_nobody_has_ordered_on_has_nothing_to_record(self):
        def no_table():
            raise PYMYSQL.err.ProgrammingError(1146, "no overseer_ordered_run")

        class Missing(_Connection):
            def cursor(self):
                return mock.MagicMock(
                    __enter__=lambda cur: mock.Mock(execute=lambda *a: no_table())
                )

        with mock.patch.object(bridge, "_connect", lambda: Missing(None)):
            self.assertEqual(0, bridge._record_ordered_runs())


if __name__ == "__main__":
    unittest.main()
