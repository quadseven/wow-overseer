"""Slice B (#3731): last-option SELL_VENDOR for surplus gear when both banks are full.

When a holder is under `itemplan.BAG_FLOOR` free carried slots and BOTH its
personal bank and the guild bank were read as full, a green piece with a price
or a blue soulbound piece with a price that upgrades neither its holder nor
(when tradable) any guildmate in reach falls back to `SELL_VENDOR` as the LAST
option behind all other destinations, and `lootpolicy.decide` agrees.

NEVER:
- epics (`quality >= 4`)
- unbound blues (`quality == 3` and tradable)
- a piece the holder wears or would wear
- fire resistance pieces the raid asks for
- quest items
- anything whose facts were not read (HOLD stays HOLD)

All tests use invented character names.
"""

from __future__ import annotations

import unittest

import itemplan
import itemplan_shadow
import lootpolicy
import raidsupply
import raidteams
import seatbags
from test_guildsocial_bridge import bridge


def _stack(
    *,
    holder: str = "Mira",
    loc: str = itemplan.BACKPACK,
    entry: int = 9001,
    name: str = "Iron Belt",
    item_class: int = itemplan.C_ARMOR,
    subclass: int = itemplan.PLATE,
    quality: int = 2,
    sell: int = 8000,
    bind: int | None = itemplan.BIND_EQUIP,
    soulbound: bool | None = False,
    req_level: int = 50,
    item_level: int = 55,
    fire_res: int | None = 0,
    quest_needed: bool | None = False,
    guid: int = 5001,
    index: int = 0,
) -> itemplan.Stack:
    return itemplan.Stack(
        holder=holder,
        loc=loc,
        entry=entry,
        name=name,
        item_class=item_class,
        subclass=subclass,
        quality=quality,
        count=1,
        sell=sell,
        bind=bind,
        req_level=req_level,
        item_level=item_level,
        index=index,
        fire_res=fire_res,
        soulbound=soulbound,
        quest_needed=quest_needed,
        guid=guid,
    )


def _member(
    name: str = "Mira",
    *,
    family: str = "Alpha",
    level: int = 60,
    class_id: int = itemplan.MAGE,
    carried_slots: int = 4,  # 1 stack carried -> 3 free (< BAG_FLOOR = 8)
    bank_slots: int = 0,
) -> itemplan.Member:
    return itemplan.Member(
        name=name,
        family=family,
        level=level,
        class_id=class_id,
        carried_slots=carried_slots,
        bank_slots=bank_slots,
    )


def _full_ctx(**kw) -> itemplan.Context:
    base = dict(
        open_quest_items={"Mira": frozenset()},
        guild_free={("Alpha", itemplan.GUILD_TAB_GEAR): 0},
        bank_read=True,
        guild_bank_full=True,
        worn_read=True,
        free_slots_read=frozenset({"Mira"}),
    )
    base.update(kw)
    return itemplan.Context(**base)


def _policy_row(**kw) -> dict:
    base = dict(
        holder="Mira",
        item_guid=5001,
        entry=9001,
        name="Iron Belt",
        quality=lootpolicy.UNCOMMON,
        item_class=itemplan.C_ARMOR,
        subclass=itemplan.PLATE,
        inventory_type=6,
        required_level=50,
        allowable_class=-1,
        bonding=itemplan.BIND_EQUIP,
        instance_flags=0,
        sell_price=8000,
        holder_class=itemplan.MAGE,
        holder_level=60,
        fire_res=0,
        start_quest=0,
        quest_needed=False,
        disenchant_id=0,
        disenchant_skill=-1,
    )
    base.update(kw)
    return base


class TestItemPlanFullBanksGearExit(unittest.TestCase):
    def test_unbound_green_falls_back_to_vendor_last_when_both_banks_full(self):
        s = _stack(quality=2, bind=itemplan.BIND_EQUIP, soulbound=False, sell=8000)
        plan = itemplan.plan([s], [_member()], _full_ctx())
        (d,) = plan.decisions
        self.assertEqual(d.route, itemplan.SELL_VENDOR)
        self.assertEqual(d.options[-1], itemplan.SELL_VENDOR)
        self.assertIn(itemplan.GUILD_BANK, d.options)
        self.assertIn(itemplan.BANK_PERSONAL, d.options)

    def test_soulbound_green_and_soulbound_blue_fall_back_to_vendor_last(self):
        green_sb = _stack(
            entry=9001, quality=2, bind=itemplan.BIND_PICKUP, soulbound=True, index=0
        )
        blue_sb = _stack(
            entry=9002, quality=3, bind=itemplan.BIND_PICKUP, soulbound=True, index=1
        )
        plan = itemplan.plan(
            [green_sb, blue_sb],
            [_member(carried_slots=5)],  # 2 stacks carried -> 3 free (< 8)
            _full_ctx(),
        )
        by_entry = {d.entry: d for d in plan.decisions}
        for entry in (9001, 9002):
            self.assertEqual(by_entry[entry].route, itemplan.SELL_VENDOR)
            self.assertEqual(by_entry[entry].options[-1], itemplan.SELL_VENDOR)
            self.assertIn(itemplan.BANK_PERSONAL, by_entry[entry].options)

    def test_personal_bank_with_room_beats_vendor(self):
        s = _stack(quality=2, bind=itemplan.BIND_PICKUP, soulbound=True)
        plan = itemplan.plan([s], [_member(bank_slots=10)], _full_ctx())
        (d,) = plan.decisions
        self.assertEqual(d.route, itemplan.BANK_PERSONAL)
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)

    def test_guild_bank_with_room_beats_vendor(self):
        s = _stack(quality=2, bind=itemplan.BIND_EQUIP, soulbound=False)
        ctx = _full_ctx(
            guild_free={("Alpha", itemplan.GUILD_TAB_GEAR): 5},
            guild_bank_full=False,
        )
        plan = itemplan.plan([s], [_member()], ctx)
        (d,) = plan.decisions
        self.assertEqual(d.route, itemplan.GUILD_BANK)
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)

    def test_holder_at_or_above_bag_floor_does_not_vendor(self):
        s = _stack(quality=2, bind=itemplan.BIND_PICKUP, soulbound=True)
        # 1 stack carried, 9 slots -> 8 free (>= BAG_FLOOR = 8)
        plan = itemplan.plan([s], [_member(carried_slots=9)], _full_ctx())
        (d,) = plan.decisions
        self.assertNotEqual(d.route, itemplan.SELL_VENDOR)

    def test_never_epic(self):
        for bound, sb in ((itemplan.BIND_EQUIP, False), (itemplan.BIND_PICKUP, True)):
            s = _stack(quality=4, bind=bound, soulbound=sb, sell=35000)
            plan = itemplan.plan([s], [_member()], _full_ctx())
            (d,) = plan.decisions
            self.assertNotEqual(d.route, itemplan.SELL_VENDOR)
            self.assertNotIn(itemplan.SELL_VENDOR, d.options)

    def test_never_unbound_blue(self):
        s = _stack(quality=3, bind=itemplan.BIND_EQUIP, soulbound=False, sell=15000)
        plan = itemplan.plan([s], [_member()], _full_ctx())
        (d,) = plan.decisions
        self.assertNotEqual(d.route, itemplan.SELL_VENDOR)
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)

    def test_never_piece_holder_wears_or_would_wear(self):
        worn_s = _stack(loc=itemplan.WORN, quality=2, soulbound=True)
        plan_worn = itemplan.plan([worn_s], [_member()], _full_ctx())
        self.assertEqual(plan_worn.decisions[0].route, itemplan.KEEP_CARRY)

        wear_s = _stack(
            entry=9010,
            subclass=itemplan.CLOTH,
            quality=2,
            soulbound=True,
        )
        plan_wear = itemplan.plan(
            [wear_s],
            [_member()],
            _full_ctx(gear_verdict={("Mira", 9010): "wear"}),
        )
        self.assertEqual(plan_wear.decisions[0].route, itemplan.KEEP_CARRY)

    def test_never_tradable_upgrade_for_family_member_in_reach(self):
        s = _stack(
            subclass=itemplan.PLATE,
            quality=2,
            bind=itemplan.BIND_EQUIP,
            soulbound=False,
            req_level=55,
        )
        mira = _member("Mira", class_id=itemplan.MAGE, carried_slots=4, bank_slots=0)
        # Dorn (Warrior in same family) can wear it now, even with full bags
        dorn = _member("Dorn", class_id=itemplan.WARRIOR, carried_slots=2, bank_slots=0)
        ctx = _full_ctx(
            open_quest_items={"Mira": frozenset(), "Dorn": frozenset()},
            free_slots_read=frozenset({"Mira", "Dorn"}),
        )
        plan = itemplan.plan([s], [mira, dorn], ctx)
        (d,) = plan.decisions
        self.assertNotEqual(d.route, itemplan.SELL_VENDOR)
        self.assertNotIn(itemplan.SELL_VENDOR, d.options)

    def test_never_fire_resistance_piece(self):
        s_fr = _stack(entry=9020, quality=2, soulbound=True, fire_res=15)
        plan_fr = itemplan.plan([s_fr], [_member()], _full_ctx())
        self.assertNotEqual(plan_fr.decisions[0].route, itemplan.SELL_VENDOR)

        raid_fr_entry = raidsupply.FIRE_GEAR[0].entry
        s_raid = _stack(entry=raid_fr_entry, quality=2, soulbound=True, fire_res=0)
        plan_raid = itemplan.plan([s_raid], [_member()], _full_ctx())
        self.assertNotEqual(plan_raid.decisions[0].route, itemplan.SELL_VENDOR)

    def test_never_quest_item(self):
        s_q = _stack(entry=9030, quality=2, soulbound=True, quest_needed=True)
        plan_q = itemplan.plan([s_q], [_member()], _full_ctx())
        self.assertEqual(plan_q.decisions[0].route, itemplan.KEEP_CARRY)

        s_open = _stack(entry=9031, quality=2, soulbound=True, quest_needed=False)
        plan_open = itemplan.plan(
            [s_open],
            [_member()],
            _full_ctx(open_quest_items={"Mira": frozenset({9031})}),
        )
        self.assertEqual(plan_open.decisions[0].route, itemplan.KEEP_CARRY)

    def test_never_zero_vendor_price(self):
        s = _stack(quality=2, soulbound=True, sell=0)
        plan = itemplan.plan([s], [_member()], _full_ctx())
        self.assertNotEqual(plan.decisions[0].route, itemplan.SELL_VENDOR)

    def test_never_when_any_fact_is_unread(self):
        base_s = _stack(quality=2, bind=itemplan.BIND_EQUIP, soulbound=False)
        # Unread personal bank
        p = itemplan.plan([base_s], [_member()], _full_ctx(bank_read=False))
        self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR)
        # Unread guild bank
        p = itemplan.plan([base_s], [_member()], _full_ctx(guild_bank_full=None))
        self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR)
        # Unread worn gear
        p = itemplan.plan([base_s], [_member()], _full_ctx(worn_read=False))
        self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR)
        # Unread quest log
        p = itemplan.plan([base_s], [_member()], _full_ctx(open_quest_items=None))
        self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR)
        # Unread free slots
        p = itemplan.plan([base_s], [_member()], _full_ctx(free_slots_read=frozenset()))
        self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR)
        # Unread fire resistance
        s_no_fr = _stack(quality=2, soulbound=True, fire_res=None)
        p = itemplan.plan([s_no_fr], [_member()], _full_ctx(fire_gear=None))
        self.assertEqual(p.decisions[0].route, itemplan.KEEP_CARRY)
        # Unread soulbound flag
        s_no_sb = _stack(quality=2, bind=itemplan.BIND_EQUIP, soulbound=None)
        p = itemplan.plan([s_no_sb], [_member()], _full_ctx())
        self.assertNotEqual(p.decisions[0].route, itemplan.SELL_VENDOR)
        # Unread binding
        s_no_bind = _stack(quality=2, bind=None, soulbound=False)
        p = itemplan.plan([s_no_bind], [_member()], _full_ctx())
        self.assertEqual(p.decisions[0].route, itemplan.KEEP_CARRY)


class TestLootPolicyFullBanksGearExit(unittest.TestCase):
    GUILD = frozenset({itemplan.WARRIOR, itemplan.MAGE})

    def test_header_documents_full_banks_gear_exit(self):
        doc = lootpolicy.__doc__ or ""
        self.assertIn("BAG_FLOOR", doc)
        self.assertIn("soulbound", doc.lower())

    def test_unbound_green_and_soulbound_blue_vendor_when_both_banks_full(self):
        # Unbound green upgrades nobody -> VENDOR when full_banks_gear returns True
        v_green = lootpolicy.decide(
            _policy_row(quality=lootpolicy.UNCOMMON, instance_flags=0, bonding=2),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_green.route, lootpolicy.VENDOR)

        # Without full_banks_gear -> shelves (BANK_OR_AUCTION)
        v_shelf = lootpolicy.decide(
            _policy_row(quality=lootpolicy.UNCOMMON, instance_flags=0, bonding=2),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
        )
        self.assertEqual(v_shelf.route, lootpolicy.BANK_OR_AUCTION)

        # Unbound green upgrading ONLY out-of-reach member -> VENDOR when full banks
        v_oor = lootpolicy.decide(
            _policy_row(quality=lootpolicy.UNCOMMON, instance_flags=0, bonding=2),
            self.GUILD,
            upgrade=lambda _r: ("OtherGuild",),
            reach=lambda _names: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_oor.route, lootpolicy.VENDOR)

        # Soulbound blue upgrades nobody -> VENDOR
        v_blue_sb = lootpolicy.decide(
            _policy_row(
                quality=lootpolicy.RARE,
                bonding=1,
                instance_flags=1,
                holder_level=60,
                required_level=50,
            ),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_blue_sb.route, lootpolicy.VENDOR)

    def for_raiders(self, wanted, full=True, reach=None, **row):
        """The route of an unbound green `wanted` would wear, held by a raid seat
        of a guild whose only raiders are Mira and Tobin."""
        facts = {"quality": lootpolicy.UNCOMMON, "instance_flags": 0, "bonding": 2}
        return lootpolicy.decide(
            _policy_row(**{**facts, **row}),
            self.GUILD,
            upgrade=lambda _r: wanted,
            reach=reach,
            enchanters=lambda: {},
            full_banks_gear=lambda _r: full,
            raiders=lambda names: tuple(n for n in names if n in ("Mira", "Tobin")),
        ).route

    def test_a_full_raid_seat_sells_what_helps_no_raider(self):
        self.assertEqual(self.for_raiders(("Nobbin", "Wessa")), lootpolicy.VENDOR)

    def test_it_keeps_what_helps_one_raider(self):
        self.assertEqual(self.for_raiders(("Nobbin", "Tobin")), lootpolicy.UPGRADE)

    def test_with_room_it_keeps_what_helps_any_member(self):
        self.assertEqual(self.for_raiders(("Nobbin",), full=False), lootpolicy.UPGRADE)

    def test_a_blue_that_can_be_given_stays(self):
        blue = self.for_raiders(("Nobbin",), quality=lootpolicy.RARE)
        self.assertEqual(blue, lootpolicy.UPGRADE)

    def test_a_judge_that_did_not_answer_sells_nothing(self):
        self.assertEqual(self.for_raiders(None), lootpolicy.HOLD)

    def test_the_bridge_asks_it_for_raid_seats_only(self):
        seat = sorted(seatbags._all_seat_names())[0]
        head = sorted(raidteams.seat_names() - seatbags._all_seat_names())[0]
        judge = bridge._raiders_for(seat)
        self.assertEqual(judge(("Nobbin", seat, head)), (seat, head))
        self.assertIsNone(bridge._raiders_for(head))
        self.assertIsNone(bridge._raiders_for("Nobbin"))

    def test_policy_never_epic(self):
        for bonding, flags in ((2, 0), (1, 1)):
            v = lootpolicy.decide(
                _policy_row(
                    quality=lootpolicy.EPIC, bonding=bonding, instance_flags=flags
                ),
                self.GUILD,
                upgrade=lambda _r: (),
                enchanters=lambda: {},
                full_banks_gear=lambda _r: True,
            )
            self.assertNotEqual(v.route, lootpolicy.VENDOR)

    def test_policy_never_unbound_blue(self):
        v = lootpolicy.decide(
            _policy_row(quality=lootpolicy.RARE, bonding=2, instance_flags=0),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v.route, lootpolicy.BANK_OR_AUCTION)

    def test_policy_never_worn_or_upgrade_for_holder_or_guildmate_in_reach(self):
        # Equipped piece
        v_eq = lootpolicy.decide(
            _policy_row(equipment_slot=6),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertNotEqual(v_eq.route, lootpolicy.VENDOR)

        # Upgrade for holder
        v_self = lootpolicy.decide(
            _policy_row(),
            self.GUILD,
            upgrade=lambda _r: ("Mira",),
            reach=lambda names: names,
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_self.route, lootpolicy.UPGRADE)

        # Upgrade for tradable guildmate in reach
        v_mate = lootpolicy.decide(
            _policy_row(),
            self.GUILD,
            upgrade=lambda _r: ("Dorn",),
            reach=lambda names: names,
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_mate.route, lootpolicy.UPGRADE)

    def test_policy_never_fire_resistance_or_unread_fire_res(self):
        # fire_res > 0
        v_fr = lootpolicy.decide(
            _policy_row(fire_res=10),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertNotEqual(v_fr.route, lootpolicy.VENDOR)

        # raidsupply.FIRE_GEAR entry
        v_raid = lootpolicy.decide(
            _policy_row(entry=raidsupply.FIRE_GEAR[0].entry, fire_res=0),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertNotEqual(v_raid.route, lootpolicy.VENDOR)

        # fire_res missing/unread -> NEVER vendor
        row_no_fr = _policy_row()
        del row_no_fr["fire_res"]
        v_unread = lootpolicy.decide(
            row_no_fr,
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertNotEqual(v_unread.route, lootpolicy.VENDOR)

    def test_policy_never_quest_item_or_unread_facts(self):
        # Quest needed
        v_q = lootpolicy.decide(
            _policy_row(quest_needed=True),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_q.route, lootpolicy.HOLD)

        # Start quest > 0
        v_sq = lootpolicy.decide(
            _policy_row(start_quest=1234),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertNotEqual(v_sq.route, lootpolicy.VENDOR)

        # Unread quest_needed -> HOLD stays HOLD
        v_uq = lootpolicy.decide(
            _policy_row(quest_needed=None),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_uq.route, lootpolicy.HOLD)

        # Unread upgrade judge -> HOLD stays HOLD
        v_uu = lootpolicy.decide(
            _policy_row(),
            self.GUILD,
            upgrade=lambda _r: None,
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_uu.route, lootpolicy.HOLD)

        # Unread binding -> HOLD stays HOLD
        v_ub = lootpolicy.decide(
            _policy_row(instance_flags=None),
            self.GUILD,
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_ub.route, lootpolicy.HOLD)

        # Unread guild classes -> HOLD stays HOLD
        v_uc = lootpolicy.decide(
            _policy_row(),
            frozenset(),
            upgrade=lambda _r: (),
            enchanters=lambda: {},
            full_banks_gear=lambda _r: True,
        )
        self.assertEqual(v_uc.route, lootpolicy.HOLD)


class TestSeatBagsFullBanksIntegration(unittest.TestCase):
    def test_seatbags_sells_surplus_green_and_bound_blue_only_when_both_banks_full(
        self,
    ):
        templates = {
            9101: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_EQUIP,
                "inventory_type": 5,
                "item_level": 55,
                "req_level": 50,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "allowable_class": -1,
            },
            9102: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_PICKUP,
                "inventory_type": 7,
                "item_level": 55,
                "req_level": 50,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "allowable_class": -1,
            },
            9103: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_EQUIP,
                "inventory_type": 8,
                "item_level": 55,
                "req_level": 50,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "allowable_class": -1,
            },
            9104: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_PICKUP,
                "inventory_type": 9,
                "item_level": 60,
                "req_level": 55,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "allowable_class": -1,
            },
            9105: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_PICKUP,
                "inventory_type": 10,
                "item_level": 55,
                "req_level": 50,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 15,
                "allowable_class": -1,
            },
        }
        rows = [
            # Unbound green plate -> SELL
            {
                "holder": "Mira",
                "item_guid": 101,
                "entry": 9101,
                "name": "Green Plate",
                "item_class": itemplan.C_ARMOR,
                "quality": 2,
                "count": 1,
                "sell_price": 8000,
            },
            # Soulbound blue plate -> SELL
            {
                "holder": "Mira",
                "item_guid": 102,
                "entry": 9102,
                "name": "Bound Blue Legs",
                "item_class": itemplan.C_ARMOR,
                "quality": 3,
                "count": 1,
                "sell_price": 12000,
            },
            # Unbound blue plate -> NEVER SELL
            {
                "holder": "Mira",
                "item_guid": 103,
                "entry": 9103,
                "name": "Unbound Blue Boots",
                "item_class": itemplan.C_ARMOR,
                "quality": 3,
                "count": 1,
                "sell_price": 12000,
            },
            # Soulbound epic -> NEVER SELL
            {
                "holder": "Mira",
                "item_guid": 104,
                "entry": 9104,
                "name": "Epic Wrists",
                "item_class": itemplan.C_ARMOR,
                "quality": 4,
                "count": 1,
                "sell_price": 25000,
            },
            # Soulbound green Fire Resistance -> NEVER SELL
            {
                "holder": "Mira",
                "item_guid": 105,
                "entry": 9105,
                "name": "Ember Gauntlets",
                "item_class": itemplan.C_ARMOR,
                "quality": 2,
                "count": 1,
                "sell_price": 8000,
            },
        ]
        worn_rows = [{"name": "Mira", "class_id": itemplan.MAGE, "level": 60}]
        extras = itemplan_shadow.Extras(
            worn={"Mira": {"chest": {"entry": 1, "item_level": 60}}},
            templates=templates,
            instance_soulbound={
                101: False,
                102: True,
                103: False,
                104: True,
                105: True,
            },
            open_quest_items={"Mira": frozenset()},
            bank_free={"Mira": 0},
            guild_free={("seats", itemplan.GUILD_TAB_GEAR): 0},
            guild_crafters=(),
            worn_bags={"Mira": (16, 16, 16, 16)},
        )
        sp = seatbags.plan_for(
            ["Mira"],
            "seats",
            rows,
            {"Mira": 0},
            extras,
            worn_rows=worn_rows,
        )
        sold_entries = {c.entry for c in sp.sales.get("Mira", ())}
        self.assertEqual(sold_entries, {9101, 9102})

    def test_guild_bank_with_five_free_slots_seat_sells_head_family_does_not(self):
        templates = {
            9201: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_EQUIP,
                "inventory_type": 5,
                "item_level": 55,
                "req_level": 50,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "allowable_class": -1,
            },
            9202: {
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "bonding": itemplan.BIND_PICKUP,
                "inventory_type": 7,
                "item_level": 55,
                "req_level": 50,
                "required_skill_rank": 0,
                "container_slots": 0,
                "fire_res": 0,
                "allowable_class": -1,
            },
        }
        # Raid seat Mira: guild bank has 5 free slots -> seat still sells both.
        seat_rows = [
            {
                "holder": "Mira",
                "item_guid": 201,
                "entry": 9201,
                "name": "Green Plate",
                "item_class": itemplan.C_ARMOR,
                "quality": 2,
                "count": 1,
                "sell_price": 8000,
            },
            {
                "holder": "Mira",
                "item_guid": 202,
                "entry": 9202,
                "name": "Bound Blue Legs",
                "item_class": itemplan.C_ARMOR,
                "quality": 3,
                "count": 1,
                "sell_price": 12000,
            },
        ]
        seat_extras = itemplan_shadow.Extras(
            worn={"Mira": {"chest": {"entry": 1, "item_level": 60}}},
            templates=templates,
            instance_soulbound={201: False, 202: True},
            open_quest_items={"Mira": frozenset()},
            bank_free={"Mira": 0},
            guild_free={("seats", itemplan.GUILD_TAB_GEAR): 5},
            guild_crafters=(),
            worn_bags={"Mira": (16, 16, 16, 16)},
        )
        sp = seatbags.plan_for(
            ["Mira"],
            "seats",
            seat_rows,
            {"Mira": 0},
            seat_extras,
            worn_rows=[{"name": "Mira", "class_id": itemplan.MAGE, "level": 60}],
        )
        self.assertEqual({c.entry for c in sp.sales.get("Mira", ())}, {9201, 9202})

        # Head family member Kael: guild bank has 5 free slots -> does NOT sell.
        head_rows = [
            {
                "holder": "Kael",
                "item_guid": 301,
                "entry": 9201,
                "name": "Green Plate",
                "item_class": itemplan.C_ARMOR,
                "quality": 2,
                "count": 1,
                "sell_price": 8000,
            },
            {
                "holder": "Kael",
                "item_guid": 302,
                "entry": 9202,
                "name": "Bound Blue Legs",
                "item_class": itemplan.C_ARMOR,
                "quality": 3,
                "count": 1,
                "sell_price": 12000,
            },
        ]
        head_extras = itemplan_shadow.Extras(
            worn={"Kael": {"chest": {"entry": 1, "item_level": 60}}},
            templates=templates,
            instance_soulbound={301: False, 302: True},
            open_quest_items={"Kael": frozenset()},
            bank_free={"Kael": 0},
            guild_free={("Alpha", itemplan.GUILD_TAB_GEAR): 5},
            guild_crafters=(),
            worn_bags={"Kael": (16, 16, 16, 16)},
        )
        rep = itemplan_shadow.shadow(
            ["Kael"],
            "Alpha",
            head_rows,
            {"Kael": 0},
            worn_rows=[{"name": "Kael", "class_id": itemplan.MAGE, "level": 60}],
            extras=head_extras,
        )
        self.assertFalse(
            [d for d in rep.plan.decisions if d.route == itemplan.SELL_VENDOR]
        )


class TestBridgeFullBanksExitSafety(unittest.TestCase):
    @staticmethod
    def _load_bridge_helpers(ns: dict):
        import ast
        import pathlib

        source = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        wanted = {
            "_guild_bank_read_full_for_depositor",
            "_cached_enabled_roster_names",
            "_holder_full_banks_for_gear",
            "_is_full_banks_gear_exit",
        }
        nodes = [
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in wanted
        ]
        mod = ast.Module(body=nodes, type_ignores=[])
        exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102 - test extracts pure functions from bridge.py
        return ns

    def test_random_fire_resistance_and_unreadable_suffix_and_start_quest_refuse(self):
        import bank
        import bankforecast
        import logging

        class _FakeMySQLError(Exception):
            pass

        fake_pymysql = type(
            "pymysql",
            (),
            {"err": type("err", (), {"MySQLError": _FakeMySQLError})},
        )
        ns = {
            "bank": bank,
            "bankforecast": bankforecast,
            "itemplan": itemplan,
            "lootpolicy": lootpolicy,
            "pymysql": fake_pymysql,
            "log": logging.getLogger("test"),
            "_plan_cache": lambda: None,
            "_jev_item_book": lambda: type(
                "Book",
                (),
                {
                    "properties": {
                        100: ("of Fire Resistance", ()),
                        200: ("of the Bear", ()),
                    },
                    "suffixes": {},
                },
            )(),
            "_fetch_enabled_roster_names": lambda: {"Kael"},
            "_fetch_free_slots": lambda names: {n: 2 for n in names},
            "_fetch_bank_items": lambda names: [
                {"holder": n, "bag": 0, "slot": 39 + i, "item_guid": 700 + i}
                for n in names
                for i in range(28)
            ],
            "_fetch_guild_bank_setup": lambda _names: {
                "purchased_tabs": 2,
                "deposit_rank_ids": (0,),
                "member_ranks": {"Mira": 2, "Kael": 0},
                "tab_items": {0: 98, 1: 93},  # 5 free slots in Gear tab
            },
        }
        self._load_bridge_helpers(ns)
        judge = ns["_is_full_banks_gear_exit"]
        # Fire Resistance suffix -> NEVER
        self.assertFalse(judge("Mira", {"random_property_id": 100, "start_quest": 0}))
        # Unreadable suffix -> NEVER (fail closed)
        self.assertFalse(judge("Mira", {"random_property_id": 999, "start_quest": 0}))
        # Quest starter -> NEVER
        self.assertFalse(judge("Mira", {"random_property_id": 0, "start_quest": 555}))
        # Unread start_quest -> NEVER
        self.assertFalse(judge("Mira", {"random_property_id": 0}))
        # Guild bank has 5 free slots: raid seat Mira sells, head family Kael does NOT.
        self.assertTrue(judge("Mira", {"random_property_id": 200, "start_quest": 0}))
        self.assertFalse(judge("Kael", {"random_property_id": 200, "start_quest": 0}))
        # Head family Kael DOES sell once guild bank is also full.
        ns["_fetch_guild_bank_setup"] = lambda _names: {
            "purchased_tabs": 2,
            "deposit_rank_ids": (0,),
            "member_ranks": {"Kael": 0},
            "tab_items": {0: 98, 1: 98},
        }
        self.assertTrue(judge("Kael", {"random_property_id": 200, "start_quest": 0}))

        # DB failure -> fails closed as False
        def _boom(_names):
            raise _FakeMySQLError("db down")

        ns["_fetch_free_slots"] = _boom
        self.assertFalse(judge("Mira", {"random_property_id": 200, "start_quest": 0}))


if __name__ == "__main__":
    unittest.main()
