"""The live probe of #4480, on rows from before its fix and after it."""

import unittest

import crosshold
from _probe_world import World
from fixprobes.pr4480 import PROBE
from fixproof import LIVE, NO_EFFECT

RIDE = "ride-to-stop map:1 x:6341.4 y:557.7"
LATE = '{"outcome":"timeout","reason":"%s","retry":true}' % crosshold.TIMED_OUT


class TheWaitAfterTwoTimeouts(unittest.TestCase):
    """#4480: a crossing that ran out of time twice in a row waits."""

    def setUp(self):
        self.world = World(self, PROBE)

    def late(self, name, *hours, command=RIDE, passes=("quester-cross",)):
        for n, hour in enumerate(hours):
            action = passes[n % len(passes)]
            self.world.row(
                action, name, hour, command, LATE, "", "unchanged", hour + 0.5
            )

    def landing(self, name, hour):
        self.world.row(
            "classquest-cross", name, hour, "cross-to-map map:0", "{}", "", "applied"
        )

    def test_before_the_fix_the_third_ride_began_inside_the_wait(self):
        self.late("Amber", 1, 3, 5, passes=("quester-cross", "classquest-cross"))
        self.assertEqual(self.world.counts(), (3, 1))
        self.assertEqual(self.world.verdict(), NO_EFFECT)

    def test_after_the_fix_the_third_ride_comes_after_the_wait(self):
        self.late("Amber", 1, 3, 6.6)
        # A landing between, another destination, and another member.
        self.late("Birch", 1, 3)
        self.landing("Birch", 4)
        self.late("Birch", 5)
        self.late("Cedar", 1, 3)
        self.late("Cedar", 4, command="cross-to-map map:0")
        for n in range(24):  # As many timeouts as in a day before the fix.
            self.late("Dogwood%d" % n, 4)
        self.assertEqual(self.world.counts()[1], 0)
        self.assertEqual(self.world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
