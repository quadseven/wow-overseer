"""The live probe of #4474, on rows from before its fix and after it."""

import unittest

from _probe_world import COMPLETE, HANDED_IN, INCOMPLETE, REFUSED, World
from fixprobes.pr4474 import PROBE
from fixproof import LIVE, NO_EFFECT

NO_ITEM, EARLY_NO_ITEM, GIVES_ITEM, GIVES_CHOICE = 8254, 1525, 7669, 7639


class HandInWithNoItem(unittest.TestCase):
    """#4474: a hand-in asks bag room only for the items the quest gives."""

    def world(self):
        world = World(self, PROBE)
        world.quest(GIVES_ITEM, 58, 64, RewardItem1=18746)
        world.quest(GIVES_CHOICE, 60, 2, RewardChoiceItemID1=5178)
        world.seat(1, "Amber", {NO_ITEM: COMPLETE, GIVES_ITEM: COMPLETE})
        world.seat(2, "Birch", {NO_ITEM: INCOMPLETE, GIVES_CHOICE: COMPLETE})
        return world

    def test_before_the_fix_it_reads_no_effect_and_shows_who_waits(self):
        world = self.world()
        # A refused one, one that gives an item, and a member that has no seat.
        world.row("classquest", "Amber", 1, "turnin quest:8254", REFUSED)
        world.row("classquest", "Amber", 1, "turnin quest:7669", HANDED_IN)
        world.row("classquest", "Birch", 1, "turnin quest:7639", HANDED_IN)
        world.row("classquest", "Cedar", 1, "turnin quest:8254", HANDED_IN)
        self.assertEqual(world.counts(), (1, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(world.shown(), ["Amber"])

    def test_after_a_seats_hand_in_at_any_level_it_reads_live(self):
        world = self.world()
        world.row(
            "classquest", "Birch", 1, "turnin quest:%d" % EARLY_NO_ITEM, HANDED_IN
        )
        self.assertEqual(world.counts(), (1, 1))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
