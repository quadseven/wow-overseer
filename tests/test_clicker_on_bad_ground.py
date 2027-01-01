"""A clicker on ground the module finds no step from is replaced (#2571).

Everybody within 35 yards counts as standing at the raid's stone. From one spot
in there the module found no safe step to the stone, and the bridge named the
same pair for every summon of the order. The names and places are invented.
"""

import asyncio
import dataclasses
import unittest

import stonegather
from stonegather import Walk
from test_stonegather import INSIDE, STONE, seat
from test_stonegather_runner import _World, _Bridge, bridge

SECOND = "the ground between the second clicker and the meeting stone does not hold"
FIRST = "the ground between the summoner and the meeting stone does not hold"
FAR = 5000.0


def raid(*seats):
    """The seats in one raid; its leader walks to the door by itself."""
    return [dataclasses.replace(s, group=9) for s in seats]


HEAD = seat("Zed", 300, head=True)


class TheFault(unittest.TestCase):
    def test_whose_ground_it_was(self):
        step = stonegather.Summon("Far", "Ana", "Bo")
        for said, name in (
            (SECOND, "Bo"),
            (FIRST, "Ana"),
            (
                "the ground between the second clicker and the summoner does not hold",
                "Bo",
            ),
            # It was told to stand and the module still reads it as moving.
            ("summoner is moving", "Ana"),
            ("the second clicker is moving", "Bo"),
            ("the character to summon is in flight", ""),
            ("the character to summon is moving", ""),
            ("", ""),
            (None, ""),
        ):
            with self.subTest(said):
                self.assertEqual(stonegather.off_ground(step, said), name)

    def test_it_counts_against_that_spot_only(self):
        faults = {}
        stonegather.note_fault(faults, "Bo", [seat("Bo", 30)])
        self.assertEqual(stonegather.off_stone([seat("Bo", 30)], faults), {"Bo"})
        self.assertEqual(stonegather.off_stone([seat("Bo", 27)], faults), {"Bo"})
        self.assertEqual(stonegather.off_stone([seat("Bo", 24)], faults), frozenset())
        self.assertEqual(stonegather.off_stone([seat("Cy", 30)], faults), frozenset())

    def test_a_seat_that_fails_wherever_it_stands_is_out(self):
        faults = {}
        for n in range(stonegather.MAX_GROUND_FAULTS):
            self.assertEqual(
                stonegather.off_stone([seat("Bo", 1)], faults), frozenset()
            )
            stonegather.note_fault(faults, "Bo", [seat("Bo", 30 - 8 * n)])
        self.assertEqual(stonegather.off_stone([seat("Bo", 1)], faults), {"Bo"})

    def test_a_seat_nobody_reads_makes_no_fault(self):
        faults = {}
        stonegather.note_fault(faults, "Bo", [])
        self.assertEqual(faults, {})

    def test_what_the_summoned_seat_cannot_help_is_no_try_of_its_own(self):
        for said in (
            "no meeting stone within reach of the second clicker",
            "no meeting stone within reach of the summoner",
            "the second clicker did not reach the summoner in time",
        ):
            with self.subTest(said):
                self.assertTrue(stonegather.passes(said))


class ThePair(unittest.TestCase):
    def setUp(self):
        self.faults = {}
        self.seats = raid(
            seat("Ana", 10), seat("Bo", 30), seat("Cy", 200), seat("Far", FAR), HEAD
        )
        stonegather.note_fault(self.faults, "Bo", self.seats)

    def regather(self, walks=None, tries=None):
        return stonegather.regather(
            self.seats, STONE, walks or {}, tries, faults=self.faults
        )

    def test_the_same_pair_is_not_named_again(self):
        def step(**more):
            return stonegather.summon(self.seats, STONE, INSIDE, {}, **more)

        self.assertEqual((step().clicker, step().helper), ("Ana", "Bo"))
        self.assertIsNone(step(faults=self.faults))

    def test_another_who_stands_there_takes_over_and_the_good_one_stays(self):
        self.seats += raid(seat("Di", 20))
        step = stonegather.summon(self.seats, STONE, INSIDE, {}, faults=self.faults)
        self.assertEqual({step.clicker, step.helper}, {"Ana", "Di"})

    def test_first_it_gets_a_fresh_walk_itself(self):
        step = self.regather()
        self.assertEqual((step.clickers, step.walkers), (("Ana",), ("Bo",)))
        self.assertEqual(step.names, ("Ana", "Bo"))

    def test_refused_for_the_ground_again_the_next_seat_goes(self):
        self.seats[1] = dataclasses.replace(self.seats[1], x=self.seats[1].x - 10)
        stonegather.note_fault(self.faults, "Bo", self.seats)
        step = self.regather()
        self.assertEqual((step.clickers, step.walkers), (("Ana",), ("Cy",)))

    def test_a_fresh_walk_that_did_not_move_it_lets_the_next_go(self):
        step = self.regather({"Bo": Walk(60, False)}, {"Bo": 1})
        self.assertEqual(step.walkers, ("Cy",))

    def test_it_clicks_again_from_another_spot(self):
        self.seats[1] = dataclasses.replace(self.seats[1], x=self.seats[1].x - 12)
        self.assertTrue(self.regather().ready)

    def test_without_a_fault_nothing_changes(self):
        self.faults = {}
        self.assertTrue(self.regather().ready)
        self.assertEqual(
            stonegather.summon(self.seats, STONE, INSIDE, {}, faults={}).helper, "Bo"
        )


class TheBridge(_World):
    def setUp(self):
        super().setUp()
        self.this = _Bridge()
        self.this.detail = SECOND
        self.seats = {
            s.name: s
            for s in raid(
                seat("Ana", 10),
                seat("Bo", 30),
                seat("Cy", 200),
                seat("Lil", FAR),
                seat("Moe", FAR),
                HEAD,
            )
        }
        self.book = {"seats": {}, "released": False}

    def step(self):
        order = ("Zed", 7, tuple(self.seats.values()), STONE, INSIDE)
        self.rows.clear()
        with self.assertLogs(bridge.log, "INFO"):
            asyncio.run(
                self.this._raid_stone_step(order, self.book, allow_family=False)
            )
        return list(self.rows)

    def test_the_second_pass_sends_the_bad_clicker_on_and_names_no_pair(self):
        ((who, kind, command, helper),) = self.step()
        self.assertEqual((who, kind, helper), ("Ana", "summon", "Bo"))
        ((who, kind, command, _arg),) = self.step()
        self.assertEqual((who, kind), ("Bo", "job"))
        self.assertTrue(stonegather.is_stone_walk(command))
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Ana", "Bo"})

    def test_the_summoned_seat_loses_neither_a_try_nor_its_turn(self):
        self.step()
        self.assertEqual(self.book["seats"], {})

    def test_a_clicker_read_as_moving_costs_the_summoned_seat_nothing(self):
        """One summoner stood still and read as moving: each far seat in turn
        lost its four tries to it."""
        self.this.detail = "summoner is moving"
        self.seats["Di"] = raid(seat("Di", -20))[0]
        (first,) = self.step()
        self.assertEqual(self.book["seats"], {})
        self.this.detail = ""
        (again,) = self.step()
        self.assertEqual(first[0], "Ana")
        self.assertNotIn("Ana", (again[0], again[3]))
        self.assertEqual(again[2], first[2])

    def test_two_people_in_reach_and_a_refusal_go_on_with_the_third(self):
        self.seats["Di"] = raid(seat("Di", -20))[0]
        (first,) = self.step()
        self.assertEqual((first[0], first[3]), ("Ana", "Bo"))
        self.this.detail = ""
        (again,) = self.step()
        self.assertEqual((again[0], again[3]), ("Ana", "Di"))
        self.assertEqual(again[2], first[2])

    def test_a_fault_of_the_seat_itself_still_counts(self):
        self.this.detail = "the character to summon is dead"
        self.step()
        ((tries, waits, _at),) = self.book["seats"].values()
        self.assertEqual((tries, waits), (1, 0))


if __name__ == "__main__":
    unittest.main()
