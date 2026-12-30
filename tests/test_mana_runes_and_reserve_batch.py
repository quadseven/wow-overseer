"""Tests for #3731 PR #2: Dark/Demonic Rune raid mana supply routing and
per-guild batched reserve totals."""

from __future__ import annotations

import ast
import pathlib
import sys
import types
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from _stub_modules import PYMYSQL, fresh_import  # noqa: E402
import itemplan  # noqa: E402
import itemplan_data  # noqa: E402
import lootpolicy  # noqa: E402

DEMONIC_RUNE = 12662
DARK_RUNE = 20520
AQUAMARINE = 7909
STAR_RUBY = 7910


def _import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = object
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


def _rune(
    *,
    holder="Bramble",
    entry=DEMONIC_RUNE,
    count=3,
    index=0,
    guid=8001,
    quality=2,
    sell=600,
    fire_res=0,
    start_quest=0,
    quest_needed=False,
):
    bound = entry == DEMONIC_RUNE
    return itemplan.Stack(
        holder=holder,
        loc=itemplan.CARRIED_BAG,
        entry=entry,
        name=("Demonic Rune" if entry == DEMONIC_RUNE else "Dark Rune"),
        item_class=itemplan.C_TRADE,
        subclass=11,
        quality=quality,
        count=count,
        sell=sell,
        bind=(itemplan.BIND_PICKUP if bound else itemplan.BIND_NONE),
        soulbound=bound,
        fire_res=fire_res,
        start_quest=start_quest,
        lock_id=0,
        quest_needed=quest_needed,
        index=index,
        guid=guid,
    )


def _member(
    name="Bramble",
    family="Oak",
    level=60,
    class_id=itemplan.PRIEST,
    carried_slots=4,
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


def _ctx(**overrides):
    base = dict(
        open_quest_items={},
        fire_gear=frozenset(),
        guild_free={},
        bank_read=True,
        guild_bank_full=True,
        free_slots_read=frozenset({"Bramble", "Cinder"}),
        seat_mode=True,
    )
    base.update(overrides)
    return itemplan.Context(**base)


class ManaUserRuneCapTest(unittest.TestCase):
    def test_mana_users_carry_one_stack_of_each_rune_not_stuck(self):
        for cls_id in (
            itemplan.PALADIN,
            itemplan.HUNTER,
            itemplan.PRIEST,
            itemplan.SHAMAN,
            itemplan.MAGE,
            itemplan.WARLOCK,
            itemplan.DRUID,
        ):
            demonic = _rune(entry=DEMONIC_RUNE, count=4, index=0, guid=1)
            dark = _rune(entry=DARK_RUNE, count=5, index=1, guid=2)
            plan = itemplan.plan(
                [demonic, dark],
                [_member(class_id=cls_id, carried_slots=4, bank_slots=0)],
                _ctx(),
            )
            for d in plan.decisions:
                self.assertEqual(d.route, itemplan.KEEP_CARRY, (cls_id, d.name))
                self.assertEqual(d.goal, itemplan.RAID_NIGHT, (cls_id, d.name))
                self.assertFalse(d.stuck, (cls_id, d.name))

    def test_mana_user_second_stack_of_dark_rune_banks_or_sells_when_full_under_8(self):
        big = _rune(entry=DARK_RUNE, count=10, index=0, guid=1)
        small = _rune(entry=DARK_RUNE, count=2, index=1, guid=2)
        # With personal bank room: keep big, bank small (never sell!).
        p_room = itemplan.plan(
            [big, small],
            [_member(class_id=itemplan.PRIEST, carried_slots=4, bank_slots=10)],
            _ctx(guild_bank_full=False),
        )
        by_key = {d.key: d for d in p_room.decisions}
        self.assertEqual(by_key[big.key].route, itemplan.KEEP_CARRY)
        self.assertEqual(by_key[small.key].route, itemplan.BANK_PERSONAL)

        # Under 8 free slots with NO room anywhere: keep big, sell small!
        p_full = itemplan.plan(
            [big, small],
            [_member(class_id=itemplan.PRIEST, carried_slots=4, bank_slots=0)],
            _ctx(guild_bank_full=True),
        )
        by_key_f = {d.key: d for d in p_full.decisions}
        self.assertEqual(by_key_f[big.key].route, itemplan.KEEP_CARRY)
        self.assertEqual(by_key_f[small.key].route, itemplan.SELL_VENDOR)

    def test_mana_user_second_stack_of_bound_demonic_rune_never_sells(self):
        s1 = _rune(entry=DEMONIC_RUNE, count=5, index=0, guid=1)
        s2 = _rune(entry=DEMONIC_RUNE, count=2, index=1, guid=2)
        plan = itemplan.plan(
            [s1, s2],
            [_member(class_id=itemplan.MAGE, carried_slots=4, bank_slots=0)],
            _ctx(guild_bank_full=True),
        )
        for d in plan.decisions:
            self.assertNotEqual(d.route, itemplan.SELL_VENDOR)
            self.assertNotIn(itemplan.SELL_VENDOR, d.options)
            self.assertNotIn(itemplan.DESTROY, d.options)


class NonManaClassRuneRoutingTest(unittest.TestCase):
    def test_warrior_and_rogue_sell_bound_demonic_rune_under_8_and_bank_at_8(self):
        for cls_id in (itemplan.WARRIOR, itemplan.ROGUE):
            demonic = _rune(entry=DEMONIC_RUNE, count=3)
            # Under 8 free slots: SELL_VENDOR as first choice.
            p_low = itemplan.plan(
                [demonic],
                [_member(class_id=cls_id, carried_slots=5, bank_slots=10)],
                _ctx(),
            )
            self.assertEqual(p_low.decisions[0].route, itemplan.SELL_VENDOR, cls_id)
            self.assertEqual(
                p_low.decisions[0].options[0], itemplan.SELL_VENDOR, cls_id
            )

            # At 8 free slots (9 carried - 1 stack = 8 free): banks, does not sell.
            p_ok = itemplan.plan(
                [demonic],
                [_member(class_id=cls_id, carried_slots=9, bank_slots=10)],
                _ctx(),
            )
            self.assertEqual(p_ok.decisions[0].route, itemplan.BANK_PERSONAL, cls_id)
            self.assertNotIn(itemplan.SELL_VENDOR, p_ok.decisions[0].options, cls_id)

    def test_warrior_dark_rune_routes_to_caster_then_raid_tab_then_bank_then_vendor_when_full(
        self,
    ):
        dark = _rune(holder="Bramble", entry=DARK_RUNE, count=4)
        # 1. Head family with caster sibling -> GIVE to caster.
        members = [
            _member(
                "Bramble", family="Oak", class_id=itemplan.WARRIOR, carried_slots=4
            ),
            _member("Cinder", family="Oak", class_id=itemplan.PRIEST, carried_slots=20),
        ]
        p_give = itemplan.plan(
            [dark],
            members,
            _ctx(
                seat_mode=False,
                guild_free={("Oak", itemplan.GUILD_TAB_RAID): 10},
                guild_bank_full=False,
            ),
        )
        self.assertEqual(p_give.decisions[0].route, itemplan.GIVE)
        self.assertEqual(p_give.decisions[0].target, "Cinder")

        # 2. No caster sibling, Raid Supplies tab open -> GUILD_BANK Raid Supplies.
        p_gbank = itemplan.plan(
            [dark],
            [
                _member(
                    "Bramble", family="Oak", class_id=itemplan.WARRIOR, carried_slots=4
                )
            ],
            _ctx(
                seat_mode=False,
                guild_free={("Oak", itemplan.GUILD_TAB_RAID): 10},
                guild_bank_full=False,
            ),
        )
        self.assertEqual(p_gbank.decisions[0].route, itemplan.GUILD_BANK)
        self.assertEqual(p_gbank.decisions[0].tab, itemplan.GUILD_TAB_RAID)

        # 3. Under 8 free slots with NO room anywhere -> SELL_VENDOR.
        p_sell = itemplan.plan(
            [dark],
            [
                _member(
                    "Bramble",
                    family="Oak",
                    class_id=itemplan.WARRIOR,
                    carried_slots=4,
                    bank_slots=0,
                )
            ],
            _ctx(seat_mode=True, guild_bank_full=True),
        )
        self.assertEqual(p_sell.decisions[0].route, itemplan.SELL_VENDOR)

        # 4. At 8 free slots even with full banks -> does NOT sell.
        p_at8 = itemplan.plan(
            [dark],
            [
                _member(
                    "Bramble",
                    family="Oak",
                    class_id=itemplan.WARRIOR,
                    carried_slots=9,
                    bank_slots=0,
                )
            ],
            _ctx(seat_mode=True, guild_bank_full=True),
        )
        self.assertNotEqual(p_at8.decisions[0].route, itemplan.SELL_VENDOR)

    def test_rune_vendor_exit_respects_all_fail_closed_guards(self):
        for bad in (
            dict(quality=3),
            dict(fire_res=5),
            dict(fire_res=None),
            dict(start_quest=777),
            dict(start_quest=None),
            dict(sell=0),
            dict(quest_needed=True),
        ):
            s = _rune(entry=DEMONIC_RUNE, **bad)
            ctx = _ctx(fire_gear=None if s.fire_res is None else frozenset())
            p = itemplan.plan(
                [s],
                [_member(class_id=itemplan.WARRIOR, carried_slots=4, bank_slots=10)],
                ctx,
            )
            self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR, bad)


class LootpolicyAndBatchedTotalsTest(unittest.TestCase):
    def test_lootpolicy_decide_enforces_mana_rune_class_and_guard_rules(self):
        demonic_row = {
            "entry": DEMONIC_RUNE,
            "item_class": itemplan.C_TRADE,
            "subclass": 11,
            "quality": 2,
            "sell_price": 600,
            "bonding": 1,
            "instance_flags": 1,
            "fire_res": 0,
            "start_quest": 0,
            "holder_class": itemplan.WARRIOR,
            "quest_needed": False,
        }
        self.assertEqual(
            lootpolicy.decide(
                demonic_row, frozenset({1, 5}), mana_rune_sell=lambda _r: True
            ).route,
            lootpolicy.VENDOR,
        )
        # Priest must NEVER sell Demonic Rune even if judge says True.
        self.assertNotEqual(
            lootpolicy.decide(
                dict(demonic_row, holder_class=itemplan.PRIEST),
                frozenset({1, 5}),
                mana_rune_sell=lambda _r: True,
            ).route,
            lootpolicy.VENDOR,
        )
        # Tradable Dark Rune allowed when judge confirms no room under floor.
        dark_row = dict(demonic_row, entry=DARK_RUNE, bonding=0, instance_flags=0)
        self.assertEqual(
            lootpolicy.decide(
                dark_row, frozenset({1, 5}), mana_rune_sell=lambda _r: True
            ).route,
            lootpolicy.VENDOR,
        )
        self.assertNotEqual(
            lootpolicy.decide(
                dark_row, frozenset({1, 5}), mana_rune_sell=lambda _r: False
            ).route,
            lootpolicy.VENDOR,
        )

    def test_bridge_mana_rune_judge_and_batched_guild_totals(self):
        src = (REPO / "bridge.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fns = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        policy_src = ast.get_source_segment(src, fns["_policy_verdict"])
        self.assertIn("mana_rune_sell=", policy_src)
        self.assertIn("GUILD_RESERVE_ALL_TOTALS_SQL", itemplan_data.__dict__)

        bridge = _import_bridge()
        demonic_row = {
            "entry": DEMONIC_RUNE,
            "start_quest": 0,
            "random_property_id": 0,
            "holder_class": itemplan.WARRIOR,
        }
        dark_row = dict(demonic_row, entry=DARK_RUNE)
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_fetch_free_slots", return_value={"Bramble": 5}),
        ):
            self.assertTrue(bridge._is_mana_rune_sell("Bramble", demonic_row))
            self.assertFalse(
                bridge._is_mana_rune_sell(
                    "Bramble", dict(demonic_row, holder_class=itemplan.PRIEST)
                )
            )
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_fetch_free_slots", return_value={"Bramble": 8}),
        ):
            self.assertFalse(bridge._is_mana_rune_sell("Bramble", demonic_row))
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_holder_full_banks_for_gear", return_value=True),
        ):
            self.assertTrue(bridge._is_mana_rune_sell("Bramble", dark_row))
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(
                bridge, "_holder_full_banks_for_gear", return_value=False
            ),
        ):
            self.assertFalse(bridge._is_mana_rune_sell("Bramble", dark_row))

        # Batched guild reserve totals: 1 SQL query per guild per _PlanReads.
        queries = []

        class _FakeCur:
            def __init__(self):
                self._rows = []

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def execute(self, sql, params=()):
                queries.append((sql, tuple(params)))
                if "FROM characters c JOIN guild_member" in sql:
                    self._rows = [{"member": params[0], "guild_id": 101}]
                elif "guild_bank_item" in sql:
                    self._rows = [
                        {"guild_id": 101, "entry": AQUAMARINE, "units": 2115},
                        {"guild_id": 101, "entry": STAR_RUBY, "units": 1616},
                    ]
                else:
                    self._rows = []

            def fetchall(self):
                return list(self._rows)

        class _FakeConn:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def cursor(self):
                return _FakeCur()

        with (
            mock.patch.object(bridge, "_connect", return_value=_FakeConn()),
            bridge._PlanReads(),
        ):
            self.assertEqual(bridge._guild_entry_total_for("Bramble", AQUAMARINE), 2115)
            self.assertEqual(bridge._guild_entry_total_for("Bramble", STAR_RUBY), 1616)
            self.assertEqual(bridge._guild_entry_total_for("Cinder", AQUAMARINE), 2115)
            self.assertEqual(bridge._guild_entry_total_for("Cinder", 12803), 0)

        reserve_queries = [q for q in queries if "guild_bank_item" in q[0]]
        self.assertEqual(len(reserve_queries), 1)


if __name__ == "__main__":
    unittest.main()
