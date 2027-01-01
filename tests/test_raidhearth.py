"""A seat a raid has called uses its own stone when that saves it the sea.

The head stood on the other continent with a stone bound in a town near the
raid's door. The gathering waited for its walk to that door, which cannot begin
there, until its time was over.
"""

import asyncio
import time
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
    def run_pass(self, where, keyword="ubrs", left=()):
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
                _active_raid_phase=lambda head: "ASSEMBLE",
                _left_inside_of_forming_raid=lambda *asked: left,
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

    def test_whom_the_meeting_stone_calls_uses_no_stone_of_its_own(self):
        where, now = {"Head": FAR, "Healer": FAR}, time.monotonic()
        old = now - bridge._RAID_STONE_CALLED_SECONDS - 1
        home = [("Head", "raid-hearth")]
        for called, wrote in (
            ({"Fam": (frozenset({"Head"}), now)}, []),
            ({"Fam": (frozenset(), now)}, home),
            # Its head still counts as away, so the follower waits for it.
            ({"Fam": (frozenset({"Head", "Healer"}), now)}, []),
            ({"Other": (frozenset({"Head"}), now)}, home),
            ({"Fam": (frozenset({"Head"}), old)}, home),
        ):
            with (
                self.subTest(called),
                mock.patch.dict(bridge._RAID_STONE_CALLED, called, clear=True),
            ):
                self.assertEqual(self.run_pass(where), wrote)

    def test_only_the_called_seat_keeps_its_stone(self):
        where = {"Head": at(0, TOWN.x, TOWN.y), "Healer": FAR}
        now = time.monotonic()
        for called, wrote in (
            ("Head", [("Healer", "raid-hearth")]),
            ("Healer", []),
        ):
            with (
                self.subTest(called),
                mock.patch.dict(
                    bridge._RAID_STONE_CALLED, {"Fam": (frozenset({called}), now)}
                ),
                self.assertLogs(bridge.log, "INFO") as said,
            ):
                self.assertEqual(self.run_pass(where), wrote)
            self.assertEqual(
                "Healer (the_meeting_stone_calls_it)" in said.output[-1], not wrote
            )

    def test_who_keeps_the_raid_from_forming_goes_home_in_the_same_pass(self):
        there = {"Head": at(0, TOWN.x, TOWN.y), "Healer": at(0, TOWN.x, TOWN.y)}
        self.assertEqual(
            self.run_pass(there, left=("Guest",)), [("Guest", "raid-hearth")]
        )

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


class StuckRaidFamilyMemberRule3b(unittest.TestCase):
    """#2571 Rule 3b: a raid family member stuck on its walk to the raid door
    hearths once per order to its inn on the door's continent."""

    STUCK_SPOT = at(0, -7392.0, -863.0)
    DOOR_AIM = "at:0:-7518.0,-1239.0,287.0"
    OTHER_CONTINENT_BIND = situation.Point(1, 1600.0, -4400.0, 15.0)
    FARTHER_SAME_CONTINENT_BIND = situation.Point(0, -5000.0, -3500.0, 200.0)

    def test_unreachable_twice_hearths_once_even_when_near_door_or_bind_farther(self):
        state = rh.StuckOrderState()
        # Bind is farther from DOOR than STUCK_SPOT: still allowed on same continent.
        hunter = seat(
            "Hunter",
            where=self.STUCK_SPOT,
            bind=self.FARTHER_SAME_CONTINENT_BIND,
        )
        head = seat("Head", where=at(0, DOOR["x"], DOOR["y"]))
        members = [head, hunter]
        # 1st door aim -> released as empty (1st unreachable release): not yet stuck.
        go, notices = rh.plan_stuck(
            state,
            members,
            DOOR,
            HEAD,
            FOLLOWERS,
            aims={"Hunter": self.DOOR_AIM},
            now=0.0,
        )
        self.assertEqual((go, notices), ([], []))
        go, notices = rh.plan_stuck(
            state,
            members,
            DOOR,
            HEAD,
            FOLLOWERS,
            aims={"Hunter": ""},
            now=60.0,
        )
        self.assertEqual((go, notices), ([], []))
        # 2nd door aim -> released as empty (2nd unreachable release): hearths now!
        go, notices = rh.plan_stuck(
            state,
            members,
            DOOR,
            HEAD,
            FOLLOWERS,
            aims={"Hunter": self.DOOR_AIM},
            now=120.0,
        )
        self.assertEqual((go, notices), ([], []))
        go, notices = rh.plan_stuck(
            state,
            members,
            DOOR,
            HEAD,
            FOLLOWERS,
            aims={"Hunter": ""},
            now=180.0,
        )
        self.assertEqual(go, ["Hunter"])
        # Once per order: a third cycle does not hearth again.
        go2, notices2 = rh.plan_stuck(
            state,
            members,
            DOOR,
            HEAD,
            FOLLOWERS,
            aims={"Hunter": ""},
            now=900.0,
        )
        self.assertEqual((go2, notices2), ([], []))

    def test_no_30_yard_progress_in_10_minutes_hearths_once(self):
        state = rh.StuckOrderState()
        head = seat("Head", where=at(0, DOOR["x"], DOOR["y"]))
        # Starts ~397y from DOOR; drifts 10y (less than 30y) over 10 minutes.
        hunter0 = seat("Hunter", where=at(0, -7392.0, -863.0), bind=TOWN)
        hunter1 = seat("Hunter", where=at(0, -7392.0, -873.0), bind=TOWN)
        go, _ = rh.plan_stuck(state, [head, hunter0], DOOR, HEAD, FOLLOWERS, now=0.0)
        self.assertEqual(go, [])
        go, _ = rh.plan_stuck(state, [head, hunter1], DOOR, HEAD, FOLLOWERS, now=599.0)
        self.assertEqual(go, [])
        go, _ = rh.plan_stuck(state, [head, hunter1], DOOR, HEAD, FOLLOWERS, now=600.0)
        self.assertEqual(go, ["Hunter"])

    def test_30_yard_progress_resets_the_10_minute_clock(self):
        state = rh.StuckOrderState()
        head = seat("Head", where=at(0, DOOR["x"], DOOR["y"]))
        hunter0 = seat("Hunter", where=at(0, -7392.0, -863.0), bind=TOWN)
        hunter_closer = seat("Hunter", where=at(0, -7392.0, -903.0), bind=TOWN)
        rh.plan_stuck(state, [head, hunter0], DOOR, HEAD, FOLLOWERS, now=0.0)
        go, _ = rh.plan_stuck(
            state, [head, hunter_closer], DOOR, HEAD, FOLLOWERS, now=500.0
        )
        self.assertEqual(go, [])
        # 500s after progress (< 600s): still walking, not stuck.
        go, _ = rh.plan_stuck(
            state, [head, hunter_closer], DOOR, HEAD, FOLLOWERS, now=1000.0
        )
        self.assertEqual(go, [])
        # 600s after progress: now stuck.
        go, _ = rh.plan_stuck(
            state, [head, hunter_closer], DOOR, HEAD, FOLLOWERS, now=1100.0
        )
        self.assertEqual(go, ["Hunter"])

    def test_guards_combat_dead_instance_guild_seat_and_at_door(self):
        # Combat blocks hearth.
        state = rh.StuckOrderState()
        combat_spot = {**self.STUCK_SPOT, "in_combat": 1}
        hunter = seat("Hunter", where=combat_spot, bind=TOWN)
        rh.plan_stuck(state, [hunter], DOOR, HEAD, FOLLOWERS, now=0.0)
        go, notices = rh.plan_stuck(state, [hunter], DOOR, HEAD, FOLLOWERS, now=600.0)
        self.assertEqual(go, [])
        self.assertEqual(notices, [])
        # Dead blocks hearth.
        state_dead = rh.StuckOrderState()
        dead_hunter = seat("Hunter", where=self.STUCK_SPOT, bind=TOWN, alive=False)
        rh.plan_stuck(state_dead, [dead_hunter], DOOR, HEAD, FOLLOWERS, now=0.0)
        go, _ = rh.plan_stuck(
            state_dead, [dead_hunter], DOOR, HEAD, FOLLOWERS, now=600.0
        )
        self.assertEqual(go, [])
        # Non-family guild seat is untouched by Rule 3b.
        state_guild = rh.StuckOrderState()
        warlock = seat("Warlock", where=self.STUCK_SPOT, bind=TOWN)
        rh.plan_stuck(state_guild, [warlock], DOOR, HEAD, FOLLOWERS, now=0.0)
        go, _ = rh.plan_stuck(state_guild, [warlock], DOOR, HEAD, FOLLOWERS, now=600.0)
        self.assertEqual(go, [])
        # Already at door (<= 60y) is not stuck.
        state_door = rh.StuckOrderState()
        at_door = seat("Hunter", where=at(0, DOOR["x"] + 10.0, DOOR["y"]), bind=TOWN)
        rh.plan_stuck(state_door, [at_door], DOOR, HEAD, FOLLOWERS, now=0.0)
        go, _ = rh.plan_stuck(state_door, [at_door], DOOR, HEAD, FOLLOWERS, now=600.0)
        self.assertEqual(go, [])

    def test_cooldown_and_other_continent_bind_said_once_and_left_alone(self):
        for label, kwargs, expected_reason in (
            ("cooldown", {"cooldown": 300.0}, hearthcast.ON_COOLDOWN),
            (
                "other continent",
                {"bind": self.OTHER_CONTINENT_BIND},
                hearthcast.BOUND_ELSEWHERE,
            ),
        ):
            with self.subTest(label=label):
                state = rh.StuckOrderState()
                hunter = seat("Hunter", where=self.STUCK_SPOT, **kwargs)
                rh.plan_stuck(state, [hunter], DOOR, HEAD, FOLLOWERS, now=0.0)
                go1, notices1 = rh.plan_stuck(
                    state, [hunter], DOOR, HEAD, FOLLOWERS, now=600.0
                )
                self.assertEqual(go1, [])
                self.assertEqual(notices1, [("Hunter", expected_reason)])
                # Second cycle: silent, left alone.
                go2, notices2 = rh.plan_stuck(
                    state, [hunter], DOOR, HEAD, FOLLOWERS, now=660.0
                )
                self.assertEqual((go2, notices2), ([], []))

    def test_who_stands_while_nobody_walks_is_not_stuck(self):
        """A raid that could not form sent its seats away from the mountain:
        ten minutes in one place counted as stuck."""
        state = rh.StuckOrderState()
        hunter = seat("Hunter", where=self.STUCK_SPOT, bind=TOWN)

        def step(now, walks):
            return rh.plan_stuck(
                state, [hunter], DOOR, HEAD, FOLLOWERS, now=now, walks=walks
            )[0]

        self.assertEqual([step(t, False) for t in (0.0, 600.0, 7200.0)], [[]] * 3)
        # The walk begins: its ten minutes count from here.
        self.assertEqual([step(t, True) for t in (7260.0, 7859.0)], [[]] * 2)
        self.assertEqual(step(7860.0, True), ["Hunter"])

    def test_stone_stander_never_stuck_and_clock_restarts_when_let_go(self):
        """A family member standing at the meeting stone (or in _RAID_STONE_HELD)
        stays 20m with no hearth; 390y off on a ledge gets one hearth after 10m."""
        stone = {"map": 0, "x": -7625.35, "y": -1226.51}
        at_stone = at(0, -7620.0, -1225.0)
        on_ledge = at(0, -7392.0, -863.0)
        state = rh.StuckOrderState()
        stander = seat("Hunter", where=at_stone, bind=TOWN)
        # 20 minutes standing at the stone (101y from door, within 40y of stone): no hearth.
        for t in (0.0, 600.0, 1200.0):
            go, notices = rh.plan_stuck(
                state, [stander], DOOR, HEAD, FOLLOWERS, now=t, stone=stone
            )
            self.assertEqual((go, notices), ([], []))
        # Also protected by _RAID_STONE_HELD even if away from the stone while walking to it.
        ledge_stander = seat("Hunter", where=on_ledge, bind=TOWN)
        for t in (1260.0, 1860.0, 2460.0):
            go, _ = rh.plan_stuck(
                state,
                [ledge_stander],
                DOOR,
                HEAD,
                FOLLOWERS,
                now=t,
                stone=stone,
                stone_held={"Hunter"},
            )
            self.assertEqual(go, [])
        # Let go from stone_held on the ledge: clock starts NEW at t=2500 (not stuck at 2500 or 3099).
        go, _ = rh.plan_stuck(
            state, [ledge_stander], DOOR, HEAD, FOLLOWERS, now=2500.0, stone=stone
        )
        self.assertEqual(go, [])
        go, _ = rh.plan_stuck(
            state, [ledge_stander], DOOR, HEAD, FOLLOWERS, now=3099.0, stone=stone
        )
        self.assertEqual(go, [])
        # Full 10m later on the ledge (390y from door): one hearth.
        go, _ = rh.plan_stuck(
            state, [ledge_stander], DOOR, HEAD, FOLLOWERS, now=3100.0, stone=stone
        )
        self.assertEqual(go, ["Hunter"])

    def test_bridge_hearths_stuck_family_member_once_and_resets_on_new_order(self):
        phase = ["FORM"]
        owner = types.SimpleNamespace()
        names = frozenset({"Head", "Hunter"})
        where = {"Head": at(0, DOOR["x"], DOOR["y"]), "Hunter": self.STUCK_SPOT}
        wrote = []
        clock = [0.0]
        facts = types.SimpleNamespace(
            stones=names, cooldowns={}, alive=dict.fromkeys(names, True)
        )
        reads = {
            "binds": dict.fromkeys(names, TOWN),
            "hearthed": frozenset(),
            "aims": {"Hunter": self.DOOR_AIM},
        }
        raids = [{("Fam", "ubrs"): names}]
        with (
            mock.patch.multiple(
                bridge,
                _fetch_gathering_raids=lambda: raids[0],
                _fetch_positions=lambda asked: {n: where[n] for n in asked},
                _movement_reads=lambda asked: reads,
                _hearth_backed_off_names=lambda *a: set(),
                _fetch_raid_family=lambda family: ("Head", {"Hunter"}),
                _active_raid_phase=lambda head: phase[0],
                _left_inside_of_forming_raid=lambda *asked: (),
                _insert_hearth=lambda name, source: wrote.append((name, source)),
            ),
            mock.patch.object(bridge.hearthcast_data, "read_from", lambda *a: facts),
            mock.patch.object(bridge.time, "monotonic", lambda: clock[0]),
        ):
            # In FORM nobody walks to the door, so nobody is stuck.
            for now in (-1800.0, -600.0):
                clock[0] = now
                asyncio.run(bridge.Bridge._hearth_called_raid_seats(owner))
            phase[0], clock[0] = "ASSEMBLE", 0.0
            asyncio.run(bridge.Bridge._hearth_called_raid_seats(owner))
            self.assertEqual(wrote, [])
            # Stuck for ten minutes, but the meeting stone calls it: it stays.
            clock[0] = 600.0
            calls = {"Fam": (frozenset({"Hunter"}), 600.0)}
            with mock.patch.dict(bridge._RAID_STONE_CALLED, calls, clear=True):
                asyncio.run(bridge.Bridge._hearth_called_raid_seats(owner))
            self.assertEqual(wrote, [])
            asyncio.run(bridge.Bridge._hearth_called_raid_seats(owner))
            self.assertEqual(wrote, [("Hunter", "raid-hearth")])
            # Same order, 10 minutes later: does not hearth a second time.
            clock[0] = 1200.0
            asyncio.run(bridge.Bridge._hearth_called_raid_seats(owner))
            self.assertEqual(wrote, [("Hunter", "raid-hearth")])
            # Order ends -> state pruned.
            raids[0] = {}
            clock[0] = 1260.0
            asyncio.run(bridge.Bridge._hearth_called_raid_seats(owner))
            self.assertEqual(owner._raid_stuck_hearth, {})


if __name__ == "__main__":
    unittest.main()
