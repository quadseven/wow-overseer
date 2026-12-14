"""The bank forecast names a price in gold, silver and copper: `5s 47c`.

Read-only on the dev realm, 2026-10-10: the model never spends copper, and
`money` only formats what copper it is given. Zero and negative amounts read
as `0c`; a single denomination shows alone; empty ones are dropped; and all
three show together when each has a share.
"""

import unittest

import bankforecast as bf


class AMoneyReadShowsItsDenominations(unittest.TestCase):
    def test_zero_and_negative_read_zero_copper(self):
        self.assertEqual("0c", bf.money(0))
        self.assertEqual("0c", bf.money(-5))

    def test_copper_only(self):
        self.assertEqual("13c", bf.money(13))

    def test_empty_denominations_are_dropped(self):
        self.assertEqual("5s 47c", bf.money(547))
        self.assertEqual("1g 2s", bf.money(10200))

    def test_all_three_denominations(self):
        self.assertEqual("1g 2s 3c", bf.money(10203))
        self.assertEqual("12g 34s 56c", bf.money(123456))


if __name__ == "__main__":
    unittest.main()
