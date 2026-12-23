"""A member is sent to a banker, vendor or trainer of its own side or a neutral
one, never to the other side's (#4506).

The passes took the nearest banker by yards alone. An Alliance member near
Undercity was sent to the banker in Undercity and a Horde member near Ironforge
to the one in Ironforge, the module refused each walk, and the bags stayed full.

The world below holds the real faction templates of those bankers and the
EnemyGroup the client gives them (`factiontemplate_dbc`): 68 Undercity attacks
the Alliance (2), 55 Ironforge attacks the Horde (4), 120 Booty Bay neither (0).
The bridge's own SQL runs over it.
"""

from __future__ import annotations

import ast
import math
import pathlib
import sqlite3
import unittest
from types import SimpleNamespace
from unittest import mock

import bag_pressure
import craft_supply
import guildjobs
import questers
import seatbags
import situation
import test_guild_seat_bags as seats
import test_questers_bank as questers_bank
import towntrip
from test_guildsocial_bridge import bridge

HUMAN, ORC, UNDEAD, DWARF = 1, 2, 5, 3
UNDERCITY, IRONFORGE, BOOTY_BAY, UNREAD = 68, 55, 120, 9999
# Spawn ids of the world below, named by the town they stand in.
AT_UNDERCITY, AT_IRONFORGE, AT_BOOTY_BAY = 1, 2, 3
FAR = 20000
SOUP, POUCH = 3371, 4496

SCHEMA = """
ATTACH ':memory:' AS acore_world;
CREATE TABLE acore_world.creature (guid, id, map, position_x, position_y,
  position_z);
CREATE TABLE acore_world.creature_template (entry, name, faction, npcflag);
CREATE TABLE acore_world.factiontemplate_dbc (ID, EnemyGroup);
CREATE TABLE acore_world.game_event_creature (guid, eventEntry);
CREATE TABLE acore_world.npc_vendor (entry, item);
CREATE TABLE acore_world.item_template (entry, name, class, subclass,
  ContainerSlots, BuyPrice);
INSERT INTO acore_world.factiontemplate_dbc VALUES (68, 2), (55, 4), (120, 0);
INSERT INTO acore_world.item_template VALUES (3371, 'Empty Vial', 7, 0, 0, 4),
  (4496, 'Small Brown Pouch', 1, 0, 6, 500);
"""


class Cursor:
    def __init__(self, db):
        self.cur = db.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        # LEFT(...) is a join word to SQLite's parser.
        self.cur.execute(
            sql.replace("LEFT(ct.name", "LEFT_OF(ct.name").replace("%s", "?"), params
        )

    def fetchall(self):
        return [dict(r) for r in self.cur.fetchall()]


class Conn:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return Cursor(self.db)


class World(unittest.TestCase):
    """Undercity, Ironforge and Booty Bay on one map, 1000 yards apart."""

    TOWNS = (
        (AT_UNDERCITY, UNDERCITY, 0.0),
        (AT_IRONFORGE, IRONFORGE, 1000.0),
        (AT_BOOTY_BAY, BOOTY_BAY, 2000.0),
    )

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("LEFT_OF", 2, lambda text, n: text[:n])
        self.db.create_function("SQRT", 1, math.sqrt)
        self.db.create_function("POW", 2, math.pow)
        self.db.executescript(SCHEMA)
        for spawn, faction, x in self.TOWNS:
            self.creature(spawn, faction, x)
        patch = mock.patch.object(bridge, "_connect", lambda: Conn(self.db))
        patch.start()
        self.addCleanup(patch.stop)

    def creature(self, spawn, faction, x):
        """A banker who also sells vials and pouches, so one world serves every read."""
        flags = towntrip.NPC_FLAG_BANKER | towntrip.NPC_FLAG_VENDOR
        self.db.execute(
            "INSERT INTO acore_world.creature VALUES (?, ?, 0, ?, 0, 0)",
            (spawn, spawn, x),
        )
        self.db.execute(
            "INSERT INTO acore_world.creature_template VALUES (?, ?, ?, ?)",
            (spawn, "Keeper %d" % spawn, faction, flags),
        )
        for item in (SOUP, POUCH):
            self.db.execute(
                "INSERT INTO acore_world.npc_vendor VALUES (?, ?)", (spawn, item)
            )

    def close_town(self, spawn):
        self.db.execute("DELETE FROM acore_world.creature WHERE guid = ?", (spawn,))


class TheQuestersBanker(World):
    def plan(self, race, x, cap=FAR):
        member = questers_bank.quester(race=race, x=x)
        plans, lines = seatbags.bank_plans(
            [member],
            questers_bank.read,
            bridge._fetch_banker_spots,
            cap,
            0.0,
            seatbags.Memo(),
            questers_bank.ON,
        )
        stacks, banker = plans[member.name]
        self.assertTrue(stacks)
        return (banker.spawn if banker else None), lines

    def test_an_alliance_member_near_undercity_is_sent_to_its_own_side(self):
        self.assertEqual(self.plan(HUMAN, 10.0)[0], AT_IRONFORGE)

    def test_a_horde_member_near_ironforge_is_sent_to_its_own_side(self):
        self.assertEqual(self.plan(ORC, 990.0)[0], AT_UNDERCITY)

    def test_the_walk_ends_where_the_banker_answers(self):
        # Without `near:` the module ends the walk up to 20 yards off, and 277
        # of 509 deposits were refused "banker not in range" (#3745).
        spots = bridge._fetch_banker_spots([0])
        self.assertEqual(len(spots), len(self.TOWNS))
        for spot in spots:
            self.assertEqual(
                spot.command, "walk-to-spawn creature:%d near:6" % spot.spawn
            )

    def test_the_questers_bank_walk_row_says_so(self):
        member = questers_bank.quester(race=HUMAN, x=990.0)
        plans, _ = seatbags.bank_plans(
            [member],
            questers_bank.read,
            bridge._fetch_banker_spots,
            FAR,
            0.0,
            seatbags.Memo(),
            questers_bank.ON,
        )
        stacks, banker = plans[member.name]
        step = questers.bank_step(member, stacks, banker, (), FAR)
        self.assertIn("creature:%d near:6" % AT_IRONFORGE, step.walk.command)

    def test_each_side_keeps_its_own_nearest_banker(self):
        self.assertEqual(self.plan(UNDEAD, 10.0)[0], AT_UNDERCITY)
        self.assertEqual(self.plan(DWARF, 990.0)[0], AT_IRONFORGE)

    def test_a_neutral_banker_serves_both_sides(self):
        for race in (HUMAN, ORC):
            with self.subTest(race=race):
                self.assertEqual(self.plan(race, 1990.0)[0], AT_BOOTY_BAY)

    def test_a_banker_whose_faction_is_unread_is_left_to_the_module(self):
        self.creature(4, UNREAD, 5.0)
        self.assertEqual(self.plan(HUMAN, 5.0)[0], 4)

    def test_none_of_its_side_in_reach_is_no_walk_and_one_line(self):
        banker, lines = self.plan(HUMAN, 10.0, cap=500)
        self.assertIsNone(banker)
        said = [line for line in lines if "not sent" in line]
        self.assertEqual(len(said), 1)
        self.assertIn("Mirra", said[0])
        self.assertIn("every banker within 500 yards serves the other side", said[0])

    def test_a_member_that_is_sent_or_has_no_banker_at_all_gets_no_such_line(self):
        for race, x, cap in ((HUMAN, 10.0, FAR), (HUMAN, 500.0, 100)):
            with self.subTest(x=x, cap=cap):
                self.assertFalse(
                    [line for line in self.plan(race, x, cap)[1] if "not sent" in line]
                )


class TheSeatsBanker(World):
    def relieve(self, member, memo, now=0.0, cap=FAR):
        rows = [
            seats.row(2, 200, "Tattered Letter", item_class=12, sell=0, quest_item=True)
        ]
        return seatbags.relieve(
            [member],
            lambda names: (
                "Cave",
                rows,
                {seats.SEAT: 2},
                seats.extras_for(rows),
                (),
                (),
                (),
            ),
            bridge._fetch_banker_spots,
            cap,
            now,
            memo,
            {"ITEMPLAN_SELL_VENDOR": "on"},
        )

    def test_a_seat_beside_the_other_sides_banker_is_sent_to_its_own(self):
        for race, x, banker in (
            (HUMAN, 10.0, AT_IRONFORGE),
            (ORC, 990.0, AT_UNDERCITY),
        ):
            with self.subTest(race=race):
                member = seats.seat(race=race, map_id=0, x=x, y=0.0)
                (out,), _ = self.relieve(member, seatbags.Memo())
                self.assertEqual(out.banker.spawn, banker)
                self.assertTrue(
                    guildjobs._seat_bank_step(out, FAR).walk.command.startswith(
                        "walk-to-spawn creature:%d" % banker
                    )
                )

    def test_with_none_left_it_is_not_sent_and_that_is_said_once_a_plan(self):
        member = seats.seat(race=HUMAN, map_id=0, x=10.0, y=0.0)
        memo = seatbags.Memo()
        (out,), lines = self.relieve(member, memo, cap=500)
        self.assertIsNone(out.banker)
        self.assertIsNone(guildjobs._seat_bank_step(out, 500))
        self.assertEqual(sum("is not sent" in line for line in lines), 1)
        # The next pass keeps the plan, so it does not say it again.
        (out,), lines = self.relieve(member, memo, now=60.0, cap=500)
        self.assertIsNone(out.banker)
        self.assertEqual(lines, ())


class TheVendorsOfAnErrand(World):
    def test_a_bag_vendor_of_the_other_side_is_left_out(self):
        for race, sold_at in (
            (HUMAN, {AT_IRONFORGE, AT_BOOTY_BAY}),
            (ORC, {AT_UNDERCITY, AT_BOOTY_BAY}),
        ):
            with self.subTest(race=race):
                here = bag_pressure.standing_from_rows(
                    [
                        {
                            "name": "Mirra",
                            "race": race,
                            "map_id": 0,
                            "pos_x": 0.0,
                            "pos_y": 0.0,
                        }
                    ]
                )["Mirra"]
                rows = bridge._fetch_bag_vendors(here, FAR)
                self.assertEqual({r["entry"] for r in rows}, sold_at)

    def test_a_guild_member_carries_its_own_race_to_the_read(self):
        here = SimpleNamespace(map_id=0, x=0.0, y=0.0, race=HUMAN)
        self.assertNotIn(
            AT_UNDERCITY, {r["entry"] for r in bridge._fetch_bag_vendors(here, FAR)}
        )

    def test_the_reagent_vendors_kept_are_the_nearest_the_leader_may_use(self):
        # More vendors of the other side, all nearer, than the shortlist holds.
        for n in range(craft_supply.SHORTLIST + 2):
            self.creature(10 + n, UNDERCITY, 1.0 + n)
        spot = {"map_id": 0, "pos_x": 0.0, "pos_y": 0.0, "race": HUMAN}
        found = bridge._fetch_reagent_vendors(spot, [SOUP])
        self.assertEqual([v.entry for v in found[SOUP]], [AT_IRONFORGE, AT_BOOTY_BAY])

    def test_the_position_read_brings_the_leaders_race(self):
        self.db.execute(
            "CREATE TABLE overseer_snapshot (name, race, map_id, instance_id, "
            "zone_id, pos_x, pos_y, pos_z, updated_at)"
        )
        self.db.execute(
            "INSERT INTO overseer_snapshot VALUES ('Mirra', 1, 0, 0, 12, 0, 0, 0, 1)"
        )
        now = " AND updated_at > NOW() - INTERVAL 60 SECOND"
        self.assertIn(now, bridge._FAMILY_POSITION_SQL)
        with mock.patch.object(
            bridge, "_FAMILY_POSITION_SQL", bridge._FAMILY_POSITION_SQL.replace(now, "")
        ):
            self.assertEqual(bridge._fetch_positions(["Mirra"])["Mirra"]["race"], HUMAN)


class TheOneTest(unittest.TestCase):
    def test_which_side_may_use_a_counter(self):
        for enemy_group, race, may in (
            (2, HUMAN, False),
            (2, ORC, True),
            (4, HUMAN, True),
            (4, ORC, False),
            (0, HUMAN, True),
            (0, ORC, True),
            (None, HUMAN, True),
            # Hostile to every player (the FactionGroup bit 1).
            (1, HUMAN, False),
            # A race nobody read has no side, and refuses only that.
            (2, 0, True),
        ):
            with self.subTest(enemy_group=enemy_group, race=race):
                self.assertIs(situation.deals_with(enemy_group, race), may)


class NoReadForgetsTheSide(unittest.TestCase):
    """A bridge query that finds creatures by the service they offer reads whose
    they are, or says here why it chooses nobody to walk to."""

    CHOOSES_NOBODY = {
        "_NEAREST_VENDOR_READING_SQL": "the vendor a seller already stands at",
        "_TOWN_COUNTERS_SQL": "the counters a member already stands at",
        "_NEAREST_COUNTER_SQL": "yards for a town stop; the module picks the counter",
        "_AUCTIONEER_MAPS_SQL": "which maps hold an auctioneer at all",
        "_FLIGHT_MASTER_SQL": "who stands at a taxi node; flightlearn picks the "
        "node off the client's own list for the member's side",
    }

    def test_every_service_read_carries_the_side_or_a_reason(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
            encoding="utf-8"
        )
        # Split once: ast.get_source_segment splits the whole file on each call.
        lines = text.splitlines()
        read = {}
        for node in ast.parse(text).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                sql = "\n".join(lines[node.lineno - 1 : node.end_lineno])
                if "npcflag &" in sql:
                    read[node.targets[0].id] = sql
        self.assertIn("_BANKER_SPAWNS_SQL", read)
        blind = {
            name
            for name, sql in read.items()
            if "ft.EnemyGroup" not in sql and "ct.faction AS faction" not in sql
        }
        self.assertEqual(blind, set(self.CHOOSES_NOBODY))


if __name__ == "__main__":
    unittest.main()
