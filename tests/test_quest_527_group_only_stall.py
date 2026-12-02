"""Quest 527, Battle of Hillsbrad (#3321): a held quest met only at an elite says so.

The ticket's world rows: four required creatures (2266 and 2360 x6, 232 and
2403 x1), each with spawns on the quest's map. Two questers held it for two
hours with every count at zero. The rows do not give the creatures' ranks, so
this fixture makes Farmer Getz (2403) elite at its one spawn, as a fixture
only. The general mechanism is the pin: a held quest with an objective met only
at elites stalls with a reason that names why, not the bare stall.
"""

import unittest

import questers
from test_quest_527_battle_of_hillsbrad import (
    GETZ,
    QUEST_ID,
    battle_world,
    quester,
)


def stall_reasons(cat):
    member, clock = quester(questers.STATUS_INCOMPLETE), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        plan = questers.plan(cat, member, clock, minute * 60.0, last_quest=QUEST_ID)
        found += [b.reason for b in plan.broken if b.quest == QUEST_ID]
    return found


def elite_getz(cat):
    for s in cat.quest(QUEST_ID).fields:
        if s.entry == GETZ:
            object.__setattr__(s, "rank", 1)
    return cat


class HeldQuestMetAtAnElite(unittest.TestCase):
    def test_the_stall_names_the_elite(self):
        found = stall_reasons(elite_getz(battle_world()))
        self.assertEqual(found[:1], [questers.STALLED_GROUP_ONLY])

    def test_plain_creatures_keep_the_plain_stall(self):
        self.assertEqual(stall_reasons(battle_world())[:1], [questers.STALLED])


if __name__ == "__main__":
    unittest.main()
