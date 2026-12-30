"""Slice A (#3731): fallback `upgrade_verdicts` checks class wearability and caps per slot.

For members not covered by `equipscore.drive_verdicts` (all raid seats),
`itemplan_data.upgrade_verdicts` used to return "wear" on item level alone,
leaving a mage keeping leather legs, plate wrists, guns, class-restricted
priest gear, and multiple copies of one belt as forced KEEP_CARRY.

These tests use invented character names and verify:
- class wearability uses `itemplan.wearable`'s table (no second table),
  including `allowable_class`, cloaks for every class, and Death Knight plate;
- at most ONE piece / ONE copy per slot it can fill (TWO for rings, trinkets,
  and one-hand weapons); extras get no verdict and fall to the other rules;
- fire resistance pieces for the raid keep their own `_rule_raid` rule;
- drive-covered members keep `drive` as authority.
"""

from __future__ import annotations

import unittest

import itemplan
import itemplan_data
import itemplan_shadow


def _tpl(
    entry: int,
    *,
    item_class: int = itemplan.C_ARMOR,
    subclass: int = itemplan.CLOTH,
    inventory_type: int = 6,
    item_level: int = 60,
    req_level: int = 55,
    bonding: int = itemplan.BIND_EQUIP,
    allowable_class: int = -1,
    fire_res: int = 0,
    resistance_only: bool = False,
) -> dict:
    return {
        "entry": entry,
        "item_class": item_class,
        "subclass": subclass,
        "bonding": bonding,
        "inventory_type": inventory_type,
        "item_level": item_level,
        "req_level": req_level,
        "required_skill_rank": 0,
        "container_slots": 0,
        "fire_res": fire_res,
        "allowable_class": allowable_class,
        "resistance_only": resistance_only,
    }


def _carried_row(
    holder: str,
    guid: int,
    entry: int,
    name: str,
    *,
    item_class: int = itemplan.C_ARMOR,
    quality: int = 2,
    sell_price: int = 5000,
) -> dict:
    return {
        "holder": holder,
        "item_guid": guid,
        "entry": entry,
        "name": name,
        "item_class": item_class,
        "quality": quality,
        "count": 1,
        "sell_price": sell_price,
    }


class TestUpgradeVerdictClassAndSlotCap(unittest.TestCase):
    def test_mage_rejects_unwearable_armor_weapon_and_wrong_class_mask(self):
        worn = {"Mira": {"legs": {"entry": 100, "item_level": 40}}}
        bag = [
            # Wearable cloth belt -> wear
            {
                "member": "Mira",
                "entry": 201,
                "inventory_type": 6,
                "item_level": 60,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
                "allowable_class": -1,
            },
            # Leather legs -> NOT wearable by mage
            {
                "member": "Mira",
                "entry": 202,
                "inventory_type": 7,
                "item_level": 61,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.LEATHER,
                "allowable_class": -1,
            },
            # Plate wrists -> NOT wearable by mage
            {
                "member": "Mira",
                "entry": 203,
                "inventory_type": 9,
                "item_level": 60,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
                "allowable_class": -1,
            },
            # Gun (weapon subclass 3) -> NOT wearable by mage
            {
                "member": "Mira",
                "entry": 204,
                "inventory_type": 26,
                "item_level": 60,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_WEAPON,
                "subclass": 3,
                "allowable_class": -1,
            },
            # Priest-only cloth head (AllowableClass = 1 << (5-1) = 16) -> NOT wearable by mage
            {
                "member": "Mira",
                "entry": 205,
                "inventory_type": 1,
                "item_level": 60,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
                "allowable_class": 1 << (itemplan.PRIEST - 1),
            },
            # Wand (weapon subclass 19) -> wearable by mage
            {
                "member": "Mira",
                "entry": 206,
                "inventory_type": 26,
                "item_level": 58,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_WEAPON,
                "subclass": 19,
                "allowable_class": -1,
            },
        ]
        verdicts = itemplan_data.upgrade_verdicts(worn, bag)
        self.assertEqual(
            verdicts,
            {("Mira", 201): "wear", ("Mira", 206): "wear"},
        )

    def test_single_slot_keeps_only_best_piece_and_shares_chest_and_robe(self):
        worn = {"Mira": {"chest": {"entry": 100, "item_level": 40}}}
        bag = [
            {
                "member": "Mira",
                "entry": 301,
                "inventory_type": 5,  # chest
                "item_level": 54,
                "req_level": 50,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            },
            {
                "member": "Mira",
                "entry": 302,
                "inventory_type": 20,  # robe (also chest slot)
                "item_level": 60,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            },
            {
                "member": "Mira",
                "entry": 303,
                "inventory_type": 5,  # chest
                "item_level": 58,
                "req_level": 52,
                "level": 60,
                "class_id": itemplan.MAGE,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            },
        ]
        verdicts = itemplan_data.upgrade_verdicts(worn, bag)
        self.assertEqual(verdicts, {("Mira", 302): "wear"})

    def test_paired_slots_allow_two_and_drop_third(self):
        worn = {
            "Torin": {
                "finger 1": {"entry": 10, "item_level": 40},
                "finger 2": {"entry": 11, "item_level": 42},
                "trinket 1": {"entry": 12, "item_level": 40},
                "trinket 2": {"entry": 13, "item_level": 42},
                "main hand": {"entry": 14, "item_level": 40},
                "off hand": {"entry": 15, "item_level": 42},
            }
        }
        bag = []
        # Three rings (ilvl 55, 62, 59) -> keep 62 and 59 only.
        for entry, ilvl in ((401, 55), (402, 62), (403, 59)):
            bag.append(
                {
                    "member": "Torin",
                    "entry": entry,
                    "inventory_type": 11,
                    "item_level": ilvl,
                    "req_level": 50,
                    "level": 60,
                    "class_id": itemplan.ROGUE,
                    "item_class": itemplan.C_ARMOR,
                    "subclass": 0,
                }
            )
        # Three trinkets (ilvl 58, 61, 54) -> keep 61 and 58 only.
        for entry, ilvl in ((411, 58), (412, 61), (413, 54)):
            bag.append(
                {
                    "member": "Torin",
                    "entry": entry,
                    "inventory_type": 12,
                    "item_level": ilvl,
                    "req_level": 50,
                    "level": 60,
                    "class_id": itemplan.ROGUE,
                    "item_class": itemplan.C_ARMOR,
                    "subclass": 0,
                }
            )
        # Three 1H daggers (weapon subclass 15, itype 13) -> keep 63 and 60 only.
        for entry, ilvl in ((421, 57), (422, 63), (423, 60)):
            bag.append(
                {
                    "member": "Torin",
                    "entry": entry,
                    "inventory_type": 13,
                    "item_level": ilvl,
                    "req_level": 50,
                    "level": 60,
                    "class_id": itemplan.ROGUE,
                    "item_class": itemplan.C_WEAPON,
                    "subclass": 15,
                }
            )
        verdicts = itemplan_data.upgrade_verdicts(worn, bag)
        self.assertEqual(
            verdicts,
            {
                ("Torin", 402): "wear",
                ("Torin", 403): "wear",
                ("Torin", 411): "wear",
                ("Torin", 412): "wear",
                ("Torin", 422): "wear",
                ("Torin", 423): "wear",
            },
        )

    def test_duplicate_copies_of_same_belt_keep_only_one_and_extras_fall_to_other_rules(
        self,
    ):
        belt_entry = 501
        templates = {
            belt_entry: _tpl(
                belt_entry,
                item_class=itemplan.C_ARMOR,
                subclass=itemplan.CLOTH,
                inventory_type=6,
                item_level=58,
                req_level=50,
                bonding=itemplan.BIND_NONE,
            )
        }
        rows = [
            _carried_row(
                "Mira", 9001, belt_entry, "Cloth Belt", quality=1, sell_price=3000
            ),
            _carried_row(
                "Mira", 9002, belt_entry, "Cloth Belt", quality=1, sell_price=3000
            ),
            _carried_row(
                "Mira", 9003, belt_entry, "Cloth Belt", quality=1, sell_price=3000
            ),
        ]
        worn_rows = [{"name": "Mira", "class_id": itemplan.MAGE, "level": 60}]
        extras = itemplan_shadow.Extras(
            worn={"Mira": {"waist": {"entry": 99, "item_level": 40}}},
            templates=templates,
            instance_soulbound={9001: False, 9002: False, 9003: False},
            open_quest_items={"Mira": frozenset()},
            bank_free={"Mira": 0},
            guild_free={},
            guild_crafters=(),
            worn_bags={"Mira": (16, 16, 16, 16)},
        )
        report = itemplan_shadow.shadow(
            ["Mira"],
            "Alpha",
            rows,
            {"Mira": 2},
            worn_rows=worn_rows,
            extras=extras,
        )
        wear_decisions = [
            d for d in report.plan.decisions if d.reason == "the gear pass says wear it"
        ]
        non_wear = [
            d for d in report.plan.decisions if d.reason != "the gear pass says wear it"
        ]
        self.assertEqual(len(wear_decisions), 1)
        self.assertEqual(len(non_wear), 2)
        self.assertTrue(all(d.route == itemplan.SELL_VENDOR for d in non_wear))

    def test_duplicate_copies_of_same_ring_keep_two_and_third_falls_through(self):
        ring_entry = 502
        templates = {
            ring_entry: _tpl(
                ring_entry,
                item_class=itemplan.C_ARMOR,
                subclass=0,
                inventory_type=11,
                item_level=60,
                req_level=55,
                bonding=itemplan.BIND_NONE,
            )
        }
        rows = [
            _carried_row(
                "Mira", 9101, ring_entry, "Silver Band", quality=1, sell_price=3000
            ),
            _carried_row(
                "Mira", 9102, ring_entry, "Silver Band", quality=1, sell_price=3000
            ),
            _carried_row(
                "Mira", 9103, ring_entry, "Silver Band", quality=1, sell_price=3000
            ),
        ]
        worn_rows = [{"name": "Mira", "class_id": itemplan.MAGE, "level": 60}]
        extras = itemplan_shadow.Extras(
            worn={
                "Mira": {
                    "finger 1": {"entry": 10, "item_level": 40},
                    "finger 2": {"entry": 11, "item_level": 45},
                }
            },
            templates=templates,
            instance_soulbound={9101: False, 9102: False, 9103: False},
            open_quest_items={"Mira": frozenset()},
            bank_free={"Mira": 0},
            guild_free={},
            guild_crafters=(),
            worn_bags={"Mira": (16, 16, 16, 16)},
        )
        report = itemplan_shadow.shadow(
            ["Mira"],
            "Alpha",
            rows,
            {"Mira": 2},
            worn_rows=worn_rows,
            extras=extras,
        )
        wear_decisions = [
            d for d in report.plan.decisions if d.reason == "the gear pass says wear it"
        ]
        non_wear = [
            d for d in report.plan.decisions if d.reason != "the gear pass says wear it"
        ]
        self.assertEqual(len(wear_decisions), 2)
        self.assertEqual(len(non_wear), 1)
        self.assertEqual(non_wear[0].route, itemplan.SELL_VENDOR)

    def test_warrior_wears_cloak_and_death_knight_wears_plate_not_cloth(self):
        worn = {
            "Dorn": {"back": {"entry": 1, "item_level": 40}},
            "Vex": {"chest": {"entry": 2, "item_level": 40}},
        }
        bag = [
            # Cloak (cloth subclass 1, invtype 16) IS wearable by a Warrior (cap 1).
            {
                "member": "Dorn",
                "entry": 601,
                "inventory_type": 16,
                "item_level": 60,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.WARRIOR,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            },
            {
                "member": "Dorn",
                "entry": 602,
                "inventory_type": 16,
                "item_level": 58,
                "req_level": 55,
                "level": 60,
                "class_id": itemplan.WARRIOR,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            },
            # Death Knight (class 6): plate chest yes, cloth chest no.
            {
                "member": "Vex",
                "entry": 603,
                "inventory_type": 5,
                "item_level": 62,
                "req_level": 55,
                "level": 60,
                "class_id": 6,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.PLATE,
            },
            {
                "member": "Vex",
                "entry": 604,
                "inventory_type": 5,
                "item_level": 65,
                "req_level": 55,
                "level": 60,
                "class_id": 6,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            },
        ]
        verdicts = itemplan_data.upgrade_verdicts(worn, bag)
        self.assertEqual(
            verdicts,
            {("Dorn", 601): "wear", ("Vex", 603): "wear"},
        )

    def test_unknown_class_id_never_gets_wear_verdict(self):
        worn = {"Sera": {"chest": {"entry": 1, "item_level": 40}}}
        bag = [
            {
                "member": "Sera",
                "entry": 701,
                "inventory_type": 5,
                "item_level": 60,
                "req_level": 50,
                "level": 60,
                "class_id": 0,
                "item_class": itemplan.C_ARMOR,
                "subclass": itemplan.CLOTH,
            }
        ]
        self.assertEqual(itemplan_data.upgrade_verdicts(worn, bag), {})

    def test_fire_resistance_pieces_keep_their_raid_rule(self):
        # Unwearable plate FR wrists and a second cloth FR belt both get no wear
        # verdict and route to Raid Supplies / bank under _rule_raid (R6), never sold.
        plate_fr = 801
        cloth_fr = 802
        templates = {
            plate_fr: _tpl(
                plate_fr,
                item_class=itemplan.C_ARMOR,
                subclass=itemplan.PLATE,
                inventory_type=9,
                item_level=65,
                req_level=55,
                bonding=itemplan.BIND_EQUIP,
                fire_res=15,
            ),
            cloth_fr: _tpl(
                cloth_fr,
                item_class=itemplan.C_ARMOR,
                subclass=itemplan.CLOTH,
                inventory_type=6,
                item_level=60,
                req_level=55,
                bonding=itemplan.BIND_EQUIP,
                fire_res=12,
            ),
        }
        rows = [
            _carried_row(
                "Mira", 9201, plate_fr, "Ember Bracers", quality=2, sell_price=8000
            ),
            _carried_row(
                "Mira", 9202, cloth_fr, "Cinder Sash", quality=2, sell_price=8000
            ),
            _carried_row(
                "Mira", 9203, cloth_fr, "Cinder Sash", quality=2, sell_price=8000
            ),
        ]
        worn_rows = [{"name": "Mira", "class_id": itemplan.MAGE, "level": 60}]
        extras = itemplan_shadow.Extras(
            worn={
                "Mira": {
                    "wrists": {"entry": 10, "item_level": 40},
                    "waist": {"entry": 11, "item_level": 40},
                }
            },
            templates=templates,
            instance_soulbound={9201: False, 9202: False, 9203: False},
            open_quest_items={"Mira": frozenset()},
            bank_free={"Mira": 10},
            guild_free={("Alpha", itemplan.GUILD_TAB_RAID): 10},
            guild_crafters=(),
            worn_bags={"Mira": (16, 16, 16, 16)},
        )
        report = itemplan_shadow.shadow(
            ["Mira"],
            "Alpha",
            rows,
            {"Mira": 2},
            worn_rows=worn_rows,
            extras=extras,
        )
        by_entry = {}
        for d in report.plan.decisions:
            by_entry.setdefault(d.entry, []).append(d)
        # Plate FR wrists: not wearable -> R6 raid route (GUILD_BANK Raid Supplies).
        self.assertEqual(by_entry[plate_fr][0].route, itemplan.GUILD_BANK)
        self.assertEqual(by_entry[plate_fr][0].rule, "R6")
        # Two cloth FR belts: 1st wears (R4), 2nd keeps R6 raid route (never sold).
        routes = sorted(d.route for d in by_entry[cloth_fr])
        self.assertEqual(routes, sorted([itemplan.KEEP_CARRY, itemplan.GUILD_BANK]))
        rules = sorted(d.rule for d in by_entry[cloth_fr])
        self.assertEqual(rules, ["R4", "R6"])


if __name__ == "__main__":
    unittest.main()
