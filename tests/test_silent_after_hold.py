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
