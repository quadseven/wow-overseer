"""Quest 425, Ivar the Foul (#3181): a quester can finish it, from the world's own rows.

The ticket's one ledger row is a stall ("its objectives did not move for 2
hours of play") from 2026-10-21, before the stall clock stopped counting a
quest that waits its turn (#1809, 2026-11-02). No later row exists for the
quest. Read-only against the realm, its world rows are ordinary:

  425 Ivar the Foul (Silverpine Forest, level 12, minimum level 10, after
      quest 430): item 3621 x1, dropped by creature 1971 at a 100 percent
      drop chance. Creature 1971 is level 13, not an elite (rank 0), and
      has one spawn on the quest's map with a 275 second respawn.

The fixture carries that objective row and one spawn of that creature, and
shows the planner path with nothing in the way: the quester takes the quest,
hunts the creature that drops the item, and hands the quest in. The giver,
ender, spawn guid and coordinates are fixture-only. No cause is keyed on a
quest id: the lane cannot read the live world, and such strings have claimed
causes the world database contradicts (#1953).
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn, world

SILVERPINE = 130
QUEST_ID, ITEM, IVAR = 425, 3621, 1971
OTHERS = frozenset({1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 31})


def ivar_world():
    row = quest(QUEST_ID, SILVERPINE, 12, min_level=10, title="Ivar the Foul")
    row.update(item1=ITEM, item_count1=1)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QUEST_ID, "start", 91970 + QUEST_ID, 92480 + QUEST_ID, 0, 0),
            giver(QUEST_ID, "end", 91970 + QUEST_ID, 92480 + QUEST_ID, 0, 0),
        ],
        extra_spawns=[spawn(7971, IVAR, 100.0, 0.0, level=13, name="Ivar the Foul")],
        extra_loot=[{"item": ITEM, "entry": IVAR}],
    )


def quester(log=None):
    return mirra(level=12, zone_id=SILVERPINE, quests_done=OTHERS, quest_log=log or {})


class IvarTheFoul(unittest.TestCase):
    def test_a_quester_at_the_quests_level_is_offered_it(self):
        cat = ivar_world()
        self.assertTrue(questers.open_to(cat, quester(), QUEST_ID))
        self.assertIn(QUEST_ID, questers.in_reach(cat, quester(), SILVERPINE))

    def test_it_is_not_a_group_s_quest(self):
        cat = ivar_world()
        self.assertFalse(classquest._elite_only(cat.quest(QUEST_ID)))
        self.assertEqual(classquest.blocker_of(cat.quest(QUEST_ID), quester())[0], "")

    def test_a_quester_holding_it_hunts_the_creature_that_drops_the_item(self):
        cat = ivar_world()
        log = {QUEST_ID: questers.STATUS_INCOMPLETE}
        move = questers.plan(cat, quester(log), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
        self.assertEqual(move.spot.entry, IVAR)

    def test_a_quester_with_it_complete_hands_it_in(self):
        cat = ivar_world()
        log = {QUEST_ID: questers.STATUS_COMPLETE}
        move = questers.plan(cat, quester(log), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_ID))

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        cat = ivar_world()
        reason = questers._broken_reason(
            cat.quest(QUEST_ID),
            cat.facts[QUEST_ID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        held = questers.known_broken("Mirra", {}, {("Mirra", QUEST_ID): state})
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
