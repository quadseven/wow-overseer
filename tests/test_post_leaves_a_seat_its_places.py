"""The mail round leaves a raid seat eight free places (#3731).

A raid seat sold its bags empty at a vendor and the next mail round filled them
again: any one free place was enough to take a parcel out. Names are invented.
"""

import asyncio
import unittest
from unittest import mock

import equipscore
import guildjobs
import guildpost
import raidsupply
from test_guildpost import letters, row
from test_guildsocial_bridge import bridge

DAY = 86400


def parcels(who, count, first=1, **over):
    over.setdefault("seconds_left", 20 * DAY)
    return [
        row(who, n, 100 + n, name="Thing %d" % n, **over)
        for n in range(first, first + count)
    ]


def taken(rows, free, **over):
    over.setdefault("seats", {"Ana"})
    plan, notes = guildpost.visits(
        letters(*rows), {"Ana", "Bo"}, free_slots=free, **over
    )
    return {v.receiver: [t.mail_id for t in v.takes] for v in plan}, notes


class TheRound(unittest.TestCase):
    def test_a_seat_takes_only_what_leaves_it_eight_places(self):
        for free, want in ((0, 0), (5, 0), (8, 0), (9, 1), (11, 3), (30, 6)):
            with self.subTest(free=free):
                plan, _ = taken(parcels("Ana", 7), {"Ana": free})
                self.assertEqual(len(plan.get("Ana", ())), want)

    def test_the_seat_that_waits_is_named_and_costs_no_walk(self):
        rows = parcels("Ana", 7) + parcels("Bo", 1, first=50)
        with mock.patch.object(guildpost, "WALKS_PER_PASS", 1):
            plan, notes = taken(rows, {"Ana": 5, "Bo": 1})
        self.assertEqual(plan, {"Bo": [50]})
        self.assertIn("Ana leaves 7 letter(s) and keeps its bag slots", notes)

    def test_everybody_else_takes_as_before(self):
        plan, _ = taken(parcels("Bo", 7), {"Bo": 3})
        self.assertEqual(plan, {"Bo": [1, 2, 3]})

    def test_what_it_waits_for_comes_first_into_any_free_place(self):
        plan, _ = taken(parcels("Ana", 5), {"Ana": 2}, needed={104, 105})
        self.assertEqual(plan, {"Ana": [4, 5]})
        plan, _ = taken(parcels("Ana", 5), {"Ana": 1}, needed={104, 105})
        self.assertEqual(plan, {"Ana": [4]})
        plan, _ = taken(parcels("Ana", 5), {"Ana": 10}, needed={105})
        self.assertEqual(plan, {"Ana": [5, 1]})

    def test_a_letter_that_runs_out_is_taken(self):
        rows = parcels("Ana", 1) + parcels("Ana", 1, first=2, seconds_left=3 * DAY)
        self.assertEqual(taken(rows, {"Ana": 4})[0], {"Ana": [2]})
        unread = parcels("Ana", 1, seconds_left=None)
        self.assertEqual(taken(unread, {"Ana": 4})[0], {})

    def test_gold_needs_no_place(self):
        gold = row("Ana", 9, 0, money=500, name=None, seconds_left=20 * DAY)
        plan, _ = taken(parcels("Ana", 2) + [gold], {"Ana": 0})
        self.assertEqual(plan, {"Ana": [9]})

    def test_a_box_near_the_games_limit_is_emptied_as_before(self):
        rows = parcels("Ana", guildpost.FULL_BOX)
        self.assertEqual(taken(rows, {"Ana": 2})[0], {"Ana": [1, 2]})
        plan, _ = taken(rows, {"Ana": 2}, needed={150})
        self.assertEqual(plan, {"Ana": [50, 1]})

    def test_what_it_waits_for_comes_before_what_runs_out(self):
        rows = parcels("Ana", 1, seconds_left=DAY) + parcels("Ana", 1, first=2)
        plan, _ = taken(rows, {"Ana": 1}, needed={102})
        self.assertEqual(plan, {"Ana": [2]})
        self.assertEqual(taken(rows[1:], {"Ana": 2})[0], {})

    def test_the_seat_sells_up_to_more_places_than_the_post_leaves(self):
        self.assertLess(guildpost.SEAT_KEEPS_FREE, guildjobs.SEAT_LOOP_FREE)


class WhoWalksFirst(unittest.TestCase):
    """One walk a pass here, so the plan names who goes first."""

    def first(self, rows, free, **over):
        with mock.patch.object(guildpost, "WALKS_PER_PASS", 1):
            plan, self.notes = taken(rows, free, **over)
        return list(plan)

    def test_a_seat_with_a_piece_to_put_on_goes_before_more_letters(self):
        rows = parcels("Ana", 1) + parcels("Bo", 20, first=50)
        free = {"Ana": 1, "Bo": 9}
        self.assertEqual(self.first(rows, free), ["Bo"])
        self.assertEqual(self.first(rows, free, needed={101}), ["Ana"])

    def test_without_a_free_place_it_keeps_its_turn_in_the_line(self):
        rows = parcels("Ana", 1) + parcels("Bo", 20, first=50)
        self.assertEqual(self.first(rows, {"Ana": 0, "Bo": 9}, needed={101}), ["Bo"])

    def test_a_box_near_the_games_limit_goes_before_it(self):
        rows = parcels("Ana", 1) + parcels("Bo", guildpost.FULL_BOX, first=50)
        self.assertEqual(self.first(rows, {"Ana": 1, "Bo": 9}, needed={101}), ["Bo"])

    def test_one_who_flies_takes_no_walk(self):
        rows = parcels("Ana", 1) + parcels("Bo", 20, first=50)
        free = {"Ana": 9, "Bo": 9}
        self.assertEqual(self.first(rows, free, flying={"Bo"}), ["Ana"])
        self.assertIn("Bo waits: on a flight path", self.notes)

    def test_the_pass_asks_who_flies(self):
        """The plan is handed the receivers read in the air."""
        this = mock.Mock(_post_held_until={}, _post_died={})
        this._claims.guild_busy.return_value = set()
        this._start_post_walks = mock.AsyncMock(return_value=[])
        rows = [dict(r, online=1) for r in parcels("Bo", 1)]
        fly = mock.AsyncMock(return_value={"Bo"})
        with (
            mock.patch.multiple(
                bridge,
                _fetch_guild_post=lambda names: rows,
                _fetch_guild_empty_post=lambda names: [],
                _fetch_free_slots=lambda names: {"Bo": 9},
                _sitting_out_to_walk=lambda names: set(),
                _names_flying=fly,
            ),
            self.assertLogs(bridge.log, "INFO"),
        ):
            asyncio.run(bridge.Bridge._guild_post_for(this, ["Zed"], {"Zed"}, 0.0))
        fly.assert_awaited_once_with(["Bo"])
        self.assertEqual(this._start_post_walks.await_args.args[0], [])


class WhatASeatWaitsFor(unittest.TestCase):
    """bridge._post_needed: read from the pieces, since no letter says it."""

    def needed(self, facts, gear=(), seats=("Ana",), free=None):
        self.asked = []

        def choose(wearer, worn, carried, book):
            """The best piece by item level, as the only slot there is."""
            self.asked.append((wearer.name, len(worn), len(carried)))
            best = max([*worn, *carried], key=lambda r: r["item_level"])
            return [mock.Mock(guid=best["item_guid"])] if best in carried else []

        ana = mock.Mock()
        ana.name = "Ana"
        with (
            mock.patch.object(bridge, "_fetch_epic_facts", return_value=facts) as read,
            mock.patch.object(bridge, "_fetch_mailed_gear", return_value=list(gear)),
            mock.patch.object(bridge, "_sale_wearers", return_value={"Ana": ana}),
            mock.patch.object(bridge, "_fetch_scored_gear", return_value=self.OWN),
            mock.patch.object(bridge, "_jev_item_book", return_value=None),
            mock.patch.object(equipscore, "choose", choose),
            mock.patch.object(
                equipscore,
                "drive_verdict",
                lambda row, *_a: (row.get("drive", equipscore.DRIVE_WEAR), ""),
            ),
        ):
            got = bridge._post_needed(
                letters(*parcels("Ana", 3), *parcels("Bo", 1, first=9)),
                frozenset(seats),
                {"Ana": 4} if free is None else free,
            )
        self.read = read
        return got

    OWN = (
        {"item_guid": 1, "holder": "Ana", "equipment_slot": 5, "item_level": 40},
        {"item_guid": 2, "holder": "Ana", "equipment_slot": None, "item_level": 50},
        {"item_guid": 3, "holder": "Bo", "equipment_slot": 5, "item_level": 99},
    )

    @staticmethod
    def piece(guid, level):
        return {"item_guid": guid, "equipment_slot": None, "item_level": level}

    @staticmethod
    def fact(guid, **over):
        return dict(
            {
                "item_guid": guid,
                "entry": 1,
                "item_class": 4,
                "subclass": 1,
                "quest_needed": 0,
            },
            **over,
        )

    def test_the_piece_it_puts_on_and_no_second_copy(self):
        facts = [self.fact(101), self.fact(102), self.fact(103)]
        gear = [self.piece(101, 60), self.piece(102, 60), self.piece(103, 45)]
        self.assertEqual(self.needed(facts, gear), {101})
        self.assertEqual(self.asked, [("Ana", 1, 4)])

    def test_no_piece_the_bot_itself_would_not_put_on(self):
        for said in (equipscore.DRIVE_KEEP, equipscore.DRIVE_UNDECIDED):
            with self.subTest(said):
                gear = [dict(self.piece(101, 60), drive=said)]
                self.assertEqual(self.needed([self.fact(101)], gear), frozenset())

    def test_no_piece_behind_a_better_one_in_the_bags(self):
        self.assertEqual(
            self.needed([self.fact(101)], [self.piece(101, 45)]), frozenset()
        )

    def test_a_quest_thing_raid_supplies_fire_gear_and_a_bag(self):
        fire = next(iter(raidsupply.FIRE_GEAR_BY_ENTRY))
        for more in (
            {"quest_needed": 1},
            {"entry": raidsupply.SUPPLIES[0].entry},
            {"entry": fire},
            {"item_class": 1, "subclass": 0},
        ):
            with self.subTest(more):
                self.assertEqual(self.needed([self.fact(103, **more)]), {103})
        self.assertEqual(self.needed([self.fact(103)]), frozenset())

    def test_only_the_letters_of_a_seat_with_a_free_place_are_read(self):
        self.needed([])
        self.assertEqual(self.read.call_args.args[0], [101, 102, 103])
        self.needed([], free={"Ana": 40})
        self.assertEqual(self.read.call_args.args[0], [101, 102, 103])
        self.needed([], free={"Ana": 0})
        self.read.assert_not_called()
        self.needed([], seats=())
        self.read.assert_not_called()

    def test_a_failed_read_leaves_the_parcels_in_the_box(self):
        with (
            mock.patch.object(bridge, "_fetch_epic_facts", side_effect=OSError("gone")),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            got = bridge._post_needed(
                letters(*parcels("Ana", 1)), frozenset({"Ana"}), {"Ana": 4}
            )
        self.assertEqual(got, frozenset())

    def test_the_read_of_mailed_gear_asks_the_letters_and_nothing_worn(self):
        sql = " ".join(bridge._MAILED_SCORED_GEAR_SQL.split())
        self.assertIn(
            "FROM mail_items mi JOIN characters c ON c.guid = mi.receiver", sql
        )
        self.assertIn("mi.item_guid IN (%s)", sql)
        self.assertNotIn("ci.", sql)
        self.assertNotIn("character_inventory", sql)

    def test_the_post_says_how_long_each_letter_stays(self):
        self.assertEqual(bridge._GUILD_POST_SQL.count("AS seconds_left"), 2)


if __name__ == "__main__":
    unittest.main()
