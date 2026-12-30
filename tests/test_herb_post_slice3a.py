"""Tests for #2410 Slice 3a: bags-first herb posting to family alchemists."""

from __future__ import annotations

import unittest

import guildjobs
import lowrung


def _item(guid, entry, name, count, subclass=9, sell_price=10):
    # subclass 9 = Herb in WoW trade goods (class 7)
    return guildjobs.Carried(
        guid=guid,
        entry=entry,
        name=name,
        count=count,
        item_class=7,
        subclass=subclass,
        sell_price=sell_price,
    )


def _member(
    name,
    guild="Cave",
    role=guildjobs.RAIDER,
    level=60,
    money=1000,
    map_id=1,
    in_combat=False,
    carried=(),
):
    return guildjobs.Member(
        name=name,
        guild=guild,
        role=role,
        level=level,
        money=money,
        map_id=map_id,
        x=0.0,
        y=0.0,
        online=True,
        alive=True,
        in_combat=in_combat,
        eligible=True,
        carried=tuple(carried),
    )


class TestSlice3aConsumesAt(unittest.TestCase):
    def test_mageroyal_routes_to_uzza_at_70_and_ugga_at_93_via_fallbacks(self):
        # 2331 Minor Mana Potion (30-84) and 3171 Elixir of Wisdom (90-109)
        # both use Mageroyal (785).
        self.assertTrue(guildjobs.consumes_at(guildjobs.ALCHEMY, 70, 785))
        self.assertTrue(guildjobs.consumes_at(guildjobs.ALCHEMY, 93, 785))
        # Briarthorn (2450) is also eaten at 93 (3171 Elixir of Wisdom + 2337).
        self.assertTrue(guildjobs.consumes_at(guildjobs.ALCHEMY, 93, 2450))
        # Below 30, Mageroyal is not yet castable.
        self.assertFalse(guildjobs.consumes_at(guildjobs.ALCHEMY, 10, 785))


class TestSlice3aRaiderEarlyCrafterPost(unittest.TestCase):
    def test_idle_raider_dakk_posts_peacebloom_and_silverleaf_early(self):
        dakk = _member(
            "Dakk",
            guild="Cave",
            role=guildjobs.RAIDER,
            map_id=1,
            carried=(
                _item(1, 2447, "Peacebloom", 20),
                _item(2, 2447, "Peacebloom", 13),
                _item(3, 765, "Silverleaf", 20),
            ),
        )
        crafters = {"Cave": {guildjobs.ALCHEMY: [("Ugga", 93)]}}
        step = guildjobs.crafter_post_first(
            dakk,
            crafters,
            "Grug",
            kept=None,
            recent={},
            cap=1000.0,
            starved_herbs=frozenset({2447}),
        )
        self.assertIsNotNone(step)
        self.assertEqual(step.holder, "Dakk")
        self.assertEqual(step.action, "post")
        # Both Peacebloom stacks (20 and 13) + Silverleaf route to Ugga.
        cmds = [r.command for r in step.rows]
        self.assertIn("send item:1 subject:%s" % guildjobs.POST_SUBJECT, cmds)
        self.assertIn("send item:2 subject:%s" % guildjobs.POST_SUBJECT, cmds)
        self.assertTrue(all(r.target_arg == "Ugga" for r in step.rows))

    def test_raider_blocked_when_raid_called_in_run_or_in_combat(self):
        crafters = {"Cave": {guildjobs.ALCHEMY: [("Ugga", 93)]}}
        dakk = _member(
            "Dakk",
            guild="Cave",
            role=guildjobs.RAIDER,
            map_id=1,
            carried=(_item(1, 2447, "Peacebloom", 20),),
        )
        # Called to a raid -> blocked.
        self.assertIsNone(
            guildjobs.crafter_post_first(
                dakk,
                crafters,
                "Grug",
                kept=None,
                recent={},
                cap=1000.0,
                raid_called=frozenset({"Dakk"}),
                starved_herbs=frozenset({2447}),
            )
        )
        # In a dungeon/raid instance (map_id=229) -> blocked.
        dakk_in_run = _member(
            "Dakk",
            guild="Cave",
            role=guildjobs.RAIDER,
            map_id=229,
            carried=(_item(1, 2447, "Peacebloom", 20),),
        )
        self.assertIsNone(
            guildjobs.crafter_post_first(
                dakk_in_run,
                crafters,
                "Grug",
                kept=None,
                recent={},
                cap=1000.0,
                starved_herbs=frozenset({2447}),
            )
        )
        # In combat -> blocked.
        dakk_combat = _member(
            "Dakk",
            guild="Cave",
            role=guildjobs.RAIDER,
            map_id=1,
            in_combat=True,
            carried=(_item(1, 2447, "Peacebloom", 20),),
        )
        self.assertIsNone(
            guildjobs.crafter_post_first(
                dakk_combat,
                crafters,
                "Grug",
                kept=None,
                recent={},
                cap=1000.0,
                starved_herbs=frozenset({2447}),
            )
        )


class TestSlice3aPostageExemptionOnlyWhenStarved(unittest.TestCase):
    def test_cheap_herb_exempt_from_postage_floor_only_when_starved_and_at_least_5(
        self,
    ):
        # Snotgob (MAINTENANCE) holds 5 Peacebloom (50c < 4*30c postage floor).
        snotgob = _member(
            "Snotgob",
            guild="Bonkers",
            role=guildjobs.MAINTENANCE,
            map_id=1,
            carried=(_item(10, 2447, "Peacebloom", 5, sell_price=10),),
        )
        crafters = {"Bonkers": {guildjobs.ALCHEMY: [("Uzza", 70)]}}
        # Not starved -> blocked by worth_its_postage.
        step_unstarved = guildjobs.crafter_post_first(
            snotgob,
            crafters,
            "Zug",
            kept=None,
            recent={},
            cap=1000.0,
            starved_herbs=frozenset(),
        )
        self.assertIsNone(step_unstarved)

        # Starved for Peacebloom (2447) with >=5 together -> exempt and posted to Uzza.
        step_starved = guildjobs.crafter_post_first(
            snotgob,
            crafters,
            "Zug",
            kept=None,
            recent={},
            cap=1000.0,
            starved_herbs=frozenset({2447}),
        )
        self.assertIsNotNone(step_starved)
        self.assertEqual(step_starved.rows[0].target_arg, "Uzza")

    def test_starved_herb_threshold_blocks_4_and_posts_5(self):
        crafters = {"Bonkers": {guildjobs.ALCHEMY: [("Uzza", 70)]}}
        for role in (guildjobs.MAINTENANCE, guildjobs.RAIDER):
            with self.subTest(role=role):
                # 4 starved herbs total (2 + 2) -> below STARVED_HERB_POST_MIN (5): blocked.
                four = _member(
                    "Lipgloss",
                    guild="Bonkers",
                    role=role,
                    map_id=1,
                    carried=(
                        _item(21, 2447, "Peacebloom", 2, sell_price=10),
                        _item(22, 765, "Silverleaf", 2, sell_price=10),
                    ),
                )
                self.assertIsNone(
                    guildjobs.crafter_post_first(
                        four,
                        crafters,
                        "Zug",
                        kept=None,
                        recent={},
                        cap=1000.0,
                        starved_herbs=frozenset({2447, 765}),
                    )
                )
                # 5 starved herbs total (3 + 2) -> meets STARVED_HERB_POST_MIN (5): posts both.
                five = _member(
                    "Lipgloss",
                    guild="Bonkers",
                    role=role,
                    map_id=1,
                    carried=(
                        _item(21, 2447, "Peacebloom", 3, sell_price=10),
                        _item(22, 765, "Silverleaf", 2, sell_price=10),
                    ),
                )
                step = guildjobs.crafter_post_first(
                    five,
                    crafters,
                    "Zug",
                    kept=None,
                    recent={},
                    cap=1000.0,
                    starved_herbs=frozenset({2447, 765}),
                )
                self.assertIsNotNone(step)
                self.assertEqual(len(step.rows), 2)
                self.assertTrue(all(r.target_arg == "Uzza" for r in step.rows))


class TestLowRungStarvedHerbsHelper(unittest.TestCase):
    def test_starved_herbs_extracts_only_herb_rungs(self):
        starved = {
            "Bonkers": {2447: 15, 2835: 133, 2934: 52, 785: 0},
            "Cave": {2447: 26, 2450: 10},
        }
        got = lowrung.starved_herbs(starved)
        self.assertEqual(got["Bonkers"], frozenset({2447}))
        self.assertEqual(got["Cave"], frozenset({2447, 2450}))


if __name__ == "__main__":
    unittest.main()
