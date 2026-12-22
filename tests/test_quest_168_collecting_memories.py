"""Collecting Memories (quest 168, level 18): the quester's choices for its one
required item.

The quest asks for four Miners' Union Cards (item 1894). Creature entries 623,
624 and 625 each drop that item at full chance, and each has spawns. The
fixtures below copy those world rows; the spawn positions and the giver are
invented, because the ticket does not name them. Oracles come from the ticket
and from hand-worked values, never from the code under test.
"""

import unittest

import classhunt
import classquest
import questers
import questledger
from test_questers import ended, giver, mirra, quest, spawn

DEADMINES_ZONE = 36
COLLECTING_MEMORIES = 168
MINERS_UNION_CARD = 1894
CARDS_NEEDED = 4
DROPPERS = (623, 624, 625)
# Invented giver entry: the fixture stands in for a giver the ticket omits.
GIVER = 9002


def memories_world(spawn_droppers=True):
    row = quest(
        COLLECTING_MEMORIES,
        DEADMINES_ZONE,
        18,
        min_level=14,
        title="Collecting Memories",
    )
    row.update(item1=MINERS_UNION_CARD, item_count1=CARDS_NEEDED)
    loot = [{"item": MINERS_UNION_CARD, "entry": e} for e in DROPPERS]
    spawns = []
    if spawn_droppers:
        spawns = [
            spawn(9100 + i, e, 100.0 + 30 * i, 0.0, level=18, name="Miner")
            for i, e in enumerate(DROPPERS)
        ]
    return questers.catalogue(
        [row],
        [
            giver(COLLECTING_MEMORIES, "start", 9901, GIVER, 0, 0),
            giver(COLLECTING_MEMORIES, "end", 9901, GIVER, 0, 0),
        ],
        spawns,
        loot,
        [{"quest": COLLECTING_MEMORIES, "kind": "creature", "entry": GIVER}],
        [ended(COLLECTING_MEMORIES, GIVER)],
    )


def member(**kw):
    base = dict(level=18, zone_id=DEADMINES_ZONE)
    base.update(kw)
    return mirra(**base)


def holder(cards=0, **kw):
    base = dict(
        quest_log={COLLECTING_MEMORIES: questers.STATUS_INCOMPLETE},
        quest_progress={COLLECTING_MEMORIES: cards},
        quest_item_objectives={COLLECTING_MEMORIES: {MINERS_UNION_CARD: cards}},
    )
    base.update(kw)
    return member(**base)


class CollectingMemoriesWithSpawnedDroppers(unittest.TestCase):
    def test_the_quest_is_open_and_taken(self):
        cat = memories_world()
        self.assertTrue(questers.open_to(cat, member(), COLLECTING_MEMORIES))
        take = questers.plan(cat, member(), questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest),
            (classquest.TAKE, COLLECTING_MEMORIES),
        )

    def test_a_holder_hunts_a_dropper_for_the_card(self):
        cat = memories_world()
        hunt = questers.plan(cat, holder(), questers.Clock(), 0.0)
        self.assertEqual(
            (hunt.move.kind, hunt.move.quest),
            (classquest.HUNT, COLLECTING_MEMORIES),
        )
        self.assertIn(hunt.move.spot.entry, DROPPERS)

    def test_the_hunt_row_counts_all_four_cards(self):
        cat = memories_world()
        quest_row = cat.quest(COLLECTING_MEMORIES)
        self.assertEqual(classhunt.wanted(quest_row), CARDS_NEEDED)
        for entry in DROPPERS:
            command = classhunt.command(quest_row, entry, held=lambda _item: 0)
            self.assertTrue(
                command.startswith(
                    "hunt-spawn creature:%d item:%d count:%d "
                    % (entry, MINERS_UNION_CARD, CARDS_NEEDED)
                ),
                command,
            )

    def test_the_four_cards_are_handed_in(self):
        cat = memories_world()
        done = holder(cards=CARDS_NEEDED)
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, COLLECTING_MEMORIES),
        )


class CollectingMemoriesWithNoSpawnedDropper(unittest.TestCase):
    def test_no_dropper_spawned_means_the_quest_is_not_open(self):
        cat = memories_world(spawn_droppers=False)
        self.assertFalse(questers.open_to(cat, member(), COLLECTING_MEMORIES))

    def test_a_holder_stalls_with_an_item_sourcing_reason(self):
        cat = memories_world(spawn_droppers=False)
        clock = questers.Clock()
        plan = questers.plan(cat, holder(), clock, 0.0, last_quest=COLLECTING_MEMORIES)
        for minute in range(1, 14):
            plan = questers.plan(
                cat,
                holder(),
                clock,
                600.0 * minute,
                last_quest=COLLECTING_MEMORIES,
            )
        reasons = [b.reason for b in plan.broken if b.quest == COLLECTING_MEMORIES]
        self.assertEqual(len(reasons), 1, reasons)
        self.assertTrue(reasons[0].startswith(questledger.STALLED), reasons[0])
        self.assertIn("1894", reasons[0])
        self.assertIs(
            questledger.classify_reason(reasons[0]),
            questledger.BrokenKind.STALLED_UNSOURCED_ITEM,
        )


if __name__ == "__main__":
    unittest.main()
