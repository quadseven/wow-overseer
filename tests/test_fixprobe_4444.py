"""The live probe of #4444, on rows from before its fix and after it."""

import unittest

import fixproof
from _probe_world import HANDED_IN, REFUSED, TAKEN, World
from fixprobes.pr4444 import PROBE
from fixproof import LIVE, NO_EFFECT


class AttuneOutcome(unittest.TestCase):
    """#4444: more seats reach the giver and take the quest."""

    def world(self, took):
        world = World(self, PROBE)
        for n in range(12):
            world.row("attune-walk", "Seat%d" % n, 1)
        for n in range(took):
            world.row("attune", "Seat%d" % n, 2, "take quest:7848", TAKEN)
        return world

    def test_at_the_old_rate_it_reads_no_effect_and_shows_seats_sent(self):
        world = self.world(took=6)
        self.assertEqual(world.counts(), (12, 6))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(len(world.shown()), fixproof.SHOWN)

    def test_with_more_seats_served_it_reads_live(self):
        world = self.world(took=7)
        world.row("attune", "Seat9", 2, "turnin quest:7848", HANDED_IN)
        self.assertEqual(world.verdict(), LIVE)

    def test_one_seat_taking_it_again_is_one_seat_and_a_refusal_is_none(self):
        world = self.world(took=1)
        world.row("attune", "Seat0", 5, "take quest:7848", TAKEN)
        world.row("attune", "Seat5", 5, "take quest:7848", REFUSED)
        self.assertEqual(world.counts(), (12, 1))


if __name__ == "__main__":
    unittest.main()
