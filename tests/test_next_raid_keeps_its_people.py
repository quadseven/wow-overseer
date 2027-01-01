"""A raid that is next in its family's queue keeps its people (#2571).

The orders, families and members are invented.
"""

import time
import unittest
from unittest import mock

import familyseat
import guildjobs
import guildrun
import raidnext
import stonegather
from test_familyseat import GRUG_IDLE, ZUG_RUNNING, roster
from test_guildsocial_bridge import bridge

HOLD = 90 * 60  # the promise in seconds, not read from raidnext
OAKS = roster(("Oak", "Oak", "quest"), ("Ash", "Oak", "quest"), ("Elm", "Oak", "quest"))


def order(made=0, ended=None, keyword="ubrs", **facts):
    base = dict(id=9, family="Oak", position=1, status="queued", source="x")
    return dict(base, keyword=keyword, made_age=made, ended_age=ended, **facts)


def sat(name, keyword="ubrs", family="Oak"):
    # An old order's seats: guildrun.live_raid_seats calls them released.
    return dict(
        name=name,
        family=family,
        keyword=keyword,
        seat_age_seconds=9 * 3600,
        latest_phase="CLEAR",
        phase_age_seconds=9 * 3600,
    )


class WhenItHolds(unittest.TestCase):
    def held(self, *rows):
        return raidnext.holding(rows)

    def test_a_raid_that_is_first_and_waits(self):
        self.assertEqual(self.held(order()), {"Oak": "ubrs"})

    def test_not_while_another_order_runs(self):
        running = order(id=8, position=0, keyword="stratholme", status="active")
        self.assertEqual(self.held(running, order()), {})

    def test_not_behind_a_dungeon_that_waits_first(self):
        first = order(id=8, position=0, keyword="stratholme")
        self.assertEqual(self.held(first, order()), {})

    def test_not_for_a_dungeon_nor_once_it_started(self):
        self.assertEqual(self.held(order(keyword="stratholme")), {})
        self.assertEqual(self.held(order(status="active")), {})

    def test_it_begins_when_the_order_before_it_ends(self):
        self.assertEqual(self.held(order(made=20 * HOLD, ended=60)), {"Oak": "ubrs"})

    def test_it_ends_and_rests_as_long_and_holds_again(self):
        for age, holds in (
            (HOLD - 1, True),
            (HOLD, False),
            (2 * HOLD - 1, False),
            (2 * HOLD, True),
        ):
            with self.subTest(age=age):
                self.assertEqual(bool(self.held(order(made=age, ended=age + 5))), holds)

    def test_a_row_without_an_age_holds_nobody(self):
        self.assertEqual(self.held(order(made=None)), {})

    def test_one_family_does_not_hold_another(self):
        rows = (order(), order(family="Fir", keyword="stratholme"))
        self.assertEqual(self.held(*rows), {"Oak": "ubrs"})


class WhoItKeeps(unittest.TestCase):
    def test_the_seats_of_that_raid_only(self):
        rows = [sat("Yew"), sat("Bay", "moltencore"), sat("Fig", family="Fir")]
        self.assertEqual(raidnext.seats({"Oak": "ubrs"}, rows), {"Yew"})
        self.assertEqual(raidnext.seats({}, rows), frozenset())

    def test_the_ten_it_picked_stand_for_the_old_ones(self):
        rows, held = [sat("Yew"), sat("Fig", family="Fir")], {"Oak": "ubrs"}
        picked = {"Oak": ("ubrs", {"Rowan", "Sorb"}), "Fir": ("ubrs", {"Box"})}
        self.assertEqual(raidnext.seats(held, rows, picked), {"Rowan", "Sorb"})
        self.assertIn("Rowan, Sorb", raidnext.lines(held, rows, picked)[0])

    def test_a_ten_picked_for_another_raid_does_not_count(self):
        for picked in ({"Oak": ("moltencore", {"Rowan"})}, {"Oak": ("ubrs", ())}):
            with self.subTest(picked=picked):
                got = raidnext.seats({"Oak": "ubrs"}, [sat("Yew")], picked)
                self.assertEqual(got, {"Yew"})

    def test_no_member_of_the_family_is_lent(self):
        self.assertEqual(familyseat.lendable(OAKS, set()), {"Ash", "Elm"})
        self.assertEqual(familyseat.lendable(OAKS, set(), next_raids={"Oak"}), set())

    def test_the_other_family_still_lends(self):
        got = familyseat.lendable(
            GRUG_IDLE + ZUG_RUNNING + OAKS, set(), next_raids={"Oak"}
        )
        self.assertEqual(got, {"Ugga", "Og"})


class Cursor:
    """Answers the two reads of the hold; every other read is empty."""

    rowcount = 0

    def __init__(self, orders=(), fails=None):
        self.answers = {
            raidnext.ORDERS_SQL: list(orders),
            guildrun.SEATED_SQL: [sat("Yew"), sat("Bay", "moltencore")],
            familyseat.ROSTER_SQL: list(OAKS),
        }
        self.fails, self.found = fails, []

    def execute(self, sql, args=()):
        if sql == raidnext.ORDERS_SQL and self.fails:
            raise self.fails
        self.found = self.answers.get(sql, [])

    def fetchall(self):
        found, self.found = self.found, []
        return found

    def fetchone(self):
        return {}

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheBridge(unittest.TestCase):
    def setUp(self):
        said = mock.patch.dict(bridge._SAID, clear=True)
        said.start()
        self.addCleanup(said.stop)

    def facts(self, *orders, fails=None):
        cur = Cursor(orders, fails)
        with (
            mock.patch.object(bridge, "_connect", return_value=cur),
            mock.patch.dict(bridge._MC_PARKED, {7: "Oak"}, clear=True),
            mock.patch.object(bridge.familyseat, "enabled", return_value=True),
            mock.patch.object(bridge.guildpug, "enabled", return_value=False),
        ):
            return bridge._fetch_guild_social_facts(guildrun.limits({}))

    def test_the_seats_are_busy_and_the_family_is_not_lent(self):
        with self.assertLogs(bridge.log, "INFO") as said:
            facts = self.facts(order(id=100))
        self.assertIn("Yew", facts["busy"])
        self.assertIn("Yew", facts["seated"])
        self.assertNotIn("Bay", facts["busy"])
        self.assertEqual(facts["lendable"], set())
        self.assertIn("Oak's Upper Blackrock Spire is next", "\n".join(said.output))

    def test_with_no_raid_next_all_is_as_before(self):
        facts = self.facts(order(id=101, status="active"))
        self.assertNotIn("Yew", facts["busy"])
        self.assertEqual(facts["lendable"], {"Ash", "Elm"})

    def picks(self, waits="", age=0.0):
        """One pass of Oak's waiting order that picks Rowan and Sorb."""
        seats = [("Oak", "ubrs", n, 0, "dps", "melee") for n in ("Rowan", "Sorb")]
        then = time.monotonic() - age
        with (
            mock.patch.object(bridge, "_raid_muster_wait", return_value=""),
            mock.patch.object(bridge, "_raid_stone_wait", return_value=waits),
            mock.patch.object(bridge.time, "monotonic", return_value=then),
        ):
            bridge._raid_gather_wait(Cursor(), "ubrs", "Oak", ["Oak"], seats)

    def test_the_ten_a_waiting_order_picks_join_no_new_run(self):
        self.addCleanup(bridge._RAID_PICKED.clear)
        self.picks("waits for two at the stone")
        facts = self.facts(order(id=102))
        self.assertLessEqual({"Rowan", "Sorb"}, facts["busy"])
        self.assertNotIn("Yew", facts["busy"])

    def test_an_old_pick_and_one_of_a_started_order_are_forgotten(self):
        self.addCleanup(bridge._RAID_PICKED.clear)
        for facts_of_the_pick in (("waits", 900.0), ("",)):
            with self.subTest(facts_of_the_pick):
                self.picks(*facts_of_the_pick)
                facts = self.facts(order(id=103))
                self.assertNotIn("Rowan", facts["busy"])
                self.assertIn("Yew", facts["busy"])

    def test_a_parked_order_holds_nobody(self):
        facts = self.facts(order(id=7, keyword="moltencore"))
        self.assertNotIn("Bay", facts["busy"])
        self.assertEqual(facts["lendable"], {"Ash", "Elm"})

    def test_a_queue_that_cannot_be_read_holds_nobody(self):
        fails = bridge.pymysql.err.OperationalError(1146, "no table")
        with self.assertLogs(bridge.log, "WARNING"):
            facts = self.facts(fails=fails)
        self.assertEqual(facts["lendable"], {"Ash", "Elm"})


class ThePickDoesNotWander(unittest.TestCase):
    """The five beside the family stay from pass to pass."""

    STONE = guildjobs.Spot("gameobject", 700, 0, 0.0, 0.0, "Meeting Stone")

    def ten(self, places, walks=None):
        """Who sits, with the family Oak and what the last pass picked."""
        cur = mock.Mock()
        cur.fetchall.return_value = places
        rows = [{"name": p["name"]} for p in places]
        with (
            mock.patch.object(bridge, "_raid_stone", return_value=self.STONE),
            mock.patch.object(bridge, "_errand_names", return_value=set()),
            mock.patch.object(bridge, "_raid_flying", return_value=frozenset()),
            mock.patch.object(bridge, "_raid_stone_walks", return_value=walks or {}),
        ):
            got = bridge._with_raid_reach(cur, "ubrs", "Oak", rows)
        return [m["name"] for m in sorted(got, key=lambda m: m["reach"])]

    def setUp(self):
        self.addCleanup(bridge._RAID_PICKED.clear)
        now = time.monotonic()
        bridge._RAID_PICKED["Oak"] = ("ubrs", frozenset({"Rowan", "Sorb"}), now)

    def at(self, name, x, map_id=0, group=0):
        return dict(name=name, map_id=map_id, x=x, y=0.0, group_leader=group)

    def test_a_picked_seat_goes_before_a_nearer_one(self):
        places = [self.at("Box", 10.0), self.at("Rowan", 900.0)]
        self.assertEqual(self.ten(places), ["Rowan", "Box"])

    def test_one_in_a_group_or_over_the_sea_gives_its_place_up(self):
        for gone in (self.at("Rowan", 5.0, group=7), self.at("Rowan", 5.0, map_id=1)):
            with self.subTest(gone=gone):
                self.assertEqual(self.ten([self.at("Box", 10.0), gone])[0], "Box")

    def test_one_whose_walk_failed_on_the_road_goes_behind_the_free(self):
        places = [self.at("Rowan", 5.0), self.at("Box", 90.0), self.at("Sorb", 50.0)]
        walk = stonegather.Walk
        for ended, first in (
            (walk(300.0, False), "Sorb"),
            (walk(300.0, False, retryable_refusal=True), "Rowan"),
            (walk(1801.0, False), "Rowan"),
            (walk(300.0, True), "Rowan"),
        ):
            with self.subTest(ended=ended):
                order_of_seats = self.ten(places, {"Rowan": ended})
                self.assertEqual(order_of_seats[0], first)
        failed = self.ten(places, {"Rowan": walk(300.0, False)})
        self.assertEqual(failed, ["Sorb", "Box", "Rowan"])

    def test_a_pick_for_another_raid_keeps_no_seat(self):
        now = time.monotonic()
        bridge._RAID_PICKED["Oak"] = ("moltencore", frozenset({"Rowan"}), now)
        places = [self.at("Box", 10.0), self.at("Rowan", 900.0)]
        self.assertEqual(self.ten(places), ["Box", "Rowan"])


if __name__ == "__main__":
    unittest.main()
