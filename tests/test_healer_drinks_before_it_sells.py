"""A healer with nothing to drink buys some before its bag sale (#2422).

A raid seat's bag sale stood ahead of the food rung, so a healer that always
carried something to sell sold at every turn, and went into its group without a
drink. The group waits for its mana before every pull. The members are invented.
"""

import unittest

import guildjobs
import restsupply
from test_guild_seat_bags import carried
from test_guildjobs import member, only_step, plan

SELL = guildjobs.SEAT_SELL_ACTION
DRINK = restsupply.ACTION
WARES = tuple(carried(i, sell_price=40) for i in (1, 2, 3))
INN = (
    dict(
        vendor=3313,
        vendor_name="Innkeeper Test",
        map_id=1,
        yards=40.0,
        entry=8766,
        item_name="Morning Glory Dew",
        price=4000,
        buy_count=5,
        required_level=45,
        category=restsupply.DRINK_CATEGORY,
        enemy_group=0,
    ),
)


def healer(**over):
    facts = dict(
        role=guildjobs.RAIDER,
        class_id=5,
        tree="Holy",
        level=60,
        alive=True,
        money=500000,
        food=40,
        drink=0,
        free_slots=4,
        bag_slots=48,
        plan_sales=WARES,
    )
    return member("Mendo", **{**facts, **over})


def does(m, supply=INN, recent=()):
    step = only_step(plan([m], supply={m.name: supply}, recent=recent), m.name)
    return step and step.action


class DrinkBeforeTheSale(unittest.TestCase):
    def test_a_healer_without_drink_buys_first(self):
        self.assertEqual(does(healer()), DRINK)

    def test_a_healer_with_drink_sells(self):
        self.assertEqual(does(healer(drink=5)), SELL)

    def test_a_healer_with_drink_and_no_food_sells(self):
        self.assertEqual(does(healer(food=0, drink=40)), SELL)

    def test_a_healer_with_full_bags_sells_first(self):
        self.assertEqual(does(healer(free_slots=0)), SELL)

    def test_a_healer_no_vendor_was_read_for_sells(self):
        self.assertEqual(does(healer(), supply=()), SELL)

    def test_a_healer_that_just_tried_to_buy_sells(self):
        tried = guildjobs.Recent(
            name="Mendo", action=DRINK, age_minutes=5, status="error"
        )
        self.assertEqual(does(healer(), recent=[tried]), SELL)

    def test_a_seat_that_is_no_healer_sells_first_as_before(self):
        self.assertEqual(does(healer(class_id=8, tree="Frost")), SELL)


if __name__ == "__main__":
    unittest.main()
