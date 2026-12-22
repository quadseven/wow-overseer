"""The live probe of #4461, on rows from before its fix and after it."""

import unittest

from _probe_world import STANDS_THERE, World
from fixprobes.pr4461 import PROBE
from fixproof import LIVE, NO_EFFECT


class EveryHearth(unittest.TestCase):
    """#4461: no pass asks a hearth of a member standing at its bind."""

    def world(self):
        world = World(self, PROBE)
        for n in range(220):
            world.row("hearth", "Amber", 1 + n / 10, result="{}")
        return world

    def test_before_the_fix_it_reads_no_effect_whoever_asked(self):
        world = self.world()
        world.death("Birch", 4)
        world.row("hearth", "Birch", 5, result=STANDS_THERE)
        world.row("hearth", "Cedar", 6, result=STANDS_THERE, source="strand-hearth")
        self.assertEqual(world.counts(), (222, 2))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(set(world.shown()), {"Birch", "Cedar"})

    def test_after_the_fix_it_reads_live(self):
        self.assertEqual(self.world().verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
