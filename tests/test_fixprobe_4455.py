"""The live probe of #4455, on rows from before its fix and after it."""

import unittest

from _probe_world import REFUSED, World
from fixprobes.pr4455 import PROBE
from fixproof import LIVE, NO_EFFECT


class BelowAHeldClassStep(unittest.TestCase):
    """#4455: a member whose class crossing is given up gets the rung below."""

    AT_THE_CAP = '{"reason":"the realm already has as many crossings as it allows"}'

    def world(self, served, held=20):
        world = World(self, PROBE)
        for n in range(held):
            for ask in range(5):
                world.row(
                    "classquest-cross",
                    "Seat%d" % n,
                    ask,
                    result=self.AT_THE_CAP,
                    status="error",
                )
        for n in range(served):
            world.row("seat-bank-walk", "Seat%d" % n, 5)
        return world

    def test_before_the_fix_it_reads_no_effect_and_shows_who_was_held(self):
        world = self.world(served=0)
        # Before the hold, past its three hours, or a job of another kind.
        world.row("seat-bank-walk", "Seat1", 3)
        world.row("sell-walk", "Seat2", 8)
        world.row("classquest-walk", "Seat3", 5)
        self.assertEqual(world.counts(), (20, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertTrue(set(world.shown()) <= {"Seat%d" % n for n in range(20)})

    def test_at_the_old_rate_it_reads_no_effect(self):
        self.assertEqual(self.world(served=9).verdict(), NO_EFFECT)

    def test_after_the_fix_it_reads_live(self):
        world = self.world(served=14)
        world.row("hearth", "Seat14", 5)
        self.assertEqual(world.counts(), (20, 15))
        self.assertEqual(world.verdict(), LIVE)

    def test_four_refusals_or_a_refusal_of_another_kind_is_no_hold(self):
        world = World(self, PROBE)
        for ask in range(4):
            world.row(
                "classquest-cross", "Amber", ask, "", self.AT_THE_CAP, "", "error"
            )
        for ask in range(5):
            world.row("classquest-cross", "Birch", ask, "", REFUSED, "", "error")
        self.assertEqual(world.counts(), (0, 0))


if __name__ == "__main__":
    unittest.main()
