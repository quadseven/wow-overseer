"""Tests for honor-bought raid combat potions (18839 / 18841, #2425)."""

from __future__ import annotations

import unittest
from dataclasses import replace

import classquest
import guildjobs
import itemplan
import raidsupply
from test_guildjobs import member, stack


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
    grouped: bool = False,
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
        grouped=grouped,
    )


def _away(name: str, **over):
    """A Horde seat in Tanaris: Orgrimmar's continent, far from its vendor."""
    seat = _seat(name, zone_id=440, **{k: v for k, v in over.items() if k == "carried"})
    rest = {k: v for k, v in over.items() if k != "carried"}
    return replace(seat, x=-7000.0, y=-3700.0, **rest)


class HonorPotionStepTests(unittest.TestCase):
    def test_horde_warrior_in_orgrimmar_buys_ten_combat_healing_potions(self):
        m = _seat("Bram", race=2, class_id=1, map_id=1, zone_id=1637, free_slots=9)
        step = guildjobs.honor_potion_step(m, (), 20000)
        self.assertIsNotNone(step)
        self.assertEqual(guildjobs.HONOR_POTION_ACTION, step.action)
        self.assertEqual("walk-to-vendor item:18839 max:20000", step.walk.command)
        self.assertEqual(
            ("entry:18839 count:10 max:10000 honor:10",),
            tuple(r.command for r in step.rows),
        )
        self.assertEqual("Brave Stonehide", step.goal)

    def test_horde_priest_in_orgrimmar_buys_healing_and_mana_in_one_visit(self):
        m = _seat("Sera", race=5, class_id=5, map_id=1, zone_id=1637, free_slots=10)
        step = guildjobs.honor_potion_step(m, (), 600)
        self.assertIsNotNone(step)
        self.assertEqual(
            (
                "entry:18839 count:10 max:10000 honor:10",
                "entry:18841 count:10 max:10000 honor:10",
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

    def test_never_crosses_a_continent(self):
        # A Horde seat in the Eastern Kingdoms, an Alliance seat in Kalimdor.
        for seat in (
            _seat("East", race=2, map_id=0, zone_id=1519),
            _seat("West", race=1, map_id=1, zone_id=1637),
        ):
            self.assertIsNone(guildjobs.honor_potion_step(seat, (), 20000))

    def test_a_seat_elsewhere_on_the_vendors_continent_walks_there(self):
        far = classquest.FarSlots(1)
        step = guildjobs.honor_potion_step(_away("Tanaris"), (), 20000, far)
        self.assertEqual("walk-to-vendor item:18839 max:20000", step.walk.command)
        self.assertEqual({"Tanaris"}, far.holders)

    def test_a_far_walk_waits_for_a_free_slot_and_a_far_cap(self):
        full = classquest.FarSlots(0)
        self.assertIsNone(
            guildjobs.honor_potion_step(_away("Tanaris"), (), 20000, full)
        )
        # The module takes no walk of that length under the near cap.
        self.assertIsNone(guildjobs.honor_potion_step(_away("Tanaris"), (), 600))

    def test_a_seat_in_a_group_buys_in_the_city_and_walks_nowhere(self):
        self.assertIsNone(
            guildjobs.honor_potion_step(_away("Led", grouped=True), (), 20000)
        )
        self.assertIsNone(
            guildjobs.honor_potion_step(_away("Led", follows=True), (), 20000)
        )
        self.assertIsNotNone(
            guildjobs.honor_potion_step(_seat("Led", grouped=True), (), 20000)
        )

    def test_a_far_walk_is_not_made_for_a_few_potions(self):
        def step(maker, held):
            carried = (stack(1, raidsupply.COMBAT_HEALING, held, 1, 0),)
            return guildjobs.honor_potion_step(
                maker("Half", carried=carried), (), 20000
            )

        self.assertIsNone(step(_away, 6))
        self.assertIsNotNone(step(_away, 5))
        self.assertEqual(
            ("entry:18839 count:4 max:4000 honor:4",),
            tuple(r.command for r in step(_seat, 6).rows),
        )
        self.assertIsNone(step(_seat, 10))

    def test_a_failed_walk_doubles_the_wait(self):
        def rows(*ages):
            return tuple(
                guildjobs.Recent(
                    "Tanaris", guildjobs.HONOR_POTION_ACTION, age, "error", walk=True
                )
                for age in ages
            )

        def step(recent):
            return guildjobs.honor_potion_step(_away("Tanaris"), recent, 20000)

        self.assertIsNone(step(rows(59)))
        self.assertIsNotNone(step(rows(60)))
        self.assertIsNone(step(rows(60, 200)))
        self.assertIsNotNone(step(rows(120, 200)))

    def test_two_free_slots_are_left(self):
        def step(free, **over):
            return guildjobs.honor_potion_step(
                _seat("Bags", free_slots=free, **over), (), 20000
            )

        self.assertIsNone(step(2))
        self.assertIsNotNone(step(3))
        # A priest needs a slot for each kind.
        self.assertIsNone(step(3, class_id=5))
        self.assertIsNotNone(step(4, class_id=5))

    def test_a_seat_short_of_honor_or_gold_does_not_buy(self):
        self.assertIsNone(
            guildjobs.honor_potion_step(_seat("NoHonor", honor=9), (), 600)
        )
        self.assertIsNone(
            guildjobs.honor_potion_step(_seat("NoGold", money=9999), (), 600)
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
