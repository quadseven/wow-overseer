"""A class that drinks keeps a stack of drink, whatever its bags are short of.

The guild jobs buy a mana user its water (restsupply.py). The item plan held
that water as ordinary food: with the bags at their budget it went to the
vendor, and the member rested before the next pull with nothing to drink.
"""

from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import itemplan  # noqa: E402
import itemplan_data  # noqa: E402
import itemplan_shadow  # noqa: E402
import restsupply  # noqa: E402
from itemplan import KEEP_CARRY, SELL_VENDOR  # noqa: E402
from tests.test_itemplan import decide, member, stack  # noqa: E402

WARRIOR, PRIEST = 1, 5
DRINK, FOOD = restsupply.DRINK_CATEGORY, restsupply.FOOD_CATEGORY


def ration(entry, count, category, sell=50, **kw):
    return stack(
        entry=entry,
        name="Ration %d" % entry,
        item_class=0,
        subclass=5,
        sell=sell,
        count=count,
        spell_category=category,
        **kw,
    )


class ADrinkerKeepsItsWater(unittest.TestCase):
    # No room at all: every ordinary keep is refused.
    TIGHT = dict(carried_slots=0)

    def routes(self, stacks, cls):
        by_key, _ = decide(stacks, [member(cls=cls, **self.TIGHT)])
        return [by_key[s.key].route for s in stacks]

    def test_the_last_stack_stays_with_a_priest_whose_bags_are_full(self):
        self.assertEqual(self.routes([ration(1, 20, DRINK)], PRIEST), [KEEP_CARRY])

    def test_three_stacks_of_food_do_not_push_the_water_out(self):
        water = ration(1, 5, DRINK)
        food = [ration(10 + n, 20, FOOD) for n in range(3)]
        by_key, _ = decide([*food, water], [member(cls=PRIEST)])
        self.assertEqual(by_key[water.key].route, KEEP_CARRY)

    def test_only_one_stack_is_held_against_full_bags(self):
        big, small = ration(1, 20, DRINK), ration(2, 12, DRINK)
        self.assertEqual(self.routes([small, big], PRIEST), [SELL_VENDOR, KEEP_CARRY])

    def test_part_stacks_are_held_until_they_make_one(self):
        parts = [ration(1, 12, DRINK), ration(2, 9, DRINK), ration(3, 4, DRINK)]
        self.assertEqual(
            self.routes(parts, PRIEST), [KEEP_CARRY, KEEP_CARRY, SELL_VENDOR]
        )

    def test_the_better_drink_is_held_before_the_bigger_stack(self):
        plain = ration(1, 20, DRINK, req_level=1)
        good = ration(2, 10, DRINK, req_level=45)
        by_key, _ = decide([plain, good], [member(cls=PRIEST, **self.TIGHT)])
        self.assertEqual(by_key[good.key].route, KEEP_CARRY)
        spare = ration(3, 10, DRINK, req_level=45)
        by_key, _ = decide([plain, good, spare], [member(cls=PRIEST, **self.TIGHT)])
        self.assertEqual(by_key[plain.key].route, SELL_VENDOR)

    def test_a_drink_above_the_members_level_is_not_held(self):
        plain = ration(1, 20, DRINK, req_level=1)
        later = ration(2, 20, DRINK, req_level=55)
        self.assertEqual(self.routes([plain, later], PRIEST), [KEEP_CARRY, SELL_VENDOR])

    def test_food_and_a_class_without_mana_go_as_before(self):
        self.assertEqual(self.routes([ration(1, 20, FOOD)], PRIEST), [SELL_VENDOR])
        self.assertEqual(self.routes([ration(1, 20, DRINK)], WARRIOR), [SELL_VENDOR])

    def test_an_unread_kind_goes_as_before(self):
        self.assertEqual(self.routes([ration(1, 20, None)], PRIEST), [SELL_VENDOR])

    def test_the_kept_stack_is_enough_to_ask_for_no_new_trip(self):
        self.assertGreaterEqual(itemplan.DRINK_UNITS_HELD, restsupply.LOW_UNITS)


class TheKindIsRead(unittest.TestCase):
    def test_the_template_read_names_the_category(self):
        self.assertIn(
            "it.spellcategory_1 AS spell_category", itemplan_data.ITEM_TEMPLATE_SQL
        )
        self.assertIn("spell_category", itemplan_data._OPTIONAL_TEMPLATE_FIELDS)

    def test_the_shadow_hands_it_to_the_plan(self):
        source = pathlib.Path(itemplan_shadow.__file__).read_text()
        self.assertIn('spell_category=t.get("spell_category")', source)


if __name__ == "__main__":
    unittest.main()
