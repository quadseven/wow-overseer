"""Quest 754 Winterhoof Cleansing: a scripted event no lone quester can finish.

The ticket's world rows: QuestLevel 6, MinLevel 4, Mulgore, previous quest 748,
and no required item or creature/object rows. The quest completes only by a
scripted event no lone quester drives, so its stored reason is SCRIPTED_EVENT.

No quest-id-keyed reason string applies; matching tests in this repo pin the
event flag and the absence of objectives, not an id.
"""

import unittest

import classhunt
import classquest
import guildlevel
import questers
from test_questers_eligibility import TAUREN, catalogue, member, row

MULGORE = 215
QUEST_754 = 754
PREVIOUS = 748


def winterhoof_world():
    return catalogue(
        [
            row(
                QUEST_754,
                "Winterhoof Cleansing",
                MULGORE,
                6,
                4,
                prev=PREVIOUS,
                special=guildlevel.EXPLORATION_OR_EVENT_FLAG,
                area_trigger=0,
            )
        ]
    )


def quester(status=None):
    log = {} if status is None else {QUEST_754: status}
    return member(
        "Hoofa",
        TAUREN,
        6,
        MULGORE,
        quests_done=frozenset({PREVIOUS}),
        quest_log=log,
    )


def holder():
    return member(
        "Hoofa",
        TAUREN,
        6,
        MULGORE,
        quests_done=frozenset({PREVIOUS}),
        quest_log={QUEST_754: questers.STATUS_INCOMPLETE},
    )


def plan(status=None):
    return questers.plan(
        winterhoof_world(),
        quester(status),
        questers.Clock(),
        0.0,
    )


class WinterhoofCleansing(unittest.TestCase):
    def test_the_world_row_is_a_scripted_event(self):
        self.assertTrue(winterhoof_world().facts[QUEST_754].scripted_event)

    def test_it_has_no_objective(self):
        world_quest = winterhoof_world().quest(QUEST_754)
        self.assertEqual((world_quest.kills, world_quest.items), ((), ()))
        self.assertEqual(0, classhunt.wanted(world_quest))

    def test_it_is_never_taken_and_the_skip_names_the_event(self):
        p = plan()
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(QUEST_754, questers.SCRIPTED_EVENT, False)],
        )

    def test_a_complete_one_is_handed_in(self):
        p = plan(questers.STATUS_COMPLETE)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, QUEST_754))

    def test_it_is_not_broken_before_two_hours_of_play(self):
        clock, found, move = questers.Clock(), [], None
        for minute in range(0, 116, 5):
            p = questers.plan(
                winterhoof_world(), holder(), clock, minute * 60.0, last_quest=QUEST_754
            )
            found += [b.reason for b in p.broken if b.quest == QUEST_754]
            move = p.move or move
        self.assertEqual([], found)

    def test_two_hours_of_play_name_the_scripted_event_not_a_stall(self):
        clock, found, move = questers.Clock(), [], None
        for minute in range(0, 121, 5):
            p = questers.plan(
                winterhoof_world(), holder(), clock, minute * 60.0, last_quest=QUEST_754
            )
            found += [b.reason for b in p.broken if b.quest == QUEST_754]
            move = p.move or move
        self.assertEqual([questers.SCRIPTED_EVENT], found)
        self.assertNotIn(questers.STALLED, found)
        self.assertNotIn(questers.NO_OBJECTIVES, found)
        self.assertEqual((move.kind, move.quest), (classquest.ABANDON, QUEST_754))


if __name__ == "__main__":
    unittest.main()
