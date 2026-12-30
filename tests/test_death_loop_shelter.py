"""The last way off death ground: the nearest friendly hub that is not deadly.

A member that keeps dying in a zone hearths out, unless its hearthstone lands
it on such ground again, and then walks to a hub whose quests fit its level.
With no such hub it stayed, and died there all day.
"""

import dataclasses
import unittest

import guildjobs
import guildlevel
import guildroute
import levelroute
from test_death_loop_capped_bind_escape import NAME, at, hub, loop_of, of, world
from test_guildlevel_open_quests import SILITHUS

LEVEL = 43


def zones_that_fit(member):
    """Every zone the ordinary level walk could choose for the member: by its
    band, or by the quests still open for it there."""
    sides = world()
    bands = sides.bands[guildlevel.side_of(member.race)]
    opens = guildlevel.member_opens(sides, member.race, member.level, member.rewarded)
    return {
        z
        for z, band in bands.items()
        if guildlevel.fits(band, member.level)
        or guildlevel.fits(band, member.level, (opens or {}).get(z, 0))
    }


def plan(member, avoided, recent=()):
    return guildjobs.plan(
        [member],
        masters={"Cave": "Grug", "Bonkers": "Zug"},
        leveling=world(),
        cap=guildroute.FAR_WALK_YARDS,
        loops={NAME: loop_of()},
        recent=tuple(recent),
        avoided={NAME: tuple(avoided)},
    )


def walks(member, avoided, recent=()):
    return of(plan(member, avoided, recent), guildlevel.ACTION)


class TheShelter(unittest.TestCase):
    def setUp(self):
        self.member = at("silithus", level=LEVEL)
        self.closed = zones_that_fit(self.member) | {SILITHUS}

    def test_with_no_hub_to_level_at_it_walks_to_the_nearest_safe_one(self):
        """Un'Goro is nearer, and its quests start above the member's level."""
        steps = walks(self.member, self.closed)
        masters = world().masters
        self.assertEqual([s.key for s in steps], [masters["stonetalon-a"].spawn])
        self.assertIn("for shelter", steps[0].said)

    def test_a_shelter_it_keeps_dying_in_is_passed_over(self):
        first = walks(self.member, self.closed)[0].key
        zone = next(
            h.zone_id
            for h in levelroute.HUBS
            if h.key in world().masters and world().masters[h.key].spawn == first
        )
        after = walks(self.member, self.closed | {zone})
        self.assertNotIn(first, [s.key for s in after])

    def test_a_hub_whose_quests_fit_comes_first(self):
        steps = walks(self.member, [SILITHUS])
        self.assertEqual(len(steps), 1)
        self.assertNotIn("for shelter", steps[0].said)


class TheHearthIsAbroad(unittest.TestCase):
    """A raid seat's hearthstone bound off its raid's continent is never used,
    so on death ground the seat needs the walk as much as one bound there."""

    def setUp(self):
        home = hub("westfall")
        self.abroad = at(
            "silithus",
            level=LEVEL,
            home_map=home.point[0],
            home_x=home.point[1],
            home_y=home.point[2],
            home_zone=home.zone_id,
            raid_map=1,
        )
        self.closed = zones_that_fit(self.abroad) | {SILITHUS}
        self.assertNotIn(home.zone_id, self.closed)

    def test_it_walks_to_shelter(self):
        result = plan(self.abroad, self.closed)
        self.assertEqual(of(result, "hearth"), [])
        steps = of(result, guildlevel.ACTION)
        self.assertEqual(
            [s.key for s in steps], [world().masters["stonetalon-a"].spawn]
        )
        self.assertIn("for shelter", steps[0].said)

    def test_a_shelter_the_way_to_was_refused_is_passed_over(self):
        first = walks(self.abroad, self.closed)[0].key
        why = "the way to the spawn crosses the other side's ground"
        refused = guildjobs.Recent(
            NAME,
            guildlevel.ACTION,
            5,
            "error",
            reason=why,
            spawn=first,
        )
        after = walks(self.abroad, self.closed, [refused])
        self.assertEqual(len(after), 1)
        self.assertNotEqual(after[0].key, first)
        self.assertIn("for shelter", after[0].said)

    def test_a_walk_refused_because_it_was_dead_is_asked_again_soon(self):
        def refused(why, age):
            return guildjobs.Recent(
                NAME,
                guildlevel.ACTION,
                age,
                "error",
                refusal=why,
                retryable=True,
                reason=why,
            )

        soon = guildjobs.LEVEL_TRANSIENT_RETRY_MINUTES
        for why, age, walked in (
            ("character is dead", soon, 1),
            ("character is dead", soon - 1, 0),
            ("the nearest is beyond the cap", soon, 0),
        ):
            with self.subTest(why=why, age=age):
                after = walks(self.abroad, self.closed, [refused(why, age)])
                self.assertEqual(len(after), walked)

    def test_a_seat_of_no_raid_uses_its_hearth(self):
        free = dataclasses.replace(self.abroad, raid_map=None)
        result = plan(free, self.closed)
        self.assertEqual(len(of(result, "hearth")), 1)
        self.assertEqual(of(result, guildlevel.ACTION), [])


class WhenThereIsNoNeed(unittest.TestCase):
    def test_a_member_with_a_safe_home_is_not_sheltered(self):
        home = hub("orgrimmar") if "orgrimmar" in world().masters else hub("westfall")
        safe = at(
            "silithus",
            level=LEVEL,
            home_map=home.point[0],
            home_x=home.point[1],
            home_y=home.point[2],
            home_zone=home.zone_id,
        )
        closed = (zones_that_fit(safe) | {SILITHUS}) - {home.zone_id}
        hearthed = guildjobs.Recent(NAME, "hearth", 5)
        self.assertEqual(walks(safe, closed, [hearthed]), [])

    def test_a_hub_it_has_outgrown_comes_before_a_nearer_one_of_its_level(self):
        """From Dustwallow Marsh, Feralas is nearer than the Crossroads, and
        its creatures are the member's own level."""
        sides = world()
        tauren, marsh = 6, 15
        choice = guildlevel.shelter(
            LEVEL,
            tauren,
            1,
            marsh,
            -4568.0,
            -3223.0,
            sides.bands[levelroute.HORDE],
            sides.masters,
            avoid=[marsh],
        )
        self.assertLess(choice.band[1], LEVEL)

    def test_a_hub_far_above_its_level_is_no_shelter(self):
        low = at("silithus", level=LEVEL)
        team = guildlevel.side_of(low.race)
        sides = world()
        choice = guildlevel.shelter(
            1,
            low.race,
            low.map_id,
            low.zone_id,
            low.x,
            low.y,
            {z: (40, 60, 9) for z in sides.bands[team]},
            sides.masters,
        )
        self.assertIsNone(choice)


if __name__ == "__main__":
    unittest.main()
