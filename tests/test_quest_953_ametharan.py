"""The Fall of Ameth'Aran (quest 953, Darkshore, level 12): the required
creatures 17188 (The Lay of Ameth'Aran) and 17189 (The Fall of Ameth'Aran)
each have one spawn on the quest's map, so the quest can be finished.

The world rows name both creatures with one spawn each. The two-hour stall is
one quester's attempt, not a blocker: the quester can walk to each spawn and
complete the kill objective.
"""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest, spawn

DARKSHORE = 148
FALL_OF_AMETHARAN = 953
CREATURE_LAY = 17188
CREATURE_FALL = 17189
GIVER = 9002


def ametharan_world():
    row = quest(
        FALL_OF_AMETHARAN,
        DARKSHORE,
        12,
        min_level=9,
        title="The Fall of Ameth'Aran",
    )
    row.update(
        npc1=CREATURE_LAY,
        npc_count1=1,
        npc2=CREATURE_FALL,
        npc_count2=1,
    )
    giver_rows = [
        giver(FALL_OF_AMETHARAN, "start", 9901, GIVER, 0, 0),
        giver(FALL_OF_AMETHARAN, "end", 9901, GIVER, 0, 0),
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [
            spawn(9981, CREATURE_LAY, 250.0, 0.0, level=12, name="Ghost"),
            spawn(9982, CREATURE_FALL, 280.0, 0.0, level=12, name="Ghost"),
        ],
        [],
        [{"quest": FALL_OF_AMETHARAN, "kind": "creature", "entry": GIVER}],
        [ended(FALL_OF_AMETHARAN, GIVER)],
    )


def holder(**kw):
    base = dict(
        level=12,
        zone_id=DARKSHORE,
        quest_log={FALL_OF_AMETHARAN: questers.STATUS_INCOMPLETE},
        quest_progress={FALL_OF_AMETHARAN: 0},
        quest_item_objectives={FALL_OF_AMETHARAN: {}},
    )
    base.update(kw)
    return mirra(**base)


class AmetharanHasSpawnedCreatures(unittest.TestCase):
    def test_no_required_creature_is_unsourced(self):
        cat = ametharan_world()
        self.assertEqual(classquest.unsourced_items(cat.quest(FALL_OF_AMETHARAN)), ())

    def test_a_fresh_quester_can_take_it(self):
        cat = ametharan_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, FALL_OF_AMETHARAN))

    def test_kills_are_met_by_spawns(self):
        cat = ametharan_world()
        # _unmet is the source of truth: it checks every kill entry has a spawn
        # (line 1963) and no unsourced items (line 1965). The spawns 9981/9982
        # are counted against npc_count1/npc_count2, so _unmet must be False.
        self.assertFalse(classquest._unmet(cat.quest(FALL_OF_AMETHARAN)))


if __name__ == "__main__":
    unittest.main()
