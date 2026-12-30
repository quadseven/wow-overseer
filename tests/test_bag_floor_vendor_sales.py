"""Bag-floor vendor relief: sell declined gear and useless recipes (#3731).

Proves the first two acceptance criteria of quadseven/wow-overseer#3731:
  1. From a measured full bag (Trog: 81 armor + 1 weapon + 7 recipes + 7 quest
     items at 0 free slots; plus Tahomi's foodless/drinkless full bag), the
     bag-room pass sells enough items to reach the town-run floor while keeping
     equipped gear, real upgrades for the holder itself, and quest items an
     open quest needs. Zero free slots alone does not open a guildmate upgrade.
  2. A recipe the member already knows, or that no family member's profession
     can learn, is sold rather than kept at the floor, while a learnable
     unknown family recipe is kept.
"""

from __future__ import annotations

import ast
import pathlib
import sys
import threading
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402
import disposition  # noqa: E402
import lootpolicy  # noqa: E402

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
EVERY_CLASS = frozenset(range(1, 12))
# `_bag_floor_relief_sales` and the pieces of it that read no database.
RELIEF = (
    "_drop_floor_relief",
    "_floor_relief_common_gear",
    "_floor_waited",
    "_carried_floor_sales",
    "_grant_floor_relief",
    "_sale_guid",
    "_count_sales",
    "_accepted_floor_sales",
    "_bag_floor_relief_sales",
)


def _gear(guid, holder="Trog", **extra):
    row = {
        "holder": holder,
        "item_guid": guid,
        "entry": 10000 + guid,
        "name": "Carried Mail #%d" % guid,
        "item_class": 4,
        "subclass": 3,
        "inventory_type": 5,
        "quality": 2,
        "item_level": 40,
        "required_level": 35,
        "sell_price": 2500 + guid,
        "count": 1,
        "bonding": 2,
        "instance_flags": 0,
        "allowable_class": -1,
        "holder_class": 1,
        "disenchant_id": 60,
        "quest_needed": False,
        "bag_family": 0,
    }
    row.update(extra)
    return row


def _recipe(guid, holder="Trog", **extra):
    row = {
        "holder": holder,
        "item_guid": guid,
        "entry": 20000 + guid,
        "name": "Pattern: Test #%d" % guid,
        "item_class": bag_pressure.RECIPE_CLASS,
        "subclass": 2,
        "inventory_type": 0,
        "quality": 2,
        "sell_price": 500 + guid,
        "count": 1,
        "bonding": 0,
        "instance_flags": 0,
        "required_skill": 197,  # Tailoring
        "required_rank": 150,
        "taught_spell": 30000 + guid,
        "quest_needed": False,
        "bag_family": 0,
    }
    row.update(extra)
    return row


def _quest_item(guid, holder="Trog", **extra):
    row = {
        "holder": holder,
        "item_guid": guid,
        "entry": 30000 + guid,
        "name": "Open Quest Token #%d" % guid,
        "item_class": 12,
        "subclass": 0,
        "inventory_type": 0,
        "quality": 1,
        "sell_price": 100,
        "count": 1,
        "bonding": 4,
        "instance_flags": 1,
        "quest_needed": True,
        "bag_family": 0,
    }
    row.update(extra)
    return row


class MeasuredFullBagBoxOne(unittest.TestCase):
    """Acceptance box 1: Trog's measured full bag reaches the town-run floor."""

    def test_trog_measured_full_bag_sells_to_floor_and_keeps_protected_items(self):
        # Measured Trog composition: 81 armor + 1 weapon + 7 recipes + 7 quest
        # items, plus 1 equipped chest and 1 real upgrade for Trog itself.
        equipped = _gear(1, name="Trog's Worn Plate", equipment_slot=4, sell_price=500)
        holder_upgrade = _gear(
            2, name="Trog's Real Upgrade", quality=3, item_level=50, sell_price=100
        )
        carried_armor = [
            _gear(
                100 + i,
                quality=2 if i < 60 else 3,
                item_level=35 + (i % 10),
                sell_price=1000 + i * 10,
            )
            for i in range(81)
        ]
        carried_weapon = _gear(
            200,
            name="Carried Sword",
            item_class=2,
            subclass=7,
            inventory_type=13,
            quality=2,
            sell_price=1500,
        )
        recipes = [_recipe(300 + i, required_skill=202) for i in range(7)]
        quest_items = [_quest_item(400 + i) for i in range(7)]

        all_gear = [equipped, holder_upgrade, *carried_armor, carried_weapon]
        fits = {r["item_guid"]: disposition.FIT_SIBLING for r in carried_armor}
        # First two carried armor pieces were explicitly declined by gear drive.
        fits[100] = disposition.FIT_NOBODY
        fits[101] = disposition.FIT_NOBODY
        fits[200] = disposition.FIT_SIBLING
        fits[2] = disposition.FIT_HOLDER

        sales = bag_pressure.bag_floor_sales(
            {"Trog": 0},
            all_gear + quest_items,
            recipes,
            fits=fits,
            holder_upgrades={2},
            declined_guids={100, 101},
            family_skills={"Trog": {164: 200}, "Tug": {165: 200}},
        )

        sold_guids = {c.item_guid for c in sales}
        # Enough sold to clear TOWN_RUN_FREE_SLOTS (0 + 4 = 4 > 3).
        self.assertGreaterEqual(len(sales), bag_pressure.TOWN_RUN_FREE_SLOTS)
        self.assertEqual(len(sales), bag_pressure.TOWN_RUN_FREE_SLOTS + 1)
        # Declined carried gear goes first, then 0-slot guildmate-upgrade gear.
        self.assertIn(100, sold_guids)
        self.assertIn(101, sold_guids)
        # Never sells equipped gear, real holder upgrade, or open quest items.
        self.assertNotIn(1, sold_guids)
        self.assertNotIn(2, sold_guids)
        for q in quest_items:
            self.assertNotIn(q["item_guid"], sold_guids)

    def test_tahomi_foodless_full_bag_frees_slots_for_restock(self):
        # Second measured shape: full, foodless, drinkless member at 0 free
        # slots holding guildmate-kept gear and useless recipes.
        gear_rows = [
            _gear(501, holder="Tahomi", quality=2, sell_price=800),
            _gear(502, holder="Tahomi", quality=3, sell_price=1200),
        ]
        recipe_rows = [
            _recipe(601, holder="Tahomi", required_skill=202, taught_spell=9901),
            _recipe(602, holder="Tahomi", required_skill=202, taught_spell=9902),
        ]
        fits = {501: disposition.FIT_SIBLING, 502: disposition.FIT_SIBLING}
        sales = bag_pressure.bag_floor_sales(
            {"Tahomi": 0},
            gear_rows,
            recipe_rows,
            fits=fits,
            family_skills={"Tahomi": {171: 225}},
        )
        self.assertEqual({c.item_guid for c in sales}, {501, 502, 601, 602})

    def test_guildmate_upgrade_respects_wait_bound_above_zero_slots(self):
        piece_fresh = _gear(701, sell_price=500)
        piece_waited = _gear(702, sell_price=600)
        fits = {701: disposition.FIT_SIBLING, 702: disposition.FIT_SIBLING}
        sales = bag_pressure.bag_floor_sales(
            {"Trog": 2},
            [piece_fresh, piece_waited],
            (),
            fits=fits,
            waited_seconds={
                701: 60.0,
                702: bag_pressure.GUILDMATE_UPGRADE_WAIT_SECONDS,
            },
        )
        self.assertEqual([c.item_guid for c in sales], [702])


class UselessRecipesBoxTwo(unittest.TestCase):
    """Acceptance box 2: known or unlearnable recipes sell rather than stay."""

    def test_recipe_member_already_knows_is_sold_at_floor(self):
        known = _recipe(801, required_skill=197, taught_spell=44001)
        unknown_learnable = _recipe(802, required_skill=197, taught_spell=44002)
        sales = bag_pressure.bag_floor_sales(
            {"Trog": 0},
            (),
            [known, unknown_learnable],
            known_spells={"Trog": {44001}},
            family_skills={"Trog": {197: 200}},
        )
        self.assertEqual([c.item_guid for c in sales], [801])

    def test_recipe_no_family_member_can_learn_is_sold_at_floor(self):
        unlearnable = _recipe(803, required_skill=202, taught_spell=44003)
        learnable_by_sibling = _recipe(804, required_skill=164, taught_spell=44004)
        sales = bag_pressure.bag_floor_sales(
            {"Trog": 0},
            (),
            [unlearnable, learnable_by_sibling],
            family_skills={"Trog": {165: 200}, "Tug": {164: 225}},
        )
        self.assertEqual([c.item_guid for c in sales], [803])

    def test_empty_family_skills_read_keeps_unknown_recipe(self):
        unknown = _recipe(805, required_skill=197, taught_spell=44005)
        self.assertFalse(
            bag_pressure.recipe_useless_for_family(unknown, family_skills={})
        )
        self.assertEqual(
            bag_pressure.bag_floor_sales({"Trog": 0}, (), [unknown], family_skills={}),
            (),
        )

    def test_empty_member_skill_maps_keep_unknown_recipe(self):
        # A missing skills table or column leaves the reader's member keys
        # intact, but gives each member an empty skill map.
        unknown = _recipe(806, required_skill=197, taught_spell=44006)
        family_skills = {"Trog": {}, "Tug": {}}
        self.assertFalse(
            bag_pressure.recipe_useless_for_family(unknown, family_skills=family_skills)
        )
        self.assertEqual(
            bag_pressure.bag_floor_sales(
                {"Trog": 0}, (), [unknown], family_skills=family_skills
            ),
            (),
        )


class LootPolicyFloorRelief(unittest.TestCase):
    """lootpolicy.floor_relief_allows unblocks floor sales and stays fail-closed."""

    def test_guildmate_upgrade_waits_even_at_zero_slots(self):
        row = _gear(901, holder="Oz")
        verdict = lootpolicy.decide(row, EVERY_CLASS, lambda _r: ("Zug",))
        self.assertEqual(verdict.route, lootpolicy.UPGRADE)
        self.assertFalse(lootpolicy.allowed(verdict, "sell"))
        # Zero free slots alone does not open the sale.
        self.assertFalse(
            lootpolicy.floor_relief_allows(verdict, row, "Oz", free_slots=0)
        )
        self.assertFalse(
            lootpolicy.floor_relief_allows(
                verdict,
                row,
                "Oz",
                free_slots=0,
                waited_seconds=lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS - 1,
            )
        )
        self.assertTrue(
            lootpolicy.floor_relief_allows(
                verdict,
                row,
                "Oz",
                free_slots=0,
                waited_seconds=lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS,
            )
        )
        # Above the floor, normal keep stands.
        self.assertFalse(
            lootpolicy.floor_relief_allows(
                verdict, row, "Oz", free_slots=bag_pressure.TOWN_RUN_FREE_SLOTS + 1
            )
        )
        self.assertFalse(
            lootpolicy.floor_relief_allows(verdict, row, "Oz", free_slots=2)
        )

    def test_holder_upgrade_equipped_gear_and_quest_items_never_sell(self):
        row = _gear(902, holder="Oz")
        holder_verdict = lootpolicy.decide(row, EVERY_CLASS, lambda _r: ("Oz", "Zug"))
        self.assertFalse(
            lootpolicy.floor_relief_allows(holder_verdict, row, "Oz", free_slots=0)
        )
        equipped_row = _gear(903, holder="Oz", equipment_slot=5)
        shelved = lootpolicy.decide(equipped_row, EVERY_CLASS, lambda _r: ())
        self.assertFalse(
            lootpolicy.floor_relief_allows(shelved, equipped_row, "Oz", free_slots=0)
        )
        quest_row = _gear(904, holder="Oz", quest_needed=True)
        quest_verdict = lootpolicy.decide(quest_row, EVERY_CLASS, lambda _r: ())
        self.assertFalse(
            lootpolicy.floor_relief_allows(quest_verdict, quest_row, "Oz", free_slots=0)
        )

    def test_useless_recipe_allowed_at_floor_useful_recipe_kept(self):
        row = _recipe(905, holder="Zug")
        verdict = lootpolicy.decide(row, EVERY_CLASS, lambda _r: ())
        self.assertEqual(verdict.route, lootpolicy.BANK_OR_AUCTION)
        self.assertTrue(
            lootpolicy.floor_relief_allows(
                verdict, row, "Zug", free_slots=0, recipe_useless=True
            )
        )
        self.assertFalse(
            lootpolicy.floor_relief_allows(
                verdict, row, "Zug", free_slots=0, recipe_useless=False
            )
        )

    def test_bridge_policy_refusal_honors_floor_relief(self):
        tree = ast.parse(BRIDGE)
        found = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        row = _gear(906, holder="Oz")
        verdict = lootpolicy.decide(row, EVERY_CLASS, lambda _r: ("Zug",))
        waited = {"seconds": 0.0}
        ns = {
            "lootpolicy": lootpolicy,
            "_policy_verdict": lambda holder, r, classes: verdict,
            "_floor_relief_context": lambda holder, guid: (
                {"free_slots": 0, "waited_seconds": waited["seconds"]}
                if (holder, guid) == ("Oz", 906)
                else None
            ),
        }
        self.assertIn("_policy_refusal", found, "bridge policy refusal was not found")
        mod = ast.Module(body=[found["_policy_refusal"]], type_ignores=[])
        try:
            exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
        except Exception as exc:
            self.fail(f"bridge policy refusal could not be loaded: {exc}")
        # Zero free slots alone keeps the upgrade.
        self.assertIsNotNone(ns["_policy_refusal"]("Oz", row, EVERY_CLASS, "sell"))
        waited["seconds"] = lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS
        self.assertIsNone(ns["_policy_refusal"]("Oz", row, EVERY_CLASS, "sell"))
        # Still refused for an open quest item even if listed in relief.
        quest_row = _gear(906, holder="Oz", quest_needed=True)
        self.assertIsNotNone(
            ns["_policy_refusal"]("Oz", quest_row, EVERY_CLASS, "sell")
        )

    def test_bridge_relief_requires_carried_scope_and_no_bank_keep(self):
        tree = ast.parse(BRIDGE)
        found = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        self.assertIn("_bag_floor_relief_sales", found)
        candidate = SimpleNamespace(holder="Trog", item_guid=906)
        relief = {}
        ns = {
            "_at_floor": lambda names, free: ["Trog"],
            "_floor_relief_gear_inputs": lambda names, rows, fits: (set(), set()),
            "_floor_relief_recipe_inputs": lambda names: ([], {}, {}),
            "_fetch_floor_sale_scope": lambda names, guids: frozenset(),
            "bag_pressure": SimpleNamespace(
                RECIPE_CLASS=9,
                bag_floor_sales=lambda *args, **kwargs: (candidate,),
                vendor_candidates=lambda rows, keep_names: (),
            ),
            "OWNER_KEEPS": (),
            "_FLOOR_RELIEF_SALES": relief,
            "_FLOOR_RELIEF_LOCK": threading.Lock(),
            "_FLOOR_WAIT_SINCE": {},
            "time": time,
        }
        mod = ast.Module(body=[found[name] for name in RELIEF], type_ignores=[])
        try:
            exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
        except Exception as exc:
            self.fail(f"bridge floor relief could not be loaded: {exc}")
        run = ns["_bag_floor_relief_sales"]
        self.assertEqual(run(["Trog"], {"Trog": 0}, [], {}, {}), ())
        self.assertEqual(relief, {})
        ns["_fetch_floor_sale_scope"] = lambda names, guids: {("Trog", 906)}
        self.assertEqual(run(["Trog"], {"Trog": 0}, [], {}, {}, {906: object()}), ())
        self.assertEqual(relief, {})
        self.assertEqual(run(["Trog"], {"Trog": 0}, [], {}, {}), (candidate,))
        self.assertIn(("Trog", 906), relief)


class FloorTargetCountsQueuedSalesOnly(unittest.TestCase):
    """#3731: the floor target counts the gear a pass queues, not every stack
    the vendor reader calls sellable. A Jork-shaped member (2 free slots, two
    declined carried pieces, nine vendor-sellable stacks the writer never sells)
    was starved by the old count: `4 - 2 - 9` needed nothing, so the trip sold
    nothing and the family sat at the floor."""

    FITS = {11: disposition.FIT_NOBODY, 12: disposition.FIT_NOBODY}

    def _declined(self):
        return [_gear(11, holder="Jork"), _gear(12, holder="Jork")]

    def test_unwritten_vendor_stacks_do_not_starve_declined_gear(self):
        starved = bag_pressure.bag_floor_sales(
            {"Jork": 2},
            self._declined(),
            (),
            fits=self.FITS,
            declined_guids={11, 12},
            existing_counts={"Jork": 9},
        )
        self.assertEqual(starved, ())

    def test_only_queued_gear_counts_toward_the_floor_target(self):
        relieved = bag_pressure.bag_floor_sales(
            {"Jork": 2},
            self._declined(),
            (),
            fits=self.FITS,
            declined_guids={11, 12},
            existing_counts={},
            already_selling=frozenset(),
        )
        self.assertEqual({c.item_guid for c in relieved}, {11, 12})

    def test_a_queued_piece_is_not_picked_again(self):
        picked = bag_pressure.bag_floor_sales(
            {"Jork": 2},
            self._declined(),
            (),
            fits=self.FITS,
            declined_guids={11, 12},
            existing_counts={"Jork": 1},
            already_selling=frozenset({11}),
        )
        self.assertEqual([c.item_guid for c in picked], [12])

    def _bridge_relief(self):
        tree = ast.parse(BRIDGE)
        found = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        self.assertIn("_bag_floor_relief_sales", found)
        captured = []

        def fake_floor_sales(*args, **kwargs):
            captured.append(kwargs)
            return ()

        ns = {
            "_at_floor": lambda names, free: ["Jork"],
            "_floor_relief_gear_inputs": lambda names, rows, fits: (set(), set()),
            "_floor_relief_recipe_inputs": lambda names: ([], {}, {}),
            "_fetch_floor_sale_scope": lambda names, guids: frozenset(),
            "bag_pressure": SimpleNamespace(
                RECIPE_CLASS=9,
                bag_floor_sales=fake_floor_sales,
                vendor_candidates=lambda rows, keep_names: (),
            ),
            "OWNER_KEEPS": (),
            "_FLOOR_RELIEF_SALES": {},
            "_FLOOR_RELIEF_LOCK": threading.Lock(),
            "_FLOOR_WAIT_SINCE": {},
            "time": time,
        }
        mod = ast.Module(body=[found[name] for name in RELIEF], type_ignores=[])
        exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
        return ns["_bag_floor_relief_sales"], captured

    def test_bridge_relief_ignores_unqueued_sellable_stacks(self):
        run, captured = self._bridge_relief()
        run(["Jork"], {"Jork": 2}, [], {}, {"Jork": 9}, None)
        self.assertEqual(captured[-1]["existing_counts"], {})
        self.assertEqual(captured[-1]["already_selling"], frozenset())

    def test_bridge_relief_counts_queued_gear_per_holder(self):
        run, captured = self._bridge_relief()
        queued = [SimpleNamespace(holder="Jork", item_guid=11)]
        run(["Jork"], {"Jork": 2}, [], {}, {"Jork": 9}, None, queued=queued)
        self.assertEqual(captured[-1]["existing_counts"], {"Jork": 1})
        self.assertEqual(captured[-1]["already_selling"], frozenset({11}))

    def test_floor_call_site_passes_only_accepted_gear(self):
        self.assertIn(
            "queued=_accepted_floor_sales(gear_sales, refused_gear)",
            BRIDGE,
            "the floor relief call site must pass only accepted gear sales",
        )


if __name__ == "__main__":
    unittest.main()
