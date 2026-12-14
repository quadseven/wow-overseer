"""Quest 665 Sunken Treasure: no lone quester can finish it.

The ticket's world rows: QuestLevel 40, MinLevel 35, Arathi Highlands, previous
quest 663, and no required item or creature/object rows. Two questers' stored
reason is questers.SCRIPTED_EVENT. `_giver_failure` writes that reason only when
guildlevel.scripted_event_quest holds for the quest's world row (the event flag
set and no area trigger), so the fixture sets special=2 and area_trigger=0, as the
world database has them (SpecialFlags 2, no area trigger row). The giver and ender spawns are fixture-only (`catalogue`).

The quester pass never takes such a quest and records the stored reason for
it. A quest the event did complete is still handed in, and a failed one is
dropped. Quest 665 is the Sunken Treasure escort: the event flag is the escort
script, which no lone quester drives, so the ledger reason explains it.
"""

import unittest

import classquest
import questledger
import questers
from test_questers_eligibility import HUMAN, catalogue, member, row

SUNKEN_TREASURE = 665
PREVIOUS = 663
ARATHI = 45


def sunken_treasure():
    return catalogue(
        [
            row(
                SUNKEN_TREASURE,
                "Sunken Treasure",
                ARATHI,
                40,
                35,
                prev=PREVIOUS,
                special=2,
                area_trigger=0,
            )
        ]
    )


def quester(status=None):
    log = {} if status is None else {SUNKEN_TREASURE: status}
    return member(
        "Quester",
        HUMAN,
        40,
        ARATHI,
        quest_log=log,
        quests_done=frozenset({PREVIOUS}),
    )


def plan(status=None):
    return questers.plan(sunken_treasure(), quester(status), questers.Clock(), 0.0)


class SunkenTreasure(unittest.TestCase):
    def test_the_world_row_is_a_scripted_event(self):
        self.assertTrue(sunken_treasure().facts[SUNKEN_TREASURE].scripted_event)

    def test_it_is_never_taken_and_the_skip_names_the_event(self):
        p = plan()
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(SUNKEN_TREASURE, questers.SCRIPTED_EVENT, False)],
        )

    def test_a_failed_one_is_dropped_and_recorded(self):
        p = plan(questers.STATUS_FAILED)
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.ABANDON, SUNKEN_TREASURE)
        )
        self.assertEqual([b.quest for b in p.broken], [SUNKEN_TREASURE])

    def test_a_complete_one_is_handed_in(self):
        p = plan(questers.STATUS_COMPLETE)
        self.assertEqual(p.broken, ())
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.TURN_IN, SUNKEN_TREASURE)
        )

    def test_the_quest_ticket_explains_the_reason(self):
        self.assertEqual(
            questledger.format_reason(questledger.BrokenKind.SCRIPTED_EVENT),
            questers.SCRIPTED_EVENT,
        )


if __name__ == "__main__":
    unittest.main()
