"""The live probe of #4465, on rows from before its fix and after it."""

import unittest

from _probe_world import World
from fixprobes.pr4465 import PROBE
from fixproof import LIVE, NO_EFFECT


class StandingStill(unittest.TestCase):
    """#4465: a pass starts more than the four steps every job shares."""

    def world(self, started):
        world = World(self, PROBE)
        for n in range(8):
            world.seat(n, "Seat%d" % n)
            world.db.execute("INSERT INTO guild_member VALUES (1, ?)", (n,))
        for hour in range(4):
            for n in range(started):
                action = "seat-bank-walk" if n % 2 else "sell-walk"
                world.row(action, "Seat%d" % n, hour)
        return world

    def test_the_shared_four_alone_read_no_effect(self):
        world = self.world(started=4)
        # A second row of one member, and jobs with allowances of their own.
        world.row("seat-destroy", "Seat0", 1)
        world.row("hearth", "Seat5", 1)
        world.row("level", "Seat6", 1)
        self.assertEqual(world.counts(), (4, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_a_fifth_member_started_reads_live(self):
        world = self.world(started=5)
        self.assertEqual(world.counts(), (4, 4))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
