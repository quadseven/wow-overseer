"""Uncommon vault BoE and Twilight Cultist gear clears to vendor, and the
deposit side takes the same decision at the source (#2261).

Order for uncommon (quality 2) unbound gear:
  1. A guildmate who would wear it as an upgrade by the gear plan's own score
     (`gearrouting` / `equipscore`) keeps it for withdrawal/hand-off.
  2. Otherwise, vendor it (green only; never blue or epic; never raid, fire
     resistance, craft, tool, or quest gear).

Both sides share `bankforecast.is_uncommon_surplus_gear_row` /
`_is_uncommon_vault_gear`: the clearing side withdraws unworn vault greens
(including Twilight Cultist pieces with bonding 0 and pieces above 1 gold),
and the deposit side (`lootpolicy` -> `itemplan` -> `itemplan_route` / `bank`)
routes carried unworn greens straight to `SELL_VENDOR` instead of guild bank
tab 1 (`Gear for Later`).
"""

import ast
import pathlib
import types
import unittest

import bank
import bankforecast as bf
import clearance
import disposition
import itemplan
import itemplan_route
import lootpolicy
import raidsupply

HERE = pathlib.Path(__file__).resolve().parents[1]

TWILIGHT_ROBE = 20407
TWILIGHT_MANTLE = 20406
MYRMIDON_DEFENDER = 8134
GRINNING_AXE = 1639
SMOOTHBORE_GUN = 15322
WARBRINGER_GAUNTLETS = 14942
RARE_SWORD = 90001
EPIC_HELM = 90002
FIRE_RES_CLOAK = 90003
QUEST_SWORD = 90004
TOOL_SKINNING_KNIFE = 7005
FISHING_POLE = 6256


def _gear_item(
    entry,
    name,
    *,
    item_class=bf.ITEM_CLASS_ARMOR if hasattr(bf, "ITEM_CLASS_ARMOR") else 4,
    subclass=1,
    quality=2,
    sell_price=2581,
    bonding=2,
    inventory_type=5,
    fire_res=0,
    start_quest=0,
    required_reputation=0,
):
    return bf.Item(
        entry=entry,
        name=name,
        item_class=item_class,
        subclass=subclass,
        quality=quality,
        max_stack=1,
        sell_price=sell_price,
        start_quest=start_quest,
        bonding=bonding,
        required_reputation=required_reputation,
        fire_res=fire_res,
        inventory_type=inventory_type,
    )


def _takers():
    return (
        bf.Withdrawer("Bram", rank=0, free_slots=24, allowance={0: 20, 1: 20}),
        bf.Withdrawer("Tala", rank=1, free_slots=20, allowance={0: 10, 1: 10}),
    )


class VaultGreenGearClearing(unittest.TestCase):
    def _vault_fixture(self):
        items = {
            SMOOTHBORE_GUN: _gear_item(
                SMOOTHBORE_GUN,
                "Smoothbore Gun",
                item_class=2,
                subclass=3,
                sell_price=7745,
                inventory_type=26,
            ),
            GRINNING_AXE: _gear_item(
                GRINNING_AXE,
                "Grinning Axe",
                item_class=2,
                subclass=1,
                sell_price=28460,
                inventory_type=17,
            ),
            MYRMIDON_DEFENDER: _gear_item(
                MYRMIDON_DEFENDER,
                "Myrmidon's Defender",
                item_class=4,
                subclass=6,
                sell_price=15993,
                inventory_type=14,
            ),
            WARBRINGER_GAUNTLETS: _gear_item(
                WARBRINGER_GAUNTLETS,
                "Warbringer's Gauntlets",
                item_class=4,
                subclass=4,
                sell_price=4443,
                inventory_type=10,
            ),
            TWILIGHT_ROBE: _gear_item(
                TWILIGHT_ROBE,
                "Twilight Cultist Robe",
                item_class=4,
                subclass=1,
                sell_price=2581,
                bonding=0,
                inventory_type=5,
            ),
            TWILIGHT_MANTLE: _gear_item(
                TWILIGHT_MANTLE,
                "Twilight Cultist Mantle",
                item_class=4,
                subclass=1,
                sell_price=1929,
                bonding=0,
                inventory_type=3,
            ),
        }
        stacks = [
            bf.Stack(guid=101, entry=SMOOTHBORE_GUN, count=1, tab=0),
            bf.Stack(guid=102, entry=GRINNING_AXE, count=1, tab=1),
            # Two copies of Myrmidon's Defender: guid 103 upgrades a guildmate,
            # guid 104 is spare and should go to vendor.
            bf.Stack(guid=103, entry=MYRMIDON_DEFENDER, count=1, tab=1),
            bf.Stack(guid=104, entry=MYRMIDON_DEFENDER, count=1, tab=1),
            bf.Stack(guid=105, entry=WARBRINGER_GAUNTLETS, count=1, tab=1),
            bf.Stack(guid=106, entry=TWILIGHT_ROBE, count=1, tab=1),
            bf.Stack(guid=107, entry=TWILIGHT_ROBE, count=1, tab=1),
            bf.Stack(guid=108, entry=TWILIGHT_MANTLE, count=1, tab=1),
        ]
        return stacks, items

    def test_unworn_vault_greens_and_twilight_pieces_vendor_while_upgrades_stay_kept(
        self,
    ):
        stacks, items = self._vault_fixture()
        members = [bf.Member("Bram", level=60, family=True)]
        # Stale expired asks in auction history must not divert greens to SELL.
        expired = [
            {
                "house": 2,
                "item_entry": GRINNING_AXE,
                "item_count": 1,
                "bid": 200000,
                "buyout": 200000,
                "price_paid": 0,
                "outcome": "expired",
            }
        ]
        fc = bf.plan(
            stacks,
            items,
            members,
            {},
            history=expired,
            house=2,
            gear_upgrades=frozenset({103}),
        )
        by_guid = {d.stack.guid: d for d in fc.decisions()}

        # Copy 103 is a guildmate upgrade by gearrouting -> KEEP (NOW).
        self.assertEqual(by_guid[103].action, bf.KEEP)
        self.assertEqual(by_guid[103].kind, bf.NOW)

        # Every unworn green (including Twilight Cultist bonding=0 and >1g BoEs)
        # is SURPLUS -> VENDOR and withdrawn by plan_surplus_withdrawals.
        for guid in (101, 102, 104, 105, 106, 107, 108):
            dec = by_guid[guid]
            self.assertEqual(dec.kind, bf.SURPLUS, dec.item)
            self.assertEqual(dec.action, bf.VENDOR, dec.item)
            self.assertTrue(dec.surplus_green_gear, dec.item)
            self.assertIn(dec.stack.entry, fc.over_target, dec.item)

        taken = bf.plan_surplus_withdrawals(fc, _takers(), visit=10)
        # Notice guid 102 (2g84s) and guid 104 (1g59s) are above 1g CONFIRM_VALUE
        # and are still withdrawn because surplus_green_gear is confirmed.
        self.assertEqual(
            {w.stack.guid for w in taken}, {101, 102, 104, 105, 106, 107, 108}
        )
        self.assertNotIn(103, {w.stack.guid for w in taken})
        self.assertTrue(all(w.source == bf.WITHDRAW_SOURCE for w in taken))

    def test_unread_gear_upgrades_fails_closed_and_keeps_all_vault_greens(self):
        stacks, items = self._vault_fixture()
        fc = bf.plan(
            stacks,
            items,
            [bf.Member("Bram", level=60, family=True)],
            {},
            gear_upgrades=None,
        )
        for dec in fc.decisions():
            self.assertEqual(dec.action, bf.KEEP, dec.item)
            self.assertEqual(dec.kind, bf.UNJUDGED, dec.item)
        self.assertEqual(bf.plan_surplus_withdrawals(fc, _takers(), visit=10), ())

    def test_blue_epic_raid_fire_res_craft_tool_and_quest_gear_stay_kept(self):
        raid_fire_entry = raidsupply.FIRE_GEAR[0].entry
        # Linen Cloth (2589) is on the Tailoring ladder (skill 1..75).
        ladder_entry = 2589
        items = {
            RARE_SWORD: _gear_item(
                RARE_SWORD, "Rare Blade", item_class=2, quality=3, sell_price=15000
            ),
            EPIC_HELM: _gear_item(
                EPIC_HELM, "Epic Helm", item_class=4, quality=4, sell_price=40000
            ),
            FIRE_RES_CLOAK: _gear_item(
                FIRE_RES_CLOAK, "Fire Cloak", quality=2, sell_price=5000, fire_res=12
            ),
            raid_fire_entry: _gear_item(
                raid_fire_entry, "Raid Fire Leggings", quality=2, sell_price=5000
            ),
            ladder_entry: _gear_item(
                ladder_entry, "Ladder Craft Piece", quality=2, sell_price=500
            ),
            QUEST_SWORD: _gear_item(
                QUEST_SWORD, "Quest Starter Blade", item_class=2, start_quest=77
            ),
            90005: _gear_item(90005, "Quest Bound Armor", bonding=bf.QUEST_BONDING),
            90006: _gear_item(90006, "BoP Armor", bonding=1),
            90007: _gear_item(90007, "Priceless Green", sell_price=0),
            90008: _gear_item(90008, "Rep Green", required_reputation=529),
            TOOL_SKINNING_KNIFE: _gear_item(
                TOOL_SKINNING_KNIFE,
                "Skinning Knife",
                item_class=2,
                subclass=15,
                sell_price=50,
                inventory_type=13,
            ),
            FISHING_POLE: _gear_item(
                FISHING_POLE,
                "Big Iron Fishing Pole",
                item_class=2,
                subclass=20,
                sell_price=500,
                inventory_type=17,
            ),
        }
        stacks = [
            bf.Stack(guid=200 + i, entry=entry, count=1, tab=1)
            for i, entry in enumerate(items)
        ]
        # Member climbs Tailoring (197) at skill 10 so ladder_entry is needed.
        members = [bf.Member("Bram", level=60, skills={197: 10}, family=True)]
        fc = bf.plan(
            stacks,
            items,
            members,
            {},
            gear_upgrades=frozenset(),
        )
        for dec in fc.decisions():
            self.assertNotEqual(dec.action, bf.VENDOR, dec.item)
            self.assertFalse(dec.surplus_green_gear, dec.item)
        self.assertEqual(
            [
                w
                for w in bf.plan_surplus_withdrawals(fc, _takers(), visit=20)
                if w.source == bf.WITHDRAW_SOURCE
            ],
            [],
        )


class DepositSideMatchesClearingSide(unittest.TestCase):
    def _policy_row(
        self,
        guid,
        entry,
        name,
        *,
        quality=2,
        bonding=2,
        item_class=4,
        subclass=1,
        inventory_type=5,
        sell_price=2581,
        fire_res=0,
        start_quest=0,
        required_reputation=0,
        quest_needed=False,
        random_property_id=0,
    ):
        return {
            "holder": "Drak",
            "item_guid": guid,
            "entry": entry,
            "name": name,
            "quality": quality,
            "item_class": item_class,
            "subclass": subclass,
            "inventory_type": inventory_type,
            "required_level": 60,
            "item_level": 60,
            "allowable_class": -1,
            "bonding": bonding,
            "instance_flags": 0,
            "sell_price": sell_price,
            "fire_res": fire_res,
            "start_quest": start_quest,
            "required_reputation": required_reputation,
            "quest_needed": quest_needed,
            "random_property_id": random_property_id,
            "disenchant_id": 1,
            "disenchant_skill": 225,
            "holder_class": 11,
            "holder_level": 60,
        }

    def test_lootpolicy_vendors_unworn_green_and_twilight_robe_but_protects_upgrades_and_blues(
        self,
    ):
        classes = frozenset({1, 5, 8, 11})
        robe = self._policy_row(
            501, TWILIGHT_ROBE, "Twilight Cultist Robe", bonding=0, sell_price=2581
        )
        boe = self._policy_row(
            502,
            GRINNING_AXE,
            "Grinning Axe",
            item_class=2,
            subclass=1,
            inventory_type=17,
            sell_price=28460,
        )
        blue = self._policy_row(503, RARE_SWORD, "Rare Blade", quality=3, item_class=2)
        fire = self._policy_row(504, FIRE_RES_CLOAK, "Fire Cloak", fire_res=10)
        quest = self._policy_row(505, QUEST_SWORD, "Quest Gear", quest_needed=True)

        judge = bf.is_uncommon_surplus_gear_row

        # Unworn Twilight Cultist Robe and unworn green BoE -> VENDOR, NOT guild deposit.
        for row in (robe, boe):
            verdict = lootpolicy.decide(
                row,
                classes,
                upgrade=lambda _r: (),
                enchanters=lambda: {"Ench": 21},
                surplus_green_gear=judge,
            )
            self.assertEqual(verdict.route, lootpolicy.VENDOR, row["name"])
            self.assertTrue(lootpolicy.allowed(verdict, "sell"))
            self.assertFalse(lootpolicy.allowed(verdict, lootpolicy.GUILD_DEPOSIT))

        # Low green a guild enchanter CAN break down goes to DISENCHANT first.
        low_green = self._policy_row(
            506, 90010, "Low Green Bracers", sell_price=500, item_class=4, subclass=1
        )
        low_green["disenchant_skill"] = 1
        de = lootpolicy.decide(
            low_green,
            classes,
            upgrade=lambda _r: (),
            auction_value=lambda _r: 2000,
            enchanters=lambda: {"Ench": 21},
            surplus_green_gear=judge,
        )
        self.assertEqual(de.route, lootpolicy.DISENCHANT)
        self.assertIn("Ench disenchants it", de.why)

        # Green BoE that upgrades a guildmate -> UPGRADE (never vendored).
        upg = lootpolicy.decide(
            boe,
            classes,
            upgrade=lambda _r: ("Bram",),
            enchanters=lambda: {"Ench": 21},
            surplus_green_gear=judge,
        )
        self.assertEqual(upg.route, lootpolicy.UPGRADE)

        # Green BoE upgrading only an out-of-reach member -> BANK_OR_AUCTION.
        far = lootpolicy.decide(
            boe,
            classes,
            upgrade=lambda _r: ("OtherGuild",),
            reach=lambda _n: (),
            enchanters=lambda: {"Ench": 21},
            surplus_green_gear=judge,
        )
        self.assertEqual(far.route, lootpolicy.BANK_OR_AUCTION)

        # Blue BoE and green fire-res piece stay shelved; quest item stays HOLD.
        v_blue = lootpolicy.decide(
            blue, classes, upgrade=lambda _r: (), surplus_green_gear=judge
        )
        self.assertEqual(v_blue.route, lootpolicy.BANK_OR_AUCTION)
        v_fire = lootpolicy.decide(
            fire, classes, upgrade=lambda _r: (), surplus_green_gear=judge
        )
        self.assertEqual(v_fire.route, lootpolicy.BANK_OR_AUCTION)
        v_quest = lootpolicy.decide(
            quest, classes, upgrade=lambda _r: (), surplus_green_gear=judge
        )
        self.assertEqual(v_quest.route, lootpolicy.HOLD)

    def test_carried_twilight_robe_goes_to_vendor_not_guild_bank_tab_1(self):
        """Deposit-side proof: a member carrying Twilight Cultist Robe with 3
        free slots and an open guild bank tab 1 routes it to SELL_VENDOR and
        emits zero guild-bank deposit moves, while blue gear and fire-res gear
        still deposit to tabs 1 and 2."""
        classes = frozenset({1, 5, 8, 11})
        rows_by_guid = {
            601: self._policy_row(
                601, TWILIGHT_ROBE, "Twilight Cultist Robe", bonding=0, sell_price=2581
            ),
            602: self._policy_row(
                602,
                RARE_SWORD,
                "Rare Blade",
                quality=3,
                item_class=2,
                subclass=7,
                inventory_type=13,
                sell_price=15000,
            ),
            603: self._policy_row(
                603,
                FIRE_RES_CLOAK,
                "Fire Cloak",
                quality=2,
                item_class=4,
                subclass=1,
                inventory_type=16,
                sell_price=5000,
                fire_res=10,
            ),
        }

        def policy_judge(row, _holder):
            return lootpolicy.decide(
                row,
                classes,
                upgrade=lambda _r: (),
                enchanters=lambda: {"Ench": 21},
                surplus_green_gear=bf.is_uncommon_surplus_gear_row,
            )

        def loot_route(holder, guid):
            return policy_judge(rows_by_guid[int(guid)], holder).route

        # Member with exactly 3 free bag slots (6 slots, 3 items carried) plus
        # a level-54 caster sibling in the family (within UPGRADE_WINDOW of
        # level 60) and open guild bank tabs 1 and 2.
        drak = itemplan.Member("Drak", "Fam", 60, itemplan.DRUID, (), 6, 28)
        sib = itemplan.Member("Mira", "Fam", 54, itemplan.MAGE, (), 20, 28)
        stacks = [
            itemplan.Stack(
                holder="Drak",
                loc=itemplan.BACKPACK,
                entry=TWILIGHT_ROBE,
                name="Twilight Cultist Robe",
                item_class=itemplan.C_ARMOR,
                subclass=1,
                quality=2,
                count=1,
                sell=2581,
                bind=itemplan.BIND_NONE,
                req_level=60,
                item_level=60,
                index=0,
                guid=601,
                fire_res=0,
                soulbound=False,
                quest_needed=False,
            ),
            itemplan.Stack(
                holder="Drak",
                loc=itemplan.BACKPACK,
                entry=RARE_SWORD,
                name="Rare Blade",
                item_class=itemplan.C_WEAPON,
                subclass=7,
                quality=3,
                count=1,
                sell=15000,
                bind=itemplan.BIND_EQUIP,
                req_level=60,
                item_level=63,
                index=1,
                guid=602,
                fire_res=0,
                soulbound=False,
                quest_needed=False,
            ),
            itemplan.Stack(
                holder="Drak",
                loc=itemplan.BACKPACK,
                entry=FIRE_RES_CLOAK,
                name="Fire Cloak",
                item_class=itemplan.C_ARMOR,
                subclass=1,
                quality=2,
                count=1,
                sell=5000,
                bind=itemplan.BIND_EQUIP,
                req_level=58,
                item_level=60,
                index=2,
                guid=603,
                fire_res=10,
                soulbound=False,
                quest_needed=False,
            ),
        ]
        # Fill 7 of Drak's 10 bag slots so Drak has 3 free slots.
        ctx = itemplan.Context(
            guild_free={("Fam", 0): 10, ("Fam", 1): 40, ("Fam", 2): 50},
            fire_gear=frozenset(),
            loot_route=loot_route,
        )
        plan_ = itemplan.plan(stacks, [drak, sib], ctx)
        by_entry = {d.entry: d for d in plan_.decisions}

        # Twilight Cultist Robe -> SELL_VENDOR, never GUILD_BANK tab 1.
        self.assertEqual(by_entry[TWILIGHT_ROBE].route, itemplan.SELL_VENDOR)
        self.assertNotIn(itemplan.GUILD_BANK, by_entry[TWILIGHT_ROBE].options)
        # Rare Blade -> GUILD_BANK tab 1 (Gear for Later).
        self.assertEqual(
            (by_entry[RARE_SWORD].route, by_entry[RARE_SWORD].tab),
            (itemplan.GUILD_BANK, itemplan.GUILD_TAB_GEAR),
        )
        # Green Fire Cloak -> GUILD_BANK tab 2 (Raid Supplies).
        self.assertEqual(
            (by_entry[FIRE_RES_CLOAK].route, by_entry[FIRE_RES_CLOAK].tab),
            (itemplan.GUILD_BANK, itemplan.GUILD_TAB_RAID),
        )

        pairs = [(s, rows_by_guid[s.guid]) for s in stacks]
        routed = itemplan_route.routes_for(plan_, pairs, policy_judge)
        guild_guids = {m.guid for m in routed.moves if m.to == bank.GUILD}
        self.assertNotIn(601, guild_guids)
        self.assertIn(602, guild_guids)
        self.assertIn(603, guild_guids)

        # Even with ample free bag slots (20 free), Twilight Cultist Robe still
        # never deposits into guild bank tab 1.
        drak_open = itemplan.Member("Drak", "Fam", 60, itemplan.DRUID, (), 23, 28)
        plan_open = itemplan.plan(stacks, [drak_open, sib], ctx)
        by_entry_open = {d.entry: d for d in plan_open.decisions}
        self.assertNotIn(itemplan.GUILD_BANK, by_entry_open[TWILIGHT_ROBE].options)
        routed_open = itemplan_route.routes_for(plan_open, pairs, policy_judge)
        self.assertNotIn(601, {m.guid for m in routed_open.moves if m.to == bank.GUILD})

        # Even if guild_later (e.g. from _GUILD_BANK_KEEPS) named guid 601,
        # storage.plan_leaves blocks bank.plan from depositing it into tab 1.
        robe_item = disposition.Item(
            name="Twilight Cultist Robe",
            quality=2,
            item_class=4,
            required_level=60,
            sell_price=2581,
            binding=disposition.BIND_NONE,
        )
        holding = bank.Holding(
            holder="Drak",
            guid=601,
            place=bank.BAGS,
            count=1,
            item=robe_item,
            container_slots=0,
            bound=False,
            template_id=TWILIGHT_ROBE,
        )
        storage = bank.Storage(
            guild_depositors=frozenset({"Drak"}),
            guild_tab_free={0: 10, 1: 40},
            guild_later={601: "lower-level guildmate"},
            plan_leaves={601: "itemplan sells to vendor"},
        )
        self.assertEqual(bank.storage_reason(holding, storage), "")


class PostWithdrawalAndBridgeWiring(unittest.TestCase):
    def test_withdrawn_green_gear_clears_to_vendor_when_house_closed(self):
        rows = [
            {
                "holder": "Bram",
                "item_guid": 701,
                "entry": GRINNING_AXE,
                "name": "Grinning Axe",
                "item_class": 2,
                "subclass": 1,
                "count": 1,
                "quality": 2,
                "sell_price": 28460,
                "bonding": 2,
                "instance_flags": 0,
                "material_surplus": True,
            },
            {
                "holder": "Bram",
                "item_guid": 702,
                "entry": TWILIGHT_ROBE,
                "name": "Twilight Cultist Robe",
                "item_class": 4,
                "subclass": 1,
                "count": 1,
                "quality": 2,
                "sell_price": 2581,
                "bonding": 0,
                "instance_flags": 0,
                "material_surplus": True,
            },
        ]
        stacks = clearance.stacks_from_rows(rows)
        self.assertEqual([s.guid for s in stacks], [701, 702])
        routes = clearance.plan(
            stacks,
            [clearance.Person("Bram", {}, family=True, online=True)],
            auction_open=False,
            over_target={
                GRINNING_AXE: "past target",
                TWILIGHT_ROBE: "past target",
            },
        )
        self.assertEqual(
            [r.route for r in routes], [clearance.VENDOR, clearance.VENDOR]
        )

    def test_bridge_wires_green_gear_upgrade_cache_and_policy_judge(self):
        src = (HERE / "bridge.py").read_text(encoding="utf-8")
        self.assertIn("_is_surplus_green_gear", src)
        self.assertIn("surplus_green_gear=", src)
        self.assertIn("_gear_bank_upgrade_guids", src)
        self.assertIn("gear_upgrades=", src)
        self.assertIn("it.startquest AS start_quest", src)
        self.assertIn("it.RequiredReputationFaction AS required_reputation", src)
        self.assertIn("ii.randomPropertyId AS random_property_id", src)
        self.assertIn("ii.randomPropertyId AS random_property_id", bf.VAULT_SQL)

        tree = ast.parse(src)
        funcs = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name in ("_record_gear_bank_upgrades", "_gear_bank_upgrade_guids")
        ]
        clock = [100.0]
        ns = {
            "_GEAR_BANK_UPGRADES": {},
            "GEAR_BANK_ROUTES_SECONDS": 600.0,
            "time": types.SimpleNamespace(monotonic=lambda: clock[0]),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=funcs, type_ignores=[]), "bridge.py", "exec"), ns
        )
        # Unread guild fails closed (None).
        self.assertIsNone(ns["_gear_bank_upgrade_guids"]("GuildA"))

        # Fresh record includes both routed upgrades and room-barred guids.
        routes = ((types.SimpleNamespace(guid=901), 1, "GuildA"),)
        ns["_record_gear_bank_upgrades"](
            routes, {"Bram": "GuildA", "Tala": "GuildB"}, barred={("Bram", 902)}
        )
        self.assertEqual(
            ns["_gear_bank_upgrade_guids"]("GuildA"), frozenset({901, 902})
        )
        self.assertEqual(ns["_gear_bank_upgrade_guids"]("GuildB"), frozenset())

        # Stale cache fails closed (None).
        clock[0] = 800.0
        self.assertIsNone(ns["_gear_bank_upgrade_guids"]("GuildA"))


class FireResistanceRandomPropertyKept(unittest.TestCase):
    """Uncommon greens with a random ending 'of Fire Resistance' (or an ending
    that cannot be named) stay KEEP in both the vault and bags (#2261)."""

    def _fake_book(self):
        return types.SimpleNamespace(
            properties={
                1399: ("of Fire Resistance", (2001,)),
                1179: ("of the Bear", (2002,)),
            },
            suffixes={
                32: ("of Fire Protection", ((2003, 10000),)),
            },
        )

    def test_vault_keeps_fire_resistance_and_unreadable_suffix_but_vendors_bear(self):
        items = {
            WARBRINGER_GAUNTLETS: _gear_item(
                WARBRINGER_GAUNTLETS,
                "Warbringer's Gauntlets",
                sell_price=4120,
                inventory_type=10,
            ),
        }
        # Same entry in vault: one 'of Fire Resistance', one 'of Fire Protection',
        # one unknown id (cannot be named), one unread None, and one 'of the Bear'.
        stacks = (
            bf.Stack(801, WARBRINGER_GAUNTLETS, 1, 1, random_property_id=1399),
            bf.Stack(802, WARBRINGER_GAUNTLETS, 1, 1, random_property_id=-32),
            bf.Stack(803, WARBRINGER_GAUNTLETS, 1, 1, random_property_id=999999),
            bf.Stack(804, WARBRINGER_GAUNTLETS, 1, 1, random_property_id=None),
            bf.Stack(805, WARBRINGER_GAUNTLETS, 1, 1, random_property_id=1179),
        )
        fc = bf.plan(
            stacks,
            items,
            members=(),
            held={},
            gear_upgrades=frozenset(),
            book=self._fake_book(),
        )
        by_guid = {d.stack.guid: d for line in fc.lines for d in line.decisions}
        self.assertEqual(by_guid[801].action, bf.KEEP)
        self.assertEqual(by_guid[802].action, bf.KEEP)
        self.assertEqual(by_guid[803].action, bf.KEEP)
        self.assertEqual(by_guid[804].action, bf.KEEP)
        self.assertEqual(by_guid[805].action, bf.VENDOR)

        # If the item book itself failed to load (book=None), any non-zero
        # random property cannot be named and stays KEEP.
        fc_no_book = bf.plan(
            (bf.Stack(805, WARBRINGER_GAUNTLETS, 1, 1, random_property_id=1179),),
            items,
            members=(),
            held={},
            gear_upgrades=frozenset(),
            book=None,
        )
        no_book_by_guid = {
            d.stack.guid: d for line in fc_no_book.lines for d in line.decisions
        }
        self.assertEqual(no_book_by_guid[805].action, bf.KEEP)

    def test_bags_keep_fire_resistance_and_unreadable_suffix_but_vendor_bear(self):
        book = self._fake_book()
        classes = frozenset({1, 5, 8, 11})

        def judge(r):
            return bf.is_uncommon_surplus_gear_row(r, book=book)

        def row(guid, rpid):
            return {
                "holder": "Drak",
                "item_guid": guid,
                "entry": WARBRINGER_GAUNTLETS,
                "name": "Warbringer's Gauntlets",
                "quality": 2,
                "item_class": 4,
                "subclass": 4,
                "inventory_type": 10,
                "required_level": 56,
                "item_level": 60,
                "allowable_class": -1,
                "bonding": 2,
                "instance_flags": 0,
                "sell_price": 4120,
                "fire_res": 0,
                "start_quest": 0,
                "required_reputation": 0,
                "quest_needed": False,
                "random_property_id": rpid,
                "disenchant_id": 1,
                "disenchant_skill": 225,
                "holder_class": 1,
                "holder_level": 60,
            }

        # Fire Resistance (1399), Fire Protection (-32), unknown id (999999),
        # unread None, or missing key -> KEEP (never VENDOR / DISENCHANT).
        for guid, rpid in ((901, 1399), (902, -32), (903, 999999), (904, None)):
            verdict = lootpolicy.decide(
                row(guid, rpid),
                classes,
                upgrade=lambda _r: (),
                enchanters=lambda: {"Ench": 21},
                surplus_green_gear=judge,
            )
            self.assertEqual(verdict.route, lootpolicy.BANK_OR_AUCTION, (guid, rpid))

        missing = row(905, 0)
        del missing["random_property_id"]
        self.assertFalse(bf.is_uncommon_surplus_gear_row(missing, book=book))

        # Book unavailable (book=None) -> non-zero randomPropertyId stays KEEP.
        self.assertFalse(bf.is_uncommon_surplus_gear_row(row(906, 1179), book=None))

        # Named non-fire suffix ('of the Bear', 1179) -> still VENDOR.
        bear = lootpolicy.decide(
            row(907, 1179),
            classes,
            upgrade=lambda _r: (),
            enchanters=lambda: {"Ench": 21},
            surplus_green_gear=judge,
        )
        self.assertEqual(bear.route, lootpolicy.VENDOR)


if __name__ == "__main__":
    unittest.main()
