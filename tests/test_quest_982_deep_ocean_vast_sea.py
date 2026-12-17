"""Deep Ocean, Vast Sea (quest 982, Darkshore, level 17): Silver Dawning's
Lockbox (12191) and Mist Veil's Lockbox (12192) are looted from spawned
gameobjects 175165 and 175166.

The world rows name gameobject loot entries 175165 and 175166 for items 12191
and 12192. With the gameobjects spawned and listed as gameobject objectives
(negative RequiredNpcOrGo), the items have a source, so the quest is not
unsourced: the quester can walk to each node, use it, and hand the quest in.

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
        npc1=-NODE_1,
        npc_count1=1,
        npc2=-NODE_2,
        npc_count2=1,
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

    def test_a_fresh_quester_can_take_it(self):
        cat = deep_ocean_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, DEEP_OCEAN))

    def test_short_of_both_it_uses_the_nodes(self):
        cat = deep_ocean_world()
        move = questers.plan(
            cat, holder(), questers.Clock(), 0.0, last_quest=DEEP_OCEAN
        ).move
        self.assertEqual(move.kind, classquest.USE)
        self.assertEqual(move.quest, DEEP_OCEAN)

    def test_with_both_it_hands_it_in(self):
        cat = deep_ocean_world()
        done = holder(
            quest_progress={DEEP_OCEAN: 4},
            quest_item_objectives={DEEP_OCEAN: {LOCKBOX_1: 1, LOCKBOX_2: 1}},
        )
        move = questers.plan(cat, done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, DEEP_OCEAN))


if __name__ == "__main__":
    unittest.main()
