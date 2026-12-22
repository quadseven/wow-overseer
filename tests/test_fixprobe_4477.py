"""The live probe of #4477, on rows from before its fix and after it."""

import unittest

from _probe_world import REFUSED, World
from fixprobes.pr4477 import PROBE
from fixproof import LIVE, NO_EFFECT

MINUTE = 1 / 60


class TheNextBoat(unittest.TestCase):
    """#4477: a crossing that ends goes at once to a finished class quest."""

    def world(self, wait):
        """32 class quest crossings, each `wait` minutes after a trainer
        crossing ended."""
        world = World(self, PROBE)
        for n in range(32):
            start = 1 + n * 0.7
            end = start + 20 * MINUTE
            world.row("train-cross", "T%d" % n, start, "cross-to-map map:0", ended=end)
            begun = end + wait * MINUTE
            world.row(
                "classquest-cross",
                "C%d" % n,
                begun,
                "cross-to-map map:1",
                ended=begun + 10 * MINUTE,
            )
        return world

    def test_before_the_fix_the_boat_waits_for_a_pass_and_it_reads_no_effect(self):
        world = self.world(6)
        # A crossing turned down at once took no boat, and freed none.
        world.row(
            "classquest-cross", "Amber", 0.5, "cross-to-map map:1", REFUSED, "", "error"
        )
        world.row(
            "classquest-cross",
            "Birch",
            0.51,
            "cross-to-map map:1",
            ended=0.51 + 5 * MINUTE,
        )
        self.assertEqual(world.counts(), (33, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_after_the_fix_it_reads_live(self):
        world = self.world(2)
        self.assertEqual(world.counts(), (32, 32))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
