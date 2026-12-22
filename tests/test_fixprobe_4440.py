"""The live probe of #4440, on rows from before its fix and after it."""

import unittest

from _probe_world import LATER, NEVER, REFUSED, World
from fixprobes.pr4440 import PROBE
from fixproof import LIVE, NO_EFFECT


class SeatDestroy(unittest.TestCase):
    """#4440: a stack refused for good is not asked again."""

    def test_before_the_fix_it_reads_no_effect(self):
        world = World(self, PROBE)
        for hour in (1, 2, 3):
            world.row("seat-destroy", "Amber", hour, "destroy guid:7", NEVER)
        self.assertEqual(world.counts(), (1, 2))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_after_the_fix_it_reads_live(self):
        world = World(self, PROBE)
        world.row("seat-destroy", "Amber", 1, "destroy guid:7", NEVER)
        world.row("seat-destroy", "Birch", 1, "destroy guid:9", NEVER)
        self.assertEqual(world.counts(), (2, 0))
        self.assertEqual(world.verdict(), LIVE)

    def test_a_refusal_the_world_may_lift_may_be_asked_again(self):
        world = World(self, PROBE)
        world.row("seat-destroy", "Amber", 1, "destroy guid:7", LATER)
        world.row("seat-destroy", "Amber", 2, "destroy guid:7", REFUSED)
        world.row("seat-destroy", "Birch", 1, "destroy guid:9", NEVER)
        world.row("seat-destroy", "Cedar", 2, "destroy guid:9", REFUSED)
        self.assertEqual(world.counts(), (1, 0))


if __name__ == "__main__":
    unittest.main()
