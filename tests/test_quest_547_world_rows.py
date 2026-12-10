"""Quest 547, Humbert's Sword (#3418): a quester can finish it, from the world's own rows.

The ticket's ledger rows are two refused takes ("no giver of that quest in
reach") and one stall ("its objectives did not move for 2 hours of play").
The take was refused because no creature of the quest's relations stood within
the module's 20-yard reach; since #3433 a take is written only with its giver
in reach, and a take refused for a giver out of reach walks to the giver and
asks once more. A walk refused for its road no longer runs the stall clock
(#3441), and stalls held from before those fixes are judged again (#3442).

The world rows the ticket gives are ordinary: QuestLevel 30, MinLevel 26, and
item 3693 x1 (Humbert's Sword) dropped by creature entries 2344, 2345, 2346
and 14275. This fixture carries those rows with one spawn of each dropper and
shows the planner path with nothing in the way: the quester is offered the
quest, hunts a creature that drops the item, and hands it in. The giver,
ender, spawn guids and coordinates are fixture-only. No cause is keyed on the
quest id: the lane cannot read the live world, and such strings have claimed
causes the world database contradicts (#1953).
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn, world

QID = 547
HILLSBRAD = 267
LEVEL, MIN_LEVEL = 30, 26
SWORD = 3693
DROPPERS = (2344, 2345, 2346, 14275)
# The base world's own quests, done, so the plan is about the quest under test.
OTHERS = frozenset({1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 31})


def sword_world():
    row = quest(QID, HILLSBRAD, LEVEL, min_level=MIN_LEVEL, title="Humbert's Sword")
    row.update(item1=SWORD, item_count1=1)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QID, "start", 92547, 93547, 0, 0),
            giver(QID, "end", 92547, 93547, 0, 0),
        ],
        extra_spawns=[
            spawn(8000 + i, e, 100.0 + 30.0 * i, 0.0, level=LEVEL)
            for i, e in enumerate(DROPPERS)
        ],
        extra_loot=[{"item": SWORD, "entry": e} for e in DROPPERS],
    )


def holder(status):
    return mirra(
        level=LEVEL,
        zone_id=HILLSBRAD,
        quests_done=OTHERS,
        quest_log={QID: status},
    )


class HumbertsSwordFromItsWorldRows(unittest.TestCase):
    def setUp(self):
        self.cat = sword_world()

    def test_a_quester_at_its_level_is_offered_it(self):
        member = mirra(level=LEVEL, zone_id=HILLSBRAD)
        self.assertTrue(questers.open_to(self.cat, member, QID))
        self.assertIn(QID, questers.in_reach(self.cat, member, HILLSBRAD))

    def test_it_is_not_a_group_s_quest(self):
        self.assertFalse(classquest._elite_only(self.cat.quest(QID)))
        self.assertEqual(classquest.blocker_of(self.cat.quest(QID), mirra())[0], "")

    def test_a_quester_holding_it_hunts_a_creature_that_drops_the_sword(self):
        move = questers.plan(
            self.cat, holder(questers.STATUS_INCOMPLETE), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QID))
        self.assertIn(move.spot.entry, DROPPERS)

    def test_a_quester_with_it_complete_hands_it_in(self):
        move = questers.plan(
            self.cat, holder(questers.STATUS_COMPLETE), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QID))

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        reason = questers._broken_reason(
            self.cat.quest(QID),
            self.cat.facts[QID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        held = questers.known_broken("Mirra", {}, {("Mirra", QID): state})
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
