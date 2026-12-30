"""The forecast counts the bought half of a recipe as well as the gathered half.

A potion eats an herb and a vial, a belt eats cloth and thread. The forecast
read only what is gathered, so a vial was a material "no rung eats": the sale
pass sold it to the vendor the next craft errand buys it from.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import bankforecast as bf  # noqa: E402
import craft  # noqa: E402
import guildjobs  # noqa: E402
import lowrung  # noqa: E402
import vendorsale  # noqa: E402

ALCHEMY = 171
TAILORING = 197
EMPTY_VIAL = 3371
COARSE_THREAD = 2320
VIAL = bf.Item(EMPTY_VIAL, "Empty Vial", 7, 11, 1, 20, 1)

ALCHEMIST = bf.Member("Brewer", 40, {ALCHEMY: 1}, family=True)
MASTER = bf.Member("Master", 60, {ALCHEMY: 300}, family=True)


def forecast(member, count):
    """As bankforecast.read: what a member carries is judged beside the rungs."""
    return bf.plan(
        (),
        {EMPTY_VIAL: VIAL},
        (member,),
        {EMPTY_VIAL: count},
        carried={member.name: {EMPTY_VIAL: count}},
        entries=bf.LADDER_ENTRIES | {EMPTY_VIAL},
    )


class TheBoughtHalfIsEaten(unittest.TestCase):
    def test_every_bought_reagent_of_every_rung_is_a_ladder_entry(self):
        missing = {
            (recipe.spell_id, entry)
            for recipes in craft.RECIPES.values()
            for recipe in recipes
            for entry, _n in guildjobs.bought_reagents(recipe.spell_id)
            if entry not in bf.LADDER_ENTRIES
        }
        self.assertEqual(set(), missing)

    def test_a_first_rung_alchemist_eats_vials(self):
        rung, _ladder = bf.climb(ALCHEMY, 1, 300)
        self.assertGreater(rung.get(EMPTY_VIAL, 0), 0)

    def test_the_units_per_cast_are_counted(self):
        # Two Coarse Thread a cast on spell 3756, one on 8776.
        self.assertIn((COARSE_THREAD, 2), bf._eats(3756))
        self.assertIn((COARSE_THREAD, 1), bf._eats(8776))

    def test_no_entry_is_counted_twice_for_one_cast(self):
        for recipes in craft.RECIPES.values():
            for recipe in recipes:
                bought = [e for e, _n in guildjobs.bought_reagents(recipe.spell_id)]
                eaten = [e for e, _n in bf._eats(recipe.spell_id)]
                for entry in bought:
                    self.assertEqual(1, eaten.count(entry), (recipe.spell_id, entry))


class TheSalePassKeepsWhatTheNextCraftBuys(unittest.TestCase):
    def verdict(self, member, count):
        judge = vendorsale.Judge(
            level=member.level,
            reserved=forecast(member, count).reserved,
            trades=frozenset({ALCHEMY}),
        )
        return vendorsale._forecast_verdict(VIAL, judge)

    def test_an_alchemist_on_a_vial_rung_keeps_its_vials(self):
        sold, why = self.verdict(ALCHEMIST, 5)
        self.assertEqual(vendorsale.KEEP, sold, why)

    def test_a_finished_alchemist_lets_them_go(self):
        sold, why = self.verdict(MASTER, 5)
        self.assertEqual(vendorsale.SELL, sold, why)

    def test_a_pile_past_the_target_is_let_go(self):
        sold, why = self.verdict(ALCHEMIST, 5000)
        self.assertEqual(vendorsale.SELL, sold, why)

    def test_a_shortfall_of_vials_sends_nobody_into_the_field(self):
        self.assertNotIn(EMPTY_VIAL, lowrung.RUNGS)


if __name__ == "__main__":
    unittest.main()
