"""Quest 938 Mist: no lone quester can finish it.

The ticket's world rows: QuestLevel 12, MinLevel 10, Teldrassil (zone 141),
and no required item or creature/object rows. The quest completes only by a
scripted event no lone quester drives, so no quester can finish it.

With no objective row there is no counter for a quester's hunt, loot or use to
move, so a held quest cannot progress. The quester pass never takes such a quest
and records the stored reason for it. A quest the event did complete is still
handed in, and a failed one is dropped. Quest 938 is the Mist event: the event
flag is the scripted event, which no lone quester drives, so the ledger reason
explains it.
"""

import unittest

import classquest
import questledger
import questers
from test_questers_eligibility import NIGHT_ELF, catalogue, member, row

MIST = 938
PREVIOUS = 937
TELDRassil = 141


def mist():
    return catalogue(
        [
            row(
                MIST,
                "Mist",
                TELDRassil,
                12,
                10,
                races=1101,  # Alliance
                prev=PREVIOUS,
                special=2,
                area_trigger=0,
            )
        ]
    )


def quester(status=None):
    log = {} if status is None else {MIST: status}
    return member(
        "Quester",
        NIGHT_ELF,
        12,
        TELDRassil,
        quest_log=log,
        quests_done=frozenset({PREVIOUS}),
    )


def plan(status=None):
    return questers.plan(mist(), quester(status), questers.Clock(), 0.0)


class Mist(unittest.TestCase):
    def test_the_world_row_is_a_scripted_event(self):
        self.assertTrue(mist().facts[MIST].scripted_event)

    def test_it_is_never_taken_and_the_skip_names_the_event(self):
        p = plan()
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(MIST, questers.SCRIPTED_EVENT, False)],
        )

    def test_a_failed_one_is_dropped_and_recorded(self):
        p = plan(questers.STATUS_FAILED)
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.ABANDON, MIST)
        )
        self.assertEqual([b.quest for b in p.broken], [MIST])

    def test_a_complete_one_is_handed_in(self):
        p = plan(questers.STATUS_COMPLETE)
        self.assertEqual(p.broken, ())
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.TURN_IN, MIST)
        )

    def test_the_quest_ticket_explains_the_reason(self):
        self.assertEqual(
            questledger.format_reason(questledger.BrokenKind.SCRIPTED_EVENT),
            questers.SCRIPTED_EVENT,
        )


if __name__ == "__main__":
    unittest.main()