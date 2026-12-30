"""A member that hearthed out of a death loop and was not walked on is walked on (#1882).

WHY THIS EXISTS. The hearth step of a death loop (guildjobs.death_loop_hearth)
writes the walk on to a hub of another zone in the same instant as the hearth,
and the hearth holds the member until it lands. Read on the dev realm on
2026-11-08: of 39 level walks written within five minutes of a hearth row, 33
were refused "character is held by another verb" and 6 started. Nothing asked
again: the member stood at its home out of the loop's zone, the loop rung
returned None, and its own wandering took it back into the zone it had left.
"""

import dataclasses
import json
import unittest

import classquest
import deathloop
import guildjobs
import guildlevel
import guildroute
import levelroute
from test_guildlevel_open_quests import (
    HILLSBRAD,
    QUESTS,
    SEARING,
    STRANGLETHORN,
    fact_rows,
    master_rows,
    member,
)

NAME = "Looper"
EASTERN_KINGDOMS = 0
# Goldshire's inn, in Elwynn Forest: far from every Hillsbrad hub.
GOLDSHIRE_INN = (-9459.0, 43.0)
ELWYNN = 12
CAP = guildroute.FAR_WALK_YARDS
# As in the game, Searing Gorge has quests up to the cap, so it is a second hub
# on this continent that fits a capped member, and Stranglethorn Vale a few.
CAP_QUESTS = QUESTS + [
    {
        "quest": 20000 + i,
        "zone": zone,
        "level": guildlevel.LEVEL_CAP,
        "min_level": guildlevel.LEVEL_CAP - 4,
        "races": 0,
        "classes": 0,
    }
    for i, zone in enumerate([SEARING] * 10 + [STRANGLETHORN] * guildlevel.MIN_OPEN)
]
OTHER_SIDE = "the way to the spawn crosses the other side's ground"


def loop_of(level=26):
    return deathloop.Loop(
        name=NAME,
        zone=HILLSBRAD,
        map_id=EASTERN_KINGDOMS,
        deaths=7,
        killer="Hillsbrad Farmer",
        level=level,
        first_age=3000,
        last_age=120,
    )


def world():
    return guildlevel.world(QUESTS, master_rows(), fact_rows=fact_rows())


def at_home(**over):
    """Hearthed home: standing in Goldshire, bound there, out of the loop zone."""
    base = dict(
        rewarded=frozenset(),
        home_map=EASTERN_KINGDOMS,
        home_x=GOLDSHIRE_INN[0],
        home_y=GOLDSHIRE_INN[1],
        home_zone=ELWYNN,
        x=GOLDSHIRE_INN[0],
        y=GOLDSHIRE_INN[1],
        zone_id=ELWYNN,
    )
    base.update(over)
    return member(NAME, **base)


def hearthed(age=3):
    return guildjobs.Recent(NAME, "hearth", age, "applied")


def refused_walk(age=3):
    return guildjobs.Recent(
        NAME,
        guildlevel.ACTION,
        age,
        "error",
        refusal="character is held by another verb",
        retryable=True,
        reason="character is held by another verb",
    )


def resume(m, recent):
    return guildjobs.death_loop_first(m, loop_of(), world(), recent, CAP)


class TheResumedWalk(unittest.TestCase):
    def test_a_landed_hearth_whose_walk_was_refused_is_walked_on_after_the_wait(self):
        # The refusal is a passing one: five minutes, then the walk again.
        found = resume(at_home(), (hearthed(8), refused_walk(8)))
        self.assertIsNotNone(found[0])
        step = found[0]
        self.assertEqual(step.action, guildlevel.ACTION)
        (walk,) = step.rows
        self.assertTrue(walk.command.startswith("walk-to-spawn creature:"), walk)
        self.assertEqual(walk.source, guildjobs.source_for(guildlevel.ACTION, NAME))
        self.assertIn("hearthed out of Hillsbrad Foothills", step.said)

    def test_the_walk_waits_out_the_refusal_it_just_had(self):
        self.assertEqual(resume(at_home(), (hearthed(3), refused_walk(3))), None)

    def test_a_walk_that_started_is_not_written_again(self):
        started = guildjobs.Recent(NAME, guildlevel.ACTION, 8, "applied")
        self.assertIsNone(resume(at_home(), (hearthed(9), started)))

    def test_no_recent_hearth_no_walk(self):
        self.assertIsNone(resume(at_home(), ()))
        old = guildjobs.Recent(NAME, "hearth", 200, "applied")
        self.assertIsNone(resume(at_home(), (old,)))

    def test_a_hearth_that_never_landed_is_not_resumed(self):
        failed = guildjobs.Recent(NAME, "hearth", 8, "error")
        self.assertIsNone(resume(at_home(), (failed,)))

    def test_a_member_still_in_the_loop_zone_is_left_to_the_loop_rungs(self):
        m = member(NAME, rewarded=frozenset())  # stands in Hillsbrad
        step = guildjobs.death_loop_resume(
            m, loop_of(), (hearthed(8), refused_walk(8)), world(), CAP
        )
        self.assertIsNone(step)

    def test_a_dead_member_is_walked_nowhere(self):
        m = at_home(alive=False)
        self.assertIsNone(resume(m, (hearthed(8), refused_walk(8))))

    def test_no_world_read_no_walk(self):
        self.assertIsNone(
            guildjobs.death_loop_resume(
                at_home(), loop_of(), (hearthed(8), refused_walk(8)), None, CAP
            )
        )


class TheCappedMembersWalk(unittest.TestCase):
    """A capped member's walk on comes from a second chooser when the ordinary
    one refuses (guildjobs._capped_hub_choice). It keeps the same zones out."""

    RECENT = (hearthed(8), refused_walk(8))

    def world(self):
        # Open quests unread, so the quest bands alone decide: the hubs below
        # the cap's own bands are the second chooser's.
        return guildlevel.world(CAP_QUESTS, master_rows())

    def hub_zone(self, leveling=None, avoided=(), recent=RECENT):
        """Zone of the hub the resumed walk goes to, or None."""
        spawn = self.hub(leveling, avoided, recent)
        if spawn is None:
            return None
        masters = (leveling or self.world()).masters
        (zone,) = {
            hub.zone_id
            for hub in levelroute.HUBS
            if hub.key in masters and masters[hub.key].spawn == spawn
        }
        return zone

    def hub(self, leveling=None, avoided=(), recent=RECENT):
        """Flight master the resumed walk goes to, or None."""
        level = guildlevel.LEVEL_CAP
        leveling = leveling or self.world()
        step = guildjobs.death_loop_resume(
            at_home(level=level),
            loop_of(level=level),
            recent,
            leveling,
            CAP,
            avoided_zones=avoided,
        )
        if step is None:
            return None
        self.assertEqual(step.action, guildlevel.ACTION)
        (walk,) = step.rows
        return int(walk.command.split()[1].split(":")[1])

    def test_it_is_walked_on_outside_the_loop_zone(self):
        self.assertNotIn(self.hub_zone(), (None, HILLSBRAD))

    def test_it_never_walks_to_a_zone_it_avoids(self):
        # Each zone it is walked to becomes one it avoids, until none is left.
        avoided = []
        while (zone := self.hub_zone(avoided=avoided)) is not None:
            self.assertNotIn(zone, [HILLSBRAD, *avoided])
            avoided.append(zone)
        self.assertGreater(len(avoided), 1)

    def test_it_never_walks_to_a_hub_with_roaming_elites(self):
        zones = []
        while True:
            roamers = {
                side: dict.fromkeys(zones, guildlevel.LEVEL_CAP + 3)
                for side in ("alliance", "horde")
            }
            zone = self.hub_zone(dataclasses.replace(self.world(), roamers=roamers))
            if zone is None:
                break
            self.assertNotIn(zone, [HILLSBRAD, *zones])
            zones.append(zone)
        self.assertGreater(len(zones), 1)

    def no_way(self, spawn, age, reason=OTHER_SIDE):
        return guildjobs.Recent(
            NAME,
            guildlevel.ACTION,
            age,
            "error",
            refusal=reason,
            retryable=reason != OTHER_SIDE,
            reason=reason,
            spawn=spawn,
        )

    def test_a_hub_the_server_refused_the_way_to_is_passed_over(self):
        # The next pass asks the next hub, until none is left.
        refused = []
        while True:
            recent = (hearthed(8), *(self.no_way(s, 3) for s in refused))
            spawn = self.hub(recent=recent)
            if spawn is None:
                break
            self.assertNotIn(spawn, refused)
            refused.append(spawn)
        self.assertGreater(len(refused), 1)

    def test_the_hub_after_a_refusal_needs_no_open_quests(self):
        # Quests are open in Stranglethorn Vale alone, and its way is refused.
        done = {q["quest"]: {"given": 0} for q in CAP_QUESTS}
        for q in CAP_QUESTS:
            if q["zone"] == STRANGLETHORN:
                del done[q["quest"]]
        leveling = guildlevel.world(
            CAP_QUESTS, master_rows(), fact_rows=fact_rows(done, CAP_QUESTS)
        )
        first = self.hub(leveling)
        self.assertEqual(first, leveling.masters["stranglethorn-a"].spawn)
        second = self.hub(leveling, recent=(hearthed(8), self.no_way(first, 3)))
        self.assertIsNotNone(second)
        self.assertNotEqual(second, first)

    def test_it_never_walks_to_a_hub_on_another_continent(self):
        leveling, avoided = self.world(), []
        maps = {m.spawn: m.map_id for m in leveling.masters.values()}
        while (spawn := self.hub(avoided=avoided)) is not None:
            self.assertEqual(maps[spawn], EASTERN_KINGDOMS)
            avoided.append(self.hub_zone(avoided=avoided))
        self.assertGreater(len(avoided), 1)

    def test_the_refusal_is_forgotten_after_its_hold(self):
        first = self.hub()
        old = self.no_way(first, classquest.SPAWN_REFUSED_MINUTES)
        self.assertEqual(self.hub(recent=(hearthed(8), old)), first)

    def test_a_walk_that_ended_in_a_death_still_rests(self):
        died = self.no_way(self.hub(), 8, classquest.DEATH_REASON)
        self.assertIsNone(self.hub(recent=(hearthed(8), died)))

    def test_a_refusal_about_the_member_leaves_the_hub(self):
        first = self.hub()
        busy = self.no_way(first, 8, "character is held by another verb")
        self.assertEqual(self.hub(recent=(hearthed(8), busy)), first)

    def test_the_other_hub_is_asked_at_once_and_the_refused_one_is_not(self):
        source = guildjobs.source_for(guildlevel.ACTION, NAME)
        rows = [
            {
                "command": "walk-to-spawn creature:573 max:20000",
                "status": "error",
                "result": json.dumps({"reason": OTHER_SIDE, "retryable": False}),
                "detail": OTHER_SIDE,
                "age_minutes": 5,
            }
        ]
        self.assertIsNotNone(guildjobs.retry_hold(source, rows[0]["command"], rows))
        other = "walk-to-spawn creature:574 max:20000"
        self.assertIsNone(guildjobs.retry_hold(source, other, rows))


if __name__ == "__main__":
    unittest.main()
