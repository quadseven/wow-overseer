"""A member that just died on ground shut to it is taken off it within a minute (#3844).

WHY THIS EXISTS. The zones a level 60 member keeps dying in are shut to it
(#4341), but the step out ran only at its guild's pass, behind every errand, and
never for a member whose hearthstone is bound in any shut zone, so members died
again and again in one zone with no hearth asked for in between.
"""

import pathlib
import sys
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    HERE = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(HERE))

    import guildjobs
    import guildlevel
    import wayout
    from test_guildlevel_open_quests import SILITHUS
    from test_idle_shut_zones import (
        CAP,
        ELWYNN,
        EPL,
        KALIMDOR,
        capped_member,
        leveling,
    )

BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")
NAME = "Pebble"
TANARIS = 440
GADGETZAN_INN = (-7158.96, -3841.61)
CENARION_INN = (-6867.0, 731.0)


def ask(member, *, avoided=(SILITHUS,), deaths=None, recent=()):
    return guildjobs.way_out(
        member,
        avoided,
        deaths if deaths is not None else {SILITHUS: 4},
        recent,
        leveling(),
        CAP,
    )


def pebble(**over):
    return capped_member(NAME, **over)


def bound(inn, zone, **over):
    return pebble(
        home_map=KALIMDOR, home_x=inn[0], home_y=inn[1], home_zone=zone, **over
    )


def hearth_row(age, status="error", reason="character is moving"):
    return guildjobs.Recent(NAME, "hearth", age, status, reason=reason)


def at_its_inn(**over):
    at = {"x": CENARION_INN[0], "y": CENARION_INN[1]}
    return bound(CENARION_INN, SILITHUS, **{**at, **over})


def walk_row(key, age, reason, status="error"):
    return guildjobs.Recent(
        NAME, guildlevel.ACTION, age, status, reason=reason, refusal=reason, spawn=key
    )


REALM_FULL = guildjobs.classquest.REALM_FULL_REASON
OTHER_SIDE = "the way to the spawn crosses the other side's ground"


class TheWalkAlone(unittest.TestCase):
    """The stone is spent, or lands the member where it stands (#3844)."""

    def test_a_spent_stone_bound_here_leaves_the_walk(self):
        step = ask(
            bound(CENARION_INN, SILITHUS), recent=(hearth_row(20, "applied", ""),)
        )
        self.assertEqual(guildlevel.ACTION, step.action)
        self.assertTrue(step.rows[0].command.startswith("walk-to-spawn creature:"))

    def test_not_inside_the_ten_minutes(self):
        self.assertIsNone(ask(at_its_inn(), recent=(hearth_row(9, "applied", ""),)))
        self.assertIsNone(ask(at_its_inn(), recent=(walk_row(1, 9, OTHER_SIDE),)))

    def test_a_hub_that_refused_is_passed_over(self):
        first = ask(at_its_inn())
        nxt = ask(at_its_inn(), recent=(walk_row(first.key, 11, OTHER_SIDE),))
        self.assertIsNotNone(nxt)
        self.assertNotEqual(first.key, nxt.key)

    def test_a_walk_that_started_is_not_doubled(self):
        self.assertIsNone(ask(at_its_inn(), recent=(walk_row(1, 12, "", "verifying"),)))

    def test_a_walk_refused_to_a_busy_member_is_asked_again_after_ten_minutes(self):
        # The worldserver holds a member still for minutes after a spirit healer,
        # and the walk on comes seconds after the hearth, inside that hold.
        for words in ("character is held by another verb", REALM_FULL):
            held = (hearth_row(10, "applied", ""), walk_row(1, 10, words))
            self.assertEqual(guildlevel.ACTION, ask(at_its_inn(), recent=held).action)
            self.assertIsNone(ask(at_its_inn(), recent=(walk_row(1, 9, words),)))

    def test_a_walk_that_killed_it_still_rests(self):
        died = (walk_row(1, 12, "died on the way to the spawn"),)
        self.assertIsNone(ask(at_its_inn(), recent=died))

    def test_a_spent_stone_bound_elsewhere_gets_no_walk(self):
        spent = (hearth_row(20, "applied", ""),)
        self.assertIsNone(ask(pebble(home_zone=ELWYNN), recent=spent))

    def test_where_no_hub_fits_it_walks_to_the_nearest_outgrown_one(self):
        # From the Plaguelands' own inn no other hub of its map fits the cap.
        hub = next(h for h in guildlevel.levelroute.HUBS if h.key == "plaguelands-a")
        where = {"map_id": hub.point[0], "zone_id": EPL, "x": hub.point[1] + 5.0}
        home = {"home_map": hub.point[0], "home_x": hub.point[1] + 5.0}
        m = pebble(**where, **home, y=hub.point[2], home_y=hub.point[2], home_zone=EPL)
        step = ask(m, avoided=(), deaths={EPL: 2})
        keys = {h.spawn: k for k, h in leveling().masters.items()}
        zone = next(
            h.zone_id for h in guildlevel.levelroute.HUBS if h.key == keys[step.key]
        )
        band = leveling().bands["alliance"][zone]
        self.assertNotEqual(EPL, zone)
        self.assertLess(band[1], guildlevel.LEVEL_CAP)

    def test_a_known_flight_point_comes_first_beside_a_flight_master(self):
        fit = guildlevel._Fit
        w = leveling()
        by_key = {h.key: h for h in guildlevel.levelroute.HUBS}
        near, known = by_key["winterspring-a"], by_key["tanaris-a"]
        fits = [
            fit((i,), h, w.bands["alliance"][h.zone_id], w.masters[h.key], None)
            for i, h in enumerate((near, known))
        ]
        m = at_its_inn(taxi_nodes=frozenset({known.node}))
        for beside, wanted in ((False, near), (True, known)):
            with (
                self.subTest(beside=beside),
                mock.patch.object(guildlevel, "_fitting", return_value=list(fits)),
                mock.patch.object(
                    guildjobs, "_beside_a_flight_master", return_value=beside
                ),
            ):
                self.assertEqual(w.masters[wanted.key].spawn, ask(m).key)

    def test_no_walk_names_booty_bay_for_the_alliance(self):
        gyll = leveling().masters["stranglethorn-a"].spawn
        hub = next(h for h in guildlevel.levelroute.HUBS if h.key == "duskwood")
        bands = leveling().bands["alliance"]
        for level in (38, guildlevel.LEVEL_CAP):
            args = (level, 1, 0, hub.zone_id, hub.point[1], hub.point[2])
            got = guildlevel.shelter(*args, bands, leveling().masters)
            self.assertNotEqual(gyll, got.master.spawn)
        fits = guildlevel._fitting(
            "alliance", 38, 0, hub.zone_id, bands, leveling().masters
        )
        self.assertTrue(fits)
        self.assertNotIn(gyll, [f.master.spawn for f in fits])

    def test_the_line_is_said_only_when_no_hub_is_left(self):
        def why(recent):
            return guildjobs.no_way_out(
                at_its_inn(), (SILITHUS,), {SILITHUS: 4}, recent, leveling()
            )

        self.assertEqual("", why(()))
        shut = tuple(walk_row(s, 11, OTHER_SIDE) for s in reachable())
        self.assertIn("no hub is left", why(shut))
        self.assertIsNone(ask(at_its_inn(), recent=shut))


def reachable():
    """Every hub's flight master the walk may go to, one refusal at a time."""
    found = []
    while True:
        rows = tuple(walk_row(s, 11, OTHER_SIDE) for s in found)
        step = ask(at_its_inn(), recent=rows)
        if step is None:
            return found
        found.append(step.key)


class TheStepOut(unittest.TestCase):
    def test_a_member_on_shut_ground_hearths_out(self):
        step = ask(pebble())
        self.assertEqual("hearth", step.action)
        self.assertEqual(("hearth", "use"), (step.rows[0].kind, step.rows[0].command))

    def test_off_shut_ground_nothing_is_asked(self):
        self.assertIsNone(ask(pebble(), avoided=(EPL,), deaths={SILITHUS: 1}))

    def test_the_line_says_how_often_it_died_there(self):
        self.assertIn("4 lone deaths there in a day", ask(pebble()).said)

    def test_a_dead_fighting_or_offline_member_is_not_asked(self):
        for over in ({"alive": False}, {"in_combat": True}, {"online": False}):
            with self.subTest(over=over):
                self.assertIsNone(ask(pebble(**over)))

    def test_a_member_of_a_group_is_left_to_its_group(self):
        self.assertIsNone(ask(pebble(grouped=True)))

    def test_a_member_under_the_cap_is_left_to_its_pass(self):
        self.assertIsNone(ask(pebble(level=guildlevel.LEVEL_CAP - 1)))

    def test_inside_an_instance_nothing_is_asked(self):
        self.assertIsNone(ask(pebble(map_id=429)))

    def test_no_second_ask_inside_ten_minutes(self):
        self.assertIsNone(ask(pebble(), recent=(hearth_row(9),)))

    def test_a_refused_ask_is_made_again_after_ten_minutes(self):
        self.assertIsNotNone(ask(pebble(), recent=(hearth_row(10),)))

    def test_a_spent_stone_waits_its_cooldown(self):
        used = hearth_row(30, status="applied", reason="")
        self.assertIsNone(ask(pebble(), recent=(used,)))


class TheStoneBoundOnShutGround(unittest.TestCase):
    AVOID = (SILITHUS, TANARIS)

    def test_the_zone_that_killed_it_less_takes_it(self):
        got = ask(
            bound(GADGETZAN_INN, TANARIS),
            avoided=self.AVOID,
            deaths={SILITHUS: 5, TANARIS: 2},
        )
        self.assertEqual("hearth", got.action)

    def test_the_zone_that_killed_it_as_often_or_more_does_not(self):
        for there in (5, 6):
            with self.subTest(there=there):
                got = ask(
                    bound(GADGETZAN_INN, TANARIS),
                    avoided=self.AVOID,
                    deaths={SILITHUS: 5, TANARIS: there},
                )
                self.assertIsNone(got)

    def test_bound_in_this_zone_it_hearths_only_to_walk_on(self):
        got = ask(bound(CENARION_INN, SILITHUS))
        self.assertEqual("hearth", got.action)
        self.assertGreater(len(got.rows), 1)
        self.assertTrue(got.rows[1].command.startswith("walk-to-spawn "))

    def test_bound_in_this_zone_with_no_walk_on_it_stays(self):
        member = bound(CENARION_INN, SILITHUS)
        got = guildjobs.way_out(member, (SILITHUS,), {SILITHUS: 4}, (), None, CAP)
        self.assertIsNone(got)

    def test_its_own_inns_zone_is_never_on_the_list_and_still_counts(self):
        # deathloop.idle_shut_zones, Guard 3: the member's inn zone is never shut.
        got = ask(bound(CENARION_INN, SILITHUS), avoided=(), deaths={SILITHUS: 2})
        self.assertEqual("hearth", got.action)
        self.assertGreater(len(got.rows), 1)

    def test_one_death_in_an_unlisted_zone_is_no_reason(self):
        got = ask(bound(CENARION_INN, SILITHUS), avoided=(), deaths={SILITHUS: 1})
        self.assertIsNone(got)

    def test_standing_at_its_inn_it_walks_and_does_not_hearth(self):
        step = ask(at_its_inn())
        self.assertEqual(["job"], [r.kind for r in step.rows])

    def test_an_open_home_is_used_as_before(self):
        self.assertEqual("hearth", ask(pebble(home_zone=ELWYNN)).action)


def row(name=NAME, zone=SILITHUS, deaths=3, newest=120, **over):
    base = dict(
        name=name, death_zone=zone, deaths=deaths, newest=newest, map_id=KALIMDOR,
        zone_id=SILITHUS, pos_x=1.0, pos_y=2.0, pos_z=3.0, health=900, in_combat=0,
        group_leader=0, has_corpse=0, home_map=0, home_zone=ELWYNN, home_x=4.0,
        home_y=5.0,
    )  # fmt: skip
    base.update(over)
    return base


class TheLook(unittest.TestCase):
    def test_the_rows_of_one_member_become_one_candidate(self):
        got = wayout.candidates([row(), row(zone=TANARIS, deaths=2, newest=9000)])
        self.assertEqual([NAME], list(got))
        self.assertEqual({SILITHUS: 3, TANARIS: 2}, got[NAME].deaths)

    def test_it_must_have_died_in_the_zone_it_stands_in_within_the_hour(self):
        self.assertEqual({}, wayout.candidates([row(newest=3601)]))
        self.assertEqual({}, wayout.candidates([row(zone=TANARIS)]))

    def test_the_live_fields_replace_the_passs_older_ones(self):
        seen = wayout.candidates([row()])[NAME]
        got = wayout.refreshed(pebble(in_combat=True, x=90.0, y=90.0), seen, alive=True)
        self.assertFalse(got.in_combat)
        self.assertEqual((1.0, 2.0, KALIMDOR), (got.x, got.y, got.map_id))
        self.assertEqual((0, 4.0, 5.0), (got.home_map, got.home_x, got.home_y))

    def test_the_read_counts_the_deaths_the_shut_rule_counts(self):
        # Alone, no job, no aim, on a continent, at the cap: both reads of the table.
        for word in ("grouped = 0", "job = ''", "travel_target = ''", "level >= %s"):
            with self.subTest(word=word):
                self.assertEqual(2, wayout.SQL.count(word))
        self.assertEqual(wayout.SQL.count("%s"), len(wayout.ARGS))

    def test_the_switch(self):
        self.assertTrue(wayout.enabled({}))
        self.assertFalse(wayout.enabled({"WAY_OUT": "off"}))


class TheBridgeRunsIt(unittest.TestCase):
    def test_the_image_carries_the_module(self):
        text = (HERE / "Dockerfile").read_text(encoding="utf-8")
        self.assertTrue(" wayout.py " in text)

    def test_the_look_is_a_pass_of_its_own(self):
        self.assertTrue('_Pass("_way_out_loop")' in BRIDGE)

    def test_the_guild_pass_leaves_its_members_for_the_look(self):
        body = BRIDGE.split("    async def _start_guild_job_pass(")[1]
        body = body.split("    def _log_class_ask_yields(")[0]
        self.assertTrue("self._way_out_keep(cohort, members, leveling_for_shut" in body)

    def test_a_member_with_no_shut_list_is_judged_too(self):
        body = BRIDGE.split("    async def _way_out_once(")[-1]
        body = body.split("    async def _way_out_loop(")[0]
        self.assertTrue("avoided.get(name, ())" in body)

    def test_nobody_on_a_walk_or_a_run_is_asked(self):
        body = BRIDGE.split("    async def _way_out_once(")[-1]
        body = body.split("    async def _way_out_loop(")[0]
        busy = body.find("self._claims.guild_busy(self)")
        starts = body.find("self._start_guild_job_steps(")
        self.assertTrue(0 < busy < starts)

    def test_the_busy_are_read_after_the_last_wait(self):
        body = BRIDGE.split("    async def _way_out_once(")[-1]
        body = body.split("    async def _way_out_loop(")[0]
        after = body[body.find("self._claims.guild_busy(self)") :]
        self.assertFalse("await " in after)


if __name__ == "__main__":
    unittest.main()
