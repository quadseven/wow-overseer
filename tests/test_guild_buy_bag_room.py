"""Supply and gear buys refused for bag room make room or hold the walk.

The live corps blocker tickets #4615 and #4638 found members whose supply or
gear buys were refused with "bags cannot take the item" while their bags read
17 of 17 slots filled. Only collect had the four-hour bag-room wait. These
tests pin that supply and gear use the existing make-room step when their bags
are full, hold the walk with a reason when nothing may be sold, mailed or
destroyed, and let the walk go as soon as a free slot is read. Collect keeps
its old wait.
"""

import unittest

import guildjobs
import restsupply
from test_guild_collects_mail import TAKES, _member as collect_member
from test_guild_gear_step import ROWS, _character, _member as gear_member
from test_guild_rest_supply import BATES, grey, member as supply_member

FULL_BUY = '{"outcome":"refused","reason":"bags cannot take the item","retryable":true}'
FULL_MAIL = '{"outcome":"refused","reason":"no room in the bags","retryable":true}'


def supply_refused(age, name="Femur"):
    return guildjobs.Recent(
        name,
        restsupply.ACTION,
        age,
        status="error",
        result=FULL_BUY,
        command="entry:159 count:1 max:50",
    )


def gear_refused(age, name="Aurevil"):
    return guildjobs.Recent(
        name,
        "gear",
        age,
        status="error",
        result=FULL_BUY,
        command="entry:101 count:1 max:500",
    )


class ASupplyBuyWithFullBags(unittest.TestCase):
    def test_full_bags_make_room_before_the_supply_walk(self):
        m = supply_member(free_slots=0, bag_slots=16, carried=(grey(11, 30),))
        step, doing, note = guildjobs._supply_first(m, BATES, (), 20000.0)
        self.assertEqual(guildjobs.ROOM_ACTION, step.action)
        self.assertEqual(["guid:11"], [r.command for r in step.rows])
        self.assertIn("food and drink", step.said)
        self.assertEqual("", note)
        self.assertEqual(step.said, doing)

    def test_full_bags_with_nothing_to_part_with_hold_the_walk(self):
        m = supply_member(free_slots=0, bag_slots=16)
        step, doing, note = guildjobs._supply_first(m, BATES, (), 20000.0)
        self.assertIsNone(step)
        self.assertEqual("", doing)
        self.assertIn("holds its supply walk", note)

    def test_unread_bags_after_a_refusal_hold_the_walk(self):
        m = supply_member()
        step, _doing, note = guildjobs._supply_first(
            m, BATES, (supply_refused(200),), 20000.0
        )
        self.assertIsNone(step)
        self.assertIn("holds its supply walk", note)

    def test_a_free_slot_after_a_refusal_lets_the_walk_go(self):
        m = supply_member(free_slots=2, bag_slots=16)
        step, _doing, _note = guildjobs._supply_first(
            m, BATES, (supply_refused(30),), 20000.0
        )
        self.assertIsNotNone(step)
        self.assertEqual(restsupply.ACTION, step.action)


class AGearBuyWithFullBags(unittest.TestCase):
    def test_full_bags_make_room_before_the_gear_walk(self):
        m = gear_member(
            free_slots=0,
            bag_slots=16,
            carried=(
                guildjobs.Carried(
                    guid=11, entry=911, count=1, quality=0, sell_price=50
                ),
            ),
        )
        step, doing, note = guildjobs._gear_first(m, (_character(), ROWS), (), 600.0)
        self.assertEqual(guildjobs.ROOM_ACTION, step.action)
        self.assertEqual(["guid:11"], [r.command for r in step.rows])
        self.assertIn("gear", step.said)
        self.assertEqual("", note)
        self.assertEqual(step.said, doing)

    def test_full_bags_with_nothing_to_part_with_hold_the_walk(self):
        m = gear_member(free_slots=0, bag_slots=16)
        step, doing, note = guildjobs._gear_first(m, (_character(), ROWS), (), 600.0)
        self.assertIsNone(step)
        self.assertEqual("", doing)
        self.assertIn("holds its gear walk", note)

    def test_unread_bags_after_a_refusal_hold_the_walk(self):
        m = gear_member()
        step, _doing, note = guildjobs._gear_first(
            m, (_character(), ROWS), (gear_refused(200),), 600.0
        )
        self.assertIsNone(step)
        self.assertIn("holds its gear walk", note)

    def test_a_free_slot_after_a_refusal_lets_the_walk_go(self):
        m = gear_member(free_slots=2, bag_slots=16)
        step, _doing, _note = guildjobs._gear_first(
            m, (_character(), ROWS), (gear_refused(30),), 600.0
        )
        self.assertIsNotNone(step)
        self.assertEqual("gear", step.action)


class CollectKeepsItsBagWait(unittest.TestCase):
    def test_a_free_slot_does_not_end_the_collect_bag_wait(self):
        recent = [
            guildjobs.Recent("Argam", "collect", 30, status="error", result=FULL_MAIL)
        ]
        plan = guildjobs.plan(
            [collect_member(free_slots=2)], mail={"Argam": TAKES}, recent=recent
        )
        self.assertNotIn("collect", [s.action for s in plan.steps])

    def test_a_full_bag_collect_still_asks_again_after_four_hours(self):
        recent = [
            guildjobs.Recent("Argam", "collect", 241, status="error", result=FULL_MAIL)
        ]
        plan = guildjobs.plan(
            [collect_member(free_slots=2)], mail={"Argam": TAKES}, recent=recent
        )
        self.assertIn("collect", [s.action for s in plan.steps])


if __name__ == "__main__":
    unittest.main()
