"""Singular second unit for a count of one in agenda.span.

`agenda.span()` says `1 second` for a count of one instead of `1 seconds`,
matching the `1 minute`, `1 hour` and `1 day` the loop already produces.
"""

import unittest

import agenda


class AgendaSpanTest(unittest.TestCase):
    def test_one_second_reads_one_second(self):
        self.assertEqual(agenda.span(1), "1 second")

    def test_other_second_counts_keep_their_words(self):
        self.assertEqual(agenda.span(0), "0 seconds")
        self.assertEqual(agenda.span(2), "2 seconds")
        self.assertEqual(agenda.span(59), "59 seconds")

    def test_larger_units_keep_their_words(self):
        self.assertEqual(agenda.span(60), "1 minute")
        self.assertEqual(agenda.span(61), "1 minute")
        self.assertEqual(agenda.span(120), "2 minutes")
        self.assertEqual(agenda.span(3600), "1 hour")
        self.assertEqual(agenda.span(86400), "1 day")
        self.assertEqual(agenda.span(172800), "2 days")


if __name__ == "__main__":
    unittest.main()
