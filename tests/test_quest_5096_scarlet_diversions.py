"""Quest 5096 Scarlet Diversions: a scripted event no lone quester can finish.

World row read 2026-12-30: QuestLevel 53, MinLevel 50, QuestSortID 28
(Western Plaguelands), AllowableRaces 690, PrevQuestID 0, SpecialFlags 34,
no area trigger, and every required item and creature column 0. SpecialFlags
34 includes the exploration-or-event bit and there is no area trigger, so the
quest completes only by a scripted event no lone quester drives.

No quest-id-keyed reason string applies; the tests pin that flag and the
absence of objectives, not an id.
"""

import unittest

import classhunt
import classquest
import guildlevel
import questers
from test_questers_eligibility import ORC, catalogue, member, row

WESTERN_PLAGUELANDS = 28
QUEST_5096 = 5096
# quest_template_addon.SpecialFlags for 5096, read 2026-12-30. Bit 2 is the
# exploration-or-event flag; the other set bit is not a repeatable flag.
SPECIAL_FLAGS = 34
HORDE_RACES = 690


def scarlet_world():
    return catalogue(
        [
            row(
                QUEST_5096,
                "Scarlet Diversions",
                WESTERN_PLAGUELANDS,
                53,
                50,
                races=HORDE_RACES,
                prev=0,
                special=SPECIAL_FLAGS,
                area_trigger=0,
            )
        ]
    )


def quester(status=None):
    log = {} if status is None else {QUEST_5096: status}
    return member(
        "Saelis",
        ORC,
        53,
        WESTERN_PLAGUELANDS,
        quests_done=frozenset(),
        quest_log=log,
    )


def holder():
    return member(
        "Saelis",
        ORC,
        53,
        WESTERN_PLAGUELANDS,
        quest_log={QUEST_5096: questers.STATUS_INCOMPLETE},
    )


def plan(status=None):
    return questers.plan(
        scarlet_world(),
        quester(status),
        questers.Clock(),
        0.0,
    )


class ScarletDiversions(unittest.TestCase):
    def test_the_world_row_is_a_scripted_event(self):
        self.assertTrue(scarlet_world().facts[QUEST_5096].scripted_event)

    def test_it_has_no_objective(self):
        world_quest = scarlet_world().quest(QUEST_5096)
        self.assertEqual((world_quest.kills, world_quest.items), ((), ()))
        self.assertEqual(0, classhunt.wanted(world_quest))

    def test_it_is_never_taken_and_the_skip_names_the_event(self):
        p = plan()
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(QUEST_5096, questers.SCRIPTED_EVENT, False)],
        )

    def test_a_complete_one_is_handed_in(self):
        p = plan(questers.STATUS_COMPLETE)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, QUEST_5096))

    def test_it_is_not_broken_before_two_hours_of_play(self):
        clock, found, move = questers.Clock(), [], None
        for minute in range(0, 116, 5):
            p = questers.plan(
                scarlet_world(), holder(), clock, minute * 60.0, last_quest=QUEST_5096
            )
            found += [b.reason for b in p.broken if b.quest == QUEST_5096]
            move = p.move or move
        self.assertEqual([], found)

    def test_two_hours_of_play_name_the_scripted_event_not_a_stall(self):
        clock, found, move = questers.Clock(), [], None
        for minute in range(0, 121, 5):
            p = questers.plan(
                scarlet_world(), holder(), clock, minute * 60.0, last_quest=QUEST_5096
            )
            found += [b.reason for b in p.broken if b.quest == QUEST_5096]
            move = p.move or move
        self.assertEqual([questers.SCRIPTED_EVENT], found)
        self.assertNotIn(questers.STALLED, found)
        self.assertNotIn(questers.NO_OBJECTIVES, found)
        self.assertEqual((move.kind, move.quest), (classquest.ABANDON, QUEST_5096))


if __name__ == "__main__":
    unittest.main()
