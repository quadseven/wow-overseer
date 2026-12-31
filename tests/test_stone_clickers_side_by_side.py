"""Of three or more seats at the meeting stone, the two side by side click (#2571).

The portal opens at the summoner, and the second click is measured from it. At a
large stone the two seats nearest to the stone can stand on two sides of it, too
far from each other for the second click.
"""

import dataclasses
import unittest

import stonegather
from stonegather import Seat
from test_stonegather import INSIDE, STONE


def at(name, east, north, **facts):
    return Seat(name, map_id=0, x=100.0 + east, y=200.0 + north, **facts)


ACROSS = [at("Ana", 5, 0), at("Bo", -6, 0)]
BESIDE_BO = at("Cy", -8, 1)


class TheClosestPairClicks(unittest.TestCase):
    def test_the_two_nearest_to_each_other_come_first(self):
        self.assertEqual(
            stonegather.clickers([*ACROSS, BESIDE_BO], STONE), ("Bo", "Cy", "Ana")
        )

    def test_two_alone_stay_the_nearest_to_the_stone_first(self):
        self.assertEqual(stonegather.clickers(ACROSS, STONE), ("Ana", "Bo"))

    def test_a_pair_within_reach_of_each_other_is_kept(self):
        """Who clicks does not change with everyone who comes to stand there."""
        row = [at("Ana", 1, 0), at("Bo", 5, 0), at("Cy", 9, 0), at("Dor", 9, 1)]
        self.assertEqual(stonegather.clickers(row, STONE), ("Ana", "Bo", "Cy", "Dor"))

    def test_equal_pairs_go_by_the_distance_to_the_stone(self):
        row = [at("Ana", 1, 0), at("Bo", 11, 0), at("Cy", 21, 0)]
        self.assertEqual(stonegather.clickers(row, STONE), ("Ana", "Bo", "Cy"))

    def test_a_seat_away_from_the_stone_is_no_part_of_a_pair(self):
        away = [at("Dor", 300, 0), at("Eck", 300, 1)]
        self.assertEqual(stonegather.clickers([*ACROSS, *away], STONE), ("Ana", "Bo"))

    def test_the_summon_and_the_wait_use_that_pair(self):
        far = at("Fen", 4000, 0)
        seats = [dataclasses.replace(s, group=9) for s in (*ACROSS, BESIDE_BO, far)]
        step = stonegather.summon(seats, STONE, INSIDE, {})
        self.assertEqual((step.who, step.clicker, step.helper), ("Fen", "Bo", "Cy"))
        self.assertEqual(stonegather.pair(seats, STONE, {}, 0.0).clickers, ("Bo", "Cy"))


if __name__ == "__main__":
    unittest.main()
