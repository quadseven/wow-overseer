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


class TheLastOrderOffTheDoorQuery(unittest.TestCase):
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

    def test_it_reads_applied_job_orders_that_are_not_a_dungeon_job(self):
        self.assertEqual(1920, self.fn(["Tug", "Ot"]))
        ((sql, args),) = self.seen
        self.assertEqual(["Tug", "Ot"], args)
        self.assertIn("kind = 'job'", sql)
        self.assertIn("status = 'applied'", sql)
        self.assertIn("command <> 'dungeon'", sql)
        self.assertIn("command NOT LIKE 'dungeon:%%'", sql)
        self.assertEqual(2, sql.count("%s"))

    def test_no_names_reads_nothing(self):
        self.assertIsNone(self.fn([]))
        self.assertEqual([], self.seen)
