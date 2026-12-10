"""Buying the Smoked Bear Meat recipe manual, which no errand writes yet.

infra#1337. `Smoked Bear Meat` (spell 8607) is taught by a manual bought from
a vendor - Drac Roughcut 1465 (Alliance) and Andrew Hilbert 3556 (Horde) -
and nothing on the site writes the purchase errand. mod-overseer reads
`overseer_roster.buy_recipe_item` (`<item entry>:<vendor entry>`), walks the
character to that vendor, buys and uses the manual, and clears the column on
success or refusal. This module decides who buys what and writes the column.

Nothing here has been run against a live worldserver, and nothing in this file
claims it has. The bridge pass is pinned by source text, the same way
tests/test_learnaim.py pins `_reconcile_learn_aims`.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import recipemanual  # noqa: E402

BRIDGE = pathlib.Path(__file__).resolve().parents[1] / "bridge.py"


def row(character, **kw):
    return recipemanual.Row(character=character, **kw)


class TheConstantsAgree(unittest.TestCase):
    def test_the_manual_ids_are_the_whowhead_ones(self):
        self.assertEqual(recipemanual.MANUAL_ITEM, 6892)
        self.assertEqual(recipemanual.SPELL, 8607)
        self.assertEqual(recipemanual.MANUAL_RANK, 40)
        self.assertEqual(recipemanual.ROUTE_TOP, 119)
        self.assertEqual(recipemanual.COPPER, 250)

    def test_the_two_vendors_are_alliance_and_horde(self):
        self.assertEqual(
            recipemanual.VENDORS[recipemanual.ALLIANCE], ("Drac Roughcut", 1465)
        )
        self.assertEqual(
            recipemanual.VENDORS[recipemanual.HORDE], ("Andrew Hilbert", 3556)
        )

    def test_faction_splits_like_core(self):
        self.assertEqual(recipemanual.faction(1), recipemanual.ALLIANCE)
        self.assertEqual(recipemanual.faction(2), recipemanual.HORDE)
        self.assertEqual(recipemanual.faction(99), "")

    def test_vendor_entry_picks_the_factions_seller(self):
        self.assertEqual(recipemanual.vendor_entry(1), 1465)
        self.assertEqual(recipemanual.vendor_entry(2), 3556)
        self.assertEqual(recipemanual.vendor_entry(99), 0)


class TheGatesDecideWhoBuys(unittest.TestCase):
    def eligible(self, character="Grug", **kw):
        base = dict(
            character=character,
            cooking=75,
            race=1,
            money=500,
            spell_8607=0,
            item_6892=0,
            buy_recipe_item="",
            travel_npc="",
            learn_skill=0,
            unlearn_skill=0,
            craft_spell=0,
        )
        base.update(kw)
        return row(**base)

    def test_a_character_below_the_manuals_rank_is_held_back(self):
        p = recipemanual.plan([self.eligible(cooking=39)])
        self.assertEqual((), p.purchases)

    def test_a_character_above_the_route_top_is_held_back(self):
        p = recipemanual.plan([self.eligible(cooking=120)])
        self.assertEqual((), p.purchases)

    def test_cooking_at_the_manuals_rank_is_eligible(self):
        p = recipemanual.plan([self.eligible(cooking=40)])
        self.assertEqual(("Grug",), tuple(p.character for p in p.purchases))

    def test_cooking_at_the_route_top_is_eligible(self):
        p = recipemanual.plan([self.eligible(cooking=119)])
        self.assertEqual(("Grug",), tuple(p.character for p in p.purchases))

    def test_an_alliance_character_buys_from_drac_roughcut(self):
        p = recipemanual.plan([self.eligible(race=1)])
        self.assertEqual(("6892:1465",), tuple(p.buy_recipe_item for p in p.purchases))

    def test_a_horde_character_buys_from_andrew_hilbert(self):
        p = recipemanual.plan([self.eligible(race=2)])
        self.assertEqual(("6892:3556",), tuple(p.buy_recipe_item for p in p.purchases))

    def test_an_unknown_race_is_held_back(self):
        p = recipemanual.plan([self.eligible(race=99)])
        self.assertEqual((), p.purchases)

    def test_the_spell_known_means_no_manual(self):
        p = recipemanual.plan([self.eligible(spell_8607=1)])
        self.assertEqual((), p.purchases)

    def test_the_manual_carried_means_no_manual(self):
        p = recipemanual.plan([self.eligible(item_6892=1)])
        self.assertEqual((), p.purchases)

    def test_short_of_the_price_is_held_back(self):
        p = recipemanual.plan([self.eligible(money=249)])
        self.assertEqual((), p.purchases)

    def test_the_price_covers_the_manual(self):
        p = recipemanual.plan([self.eligible(money=250)])
        self.assertEqual(("Grug",), tuple(p.character for p in p.purchases))

    def test_an_errand_in_flight_holds_back_each_column(self):
        for column, value in (
            ("buy_recipe_item", "6892:1465"),
            ("travel_npc", "vendor"),
            ("learn_skill", 129),
            ("unlearn_skill", 129),
            ("craft_spell", 8607),
        ):
            p = recipemanual.plan([self.eligible(**{column: value})])
            self.assertEqual((), p.purchases, column)

    def test_multiple_eligible_charistics_each_get_a_purchase(self):
        p = recipemanual.plan(
            [
                self.eligible(character="Grug", race=1),
                self.eligible(character="Grog", race=2),
            ]
        )
        self.assertEqual(("Grug", "Grog"), tuple(p.character for p in p.purchases))
        self.assertEqual(
            ("6892:1465", "6892:3556"),
            tuple(p.buy_recipe_item for p in p.purchases),
        )


class TheStatementsAreCompareAndSwaps(unittest.TestCase):
    def test_the_purchase_only_lands_on_an_idle_row(self):
        p = recipemanual.plan([row("Grug", cooking=75, race=1, money=500)])
        sql, params = recipemanual.statements(p)[0]
        self.assertIn("SET buy_recipe_item = %s", sql)
        self.assertIn("WHERE name = %s", sql)
        self.assertIn("AND buy_recipe_item = ''", sql)
        self.assertIn("AND travel_npc = ''", sql)
        self.assertIn("AND learn_skill = 0", sql)
        self.assertIn("AND unlearn_skill = 0", sql)
        self.assertIn("AND craft_spell = 0", sql)
        self.assertEqual(("6892:1465", "Grug"), params)

    def test_no_name_no_vendor_no_entry_is_interpolated(self):
        p = recipemanual.plan(
            [
                row("Grug", cooking=75, race=1, money=500),
                row("Grog", cooking=75, race=2, money=500),
            ]
        )
        for sql, _ in recipemanual.statements(p):
            for value in (
                "Grug",
                "Grog",
                "6892",
                "1465",
                "3556",
                recipemanual.ALLIANCE,
                recipemanual.HORDE,
            ):
                self.assertNotIn(value, sql)

    def test_nothing_to_do_is_no_statements_at_all(self):
        self.assertEqual([], recipemanual.statements(recipemanual.Plan()))

    def test_the_writes_are_bound(self):
        p = recipemanual.plan([row("Grug", cooking=75, race=1, money=500)])
        sql, params = recipemanual.statements(p)[0]
        self.assertEqual(sql.count("%s"), 2)
        self.assertEqual(len(params), 2)


class TheReportSaysWhatHappened(unittest.TestCase):
    def test_a_purchase_names_the_character_and_the_seller(self):
        p = recipemanual.plan(
            [
                row("Grug", cooking=75, race=1, money=500),
                row("Grog", cooking=75, race=2, money=500),
            ]
        )
        line = recipemanual.report(p)
        self.assertIn("Grug", line)
        self.assertIn("Grog", line)
        self.assertIn("Drac Roughcut", line)
        self.assertIn("Andrew Hilbert", line)

    def test_silence_is_the_empty_answer(self):
        self.assertEqual("", recipemanual.report(recipemanual.Plan()))


class TheBridgeReallyRunsIt(unittest.TestCase):
    """A pure module with no caller is the failure this one exists to fix,
    arrived at from the other side: the purchase was decided, correct and
    uncalled, until this pass wrote `buy_recipe_item`."""

    @classmethod
    def setUpClass(cls):
        cls.source = BRIDGE.read_text(encoding="utf-8", errors="replace")

    def test_the_bridge_imports_the_module(self):
        self.assertIn("import recipemanual", self.source)

    def test_the_pass_exists_and_is_called(self):
        self.assertIn("async def _reconcile_recipe_manuals(self)", self.source)
        self.assertIn("await self._reconcile_recipe_manuals()", self.source)

    def test_it_runs_on_the_protect_cycle(self):
        cycle = self.source[self.source.index("async def _protect_characters(self)") :]
        cycle = cycle[: cycle.index("async def _share_quests_loop")]
        self.assertIn("await self._reconcile_recipe_manuals()", cycle)

    def test_it_runs_after_the_learn_aims(self):
        cycle = self.source[self.source.index("async def _protect_characters(self)") :]
        cycle = cycle[: cycle.index("async def _share_quests_loop")]
        at = cycle.index("await self._reconcile_recipe_manuals()")
        self.assertLess(cycle.index("await self._reconcile_learn_aims()"), at)

    def test_it_holds_back_while_a_campaign_owns_the_traveller(self):
        method = self.source[
            self.source.index("async def _reconcile_recipe_manuals(self)") :
        ]
        method = method[: method.index("async def _conjure")]
        self.assertIn("_town_slot.learn_waits", method)

    def test_the_writes_are_the_pure_modules_own(self):
        self.assertIn("recipemanual.statements(plan)", self.source)
        self.assertIn("_run_recipe_manual_plan", self.source)

    def test_the_reads_are_guarded_for_a_realm_without_them(self):
        rows = self.source[self.source.index("def _recipe_manual_rows()") :]
        rows = rows[: rows.index("def _derived_errand_traveller()")]
        self.assertIn("(1054, 1146)", rows)
        helper = self.source[self.source.index("def _values_by_name(cur,") :]
        helper = helper[: helper.index("def _recipe_manual_rows()")]
        self.assertIn("(1054, 1146)", helper)
        # The table is interpolated into the SQL (a fixed literal chosen by the
        # caller, never a value), so the source names the pattern, not each table.
        self.assertIn("FROM %s", helper)
        for table in (
            "characters",
            "character_skills",
            "character_spell",
            "character_inventory",
        ):
            self.assertIn(table, self.source, table)

    def test_the_writes_are_guarded_for_a_realm_without_them(self):
        block = self.source[
            self.source.index("def _run_recipe_manual_plan(statements)") :
        ]
        block = block[: block.index("def _head_now()")]
        self.assertIn("(1054, 1146)", block)


if __name__ == "__main__":
    unittest.main()
