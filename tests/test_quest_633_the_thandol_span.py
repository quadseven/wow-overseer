"""Quest 633's negative RequiredNpcOrGo objective is a gameobject use."""

import unittest

import classquest
import questers

WETLANDS = 11
CACHE_OF_EXPLOSIVES = 2704


def cache_spawn():
    """One quest-map row from classquest.OBJECT_SPAWNS_SQL."""
    return {
        "guid": 1,
        "entry": CACHE_OF_EXPLOSIVES,
        "map_id": 0,
        "x": 0.0,
        "y": 0.0,
        "name": "Cache of Explosives",
        "rank": 0,
        "level": 0,
        "z": 5.0,
    }


def thandol_span_world():
    """Build the quest and objective spawn named in the ticket's world rows."""
    row = {
        "id": 633,
        "title": "The Thandol Span",
        "sort": WETLANDS,
        "min_level": 28,
        "prev": 632,
        "npc1": -CACHE_OF_EXPLOSIVES,
        "npc_count1": 1,
    }
    book = classquest.build([row], [], [], [], object_rows=[cache_spawn()], every=True)
    facts = questers.Facts(
        zone=WETLANDS,
        level=31,
        home_map=0,
        prev=632,
        before=((632,),),
    )
    return questers.Catalogue(book, {633: facts}, {}, {})


def held_quester(objective_count=0, x=10.0):
    return questers.Member(
        name="Fixture Quester",
        level=31,
        race=1,
        class_id=5,
        map_id=0,
        x=x,
        y=0.0,
        zone_id=WETLANDS,
        online=True,
        quest_log={633: questers.STATUS_INCOMPLETE},
        quests_done=frozenset({632}),
        quest_progress={633: 0},
        quest_objectives={633: {CACHE_OF_EXPLOSIVES: objective_count}},
    )


class TheQuesterWorksTheGameobject(unittest.TestCase):
    def test_a_held_objective_routes_to_its_spawn_and_uses_it(self):
        cat = thandol_span_world()
        member = held_quester()
        move = questers._hunt(cat, member, set(), frozenset())

        self.assertEqual((move.kind, move.quest), (classquest.USE, 633))
        self.assertEqual(move.spot.guid, 1)
        self.assertIsInstance(move.spot, questers.ObjectSpawn)
        self.assertEqual(move.use.targets, (CACHE_OF_EXPLOSIVES,))

        step = questers.step_for(member, move, 0, cat.quest(633))
        self.assertEqual(step.rows[0].command, "use-gameobject 2704")
        self.assertTrue(
            step.walk.command.startswith("walk-to-spawn gameobject:1 near:4")
        )

    def test_an_already_counted_objective_is_not_used_again(self):
        quest = thandol_span_world().quest(633)
        self.assertIsNone(
            questers._nearest_gameobject_use(
                held_quester(objective_count=1), 633, quest
            )
        )

    def test_the_quest_log_reader_keeps_negative_objective_counters(self):
        self.assertIn("q.RequiredNpcOrGo1 AS npc1", questers.LOG_SQL)
        self.assertIn("s.mobcount1", questers.LOG_SQL)
        _logs, _progress, objectives, _items, _done = questers._logs_by_guid(
            [
                {
                    "guid": 1,
                    "quest": 633,
                    "status": questers.STATUS_INCOMPLETE,
                    "progress": 0,
                    "npc1": -CACHE_OF_EXPLOSIVES,
                    "mobcount1": 0,
                }
            ],
            [],
        )
        self.assertEqual(objectives[1][633], {CACHE_OF_EXPLOSIVES: 0})

    def test_a_stalled_hold_reopens_when_the_objective_can_be_used(self):
        retry = questers.stalled_holds_with_actionable_objectives(
            thandol_span_world(),
            held_quester(),
            {633: questers.STALLED},
        )
        self.assertEqual(retry, frozenset({633}))

    def test_a_gameobject_objective_is_workable_for_the_stall_clock(self):
        self.assertFalse(
            questers._unhuntable(thandol_span_world(), held_quester(), 633)
        )


if __name__ == "__main__":
    unittest.main()
