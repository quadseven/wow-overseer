"""The walk on after a hearth is asked once more when the death's hold is over (#3844).

WHY THIS EXISTS. The worldserver holds a member for minutes after its death. The walk
on is written seconds after the hearth, inside that hold, and was refused; the retries
half a minute apart met the same hold, and nobody asked again.
"""

import asyncio
import unittest
from unittest import mock

import guildjobs
from test_guildlevel_walk_after_hearth import _Loop, loop_step
from test_guildsocial_bridge import bridge

HELD = {
    "status": "error",
    "detail": "character is held by another verb",
    "result": '{"map": 1, "from": {"x": 10.0, "y": 20.0, "z": 5.0}}',
}
ROAD = {"status": "error", "detail": "the way to the spawn crosses the other side"}
CAME = {"status": "applied", "detail": ""}


def walk_on(answers, ago, said=None, at=(1, 10.0, 20.0)):
    """(came, rows written, seconds slept). `ago` lists what each read of the last
    death says, the last one for good."""
    loop, (step, row) = _Loop(answers), loop_step()
    if said:
        step = guildjobs.guildcorps.Step("Member", "hearth", 0, said, rows=step.rows)
    reads, slept = list(ago), []

    async def to_thread(function, *args):
        return function(*args)

    async def nap(seconds):
        slept.append(seconds)

    def insert(holder, command_row):
        loop.inserted.append(command_row)
        return len(loop.inserted)

    def last_death(name):
        return reads.pop(0) if len(reads) > 1 else reads[0]

    with (
        mock.patch.object(bridge, "_insert_corps_row", insert),
        mock.patch.object(bridge.asyncio, "to_thread", to_thread),
        mock.patch.object(bridge.asyncio, "sleep", nap),
        mock.patch.object(bridge, "_last_death_ago", last_death),
        mock.patch.object(bridge, "_where_it_stands", return_value=at),
    ):
        came = asyncio.run(loop._job_row(step, row, 5000.0))
    return came, len(loop.inserted), sum(slept)


class TheWalkOnAfterTheHold(unittest.TestCase):
    def test_it_is_asked_once_more_when_the_hold_is_over(self):
        left = guildjobs.HOLD_AFTER_DEATH_SECONDS - 100
        self.assertEqual((True, 2, left), walk_on([HELD, CAME], ago=(100, 160)))

    def test_a_member_that_has_moved_is_held_no_more_and_asked_at_once(self):
        for at in ((1, 60.0, 20.0), (0, 10.0, 20.0)):
            self.assertEqual((True, 2, 60.0), walk_on([HELD, CAME], (100, 160), at=at))

    def test_a_place_not_read_waits_by_the_clock(self):
        left = guildjobs.HOLD_AFTER_DEATH_SECONDS - 100
        self.assertEqual(left, walk_on([HELD, CAME], (100, 160), at=None)[2])
        bare = {**HELD, "result": ""}
        self.assertEqual(left, walk_on([bare, CAME], (100, 160), at=(1, 900.0, 0.0))[2])

    def test_the_way_outs_walk_on_too(self):
        said = "Member hearths out of Silithus, where it just died"
        self.assertEqual((True, 2), walk_on([HELD, CAME], (100, 160), said)[:2])

    def test_a_hold_met_by_the_last_ask_still_gets_its_one_ask(self):
        full = {
            "status": "error",
            "detail": guildjobs.classquest.REALM_FULL_REASON,
        }
        said = "Member hearths out of Silithus, where it just died"
        with mock.patch.object(
            _Loop, "_wait_far_turn", mock.AsyncMock(return_value=True), create=True
        ):
            got = walk_on([full, HELD, CAME, CAME], (100, 160), said)
        self.assertEqual((True, 3), got[:2])

    def test_one_ask_for_each_hold(self):
        self.assertEqual((False, 2), walk_on([HELD, HELD, CAME], (100, 160))[:2])

    def test_a_member_that_died_again_is_let_go_at_once(self):
        self.assertEqual((False, 1, 60.0), walk_on([HELD, CAME], ago=(100, 20)))

    def test_a_refusal_for_the_road_is_not_waited_for(self):
        self.assertEqual((False, 1, 0), walk_on([ROAD, CAME], ago=(100,)))

    def test_without_a_late_death_the_short_retries_stay(self):
        self.assertEqual((True, 3), walk_on([HELD, HELD, CAME], ago=(None,))[:2])


class HowMuchIsLeft(unittest.TestCase):
    def test_the_rest_of_the_hold(self):
        whole = guildjobs.HOLD_AFTER_DEATH_SECONDS
        self.assertEqual(whole - 60, guildjobs.hold_after_death_left(60))
        self.assertEqual(0, guildjobs.hold_after_death_left(whole + 5))
        self.assertEqual(0, guildjobs.hold_after_death_left(None))

    def test_a_failed_read_waits_for_nothing(self):
        down = bridge.pymysql.err.OperationalError(2003, "down")
        with (
            mock.patch.object(bridge, "_connect", side_effect=down),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertIsNone(bridge._last_death_ago("Member"))
            self.assertIsNone(bridge._where_it_stands("Member"))


if __name__ == "__main__":
    unittest.main()
