"""Sell-first rules for families at the bag floor near a vendor (#2571).

Invented family and seat names only (Oak, Ash, Elm).
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import bag_pressure
    import townerrand
    from test_guildsocial_bridge import bridge


class SellFirstKargathRules(unittest.TestCase):
    def test_rule1_run_wait_until_does_not_hold_when_bag_withheld_and_unlanded(self):
        unlanded = townerrand.State(ended=1000.0, unlanded=True)
        landed = townerrand.State(ended=1000.0, unlanded=False)

        # Without bag_withheld, unlanded errand still waits for the queued run as today.
        self.assertGreater(
            townerrand.run_wait_until(
                unlanded, 1100.0, run_queued=True, no_room=True, bag_withheld=False
            ),
            0.0,
        )
        # With bag_withheld=True and unlanded=True: breaks the mutual deadlock!
        self.assertEqual(
            townerrand.run_wait_until(
                unlanded,
                1100.0,
                run_queued=True,
                no_room=False,
                ordered=1050.0,
                bag_withheld=True,
            ),
            0.0,
        )
        # A landed errand that reached its town still respects the ordinary wait.
        self.assertGreater(
            townerrand.run_wait_until(
                landed, 1100.0, run_queued=True, no_room=False, bag_withheld=True
            ),
            0.0,
        )

    def test_rule2_sell_first_blocks_farther_bank_guild_bank_and_mail_walks(self):
        # Ash at 1 free slot (<=3) with 18 planned sales; vendor 45y away, Booty Bay bank 1200y away.
        self.assertTrue(
            bag_pressure.sell_first_blocks_walk(
                {"Oak": 10, "Ash": 1, "Elm": 8},
                {"Oak": 0, "Ash": 18, "Elm": 0},
                vendor_yards=45.0,
                target_yards=1200.0,
            )
        )
        # Target nearer than or equal to vendor: NOT blocked.
        self.assertFalse(
            bag_pressure.sell_first_blocks_walk(
                {"Oak": 10, "Ash": 1},
                {"Ash": 18},
                vendor_yards=80.0,
                target_yards=50.0,
            )
        )
        # Family with plenty of bag room (>3): NOT blocked.
        self.assertFalse(
            bag_pressure.sell_first_blocks_walk(
                {"Oak": 10, "Ash": 8},
                {"Ash": 18},
                vendor_yards=45.0,
                target_yards=1200.0,
            )
        )
        # Fewer than 3 planned sales: NOT blocked.
        self.assertFalse(
            bag_pressure.sell_first_blocks_walk(
                {"Oak": 10, "Ash": 1},
                {"Ash": 2},
                vendor_yards=45.0,
                target_yards=1200.0,
            )
        )

        # Bridge helper claims vendor and returns True when blocked.
        claimed = []

        async def fake_claim(self_obj, claimant, leader, aim, **kw):
            claimed.append((claimant, leader, aim))
            return True

        owner = types.SimpleNamespace(
            _claim_town_slot=types.MethodType(fake_claim, object())
        )
        with (
            mock.patch.object(
                bridge, "_present_members", return_value=["Oak", "Ash", "Elm"]
            ),
            mock.patch.dict(bridge._VENDOR_SELLABLE, {"Ash": 18}, clear=True),
            mock.patch.object(
                bridge,
                "_fetch_free_slots",
                return_value={"Oak": 10, "Ash": 1, "Elm": 8},
            ),
            mock.patch.object(bridge, "_nearest_vendor_yards", return_value=45.0),
        ):
            blocked = asyncio.run(
                bridge.Bridge._sell_first_yields_to_vendor(
                    owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                )
            )
        self.assertTrue(blocked)
        self.assertEqual(claimed, [("economy", "Oak", "vendor")])

    def test_rule3_nearby_member_within_150y_gets_own_vendor_walk_flame_crest_scene(
        self,
    ):
        # Flame Crest scene: Oak (leader) stands at the vendor (town.vendor=True);
        # Ash stands 87y away (<=150y) with planned sales and no aim -> Ash gets its own vendor walk!
        # Elm stands 300y away (>150y) -> NOT given a nearby walk.
        written = []
        candidates = [
            types.SimpleNamespace(holder="Ash"),
            types.SimpleNamespace(holder="Elm"),
        ]

        def fake_town(name):
            return types.SimpleNamespace(vendor=(name == "Oak"))

        def fake_yards(name):
            return {"Ash": 87.0, "Elm": 300.0}.get(name)

        def fake_write(errand):
            written.append((errand.character, errand.travel_npc))
            return True

        owner = types.SimpleNamespace()
        with (
            mock.patch.object(
                bridge, "_members_inside_instance", return_value=frozenset()
            ),
            mock.patch.object(
                bridge, "_economy_aimable", side_effect=lambda _c, ns, _i: list(ns)
            ),
            mock.patch.object(bridge, "_fetch_town", side_effect=fake_town),
            mock.patch.object(bridge, "_nearest_vendor_yards", side_effect=fake_yards),
            mock.patch.object(bridge, "_current_travel_npc", return_value=""),
            mock.patch.object(bridge, "_write_trade_errand", side_effect=fake_write),
        ):
            count = asyncio.run(
                bridge.Bridge._aim_nearby_vendor_sellers(
                    owner, candidates, "Oak", in_run=False
                )
            )
        self.assertEqual(count, 1)
        self.assertEqual(written, [("Ash", "vendor")])

        # In a run or raid (in_run=True): nobody is aimed.
        written.clear()
        count_run = asyncio.run(
            bridge.Bridge._aim_nearby_vendor_sellers(
                owner, candidates, "Oak", in_run=True
            )
        )
        self.assertEqual(count_run, 0)
        self.assertEqual(written, [])


if __name__ == "__main__":
    unittest.main()
