"""The live probe of #4442, on rows from before its fix and after it."""

import unittest

from _probe_world import INCOMPLETE, World
from fixprobes.pr4442 import PROBE
from fixproof import LIVE, NO_EFFECT


class AttuneWalk(unittest.TestCase):
    """#4442: the walk to the attunement giver has its own allowance."""

    def world(self, sent):
        world = World(self, PROBE)
        for n in range(20):
            world.seat(n, "Seat%d" % n)
        for n in range(sent):
            world.row("attune-walk", "Seat%d" % n, 1)
            world.row("attune-walk", "Seat%d" % n, 3)
        return world

    def test_at_the_old_rate_it_reads_no_effect(self):
        world = self.world(sent=9)
        self.assertEqual(world.counts(), (20, 9))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_with_the_walks_going_out_it_reads_live(self):
        self.assertEqual(self.world(sent=13).verdict(), LIVE)

    def test_a_crossing_is_not_the_walk_and_a_seat_with_the_quest_is_no_chance(self):
        world = World(self, PROBE)
        world.seat(1, "Amber", {7848: INCOMPLETE})
        world.seat(2, "Birch", done=(7487,))
        world.seat(3, "Cedar", level=54)
        world.seat(4, "Dale", continent=1)
        world.row("attune-cross", "Dale", 1)
        self.assertEqual(world.counts(), (0, 0))


if __name__ == "__main__":
    unittest.main()
