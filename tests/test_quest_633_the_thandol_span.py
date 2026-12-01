"""Quest 633 The Thandol Span needs a gameobject (Cache of Explosives, entry 2704).

The quester takes the quest but never works it: `_hunt()` only routed to
creature hunts, chests and crossings, not to a USE_OBJECT objective with item
0. A held quest with only a gameobject objective therefore stalled after two
hours of play. The questers now walk to the gameobject spawn and use it."""

import unittest

import classquest
import questers
from test_questers import WESTFALL, mirra, quest

WETLANDS = 11
CACHE_OF_EXPLOSIVES = 2704


def cache_spawn(guid=9901, entry=CACHE_OF_EXPLOSIVES, x=0.0, y=0.0, map_id=0):
    return {
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": "Cache of Explosives",
        "rank": 0,
        "level": 0,
        "z": 5.0,
    }


def thandol_span_world():
    thandol_span = quest(633, WETLANDS, 31, prev=632, kill=-CACHE_OF_EXPLOSIVES,
                         count=1, title="The Thandol Span")
    return questers.catalogue(
        [thandol_span],
        [giver(633, "start", 1001, 1, 0.0, 0.0),
         giver(633, "end", 1002, 1, 0.0, 0.0)],
        [],
        [],
        [{"quest": 633, "kind": "creature", "entry": 1}],
        [{"quest": 633, "kind": "creature", "entry": 1}],
        object_rows=[cache_spawn()],
    )


def giver(qid, role, guid, entry, x, y, map_id=0, name="Marshal"):
    return {
        "quest": qid,
        "role": role,
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": name,
    }


class TheCatalogueReadsTheGameobjectObjective(unittest.TestCase):
    def test_the_quest_has_a_use_object_use_at_the_cache(self):
        cat = thandol_span_world()
        quest633 = cat.quest(633)
        uses = [u for u in quest633.uses if u.verb == classquest.USE_OBJECT]
        self.assertEqual(len(uses), 1)
        use = uses[0]
        self.assertEqual(use.item, 0)
        self.assertEqual(use.count, 1)
        self.assertEqual(use.targets, (CACHE_OF_EXPLOSIVES,))
        self.assertEqual([s.guid for s in use.spots], [9901])

    def test_without_the_spawn_there_is_no_use(self):
        cat = questers.catalogue(
            [quest(633, WETLANDS, 31, prev=632, kill=-CACHE_OF_EXPLOSIVES,
                   count=1, title="The Thandol Span")],
            [giver(633, "start", 1001, 1, 0.0, 0.0),
             giver(633, "end", 1002, 1, 0.0, 0.0)],
            [], [], [], [],
        )
        self.assertEqual(cat.quest(633).uses, ())


class TheQuesterWorksTheGameobject(unittest.TestCase):
    def test_a_held_quest_with_only_a_gameobject_is_a_use_move(self):
        cat = thandol_span_world()
        member = mirra(level=31, zone_id=WETLANDS,
                       quest_log={633: questers.STATUS_INCOMPLETE},
                       quest_progress={633: 0},
                       quest_item_objectives={633: {CACHE_OF_EXPLOSIVES: 0}})
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.USE, 633))
        self.assertEqual(p.move.spot.guid, 9901)
        self.assertIsInstance(p.move.spot, questers.ObjectSpawn)
        self.assertIn("uses", p.move.said)
        self.assertNotIn("opens", p.move.said)

    def test_the_step_walks_to_the_cache_and_writes_the_use_row(self):
        cat = thandol_span_world()
        member = mirra(level=31, zone_id=WETLANDS,
                       quest_log={633: questers.STATUS_INCOMPLETE},
                       quest_progress={633: 0},
                       quest_item_objectives={633: {CACHE_OF_EXPLOSIVES: 0}})
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(633))
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows],
            [("quest", "use-gameobject %d" % CACHE_OF_EXPLOSIVES)],
        )
        self.assertTrue(
            step.walk.command.startswith("walk-to-spawn gameobject:9901 near:4")
        )

    def test_beside_the_cache_the_step_writes_the_row_with_no_walk(self):
        cat = thandol_span_world()
        member = mirra(level=31, zone_id=WETLANDS, x=0.0, y=0.0,
                       quest_log={633: questers.STATUS_INCOMPLETE},
                       quest_progress={633: 0},
                       quest_item_objectives={633: {CACHE_OF_EXPLOSIVES: 0}})
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(633))
        self.assertIsNone(step.walk)
        self.assertEqual(step.rows[0].command,
                         "use-gameobject %d" % CACHE_OF_EXPLOSIVES)

    def test_a_gameobject_on_another_map_is_not_walked_to(self):
        cat = thandol_span_world()
        far = mirra(level=31, zone_id=WETLANDS, map_id=1,
                    quest_log={633: questers.STATUS_INCOMPLETE},
                    quest_progress={633: 0},
                    quest_item_objectives={633: {CACHE_OF_EXPLOSIVES: 0}})
        self.assertIsNone(
            questers._nearest_gameobject_use(far, 633, cat.quest(633))
        )

    def test_an_already_counted_cache_is_left_alone(self):
        member = mirra(level=31, zone_id=WETLANDS,
                       quest_log={633: questers.STATUS_INCOMPLETE},
                       quest_progress={633: 1},
                       quest_item_objectives={633: {CACHE_OF_EXPLOSIVES: 1}})
        self.assertEqual(
            questers._nearest_gameobject_use(member, 633,
                                             thandol_span_world().quest(633)),
            None,
        )


class TheGameobjectQuestIsWorkedNotStalled(unittest.TestCase):
    def stall(self, cat):
        member = mirra(level=31, zone_id=WETLANDS,
                       quest_log={633: questers.STATUS_INCOMPLETE},
                       quest_progress={633: 0},
                       quest_item_objectives={633: {CACHE_OF_EXPLOSIVES: 0}})
        clock = questers.Clock()
        p = questers.plan(cat, member, clock, 0.0, last_quest=633)
        self.assertEqual(p.broken, ())
        for i in range(1, 14):
            p = questers.plan(cat, member, clock, 600.0 * i, last_quest=633)
        return p

    def test_a_gameobject_quest_that_has_a_spawn_is_not_unsourced(self):
        p = self.stall(thandol_span_world())
        self.assertEqual(p.broken, ())

    def test_a_gameobject_quest_without_a_spawn_says_unsourced(self):
        cat = questers.catalogue(
            [quest(633, WETLANDS, 31, prev=632, kill=-CACHE_OF_EXPLOSIVES,
                   count=1, title="The Thandol Span")],
            [giver(633, "start", 1001, 1, 0.0, 0.0),
             giver(633, "end", 1002, 1, 0.0, 0.0)],
            [], [], [], [],
        )
        p = self.stall(cat)
        self.assertEqual([b.quest for b in p.broken], [633])
        self.assertEqual(p.broken[0].reason, questers.STALLED_UNSOURCED)


if __name__ == "__main__":
    unittest.main()
