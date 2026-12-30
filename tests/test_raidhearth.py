"""A seat a raid has called uses its own stone when that saves it the sea.

The head stood on the other continent with a stone bound in a town near the
raid's door. The gathering waited for its walk to that door, which cannot begin
there, until its time was over.
"""

import asyncio
import types
import unittest
from unittest import mock

import guildrun
import hearthcast
import raidhearth as rh
import situation
from test_guildsocial_bridge import bridge

DOOR = {"map": 0, "x": -7518.0, "y": -1239.0}
TOWN = situation.Point(0, -6651.0, -2150.0, 244.0)
FAR = {"map_id": 1, "pos_x": -7059.0, "pos_y": 1297.0, "pos_z": 1.0}
HEAD, FOLLOWERS = "Head", {"Healer", "Hunter"}


def at(map_id, x, y):
    return {"map_id": map_id, "pos_x": x, "pos_y": y, "pos_z": 0.0}


def seat(name="Seat", where=FAR, bind=TOWN, stone=True, cooldown=0.0, alive=True):
    return hearthcast.Member(name, where, bind, stone, cooldown, alive)


class OneSeat(unittest.TestCase):
    def why(self, **facts):
        return rh.why_not(seat(**facts), DOOR)

    def test_over_the_sea_with_a_stone_bound_near_the_door(self):
        self.assertEqual(self.why(), "")

    def test_thousands_of_yards_away_on_the_doors_own_map(self):
        self.assertEqual(self.why(where=at(0, -12258.0, 137.0)), "")

    def test_a_walk_the_stone_does_not_save_enough_of(self):
        for where in (at(0, -7573.0, -1304.0), at(0, -7732.0, -1907.0)):
            self.assertEqual(self.why(where=where), rh.NEARER_ALREADY)

    def test_a_stone_bound_on_another_map_or_not_read(self):
        for bind in (situation.Point(1, 1.0, 1.0, 1.0), None):
            self.assertEqual(self.why(bind=bind), hearthcast.BOUND_ELSEWHERE)

    def test_a_seat_inside_an_instance_leaves_with_its_run(self):
        self.assertEqual(self.why(where=at(429, 0.0, 0.0)), rh.INSIDE)

    def test_nothing_is_cast_on_a_fact_that_was_not_read(self):
        self.assertEqual(self.why(where=None), hearthcast.NOT_IN_WORLD)
        self.assertEqual(self.why(stone=None), hearthcast.STONE_UNREAD)
        self.assertEqual(self.why(cooldown=None), hearthcast.COOLDOWN_UNREAD)
        self.assertEqual(self.why(alive=None), hearthcast.PULSE_UNREAD)

    def test_no_stone_a_cooldown_and_death(self):
        self.assertEqual(self.why(stone=False), hearthcast.NO_STONE)
        self.assertEqual(self.why(cooldown=60.0), hearthcast.ON_COOLDOWN)
        self.assertEqual(self.why(alive=False), hearthcast.DEAD)


class OneRaid(unittest.TestCase):
    def plan(self, *members, backed_off=()):
        return rh.plan(members, DOOR, HEAD, FOLLOWERS, backed_off)

    def test_the_head_goes_before_its_family_and_a_guild_seat_waits_for_nobody(self):
        go, held = self.plan(seat("Head"), seat("Healer"), seat("Warlock"))
        self.assertEqual(go, ["Head", "Warlock"])
        self.assertEqual(held, [("Healer", rh.HEAD_FIRST)])

    def test_the_family_follows_once_its_head_stands_on_the_doors_map(self):
        head = seat("Head", where=at(0, TOWN.x, TOWN.y))
        go, _held = self.plan(head, seat("Healer"), seat("Hunter"))
        self.assertEqual(go, ["Healer", "Hunter"])

    def test_a_head_that_was_not_read_holds_its_family(self):
        go, held = self.plan(seat("Head", where=None), seat("Healer"))
        self.assertEqual(go, [])
        self.assertIn(("Healer", rh.HEAD_FIRST), held)

    def test_nobody_read_moves_nobody(self):
        for nobody in ([], None):
            self.assertEqual(rh.plan(nobody, DOOR, HEAD, FOLLOWERS), ([], []))

    def test_a_refused_row_is_not_written_again_at_once(self):
        self.assertEqual(
            self.plan(seat("Head"), backed_off={"Head"}),
            ([], [("Head", rh.BACKING_OFF)]),
        )


def row(name, phase, minutes):
    return {
        "family": "Fam",
        "keyword": "ubrs",
        "name": name,
        "seat_age_seconds": minutes * 60,
        "latest_phase": phase,
        "phase_age_seconds": minutes * 60,
    }


class WhichRaids(unittest.TestCase):
    def test_only_a_raid_that_is_called_and_not_yet_inside(self):
        for phase in ("FORM", "ASSEMBLE", "RESTAGE"):
            self.assertEqual(
                guildrun.gathering_raids([row("Head", phase, 85)]),
                {("Fam", "ubrs"): frozenset({"Head"})},
            )
        for phase in ("ENTER", "HOLD", "CLEAR", "RECOVER", "IDLE", None):
            self.assertEqual(guildrun.gathering_raids([row("Head", phase, 5)]), {})
        self.assertEqual(guildrun.gathering_raids([row("Head", "ASSEMBLE", 181)]), {})


class TheBridge(unittest.TestCase):
    def run_pass(self, where, keyword="ubrs"):
        names = frozenset({"Head", "Healer"})
        wrote = []
        facts = types.SimpleNamespace(
            stones=names, cooldowns={}, alive=dict.fromkeys(names, True)
        )
        reads = {"binds": dict.fromkeys(names, TOWN), "hearthed": frozenset()}
        with (
            mock.patch.multiple(
                bridge,
                _fetch_gathering_raids=lambda: {("Fam", keyword): names},
                _fetch_positions=lambda asked: {n: where[n] for n in asked},
                _movement_reads=lambda asked: reads,
                _hearth_backed_off_names=lambda *a: set(),
                _fetch_raid_family=lambda family: ("Head", {"Healer"}),
                _insert_hearth=lambda name, source: wrote.append((name, source)),
            ),
            mock.patch.object(bridge.hearthcast_data, "read_from", lambda *a: facts),
        ):
            sent = asyncio.run(
                bridge.Bridge._hearth_called_raid_seats(types.SimpleNamespace())
            )
        self.assertEqual(sent, len(wrote))
        return wrote

    def test_the_head_first_and_then_the_family(self):
        """Pass after pass, each cast landing before the next: the head alone,
        then its follower, then nobody."""
        where = {"Head": FAR, "Healer": FAR}
        passes = []
        for _ in range(3):
            wrote = self.run_pass(where)
            passes.append(wrote)
            for name, _source in wrote:
                where[name] = at(0, TOWN.x, TOWN.y)
        self.assertEqual(
            passes, [[("Head", "raid-hearth")], [("Healer", "raid-hearth")], []]
        )

    def test_a_follower_waits_for_as_long_as_its_head_stays_away(self):
        stuck = {"Head": at(429, 0.0, 0.0), "Healer": FAR}
        self.assertEqual([self.run_pass(stuck) for _ in range(2)], [[], []])

    def test_a_raid_with_no_known_door_moves_nobody(self):
        self.assertEqual(self.run_pass({"Head": FAR, "Healer": FAR}, "nowhere"), [])

    def test_a_fault_is_said_and_neither_loop_nor_strand_hearth_ends(self):
        strand, wrote, turns = [], [], iter((False, False, True))

        async def ready():
            return None

        async def strand_pass():
            strand.append(1)

        def lost():
            raise bridge.pymysql.err.OperationalError(2006, "gone")

        owner = types.SimpleNamespace(
            wait_until_ready=ready,
            is_closed=lambda: next(turns),
            _hearth_stranded_followers=strand_pass,
            _rebind_at_the_inn=ready,
        )
        owner._hearth_called_raid_seats = types.MethodType(
            bridge.Bridge._hearth_called_raid_seats, owner
        )
        with (
            mock.patch.dict(bridge.os.environ, {"STRAND_CYCLE_SECONDS": "0"}),
            mock.patch.multiple(
                bridge,
                _fetch_gathering_raids=lost,
                _insert_hearth=lambda *row: wrote.append(row),
            ),
            self.assertLogs(bridge.log, "ERROR") as said,
        ):
            asyncio.run(bridge.Bridge._strand_hearth_loop(owner))
        self.assertEqual(len(strand), 2)
        self.assertEqual(wrote, [])
        self.assertEqual(len(said.output), 2)
        for line in said.output:
            self.assertIn("_hearth_called_raid_seats", line)
            self.assertIn("gone", line)


if __name__ == "__main__":
    unittest.main()
