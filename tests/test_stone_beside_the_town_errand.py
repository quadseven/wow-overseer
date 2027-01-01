"""A raid asks two seats to its stone while its family sells (#2571).

The family's town errand and the wait for two at the meeting stone stood in a
row, each up to its own limit. The families and members are invented.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

import guildjobs
import stonegather
from test_guildsocial_bridge import bridge

STONE = guildjobs.Spot("gameobject", 700, 0, 0.0, 0.0, "Meeting Stone")
MOVE = SimpleNamespace(
    finish=0, yield_to_raid=False, quest=False, keyword="ubrs", start=9,
    order_source="overseer:spire", first_kill=False, reset=False, why="starting",
    wanted=1,
)  # fmt: skip


def seat(name, x):
    return stonegather.Seat(name=name, map_id=0, x=x, y=0.0, alive=True)


class BesideTheTownErrand(unittest.TestCase):
    def setUp(self):
        for book in ("_RAID_STONE_WAIT", "_RAID_STONE_HELD", "_RAID_PICKED"):
            self.start(mock.patch.dict(getattr(bridge, book), clear=True))
        self.start(mock.patch.object(bridge, "_RAID_STONE_GATHERING", set()))
        self.now, self.bags, self.asked = 5000.0, "town first", []
        self.standing = [seat("Rowan", 900.0), seat("Sorb", 800.0)]
        self.drive = self.stub("_drive_raid", return_value=1)
        self.stub("_raid_bag_wait", side_effect=lambda *a: self.bags)
        self.stub("_connect", return_value=mock.MagicMock())
        rows = [("Oak", "ubrs", n, 0, "dps", "melee") for n in ("Rowan", "Sorb")]
        self.plan = self.stub("_plan_raid_seats", return_value=({}, rows))
        self.stub("_raid_stone", return_value=STONE)
        self.stub("_raid_stone_seats", side_effect=lambda *a: self.standing)
        self.stub("_raid_stone_walks", return_value={})
        self.stub("_raid_flying", return_value=frozenset())
        self.stub("_mark_queue", return_value=True)
        self.stub(
            "_insert_corps_row", side_effect=lambda name, row: self.asked.append(name)
        )
        self.start(
            mock.patch.object(bridge.time, "monotonic", side_effect=lambda: self.now)
        )

    def start(self, patch):
        found = patch.start()
        self.addCleanup(patch.stop)
        return found

    def stub(self, name, **facts):
        return self.start(mock.patch.object(bridge, name, **facts))

    def one_pass(self, **changes):
        move = SimpleNamespace(**dict(vars(MOVE), **changes))
        return bridge._apply_queue_move(move, ["Oak"], "Oak")

    def test_two_are_asked_while_the_family_sells(self):
        self.assertIn("town first", self.one_pass())
        self.assertEqual(self.asked, ["Sorb", "Rowan"])
        self.assertEqual(bridge._RAID_STONE_HELD["Oak"], {"Rowan", "Sorb"})
        self.assertEqual(bridge._raid_picked()["Oak"][1], {"Rowan", "Sorb"})
        self.drive.assert_not_called()

    def test_the_clock_of_the_stone_runs_on(self):
        self.one_pass()
        for _ in range(4):
            self.now += 500.0
            self.one_pass()
        self.assertEqual(bridge._RAID_STONE_WAIT["Oak"][0], 5000.0)

    def test_a_pair_that_stands_there_is_kept_and_the_clock_too(self):
        self.standing = [seat("Rowan", 3.0), seat("Sorb", 4.0)]
        self.one_pass()
        self.assertEqual(self.asked, [])
        self.assertEqual(bridge._RAID_STONE_HELD["Oak"], {"Rowan", "Sorb"})
        self.assertEqual(bridge._RAID_STONE_WAIT["Oak"][0], 5000.0)

    def test_nobody_is_asked_twice_once_the_bags_are_done(self):
        self.bags = ""
        self.assertEqual(self.one_pass(), "starting")
        self.assertEqual(self.asked, [])
        self.drive.assert_called_once()

    def test_a_raid_without_ten_or_a_failed_read_only_waits_for_the_bags(self):
        self.plan.return_value = None
        self.assertIn("town first", self.one_pass())
        self.plan.side_effect = bridge.pymysql.err.OperationalError(2013, "lost")
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertIn("town first", self.one_pass())
        self.assertEqual(self.asked, [])

    def test_a_pass_that_fails_after_the_pick_keeps_no_seat(self):
        self.one_pass()
        self.assertIn("Oak", bridge._raid_picked())
        lost = bridge.pymysql.err.OperationalError(2013, "lost")
        with (
            mock.patch.object(bridge, "_raid_stone_wait", side_effect=lost),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertIn("town first", self.one_pass())
        self.assertNotIn("Oak", bridge._raid_picked())


if __name__ == "__main__":
    unittest.main()
