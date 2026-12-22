"""The live probe of #4446, on rows from before its fix and after it."""

import unittest

from _probe_world import COMPLETE, INCOMPLETE, World
from fixprobes.pr4446 import PROBE
from fixproof import LIVE, NO_EFFECT


class CoreFragment(unittest.TestCase):
    """#4446: a party with a seeker reaches the Core Fragment."""

    PARTY = "Amber:tank:warrior:60,Birch:healer:priest:60"

    def test_a_cleared_run_without_the_fragment_reads_no_effect(self):
        world = World(self, PROBE)
        world.seat(1, "Birch", {7848: INCOMPLETE})
        world.run(1, self.PARTY)
        self.assertEqual(world.counts(), (1, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_a_seeker_with_the_fragment_reads_live(self):
        for has in ({"quests": {7848: COMPLETE}}, {"done": (7848,)}):
            with self.subTest(has=has):
                world = World(self, PROBE)
                world.seat(1, "Birch", **has)
                world.run(1, self.PARTY)
                self.assertEqual(world.counts(), (1, 1))
                self.assertEqual(world.verdict(), LIVE)

    def test_only_a_run_that_got_inside_with_a_seeker_is_a_chance(self):
        world = World(self, PROBE)
        world.seat(1, "Birch", {7848: INCOMPLETE})
        # "Birchy" is another member, whose name starts the same way.
        world.seat(2, "Amber")
        world.run(1, self.PARTY, inside=0)
        world.run(1, self.PARTY, keyword="scholomance")
        world.run(1, "Birchy:tank:warrior:60,Amber:dps:mage:60")
        self.assertEqual(world.counts(), (0, 0))


if __name__ == "__main__":
    unittest.main()
