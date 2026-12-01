"""Favor for Krazek (quest 627, Stranglethorn Vale, level 37) can be finished.

The ticket's world rows: QuestLevel 37, MinLevel 32, previous quest 210,
required item 4278 x4 (Lesser Bloodstone Ore) from gameobject loot entries
2653 (mining nodes). The quester takes the quest, mines the nodes and hands
the ore in.

The issue was that mining nodes (gameobject type 2) were not read as item
sources, so the quest had no huntable objective and was filed as
STALLED_UNSOURCED. The fix reads gameobject loot for resource nodes
(type 2) in addition to chests (type 3).

The quest, giver and loot rows are shaped as questers.catalogue reads them
(QUESTS_SQL, GIVERS_SQL, classquest.LOOT_SQL, classquest.RESOURCE_LOOT_SQL
and SPAWNS_SQL) through the helpers of test_questers.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn

FAVOR_FOR_KRAZEK = 627
PREVIOUS = 210
LESSER_BLOODSTONE_ORE = 4278
MINING_NODE_LOOT = 2653
STRANGLETHORN = 33
GIVER_ENTRY = 9188  # Krazek


def favor_world(with_resource_nodes=True):
    row = quest(
        FAVOR_FOR_KRAZEK,
        STRANGLETHORN,
        37,
        min_level=32,
        prev=PREVIOUS,
        title="Favor for Krazek",
    )
    row.update(item1=LESSER_BLOODSTONE_ORE, item_count1=4)
    givers = [
        giver(FAVOR_FOR_KRAZEK, "start", 7627, GIVER_ENTRY, 0, 0),
        giver(FAVOR_FOR_KRAZEK, "end", 7627, GIVER_ENTRY, 0, 0),
    ]
    start_rows = [{"quest": FAVOR_FOR_KRAZEK, "kind": "creature", "entry": GIVER_ENTRY}]
    end_rows = [{"quest": FAVOR_FOR_KRAZEK, "kind": "creature", "entry": GIVER_ENTRY}]
    chest_rows = []
    resource_loot_rows = []
    object_rows = []
    if with_resource_nodes:
        resource_loot_rows = [
            {"item": LESSER_BLOODSTONE_ORE, "entry": MINING_NODE_LOOT}
        ]
        object_rows = [
            spawn(
                26530,
                MINING_NODE_LOOT,
                500.0,
                0.0,
                level=37,
                name="Lesser Bloodstone Deposit",
            ),
            spawn(
                26531,
                MINING_NODE_LOOT,
                600.0,
                0.0,
                level=37,
                name="Lesser Bloodstone Deposit",
            ),
        ]
    return questers.catalogue(
        [row],
        givers,
        [],
        [],
        start_rows,
        end_rows,
        chest_rows=chest_rows,
        resource_loot_rows=resource_loot_rows,
        object_rows=object_rows,
    )


def quester(**kw):
    base = dict(
        name="Pindle",
        level=37,
        zone_id=STRANGLETHORN,
        x=100.0,
        y=0.0,
        quests_done=frozenset({PREVIOUS}),
    )
    base.update(kw)
    return mirra(**base)


def holding(status, ore=0, **kw):
    return quester(
        quest_log={FAVOR_FOR_KRAZEK: status},
        quest_progress={FAVOR_FOR_KRAZEK: 0},
        quest_objectives={FAVOR_FOR_KRAZEK: {}},
        quest_item_objectives={FAVOR_FOR_KRAZEK: {LESSER_BLOODSTONE_ORE: ore}},
        **kw,
    )


class AQuesterCanFinishIt(unittest.TestCase):
    def test_the_quest_is_taken_mined_and_handed_in(self):
        cat = favor_world(with_resource_nodes=True)
        clock = questers.Clock()

        take = questers.plan(cat, quester(), clock, 0.0)
        self.assertEqual(take.broken, ())
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, FAVOR_FOR_KRAZEK)
        )

        # The quest has no creature kills, only item objectives from resource nodes
        # The quester should use the mining nodes
        holder = holding(questers.STATUS_INCOMPLETE)
        mine = questers.plan(cat, holder, clock, 60.0)
        self.assertEqual(mine.broken, ())
        # Should be a USE move at the mining node
        self.assertEqual(mine.move.kind, classquest.USE)
        self.assertEqual(mine.move.quest, FAVOR_FOR_KRAZEK)
        self.assertEqual(mine.move.use.verb, classquest.USE_OBJECT)
        self.assertEqual(mine.move.use.item, LESSER_BLOODSTONE_ORE)

        # After collecting all 4 ores
        completed = holding(questers.STATUS_COMPLETE, ore=4)
        turn_in = questers.plan(cat, completed, clock, 120.0).move
        self.assertEqual(
            (turn_in.kind, turn_in.quest), (classquest.TURN_IN, FAVOR_FOR_KRAZEK)
        )

    def test_without_resource_nodes_the_quest_is_not_offered(self):
        # Without resource node loot, the quest has no source for the ore
        # so it should not be offered at all (open_to returns False)
        cat = favor_world(with_resource_nodes=False)
        member = quester()
        self.assertNotIn(
            FAVOR_FOR_KRAZEK, questers.in_reach(cat, member, STRANGLETHORN)
        )
        self.assertFalse(questers.open_to(cat, member, FAVOR_FOR_KRAZEK))


if __name__ == "__main__":
    unittest.main()
