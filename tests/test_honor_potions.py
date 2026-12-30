"""Tests for honor-bought raid combat potions (18839 / 18841, #2425)."""

from __future__ import annotations

import unittest

import guildjobs
import itemplan
import raidsupply
from test_guildjobs import member


def _seat(
    name: str,
    *,
    race: int = 2,
    class_id: int = 1,
    tree: str = "",
    map_id: int = 1,
    zone_id: int = 1637,
    free_slots: int = 12,
    honor: int = 100,
    money: int = 50000,
    carried=(),
    guild: str = "GuildA",
):
    return member(
        name,
        role=guildjobs.RAIDER,
        guild=guild,
        level=60,
        race=race,
        class_id=class_id,
        tree=tree,
        map_id=map_id,
        zone_id=zone_id,
        free_slots=free_slots,
        honor=honor,
        money=money,
        carried=tuple(carried),
    )


class HonorPotionStepTests(unittest.TestCase):
    def test_horde_warrior_in_orgrimmar_buys_five_combat_healing_potions(self):
        m = _seat("Bram", race=2, class_id=1, map_id=1, zone_id=1637, free_slots=9)
        step = guildjobs.honor_potion_step(m, (), 20000)
        self.assertIsNotNone(step)
        self.assertEqual(guildjobs.HONOR_POTION_ACTION, step.action)
        self.assertEqual("walk-to-vendor item:18839 max:20000", step.walk.command)
        self.assertEqual(
            ("entry:18839 count:5 max:5000 honor:5",),
            tuple(r.command for r in step.rows),
        )
        self.assertEqual("Brave Stonehide", step.goal)

    def test_horde_priest_in_orgrimmar_buys_healing_and_mana_in_one_visit(self):
        m = _seat("Sera", race=5, class_id=5, map_id=1, zone_id=1637, free_slots=10)
        step = guildjobs.honor_potion_step(m, (), 600)
        self.assertIsNotNone(step)
        self.assertEqual(
            (
                "entry:18839 count:5 max:5000 honor:5",
                "entry:18841 count:5 max:5000 honor:5",
            ),
            tuple(r.command for r in step.rows),
        )

    def test_alliance_caster_in_stormwind_buys_from_biggins(self):
        m = _seat("Aellen", race=1, class_id=8, map_id=0, zone_id=1519, free_slots=10)
        step = guildjobs.honor_potion_step(m, (), 600)
        self.assertIsNotNone(step)
        self.assertEqual("Master Sergeant Biggins", step.goal)
        self.assertEqual(2, len(step.rows))

    def test_never_crosses_continent_or_leaves_non_capital_zone(self):
        # Horde seat in Eastern Kingdoms or in Tanaris (not Orgrimmar) does not buy.
        self.assertIsNone(
            guildjobs.honor_potion_step(
                _seat("East", race=2, map_id=0, zone_id=1519), (), 600
            )
        )
        self.assertIsNone(
            guildjobs.honor_potion_step(
                _seat("Tanaris", race=2, map_id=1, zone_id=440), (), 600
            )
        )

    def test_respects_bag_floor_honor_and_gold(self):
        # At floor (8) needing 1 new slot -> refused.
        self.assertIsNone(
            guildjobs.honor_potion_step(_seat("Full", free_slots=8), (), 600)
        )
        # Priest at 9 needing 2 new slots -> would drop to 7 (< 8) -> refused.
        self.assertIsNone(
            guildjobs.honor_potion_step(
                _seat("Tight", class_id=5, free_slots=9), (), 600
            )
        )
        # Short on honor or copper -> refused.
        self.assertIsNone(
            guildjobs.honor_potion_step(_seat("NoHonor", honor=4), (), 600)
        )
        self.assertIsNone(
            guildjobs.honor_potion_step(_seat("NoGold", money=4999), (), 600)
        )

    def test_at_most_six_buyers_per_guild_per_pass(self):
        crew = [_seat("Seat%02d" % i) for i in range(8)]
        plan = guildjobs.plan(crew)
        bought = [s for s in plan.steps if s.action == guildjobs.HONOR_POTION_ACTION]
        self.assertEqual(6, len(bought))


class RaidSupplyAndBagPlanPotionTests(unittest.TestCase):
    def test_raidsupply_counts_combat_and_superior_potions_by_heal_and_mana(self):
        # 7 Combat Healing (800 avg) = 4 Major Healing (1400 avg);
        # 3 Combat Mana (1200 avg) = 2 Major Mana (1800 avg).
        have = {
            raidsupply.MAJOR_HEALING: 2,
            raidsupply.COMBAT_HEALING: 7,
            raidsupply.SUPERIOR_HEALING: 7,
            raidsupply.MAJOR_MANA: 1,
            raidsupply.COMBAT_MANA: 3,
            raidsupply.SUPERIOR_MANA: 3,
        }
        self.assertEqual(10, raidsupply.potion_have(raidsupply.MAJOR_HEALING, have))
        self.assertEqual(5, raidsupply.potion_have(raidsupply.MAJOR_MANA, have))

        raiders = [raidsupply.Raider("Sera", raidsupply.HEALER, class_id=5)]
        lines = {
            line.entry: line for line in raidsupply.supply_lines(raiders, have, {})
        }
        self.assertEqual(10, lines[raidsupply.MAJOR_HEALING].have)
        self.assertEqual(5, lines[raidsupply.MAJOR_MANA].have)

    def test_itemplan_keeps_combat_potions_in_bags_neither_sold_nor_banked(self):
        me = itemplan.Member("Bram", "GuildA", level=60, class_id=1, carried_slots=16)
        stacks = [
            itemplan.Stack(
                holder="Bram",
                loc="carried",
                entry=raidsupply.COMBAT_HEALING,
                name="Combat Healing Potion",
                item_class=itemplan.C_CONSUMABLE,
                subclass=1,
                quality=1,
                count=5,
                sell=250,
                bind=0,
                stackable=20,
                index=0,
            ),
            itemplan.Stack(
                holder="Bram",
                loc="carried",
                entry=raidsupply.COMBAT_MANA,
                name="Combat Mana Potion",
                item_class=itemplan.C_CONSUMABLE,
                subclass=1,
                quality=1,
                count=5,
                sell=250,
                bind=0,
                stackable=20,
                index=1,
            ),
        ]
        # Fill remaining 14 slots with sellable grey junk so bags are full.
        for i in range(14):
            stacks.append(
                itemplan.Stack(
                    holder="Bram",
                    loc="carried",
                    entry=9000 + i,
                    name="Grey Junk %d" % i,
                    item_class=itemplan.C_MISC,
                    subclass=0,
                    quality=0,
                    count=1,
                    sell=100,
                    bind=0,
                    stackable=1,
                    index=2 + i,
                )
            )
        plan = itemplan.plan(stacks, [me], itemplan.Context())
        by_entry = {d.entry: d for d in plan.decisions}
        self.assertEqual(itemplan.KEEP_CARRY, by_entry[raidsupply.COMBAT_HEALING].route)
        self.assertEqual(itemplan.KEEP_CARRY, by_entry[raidsupply.COMBAT_MANA].route)


if __name__ == "__main__":
    unittest.main()
