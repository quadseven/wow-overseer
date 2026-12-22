"""The live probe of #4476, on rows from before its fix and after it."""

import unittest

from _probe_world import REFUSED, World
from fixprobes.pr4476 import PROBE
from fixproof import LIVE, NO_EFFECT

MINUTE = 1 / 60


class TheWalkAshore(unittest.TestCase):
    """#4476: a crossing for a finished quest walks on when it lands."""

    def world(self, walks_after):
        """Two crossings, each landing 20 minutes on, and each member's walk so
        many minutes after its landing."""
        world = World(self, PROBE)
        for hour, (name, after) in enumerate(walks_after.items(), start=1):
            landed = hour + 20 * MINUTE
            world.row("classquest-cross", name, hour, status="applied", ended=landed)
            world.row("classquest-walk", name, landed + after * MINUTE)
        return world

    def test_before_the_fix_the_next_pass_walks_it_and_it_reads_no_effect(self):
        world = self.world({"Amber": 10, "Birch": 25})
        # A crossing that did not land, and a walk by another member.
        world.row("classquest-cross", "Cedar", 5, "", REFUSED, "", "error", ended=5)
        world.row("classquest-walk", "Cedar", 5.005)
        world.row("classquest-walk", "Dogwood", 1 + 20.1 * MINUTE)
        self.assertEqual(world.counts(), (2, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_after_the_fix_it_reads_live(self):
        world = self.world({"Amber": 0.2, "Birch": 0.5})
        self.assertEqual(world.counts(), (2, 2))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
