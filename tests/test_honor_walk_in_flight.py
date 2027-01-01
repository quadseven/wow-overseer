"""A flight or a full realm is no failed walk to an honor vendor (#2425).

The step waits for the landing and asks the walk up to eleven times. Each
refusal counted as a failed walk and doubled the wait, so a seat that was in the
air for some minutes was held for the twelve hours of a road that does not
exist. Neither refusal judged the road. The members are invented.
"""

import unittest

import classquest
import guildjobs
import guildroute
import pvpgear
import retrygate
from test_honor_potions import _away

FLIGHT = guildroute.WALK_IN_FLIGHT_REASON
FULL = classquest.REALM_FULL_REASON
NO_ROAD = "no road to the vendor"
POTION = guildjobs.HONOR_POTION_ACTION


def walks(*reasons, first=31, action=POTION, status="error"):
    """The member's walk rows, newest first, a minute apart."""
    return tuple(
        guildjobs.Recent("Bram", action, first + n, status, walk=True, reason=reason)
        for n, reason in enumerate(reasons)
    )


def held(source, reasons):
    rows = [
        {
            "status": "error",
            "result": '{"outcome":"refused","reason":"%s"}' % reason,
            "command": "walk-to-vendor item:18839 max:20000",
            "age": 5 + n,
        }
        for n, reason in enumerate(reasons)
    ]
    return guildjobs.retry_hold(source, rows[0]["command"], rows)


class TheWaitAfterTheWalk(unittest.TestCase):
    def step(self, recent):
        return guildjobs.honor_potion_step(_away("Bram"), recent, 20000)

    def test_a_seat_that_was_in_the_air_walks_half_an_hour_later(self):
        self.assertIsNotNone(self.step(walks(*[FLIGHT] * 11)))

    def test_and_not_before(self):
        self.assertIsNone(self.step(walks(*[FLIGHT] * 11, first=5)))

    def test_a_full_realm_is_no_failure_either(self):
        self.assertIsNotNone(self.step(walks(FULL, FULL)))

    def test_a_road_that_failed_still_doubles(self):
        self.assertIsNone(self.step(walks(NO_ROAD)))
        self.assertEqual(
            240,
            guildjobs.pvp_walk_cooldown("Bram", walks(*[NO_ROAD] * 3), POTION),
        )

    def test_a_flight_neither_adds_to_a_failed_road_nor_ends_it(self):
        rows = walks(FLIGHT, FLIGHT, NO_ROAD, NO_ROAD)
        self.assertEqual(120, guildjobs.pvp_walk_cooldown("Bram", rows, POTION))
        self.assertIsNone(self.step(rows))

    def test_a_road_that_failed_long_ago_is_timed_from_that_failure(self):
        rows = walks(FLIGHT) + walks(NO_ROAD, first=61)
        self.assertIsNotNone(self.step(rows))

    def test_the_walk_for_honor_gear_counts_the_same_way(self):
        rows = walks(*[FLIGHT] * 11, action=pvpgear.ACTION)
        self.assertEqual(0, guildjobs.pvp_walk_cooldown("Bram", rows))


class TheRetryGate(unittest.TestCase):
    def test_the_step_is_asked_for_by_its_walk(self):
        step = guildjobs.honor_potion_step(_away("Bram"), (), 20000)
        self.assertEqual(
            guildjobs.source_for(POTION + "-walk", "Bram"), retrygate.first_source(step)
        )

    def test_eleven_flights_do_not_hold_the_walk(self):
        for action in (POTION, pvpgear.ACTION):
            with self.subTest(action=action):
                source = guildjobs.source_for(action + "-walk", "Bram")
                self.assertIsNone(held(source, [FLIGHT] * 11))

    def test_eleven_failed_roads_do(self):
        source = guildjobs.source_for(POTION + "-walk", "Bram")
        self.assertIsNotNone(held(source, [NO_ROAD] * 11))


if __name__ == "__main__":
    unittest.main()
