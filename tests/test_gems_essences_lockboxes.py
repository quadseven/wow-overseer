"""Tests for #3731 Slice D: gem/essence guild reserve exit and raid-seat lockboxes."""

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
import fireplan  # noqa: E402
import guildjobs  # noqa: E402
import guildshare  # noqa: E402
import itemplan  # noqa: E402
import itemplan_data  # noqa: E402
import itemplan_reads  # noqa: E402
import itemplan_shadow  # noqa: E402
import lockbox  # noqa: E402
import lootpolicy  # noqa: E402
import seatbags  # noqa: E402

AQUAMARINE = 7909
STAR_RUBY = 7910
LIVING_ESSENCE = 12803
ESSENCE_OF_UNDEATH = 12808
HEART_OF_FIRE = 7077
ELEMENTAL_FIRE = 7068
THORIUM_LOCKBOX = 5760
HEAVY_JUNKBOX = 16885
LIBRAM_OF_PROTECTION = 18334

GUILD_OAK = 101
GUILD_PINE = 202


def _stack(
    *,
    holder="Bramble",
    loc=itemplan.CARRIED_BAG,
    entry=AQUAMARINE,
    name="Aquamarine",
    item_class=itemplan.C_GEM,
    subclass=7,
    quality=2,
    count=5,
    sell=1000,
    bind=itemplan.BIND_NONE,
    soulbound=False,
    fire_res=0,
    start_quest=0,
    lock_id=0,
    quest_needed=False,
    index=0,
    guid=1001,
):
    return itemplan.Stack(
        holder=holder,
        loc=loc,
        entry=entry,
        name=name,
        item_class=item_class,
        subclass=subclass,
        quality=quality,
        count=count,
        sell=sell,
        bind=bind,
        soulbound=soulbound,
        fire_res=fire_res,
        start_quest=start_quest,
        lock_id=lock_id,
        quest_needed=quest_needed,
        index=index,
        guid=guid,
    )


def _member(
    name="Bramble",
    family="seats",
    level=60,
    class_id=itemplan.WARRIOR,
    skills=(),
    carried_slots=6,
    bank_slots=0,
):
    return itemplan.Member(
        name=name,
        family=family,
        level=level,
        class_id=class_id,
        skills=skills,
        carried_slots=carried_slots,
        bank_slots=bank_slots,
    )


def _ctx(**overrides):
    base = dict(
        open_quest_items={},
        fire_gear=frozenset(),
        member_guilds={
            "Bramble": GUILD_OAK,
            "Cinder": GUILD_OAK,
            "Thistle": GUILD_PINE,
        },
        guild_entry_totals={
            (GUILD_OAK, AQUAMARINE): 200,
            (GUILD_OAK, STAR_RUBY): 120,
            (GUILD_OAK, LIVING_ESSENCE): 300,
            (GUILD_OAK, ESSENCE_OF_UNDEATH): 180,
            (GUILD_OAK, HEART_OF_FIRE): 150,
            (GUILD_PINE, AQUAMARINE): 30,
        },
        guild_craft_entries=frozenset(),
        free_slots_read=frozenset({"Bramble", "Cinder", "Thistle"}),
        seat_mode=True,
    )
    base.update(overrides)
    return itemplan.Context(**base)


class GemAndEssenceReserveTest(unittest.TestCase):
    def test_gem_above_guild_reserve_routes_to_vendor_as_first_choice(self):
        gem = _stack(entry=AQUAMARINE, name="Aquamarine", count=10, sell=1000)
        plan = itemplan.plan([gem], [_member()], _ctx())
        d = plan.decisions[0]
        self.assertEqual(d.route, itemplan.SELL_VENDOR)
        self.assertEqual(d.options[0], itemplan.SELL_VENDOR)

    def test_classic_essences_above_100_reserve_route_to_vendor(self):
        living = _stack(
            entry=LIVING_ESSENCE,
            name="Living Essence",
            item_class=itemplan.C_TRADE,
            subclass=10,
            quality=2,
            count=5,
            sell=4000,
            index=0,
            guid=2001,
        )
        undeath = _stack(
            entry=ESSENCE_OF_UNDEATH,
            name="Essence of Undeath",
            item_class=itemplan.C_TRADE,
            subclass=10,
            quality=2,
            count=5,
            sell=4000,
            index=1,
            guid=2002,
        )
        mithril = _stack(
            entry=HEART_OF_FIRE,
            name="Heart of Fire",
            item_class=itemplan.C_TRADE,
            subclass=10,
            quality=1,
            count=5,
            sell=1600,
            index=2,
            guid=2003,
        )
        plan = itemplan.plan([living, undeath, mithril], [_member()], _ctx())
        for d in plan.decisions:
            self.assertEqual(d.route, itemplan.SELL_VENDOR, d.name)
            self.assertEqual(d.options[0], itemplan.SELL_VENDOR, d.name)

    def test_strict_cap_never_drops_guild_below_40_gem_reserve(self):
        # Guild Oak holds 45 Aquamarine -> excess is strictly 5.
        # A stack of 10 would overshoot (45 - 10 = 35 < 40) so it must stay;
        # a stack of 4 fits (45 - 4 = 41 >= 40) so it sells; another stack of 2
        # would cross (4 + 2 = 6 > 5) so it must stay.
        big = _stack(holder="Bramble", count=10, index=0, guid=1)
        fits = _stack(holder="Bramble", count=4, index=1, guid=2)
        extra = _stack(holder="Cinder", count=2, index=2, guid=3)
        members = [_member("Bramble", bank_slots=10), _member("Cinder", bank_slots=10)]
        ctx = _ctx(guild_entry_totals={(GUILD_OAK, AQUAMARINE): 45})
        plan = itemplan.plan([big, fits, extra], members, ctx)
        by_key = {d.key: d for d in plan.decisions}
        self.assertNotEqual(by_key[big.key].route, itemplan.SELL_VENDOR)
        self.assertEqual(by_key[fits.key].route, itemplan.SELL_VENDOR)
        self.assertNotEqual(by_key[extra.key].route, itemplan.SELL_VENDOR)

    def test_strict_cap_never_drops_guild_below_100_essence_reserve(self):
        # Guild Oak holds 110 Living Essence -> excess is 10.
        # Two stacks of 6: only one sells (leaving 104 >= 100); selling both
        # would leave 98 < 100.
        s1 = _stack(
            holder="Bramble",
            entry=LIVING_ESSENCE,
            name="Living Essence",
            item_class=itemplan.C_TRADE,
            subclass=10,
            count=6,
            sell=4000,
            index=0,
            guid=11,
        )
        s2 = _stack(
            holder="Cinder",
            entry=LIVING_ESSENCE,
            name="Living Essence",
            item_class=itemplan.C_TRADE,
            subclass=10,
            count=6,
            sell=4000,
            index=1,
            guid=12,
        )
        members = [_member("Bramble", bank_slots=10), _member("Cinder", bank_slots=10)]
        ctx = _ctx(guild_entry_totals={(GUILD_OAK, LIVING_ESSENCE): 110})
        plan = itemplan.plan([s1, s2], members, ctx)
        sold = [d for d in plan.decisions if d.route == itemplan.SELL_VENDOR]
        self.assertEqual(len(sold), 1)
        self.assertEqual(sum(d.count for d in sold), 6)

    def test_common_mithril_essence_below_100_reserve_is_never_vendored(self):
        heart = _stack(
            entry=HEART_OF_FIRE,
            name="Heart of Fire",
            item_class=itemplan.C_TRADE,
            subclass=10,
            quality=1,
            count=5,
            sell=1600,
        )
        ctx = _ctx(guild_entry_totals={(GUILD_OAK, HEART_OF_FIRE): 80})
        plan = itemplan.plan([heart], [_member(bank_slots=10)], ctx)
        self.assertNotEqual(plan.decisions[0].route, itemplan.SELL_VENDOR)
        self.assertNotIn(itemplan.SELL_VENDOR, plan.decisions[0].options)

    def test_per_guild_reserves_stay_separate_in_one_batch(self):
        oak_gem = _stack(holder="Bramble", entry=AQUAMARINE, count=5, index=0, guid=1)
        pine_gem = _stack(holder="Thistle", entry=AQUAMARINE, count=5, index=1, guid=2)
        members = [
            _member("Bramble", family="seats", bank_slots=10),
            _member("Thistle", family="seats", bank_slots=10),
        ]
        plan = itemplan.plan([oak_gem, pine_gem], members, _ctx())
        by_holder = {d.holder: d for d in plan.decisions}
        self.assertEqual(by_holder["Bramble"].route, itemplan.SELL_VENDOR)
        self.assertNotEqual(by_holder["Thistle"].route, itemplan.SELL_VENDOR)

    def test_unreadable_guild_counts_or_crafts_sell_nothing(self):
        gem = _stack(entry=AQUAMARINE, count=5)
        for bad in (
            dict(member_guilds=None),
            dict(guild_entry_totals=None),
            dict(member_guilds={}),
            dict(guild_entry_totals={}),
            dict(guild_craft_entries=None),
            dict(open_quest_items=None),
        ):
            plan = itemplan.plan([gem], [_member(bank_slots=10)], _ctx(**bad))
            self.assertNotEqual(plan.decisions[0].route, itemplan.SELL_VENDOR, bad)

    def test_open_guild_craft_fire_plan_raid_and_quest_never_count_as_surplus(self):
        # 1. Named by an open craft of the guild.
        gem = _stack(entry=AQUAMARINE, count=5)
        plan = itemplan.plan(
            [gem],
            [_member(bank_slots=10)],
            _ctx(guild_craft_entries=frozenset({AQUAMARINE})),
        )
        self.assertNotEqual(plan.decisions[0].route, itemplan.SELL_VENDOR)

        # 2. Named by the fire gear plan (Blood of the Mountain, gem class 3 or trade).
        blood = _stack(
            entry=fireplan.BLOOD_OF_THE_MOUNTAIN,
            name="Blood of the Mountain",
            item_class=itemplan.C_GEM,
            quality=2,
            count=2,
            sell=5000,
        )
        plan_fire = itemplan.plan(
            [blood],
            [_member(bank_slots=10)],
            _ctx(guild_entry_totals={(GUILD_OAK, fireplan.BLOOD_OF_THE_MOUNTAIN): 200}),
        )
        self.assertNotEqual(plan_fire.decisions[0].route, itemplan.SELL_VENDOR)

        # 3. Elemental Fire (in raidsupply.SUPPLIES) is never vendored.
        efire = _stack(
            entry=ELEMENTAL_FIRE,
            name="Elemental Fire",
            item_class=itemplan.C_TRADE,
            subclass=10,
            quality=1,
            count=5,
            sell=400,
        )
        plan_raid = itemplan.plan(
            [efire],
            [_member(bank_slots=10)],
            _ctx(guild_entry_totals={(GUILD_OAK, ELEMENTAL_FIRE): 500}),
        )
        self.assertNotEqual(plan_raid.decisions[0].route, itemplan.SELL_VENDOR)

        # 4. Named by the seat's own open quest.
        plan_q = itemplan.plan(
            [gem],
            [_member(bank_slots=10)],
            _ctx(open_quest_items={"Bramble": frozenset({AQUAMARINE})}),
        )
        self.assertNotEqual(plan_q.decisions[0].route, itemplan.SELL_VENDOR)

    def test_hard_guards_block_quality3_fire_res_quest_starter_and_no_price(self):
        cases = [
            ("quality 3", _stack(quality=3)),
            ("quality 4", _stack(quality=4)),
            ("fire_res > 0", _stack(fire_res=10)),
            ("fire_res unread", _stack(fire_res=None)),
            ("start_quest > 0", _stack(start_quest=1234)),
            ("start_quest unread", _stack(start_quest=None)),
            ("zero vendor price", _stack(sell=0)),
            ("quest_needed True", _stack(quest_needed=True)),
        ]
        for label, s in cases:
            ctx = _ctx(fire_gear=None if s.fire_res is None else frozenset())
            plan = itemplan.plan([s], [_member(bank_slots=10)], ctx)
            self.assertNotEqual(plan.decisions[0].route, itemplan.SELL_VENDOR, label)

    def test_guild_open_craft_entries_includes_family_skills_outside_members(self):
        # Head family member Flint is not in `members` (raid seats only) but works
        # Tailoring at 250; any reagent needed by Flint's open Tailoring recipes
        # must appear in `guild_open_craft_entries`.
        tailoring_id = guildshare.SKILL_LINES["tailoring"]
        flint_member = _member("Flint", skills=((tailoring_id, 250, 300),))
        expected = set(itemplan.trade_needs(flint_member))
        self.assertTrue(expected)
        got = itemplan.guild_open_craft_entries(
            members=[_member("Bramble")],
            guild_roster=(),
            family_skills={"Flint": ((tailoring_id, 250, 250),)},
        )
        self.assertTrue(expected.issubset(got))
        self.assertIsNone(
            itemplan.guild_open_craft_entries(
                members=[_member("Bramble")], guild_roster=None
            )
        )


class RaidSeatLockboxAndLibramTest(unittest.TestCase):
    def _box(self, holder="Bramble", **overrides):
        base = dict(
            holder=holder,
            entry=THORIUM_LOCKBOX,
            name="Thorium Lockbox",
            item_class=itemplan.C_MISC,
            subclass=0,
            quality=2,
            count=1,
            sell=2500,
            lock_id=62,
            fire_res=0,
            start_quest=0,
            quest_needed=False,
        )
        base.update(overrides)
        return _stack(**base)

    def test_non_rogue_raid_seat_under_floor_sells_lockbox_with_no_mail(self):
        # Even with a rogue raid seat (Cinder) in the same batch, Bramble (warrior,
        # 5 free slots < 8) sells the lockbox and NEVER gives/mails it.
        box = self._box(holder="Bramble")
        members = [
            _member("Bramble", class_id=itemplan.WARRIOR, carried_slots=6),
            _member("Cinder", class_id=itemplan.ROGUE, carried_slots=20),
        ]
        plan = itemplan.plan([box], members, _ctx())
        d = plan.decisions[0]
        self.assertEqual(d.route, itemplan.SELL_VENDOR)
        self.assertEqual(d.options[0], itemplan.SELL_VENDOR)
        self.assertNotIn(itemplan.GIVE, d.options)

    def test_non_rogue_raid_seat_at_or_above_floor_keeps_lockbox_no_mail(self):
        box = self._box(holder="Bramble")
        # 9 carried slots - 1 stack = 8 free slots (>= BAG_FLOOR).
        members = [
            _member("Bramble", class_id=itemplan.WARRIOR, carried_slots=9),
            _member("Cinder", class_id=itemplan.ROGUE, carried_slots=20),
        ]
        plan = itemplan.plan([box], members, _ctx())
        d = plan.decisions[0]
        self.assertEqual(d.route, itemplan.KEEP_CARRY)
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)
        self.assertNotIn(itemplan.GIVE, d.options)

    def test_rogue_raid_seat_keeps_its_own_lockbox_and_never_sells_or_mails(self):
        box = self._box(holder="Cinder")
        members = [_member("Cinder", class_id=itemplan.ROGUE, carried_slots=2)]
        plan = itemplan.plan([box], members, _ctx())
        d = plan.decisions[0]
        self.assertEqual(d.route, itemplan.KEEP_CARRY)
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)
        self.assertNotIn(itemplan.GIVE, d.options)

    def test_lockbox_guards_block_unpriced_rare_fire_res_starter_or_quest(self):
        cases = [
            (
                "zero price junkbox",
                self._box(entry=HEAVY_JUNKBOX, name="Heavy Junkbox", sell=0),
            ),
            ("quality 3", self._box(quality=3)),
            ("fire_res > 0", self._box(fire_res=5)),
            ("start_quest > 0", self._box(start_quest=999)),
            ("start_quest unread", self._box(start_quest=None)),
            ("lock_id unread", self._box(lock_id=None)),
            ("quest_needed True", self._box(quest_needed=True)),
        ]
        for label, box in cases:
            plan = itemplan.plan([box], [_member(carried_slots=4)], _ctx())
            self.assertEqual(plan.decisions[0].route, itemplan.KEEP_CARRY, label)
            self.assertNotIn(itemplan.SELL_VENDOR, plan.decisions[0].options, label)

    def test_head_family_non_seat_mode_keeps_existing_family_rogue_give(self):
        box = self._box(holder="Bramble")
        members = [
            _member(
                "Bramble", family="Oak", class_id=itemplan.WARRIOR, carried_slots=4
            ),
            _member("Cinder", family="Oak", class_id=itemplan.ROGUE, carried_slots=20),
        ]
        plan = itemplan.plan([box], members, _ctx(seat_mode=False))
        self.assertEqual(plan.decisions[0].route, itemplan.GIVE)
        self.assertEqual(plan.decisions[0].target, "Cinder")

    def test_lockbox_self_plan_only_unlocks_and_opens_own_boxes_never_hands(self):
        locked = lockbox.Box(
            "Cinder", 10, THORIUM_LOCKBOX, "Thorium Lockbox", 62, False, 2, 2500
        )
        unlocked = lockbox.Box(
            "Moss", 11, THORIUM_LOCKBOX, "Thorium Lockbox", 62, True, 2, 2500
        )
        other = lockbox.Box(
            "Bramble", 12, THORIUM_LOCKBOX, "Thorium Lockbox", 62, False, 2, 2500
        )
        low_rogue = lockbox.Box(
            "Pebble", 13, THORIUM_LOCKBOX, "Thorium Lockbox", 62, False, 2, 2500
        )
        pickers = [
            lockbox.Picker("Cinder", lockbox.ROGUE, lockpicking=300, free_slots=5),
            lockbox.Picker("Moss", lockbox.ROGUE, lockpicking=225, free_slots=5),
            lockbox.Picker("Pebble", lockbox.ROGUE, lockpicking=100, free_slots=5),
            lockbox.Picker("Bramble", 1, lockpicking=0, free_slots=5),
        ]
        out = lockbox.self_plan([locked, unlocked, other, low_rogue], pickers)
        self.assertEqual(out.unlock, ("Cinder",))
        self.assertEqual(out.open, ("Moss",))
        self.assertEqual(out.hands, ())
        self.assertEqual(out.sell, ())

    def test_libram_is_never_sold_or_destroyed(self):
        libram = _stack(
            entry=LIBRAM_OF_PROTECTION,
            name="Libram of Protection",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            count=1,
            sell=0,
            lock_id=0,
        )
        libram_with_rank = itemplan.Stack(
            holder=libram.holder,
            loc=libram.loc,
            entry=libram.entry,
            name=libram.name,
            item_class=libram.item_class,
            subclass=0,
            quality=2,
            count=1,
            sell=0,
            bind=itemplan.BIND_NONE,
            soulbound=False,
            required_skill=0,
            required_skill_rank=0,
            fire_res=0,
            start_quest=0,
            lock_id=0,
            quest_needed=False,
            guid=3001,
        )
        plan = itemplan.plan(
            [libram_with_rank], [_member(carried_slots=2, bank_slots=0)], _ctx()
        )
        d = plan.decisions[0]
        self.assertNotIn(d.route, (itemplan.SELL_VENDOR, itemplan.DESTROY))
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)
        self.assertNotIn(itemplan.DESTROY, d.options)


class SeatbagsAndLootpolicyParityTest(unittest.TestCase):
    def test_seatbags_plan_for_sells_excess_gem_and_lockbox_under_floor(self):
        rows = [
            {
                "holder": "Bramble",
                "item_guid": 501,
                "entry": AQUAMARINE,
                "name": "Aquamarine",
                "item_class": itemplan.C_GEM,
                "quality": 2,
                "count": 5,
                "sell_price": 1000,
                "quest_item": 0,
            },
            {
                "holder": "Bramble",
                "item_guid": 502,
                "entry": THORIUM_LOCKBOX,
                "name": "Thorium Lockbox",
                "item_class": itemplan.C_MISC,
                "quality": 2,
                "count": 1,
                "sell_price": 2500,
                "quest_item": 0,
            },
            {
                "holder": "Thistle",
                "item_guid": 503,
                "entry": AQUAMARINE,
                "name": "Aquamarine",
                "item_class": itemplan.C_GEM,
                "quality": 2,
                "count": 5,
                "sell_price": 1000,
                "quest_item": 0,
            },
        ]
        templates = {
            AQUAMARINE: {
                "item_class": itemplan.C_GEM,
                "subclass": 7,
                "bonding": 0,
                "inventory_type": 0,
                "item_level": 45,
                "req_level": 0,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "start_quest": 0,
                "lock_id": 0,
            },
            THORIUM_LOCKBOX: {
                "item_class": itemplan.C_MISC,
                "subclass": 0,
                "bonding": 0,
                "inventory_type": 0,
                "item_level": 50,
                "req_level": 0,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "start_quest": 0,
                "lock_id": 62,
            },
        }
        extras = itemplan_shadow.Extras(
            open_quest_items={"Bramble": frozenset(), "Thistle": frozenset()},
            templates=templates,
            instance_soulbound={501: False, 502: False, 503: False},
            fire_gear=frozenset(),
            bank_free={"Bramble": 0, "Thistle": 0},
            guild_roster=(),
            member_guilds={"Bramble": GUILD_OAK, "Thistle": GUILD_PINE},
            guild_entry_totals={
                (GUILD_OAK, AQUAMARINE): 200,
                (GUILD_PINE, AQUAMARINE): 30,
            },
        )
        worn = [
            {"name": "Bramble", "class_id": itemplan.WARRIOR, "level": 60},
            {"name": "Thistle", "class_id": itemplan.WARRIOR, "level": 60},
        ]
        sp = seatbags.plan_for(
            ["Bramble", "Thistle"],
            "seats",
            rows,
            {"Bramble": 4, "Thistle": 4},
            extras,
            worn_rows=worn,
        )
        self.assertEqual({c.guid for c in sp.sales.get("Bramble", ())}, {501, 502})
        self.assertEqual(sp.sales.get("Thistle", ()), ())

    def test_lootpolicy_decide_allows_guild_reserve_gem_and_essence_and_blocks_guards(
        self,
    ):
        gem_row = {
            "entry": AQUAMARINE,
            "item_class": itemplan.C_GEM,
            "subclass": 7,
            "quality": 2,
            "sell_price": 1000,
            "bonding": 0,
            "instance_flags": 0,
            "fire_res": 0,
            "start_quest": 0,
            "quest_needed": False,
        }
        ok = lootpolicy.decide(
            gem_row,
            frozenset({1, 2, 4, 5}),
            guild_reserve_surplus=lambda _r: True,
        )
        self.assertEqual(ok.route, lootpolicy.VENDOR)

        # Common mithril essence below reserve (judge False) must NOT return VENDOR.
        mithril_row = dict(
            gem_row,
            entry=HEART_OF_FIRE,
            item_class=itemplan.C_TRADE,
            subclass=10,
            quality=1,
            sell_price=1600,
        )
        held = lootpolicy.decide(
            mithril_row,
            frozenset({1, 2, 4, 5}),
            guild_reserve_surplus=lambda _r: False,
        )
        self.assertNotEqual(held.route, lootpolicy.VENDOR)

        # Hard guards must refuse even if the judge returns True.
        for bad in (
            dict(quality=3),
            dict(fire_res=10),
            dict(fire_res=None),
            dict(start_quest=555),
            dict(start_quest=None),
            dict(sell_price=0),
            dict(entry=fireplan.BLOOD_OF_THE_MOUNTAIN),
            dict(entry=ELEMENTAL_FIRE, item_class=itemplan.C_TRADE, quality=2),
            dict(quest_needed=True),
        ):
            v = lootpolicy.decide(
                dict(gem_row, **bad),
                frozenset({1, 2, 4, 5}),
                guild_reserve_surplus=lambda _r: True,
            )
            self.assertNotEqual(v.route, lootpolicy.VENDOR, bad)

    def test_lootpolicy_decide_allows_non_rogue_seat_lockbox_and_blocks_rogue_or_guards(
        self,
    ):
        box_row = {
            "entry": THORIUM_LOCKBOX,
            "item_class": itemplan.C_MISC,
            "subclass": 0,
            "quality": 2,
            "sell_price": 2500,
            "bonding": 0,
            "instance_flags": 0,
            "fire_res": 0,
            "start_quest": 0,
            "lock_id": 62,
            "holder_class": itemplan.WARRIOR,
            "quest_needed": False,
        }
        ok = lootpolicy.decide(
            box_row,
            frozenset({1, 2, 4, 5}),
            seat_lockbox_sell=lambda _r: True,
        )
        self.assertEqual(ok.route, lootpolicy.VENDOR)

        for bad in (
            dict(holder_class=lockbox.ROGUE),
            dict(holder_class=None),
            dict(quality=3),
            dict(fire_res=5),
            dict(fire_res=None),
            dict(start_quest=123),
            dict(start_quest=None),
            dict(lock_id=0),
            dict(sell_price=0),
            dict(quest_needed=True),
        ):
            v = lootpolicy.decide(
                dict(box_row, **bad),
                frozenset({1, 2, 4, 5}),
                seat_lockbox_sell=lambda _r: True,
            )
            self.assertNotEqual(v.route, lootpolicy.VENDOR, bad)


class ItemplanDataAndBridgeWiringTest(unittest.TestCase):
    def test_item_template_sql_and_parsers_carry_start_quest_lock_id_and_guild_totals(
        self,
    ):
        self.assertIn("it.startquest AS start_quest", itemplan_data.ITEM_TEMPLATE_SQL)
        self.assertIn("it.lockid AS lock_id", itemplan_data.ITEM_TEMPLATE_SQL)
        parsed = itemplan_data.item_templates(
            [
                {
                    "entry": THORIUM_LOCKBOX,
                    "item_class": 15,
                    "subclass": 0,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 50,
                    "req_level": 0,
                    "required_skill_rank": 0,
                    "container_slots": 0,
                    "fire_res": 0,
                    "start_quest": 0,
                    "lock_id": 62,
                }
            ]
        )
        self.assertEqual(parsed[THORIUM_LOCKBOX]["lock_id"], 62)
        self.assertEqual(parsed[THORIUM_LOCKBOX]["start_quest"], 0)
        self.assertEqual(
            itemplan_data.member_guilds(
                [
                    {"member": "Bramble", "guild_id": 101},
                    {"member": "Bad", "guild_id": "x"},
                ]
            ),
            {"Bramble": 101},
        )
        self.assertEqual(
            itemplan_data.guild_entry_totals(
                [{"guild_id": 101, "entry": AQUAMARINE, "units": 2115}]
            ),
            {(101, AQUAMARINE): 2115},
        )

    def test_itemplan_reads_fetches_guild_totals_and_fails_closed_on_error(self):
        class _Cur:
            def __init__(self, fail_totals=False):
                self.fail_totals = fail_totals
                self.last = []

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def execute(self, sql, params=()):
                if "guild_bank_item" in sql and self.fail_totals:
                    raise RuntimeError("db down")
                if "FROM characters c JOIN guild_member" in sql:
                    self.last = [{"member": "Bramble", "guild_id": GUILD_OAK}]
                elif "guild_bank_item" in sql:
                    self.last = [
                        {"guild_id": GUILD_OAK, "entry": AQUAMARINE, "units": 2115}
                    ]
                else:
                    self.last = []

            def fetchall(self):
                return list(self.last)

        templates = {AQUAMARINE: {"item_class": itemplan.C_GEM}}
        mg, totals = itemplan_reads._guild_reserve_totals(
            _Cur(False), ["Bramble"], templates
        )
        self.assertEqual(mg, {"Bramble": GUILD_OAK})
        self.assertEqual(totals, {(GUILD_OAK, AQUAMARINE): 2115})
        with self.assertRaises(RuntimeError):
            itemplan_reads._guild_reserve_totals(_Cur(True), ["Bramble"], templates)

    def test_bridge_ast_wires_slice_d_policy_and_rogue_lockbox_opening(self):
        src = (REPO / "bridge.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fns = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for name in (
            "_is_guild_reserve_surplus",
            "_is_seat_lockbox_sell",
            "_open_seat_rogue_lockboxes",
        ):
            self.assertIn(name, fns)
        self.assertIn("it.lockid AS lock_id", src)
        self.assertIn("ii.count AS count", src)
        policy_src = ast.get_source_segment(src, fns["_policy_verdict"])
        self.assertIn("guild_reserve_surplus=", policy_src)
        self.assertIn("seat_lockbox_sell=", policy_src)
        guild_jobs_src = ast.get_source_segment(src, fns["_guild_jobs_once"])
        self.assertIn("_open_seat_rogue_lockboxes", guild_jobs_src)
        rogue_src = ast.get_source_segment(src, fns["_open_seat_rogue_lockboxes"])
        self.assertIn("lockbox.self_plan", rogue_src)
        self.assertNotIn("_hand_lockboxes", rogue_src)

    def test_bridge_runtime_judges_fail_closed_and_enforce_reserve(self):
        discord = types.ModuleType("discord")
        discord.Client = object
        bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

        row = {
            "entry": AQUAMARINE,
            "item_class": itemplan.C_GEM,
            "start_quest": 0,
            "random_property_id": 0,
            "count": 10,
        }
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(
                bridge, "_guild_open_crafts_for", return_value=frozenset()
            ),
            mock.patch.object(bridge, "_guild_entry_total_for", return_value=50),
        ):
            self.assertTrue(bridge._is_guild_reserve_surplus("Bramble", row))
            self.assertFalse(
                bridge._is_guild_reserve_surplus("Bramble", dict(row, count=11))
            )
            self.assertFalse(
                bridge._is_guild_reserve_surplus("Bramble", dict(row, count=None))
            )
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_guild_open_crafts_for", return_value=None),
            mock.patch.object(bridge, "_guild_entry_total_for", return_value=500),
        ):
            self.assertFalse(bridge._is_guild_reserve_surplus("Bramble", row))

        box_row = {
            "entry": THORIUM_LOCKBOX,
            "item_class": itemplan.C_MISC,
            "start_quest": 0,
            "random_property_id": 0,
            "holder_class": itemplan.WARRIOR,
            "lock_id": 62,
        }
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_ALL_SEAT_NAMES", frozenset({"Bramble"})),
            mock.patch.object(bridge, "_fetch_enabled_roster_names", return_value=[]),
            mock.patch.object(bridge, "_fetch_free_slots", return_value={"Bramble": 5}),
        ):
            self.assertTrue(bridge._is_seat_lockbox_sell("Bramble", box_row))
            self.assertFalse(
                bridge._is_seat_lockbox_sell(
                    "Bramble", dict(box_row, holder_class=lockbox.ROGUE)
                )
            )
        with (
            mock.patch.object(bridge, "_jev_item_book", return_value={}),
            mock.patch.object(bridge, "_ALL_SEAT_NAMES", frozenset({"Bramble"})),
            mock.patch.object(bridge, "_fetch_enabled_roster_names", return_value=[]),
            mock.patch.object(bridge, "_fetch_free_slots", return_value={"Bramble": 8}),
        ):
            self.assertFalse(bridge._is_seat_lockbox_sell("Bramble", box_row))

        # Runtime check of _open_seat_rogue_lockboxes: unlocks own box, never hands.
        picked = []

        class _Bot:
            _open_seat_rogue_lockboxes = bridge.Bridge._open_seat_rogue_lockboxes

            async def _pick_lockboxes(self, locks, seen):
                picked.append((locks, seen))

        rogue = guildjobs.Member(
            name="Cinder",
            guild="Oak",
            role=guildjobs.RAIDER,
            class_id=lockbox.ROGUE,
            online=True,
            alive=True,
            in_combat=False,
            free_slots=5,
        )
        warrior = guildjobs.Member(
            name="Bramble",
            guild="Oak",
            role=guildjobs.RAIDER,
            class_id=itemplan.WARRIOR,
            online=True,
            alive=True,
            in_combat=False,
            free_slots=5,
        )
        with (
            mock.patch.object(seatbags, "is_seat", return_value=True),
            mock.patch.object(
                bridge,
                "_fetch_lockboxes",
                return_value=[
                    {
                        "holder": "Cinder",
                        "item_guid": 88,
                        "entry": THORIUM_LOCKBOX,
                        "name": "Thorium Lockbox",
                        "item_class": lockbox.LOCKBOX_CLASS,
                        "lock_id": 62,
                        "instance_flags": 0,
                        "quality": 2,
                        "sell_price": 2500,
                    }
                ],
            ) as fetch_boxes,
            mock.patch.object(
                bridge,
                "_fetch_lock_pickers",
                return_value=[lockbox.Picker("Cinder", lockbox.ROGUE, 300, 5)],
            ),
            mock.patch.object(bridge, "_recent_lockbox_keys", return_value=set()),
        ):
            asyncio.run(_Bot()._open_seat_rogue_lockboxes([rogue, warrior]))
        fetch_boxes.assert_called_once_with(["Cinder"])
        self.assertEqual(len(picked), 1)
        self.assertEqual(picked[0][0].unlock, ("Cinder",))
        self.assertEqual(picked[0][0].hands, ())


if __name__ == "__main__":
    unittest.main()
