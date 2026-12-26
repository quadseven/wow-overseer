"""Standing in a zone the deaths already avoid leaves it, listed loop or not.

WHY THIS EXISTS. A formed loop is one zone, and it drops off the quiet clock
while deathloop.avoided_zones keeps that zone, and every zone a rover's day
named (#4341), until a level gain or deathloop.AVOID_SECONDS (#2591). The
escape (death_loop_first) ran only while the member stood in the one listed
zone. A member standing in another avoided zone, or in an avoided zone after
the listing had gone quiet, was planned as usual and its own hunting stayed
on that ground.

The way out is the loop's own: hearth home, unless the stone would land in
any avoided zone, else the level walk to a hub of a zone that is not one of
them. A member standing in a zone the judgement does not avoid is left to
the ordinary pass.
"""

import unittest

import deathloop
import guildjobs
import guildlevel
import guildroute
from test_guildlevel_open_quests import (
    HILLSBRAD,
    QUESTS,
    SILITHUS,
    WETLANDS,
    fact_rows,
    level_steps,
    master_rows,
    member,
    spawn_of,
)

NAME = "Pebble"
CAP = guildroute.FAR_WALK_YARDS
EASTERN_KINGDOMS = 0
# Elwynn Forest, where Goldshire's inn is bound. Not a hub the level walk
# chooses for a member in the twenties, and not one of the avoided zones below.
ELWYNN = 12
# Goldshire's inn, in Elwynn Forest: a bind outside Wetlands and Hillsbrad.
GOLDSHIRE_INN = (-9459.0, 43.0)
# A point on no hub, so the row's own zone id is the home's zone.
OFF_HUB = (3000.0, 3000.0)


def leveling():
    return guildlevel.world(QUESTS, master_rows(), fact_rows=fact_rows())


def loop_of(zone=HILLSBRAD):
    return deathloop.Loop(
        name=NAME,
        zone=zone,
        map_id=EASTERN_KINGDOMS,
        deaths=7,
        killer="Hillsbrad Farmer",
        level=26,
        first_age=3000,
        last_age=120,
    )


def standing(zone, *, home_zone=ELWYNN, home=GOLDSHIRE_INN, **over):
    """A member in `zone` whose hearthstone is bound at `home`."""
    base = dict(
        zone_id=zone,
        map_id=EASTERN_KINGDOMS,
        x=0.0,
        y=0.0,
        rewarded=frozenset(),
        home_map=EASTERN_KINGDOMS,
        home_x=home[0],
        home_y=home[1],
        home_zone=home_zone,
    )
    base.update(over)
    return member(NAME, **base)


def plan(members, loops=None, avoided=None, recent=()):
    return guildjobs.plan(
        members,
        masters={"Cave": "Grug", "Bonkers": "Zug"},
        leveling=leveling(),
        cap=CAP,
        recent=recent,
        loops=loops or {},
        avoided=avoided,
    )


def escape(m, loop, avoided):
    return guildjobs.death_loop_first(
        m, loop, leveling(), (), CAP, avoided_zones=avoided
    )


class StandingInAnotherAvoidedZone(unittest.TestCase):
    def test_it_hearths_home_when_the_stone_lands_outside_the_avoided_zones(self):
        place = "Wetlands"
        found = escape(standing(WETLANDS), loop_of(), (WETLANDS,))
        self.assertIsNotNone(found)
        self.assertIsNotNone(found[0])
        self.assertEqual(found[0].action, "hearth")
        self.assertIn(place, found[0].said)
        self.assertNotIn("Hillsbrad", found[0].said)
        walks = [
            row.command
            for row in found[0].rows
            if row.command.startswith("walk-to-spawn ")
        ]
        self.assertEqual(len(walks), 1)
        self.assertNotIn("creature:%d" % spawn_of("wetlands"), walks[0])
        self.assertNotIn("creature:%d" % spawn_of("hillsbrad-a"), walks[0])

    def test_a_fight_does_not_stop_that_hearth(self):
        found = escape(standing(WETLANDS, in_combat=True), loop_of(), (WETLANDS,))
        self.assertIsNotNone(found)
        self.assertIsNotNone(found[0])
        self.assertEqual(found[0].action, "hearth")

    def test_a_stone_bound_in_the_avoided_zone_walks_instead(self):
        m = standing(WETLANDS, home_zone=WETLANDS, home=OFF_HUB)
        result = plan([m], loops={NAME: loop_of()}, avoided={NAME: {WETLANDS}})
        self.assertEqual([s.action for s in result.steps if s.action == "hearth"], [])
        steps = level_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertNotIn(steps[0].key, (spawn_of("wetlands"), spawn_of("hillsbrad-a")))
        self.assertIn("Wetlands", steps[0].said)

    def test_a_stone_bound_in_the_listed_loop_does_not_hearth_from_the_side_zone(self):
        m = standing(WETLANDS, home_zone=HILLSBRAD, home=OFF_HUB)
        result = plan(
            [m],
            loops={NAME: loop_of()},
            avoided={NAME: {WETLANDS, HILLSBRAD}},
        )
        self.assertEqual([s.action for s in result.steps if s.action == "hearth"], [])
        steps = level_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertNotIn(steps[0].key, (spawn_of("wetlands"), spawn_of("hillsbrad-a")))


class NoListedLoop(unittest.TestCase):
    def test_an_avoided_zone_still_hearths_after_the_listing_goes_quiet(self):
        result = plan([standing(WETLANDS)], avoided={NAME: {WETLANDS}})
        self.assertEqual([s.action for s in result.steps], ["hearth"])
        self.assertIn("Wetlands", result.steps[0].said)
        self.assertIn("walks on", result.steps[0].said)

    def test_an_unassigned_seat_gets_the_same_hearth(self):
        m = standing(WETLANDS, role=guildjobs.UNASSIGNED)
        result = plan([m], avoided={NAME: {WETLANDS}})
        self.assertEqual([s.action for s in result.steps], ["hearth"])

    def test_a_capped_member_bound_there_walks_to_another_zone(self):
        m = standing(
            SILITHUS,
            level=guildlevel.LEVEL_CAP,
            map_id=1,
            home_zone=SILITHUS,
            home=OFF_HUB,
        )
        result = plan([m], avoided={NAME: {SILITHUS}})
        self.assertEqual([s.action for s in result.steps if s.action == "hearth"], [])
        steps = level_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertNotIn(steps[0].key, (spawn_of("silithus"), spawn_of("silithus-a")))


class ASafeZoneIsLeftAlone(unittest.TestCase):
    def test_standing_outside_the_avoided_zones_is_not_an_escape(self):
        found = escape(standing(ELWYNN), loop_of(), (WETLANDS,))
        self.assertTrue(found is None or found[0] is None)

    def test_an_unassigned_seat_outside_them_gets_no_escape(self):
        m = standing(ELWYNN, role=guildjobs.UNASSIGNED)
        result = plan([m], avoided={NAME: {WETLANDS}})
        self.assertEqual([s.action for s in result.steps if s.action == "hearth"], [])

    def test_in_the_listed_zone_the_loop_gives_its_own_reason(self):
        loop = loop_of()
        found = escape(standing(HILLSBRAD), loop, (WETLANDS, HILLSBRAD))
        self.assertEqual(found[0].action, "hearth")
        self.assertIn(loop.reason(), found[0].said)

    def test_an_avoided_zone_inside_an_instance_does_not_take_the_pass(self):
        # Zul'Farrak's map. The listed loop still escapes its own zone; an
        # avoided zone alone must not hold a run for the rest of the day.
        found = escape(standing(WETLANDS, map_id=209), None, (WETLANDS,))
        self.assertIsNone(found)


if __name__ == "__main__":
    unittest.main()
