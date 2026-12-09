"""Quest 938 Mist: why no lone quester can finish it, read from its world rows.

The world rows (acore_world, as the dev realm has them): QuestLevel 12, MinLevel
7, Teldrassil (QuestSortID 141), no required item or creature/object rows, no
previous quest, SpecialFlags 2 (the exploration-or-event flag) and no area
trigger. Its quest log text is an escort: it takes Mist, a wounded sabercat, to
Sentinel Arynia Cloudsbreak at the moon well. The completion is the escort's
event, not an objective a quester can work, so guildlevel.scripted_event_quest
holds and the questers write SCRIPTED_EVENT without taking the quest. The same
verdict covers quest 665 (test_quest_665_sunken_treasure).

The Tharn row in the ledger is a separate fact: the log held the quest failed
(an escort died or a timer ran out), and a failed quest is dropped and recorded.

The fixture is built from the rows above. The giver and ender spawns are
fixture-only (`catalogue`). This test pins the stored verdict to those rows; it
does not prove what the realm's escort script does.
"""

import unittest

import classquest
import guildlevel
import questledger
import questers
from test_questers_eligibility import NIGHT_ELF, catalogue, member, row

MIST = 938
TELDRASSIL = 141


def mist():
    return catalogue(
        [
            row(MIST, "Mist", TELDRASSIL, 12, 7, special=2, area_trigger=0)
        ]
    )


def quester(status=None):
    log = {} if status is None else {MIST: status}
    return member(
        "Tharn",
        NIGHT_ELF,
        12,
        TELDRASSIL,
        quest_log=log,
    )


def plan(status=None):
    return questers.plan(mist(), quester(status), questers.Clock(), 0.0)


class Mist(unittest.TestCase):
    def test_the_world_row_is_a_scripted_event(self):
        facts = mist().facts[MIST]
        self.assertTrue(facts.scripted_event)
        self.assertTrue(
            guildlevel.scripted_event_quest({"special": 2, "area_trigger": 0})
        )

    def test_it_is_never_taken_and_the_skip_names_the_event(self):
        p = plan()
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(MIST, questers.SCRIPTED_EVENT, False)],
        )

    def test_a_failed_one_is_dropped_and_recorded(self):
        p = plan(questers.STATUS_FAILED)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, MIST))
        self.assertEqual([b.quest for b in p.broken], [MIST])

    def test_the_ledger_text_is_the_stored_verdict(self):
        self.assertEqual(
            questledger.format_reason(questledger.BrokenKind.SCRIPTED_EVENT),
            questers.SCRIPTED_EVENT,
        )


if __name__ == "__main__":
    unittest.main()
