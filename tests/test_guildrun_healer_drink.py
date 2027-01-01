"""The healer seat goes to a healer who carries drink, when one is free (#2422)."""

import unittest

import guildfacts
import guildrun
import restsupply

from test_guildrun import (
    HOLY_TALENT,
    PRIEST,
    RESTORATION_TALENT,
    SHAMAN,
    cave_band,
    member,
)

STACK = restsupply.STACK


def healers(comps):
    return [c.healer.name for c in comps]


def band(*seats):
    """The tank and damage dealers of cave_band with these healers instead."""
    return [m for m in cave_band() if m.name not in ("Healy", "Pally")] + list(seats)


def priest(name, level=20, **kw):
    return member(name, level, PRIEST, talent_spells=HOLY_TALENT, **kw)


class TheHealerWithDrinkGoesFirst(unittest.TestCase):
    def test_a_healer_with_a_stack_of_drink_stands_before_one_without(self):
        comps = guildrun.compositions(
            band(priest("Adry", drinks=0), priest("Bela", drinks=STACK))
        )
        self.assertEqual(comps[0].healer.name, "Bela")

    def test_a_started_stack_is_not_enough(self):
        comps = guildrun.compositions(
            band(priest("Adry", drinks=STACK - 1), priest("Bela", drinks=STACK))
        )
        self.assertEqual(comps[0].healer.name, "Bela")

    def test_healers_who_both_carry_enough_keep_the_old_order(self):
        comps = guildrun.compositions(
            band(priest("Adry", drinks=STACK), priest("Bela", drinks=3 * STACK))
        )
        self.assertEqual(comps[0].healer.name, "Adry")

    def test_the_drink_reaches_past_the_first_two_names(self):
        comps = guildrun.compositions(
            band(
                priest("Adry", drinks=0),
                priest("Bela", drinks=0),
                priest("Cato", drinks=STACK),
            )
        )
        self.assertEqual(comps[0].healer.name, "Cato")


class ItIsAPreferenceAndRefusesNoRun(unittest.TestCase):
    def test_a_group_whose_healers_all_lack_drink_still_forms(self):
        comps = guildrun.compositions(
            band(priest("Adry", drinks=0), priest("Bela", drinks=0))
        )
        self.assertEqual(comps[0].healer.name, "Adry")
        self.assertIn("Bela", healers(comps))

    def test_an_unread_count_is_not_a_lack(self):
        comps = guildrun.compositions(
            band(priest("Adry"), priest("Bela", drinks=STACK))
        )
        self.assertEqual(comps[0].healer.name, "Adry")

    def test_the_higher_level_still_comes_first(self):
        """The first group's levels choose the doors (plan_for): a lower healer
        put first for its drink could close the only one."""
        comps = guildrun.compositions(
            band(priest("Adry", 20, drinks=0), priest("Bela", 19, drinks=STACK))
        )
        self.assertEqual(comps[0].healer.name, "Adry")

    def test_a_shaman_with_drink_stays_behind_a_priest_without(self):
        shaman = member(
            "Bluk", 20, SHAMAN, talent_spells=RESTORATION_TALENT, drinks=3 * STACK
        )
        comps = guildrun.compositions(band(shaman, priest("Healy", drinks=0)))
        self.assertEqual(set(healers(comps)), {"Healy"})


class TheMemberReadCountsTheDrink(unittest.TestCase):
    def test_the_read_counts_drink_carried_and_not_banked(self):
        sql = guildfacts.MEMBERS_SQL
        self.assertIn(" AS drinks, ", sql)
        part = sql[: sql.index(" AS drinks, ")].rsplit("(SELECT COALESCE(SUM(", 1)[1]
        self.assertIn("it.spellcategory_1 = %d " % restsupply.DRINK_CATEGORY, part)
        self.assertIn("ci.slot BETWEEN 23 AND 38", part)
        self.assertIn("b.slot BETWEEN 19 AND 22", part)

    def test_a_row_without_the_column_is_unread(self):
        self.assertIsNone(priest("Adry").drinks)
        self.assertEqual(priest("Adry", drinks=7).drinks, 7)


if __name__ == "__main__":
    unittest.main()
