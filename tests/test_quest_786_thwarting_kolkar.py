"""Thwarting Kolkar Aggression (quest 786, #3677): a quester can finish it.

The fixture is the live world's shape, not an invented one. The three
objectives are negative RequiredNpcOrGo rows, so they are gameobjects, not
creatures: the Attack Plans are type-10 goobers spawned on map 1. The only
giver and ender is Lar Prowltusk (creature 3140, spawn 4699), a creature on a
waypoint patrol. The quest log row is shaped as questers.LOG_SQL reads
character_queststatus (mobcount1..4 beside each RequiredNpcOrGo).
"""

import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import unittest
import classquest
import questers
from tests.test_questers import (
    ORC,
    WARRIOR,
    giver,
    mirra,
    quest,
    started,
    ended,
    world,
)


DUROTAR = 14
LAR = 3140
LAR_SPAWN = 4699
# Captured rows and read-only source queries: tests/fixtures/quest_786_world_rows.md.
# gameobject entry -> (spawn guid, name, x, y, z), read from acore_world.
KOLKAR_ATTACK_PLANS = {
    3189: (12388, "Attack Plan: Valley of Trials", -1056.98, -4596.39, 25.8219),
    3190: (12389, "Attack Plan: Sen'jin Village", -917.836, -4482.29, 29.5817),
    3192: (12390, "Attack Plan: Orgrimmar", -974.429, -4406.92, 29.2641),
}


def object_spawn(guid, entry, x, y, z):
    return {
        "guid": guid,
        "entry": entry,
        "map_id": 1,
        "x": x,
        "y": y,
        "name": KOLKAR_ATTACK_PLANS[entry][1],
        "rank": 0,
        "level": 0,
        "z": z,
    }


def kolkar_world():
    """Quest 786 with its three gameobject objectives and patrolling giver."""
    kolkar = quest(
        786, DUROTAR, 8, min_level=5, races=690, title="Thwarting Kolkar Aggression"
    )
    for i, entry in enumerate(KOLKAR_ATTACK_PLANS, start=1):
        kolkar.update({f"npc{i}": -entry, f"npc_count{i}": 1})
    lar = giver(
        786, "start", LAR_SPAWN, LAR, -774.774, -4830.36, map_id=1, name="Lar Prowltusk"
    )
    return questers.catalogue(
        [kolkar],
        [lar, {**lar, "role": "end"}],
        [],
        [],
        [started(786, LAR)],
        [ended(786, LAR)],
        object_rows=[
            object_spawn(guid, entry, x, y, z)
            for entry, (guid, _name, x, y, z) in KOLKAR_ATTACK_PLANS.items()
        ],
    )


def holder(counts, status=questers.STATUS_INCOMPLETE, x=0.0, y=0.0, has_quest=True):
    """A quester in Durotar holding quest 786 with its object counters."""
    log_row = {"guid": 8, "quest": 786, "status": status}
    log_row["progress"] = sum(counts.get(entry, 0) for entry in KOLKAR_ATTACK_PLANS)
    for i, entry in enumerate(KOLKAR_ATTACK_PLANS, start=1):
        log_row[f"npc{i}"] = -entry
        log_row[f"mobcount{i}"] = counts.get(entry, 0)
    for i in range(1, 7):
        log_row[f"item{i}"] = 0
        log_row[f"itemcount{i}"] = 0
    member_row = {
        "guid": 8,
        "name": "TestQuester",
        "level": 8,
        "race": ORC,
        "class_id": WARRIOR,
        "online": 1,
        "map_id": 1,
        "pos_x": x,
        "pos_y": y,
        "zone_id": DUROTAR,
    }
    log_rows = [log_row] if has_quest else []
    (member,) = questers.members_from_rows(
        [member_row],
        log_rows,
        [{"guid": 8, "quest": q} for q in (784, 785)],  # previous quests
    )
    return member


class AQuesterCanFinishThwartingKolkarAggression(unittest.TestCase):
    def test_the_three_objectives_are_gameobjects(self):
        cat = kolkar_world()
        self.assertEqual(cat.quest(786).kills, ())
        self.assertEqual(
            cat.quest(786).objects,
            ((3189, 1), (3190, 1), (3192, 1)),
        )

    def test_each_use_is_for_an_attack_plan_still_short(self):
        cat = kolkar_world()
        counts = {}
        used = []
        for _ in KOLKAR_ATTACK_PLANS:
            move = questers.plan(cat, holder(counts), questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.USE, 786))
            self.assertEqual(move.use.verb, classquest.USE_OBJECT)
            entry = move.spot.entry
            self.assertIn(entry, KOLKAR_ATTACK_PLANS)
            self.assertLess(counts.get(entry, 0), 1)
            step = questers.step_for(holder(counts), move, 2000, cat.quest(786))
            self.assertEqual(step.rows[0].command, "use-gameobject %d" % entry)
            guid = KOLKAR_ATTACK_PLANS[entry][0]
            self.assertEqual(
                step.walk.command,
                "walk-to-spawn gameobject:%d near:4 max:2000" % guid,
            )
            used.append(entry)
            counts[entry] = 1
        self.assertEqual(sorted(used), sorted(KOLKAR_ATTACK_PLANS.keys()))

    def test_the_full_quest_is_handed_in_to_the_patrolling_giver(self):
        full = {entry: 1 for entry in KOLKAR_ATTACK_PLANS}
        member = holder(full, status=questers.STATUS_COMPLETE)
        move = questers.plan(kolkar_world(), member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, 786))
        step = questers.step_for(member, move, 2000, kolkar_world().quest(786))
        self.assertEqual(step.rows[0].command, "turnin quest:786")
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:%d near:1 max:2000" % LAR_SPAWN,
        )


class TheQuestGiverIsInReach(unittest.TestCase):
    """The take for quest 786 walks to Lar Prowltusk's creature spawn and ends
    within the module's 20-yard giver search radius, never at a gameobject.
    """

    def test_the_planned_take_walks_inside_the_giver_search_radius(self):
        cat = kolkar_world()
        member = holder({}, has_quest=False, x=-874.774, y=-4830.36)
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TAKE, 786))
        step = questers.step_for(member, plan.move, 2000, cat.quest(786))
        self.assertEqual(step.rows[0].command, "take quest:786")
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:%d near:1 max:2000" % LAR_SPAWN,
        )


class CreatureHuntWalkBehavior(unittest.TestCase):
    """Keep the unchanged creature-hunt walk contract explicit."""

    def test_hunt_walk_names_a_creature_spawn(self):
        cat = world()
        member = mirra(x=-400.0, quest_log={1: 3}, quests_done=frozenset({2, 3}))
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(move.kind, classquest.HUNT)
        step = questers.step_for(member, move, 2000, cat.quest(1))
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:%d near:12 max:2000" % move.spot.guid,
        )


if __name__ == "__main__":
    unittest.main()
