"""A raid seat that drinks has its water before the raid needs it (#2571).

A raid stands still until its slowest drinker is full again. A seat with
something to sell sold at every turn and never bought, and a member whose food
vendors were not read could not buy even at the counter where it sold. The
names are approved seats; their bags here are invented.
"""

import unittest
from dataclasses import replace

import guildjobs
import raidteams
import restsupply
from test_guildjobs import only_step, plan
from test_healer_drinks_before_it_sells import DRINK, INN, SELL, healer

NAMES = [s.name for s in raidteams.seats("Cave")]
MAGE, SHAMAN = NAMES[7], NAMES[8]


def seat(name=MAGE, class_id=8, tree="Frost", **over):
    return replace(healer(class_id=class_id, tree=tree, **over), name=name)


def does(m, recent=()):
    step = only_step(plan([m], supply={m.name: INN}, recent=recent), m.name)
    return step and step.action


class WhoIsShort(unittest.TestCase):
    def low(self, **over):
        return restsupply.low_drink(seat(**over))

    def test_a_seat_that_drinks_wants_a_stack_and_a_healer_two(self):
        self.assertEqual(self.low(), 20)
        self.assertEqual(self.low(class_id=7, tree="Restoration"), 40)

    def test_everybody_else_wants_more_only_when_nearly_dry(self):
        self.assertEqual(self.low(name="Mudfoot"), restsupply.LOW_UNITS)
        self.assertEqual(self.low(level=59), restsupply.LOW_UNITS)
        self.assertEqual(restsupply.wanted(seat(class_id=1, tree="Arms", drink=0)), ())

    def test_unread_bags_want_nothing(self):
        self.assertEqual(restsupply.wanted(seat(drink=None)), ())


class HowMuchItBuys(unittest.TestCase):
    def units(self, **over):
        buys, _why = restsupply.plan(seat(**over), INN, 0, 9)
        return sum(b.units for b in buys)

    def test_a_dry_seat_buys_its_classes_whole_share(self):
        self.assertEqual(self.units(drink=0), 60)
        self.assertEqual(self.units(drink=0, class_id=9, tree="Destruction"), 40)

    def test_a_seat_with_some_left_buys_only_the_stacks_it_lacks(self):
        self.assertEqual(self.units(drink=12), 40)
        self.assertEqual(self.units(drink=12, class_id=9, tree="Destruction"), 20)
        self.assertEqual(
            self.units(drink=39, class_id=7, tree="Restoration", name=SHAMAN), 20
        )

    def test_a_seat_with_enough_buys_none(self):
        self.assertEqual(self.units(drink=20), 0)


class BeforeItsBagSale(unittest.TestCase):
    def test_a_seat_short_of_water_buys_first(self):
        self.assertEqual(does(seat(drink=0)), DRINK)
        self.assertEqual(does(seat(drink=19)), DRINK)

    def test_a_seat_with_enough_sells(self):
        self.assertEqual(does(seat(drink=20)), SELL)

    def test_full_bags_and_a_try_just_made_leave_the_sale_its_turn(self):
        self.assertEqual(does(seat(free_slots=0)), SELL)
        tried = guildjobs.Recent(name=MAGE, action=DRINK, age_minutes=5, status="error")
        self.assertEqual(does(seat(), recent=[tried]), SELL)


class ItsVendorsAreRead(unittest.TestCase):
    def test_the_raid_seats_that_drink_come_right_after_the_healers(self):
        others = [seat(name="o%02d" % n) for n in range(90)]
        priest = seat(name=SHAMAN, class_id=5, tree="Holy")
        members = [*others, seat(), priest]
        chosen, _ = guildjobs.supply_reads(
            [m.name for m in members],
            set(),
            0,
            24,
            healers=guildjobs.supply_healers(members),
        )
        self.assertEqual(chosen[:2], [SHAMAN, MAGE])
        self.assertEqual(len(chosen), 24)


if __name__ == "__main__":
    unittest.main()
