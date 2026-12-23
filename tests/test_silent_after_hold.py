"""A family held out of its dungeon is not silent on it (the silent-head breaker).

A family that finishes a run and is then held at the bag floor for many hours
is put back on its dungeon job by the queue when room is made, and the very
next stall pass used to read all those hours since the last boss credit as
silence ON THE DOOR, leave it, cancel the queue row and send the family back to
quest until the planner found another door. The family had not been on the door
at all: its own queue held it off.

The silence clock must restart when a family comes back from a hold, and still
fire when a family is genuinely on the job and nothing happens.
"""

import calendar
import re
import sqlite3
import types
import unittest

import campaignqueue
import dungeonstall
import jobs
from test_campaign_queue import FakeWorld, _load, _q, _queue_pass
from test_trade_turn_queue import started_world

HEAD = {"id": 159, "keyword": "dire-maul-east-east", "status": campaignqueue.ACTIVE}
NAMES = ["Ugga", "Bork"]
TEN_HOURS = 10 * 3600


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


def silent_stall(job, db_seconds, clock, seen):
    ns = _load(
        ["_silent_stall", "_note_off_dungeon_job"],
        {
            "campaignqueue": campaignqueue,
            "dungeonstall": dungeonstall,
            "jobs": jobs,
            "time": clock,
            "_OFF_DUNGEON_JOB_AT": seen,
            "_jobs_of": lambda names: {n: job["now"] for n in names},
            "_silent_seconds": lambda head_id, names: db_seconds["now"],
        },
    )
    return ns["_silent_stall"]


class AHeldFamilyStartsItsSilenceWhenTheHoldEnds(unittest.TestCase):
    def setUp(self):
        self.clock, self.seen = Clock(), {}
        self.job = {"now": "quest"}
        self.db = {"now": TEN_HOURS}
        self.check = silent_stall(self.job, self.db, self.clock, self.seen)

    def test_the_pass_right_after_a_hold_does_not_leave_the_door(self):
        self.assertIsNone(self.check(HEAD, NAMES))  # held: on quest
        self.clock.now += 60
        self.job["now"] = "dungeon:dire-maul-east-east"  # the queue re-asserts
        self.assertIsNone(self.check(HEAD, NAMES))

    def test_a_family_silent_for_two_hours_on_the_job_after_the_hold_leaves(self):
        self.assertIsNone(self.check(HEAD, NAMES))
        self.job["now"] = "dungeon:dire-maul-east-east"
        self.clock.now += 60
        self.assertIsNone(self.check(HEAD, NAMES))
        self.clock.now += 2 * 3600
        self.assertIsNotNone(self.check(HEAD, NAMES))

    def test_a_family_that_was_never_held_is_judged_on_the_database_clock(self):
        self.job["now"] = "dungeon:dire-maul-east-east"
        self.assertIsNotNone(self.check(HEAD, NAMES))

    def test_the_cap_never_lengthens_a_shorter_database_silence(self):
        self.assertIsNone(self.check(HEAD, NAMES))
        self.job["now"] = "dungeon:dire-maul-east-east"
        self.db["now"] = 600
        self.clock.now += 3 * 3600
        self.assertIsNone(self.check(HEAD, NAMES))

    def test_another_head_is_not_held_by_this_heads_clock(self):
        self.assertIsNone(self.check(HEAD, NAMES))
        self.job["now"] = "dungeon:dire-maul-east-east"
        other = dict(HEAD, id=160)
        self.assertIsNotNone(self.check(other, NAMES))


class Marks:
    """The bridge's off-job mark, loaded with its own map and clock, as the
    queue pass looks it up."""

    def __init__(self):
        self.clock, self.seen = Clock(), {}
        self.ns = _load(
            ["_note_off_dungeon_job", "_note_heads_off_job"],
            {
                "campaignqueue": campaignqueue,
                "time": self.clock,
                "_OFF_DUNGEON_JOB_AT": self.seen,
            },
        )

    def extra(self, **more):
        return {
            "_note_off_dungeon_job": self.ns["_note_off_dungeon_job"],
            "_note_heads_off_job": self.ns["_note_heads_off_job"],
            **more,
        }


def _held_by_operator(keys, where):
    async def held(keys, where):
        return set(keys)

    return held(keys, where)


class AFamilyTakenOutOfTheStepIsOffItsJob(unittest.TestCase):
    """#2210, live: a family back from a 20 minute trade turn had its door
    left 70 minutes later on the head's 3 hour database clock. The trade
    turn, the operator hold and the lent-member hold take the family out of
    the step before the stall breaker runs, so nothing marked it off."""

    def test_a_trade_turn_marks_the_head_off_its_job(self):
        marks = Marks()
        w = started_world()
        head = next(r for r in w.queue if r["id"] == 1)
        self.assertEqual(campaignqueue.ACTIVE, head["status"])
        _queue_pass(w, extra=marks.extra(_TRADE_TURN=w.held), **w.hooks())
        self.assertEqual("quest", w.zug()["job"], "the turn took the job")
        self.assertEqual({1: marks.clock.now}, marks.seen)

        # The turn ends and the queue re-asserts the job: the next stall
        # pass reads the time since the turn, not the head's start.
        marks.clock.now += 60
        job, db = {"now": "dungeon:ragefire"}, {"now": 3 * 3600}
        check = silent_stall(job, db, marks.clock, marks.seen)
        self.assertIsNone(check(dict(head), ["Zug"]))
        marks.clock.now += 2 * 3600
        self.assertIsNotNone(check(dict(head), ["Zug"]))

    def test_a_family_waiting_for_a_lent_member_is_marked_off_its_job(self):
        marks = Marks()
        world = FakeWorld([_q(7, "ragefire", 5, "active", 0)])

        async def lent(key, fam):
            return True

        _queue_pass(world, extra=marks.extra(), _family_lent_hold=lent)
        self.assertEqual({7: marks.clock.now}, marks.seen)

    def test_an_operator_held_family_is_marked_off_its_job(self):
        marks = Marks()
        world = FakeWorld([_q(8, "ragefire", 5, "active", 0)])
        _queue_pass(world, extra=marks.extra(), _operator_held=_held_by_operator)
        self.assertEqual({8: marks.clock.now}, marks.seen)

    def test_a_queued_head_is_never_marked(self):
        marks = Marks()
        world = FakeWorld([_q(9, "ragefire", 5, "queued", 0)])
        _queue_pass(world, extra=marks.extra(), _operator_held=_held_by_operator)
        self.assertEqual({}, marks.seen)


if __name__ == "__main__":
    unittest.main()


def restarted_stall(job, db_seconds, off_db, clock):
    """_silent_stall right after a bridge restart: the in-memory off-job map is
    empty, and the job orders in the database are the only memory left."""
    ns = _load(
        ["_silent_stall", "_note_off_dungeon_job"],
        {
            "campaignqueue": campaignqueue,
            "dungeonstall": dungeonstall,
            "jobs": jobs,
            "time": clock,
            "_OFF_DUNGEON_JOB_AT": {},
            "_jobs_of": lambda names: {n: job for n in names},
            "_silent_seconds": lambda head_id, names: db_seconds,
            "_off_dungeon_job_seconds": lambda names: off_db,
        },
    )
    return ns["_silent_stall"]


class ARestartDoesNotForgetTheHold(unittest.TestCase):
    """#2210, live 2026-11-29: Tug's family went back on its dungeon job at
    19:39, the bridge restarted at 20:10, and the first pass after it left the
    door at 20:11 on the head's database clock, 32 minutes into the family's
    time on the job. The job orders survive the restart."""

    ON_JOB = "dungeon:blackrock-depths"

    def test_the_first_pass_after_a_restart_reads_the_last_job_order_off_the_door(self):
        check = restarted_stall(self.ON_JOB, 3 * 3600, 50 * 60, Clock())
        self.assertIsNone(check(HEAD, NAMES))

    def test_a_family_on_the_job_two_hours_past_its_last_order_off_it_still_leaves(
        self,
    ):
        check = restarted_stall(self.ON_JOB, 5 * 3600, 2 * 3600 + 60, Clock())
        self.assertIsNotNone(check(HEAD, NAMES))

    def test_with_no_order_off_the_door_the_database_clock_decides(self):
        check = restarted_stall(self.ON_JOB, 3 * 3600, None, Clock())
        self.assertIsNotNone(check(HEAD, NAMES))

    def test_an_older_order_off_the_door_never_lengthens_a_shorter_silence(self):
        check = restarted_stall(self.ON_JOB, 600, 10 * 3600, Clock())
        self.assertIsNone(check(HEAD, NAMES))


class TheHoldOffTheDoorQuery(unittest.TestCase):
    def setUp(self):
        self.seen = []
        test = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, args):
                test.seen.append((sql, list(args)))

            def fetchone(self):
                return {"seconds": 1920}

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                return Cursor()

        # Only err.MySQLError is read; a stub keeps the driver out of this test.
        driver = types.SimpleNamespace(err=types.SimpleNamespace(MySQLError=Exception))

        self.fn = _load(
            ["_off_dungeon_job_seconds"],
            {"_connect": Conn, "pymysql": driver, "log": None},
        )["_off_dungeon_job_seconds"]

    def test_it_reads_applied_job_orders_and_the_dungeon_orders_that_end_a_hold(self):
        self.assertEqual(1920, self.fn(["Tug", "Ot"]))
        ((sql, args),) = self.seen
        self.assertEqual(["Tug", "Ot", "Tug", "Ot"], args)
        self.assertEqual(4, sql.count("%s"))
        self.assertIn("kind = 'job'", sql)
        self.assertIn("status = 'applied'", sql)
        self.assertIn("command <> 'dungeon'", sql)
        self.assertIn("command NOT LIKE 'dungeon:%%'", sql)
        self.assertIn("command = 'dungeon' OR command LIKE 'dungeon:%%'", sql)

    def test_no_names_reads_nothing(self):
        self.assertIsNone(self.fn([]))
        self.assertEqual([], self.seen)


# The ticket's example clock times, on an invented day: the hold starts at
# 18:10:35 with the family's orders off the door, ends at 19:25:57 with the
# orders back on it, and a pass reading at 20:20:44 -- right after a bridge
# restart, when the orders in the table are the only memory left -- has seen
# the family on the job for 54 min 47 s, not the 2 h 10 min 9 s the off order
# spans.
HOLD_DAY = (2027, 2, 3)


def _at(hour, minute, second=0):
    return calendar.timegm(HOLD_DAY + (hour, minute, second))


class HoldCursor:
    """The reader reads one dict per fetchone, or None. The cursor takes the
    reader's MySQL in SQLite's words, as test_command_log_reads.as_sqlite
    does: TIMESTAMPDIFF to the day's seconds, and the driver's placeholders."""

    def __init__(self, db):
        self.cur = db.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args):
        sql = re.sub(r"TIMESTAMPDIFF\(SECOND, (.+?), NOW\(\)\)", r"NOW() - \1", sql)
        self.cur.execute(sql.replace("%s", "?"), tuple(args))

    def fetchone(self):
        row = self.cur.fetchone()
        if row is None:
            return None
        return {key: row[i] for i, key in enumerate(row.keys())}


class HoldLog:
    """overseer_command in memory, as the hold reader sees it: the reader's
    own index, and MySQL's clock functions answered locally."""

    def __init__(self, now):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "command DEFAULT '', kind DEFAULT '', status DEFAULT '', "
            "created_at INTEGER);"
            "CREATE INDEX idx_target_created "
            "ON overseer_command (target_name, created_at);"
        )
        self.db.create_function("NOW", 0, lambda: now)

    def add(self, name, command, status, at):
        self.db.execute(
            "INSERT INTO overseer_command (target_name, command, kind, status, "
            "created_at) VALUES (?, ?, 'job', ?, ?)",
            (name, command, status, at),
        )

    def hold_seconds(self, names):
        # Only err.MySQLError is read; a stub keeps the driver out of this test.
        driver = types.SimpleNamespace(err=types.SimpleNamespace(MySQLError=Exception))

        class Conn:
            def __init__(self, db):
                self.db = db

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def cursor(self):
                return HoldCursor(self.db)

        return _load(
            ["_off_dungeon_job_seconds"],
            {"_connect": lambda: Conn(self.db), "pymysql": driver, "log": None},
        )["_off_dungeon_job_seconds"](names)


class TheHoldEndsWhereTheFamilyComesBackOn(unittest.TestCase):
    """#2210: the reader took the newest order OFF the dungeon job as the end
    of the family's time off it, so a family taken off at 18:10:35 and put
    back on at 19:25:57 read -- after a restart at 20:20:44, when the job
    orders in the table are the only memory left -- as 2 h 10 min off the
    door, and the door was left about an hour into its time back on. The hold
    ends with the first applied dungeon order after the last off order: the
    order that put the family back ON, not the one that took it OFF."""

    def setUp(self):
        self.log = HoldLog(_at(20, 20, 44))
        self.addCleanup(self.log.db.close)

    def held_off(self, when=None):
        for name in NAMES:
            self.log.add(name, "town run", "applied", when or _at(18, 10, 35))

    def test_the_order_that_put_the_family_back_on_ends_the_hold(self):
        self.held_off()
        for name in NAMES:
            self.log.add(name, "dungeon:example-door", "applied", _at(19, 25, 57))
        self.assertEqual(3287, self.log.hold_seconds(NAMES))  # 19:25:57 -> 20:20:44

    def test_an_on_order_written_just_before_the_off_order_in_the_same_second(
        self,
    ):
        # created_at holds whole seconds. The put-back written just before
        # the off order in that second did not end the hold that the off
        # order started: the bound is the off order's id, and ids grow.
        for name in NAMES:
            self.log.add(name, "dungeon:example-door", "applied", _at(18, 10, 35))
            self.log.add(name, "town run", "applied", _at(18, 10, 35))
            self.log.add(name, "dungeon:example-door", "applied", _at(19, 25, 57))
        self.assertEqual(3287, self.log.hold_seconds(NAMES))  # 19:25:57 -> 20:20:44

    def test_with_no_off_order_there_is_no_hold(self):
        # Old dungeon orders alone give None: the bound looks for the newest
        # off order's id and finds none, so no row passes and the aggregate
        # is empty. The bound compares id with id on both sides, the same
        # whole numbers in every engine, with no date standing in for NULL.
        for name in NAMES:
            self.log.add(name, "dungeon:example-door", "applied", _at(9, 0, 0))
        self.assertIsNone(self.log.hold_seconds(NAMES))

    def test_an_empty_table_reads_no_hold(self):
        self.assertIsNone(self.log.hold_seconds(NAMES))

    def test_an_off_order_with_no_dungeon_order_after_it_is_still_the_hold(self):
        self.held_off()
        self.assertEqual(7809, self.log.hold_seconds(NAMES))  # 18:10:35 -> 20:20:44

    def test_several_off_and_on_orders_in_turn_read_from_the_last_put_back(self):
        story = (
            ("town run", "applied", _at(15, 0, 0)),
            ("quest", "applied", _at(15, 5, 0)),
            ("dungeon:example-door", "applied", _at(16, 0, 0)),
            ("town run", "applied", _at(17, 0, 0)),
            ("dungeon", "applied", _at(19, 25, 57)),
        )
        for name in NAMES:
            for command, status, when in story:
                self.log.add(name, command, status, when)
        self.assertEqual(3287, self.log.hold_seconds(NAMES))  # 19:25:57 -> 20:20:44

    def test_a_put_back_refused_or_never_delivered_does_not_end_the_hold(self):
        self.held_off()
        for name in NAMES:
            self.log.add(name, "dungeon:example-door", "error", _at(18, 40, 0))
            self.log.add(name, "dungeon:example-door", "pending", _at(19, 0, 0))
        self.assertEqual(7809, self.log.hold_seconds(NAMES))  # still off at 20:20:44

    def test_a_refused_put_back_then_a_delivered_one_ends_at_the_delivered_one(self):
        self.held_off()
        for name in NAMES:
            self.log.add(name, "dungeon:example-door", "error", _at(18, 40, 0))
            self.log.add(name, "dungeon:example-door", "applied", _at(19, 25, 57))
        self.assertEqual(3287, self.log.hold_seconds(NAMES))  # 19:25:57 -> 20:20:44
