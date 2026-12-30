"""A class crossing is not started when the walk to the port cannot fit in
the crossing clock (Fleshless, quest 8417).

The module's clock is CROSSING_BACKSTOP_SECONDS, 1800, and it starts when the
cross-to-map row is accepted, not when the walker reaches the pier. The walk
to the berth runs inside that job. Its allowance is the far-walk formula,
60 seconds plus yards at 3.5 a second, and that allowance's ceiling is the
same 1800. Half of the clock is left for the boat: the module calls the half
hour many boat periods, and there is no second constant for the half.

Fleshless stands in Thousand Needles, about 4871 yards from the nearest
Horde landing flight point (Ratchet, node 80). That walk is about 1452
seconds, under 1800, so a check against the whole clock would still start
the crossing, and each try holds one of the two boat places until it times
out. The way to the port's flight master is its own walk and does not take
a boat place. The landing in weaponskill.LANDINGS is the flight point, not
the berth.
"""

from __future__ import annotations

import unittest

import classquest
import guildjobs
import guildlevel
import weaponskill
from test_classquest import UNDEAD, book, who

NIGHT_ELF = 4

COMPLETE = classquest.STATUS_COMPLETE
# Half of mod_overseer.cpp CROSSING_BACKSTOP_SECONDS (1800). The far walk is
# MAIL_WALK_TIMEOUT_FLOOR_SECONDS plus yards over MAIL_WALK_PACE (60 + yards/3.5).
BUDGET = 900
FLOOR = 60
PACE = 3.5
RATCHET = 4242


def fleshless(**over):
    """An undead warrior in Thousand Needles, where Fleshless stands, with a
    finished class quest whose ender is on the Eastern Kingdoms."""
    base = dict(
        name="Fleshless",
        race=UNDEAD,
        level=60,
        map_id=1,
        x=-5759.0,
        y=-3525.0,
        zone_id=400,
        quest_log={1818: COMPLETE},
    )
    base.update(over)
    return who(**base)


def ratchet():
    return (
        (
            guildlevel.HubMaster(
                spawn=RATCHET,
                map_id=1,
                x=-894.59,
                y=-3773.01,
                name="Bragok",
            ),
            None,
        ),
    )


MASTER_ROW = {
    "guid": RATCHET,
    "map_id": 1,
    "x": -894.59,
    "y": -3773.01,
    "name": "Bragok",
    "enemy_group": 0,
}


def commands(step):
    if step is None:
        return []
    out = [r.command for r in step.rows]
    if step.walk is not None:
        out.insert(0, step.walk.command)
    return out


def sources(step):
    if step is None:
        return []
    rows = list(step.rows)
    if step.walk is not None:
        rows.insert(0, step.walk)
    return [r.source for r in rows]


class TheWalkToThePort(unittest.TestCase):
    def step(self, member, flights):
        return guildjobs.class_step(member, book(), [], 20000.0, flights=flights)

    def test_the_needles_are_past_the_budget_and_home_is_farther(self):
        yards = weaponskill.landing_yards("horde", 1, -5759.0, -3525.0)
        home = weaponskill.landing_yards("horde", 1, -7159.0, -3842.0)
        near = weaponskill.landing_yards("horde", 1, -282.0, -4164.0)
        self.assertGreater(yards, 4800)
        self.assertLess(yards, 5000)
        seconds = FLOOR + yards / PACE
        self.assertGreater(seconds, BUDGET)
        self.assertLess(seconds, 1800)
        self.assertGreater(home, yards)
        self.assertLess(FLOOR + near / PACE, BUDGET)
        node = min(
            weaponskill.LANDINGS[("horde", 1)],
            key=lambda p: (p[1] + 5759.0) ** 2 + (p[2] + 3525.0) ** 2,
        )[0]
        self.assertEqual(node, 80)

    def test_a_member_that_far_walks_to_the_flight_master_and_takes_no_boat(self):
        step, _doing, _note = self.step(fleshless(), ratchet())
        cmds = commands(step)
        self.assertTrue(cmds)
        self.assertTrue(cmds[0].startswith("walk-to-spawn creature:%d" % RATCHET))
        self.assertFalse(any(classquest.is_cross_row(c) for c in cmds))
        self.assertFalse(any("classquest-cross" in s for s in sources(step)))
        self.assertFalse(classquest.CrossSlots(free=2).rations(step))

    def test_with_no_flight_master_read_it_crosses_as_before(self):
        """An unread world is no reason to leave a finished quest lying."""
        step, _doing, _note = self.step(fleshless(), ())
        self.assertTrue(commands(step)[0].startswith("cross-to-map map:0"))

    def test_a_master_that_attacks_his_side_is_not_the_walk(self):
        # EnemyGroup 4 attacks the Horde (situation.HORDE_MASK).
        hostile = (
            (
                guildlevel.HubMaster(
                    spawn=9999, map_id=1, x=-894.59, y=-3773.01, name="Hostile"
                ),
                4,
            ),
        )
        step, doing, note = self.step(fleshless(), hostile)
        self.assertNotIn("9999", doing + note + " ".join(commands(step)))
        self.assertTrue(commands(step)[0].startswith("cross-to-map map:0"))

    def test_a_member_on_teldrassil_is_left_to_the_boat(self):
        """The module takes it off the island by boat and refuses the walk."""
        elf = fleshless(race=NIGHT_ELF, x=9947.0, y=2482.0, zone_id=1657)
        yards = weaponskill.landing_yards("alliance", 1, elf.x, elf.y)
        self.assertGreater(FLOOR + yards / PACE, BUDGET)
        _node, x, y = min(
            weaponskill.LANDINGS[("alliance", 1)],
            key=lambda p: (p[1] - elf.x) ** 2 + (p[2] - elf.y) ** 2,
        )
        there = guildlevel.HubMaster(spawn=77, map_id=1, x=x, y=y, name="Caylais")
        move = classquest.Move(
            kind=classquest.CROSS, quest=1818, said="", to_map=0, why="its class quest"
        )
        self.assertIsNone(
            guildjobs._pier_before_boat(
                elf, move, [], 20000.0, None, 0.0, None, None, ((there, None),)
            )
        )

    def test_a_seat_without_a_lineup_role_gets_the_walk_too(self):
        """The read reached the raid seats only: the others then stood still."""
        levels = guildlevel.world([], [MASTER_ROW])
        for role in (guildjobs.RAIDER, guildjobs.UNASSIGNED):
            with self.subTest(role=role):
                seat = fleshless(role=role)
                roster = role == guildjobs.RAIDER
                result = guildjobs.plan(
                    [seat] if roster else [],
                    classes=book(),
                    leveling=levels,
                    recent=[],
                    cap=20000.0,
                    masters={"Bonkers": "Zug"},
                    class_candidates=() if roster else [seat],
                )
                cmds = [c for step in result.steps for c in commands(step)]
                self.assertTrue(cmds, result.notes)
                self.assertIn("walk-to-spawn creature:%d" % RATCHET, cmds[0])

    def test_a_member_already_near_the_landing_still_crosses(self):
        near = fleshless(x=-282.0, y=-4164.0, zone_id=17)
        step, _doing, _note = self.step(near, ratchet())
        cmds = commands(step)
        self.assertTrue(cmds[0].startswith("cross-to-map map:0"))
        self.assertTrue(classquest.CrossSlots(free=2).rations(step))
        self.assertTrue(any("classquest-cross" in s for s in sources(step)))

    def test_the_world_keeps_a_flight_master_standing_at_a_landing(self):
        rows = [
            {
                "guid": RATCHET,
                "map_id": 1,
                "x": -894.0,
                "y": -3773.0,
                "name": "Bragok",
                "enemy_group": 0,
            },
            {
                "guid": 9999,
                "map_id": 1,
                "x": -894.0,
                "y": -3773.0,
                "name": "Hostile",
                "enemy_group": 4,
            },
        ]
        kept = guildlevel.flight_spawns(rows)
        spawns = {master.spawn for master, _enemy in kept}
        self.assertIn(RATCHET, spawns)
        world = guildlevel.world([], rows)
        self.assertEqual(
            {master.spawn for master, _enemy in world.flights},
            spawns,
        )


if __name__ == "__main__":
    unittest.main()
