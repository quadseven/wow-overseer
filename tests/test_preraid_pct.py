"""Regressions for preraid._pct: a sub-10 chance that rounds to 10 is whole.

The check ran on the raw chance, so 9.96 and 9.99 each printed 10.0% in the
pre-raid plan instead of 10%. _pct now tests round(chance, 1) >= 10.

The expected percentages below are the ticket's worked examples
(acceptance criteria on quadseven/wow-overseer#4015) - the independent spec,
not values recomputed from round itself.
"""

import unittest

import preraid


class TestPct(unittest.TestCase):
    def test_a_chance_that_rounds_to_ten_is_whole(self):
        self.assertEqual("10%", preraid._pct(9.96))
        self.assertEqual("10%", preraid._pct(9.99))

    def test_a_chance_under_ten_keeps_one_decimal(self):
        self.assertEqual("9.9%", preraid._pct(9.94))
        self.assertEqual("0.5%", preraid._pct(0.5))
        # The boundary: round(9.95, 1) is 9.9 (banker's rounding on the
        # float), still under 10, so it keeps one decimal place.
        self.assertEqual("9.9%", preraid._pct(9.95))

    def test_a_chance_of_ten_or_more_is_whole(self):
        self.assertEqual("10%", preraid._pct(10))
        self.assertEqual("12%", preraid._pct(12.4))
        self.assertEqual("100%", preraid._pct(99.6))
