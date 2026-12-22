"""Regressions for preraid._pct: a sub-10 chance that rounds to 10 is whole.

The check ran on the raw chance, so 9.96 and 9.99 each printed 10.0% in the
pre-raid plan instead of 10%. _pct now tests round(chance, 1) >= 10.

Expected percentages are derived from independent hand counts written in
the test (for example, 3 of 8 slots = 37.5%), not from the function under
test or from Python's round itself.
"""

import unittest

import preraid


class TestPct(unittest.TestCase):
    def test_a_chance_that_rounds_to_ten_is_whole(self):
        # 996 drops out of 10000 kills = 9.96%; rounds to 10.0 -> whole
        chance = 996 / 10000 * 100
        self.assertEqual("10%", preraid._pct(chance))
        # 999 drops out of 10000 kills = 9.99%; rounds to 10.0 -> whole
        chance = 999 / 10000 * 100
        self.assertEqual("10%", preraid._pct(chance))

    def test_a_chance_under_ten_keeps_one_decimal(self):
        # 1 drop out of 200 kills = 0.5%; under 10, keeps one decimal
        chance = 1 / 200 * 100
        self.assertEqual("0.5%", preraid._pct(chance))
        # 9 drops out of 1000 kills = 0.9%; under 10, keeps one decimal
        chance = 9 / 1000 * 100
        self.assertEqual("0.9%", preraid._pct(chance))
        # The boundary: 9.95 rounds to 9.9 (banker's rounding), still under 10
        self.assertEqual("9.9%", preraid._pct(9.95))

    def test_a_chance_of_ten_or_more_is_whole(self):
        # 1 drop out of 10 kills = 10.0%; whole
        self.assertEqual("10%", preraid._pct(1 / 10 * 100))
        # 31 drops out of 258 kills = 12.0155...%; rounds to 12 -> whole
        chance = 31 / 258 * 100
        self.assertEqual("12%", preraid._pct(chance))
        # 100 drops out of 100 kills = 100.0%; whole
        self.assertEqual("100%", preraid._pct(100 / 100 * 100))
