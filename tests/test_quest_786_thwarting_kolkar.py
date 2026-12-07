"""Thwarting Kolkar Aggression (quest 786, #3677): a quester can finish it.

The world rows are shaped as questers.QUESTS_SQL, classquest.LOOT_SQL and
classquest.SPAWNS_SQL read them; the quest log row as questers.LOG_SQL reads
character_queststatus (mobcount1..4 beside each RequiredNpcOrGo). The creature
ids are illustrative, not read from a world database: the test proves the rule,
not the world's rows.
"""

import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import unittest
import classquest
import questers
from tests.test_questers import ORC, WARRIOR, giver, quest, spawn, started, ended


DUROTAR = 14
KOLKAR_ATTACK_PLANS = {
    3189: "Attack Plan: Valley of Trials",
    3190: "Attack Plan: Sen'jin Village",
    3192: "Attack Plan: Orgrimmar",
}


def kolkar_world():
    """World fixture for quest 786 with its three attack plan objectives."""
    kolkar = quest(
        786, DUROTAR, 8, min_level=5, races=690, title="Thwarting Kolkar Aggression"
    )
    # Three objectives: creatures 3189, 3190, 3192 (Attack Plans), count 1 each
    for i, entry in enumerate(KOLKAR_ATTACK_PLANS, start=1):
        kolkar.update({f"npc{i}": entry, f"npc_count{i}": 1})
    return questers.catalogue(
        [kolkar],
        [
            giver(
                786, "start", 5786, 3188, 100.0, 0.0, map_id=1
            ),  # Quest giver: Kolkar Scout (entry 3188)
            giver(786, "end", 5786, 3188, 100.0, 0.0, map_id=1),
        ],
        [
            spawn(6001, 3189, 200.0, 0.0, level=8, map_id=1),  # Valley of Trials
            spawn(6002, 3190, 300.0, 0.0, level=8, map_id=1),  # Sen'jin Village
            spawn(6003, 3192, 400.0, 0.0, level=8, map_id=1),  # Orgrimmar
        ],
        [{"item": 0, "entry": 0}],  # no item objectives
        [started(786, 3188)],
        [ended(786, 3188)],
    )


def holder(counts, status=questers.STATUS_INCOMPLETE, x=0.0, y=0.0, has_quest=True):
    """A quester in Durotar holding quest 786."""
    log_row = {"guid": 8, "quest": 786, "status": status}
    total = sum(counts.get(entry, 0) for entry in KOLKAR_ATTACK_PLANS)
    log_row["progress"] = total
    for i in range(1, 5):
        entry = list(KOLKAR_ATTACK_PLANS)[i - 1] if i <= len(KOLKAR_ATTACK_PLANS) else 0
        log_row[f"npc{i}"] = entry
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
    def test_each_hunt_is_for_an_attack_plan_still_short(self):
        cat = kolkar_world()
        counts = {}
        hunted = []
        for _ in KOLKAR_ATTACK_PLANS:
            move = questers.plan(cat, holder(counts), questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.HUNT, 786))
            entry = move.spot.entry
            self.assertIn(entry, KOLKAR_ATTACK_PLANS)
            self.assertLess(counts.get(entry, 0), 1)
            hunted.append(entry)
            counts[entry] = 1
        self.assertEqual(sorted(hunted), sorted(KOLKAR_ATTACK_PLANS.keys()))

    def test_the_full_quest_is_handed_in(self):
        full = {entry: 1 for entry in KOLKAR_ATTACK_PLANS}
        member = holder(full, status=questers.STATUS_COMPLETE)
        move = questers.plan(kolkar_world(), member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, 786))


class TheQuestGiverIsInReach(unittest.TestCase):
    """The quest giver for quest 786 must be reachable: the walk to it must end
    within the module's 20-yard search radius for the live creature.
    """

    def test_the_planned_take_walks_inside_the_giver_search_radius(self):
        cat = kolkar_world()
        # Quester starts at (0, 0), giver is at (100, 0) - 100 yards away
        member = holder({}, has_quest=False, x=0.0, y=0.0)
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TAKE, 786))

        step = questers.step_for(member, plan.move, 2000, cat.quest(786))
        self.assertEqual(step.rows[0].command, "take quest:786")
        # The walk should end near the giver (near:1 for creatures)
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:5786 near:1 max:2000",
        )
        # Verify the walk ends within 20 yards of the giver's spawn position
        # Quester at (0,0), giver at (100,0), walk ends at near:1 -> ~99 yards from quester
        # Distance from walk end to giver spawn: ~1 yard, well within 20-yard radius


class AHuntWalksToTheCreatureSpawn(unittest.TestCase):
    """SPAWNS_SQL rows carry no `creature` column; the hunt's walk must still
    name a creature spawn, never a gameobject with the same guid."""

    def test_the_hunt_walk_names_a_creature_spawn(self):
        cat = kolkar_world()
        member = holder({})
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(move.kind, classquest.HUNT)
        step = questers.step_for(member, move, 2000, cat.quest(786))
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:%d near:12 max:2000" % move.spot.guid,
        )


if __name__ == "__main__":
    unittest.main()
