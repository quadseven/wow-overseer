"""Quest 228 Mor'Ladim (#2231): a quest met only at elites is a group's, not a lone quester's.

The ticket's world rows: QuestLevel 30, MinLevel 25, Duskwood; required item
3514 (Mor'Ladim's Skull) x1, dropped by creature entry 522, an elite (rank 1)
with one spawn. The world data holds it all: the drop is certain, so the one
elite is the whole story. Four questers each took the quest, hunted the elite
alone and abandoned it; it was rewarded to no character at all.

The fix is the general mechanism: a quest whose every source is elite is not
offered to a quester that does not outlevel it by the solo gap
(classquest.outlevels_for_solo), as the class quest planner already names such
a quest a group's (classquest.blocker_of). It covers every quest met only at
elites, not this one id. The fixture rows use the helpers of test_questers.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn, world

LADIM = 228
SKULL = 3514
LADIM_ENTRY = 522
DUSKWOOD = 10
GIVER = 91960  # fixture-only
GIVER_ENTRY = 92470  # fixture-only


def ladim_world(rank=1):
    row = quest(LADIM, DUSKWOOD, 30, min_level=25, title="Mor'Ladim")
    row.update(item1=SKULL, item_count1=1)
    elite = spawn(7522, LADIM_ENTRY, 100.0, 0.0, level=30, name="Mor'Ladim")
    elite["rank"] = rank
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(LADIM, "start", GIVER, GIVER_ENTRY, 0, 0),
            giver(LADIM, "end", GIVER, GIVER_ENTRY, 0, 0),
        ],
        extra_spawns=[elite],
        extra_loot=[{"item": SKULL, "entry": LADIM_ENTRY}],
    )


def at(level, **kw):
    return mirra(level=level, zone_id=DUSKWOOD, **kw)


class AnEliteOnlyQuestIsAGroupsQuest(unittest.TestCase):
    def test_the_world_rows_make_the_quest_met_only_at_an_elite(self):
        quest_row = ladim_world().quest(LADIM)
        self.assertTrue(classquest._elite_only(quest_row))

    def test_a_quester_near_the_quests_level_is_not_offered_it(self):
        cat = ladim_world()
        for level in (25, 28, 30, 34):
            self.assertFalse(questers.open_to(cat, at(level), LADIM), level)
            self.assertNotIn(LADIM, questers.in_reach(cat, at(level), DUSKWOOD))

    def test_a_quester_that_outlevels_it_by_the_solo_gap_takes_it(self):
        cat = ladim_world()
        level = 25 + classquest.OVERLEVEL_SOLO_GAP
        self.assertTrue(questers.open_to(cat, at(level), LADIM))

    def test_the_same_quest_with_a_plain_dropper_is_offered_as_before(self):
        cat = ladim_world(rank=0)
        self.assertFalse(classquest._elite_only(cat.quest(LADIM)))
        self.assertTrue(questers.open_to(cat, at(28), LADIM))


if __name__ == "__main__":
    unittest.main()
