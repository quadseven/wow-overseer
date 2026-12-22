"""The live probe of #4491, on rows from before its fix and after it."""

import unittest

from _probe_world import World
from fixprobes.pr4491 import PROBE
from fixproof import LIVE, NO_EFFECT

# The module's sentence, from its walk_refusals.json fixture.
BAD_GROUND = "the ground toward the trainer does not hold"


class NoGroundAgainOnTheSpot(unittest.TestCase):
    """#4491: a class walk that found no ground is not asked again on the spot."""

    def setUp(self):
        self.world = World(self, PROBE)

    def walk(self, name, hour, reason=BAD_GROUND, **told):
        self.world.trainer_walk(name, hour, reason, **told)

    def test_before_the_fix_the_same_spot_is_asked_every_three_hours(self):
        for n in range(8):
            self.walk("Amber", 3 * n)
        self.assertEqual(self.world.counts(), (8, 7))
        self.assertEqual(self.world.verdict(), NO_EFFECT)

    def test_after_the_fix_it_is_asked_once_a_day_or_from_elsewhere(self):
        for day in range(3):
            self.walk("Amber", 24.2 * day)
        self.walk("Birch", 1)
        self.walk("Birch", 4, x=60)
        self.assertEqual(self.world.counts(), (5, 0))
        self.assertEqual(self.world.verdict(), LIVE)

    def test_a_walk_that_ran_out_of_ground_on_the_way_counts_too(self):
        self.walk("Amber", 1, status="unchanged")
        self.walk("Amber", 4)
        self.assertEqual(self.world.counts(), (2, 1))

    def test_a_refusal_for_another_reason_is_left_out(self):
        self.walk("Amber", 1, reason="stopped getting nearer the trainer")
        self.walk("Amber", 4)
        self.assertEqual(self.world.counts(), (1, 0))


if __name__ == "__main__":
    unittest.main()
