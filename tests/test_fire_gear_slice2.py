"""Tests for Fire Gear Slice 2: random 'of Fire Resistance' endings,
tanks-first firegift routing, and muster personal-bank FR withdrawal (#4750)."""

import unittest
from dataclasses import replace

import armory
import equipscore
import firegift
import fireoutfit
import fireplan
import gearroutingread
import guildjobs
import seatbags
from test_gearrouting import WARRIOR_SKILLS, member, piece

BOOK = armory.ItemBook.load(".")
RING, SHIELD, LEGS, HEAD = 11, 14, 7, 1
MISC, CLOTH, PLATE, SHIELD_SUB = 0, 1, 4, 6
PRIEST, WARRIOR = 5, 1
HOLY = "14898,15011,15031"


def _healer(name, guild="GuildA"):
    return member(name, PRIEST, 60, HOLY, skills="415,136,54", guild=guild)


def _tank(name, guild="GuildA"):
    return member(
        name, WARRIOR, 60, "12809", skills=WARRIOR_SKILLS + ",293", guild=guild
    )


def _other(name, guild="GuildA"):
    return member(name, 4, 60, "13877", skills="415,136", guild=guild)


def _spot(spawn=100, map_id=0, x=10.0, y=10.0, name="Banker"):
    return guildjobs.Spot(
        kind="banker",
        spawn=spawn,
        map_id=map_id,
        x=x,
        y=y,
        name=name,
        enemy_group=0,
    )


def _job_member(name, *, free_slots=12, map_id=0, x=0.0, y=0.0, banker=None, banked=()):
    return guildjobs.Member(
        name=name,
        guild="GuildA",
        role="member",
        level=60,
        class_id=WARRIOR,
        race=1,
        online=True,
        alive=True,
        in_combat=False,
        eligible=True,
        map_id=map_id,
        x=x,
        y=y,
        free_slots=free_slots,
        banker=banker,
        muster_fire_banked=tuple(banked),
    )


class TestRandomFireEndings(unittest.TestCase):
    def test_armory_fire_resistance_decodes_random_property_endings(self):
        # Live randomPropertyId values from ItemRandomProperties:
        # 1411 -> +13 FR, 1416 -> +18 FR, 1424 -> +26 FR.
        self.assertEqual(
            armory.fire_resistance({"fire_res": 0, "random_property_id": 1411}, BOOK),
            13,
        )
        self.assertEqual(
            armory.fire_resistance({"fire_res": 0, "random_property_id": 1416}, BOOK),
            18,
        )
        self.assertEqual(
            armory.fire_resistance({"fire_res": 0, "random_property_id": 1424}, BOOK),
            26,
        )
        # Fixed fire_res + random_property_id without book falls back to fixed only.
        self.assertEqual(
            armory.fire_resistance({"fire_res": 10, "random_property_id": 1416}, None),
            10,
        )

    def test_banked_fire_sql_reads_random_property_items(self):
        self.assertIn("randomPropertyId <> 0", gearroutingread.BANKED_FIRE)

    def test_mc_fire_set_and_fireoutfit_equip_random_fire_ring(self):
        w = equipscore.wearer_from_row(_tank("TankA"), frozenset({"TankA"}))
        ring = piece(
            "Serpentine Loop",
            RING,
            subclass=MISC,
            fire_res=0,
            req=50,
            holder="TankA",
            guid=501,
            entry=11977,
        )
        ring["random_property_id"] = 1416
        chosen = equipscore.mc_fire_set(fireplan.MAIN_TANK, w, [ring], book=BOOK)
        self.assertEqual([r["item_guid"] for _slot, r in chosen], [501])

        seat = fireoutfit.Seat("FamA", "TankA", fireplan.MAIN_TANK, 600)
        verdicts = fireoutfit.plan([seat], {"TankA": w}, [ring], [], {}, [], book=BOOK)
        self.assertEqual(verdicts[0].state, fireoutfit.ASK)
        self.assertIn(":501", verdicts[0].command)

    def test_firegift_routes_random_endings_tanks_first_then_healers(self):
        seats = {"TankA": fireplan.MAIN_TANK, "HealA": fireplan.HEALER}
        members = [_tank("TankA"), _healer("HealA"), _other("HolderA")]

        ring1 = piece(
            "Serpentine Loop",
            RING,
            subclass=MISC,
            fire_res=0,
            req=50,
            holder="HolderA",
            guid=601,
            entry=11977,
        )
        ring1["random_property_id"] = 1416  # +18 FR, usable by both tank and healer
        kilt = piece(
            "Celestial Kilt",
            LEGS,
            subclass=CLOTH,
            fire_res=0,
            req=54,
            holder="HolderA",
            guid=602,
            entry=14315,
        )
        kilt["random_property_id"] = 1424  # +26 FR cloth, healer only (tank is plate)
        shield = piece(
            "Formidable Crest",
            SHIELD,
            subclass=SHIELD_SUB,
            fire_res=0,
            req=47,
            holder="HolderA",
            guid=603,
            entry=15633,
        )
        shield["random_property_id"] = 1411  # +13 FR shield, tank only

        gifts = firegift.plan(seats, members, [ring1, kilt, shield], [], book=BOOK)
        by_guid = {r.guid: r.wearer for r in gifts.routes}
        self.assertEqual(by_guid[601], "TankA")
        self.assertEqual(by_guid[603], "TankA")
        self.assertEqual(by_guid[602], "HealA")


class TestMusterOwnBankedFire(unittest.TestCase):
    def test_own_banked_returns_only_best_banked_fire_pieces(self):
        w = equipscore.wearer_from_row(_tank("TankA"), frozenset({"TankA"}))
        banked_ring = piece(
            "Serpentine Loop",
            RING,
            subclass=MISC,
            fire_res=0,
            req=50,
            holder="TankA",
            guid=701,
            entry=11977,
        )
        banked_ring["random_property_id"] = 1416
        banked_junk = piece(
            "Plain Helm",
            HEAD,
            subclass=PLATE,
            fire_res=0,
            req=50,
            holder="TankA",
            guid=702,
            entry=12345,
        )
        own = fireoutfit.own_banked(
            {"TankA": fireplan.MAIN_TANK},
            {"TankA": w},
            [],
            [banked_ring, banked_junk],
            book=BOOK,
        )
        self.assertEqual(own, {("TankA", 701)})

    def test_muster_fire_steps_respects_eight_free_slots_and_banker_on_way(self):
        banker = _spot(spawn=200, map_id=0, x=20.0, y=0.0)
        # 10 free slots with 8 kept free -> at most 2 of 3 banked pieces withdrawn.
        m_room = _job_member(
            "TankA", free_slots=10, banker=banker, banked=(801, 802, 803)
        )
        steps = guildjobs.muster_fire_steps([m_room], {}, set(), cap=100.0)
        self.assertEqual(len(steps), 1)
        self.assertEqual(
            [r.command for r in steps[0].rows],
            ["withdraw guid:801", "withdraw guid:802"],
        )

        # Exactly 8 free slots -> 0 withdrawn (must keep 8 free).
        m_tight = replace(m_room, free_slots=8)
        self.assertEqual(
            guildjobs.muster_fire_steps([m_tight], {}, set(), cap=100.0), []
        )

        # No reachable banker on its way -> 0 withdrawn.
        m_far = replace(m_room, banker=None)
        self.assertEqual(guildjobs.muster_fire_steps([m_far], {}, set(), cap=100.0), [])

    def test_attach_muster_fire_sets_banker_only_within_cap_and_strips_plan_bank(self):
        near_banker = _spot(spawn=200, map_id=0, x=20.0, y=0.0)
        far_banker = _spot(spawn=201, map_id=0, x=9000.0, y=0.0)
        m = _job_member("TankA", free_slots=12, map_id=0, x=0.0, y=0.0)

        # Reachable banker on same map within cap -> attached.
        attached = seatbags.attach_muster_fire(
            [m], {("TankA", 801)}, lambda _maps: [near_banker], cap=500.0
        )
        self.assertEqual(attached[0].muster_fire_banked, (801,))
        self.assertEqual(attached[0].banker, near_banker)

        # Banker too far (not on its way) -> not attached.
        not_on_way = seatbags.attach_muster_fire(
            [m], {("TankA", 801)}, lambda _maps: [far_banker], cap=500.0
        )
        self.assertEqual(not_on_way[0].muster_fire_banked, ())
        self.assertIsNone(not_on_way[0].banker)


if __name__ == "__main__":
    unittest.main()
