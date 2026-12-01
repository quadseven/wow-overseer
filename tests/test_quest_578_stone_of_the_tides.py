"""Quest 578 The Stone of the Tides: a quester can finish it given the world rows.

The ticket's world rows: QuestLevel 37, MinLevel 32, Stranglethorn Vale
(zone 33), previous quest 616. The rows name no required creature, no item,
no ender and no chest: quest.kills, quest.items and quest.drops are empty,
the same shape as a quest with nothing for a quester to hunt or fetch.

Nothing in these rows stops a quester. With the quest before it rewarded,
the quest is open, the quester takes it and, once the world completes it,
hands it in. The ticket's stored reason is the old stall clock's STALLED row
for a quester that sat idle, not a fact that no one can finish the quest:
the quester pass's reason for this quest, at STALL_SECONDS of play, is
NO_OBJECTIVES (questers._broken_reason) — the world rows define no required
objective a quester can work — which the ledger reads as LEDGER_BROKEN,
not as a stall. The ender entry, the spawn coordinates and the quest title
are fixture-only: the ticket lists no giver, ender or spawn rows.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, world, walk

STONE_OF_THE_TIDES = 578
PREVIOUS = 616
STRANGLETHORN = 33
LEVEL, MIN_LEVEL = 37, 32
GIVER_GUID, GIVER_ENTRY = 10021, 3101


def stone_world():
    row = quest(
        STONE_OF_THE_TIDES,
        STRANGLETHORN,
        LEVEL,
        min_level=MIN_LEVEL,
        prev=PREVIOUS,
        title="The Stone of the Tides",
    )
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(STONE_OF_THE_TIDES, "start", GIVER_GUID, GIVER_ENTRY, 0, 0),
            giver(STONE_OF_THE_TIDES, "end", GIVER_GUID, GIVER_ENTRY, 0, 0),
        ],
    )


def holder(**kw):
    base = dict(
        name="Bromli",
        level=LEVEL,
        race=HUMAN,
        class_id=PRIEST,
        map_id=0,
        x=0.0,
        y=0.0,
        zone_id=STRANGLETHORN,
        quests_done=frozenset({PREVIOUS}),
        quest_log={},
    )
    base.update(kw)
    return mirra(**base)


class CanFinishTheStoneOfTheTides(unittest.TestCase):
    def test_the_catalogue_reads_the_world_rows(self):
        cat = stone_world()
        row = cat.quest(STONE_OF_THE_TIDES)
        self.assertEqual(dict(row.items), {})
        self.assertEqual(row.kills, ())
        self.assertEqual(row.drops, ())
        self.assertEqual(row.prev, PREVIOUS)
        self.assertEqual(cat.facts[STONE_OF_THE_TIDES].zone, STRANGLETHORN)
        self.assertEqual(cat.facts[STONE_OF_THE_TIDES].level, LEVEL)
        self.assertEqual(row.min_level, MIN_LEVEL)
        self.assertEqual(row.title, "The Stone of the Tides")

    def test_the_quest_is_open_to_a_fresh_quester(self):
        self.assertTrue(questers.open_to(stone_world(), holder(), STONE_OF_THE_TIDES))

    def test_a_fresh_quester_takes_it(self):
        move = questers.plan(stone_world(), holder(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, STONE_OF_THE_TIDES))

    def test_a_quester_can_take_it_and_hand_it_in(self):
        cat = stone_world()
        moves, member = walk(holder(), cat)
        self.assertEqual(
            moves[:2],
            [
                (classquest.TAKE, STONE_OF_THE_TIDES),
                (classquest.TURN_IN, STONE_OF_THE_TIDES),
            ],
        )
        self.assertIn(STONE_OF_THE_TIDES, member.quests_done)

    def test_a_held_stall_is_an_attempt_not_a_blocker(self):
        # The ticket's stored reason: the old stall clock's STALLED row for a
        # quester that sat idle. The ledger reads it as one attempt, not as a
        # fact that no one can finish the quest.
        state = questers.ledger_state(questers.LEDGER_BROKEN, questers.STALLED)
        self.assertEqual(state, questers.LEDGER_STALLED)
        ledger = {("Bromli", STONE_OF_THE_TIDES): state}
        self.assertNotIn(
            STONE_OF_THE_TIDES, questers.known_broken("Bromli", {}, ledger)
        )

    def test_the_current_clocks_reading_is_the_honest_one(self):
        # #1809 dropped old-clock stalls and re-judges them: for this quest
        # (no objectives, no fields) the reason at two hours of play is
        # NO_OBJECTIVES — the world rows define no required objective a
        # quester can work — which the ledger reads as LEDGER_BROKEN. That
        # is the honest reason, not the ticket's stale STALLED row.
        cat = stone_world()
        reason = questers._broken_reason(
            cat.quest(STONE_OF_THE_TIDES),
            cat.facts[STONE_OF_THE_TIDES],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.NO_OBJECTIVES)
        self.assertEqual(
            questers.ledger_state(questers.LEDGER_BROKEN, reason),
            questers.LEDGER_BROKEN,
        )


if __name__ == "__main__":
    unittest.main()
