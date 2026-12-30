"""Slice C (#3731): itemplan gear_verdict agrees with equipscore for every
member equipscore can judge, not only overseer_roster members.

Every character name here is invented for the test.
"""

from __future__ import annotations

import ast
import dataclasses
import logging
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import armory  # noqa: E402
import equipscore  # noqa: E402
import itemplan  # noqa: E402
import itemplan_shadow  # noqa: E402
import lootpolicy  # noqa: E402
import raidsupply  # noqa: E402
import seatbags  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parents[1]
BOOK = armory.ItemBook.load(str(HERE))

# Protection warrior talents + standard warrior weapon/armor skills (swords,
# axes, maces, two-handers, plate, shields).
PROT_TALENTS = "12666,12753,12764,12803,12804,12809,12818"
WAR_SKILLS = "43,44,54,55,413,414,415,433,293"
# Swords only (lacks Axes skill 44).
WAR_NO_AXES = "43,54,413,414,415,433,293"
STR, STA, SPI = 4, 7, 6


def _wearer_row(name="Aldric", *, class_id=1, level=60, skills=WAR_SKILLS):
    return {
        "name": name,
        "class_id": class_id,
        "level": level,
        "race": 1,
        "talent_spells": PROT_TALENTS if class_id == 1 else "",
        "target_tree": "Protection" if class_id == 1 else "",
        "skills": skills,
    }


def _gear_row(
    holder,
    entry,
    guid,
    *,
    name="Test Piece",
    slot=None,
    inv=5,
    item_class=4,
    subclass=4,
    quality=2,
    ilvl=60,
    req=55,
    armor=400,
    stats=(),
    dmg_min1=0,
    dmg_max1=0,
    delay=0,
    fire_res=0,
    bonding=2,
    instance_flags=0,
    sell_price=1500,
    item_flags=0,
    allowable_class=-1,
):
    row = {
        "holder": holder,
        "equipment_slot": slot,
        "item_guid": guid,
        "entry": entry,
        "name": name,
        "quality": quality,
        "item_level": ilvl,
        "required_level": req,
        "item_class": item_class,
        "item_subclass": subclass,
        "subclass": subclass,
        "inventory_type": inv,
        "allowable_class": allowable_class,
        "allowable_race": -1,
        "required_skill": 0,
        "required_skill_rank": 0,
        "required_spell": 0,
        "required_reputation": 0,
        "max_count": 0,
        "item_flags": item_flags,
        "armor": armor,
        "block": 0,
        "dmg_min1": dmg_min1,
        "dmg_max1": dmg_max1,
        "delay": delay,
        "fire_res": fire_res,
        "holy_res": 0,
        "nature_res": 0,
        "frost_res": 0,
        "shadow_res": 0,
        "arcane_res": 0,
        "random_property_id": 0,
        "enchantments": "",
        "bonding": bonding,
        "instance_flags": instance_flags,
        "sell_price": sell_price,
        "count": 1,
        "quest_item": False,
        "disenchant_id": 0,
        "disenchant_skill": 0,
    }
    for n, (kind, amount) in enumerate(stats, start=1):
        row["stat_type%d" % n] = kind
        row["stat_value%d" % n] = amount
    return row


def _template_of(row):
    return {
        "item_class": row["item_class"],
        "subclass": row["subclass"],
        "bonding": row["bonding"],
        "inventory_type": row["inventory_type"],
        "item_level": row["item_level"],
        "req_level": row["required_level"],
        "required_skill_rank": 0,
        "container_slots": 0,
        "fire_res": row["fire_res"],
        "required_skill": 0,
        "allowable_class": row["allowable_class"],
        "spell_id": 0,
        "stats": {},
    }


def _worn_map(holder, worn_rows):
    slot_names = {
        0: "head",
        1: "neck",
        2: "shoulders",
        4: "chest",
        10: "finger 1",
        11: "finger 2",
        15: "main hand",
        16: "off hand",
    }
    slots = {}
    for r in worn_rows:
        sl = slot_names[r["equipment_slot"]]
        slots[sl] = {
            "entry": r["entry"],
            "item_class": r["item_class"],
            "subclass": r["subclass"],
            "quality": r["quality"],
            "item_level": r["item_level"],
            "inventory_type": r["inventory_type"],
            "req_level": r["required_level"],
            "name": r["name"],
            "fire_res": r["fire_res"],
            "instance_flags": r["instance_flags"],
            "stats": {},
        }
    return {holder: slots}


def _run_seat_plan(
    holder,
    wearer_rows,
    worn_rows,
    carried_rows,
    *,
    free_slots=1,
    bank_free=0,
    open_quests=None,
    drive_unread=False,
    loot_route=None,
):
    templates = {r["entry"]: _template_of(r) for r in (*worn_rows, *carried_rows)}
    soulbound = {r["item_guid"]: bool(r["instance_flags"] & 0x1) for r in carried_rows}
    if drive_unread:
        drive = None
        drive_by_guid = False
    else:
        drive = equipscore.plan_verdicts(
            wearer_rows, [*worn_rows, *carried_rows], [holder], book=BOOK
        )
        drive_by_guid = True
    extras = itemplan_shadow.Extras(
        open_quest_items=(
            {holder: frozenset()} if open_quests is None else open_quests
        ),
        worn=_worn_map(holder, worn_rows),
        templates=templates,
        instance_soulbound=soulbound,
        bank_free={holder: bank_free},
        guild_free={},
        guild_bank_full=True,
        drive_verdict=drive,
        drive_by_guid=drive_by_guid,
        drive_unread=drive_unread,
        loot_route=loot_route,
        worn_bags={holder: (16, 16, 16, 16)},
        fire_gear=frozenset(
            r["entry"] for r in carried_rows if int(r.get("fire_res") or 0) > 0
        ),
    )
    worn_meta = [
        {
            "name": holder,
            "class_id": wearer_rows[0]["class_id"] if wearer_rows else 1,
            "level": wearer_rows[0]["level"] if wearer_rows else 60,
        }
    ]
    report = itemplan_shadow.shadow(
        [holder],
        "seats",
        carried_rows,
        {holder: free_slots},
        gear_rows=carried_rows,
        worn_rows=worn_meta,
        extras=extras,
    )
    return report, extras


class PlanVerdictsTest(unittest.TestCase):
    def test_declined_higher_ilvl_piece_falls_off_wear_and_sells_under_full_banks(self):
        # Worn: solid plate chest (ilvl 55, high armor + Stamina + Strength).
        # Carried: higher ilvl 61 spirit plate chest that equipscore declines.
        worn = _gear_row(
            "Aldric",
            41001,
            1001,
            name="Bulwark Cuirass",
            slot=4,
            inv=5,
            ilvl=55,
            req=50,
            armor=700,
            stats=((STA, 25), (STR, 18)),
            quality=3,
        )
        weak = _gear_row(
            "Aldric",
            41002,
            1002,
            name="Spirit Breastplate",
            inv=5,
            ilvl=61,
            req=55,
            armor=200,
            stats=((SPI, 14),),
            quality=2,
            bonding=2,
            instance_flags=0,
            sell_price=2400,
        )
        report, _ex = _run_seat_plan(
            "Aldric",
            [_wearer_row("Aldric")],
            [worn],
            [weak],
            free_slots=1,
            bank_free=0,
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        dec = report.plan.decisions[0]
        self.assertNotEqual(dec.route, itemplan.KEEP_CARRY)
        self.assertEqual(dec.route, itemplan.SELL_VENDOR)

    def test_only_best_piece_per_slot_and_winning_guid_gets_wear(self):
        # Two copies of the SAME upgraded chest entry (different guids) plus a
        # weaker upgrade for the same slot: ONLY the single best guid gets WEAR.
        worn = _gear_row(
            "Aldric",
            41010,
            1010,
            name="Old Vest",
            slot=4,
            inv=5,
            ilvl=35,
            req=30,
            armor=250,
            stats=((STA, 4),),
            quality=2,
        )
        best = _gear_row(
            "Aldric",
            41011,
            1011,
            name="Heroic Plate",
            inv=5,
            ilvl=60,
            req=55,
            armor=750,
            stats=((STA, 24), (STR, 18)),
            quality=3,
            bonding=1,
            instance_flags=1,
        )
        dup_copy = _gear_row(
            "Aldric",
            41011,
            1012,
            name="Heroic Plate",
            inv=5,
            ilvl=60,
            req=55,
            armor=750,
            stats=((STA, 24), (STR, 18)),
            quality=3,
            bonding=1,
            instance_flags=1,
        )
        runner_up = _gear_row(
            "Aldric",
            41012,
            1013,
            name="Decent Plate",
            inv=5,
            ilvl=58,
            req=53,
            armor=600,
            stats=((STA, 14), (STR, 10)),
            quality=2,
            bonding=2,
            instance_flags=0,
        )
        report, _ex = _run_seat_plan(
            "Aldric",
            [_wearer_row("Aldric")],
            [worn],
            [best, dup_copy, runner_up],
            free_slots=1,
            bank_free=0,
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        by_guid = {
            r["item_guid"]: d
            for r, d in zip(
                (best, dup_copy, runner_up), report.plan.decisions, strict=True
            )
        }
        self.assertEqual(by_guid[1011].route, itemplan.KEEP_CARRY)
        self.assertEqual(by_guid[1011].rule, "R4")
        self.assertNotEqual(by_guid[1012].route, itemplan.KEEP_CARRY)
        self.assertNotEqual(by_guid[1013].route, itemplan.KEEP_CARRY)

    def test_unjudgeable_member_falls_back_to_item_level_rule(self):
        # No wearer row (equipscore cannot judge): Slice A item-level rule applies.
        worn = _gear_row(
            "Bram",
            41020,
            1020,
            name="Old Helm",
            slot=0,
            inv=1,
            ilvl=45,
            req=40,
            armor=300,
            stats=((STA, 8),),
            quality=2,
        )
        carried = _gear_row(
            "Bram",
            41021,
            1021,
            name="Higher Helm",
            inv=1,
            ilvl=55,
            req=50,
            armor=350,
            stats=((SPI, 5),),
            quality=2,
        )
        verdicts = equipscore.plan_verdicts([], [worn, carried], ["Bram"], book=BOOK)
        self.assertEqual(verdicts, {})
        report, _ex = _run_seat_plan(
            "Bram",
            [],
            [worn],
            [carried],
            free_slots=1,
            bank_free=0,
        )
        dec = report.plan.decisions[0]
        self.assertEqual(dec.route, itemplan.KEEP_CARRY)
        self.assertEqual(dec.rule, "R4")

    def test_piece_waiting_for_weapon_skill_stays_protected(self):
        # Warrior knows Swords (43) only, lacks Axes (44); carries a much
        # stronger 1H axe. waiting_on_skill protects it as KEEP_CARRY (R4).
        worn_sword = _gear_row(
            "Aldric",
            41030,
            1030,
            name="Rusty Blade",
            slot=15,
            inv=13,
            item_class=2,
            subclass=7,
            ilvl=35,
            req=30,
            armor=0,
            dmg_min1=25,
            dmg_max1=45,
            delay=2400,
            stats=((STA, 3),),
            quality=2,
        )
        axe = _gear_row(
            "Aldric",
            41031,
            1031,
            name="Strong War Axe",
            inv=13,
            item_class=2,
            subclass=0,
            ilvl=60,
            req=55,
            armor=0,
            dmg_min1=95,
            dmg_max1=175,
            delay=2600,
            stats=((STA, 14), (STR, 16)),
            quality=3,
            bonding=1,
            instance_flags=1,
        )
        wearer = _wearer_row("Aldric", skills=WAR_NO_AXES)
        verdicts = equipscore.plan_verdicts(
            [wearer], [worn_sword, axe], ["Aldric"], book=BOOK
        )
        self.assertEqual(verdicts["Aldric"][1031], equipscore.DRIVE_WEAR)
        report, _ex = _run_seat_plan(
            "Aldric",
            [wearer],
            [worn_sword],
            [axe],
            free_slots=1,
            bank_free=0,
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        dec = report.plan.decisions[0]
        self.assertEqual(dec.route, itemplan.KEEP_CARRY)
        self.assertEqual(dec.rule, "R4")

    def test_piece_waiting_for_level_never_sells_bound_or_unbound(self):
        # Level 57 warrior carries level 60 plate chest (both unbound green and
        # bound blue): neither may be sold even under BAG_FLOOR with full banks.
        worn = _gear_row(
            "Aldric",
            41040,
            1040,
            name="Current Plate",
            slot=4,
            inv=5,
            ilvl=55,
            req=50,
            armor=500,
            stats=((STA, 15),),
            quality=2,
        )
        unbound_future = _gear_row(
            "Aldric",
            41041,
            1041,
            name="Future Green Plate",
            inv=5,
            ilvl=62,
            req=60,
            armor=600,
            stats=((STA, 20),),
            quality=2,
            bonding=2,
            instance_flags=0,
            sell_price=2000,
        )
        bound_future = _gear_row(
            "Aldric",
            41042,
            1042,
            name="Future Blue Plate",
            inv=5,
            ilvl=63,
            req=60,
            armor=650,
            stats=((STA, 22),),
            quality=3,
            bonding=1,
            instance_flags=1,
            sell_price=3000,
        )
        wearer = _wearer_row("Aldric", level=57)
        report, _ex = _run_seat_plan(
            "Aldric",
            [wearer],
            [worn],
            [unbound_future, bound_future],
            free_slots=1,
            bank_free=0,
        )
        for dec in report.plan.decisions:
            self.assertNotEqual(dec.route, itemplan.SELL_VENDOR)
        # Loot policy also refuses full-banks exit for unbound AND bound pieces
        # the holder will grow into.
        for piece in (unbound_future, bound_future):
            row = dict(piece, holder_class=1, holder_level=57, quest_needed=False)
            verdict = lootpolicy.decide(
                row,
                frozenset({1}),
                upgrade=lambda _r: (),
                full_banks_gear=lambda _r: True,
            )
            self.assertNotEqual(verdict.route, lootpolicy.VENDOR)

    def test_protections_hold_fire_raid_quest_and_epic(self):
        worn = _gear_row(
            "Aldric",
            41050,
            1050,
            name="Strong Chest",
            slot=4,
            inv=5,
            ilvl=60,
            req=55,
            armor=700,
            stats=((STA, 25), (STR, 20)),
            quality=3,
        )
        fire_entry = raidsupply.FIRE_GEAR[0].entry
        fire_piece = _gear_row(
            "Aldric",
            fire_entry,
            1051,
            name="Fire Ward Chest",
            inv=5,
            ilvl=52,
            req=48,
            armor=200,
            fire_res=25,
            quality=2,
            bonding=1,
            instance_flags=1,
        )
        quest_gear = _gear_row(
            "Aldric",
            41052,
            1052,
            name="Quest Relic Plate",
            inv=5,
            ilvl=45,
            req=40,
            armor=150,
            quality=2,
            bonding=1,
            instance_flags=1,
        )
        epic_gear = _gear_row(
            "Aldric",
            41053,
            1053,
            name="Epic Plate",
            inv=5,
            ilvl=65,
            req=60,
            armor=500,
            stats=((SPI, 10),),
            quality=4,
            bonding=1,
            instance_flags=1,
        )
        report, _ex = _run_seat_plan(
            "Aldric",
            [_wearer_row("Aldric")],
            [worn],
            [fire_piece, quest_gear, epic_gear],
            free_slots=1,
            bank_free=0,
            open_quests={"Aldric": frozenset({41052})},
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        by_entry = {d.entry: d for d in report.plan.decisions}
        self.assertNotEqual(by_entry[fire_entry].route, itemplan.SELL_VENDOR)
        self.assertEqual(by_entry[fire_entry].options, (itemplan.BANK_PERSONAL,))
        self.assertEqual(by_entry[41052].route, itemplan.KEEP_CARRY)
        self.assertEqual(by_entry[41052].rule, "R3")
        self.assertNotEqual(by_entry[41053].route, itemplan.SELL_VENDOR)
        # With personal bank room, the fire piece takes R6 BANK_PERSONAL.
        report_room, _ex2 = _run_seat_plan(
            "Aldric",
            [_wearer_row("Aldric")],
            [worn],
            [fire_piece],
            free_slots=1,
            bank_free=5,
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        self.assertEqual(report_room.plan.decisions[0].route, itemplan.BANK_PERSONAL)
        self.assertEqual(report_room.plan.decisions[0].rule, "R6")

    def test_paired_rings_keep_at_most_best_two(self):
        # Empty finger slots with 3 carried rings: equipscore picks only best 2.
        r1 = _gear_row(
            "Aldric",
            41091,
            1091,
            name="Top Ring",
            inv=11,
            subclass=0,
            ilvl=60,
            req=55,
            armor=50,
            stats=((STA, 20), (STR, 15)),
            quality=3,
        )
        r2 = _gear_row(
            "Aldric",
            41092,
            1092,
            name="Second Ring",
            inv=11,
            subclass=0,
            ilvl=58,
            req=53,
            armor=40,
            stats=((STA, 15), (STR, 10)),
            quality=3,
        )
        r3 = _gear_row(
            "Aldric",
            41093,
            1093,
            name="Third Ring",
            inv=11,
            subclass=0,
            ilvl=55,
            req=50,
            armor=10,
            stats=((STA, 5),),
            quality=2,
        )
        verdicts = equipscore.plan_verdicts(
            [_wearer_row("Aldric")], [r1, r2, r3], ["Aldric"], book=BOOK
        )
        self.assertEqual(verdicts["Aldric"][1091], equipscore.DRIVE_WEAR)
        self.assertEqual(verdicts["Aldric"][1092], equipscore.DRIVE_WEAR)
        self.assertNotEqual(verdicts["Aldric"][1093], equipscore.DRIVE_WEAR)

    def test_partial_gear_rows_omits_unread_member(self):
        # Two wearers, but gear_rows only has rows for Aldric: Bram is omitted
        # so Bram never loses verdicts on an incomplete scored-gear read.
        worn = _gear_row(
            "Aldric",
            41094,
            1094,
            slot=4,
            inv=5,
            ilvl=60,
            req=55,
            armor=700,
            stats=((STA, 20),),
            quality=3,
        )
        verdicts = equipscore.plan_verdicts(
            [_wearer_row("Aldric"), _wearer_row("Bram")],
            [worn],
            ["Aldric", "Bram"],
            book=BOOK,
        )
        self.assertIn("Aldric", verdicts)
        self.assertNotIn("Bram", verdicts)

    def test_failed_equipscore_read_keeps_all_carried_gear(self):
        worn = _gear_row(
            "Aldric",
            41060,
            1060,
            name="Strong Chest",
            slot=4,
            inv=5,
            ilvl=60,
            req=55,
            armor=700,
            stats=((STA, 25), (STR, 20)),
            quality=3,
        )
        weak = _gear_row(
            "Aldric",
            41061,
            1061,
            name="Weak Plate",
            inv=5,
            ilvl=40,
            req=35,
            armor=100,
            stats=((SPI, 2),),
            quality=2,
            bonding=2,
            instance_flags=0,
            sell_price=1200,
        )
        report, _ex = _run_seat_plan(
            "Aldric",
            [_wearer_row("Aldric")],
            [worn],
            [weak],
            free_slots=1,
            bank_free=0,
            drive_unread=True,
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        dec = report.plan.decisions[0]
        self.assertEqual(dec.route, itemplan.KEEP_CARRY)
        self.assertEqual(dec.rule, "R4")
        self.assertTrue(any(itemplan_shadow.WORN_GEAR in m for m in report.missing))

    def test_seatbags_plan_for_preserves_drive_verdicts_and_sells_declined(self):
        worn = _gear_row(
            "Aldric",
            41070,
            1070,
            name="Strong Chest",
            slot=4,
            inv=5,
            ilvl=55,
            req=50,
            armor=700,
            stats=((STA, 25), (STR, 18)),
            quality=3,
        )
        weak = _gear_row(
            "Aldric",
            41071,
            1071,
            name="Declined Plate",
            inv=5,
            ilvl=61,
            req=55,
            armor=200,
            stats=((SPI, 14),),
            quality=2,
            bonding=2,
            instance_flags=0,
            sell_price=2400,
        )
        _report, extras = _run_seat_plan(
            "Aldric",
            [_wearer_row("Aldric")],
            [worn],
            [weak],
            free_slots=1,
            bank_free=0,
            loot_route=lambda _h, _g: lootpolicy.VENDOR,
        )
        sp = seatbags.plan_for(
            ["Aldric"],
            "seats",
            [weak],
            {"Aldric": 1},
            extras,
            gear_rows=[weak],
            worn_rows=[{"name": "Aldric", "class_id": 1, "level": 60}],
        )
        self.assertEqual([c.entry for c in sp.sales.get("Aldric", ())], [41071])


class BridgeItemplanReadsWiringTest(unittest.TestCase):
    """Extract `_itemplan_reads` and `_drive_verdicts` from bridge.py via AST
    and verify all members are judged and DB errors fail closed."""

    @classmethod
    def setUpClass(cls):
        src = (HERE / "bridge.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        wanted = {"_itemplan_reads", "_drive_verdicts"}
        nodes = [
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in wanted
        ]
        cls.module_code = compile(
            ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"
        )

    def _run_ns(self, **overrides):
        class FakeMySQLError(Exception):
            pass

        ns = {
            "dataclasses": dataclasses,
            "equipscore": equipscore,
            "itemplan_reads": types.SimpleNamespace(
                read=lambda *a, **k: itemplan_shadow.Extras()
            ),
            "itemplan_shadow": itemplan_shadow,
            "reagentplan": types.SimpleNamespace(inbound_slots=lambda _p: {}),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=FakeMySQLError)
            ),
            "log": logging.getLogger("test-bridge-parity"),
            "OWNER_KEEPS": (),
            "_connect": lambda: None,
            "_fetch_bank_items": lambda _n: [],
            "_fetch_guild_bank_setup": lambda _n: None,
            "_fetch_guild_roster": lambda _n: [],
            "_fetch_spell_reagents": lambda _c: {},
            "_house_state_for_family": lambda _n: types.SimpleNamespace(closed=False),
            "_loot_route": None,
            "_craft_plans_of": lambda _n: {},
            "_fetch_wearers": lambda _n: [],
            "_fetch_scored_gear": lambda _n: [],
            "_fetch_shield_tanks": lambda _n: set(),
            "_jev_item_book": lambda: BOOK,
            "FakeMySQLError": FakeMySQLError,
        }
        ns.update(overrides)
        exec(self.module_code, ns)  # noqa: S102
        return ns

    def test_itemplan_reads_judges_non_roster_seats_by_guid(self):
        seen_names = []

        def fake_wearers(names):
            seen_names.extend(names)
            return [_wearer_row(n) for n in names]

        worn = _gear_row(
            "Aldric",
            41080,
            1080,
            slot=4,
            inv=5,
            ilvl=55,
            req=50,
            armor=700,
            stats=((STA, 25), (STR, 18)),
            quality=3,
        )
        weak = _gear_row(
            "Aldric",
            41081,
            1081,
            inv=5,
            ilvl=61,
            req=55,
            armor=200,
            stats=((SPI, 14),),
            quality=2,
        )
        ns = self._run_ns(
            _fetch_wearers=fake_wearers,
            _fetch_scored_gear=lambda _n: [worn, weak],
        )
        extras = ns["_itemplan_reads"](["Aldric"], "seats", [], [], [])
        self.assertEqual(seen_names, ["Aldric"])
        self.assertTrue(extras.drive_by_guid)
        self.assertFalse(extras.drive_unread)
        self.assertIn("Aldric", extras.drive_verdict)
        self.assertNotEqual(extras.drive_verdict["Aldric"][1081], equipscore.DRIVE_WEAR)

    def test_itemplan_reads_fails_closed_on_db_error(self):
        class Boom(Exception):
            pass

        ns = self._run_ns(
            pymysql=types.SimpleNamespace(err=types.SimpleNamespace(MySQLError=Boom)),
            _fetch_wearers=lambda _n: (_ for _ in ()).throw(Boom("db down")),
        )
        extras = ns["_itemplan_reads"](["Aldric"], "seats", [], [], [])
        self.assertTrue(extras.drive_unread)
        self.assertIn(itemplan_shadow.WORN_GEAR, extras.unread)


if __name__ == "__main__":
    unittest.main()
