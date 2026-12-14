"""A class reagent walk refused for a passing reason is asked again soon.

WHY THIS EXISTS. The live rows read for #2622 on 2026-12-03 showed the
errand's paladin and shaman walks refused because the character was on a
flight path, alongside a lasting route through the other side's ground. A
flight says nothing about the vendor or the road, yet the refused walk
counted as the whole reagent trip and waited its full hour. The food and
sale walks already wait only the short transient clock for this shape
(test_supply_passing_refusal, test_sell_passing_refusal); the reagent walk
did not. A lasting refusal and a served trip keep the hour.
"""

import unittest

import classreagents
import guildjobs
from test_class_reagents import ANKH, REINCARNATION, _shaman, _vendor_row

NAME = "Thrallbot"
FLIGHT = "character is on a flight path"
LASTING = "the way to the nearest vendor crosses the other side's ground"


def walk(reason, age, status="error"):
    return guildjobs.Recent(
        NAME,
        classreagents.ACTION,
        age,
        status=status,
        refusal=reason,
        reason=reason,
        command="walk-to-vendor item:%d max:20000" % ANKH,
    )


def reagent_steps(rows):
    plan = guildjobs.plan(
        [_shaman()],
        recent=rows,
        class_reagents={
            NAME: classreagents.Offer(
                rows=[_vendor_row(ANKH, item_name="Ankh", price=2000)],
                sold=frozenset({ANKH}),
            )
        },
        spell_reagents={REINCARNATION: ((ANKH, 1),)},
    )
    return [s for s in plan.steps if s.action == classreagents.ACTION]


class APassingReagentRefusalIsAskedAgain(unittest.TestCase):
    def test_a_flight_path_refusal_waits_minutes_not_an_hour(self):
        steps = reagent_steps((walk(FLIGHT, 20),))
        self.assertEqual(1, len(steps))
        self.assertIn("walk-to-vendor item:%d" % ANKH, steps[0].walk.command)

    def test_inside_the_short_wait_it_still_cools(self):
        self.assertEqual([], reagent_steps((walk(FLIGHT, 2),)))

    def test_a_lasting_route_refusal_keeps_the_hour(self):
        self.assertEqual([], reagent_steps((walk(LASTING, 20),)))

    def test_a_served_walk_keeps_the_hour(self):
        self.assertEqual([], reagent_steps((walk("", 20, status="applied"),)))


if __name__ == "__main__":
    unittest.main()
