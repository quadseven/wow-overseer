"""The walk on after a death-loop hearth is asked again, and only so often (#2014).

The hearth step writes the walk on in the same instant as the hearth, and the
module refuses it while the hearth still holds the member. The resume
(guildjobs.death_loop_resume) asks again once the refusal's wait has passed;
this pins that it stops after RESUME_HELD_RETRIES asks. One ask can stand in
`recent` as several rows: the bridge writes one row per in-pass attempt of
the onward walk (LOOP_HEARTH_WALK_RETRIES, 30 seconds between attempts), and
the rows of one ask count once (RESUME_ASK_BURST_MINUTES) — read on the live
realm on 2026-12-08, Krog's walk on after its 13:33 hearth stood as three held
rows written within 72 seconds, all three counted against the bound, and the
member stood walk-less at its home until its own wandering took it back into
the zone it had just escaped.
"""

import unittest

from test_guildjobs_death_loop_resume import (
    at_home,
    hearthed,
    refused_walk,
    resume,
)

BOUND = 3


class TheWalkAfterTheHearth(unittest.TestCase):
    def test_a_walk_refused_as_held_is_sent_again_once_the_wait_passes(self):
        self.assertIsNotNone(resume(at_home(), (hearthed(30), refused_walk(29)))[0])

    def test_the_retry_is_bounded_when_the_hold_never_lifts(self):
        refusals = tuple(refused_walk(40 - 7 * i) for i in range(BOUND))
        self.assertIsNone(resume(at_home(), (hearthed(45),) + refusals))

    def test_one_fewer_refusal_still_retries(self):
        refusals = tuple(refused_walk(40 - 7 * i) for i in range(BOUND - 1))
        self.assertIsNotNone(resume(at_home(), (hearthed(45),) + refusals)[0])

    def test_refusals_from_before_the_landed_hearth_are_not_counted(self):
        old = tuple(refused_walk(80 + i) for i in range(BOUND))
        self.assertIsNotNone(resume(at_home(), (hearthed(30),) + old)[0])

    def test_the_in_pass_retry_rows_of_one_ask_count_once(self):
        # The bridge writes one row per in-pass attempt of the onward walk,
        # 30 seconds apart: three held rows within two minutes of each other
        # are one ask, and the resume asks again while the member still
        # stands safe at its home.
        burst = tuple(refused_walk(40 - i) for i in range(BOUND))
        self.assertIsNotNone(resume(at_home(), (hearthed(45),) + burst)[0])

    def test_asks_a_pass_apart_are_counted_separately(self):
        # Two asks stand at least one guild jobs pass (900 seconds) apart:
        # rows spaced wider than RESUME_ASK_BURST_MINUTES are their own asks,
        # so the bound still closes on a hold that never lifts.
        asks = tuple(refused_walk(45 - 15 * i) for i in range(BOUND))
        self.assertIsNone(resume(at_home(), (hearthed(50),) + asks))

    def test_a_slow_ask_whose_retries_drift_still_counts_once(self):
        # Answer latency can stretch a burst past one minute of ages; rows
        # within the burst window of their ask are still that ask.
        burst = (refused_walk(40), refused_walk(39), refused_walk(37))
        self.assertIsNotNone(resume(at_home(), (hearthed(45),) + burst)[0])


if __name__ == "__main__":
    unittest.main()
