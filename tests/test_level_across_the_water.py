"""A level walk off Teldrassil takes the Rut'theran boat (#4556).

Pokka, read 2026-12-23 15:00Z: level 25 night elf hunter, map 1, zone 1657
(Darnassus), at 9593, 2509. The hearthstone is on the island too: map 1, zone
141, 10311, 832. The refused rows are the level walk
`walk-to-spawn creature:29234 max:20000`, source `guildjobs:level:Pokka`, at
11:12:27 and again at 14:38:11, reason classquest.ACROSS_WATER_REASON.

choose() treats Darnassus and a mainland Kalimdor hub as the same ground
(guildlevel.ground_of: Teldrassil is not a pocket), so the level step plans
the walk. The module refuses it. class_boat_step already rides
classquest.ISLAND_BOAT_STOP; the level step did not. The refusal is not a
spawn blacklist (it is outside classquest.SPAWN_REFUSALS and
guildjobs.JOB_WALK_WALLS), so after guildlevel.COOLDOWN_MINUTES the same
mainland master is chosen again.
"""

import unittest

import classquest
import guildjobs
import guildlevel
import guildroute
import levelroute

KALIMDOR = 1
NIGHT_ELF = 4
HUNTER = 3
DARNASSUS = 1657
TELDRASSIL = 141
DARKSHORE = 148
ASHENVALE = 331
POKKA_SPAWN = 29234
# The live gap between the two refused walks: 11:12:27 to 14:38:11.
REFUSED_AGE_MINUTES = 206
BOAT = "ride-to-stop map:1 x:6341.4 y:557.7"
WALK = "walk-to-spawn creature:%d max:%d" % (
    POKKA_SPAWN,
    int(guildroute.FAR_WALK_YARDS),
)


def quests_in(zone, low, high, start):
    return [
        {
            "quest": start + i,
            "zone": zone,
            "level": level,
            "min_level": max(level - 4, 1),
            "races": 0,
            "classes": 0,
        }
        for i, level in enumerate(range(low, high + 1))
    ]


def world():
    """Ashenvale fits a level 25; its flight master is the live spawn 29234."""
    point = levelroute.BY_KEY["ashenvale-a"].point
    master = {
        "guid": POKKA_SPAWN,
        "map_id": point[0],
        "x": point[1],
        "y": point[2],
        "name": "Astranaar flight master",
        "enemy_group": 0,
    }
    # 20 to 32 is the band the dev world gives Ashenvale (levelroute, 20-32).
    return guildlevel.world(quests_in(ASHENVALE, 20, 32, 9000), [master])


def pokka(**over):
    base = dict(
        name="Pokka",
        guild="Cave",
        role=guildjobs.RAIDER,
        level=25,
        class_id=HUNTER,
        race=NIGHT_ELF,
        online=True,
        alive=True,
        map_id=KALIMDOR,
        zone_id=DARNASSUS,
        x=9593.0,
        y=2509.0,
        home_map=KALIMDOR,
        home_zone=TELDRASSIL,
        home_x=10311.0,
        home_y=832.0,
        rewarded=None,
    )
    base.update(over)
    return guildjobs.Member(**base)


def refused_walk(age=REFUSED_AGE_MINUTES):
    return guildjobs.Recent(
        "Pokka",
        guildlevel.ACTION,
        age,
        status="error",
        refusal=classquest.ACROSS_WATER_REASON,
        reason=classquest.ACROSS_WATER_REASON,
        retryable=True,
        command=WALK,
        spawn=POKKA_SPAWN,
    )


def refused_boat(age):
    # The no-transport refusal in classquest.CROSS_WALLS.
    reason = (
        "no transport the module knows sails from this map to that map for this faction"
    )
    return guildjobs.Recent(
        "Pokka",
        guildlevel.CROSS_ACTION,
        age,
        status="error",
        refusal=reason,
        reason=reason,
        command=BOAT,
        dest=KALIMDOR,
    )


def level_row(member, recent=()):
    step, _said, _note = guildjobs.level_step(
        member, world(), recent, guildroute.FAR_WALK_YARDS
    )
    return step


class TheLevelBoat(unittest.TestCase):
    def test_level_only_member_holds_then_retries_the_boat_after_the_wall_expires(self):
        member = pokka()
        leveling = world()
        # The six-hour wall in classquest.CROSS_WALL_MINUTES covers 30 and 359
        # minutes. At 361 minutes the level-only planner can ask again.
        for age in (30, 359):
            with self.subTest(age=age):
                step, _, note = guildjobs.level_step(
                    member, leveling, (refused_boat(age),), guildroute.FAR_WALK_YARDS
                )
                self.assertIsNone(step)
                self.assertIn("across the water", note)
                self.assertIn("no boat step available", note)

        step, _, _ = guildjobs.level_step(
            member, leveling, (refused_boat(361),), guildroute.FAR_WALK_YARDS
        )
        self.assertIsNotNone(step)
        self.assertEqual(step.action, guildlevel.ACTION)
        self.assertIsNone(step.walk)
        self.assertEqual(
            [(row.command, row.source) for row in step.rows],
            [(BOAT, "guildjobs:level-cross:Pokka")],
        )

    def test_pokka_on_teldrassil_rides_the_ruttheran_boat(self):
        step = level_row(pokka())
        self.assertIsNotNone(step)
        self.assertEqual(step.action, guildlevel.ACTION)
        self.assertEqual(step.holder, "Pokka")
        self.assertEqual(step.goal, "the Rut'theran boat")
        row = step.rows[0]
        self.assertEqual(row.kind, "job")
        self.assertEqual(row.command, BOAT)
        self.assertEqual(
            row.source, guildjobs.source_for(guildlevel.CROSS_ACTION, "Pokka")
        )
        self.assertNotIn("walk-to-spawn", row.command)
        choice = guildlevel.choose(
            25,
            NIGHT_ELF,
            KALIMDOR,
            world().bands[levelroute.ALLIANCE],
            world().masters,
            zone_id=DARNASSUS,
        )
        self.assertEqual(choice.master.spawn, POKKA_SPAWN)

    def test_the_same_refusal_older_than_the_cooldown_still_takes_the_boat(self):
        # 206 minutes is past guildlevel.COOLDOWN_MINUTES (120). The refusal
        # is not a spawn hold, so the same mainland master is still the
        # choice, and the row is the boat rather than that walk again.
        self.assertGreater(REFUSED_AGE_MINUTES, guildlevel.COOLDOWN_MINUTES)
        step = level_row(pokka(), (refused_walk(),))
        self.assertIsNotNone(step)
        row = step.rows[0]
        self.assertEqual(row.command, BOAT)
        self.assertNotEqual(row.command, WALK)
        self.assertEqual(
            row.source, guildjobs.source_for(guildlevel.CROSS_ACTION, "Pokka")
        )
        choice = guildlevel.choose(
            25,
            NIGHT_ELF,
            KALIMDOR,
            world().bands[levelroute.ALLIANCE],
            world().masters,
            zone_id=DARNASSUS,
        )
        self.assertEqual(choice.master.spawn, POKKA_SPAWN)

    def test_a_mainland_member_still_walks_to_the_flight_master(self):
        # Auberdine is mainland Kalimdor. The same master is a walk.
        ashore = pokka(
            name="Ash",
            zone_id=DARKSHORE,
            x=6341.4,
            y=557.7,
            home_map=KALIMDOR,
            home_zone=DARKSHORE,
            home_x=6341.4,
            home_y=557.7,
        )
        step = level_row(ashore)
        self.assertIsNotNone(step)
        row = step.rows[0]
        self.assertEqual(row.command, WALK)
        self.assertEqual(row.source, guildjobs.source_for(guildlevel.ACTION, "Ash"))
