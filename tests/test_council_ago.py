"""Direct tests for council.ago: singular minute and hour forms."""

import unittest

import council


class TestAgoSingularForms(unittest.TestCase):

    def test_a_minute_and_a_half_reads_one_minute(self):
        self.assertEqual(council.ago(90), "1 minute ago")
        self.assertEqual(council.ago(119), "1 minute ago")

    def test_an_hour_and_a_half_reads_one_hour(self):
        self.assertEqual(council.ago(5400), "1 hour ago")
        self.assertEqual(council.ago(7199), "1 hour ago")

    def test_other_counts_keep_their_words(self):
        self.assertEqual(council.ago(120), "2 minutes ago")
        self.assertEqual(council.ago(7200), "2 hours ago")
        self.assertEqual(council.ago(129600), "1 day ago")
        self.assertEqual(council.ago(172800), "2 days ago")

    def test_recent_and_unknown_ages(self):
        self.assertEqual(council.ago(0), "just now")
        self.assertEqual(council.ago(89), "just now")
        self.assertEqual(council.ago(-5), "just now")
        self.assertEqual(council.ago(None), "")


if __name__ == "__main__":
    unittest.main()
