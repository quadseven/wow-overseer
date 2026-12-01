"""Quest 665 Sunken Treasure: no lone quester can finish it.

The ticket's world rows: QuestLevel 40, MinLevel 35, Arathi Highlands, previous
quest 663, and no required item or creature/object rows. Two questers' stored
reason is questers.SCRIPTED_EVENT. `_giver_failure` writes that reason only when
guildlevel.scripted_event_quest holds for the quest's world row (the event flag
set and no area trigger), so the fixture sets special=2 and area_trigger=0 from
that reason. The giver and ender spawns are fixture-only (`catalogue`).

The quester pass never takes such a quest. A quester that holds it anyway (the
other stored reasons: a FAILED status, a stall) records the same scripted event
reason and drops it, so every ledger row for the quest carries the one reason
the quest ticket explains. A quest the event did complete is still handed in.
"""

import unittest

import classquest
import questers
import questtickets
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


def plan(status=None, played=0.0):
    clock = questers.Clock()
    if played:
        plan_at(clock, status, 0.0)
    return plan_at(clock, status, played)


def plan_at(clock, status, now):
    return questers.plan(sunken_treasure(), quester(status), clock, now)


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

    def test_a_held_one_is_dropped_for_the_event_at_once(self):
        p = plan(questers.STATUS_INCOMPLETE)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(SUNKEN_TREASURE, questers.SCRIPTED_EVENT, True)],
        )
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.ABANDON, SUNKEN_TREASURE)
        )

    def test_a_held_stall_records_the_event_not_the_stall(self):
        p = plan(questers.STATUS_INCOMPLETE, played=questers.STALL_SECONDS + 60)
        self.assertEqual(
            [b.reason for b in p.broken if b.quest == SUNKEN_TREASURE],
            [questers.SCRIPTED_EVENT],
        )

    def test_a_failed_one_records_the_event_not_the_failure(self):
        p = plan(questers.STATUS_FAILED)
        self.assertEqual(
            [b.reason for b in p.broken if b.quest == SUNKEN_TREASURE],
            [questers.SCRIPTED_EVENT],
        )
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.ABANDON, SUNKEN_TREASURE)
        )

    def test_a_complete_one_is_handed_in(self):
        p = plan(questers.STATUS_COMPLETE)
        self.assertEqual(p.broken, ())
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.TURN_IN, SUNKEN_TREASURE)
        )

    def test_the_quest_ticket_explains_the_reason(self):
        self.assertEqual(questtickets.SCRIPTED_EVENT_REASON, questers.SCRIPTED_EVENT)


if __name__ == "__main__":
    unittest.main()
