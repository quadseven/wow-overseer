"""The live probe of #4439, on rows from before its fix and after it."""

import unittest

from _probe_world import STANDS_THERE, World
from fixprobes.pr4439 import PROBE
from fixproof import LIVE, NO_EFFECT


class StoodStillHearth(unittest.TestCase):
    """#4439: no hearth is asked of a member standing at its bind."""

    def world(self, pointless):
        world = World(self, PROBE)
        for n in range(20):
            world.row("hearth", "Amber", 1 + n / 10, result="{}")
        for _ in range(pointless):
            world.row("hearth", "Birch", 5, result=STANDS_THERE)
        return world

    def test_before_the_fix_it_reads_no_effect_and_shows_the_member(self):
        world = self.world(pointless=2)
        self.assertEqual(world.counts(), (22, 2))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(world.shown(), ["Birch", "Birch"])

    def test_after_the_fix_it_reads_live(self):
        self.assertEqual(self.world(pointless=0).verdict(), LIVE)

    def test_the_death_loops_hearth_is_another_path(self):
        world = self.world(pointless=0)
        world.death("Cedar", 5)
        world.row("hearth", "Cedar", 6, result=STANDS_THERE)
        self.assertEqual(world.counts(), (20, 0))
        # Three hours after its death a hearth is the stood-still one again.
        world.row("hearth", "Cedar", 8, result=STANDS_THERE)
        self.assertEqual(world.counts(), (21, 1))


if __name__ == "__main__":
    unittest.main()
