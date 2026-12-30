"""Tests for #3731 PR #1 (raid-head 8-slot vendor floor, route-only vendor trip,
and no-rogue head-family lockboxes)."""

from __future__ import annotations

import ast
import asyncio
import pathlib
import sys
import types
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from _stub_modules import PYMYSQL, fresh_import  # noqa: E402
import bag_pressure  # noqa: E402
import itemplan  # noqa: E402

THORIUM_LOCKBOX = 5759


def _import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = object
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


def _lockbox_stack(holder="Bramble", **overrides):
    base = dict(
        holder=holder,
        loc=itemplan.CARRIED_BAG,
        entry=THORIUM_LOCKBOX,
        name="Thorium Lockbox",
        item_class=itemplan.C_MISC,
        subclass=0,
        quality=2,
        count=1,
        sell=375,
        bind=itemplan.BIND_NONE,
        soulbound=False,
        fire_res=0,
        start_quest=0,
        lock_id=62,
        quest_needed=False,
        index=0,
        guid=9101,
    )
    base.update(overrides)
    return itemplan.Stack(**base)


def _member(
    name="Bramble",
    family="Oak",
    level=60,
    class_id=itemplan.WARRIOR,
    carried_slots=6,
    bank_slots=0,
):
    return itemplan.Member(
        name=name,
        family=family,
        level=level,
        class_id=class_id,
        carried_slots=carried_slots,
        bank_slots=bank_slots,
    )


class RaidHeadFloorTripWorthTest(unittest.TestCase):
    def test_level_60_heads_under_8_with_enough_sales_trigger_trip(self):
        self.assertTrue(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 6, "Cinder": 7},
                {"Bramble": 10, "Cinder": 3},
                heads=("Bramble", "Cinder"),
                levels={"Bramble": 60, "Cinder": 60},
            )
        )
        self.assertTrue(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 7},
                {"Bramble": 1},
                heads=("Bramble",),
                levels={"Bramble": 60},
            )
        )

    def test_below_level_60_or_unread_levels_fail_closed(self):
        # Level 59 head: must not trigger raid-head floor.
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 6, "Cinder": 7},
                {"Bramble": 10, "Cinder": 3},
                heads=("Bramble", "Cinder"),
                levels={"Bramble": 59, "Cinder": 60},
            )
        )
        # Missing or unread levels: fail closed.
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 6},
                {"Bramble": 10},
                heads=("Bramble",),
                levels=None,
            )
        )
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 6},
                {"Bramble": 10},
                heads=("Bramble",),
                levels={},
            )
        )

    def test_at_8_or_unliftable_or_non_head_take_no_trip(self):
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 8, "Cinder": 12},
                {"Bramble": 10, "Cinder": 10},
                heads=("Bramble", "Cinder"),
                levels={"Bramble": 60, "Cinder": 60},
            )
        )
        # Selling 2 stacks from 5 free slots reaches 7 (< 8): no blind trip.
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 5},
                {"Bramble": 2},
                heads=("Bramble",),
                levels={"Bramble": 60},
            )
        )
        # Non-head family member at 6 free slots: untouched.
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Thistle": 6},
                {"Thistle": 10},
                heads=("Bramble",),
                levels={"Thistle": 60},
            )
        )

    def test_two_hour_cooldown_stops_walking_in_circles_when_still_under_8(self):
        # Cooldown active (now=1000 < until=8200): suppressed.
        self.assertFalse(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 6},
                {"Bramble": 10},
                heads=("Bramble",),
                levels={"Bramble": 60},
                cooldown_until={"Bramble": 8200.0},
                now=1000.0,
            )
        )
        # Cooldown expired (now=8200 >= until=8200): allowed again.
        self.assertTrue(
            bag_pressure.raid_head_floor_trip_worth(
                {"Bramble": 6},
                {"Bramble": 10},
                heads=("Bramble",),
                levels={"Bramble": 60},
                cooldown_until={"Bramble": 8200.0},
                now=8200.0,
            )
        )
        # Cooldown helper arms 2 hours when still under 8, clears when >= 8.
        cd = bag_pressure.raid_head_floor_cooldown_update(
            {}, {"Bramble": 6, "Cinder": 8}, {"Bramble", "Cinder"}, now=1000.0
        )
        self.assertEqual(
            cd, {"Bramble": 1000.0 + bag_pressure.RAID_HEAD_FLOOR_COOLDOWN_SECONDS}
        )
        self.assertEqual(bag_pressure.RAID_HEAD_FLOOR_COOLDOWN_SECONDS, 2 * 60 * 60)
        cleared = bag_pressure.raid_head_floor_cooldown_update(
            cd, {"Bramble": 8}, set(), now=2000.0
        )
        self.assertEqual(cleared, {})


class NoRogueFamilyLockboxTest(unittest.TestCase):
    def test_head_family_without_rogue_sells_lockbox_under_floor(self):
        box = _lockbox_stack(holder="Bramble")
        members = [
            _member("Bramble", family="Oak", class_id=itemplan.MAGE, carried_slots=6),
            _member(
                "Cinder", family="Oak", class_id=itemplan.WARRIOR, carried_slots=20
            ),
        ]
        ctx = itemplan.Context(
            open_quest_items={"Bramble": frozenset()},
            fire_gear=frozenset(),
            free_slots_read=frozenset({"Bramble", "Cinder"}),
            seat_mode=False,
        )
        plan = itemplan.plan([box], members, ctx)
        d = plan.decisions[0]
        self.assertEqual(d.route, itemplan.SELL_VENDOR)
        self.assertEqual(d.options[0], itemplan.SELL_VENDOR)

    def test_head_family_without_rogue_keeps_lockbox_at_or_above_floor(self):
        box = _lockbox_stack(holder="Bramble")
        members = [
            _member("Bramble", family="Oak", class_id=itemplan.MAGE, carried_slots=9),
        ]
        ctx = itemplan.Context(
            open_quest_items={"Bramble": frozenset()},
            fire_gear=frozenset(),
            free_slots_read=frozenset({"Bramble"}),
            seat_mode=False,
        )
        plan = itemplan.plan([box], members, ctx)
        self.assertNotEqual(plan.decisions[0].route, itemplan.SELL_VENDOR)

    def test_head_family_with_rogue_still_gives_lockbox_to_rogue(self):
        box = _lockbox_stack(holder="Bramble")
        members = [
            _member("Bramble", family="Oak", class_id=itemplan.MAGE, carried_slots=6),
            _member("Pebble", family="Oak", class_id=itemplan.ROGUE, carried_slots=20),
        ]
        ctx = itemplan.Context(
            open_quest_items={"Bramble": frozenset()},
            fire_gear=frozenset(),
            free_slots_read=frozenset({"Bramble", "Pebble"}),
            seat_mode=False,
        )
        plan = itemplan.plan([box], members, ctx)
        self.assertEqual(plan.decisions[0].route, itemplan.GIVE)
        self.assertEqual(plan.decisions[0].target, "Pebble")


class BridgeHeadFloorAndLockboxWiringTest(unittest.TestCase):
    def test_vendor_once_keeps_route_only_sales_and_checks_gathering_and_cooldown(self):
        src = (REPO / "bridge.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fns = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        vendor_once_src = ast.get_source_segment(src, fns["_vendor_once"])
        self.assertIn("if not candidates and not route_sales:", vendor_once_src)
        self.assertIn("_update_raid_head_floor_cooldown", vendor_once_src)
        pass_mode_src = ast.get_source_segment(src, fns["_vendor_pass_mode"])
        self.assertIn("raid_head_floor_trip_worth", pass_mode_src)
        self.assertIn("_family_order_gathering", pass_mode_src)

    def test_vendor_pass_mode_respects_level60_gathering_and_cooldown_bounds(self):
        bridge = _import_bridge()

        class _Bot:
            _vendor_pass_mode = bridge.Bridge._vendor_pass_mode

        base_patches = (
            mock.patch.object(
                bridge,
                "_raid_head_names",
                return_value=frozenset({"Bramble", "Cinder"}),
            ),
            mock.patch.object(bridge, "_fetch_vendor_wait_seconds", return_value=0),
            mock.patch.object(bridge, "_family_farming", return_value=False),
            mock.patch.object(bridge, "_town_first_hold", return_value=False),
            mock.patch.object(bridge, "_campaign_waiting", return_value=False),
            mock.patch.object(bridge, "_vault_room_ask", return_value=""),
            mock.patch.object(bridge, "_note_vendor_sellable", return_value=None),
            mock.patch.object(bridge, "_RAID_HEAD_FLOOR_COOLDOWN", {}),
            mock.patch.object(bridge, "_RAID_HEAD_FLOOR_ACTIVE", set()),
        )

        # Idle level-60 heads at 6 and 7 free slots with 10 and 3 sellable -> TRIP.
        with (
            base_patches[0],
            base_patches[1],
            base_patches[2],
            base_patches[3],
            base_patches[4],
            base_patches[5],
            base_patches[6],
            base_patches[7],
            base_patches[8],
            mock.patch.object(bridge, "_family_order_gathering", return_value=False),
        ):
            mode = asyncio.run(
                _Bot()._vendor_pass_mode(
                    ["Bramble", "Cinder"],
                    {"Bramble": 6, "Cinder": 7},
                    {"Bramble": 10, "Cinder": 3},
                    False,
                    member_levels={"Bramble": 60, "Cinder": 60},
                )
            )
            self.assertEqual(mode, bag_pressure.VENDOR_MODE_TRIP)

        # While a family order is gathering -> NO trip (COUNTER).
        with (
            base_patches[0],
            base_patches[1],
            base_patches[2],
            base_patches[3],
            base_patches[4],
            base_patches[5],
            base_patches[6],
            base_patches[7],
            base_patches[8],
            mock.patch.object(bridge, "_family_order_gathering", return_value=True),
        ):
            mode = asyncio.run(
                _Bot()._vendor_pass_mode(
                    ["Bramble", "Cinder"],
                    {"Bramble": 6, "Cinder": 7},
                    {"Bramble": 10, "Cinder": 3},
                    False,
                    member_levels={"Bramble": 60, "Cinder": 60},
                )
            )
            self.assertEqual(mode, bag_pressure.VENDOR_MODE_COUNTER)

        # Inside a run (in_run=True) -> NO trip (NONE).
        with (
            base_patches[0],
            base_patches[1],
            base_patches[2],
            base_patches[3],
            base_patches[4],
            base_patches[5],
            base_patches[6],
            base_patches[7],
            base_patches[8],
            mock.patch.object(bridge, "_family_order_gathering", return_value=False),
        ):
            mode = asyncio.run(
                _Bot()._vendor_pass_mode(
                    ["Bramble"],
                    {"Bramble": 6},
                    {"Bramble": 10},
                    True,
                    member_levels={"Bramble": 60},
                )
            )
            self.assertEqual(mode, bag_pressure.VENDOR_MODE_NONE)

        # Cooldown active after a prior trip left member under 8 -> NO trip.
        with (
            base_patches[0],
            base_patches[1],
            base_patches[2],
            base_patches[3],
            base_patches[4],
            base_patches[5],
            base_patches[6],
            mock.patch.object(bridge, "_RAID_HEAD_FLOOR_COOLDOWN", {"Bramble": 9e12}),
            mock.patch.object(bridge, "_RAID_HEAD_FLOOR_ACTIVE", set()),
            mock.patch.object(bridge, "_family_order_gathering", return_value=False),
        ):
            mode = asyncio.run(
                _Bot()._vendor_pass_mode(
                    ["Bramble"],
                    {"Bramble": 6},
                    {"Bramble": 10},
                    False,
                    member_levels={"Bramble": 60},
                )
            )
            self.assertEqual(mode, bag_pressure.VENDOR_MODE_COUNTER)

    def test_bridge_allows_no_rogue_head_family_lockbox_and_blocks_rogue_family(self):
        bridge = _import_bridge()
        box_row = {
            "entry": THORIUM_LOCKBOX,
            "item_class": itemplan.C_MISC,
            "start_quest": 0,
            "random_property_id": 0,
            "holder_class": itemplan.MAGE,
            "lock_id": 62,
        }
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_ALL_SEAT_NAMES", frozenset()),
            mock.patch.object(bridge, "_NO_ROGUE_HEAD_NAMES", frozenset({"Bramble"})),
            mock.patch.object(
                bridge, "_fetch_enabled_roster_names", return_value=["Bramble", "Flint"]
            ),
            mock.patch.object(
                bridge, "_fetch_free_slots", return_value={"Bramble": 6, "Flint": 6}
            ),
        ):
            self.assertTrue(bridge._is_seat_lockbox_sell("Bramble", box_row))
            self.assertFalse(bridge._is_seat_lockbox_sell("Flint", box_row))


if __name__ == "__main__":
    unittest.main()
