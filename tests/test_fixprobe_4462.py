"""The live probe of #4462, on rows from before its fix and after it."""

import unittest

from _probe_world import World
from fixprobes.pr4462 import PROBE
from fixproof import LIVE, NO_EFFECT


class DoorThatShouldRest(unittest.TestCase):
    """#4457: a guild is not sent back to a door it has just lost twice."""

    def world(self):
        return World(self, PROBE)

    def test_a_guild_sent_back_after_every_loss_reads_no_effect(self):
        world = self.world()
        # Two hours apart: the third run on is formed at a door that should rest.
        for n in range(10):
            world.asked(2 * n, "wiped", 20)
        self.assertEqual(world.counts(), (10, 8))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_a_guild_that_leaves_the_door_alone_reads_live(self):
        world = self.world()
        # Two losses, then one try each time the twelve hours are over.
        for hour in (0, 2, 16, 30, 44):
            world.asked(hour, "wiped", 20)
        for n in range(150):
            world.asked(n * 0.3, "cleared", 1, keyword="uldaman")
        self.assertEqual(world.counts(), (155, 0))
        self.assertEqual(world.verdict(), LIVE)

    def test_only_a_costly_loss_behind_two_others_is_counted(self):
        for name, runs in {
            "one loss before it": [(0, "wiped", 20), (2, "wiped", 20)],
            "a clear between": [
                (0, "wiped", 20),
                (2, "cleared", 9),
                (4, "wiped", 20),
                (6, "wiped", 20),
            ],
            "it cost four deaths": [
                (0, "wiped", 20),
                (2, "wiped", 20),
                (4, "stalled", 4),
            ],
            "it cleared": [(0, "wiped", 20), (2, "wiped", 20), (4, "cleared", 9)],
            "the rest was over": [(0, "wiped", 20), (2, "wiped", 20), (15, "wiped", 9)],
        }.items():
            with self.subTest(name):
                world = self.world()
                for run in runs:
                    world.asked(*run)
                self.assertEqual(world.counts()[1], 0)

    def test_another_guilds_losses_are_not_this_ones(self):
        world = self.world()
        world.asked(0, "wiped", 20)
        world.asked(2, "wiped", 20)
        world.asked(4, "wiped", 20, guild="Pines")
        self.assertEqual(world.counts(), (3, 0))


if __name__ == "__main__":
    unittest.main()
