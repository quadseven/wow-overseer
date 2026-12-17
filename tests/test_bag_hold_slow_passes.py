"""Slow passes do not restart a bag hold's clock (#3615).

The hold at the floor releases after
``bag_pressure.BAG_HOLD_STUCK_SECONDS`` with no slot gained, but a reading
more than ``BAG_HOLD_GAP_SECONDS`` after the last used to start a new hold.
That assumed the queue reads the bags every minute while it holds. It does
not always: a queue pass can run far longer than the gap, and a family on
another town errand returns from the campaign gate before its bags are
read at all. Every slow cycle therefore restarted the clock and the
45-minute exit never matured.

A gap alone is not evidence the hold ended. The gate reads the bags before
it admits a family, and a reading with nobody at the floor clears the
hold, so an unreleased hold whose member is still at the floor with no
gain is the same hold however slow the readings were. A released hold, or
a gap after which none of the held members is still at the floor,
still starts again.
"""

import unittest

import bag_pressure
import jobs
from test_bag_hold_exit import MEASURED, Clock, Log, World, _drive

WINDOW = bag_pressure.BAG_HOLD_STUCK_SECONDS
GAP = bag_pressure.BAG_HOLD_GAP_SECONDS
FULL = {"Ana": 0, "Ben": 9}
# One slow cycle: longer than the gap rule allows, well under the window.
SLOW = GAP + 400.0


def _held(previous, free, now, running=False):
    return bag_pressure.bag_hold_progress(previous, free, now, running=running)


class SlowReadingsKeepTheClock(unittest.TestCase):
    def test_readings_slower_than_the_gap_still_reach_the_exit(self):
        progress = _held(None, FULL, 0.0)
        now = 0.0
        while now < WINDOW:
            now += SLOW
            progress = _held(progress, FULL, now)
        self.assertEqual(0.0, progress.since)
        self.assertEqual(("Ana",), bag_pressure.bag_hold_stuck(progress))

    def test_short_of_the_window_a_slow_hold_is_still_held(self):
        progress = _held(_held(None, FULL, 0.0), FULL, SLOW)
        self.assertEqual((), bag_pressure.bag_hold_stuck(progress))
        self.assertEqual(0.0, progress.since)

    def test_a_gain_after_a_slow_gap_still_restarts_the_clock(self):
        progress = _held(None, FULL, 0.0)
        progress = _held(progress, {"Ana": 2, "Ben": 9}, SLOW)
        self.assertEqual(SLOW, progress.since)
        self.assertEqual((), bag_pressure.bag_hold_stuck(progress))

    def test_a_town_errand_delays_the_release_not_the_clock(self):
        # Readings during the errand are slow and the pass is running, so
        # the hold is not released under it; the first reading after the
        # errand ends releases it on the original clock.
        progress = _held(None, FULL, 0.0, running=True)
        now = 0.0
        while now < WINDOW:
            now += SLOW
            progress = _held(progress, FULL, now, running=True)
        self.assertEqual((), bag_pressure.bag_hold_stuck(progress))
        progress = _held(progress, FULL, now + SLOW)
        self.assertEqual(("Ana",), bag_pressure.bag_hold_stuck(progress))

    def test_nobody_at_the_floor_still_clears_the_hold(self):
        progress = _held(None, FULL, 0.0)
        self.assertIsNone(_held(progress, {"Ana": 8, "Ben": 9}, SLOW))

    def test_a_different_member_after_a_gap_starts_a_new_hold(self):
        progress = _held(None, FULL, 0.0)
        later = _held(progress, {"Ana": 9, "Ben": 0}, WINDOW + SLOW)
        self.assertEqual(WINDOW + SLOW, later.since)
        self.assertEqual((), bag_pressure.bag_hold_stuck(later))

    def test_a_released_hold_after_a_gap_starts_a_new_hold(self):
        progress = _held(None, FULL, 0.0)
        progress = _held(progress, FULL, WINDOW)
        self.assertEqual(("Ana",), bag_pressure.bag_hold_stuck(progress))
        later = _held(progress, FULL, WINDOW + GAP + 3600.0)
        self.assertEqual((), bag_pressure.bag_hold_stuck(later))


class AVeryLongGapStillReachesTheExit(unittest.TestCase):
    def test_the_first_reading_past_the_forget_bound_quests(self):
        # A gap so long the first reading after it is past the two-hour
        # forget bound: that reading releases the hold and sends the
        # family questing, instead of forgetting it in the same breath.
        world = World(MEASURED, jobs.TOWN_RUN)
        clock = Clock()
        drive, _ns = _drive(world, clock, Log())
        drive()
        clock.now += bag_pressure.BAG_HOLD_FORGET_SECONDS + 600.0
        _written, withheld = drive()
        self.assertIn("at the bag floor and no town pass has made room", withheld[0])
        self.assertEqual({jobs.DEFAULT}, set(world.jobs.values()))


if __name__ == "__main__":
    unittest.main()
