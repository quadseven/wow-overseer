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

        # Bridge helper claims vendor and returns True when blocked, then ends after 45m
        # or on an empty vendor visit and stays on 2h cooldown until a sale lands.
        claimed = []
        clock = [1000.0]

        async def fake_claim(self_obj, claimant, leader, aim, **kw):
            claimed.append((claimant, leader, aim))
            return True

        owner = types.SimpleNamespace(
            _claim_town_slot=types.MethodType(fake_claim, object())
        )
        with (
            mock.patch.dict(bridge._SELL_FIRST_STATE, clear=True),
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
            mock.patch.object(bridge.time, "monotonic", side_effect=lambda: clock[0]),
        ):
            blocked = asyncio.run(
                bridge.Bridge._sell_first_yields_to_vendor(
                    owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                )
            )
            self.assertTrue(blocked)
            self.assertEqual(claimed, [("economy", "Oak", "vendor")])

            # Bound 1a: after 45 minutes with no sale, yield ends and enters 2h cooldown.
            clock[0] = 1000.0 + bag_pressure.SELL_FIRST_WINDOW_SECONDS
            self.assertFalse(
                asyncio.run(
                    bridge.Bridge._sell_first_yields_to_vendor(
                        owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                    )
                )
            )
            clock[0] += 3600.0
            self.assertFalse(
                asyncio.run(
                    bridge.Bridge._sell_first_yields_to_vendor(
                        owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                    )
                )
            )
            # A sale landing clears cooldown so sell-first may begin again.
            bridge._note_vendor_wait_progress(["Oak", "Ash", "Elm"], 1)
            self.assertTrue(
                asyncio.run(
                    bridge.Bridge._sell_first_yields_to_vendor(
                        owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                    )
                )
            )
            # Bound 1b: an empty vendor visit ends the yield immediately for 2h.
            bridge._note_vendor_wait_empty_trip(
                ["Oak", "Ash", "Elm"], now=clock[0], kind="vendor"
            )
            self.assertFalse(
                asyncio.run(
                    bridge.Bridge._sell_first_yields_to_vendor(
                        owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                    )
                )
            )
            clock[0] += bag_pressure.SELL_FIRST_COOLDOWN_SECONDS
            self.assertTrue(
                asyncio.run(
                    bridge.Bridge._sell_first_yields_to_vendor(
                        owner, ["Oak", "Ash", "Elm"], "Oak", 1200.0, "guild bank"
                    )
                )
            )

    def test_rule3_nearby_member_within_150y_gets_own_vendor_walk_flame_crest_scene(
        self,
    ):
        # Flame Crest scene: Oak (leader) stands at the vendor (town.vendor=True);
        # Ash stands 87y away (<=150y) with 1 free slot (<=floor) and 1 planned sale -> gets walk!
        # Fir stands 50y away with 10 free slots and only 1 grey piece (<3) -> stays with group!
        # Yew stands 50y away with 10 free slots and 3 planned sales, but carries a stay aim -> protected!
        # Birch stands 50y away with 1 free slot, held at a raid stone -> protected!
        # Elm stands 300y away (>150y) -> NOT given a nearby walk.
        written = []
        candidates = [
            types.SimpleNamespace(holder="Ash"),
            types.SimpleNamespace(holder="Fir"),
            types.SimpleNamespace(holder="Yew"),
            types.SimpleNamespace(holder="Yew"),
            types.SimpleNamespace(holder="Yew"),
            types.SimpleNamespace(holder="Birch"),
            types.SimpleNamespace(holder="Elm"),
        ]
        free_slots = {"Oak": 8, "Ash": 1, "Fir": 10, "Yew": 10, "Birch": 1, "Elm": 1}

        def fake_town(name):
            return types.SimpleNamespace(vendor=(name == "Oak"))

        def fake_yards(name):
            return {
                "Ash": 87.0,
                "Fir": 50.0,
                "Yew": 50.0,
                "Birch": 50.0,
                "Elm": 300.0,
            }.get(name)

        def fake_current(name):
            return "stay:2400" if name == "Yew" else ""

        def fake_write(errand):
            written.append((errand.character, errand.travel_npc))
            return True

        owner = types.SimpleNamespace()
        with (
            mock.patch.dict(bridge._RAID_STONE_HELD, {"Oak": {"Birch"}}, clear=True),
            mock.patch.object(
                bridge, "_members_inside_instance", return_value=frozenset()
            ),
            mock.patch.object(
                bridge, "_economy_aimable", side_effect=lambda _c, ns, _i: list(ns)
            ),
            mock.patch.object(bridge, "_fetch_town", side_effect=fake_town),
            mock.patch.object(bridge, "_nearest_vendor_yards", side_effect=fake_yards),
            mock.patch.object(bridge, "_current_travel_npc", side_effect=fake_current),
            mock.patch.object(bridge, "_raid_door_walk", return_value=False),
            mock.patch.object(bridge, "_write_trade_errand", side_effect=fake_write),
            mock.patch.object(bridge, "_active_raid_phase", return_value="") as phase,
        ):
            count = asyncio.run(
                bridge.Bridge._aim_nearby_vendor_sellers(
                    owner, candidates, "Oak", in_run=False, free_slots=free_slots
                )
            )
            # While the family's raid gathers nobody is aimed either (#2571).
            phase.return_value = "ASSEMBLE"
            gathering = asyncio.run(
                bridge.Bridge._aim_nearby_vendor_sellers(
                    owner, candidates, "Oak", in_run=False, free_slots=free_slots
                )
            )
        self.assertEqual(gathering, 0)
        self.assertEqual(count, 1)
        self.assertEqual(written, [("Ash", "vendor")])

        # In a run or raid (in_run=True): nobody is aimed.
        written.clear()
        count_run = asyncio.run(
            bridge.Bridge._aim_nearby_vendor_sellers(
                owner, candidates, "Oak", in_run=True, free_slots=free_slots
            )
        )
        self.assertEqual(count_run, 0)
        self.assertEqual(written, [])


if __name__ == "__main__":
    unittest.main()
