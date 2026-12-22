"""The live probe of #4459, on rows from before its fix and after it."""

import unittest

from _probe_world import REFUSED, World
from fixprobes.pr4459 import PROBE
from fixproof import LIVE, NO_EFFECT


class CrossingCap(unittest.TestCase):
    """#4459: no planner asks for a crossing the realm has no room for."""

    FULL = '{"reason":"the realm already has as many crossings as it allows"}'

    def world(self, refused):
        world = World(self, PROBE)
        for n in range(40):
            action = ("classquest-cross", "train-cross", "level-cross")[n % 3]
            world.row(action, "Seat%d" % n, 1, "cross-to-map map:1", "{}")
        for n in range(refused):
            command = ("cross-to-map map:0", "ride-to-stop map:1 x:1.0 y:2.0")[n % 2]
            world.row("quester-cross", "Seat%d" % (n % 40), 5, command, self.FULL)
        return world

    def test_at_the_old_rate_it_reads_no_effect(self):
        world = self.world(refused=149)
        self.assertEqual(world.counts(), (40, 149))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_with_the_slots_counted_it_reads_live(self):
        self.assertEqual(self.world(refused=0).verdict(), LIVE)
        self.assertEqual(self.world(refused=24).verdict(), LIVE)
        self.assertEqual(self.world(refused=25).verdict(), NO_EFFECT)

    def test_another_refusal_and_another_row_are_left_out(self):
        world = World(self, PROBE)
        world.row("level-cross", "Amber", 1, "cross-to-map map:1", REFUSED)
        world.row("classquest-walk", "Birch", 1, "walk-to-spawn creature:7", self.FULL)
        self.assertEqual(world.counts(), (1, 0))


if __name__ == "__main__":
    unittest.main()
