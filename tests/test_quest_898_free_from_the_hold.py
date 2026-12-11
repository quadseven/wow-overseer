"""Quest 898 Free From the Hold: why no lone quester can finish it.

The ticket's world rows: QuestLevel 20, MinLevel 13, The Barrens, no previous
quest, and no required item or creature/object rows. The quest's Horde race mask
is 690 (HORDE here), and the quester's stored reason is questers.SCRIPTED_EVENT.
The world database has SpecialFlags 2 (the event flag) and no area trigger row,
so guildlevel.scripted_event_quest holds, exactly as for quest 665.

The escort is the cause. The quest is "Safely escort Gilthares Firebough back to
Captain Brightsun in Ratchet": the ender is creature 3465, Gilthares Firebough,
whose ScriptName is npc_gilthares, so the escort runs in a worldserver script.
No code in this repo drives an NPC escort, so a lone quester never takes the
quest and records the scripted-event reason. The giver and ender spawns are
fixture-only (`catalogue`), as for quest 665.
"""

import types
import unittest

import classquest
import questers
import questtickets
from test_questers_eligibility import HORDE, ORC, catalogue, member, row

FREE_FROM_THE_HOLD = 898
BARRENS = 17
LEVEL = 20
MIN_LEVEL = 13


def free_from_the_hold():
    return catalogue(
        [
            row(
                FREE_FROM_THE_HOLD,
                "Free From the Hold",
                BARRENS,
                LEVEL,
                MIN_LEVEL,
                races=HORDE,
                special=2,
                area_trigger=0,
            )
        ]
    )


def quester(status=None):
    log = {} if status is None else {FREE_FROM_THE_HOLD: status}
    return member(
        "Quester",
        ORC,
        LEVEL,
        BARRENS,
        quest_log=log,
        quests_done=frozenset(),
    )


def plan(status=None):
    return questers.plan(free_from_the_hold(), quester(status), questers.Clock(), 0.0)


class FreeFromTheHold(unittest.TestCase):
    def test_the_world_row_is_a_scripted_event(self):
        self.assertTrue(free_from_the_hold().facts[FREE_FROM_THE_HOLD].scripted_event)

    def test_the_world_row_has_no_objectives_to_work(self):
        quest = free_from_the_hold().quest(FREE_FROM_THE_HOLD)
        self.assertFalse(quest.kills)
        self.assertFalse(quest.items)

    def test_it_is_never_taken_and_the_skip_names_the_event(self):
        p = plan()
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(FREE_FROM_THE_HOLD, questers.SCRIPTED_EVENT, False)],
        )

    def test_a_failed_one_is_dropped_and_recorded(self):
        p = plan(questers.STATUS_FAILED)
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.ABANDON, FREE_FROM_THE_HOLD)
        )
        self.assertEqual([b.quest for b in p.broken], [FREE_FROM_THE_HOLD])

    def test_a_complete_one_is_handed_in(self):
        p = plan(questers.STATUS_COMPLETE)
        self.assertEqual(p.broken, ())
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.TURN_IN, FREE_FROM_THE_HOLD)
        )

    def test_the_quest_ticket_explains_the_reason(self):
        # The quest ticket reads the stored reason by its kind (#3916): a quest
        # with no objective rows and the planner's scripted-event reason gets
        # the scripted-event note.
        info = types.SimpleNamespace(items=(), objectives=())
        rows = [{"reason": questers.SCRIPTED_EVENT}]
        self.assertEqual(
            questtickets._no_objectives_note(info, rows),
            questtickets.SCRIPTED_EVENT_NOTE,
        )


if __name__ == "__main__":
    unittest.main()
