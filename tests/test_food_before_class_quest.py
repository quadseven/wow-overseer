"""A member with nothing to eat or drink buys some before its class quest (#2422).

The class quest is the first rung of a member's ladder and food stands below it,
so a member on a class quest of several days had nothing to eat or drink for
several days. It buys once; the supply cooldown then gives the quest its turn
back. The members are invented.
"""

import unittest
from dataclasses import replace

import classquest
import guildjobs
import restsupply
from test_classquest import KALIMDOR, book, who
from test_guild_seat_bags import carried
from test_guildjobs import only_step, plan

FOOD = restsupply.ACTION
QUEST = classquest.ACTION
SELL = guildjobs.SEAT_SELL_ACTION
WARES = tuple(carried(i, sell_price=40) for i in (1, 2, 3))
JUNK = tuple(carried(i, sell_price=40, quality=0) for i in (1, 2, 3))
INN = (
    dict(
        vendor=3313,
        vendor_name="Innkeeper Test",
        map_id=KALIMDOR,
        yards=40.0,
        entry=4540,
        item_name="Tough Hunk of Bread",
        price=25,
        buy_count=5,
        required_level=0,
        category=restsupply.FOOD_CATEGORY,
        enemy_group=0,
    ),
)


def hungry(**over):
    return who(**{**dict(food=0, money=50000, free_slots=4, bag_slots=16), **over})


def does(m, supply=INN, recent=(), **kw):
    kw.setdefault("classes", book())
    step = only_step(plan([m], supply={m.name: supply}, recent=recent, **kw), m.name)
    return step and step.action


def tried(status="applied", **over):
    facts = dict(name="Bigzug", action=FOOD, age_minutes=5, status=status)
    return guildjobs.Recent(**{**facts, **over})


class FoodBeforeTheQuest(unittest.TestCase):
    def test_a_member_with_nothing_to_eat_buys_first(self):
        self.assertEqual(does(hungry()), FOOD)

    def test_a_member_with_a_little_food_goes_on_with_its_quest(self):
        self.assertEqual(does(hungry(food=1)), QUEST)

    def test_an_unread_bag_is_not_an_empty_one(self):
        self.assertEqual(does(hungry(food=None)), QUEST)


class OnceAndOnlyWhenItCan(unittest.TestCase):
    def test_after_a_try_the_quest_has_its_turn_back(self):
        for status in ("applied", "error"):
            with self.subTest(status=status):
                self.assertEqual(does(hungry(), recent=[tried(status)]), QUEST)

    def test_no_gold_no_free_slot_or_no_vendor_leaves_the_quest_first(self):
        self.assertEqual(does(hungry(money=0)), QUEST)
        self.assertEqual(does(hungry(free_slots=0)), QUEST)
        self.assertEqual(does(hungry(free_slots=None)), QUEST)
        self.assertEqual(does(hungry(), supply=()), QUEST)

    def test_full_bags_start_no_room_making_ahead_of_the_quest(self):
        full = hungry(free_slots=0, carried=JUNK)
        self.assertEqual(does(full), QUEST)

    def test_a_member_that_owes_no_class_quest_keeps_its_order(self):
        seat = hungry(name="Mendo", class_id=8, tree="Frost", level=60, drink=0)
        seat = replace(seat, alive=True, bag_slots=48, plan_sales=WARES)
        self.assertEqual(does(seat), SELL)

    def test_who_finds_no_food_turn_left_goes_on_with_its_class_quest(self):
        """The commit gives no second step to a member whose food step it
        refused, so the seventh dry member of a guild stood with neither."""
        turns = restsupply.STEPS_PER_GUILD
        crew = [hungry(name="Dry%02d" % i) for i in range(turns + 3)]
        offers = {m.name: INN for m in crew}
        result = plan(crew, supply=offers, classes=book())
        actions = [getattr(only_step(result, m.name), "action", None) for m in crew]
        self.assertEqual(actions.count(FOOD), turns)
        self.assertEqual(actions.count(QUEST), 3)

    def test_a_raid_that_calls_sends_nobody_shopping(self):
        self.assertNotEqual(does(replace(hungry(), raid_called=True)), FOOD)

    def test_a_held_walk_leaves_the_quest_first(self):
        real = guildjobs.job_walk_held

        def held(m, step, recent, loop=None):
            return "held" if step.action == FOOD else real(m, step, recent, loop)

        guildjobs.job_walk_held = held
        try:
            self.assertEqual(does(hungry()), QUEST)
        finally:
            guildjobs.job_walk_held = real


if __name__ == "__main__":
    unittest.main()
