"""Quest 566, WANTED: Baron Vardus (#3447): what the stalled attempt can and cannot show.

The ticket's one ledger row is a stall ("its objectives did not move for 2
hours of play") for one quester, Grakk. The stored reason records that one
attempt; it does not show the quest cannot be finished. The world rows the
ticket gives are:

  566 WANTED: Baron Vardus (Hillsbrad Foothills, zone 267, quest level 40,
      minimum level 17): item 3626 x1, dropped by creature 2306.

The brief gives the dropper, not its spawns. The fixture places one spawn of
creature 2306 so that the quest has an objective to offer; its guid, position
and level are fixture placeholders, not read from the world, and the tests
read none of them. A quester is offered the quest from three levels under its
level (levelroute.ABOVE), and no lower; a quester that took it then stalled
reads as one attempt, not a broken quest. The hunt path is not pinned here,
because it needs the creature's real spawns, which the ticket does not give.
No cause is keyed on a quest id: the lane cannot read the live world, and such
strings have claimed causes the world database contradicts (#1953).
"""

import unittest

import questers
from test_questers import giver, mirra, quest, spawn, world

HILLSBRAD = 267
QUEST_ID, ITEM, VARDUS = 566, 3626, 2306
LEVEL, MIN_LEVEL = 40, 17
ABOVE = 3


def vardus_world():
    row = quest(
        QUEST_ID, HILLSBRAD, LEVEL, min_level=MIN_LEVEL, title="WANTED: Baron Vardus"
    )
    row.update(item1=ITEM, item_count1=1)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QUEST_ID, "start", 91970 + QUEST_ID, 92480 + QUEST_ID, 0, 0),
            giver(QUEST_ID, "end", 91970 + QUEST_ID, 92480 + QUEST_ID, 0, 0),
        ],
        extra_spawns=[spawn(7566, VARDUS, 100.0, 0.0, name="Baron Vardus")],
        extra_loot=[{"item": ITEM, "entry": VARDUS}],
    )


def quester(level):
    return mirra(level=level, zone_id=HILLSBRAD, quests_done=frozenset())


class WantedBaronVardus(unittest.TestCase):
    def test_a_quester_three_levels_under_it_is_offered_it(self):
        cat = vardus_world()
        self.assertTrue(questers.open_to(cat, quester(LEVEL - ABOVE), QUEST_ID))

    def test_a_quester_further_under_it_is_not_offered_it(self):
        cat = vardus_world()
        self.assertFalse(questers.open_to(cat, quester(LEVEL - ABOVE - 1), QUEST_ID))
        self.assertFalse(questers.open_to(cat, quester(MIN_LEVEL), QUEST_ID))

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        cat = vardus_world()
        reason = questers._broken_reason(
            cat.quest(QUEST_ID),
            cat.facts[QUEST_ID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertTrue(reason.startswith(questers.STALLED), reason)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        held = questers.known_broken("Grakk", {}, {("Grakk", QUEST_ID): state})
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
