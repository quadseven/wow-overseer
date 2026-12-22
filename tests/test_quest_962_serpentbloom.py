"""Serpentbloom (quest 962, Wailing Caverns, level 18): Serpentbloom (5339)
x10 is looted from gameobject 13891, a spawned herb node.

The world rows name gameobject loot entry 13891 for item 5339. With the
gameobject spawned, the item has a source, so the quest is not unsourced:
the quester can walk to the node, use it, and hand the quest in. The two-hour
stall is one quester's attempt, not a blocker that the quest cannot be
finished.
"""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest, spawn

THE_BARRENS = 17
SERPENTBLOOM = 962
SERPENTBLOOM_ITEM = 5339
SERPENTBLOOM_NODE = 13891
GIVER = 9002


def serpentbloom_world():
    row = quest(
        SERPENTBLOOM,
        THE_BARRENS,
        18,
        min_level=14,
        title="Serpentbloom",
    )
    row.update(item1=SERPENTBLOOM_ITEM, item_count1=10, npc_count1=0)
    giver_rows = [
        giver(SERPENTBLOOM, "start", 9901, GIVER, 0, 0),
        giver(SERPENTBLOOM, "end", 9901, GIVER, 0, 0),
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [],  # no creature spawns
        [],  # no creature loot
        [{"quest": SERPENTBLOOM, "kind": "creature", "entry": GIVER}],
        [ended(SERPENTBLOOM, GIVER)],
        chest_rows=[{"item": SERPENTBLOOM_ITEM, "entry": SERPENTBLOOM_NODE}],
        object_rows=[spawn(9990, SERPENTBLOOM_NODE, 250.0, 0.0)],
    )


def holder(**kw):
    base = dict(
        level=18,
        zone_id=THE_BARRENS,
        quest_log={SERPENTBLOOM: questers.STATUS_INCOMPLETE},
        quest_progress={SERPENTBLOOM: 0},
        quest_item_objectives={SERPENTBLOOM: {SERPENTBLOOM_ITEM: 0}},
    )
    base.update(kw)
    return mirra(**base)


class SerpentbloomHasASpawnedSource(unittest.TestCase):
    def test_the_item_is_sourced_by_the_gameobject(self):
        cat = serpentbloom_world()
        self.assertEqual(classquest.unsourced_items(cat.quest(SERPENTBLOOM)), ())

    def test_a_fresh_quester_can_take_it(self):
        cat = serpentbloom_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, SERPENTBLOOM))

    def test_short_of_ten_it_uses_the_node(self):
        cat = serpentbloom_world()
        move = questers.plan(
            cat, holder(), questers.Clock(), 0.0, last_quest=SERPENTBLOOM
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, SERPENTBLOOM))
        self.assertEqual(move.spot.entry, SERPENTBLOOM_NODE)

    def test_with_ten_it_hands_it_in(self):
        cat = serpentbloom_world()
        done = holder(
            quest_progress={SERPENTBLOOM: 10},
            quest_item_objectives={SERPENTBLOOM: {SERPENTBLOOM_ITEM: 10}},
        )
        move = questers.plan(cat, done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, SERPENTBLOOM))


if __name__ == "__main__":
    unittest.main()
