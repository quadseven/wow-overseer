"""A quest whose objective the quester cannot reach by road is not stalled.

The questers dropped many quests as "its objectives did not move for 2 hours
of play" while every walk toward the quest's objective was refused before it
set out: the road crosses ground far above the walker's level, or the way
crosses the other side's ground. The quester never reached the objective, so
its counters could not move. Two paths ran the stall clock anyway:

  * the quest of the last move: each refused walk was a move for the quest,
    so every pass after it counted as play on the quest;
  * the zone's unhuntable quests: a refused spawn is left for
    classquest.SPAWN_REFUSED_MINUTES (two hours, the stall's own length), and
    once every spawn was left the quest read as one nobody can hunt.

A refused road says where the way is, for now (questers.left_spawns), not
that the quest is broken: like a quest waiting for the quester's levels, its
clock waits. A quest the quester reached and worked still stalls.

The quest, creature and spawn ids below are invented; the rows are shaped as
questers.catalogue and the command log read them, through test_questers.
"""

import unittest

import classquest
import questers
from test_questers import ELWYNN, WESTFALL, giver, mirra, quest, spawn, walk_row

QUEST = 90432
TARGET = 90115
SPAWNS = (94524, 94518, 94464)
TWO_HOURS_OF_PASSES = 13
LETHAL_ROAD = classquest.LETHAL_ROAD_REASON
ENEMY_GROUND = "the way to the spawn crosses the other side's ground"


def catalogue():
    row = quest(QUEST, ELWYNN, 9, kill=TARGET, count=6, title="Far Troggs")
    return questers.catalogue(
        [row],
        [
            giver(QUEST, "start", 98000, 9800, 0, 0),
            giver(QUEST, "end", 98000, 9800, 0, 0),
        ],
        [spawn(g, TARGET, 900.0 + 10 * i, 0.0, level=9) for i, g in enumerate(SPAWNS)],
        [],
        [{"quest": QUEST, "kind": "creature", "entry": 9800}],
        [{"quest": QUEST, "kind": "creature", "entry": 9800}],
    )


def holder(zone=ELWYNN):
    return mirra(
        level=12,
        zone_id=zone,
        quest_log={QUEST: questers.STATUS_INCOMPLETE},
        quest_progress={QUEST: 0},
        quest_objectives={QUEST: {TARGET: 0}},
    )


def walks(reason, spawns=SPAWNS, status="error"):
    """The quester's walk rows to the quest's spawns, newest first."""
    return questers.attempts(
        [walk_row(reason, 5 + i, spawn=g, status=status) for i, g in enumerate(spawns)]
    )


def hunt_row(age=3):
    return questers.Attempt(
        "Mirra",
        "hunt-spawn creature:%d count:6 max:480" % TARGET,
        "unchanged",
        age_minutes=age,
        hunt_entry=TARGET,
    )


def two_hours(member, tried, last_quest=QUEST):
    clock = questers.Clock()
    plan = None
    for i in range(TWO_HOURS_OF_PASSES):
        plan = questers.plan(
            catalogue(), member, clock, 600.0 * i, tried=tried, last_quest=last_quest
        )
    return plan


class ARefusedRoadIsNotAStall(unittest.TestCase):
    def test_last_moves_walk_refused_for_a_lethal_road_counts_no_play(self):
        # The quester stands in another zone and walks toward the quest.
        plan = two_hours(holder(zone=WESTFALL), walks(LETHAL_ROAD))
        self.assertEqual([b.quest for b in plan.broken], [])

    def test_last_moves_walk_refused_for_the_other_sides_ground_counts_no_play(self):
        plan = two_hours(holder(zone=WESTFALL), walks(ENEMY_GROUND))
        self.assertEqual([b.quest for b in plan.broken], [])

    def test_every_spawn_refused_for_the_road_does_not_make_the_quest_unhuntable(self):
        # In the quest's own zone, with no move for it: the zone's clock.
        plan = two_hours(holder(), walks(LETHAL_ROAD), last_quest=0)
        self.assertEqual([b.quest for b in plan.broken], [])

    def test_a_far_walk_wall_counts_no_play(self):
        wall = classquest.BOT_BUDGET_REASON
        plan = two_hours(holder(zone=WESTFALL), walks(wall, spawns=SPAWNS[:1]))
        self.assertEqual([b.quest for b in plan.broken], [])


class AWorkedQuestStillStalls(unittest.TestCase):
    def test_a_hunt_that_never_moves_the_objective_still_stalls(self):
        plan = two_hours(holder(), (hunt_row(),) + walks(LETHAL_ROAD))
        self.assertEqual(
            [(b.quest, b.reason) for b in plan.broken], [(QUEST, questers.STALLED)]
        )

    def test_a_walk_that_arrived_and_never_moved_the_objective_still_stalls(self):
        tried = walks("", spawns=SPAWNS[:1], status="applied")
        plan = two_hours(holder(zone=WESTFALL), tried)
        self.assertEqual(
            [(b.quest, b.reason) for b in plan.broken], [(QUEST, questers.STALLED)]
        )

    def test_a_walk_stopped_on_the_way_still_counts_as_work(self):
        # Short refusals say the walk went and did not get there this time.
        tried = walks("stopped getting nearer the spawn", spawns=SPAWNS[:1])
        plan = two_hours(holder(zone=WESTFALL), tried)
        self.assertEqual([b.quest for b in plan.broken], [QUEST])


class TheRule(unittest.TestCase):
    def test_route_refusals_are_the_lasting_spawn_refusals_but_gone(self):
        self.assertIn(LETHAL_ROAD, questers.ROUTE_REFUSALS)
        self.assertIn(ENEMY_GROUND, questers.ROUTE_REFUSALS)
        self.assertNotIn(questers.GONE, questers.ROUTE_REFUSALS)
        for short in classquest.SPAWN_SHORT_REFUSALS:
            self.assertNotIn(short, questers.ROUTE_REFUSALS)

    def test_only_the_newest_row_decides(self):
        tried = (hunt_row(age=1),) + walks(LETHAL_ROAD)
        self.assertFalse(questers.walk_refused("Mirra", tried))
        self.assertTrue(questers.walk_refused("Mirra", walks(LETHAL_ROAD)))
        self.assertFalse(questers.walk_refused("Grakk", walks(LETHAL_ROAD)))


if __name__ == "__main__":
    unittest.main()
