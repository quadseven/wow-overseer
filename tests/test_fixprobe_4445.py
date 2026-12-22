"""The live probe of #4445, on rows from before its fix and after it."""

import unittest

from _probe_world import COMPLETE, HANDED_IN, INCOMPLETE, REFUSED, World
from fixprobes.pr4445 import PROBE
from fixproof import LIVE, NO_EFFECT


class LateClassQuest(unittest.TestCase):
    """#4445: a complete class quest past the classic cap is handed in."""

    def world(self):
        world = World(self, PROBE)
        world.seat(1, "Amber", {8254: COMPLETE})
        world.seat(2, "Birch", {8254: INCOMPLETE, 1525: COMPLETE, 7848: COMPLETE})
        return world

    def test_before_the_fix_it_reads_no_effect_and_shows_who_waits(self):
        world = self.world()
        world.row("classquest", "Birch", 1, "turnin quest:1525", HANDED_IN)
        world.row("classquest", "Amber", 1, "turnin quest:8254", REFUSED)
        self.assertEqual(world.counts(), (1, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(world.shown(), ["Amber"])

    def test_after_a_hand_in_it_reads_live(self):
        world = self.world()
        world.row("classquest", "Cedar", 1, "turnin quest:8254", HANDED_IN)
        self.assertEqual(world.counts(), (1, 1))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
