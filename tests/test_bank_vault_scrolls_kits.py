"""Vault scrolls and crafted skill-up armor kits clear to the vendor (#2261).

Common scrolls (class 0, subclass 4) and the crafted Leatherworking leveling
armor kits (class 0, subclass 6, entries 2304, 4265, 8173) sit unjudged in
guild bank tabs even though bots do not cast scrolls and nothing uses low-level
skill-up kits. Meanwhile raid consumables (potions, elixirs, flasks, food) and
non-kit item enhancements (sharpening stones, weapon oils) must stay untouched.

After withdrawal, a closed auction house must also clear `auction_open` in
`bridge._clearance_plan` so `clearance._past_target_route` routes withdrawn
over-target stacks to the vendor instead of stalling behind a closed house.
"""

import ast
import asyncio
import pathlib
import types
import unittest

import bank
import bankforecast as bf
import clearance
import lootpolicy

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = HERE / "bridge.py"

SCROLL_AGI = 10309
SCROLL_INT = 10308
SCROLL_STR = 4426
LIGHT_ARMOR_KIT = 2304
HEAVY_ARMOR_KIT = 4265
THICK_ARMOR_KIT = 8173
DENSE_SHARPENING_STONE = 12404
BRILLIANT_WIZARD_OIL = 20749
MAJOR_HEALING_POTION = 13446
ELIXIR_OF_MONGOOSE = 13452
HEAVY_RUNECLOTH_BANDAGE = 14530
ROASTED_QUAIL = 8952


def _item(
    entry,
    name,
    *,
    subclass,
    quality=1,
    sell_price=125,
    max_stack=20,
    start_quest=0,
    bonding=0,
    required_reputation=0,
):
    return bf.Item(
        entry=entry,
        name=name,
        item_class=bf.ITEM_CLASS_CONSUMABLE,
        subclass=subclass,
        quality=quality,
        max_stack=max_stack,
        sell_price=sell_price,
        start_quest=start_quest,
        bonding=bonding,
        required_reputation=required_reputation,
    )


def _takers():
    return (
        bf.Withdrawer("Bram", rank=0, free_slots=20, allowance={0: 20, 1: 20}),
        bf.Withdrawer("Tala", rank=1, free_slots=16, allowance={0: 10, 1: 10}),
    )


class VaultScrollsAndArmorKitsForecast(unittest.TestCase):
    def test_common_scrolls_and_crafted_armor_kits_judge_surplus_and_vendor(self):
        items = {
            SCROLL_AGI: _item(SCROLL_AGI, "Scroll of Agility IV", subclass=4),
            SCROLL_INT: _item(
                SCROLL_INT, "Scroll of Intellect IV", subclass=4, sell_price=112
            ),
            LIGHT_ARMOR_KIT: _item(
                LIGHT_ARMOR_KIT,
                "Light Armor Kit",
                subclass=6,
                sell_price=15,
                max_stack=10,
            ),
            HEAVY_ARMOR_KIT: _item(
                HEAVY_ARMOR_KIT,
                "Heavy Armor Kit",
                subclass=6,
                sell_price=75,
                max_stack=10,
            ),
            THICK_ARMOR_KIT: _item(
                THICK_ARMOR_KIT,
                "Thick Armor Kit",
                subclass=6,
                sell_price=150,
                max_stack=10,
            ),
        }
        stacks = [
            bf.Stack(guid=101, entry=SCROLL_AGI, count=7, tab=0),
            bf.Stack(guid=102, entry=SCROLL_INT, count=6, tab=0),
            bf.Stack(guid=103, entry=LIGHT_ARMOR_KIT, count=10, tab=1),
            bf.Stack(guid=104, entry=HEAVY_ARMOR_KIT, count=5, tab=1),
            bf.Stack(guid=105, entry=THICK_ARMOR_KIT, count=4, tab=1),
        ]
        # Stale expired asks in auction history must not divert scrolls or kits
        # back to SELL; they are vendor goods.
        expired_history = [
            {
                "house": 2,
                "item_entry": SCROLL_AGI,
                "item_count": 1,
                "bid": 5000,
                "buyout": 5000,
                "price_paid": 0,
                "outcome": "expired",
            },
            {
                "house": 2,
                "item_entry": LIGHT_ARMOR_KIT,
                "item_count": 1,
                "bid": 2000,
                "buyout": 2000,
                "price_paid": 0,
                "outcome": "expired",
            },
        ]
        members = [bf.Member("Bram", level=60, family=True)]
        fc = bf.plan(stacks, items, members, {}, history=expired_history, house=2)

        by_guid = {d.stack.guid: d for d in fc.decisions()}
        for guid in (101, 102, 103, 104, 105):
            dec = by_guid[guid]
            self.assertEqual(dec.kind, bf.SURPLUS)
            self.assertEqual(dec.action, bf.VENDOR)
            self.assertIn(dec.stack.entry, fc.over_target)

        taken = bf.plan_surplus_withdrawals(fc, _takers(), visit=10)
        self.assertEqual({w.stack.guid for w in taken}, {101, 102, 103, 104, 105})
        self.assertTrue(all(w.source == bf.WITHDRAW_SOURCE for w in taken))

    def test_raid_consumables_enhancements_and_other_consumables_stay_kept(self):
        items = {
            MAJOR_HEALING_POTION: _item(
                MAJOR_HEALING_POTION,
                "Major Healing Potion",
                subclass=1,
                sell_price=1000,
            ),
            ELIXIR_OF_MONGOOSE: _item(
                ELIXIR_OF_MONGOOSE,
                "Elixir of the Mongoose",
                subclass=2,
                sell_price=1250,
            ),
            DENSE_SHARPENING_STONE: _item(
                DENSE_SHARPENING_STONE,
                "Dense Sharpening Stone",
                subclass=6,
                sell_price=250,
            ),
            BRILLIANT_WIZARD_OIL: _item(
                BRILLIANT_WIZARD_OIL,
                "Brilliant Wizard Oil",
                subclass=6,
                sell_price=500,
            ),
            HEAVY_RUNECLOTH_BANDAGE: _item(
                HEAVY_RUNECLOTH_BANDAGE,
                "Heavy Runecloth Bandage",
                subclass=7,
                sell_price=200,
            ),
            ROASTED_QUAIL: _item(
                ROASTED_QUAIL, "Roasted Quail", subclass=5, sell_price=50
            ),
            99001: _item(
                99001, "Quest Scroll", subclass=4, sell_price=50, start_quest=42
            ),
            99002: _item(
                99002,
                "Bound Scroll",
                subclass=4,
                sell_price=50,
                bonding=bf.QUEST_BONDING,
            ),
            99003: _item(99003, "Priceless Scroll", subclass=4, sell_price=0),
            99004: _item(
                99004, "Uncommon Scroll", subclass=4, quality=2, sell_price=100
            ),
            99005: _item(
                99005,
                "Reputation Scroll",
                subclass=4,
                sell_price=100,
                required_reputation=529,
            ),
        }
        stacks = [
            bf.Stack(guid=200 + i, entry=entry, count=2, tab=2)
            for i, entry in enumerate(items)
        ]
        fc = bf.plan(stacks, items, [bf.Member("Bram", level=60, family=True)], {})

        for dec in fc.decisions():
            self.assertEqual(dec.action, bf.KEEP, dec.item)
            self.assertNotIn(dec.stack.entry, fc.over_target, dec.item)
        self.assertEqual(bf.plan_surplus_withdrawals(fc, _takers(), visit=20), ())


class WithdrawnScrollsAndKitsClearToVendor(unittest.TestCase):
    def test_clearance_and_lootpolicy_vendor_withdrawn_scroll_and_armor_kit(self):
        rows = [
            {
                "holder": "Bram",
                "item_guid": 301,
                "entry": SCROLL_STR,
                "name": "Scroll of Strength III",
                "item_class": bf.ITEM_CLASS_CONSUMABLE,
                "subclass": 4,
                "count": 7,
                "quality": 1,
                "sell_price": 125,
                "bonding": 0,
                "instance_flags": 0,
                "material_surplus": True,
            },
            {
                "holder": "Bram",
                "item_guid": 302,
                "entry": LIGHT_ARMOR_KIT,
                "name": "Light Armor Kit",
                "item_class": bf.ITEM_CLASS_CONSUMABLE,
                "subclass": 6,
                "count": 10,
                "quality": 1,
                "sell_price": 15,
                "bonding": 0,
                "instance_flags": 0,
                "material_surplus": True,
            },
        ]
        stacks = clearance.stacks_from_rows(rows)
        self.assertEqual([s.guid for s in stacks], [301, 302])

        over = {
            SCROLL_STR: "the guild holds 7 Scroll of Strength III against a target of 0",
            LIGHT_ARMOR_KIT: "the guild holds 10 Light Armor Kit against a target of 0",
        }
        routes = clearance.plan(
            stacks,
            [clearance.Person("Bram", {}, family=True, online=True)],
            auction_open=False,
            over_target=over,
        )
        self.assertEqual(
            [r.route for r in routes], [clearance.VENDOR, clearance.VENDOR]
        )

        for row in rows:
            verdict = lootpolicy.decide(row, frozenset({1, 5, 8}))
            self.assertEqual(verdict.route, lootpolicy.VENDOR, row["name"])

        self.assertIn(bank.ITEM_CLASS_CONSUMABLE, bank._NEVER_STORED)

    def test_closed_auction_house_clears_auction_open_for_over_target_clearance(self):
        """A closed house must pass auction_open=False to clearance.plan so
        withdrawn over-target stacks route to VENDOR instead of AUCTION (#2261)."""
        tree = ast.parse(BRIDGE.read_text(encoding="utf-8"))
        func = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_clearance_plan"
        )
        captured = {}

        def _fake_plan(stacks, people, **kw):
            captured["auction_open"] = kw.get("auction_open")
            return clearance.plan(stacks, people, **kw)

        async def _to_thread(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        kit_row = {
            "holder": "Bram",
            "item_guid": 401,
            "entry": LIGHT_ARMOR_KIT,
            "name": "Light Armor Kit",
            "item_class": bf.ITEM_CLASS_CONSUMABLE,
            "subclass": 6,
            "count": 10,
            "quality": 1,
            "sell_price": 15,
            "bonding": 0,
            "instance_flags": 0,
            "required_skill": 0,
            "required_rank": 0,
            "material_surplus": True,
        }
        ns = {
            "asyncio": types.SimpleNamespace(to_thread=_to_thread),
            "clearance": types.SimpleNamespace(
                stacks_from_rows=clearance.stacks_from_rows,
                material_surplus=lambda *a, **k: frozenset(),
                plan=_fake_plan,
                counts=clearance.counts,
            ),
            "materials": types.SimpleNamespace(REAGENTS=frozenset()),
            "auction": types.SimpleNamespace(TEAM_HOUSE={"Horde": 2}),
            "bank": types.SimpleNamespace(guild_room=lambda _s: (frozenset(), 0)),
            "log": types.SimpleNamespace(info=lambda *a, **k: None),
            "_fetch_clearance_items": lambda names: [],
            "_fetch_clearance_materials": lambda names: [],
            "_fetch_banked_materials": lambda names: [],
            "_bank_forecast": lambda names: types.SimpleNamespace(
                over_target={LIGHT_ARMOR_KIT: "past target"},
                release={},
                fair={},
                short={},
            ),
            "_fetch_withdrawn_for_sale": lambda names: [kit_row],
            "_crafter_plan": lambda names: types.SimpleNamespace(
                routed=(), picks={}, register=()
            ),
            "_fetch_recipe_skills": lambda names: {},
            "_fetch_guild_roster": lambda names: [],
            "_clearance_people": lambda names, skills, roster: [
                clearance.Person("Bram", {}, family=True, online=True)
            ],
            "_clearance_kept": lambda rows, names, skills: frozenset(),
            "_fetch_teams": lambda names: {"Bram": "Horde"},
            "_fetch_auction_listings": lambda entries, house: (_ for _ in ()).throw(
                AssertionError("closed house must not fetch listings")
            ),
            "_fetch_guild_bank_setup": lambda names: {},
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[func], type_ignores=[]), "bridge.py", "exec"), ns
        )

        class _FakeSelf:
            def __init__(self):
                self._crafter_routed = {}

            def _say_crafter_plan(self, names, crafting):
                pass

            async def _house_is_closed(self, house):
                return True

        routes = asyncio.run(
            ns["_clearance_plan"](_FakeSelf(), ["Bram"], "Bram", auction_open=True)
        )
        self.assertFalse(captured["auction_open"])
        self.assertEqual([r.route for r in routes], [clearance.VENDOR])


if __name__ == "__main__":
    unittest.main()
