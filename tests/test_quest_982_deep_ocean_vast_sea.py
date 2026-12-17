"""Deep Ocean, Vast Sea (quest 982, Darkshore, level 17): Silver Dawning's
Lockbox (12191) and Mist Veil's Lockbox (12192) are looted from spawned
gameobjects 175165 and 175166.

The real quest_template row has every RequiredNpcOrGo at 0: the quest names no
gameobject objective. The quester still sources the items because
classquest._uses() reads chest_rows (questworld.OBJECT_LOOT_SQL: item ->
gameobject entry via gameobject_template.type=3 AND g.Data1=l.Entry) and
object_rows (spawns of those gameobjects), and turns each into a USE_OBJECT
use. With spawned gameobjects, the items are not unsourced: the quester can
walk to each node, use it, and hand the quest in.

The two-hour stall is one quester's attempt, not a blocker that the quest
cannot be finished.
"""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest, spawn

DARKSHORE = 148
DEEP_OCEAN = 982
LOCKBOX_1 = 12191
LOCKBOX_2 = 12192
NODE_1 = 175165
NODE_2 = 175166
GIVER = 6301

# Real world rows: acore_world.quest_template ID=982 has
# RequiredItemId1=12191, RequiredItemCount1=1, RequiredItemId2=12192,
# RequiredItemCount2=1, and all RequiredNpcOrGo* = 0.
# acore_world.gameobject_loot_template: entry=12600 item=12191, entry=12601
# item=12192. acore_world.gameobject_template: 175165 type=3 Data1=12600,
# 175166 type=3 Data1=12601. acore_world.gameobject: guid 48652/48653 on map 1
# at the Darkshore coordinates below (read from acore_world.gameobject).


def deep_ocean_world():
    row = quest(
        DEEP_OCEAN,
        DARKSHORE,
        17,
        min_level=13,
        title="Deep Ocean, Vast Sea",
    )
    row.update(
        item1=LOCKBOX_1,
        item_count1=1,
        item2=LOCKBOX_2,
        item_count2=1,
    )
    giver_rows = [
        giver(DEEP_OCEAN, "start", 9901, GIVER, 0, 0, map_id=1),
        giver(DEEP_OCEAN, "end", 9901, GIVER, 0, 0, map_id=1),
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [],  # no creature spawns
        [],  # no creature loot
        [{"quest": DEEP_OCEAN, "kind": "creature", "entry": GIVER}],
        [ended(DEEP_OCEAN, GIVER)],
        # chest_rows: questworld.OBJECT_LOOT_SQL rows. `entry` is the
        # gameobject entry (g.entry from the join), not the loot entry
        # (l.Entry = 12600/12601). The catalogue joins chests by gameobject
        # entry, so this matches what bridge.py reads.
        chest_rows=[
            {"item": LOCKBOX_1, "entry": NODE_1},
            {"item": LOCKBOX_2, "entry": NODE_2},
        ],
        object_rows=[
            spawn(
                48652,
                NODE_1,
                7075.84,
                437.263,
                map_id=1,
                name="Silver Dawning's Lockbox",
            ),
            spawn(
                48653, NODE_2, 7134.26, 345.874, map_id=1, name="Mist Veil's Lockbox"
            ),
        ],
    )


def holder(**kw):
    base = dict(
        name="Mirra",
        level=17,
        map_id=1,
        x=6535.77,
        y=445.551,
        zone_id=DARKSHORE,
        online=True,
        quest_log={DEEP_OCEAN: questers.STATUS_INCOMPLETE},
        quest_progress={DEEP_OCEAN: 0},
        quest_item_objectives={DEEP_OCEAN: {LOCKBOX_1: 0, LOCKBOX_2: 0}},
    )
    base.update(kw)
    return mirra(**base)


class DeepOceanVastSeaHasSpawnedSources(unittest.TestCase):
    def test_the_items_are_sourced_by_the_gameobjects(self):
        cat = deep_ocean_world()
        self.assertEqual(classquest.unsourced_items(cat.quest(DEEP_OCEAN)), ())

    def test_without_chests_the_items_are_unsourced(self):
        bare = questers.catalogue(
            [
                {
                    "id": DEEP_OCEAN,
                    "title": "Deep Ocean, Vast Sea",
                    "sort": DARKSHORE,
                    "zone": DARKSHORE,
                    "level": 17,
                    "min_level": 13,
                    "races": 0,
                    "classes": 0,
                    "prev_signed": 0,
                    "prev": 0,
                    "exclusive": 0,
                    "reward": 0,
                    "display": 0,
                    "grp": 0,
                    "item1": LOCKBOX_1,
                    "item_count1": 1,
                    "item2": LOCKBOX_2,
                    "item_count2": 1,
                }
            ],
            [giver(DEEP_OCEAN, "start", 9901, GIVER, 0, 0, map_id=1)],
            [],
            [],
            [{"quest": DEEP_OCEAN, "kind": "creature", "entry": GIVER}],
            [ended(DEEP_OCEAN, GIVER)],
        )
        unsourced = tuple(
            i for i, _n in classquest.unsourced_items(bare.quest(DEEP_OCEAN))
        )
        self.assertEqual(unsourced, (LOCKBOX_1, LOCKBOX_2))

    def test_a_fresh_quester_can_take_it(self):
        cat = deep_ocean_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, DEEP_OCEAN))

    def test_short_of_both_it_uses_the_nodes(self):
        cat = deep_ocean_world()
        plan = questers.plan(
            cat, holder(), questers.Clock(), 0.0, last_quest=DEEP_OCEAN
        )
        self.assertIsNotNone(plan)
        move = plan.move
        self.assertEqual(move.kind, classquest.USE)
        self.assertEqual(move.quest, DEEP_OCEAN)
        # spark-nemotron-2: plan null-guard added per grug review

    def test_with_both_it_hands_it_in(self):
        cat = deep_ocean_world()
        done = holder(
            quest_progress={DEEP_OCEAN: 4},
            quest_item_objectives={DEEP_OCEAN: {LOCKBOX_1: 1, LOCKBOX_2: 1}},
        )
        plan = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertIsNotNone(plan)
        move = plan.move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, DEEP_OCEAN))


if __name__ == "__main__":
    unittest.main()
