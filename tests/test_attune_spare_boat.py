"""A raid seat whose bag step got no turn takes a boat that would sail empty.

The bag loop of a raid seat stands before the walk to Lothos Riftwaker, and a
guild starts only a few bag steps in a pass. A seat with full bags on Kalimdor
was refused its bag step pass after pass and never came to the rung that
crosses to his continent.
"""

import unittest

import guildjobs
from test_attunestep import LOTHOS_SPOT
from test_crossing_slots import boats, crosser, plan, row
from test_flightpoint_instead import carried, spender
from test_guildjobs import member

KALIMDOR, EASTERN = 1, 0


def seat(name="Zug", **over):
    """A raid seat with a stack to destroy and the attunement to take."""
    base = dict(
        role=guildjobs.RAIDER,
        level=60,
        alive=True,
        free_slots=2,
        map_id=KALIMDOR,
        x=1600.0,
        y=-4400.0,
        plan_destroy=(carried(9),),
    )
    m = member(name, **{**base, **over})
    return guildjobs.with_attunement([m], {name: "take quest:7848"}, LOTHOS_SPOT)[0]


def spenders(count=guildjobs.SEAT_BAG_STEPS_PER_GUILD):
    """The seats ahead of it, which use the guild's bag steps of the pass."""
    return [spender("Bonk%d" % i) for i in range(1, count + 1)]


class ASpareBoat(unittest.TestCase):
    def test_a_seat_refused_its_bag_step_crosses(self):
        result = plan(spenders() + [seat()], 1)
        self.assertEqual(boats(result), ["Zug"])
        (step,) = [s for s in result.steps if s.holder == "Zug"]
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:0"])

    def test_its_own_bag_step_comes_first_when_there_is_a_turn(self):
        result = plan(spenders(1) + [seat()], 1)
        self.assertEqual(boats(result), [])
        (step,) = [s for s in result.steps if s.holder == "Zug"]
        self.assertEqual(step.action, guildjobs.SEAT_DESTROY_ACTION)

    def test_every_other_crossing_goes_before_it(self):
        other = crosser("Zz")
        result = plan(spenders() + [seat(), other], 1)
        self.assertEqual(boats(result), ["Zz"])
        result = plan(spenders() + [seat(), other], 2)
        self.assertEqual(boats(result), ["Zz", "Zug"])

    def test_no_boat_free_starts_nothing(self):
        result = plan(spenders() + [seat()], 0)
        self.assertEqual([s for s in result.steps if s.holder == "Zug"], [])

    def test_an_uncounted_realm_starts_nothing(self):
        result = plan(spenders() + [seat()], None)
        self.assertEqual(boats(result), [])

    def test_a_seat_on_lothos_s_continent_takes_no_boat(self):
        result = plan(spenders() + [seat(map_id=EASTERN, x=-8900.0, y=560.0)], 1)
        self.assertEqual(boats(result), [])

    def test_a_seat_that_crossed_lately_waits(self):
        lately = row("Zug", 5, action=guildjobs.ATTUNE_CROSS_ACTION, dest=EASTERN)
        result = plan(spenders() + [seat()], 1, recent=(lately,))
        self.assertEqual(boats(result), [])


if __name__ == "__main__":
    unittest.main()
