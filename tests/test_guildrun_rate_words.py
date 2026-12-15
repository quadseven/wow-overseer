"""Singular pace units for a count of one in Rate.words.

`Rate.words()` in `guildrun.py` must say `about 1 minute a boss` and
`about 1 second a boss` for a count of one, not the plural forms, while
keeping every other count plural.
"""

import unittest

import guildrun


class GuildrunRateWordsTest(unittest.TestCase):
    def test_one_minute_a_boss_is_singular(self):
        self.assertTrue(
            guildrun.Rate(1, 1, 0, 0, 75, 1).words().endswith("; about 1 minute a boss")
        )
        self.assertTrue(
            guildrun.Rate(1, 1, 0, 0, 60, 1).words().endswith("; about 1 minute a boss")
        )
        self.assertTrue(
            guildrun.Rate(1, 1, 0, 0, 89, 1).words().endswith("; about 1 minute a boss")
        )

    def test_one_second_a_boss_is_singular(self):
        self.assertTrue(
            guildrun.Rate(2, 1, 3, 0, 1, 1).words().endswith("; about 1 second a boss")
        )

    def test_other_paces_and_records_keep_their_words(self):
        self.assertEqual(
            guildrun.Rate(4, 3, 2, 0, 600, 4).words(),
            "3 cleared of 4 runs (75%), 0.5 deaths a run; about 2 minutes a boss",
        )
        self.assertEqual(
            guildrun.Rate(1, 1, 0, 0, 90, 1).words(),
            "1 cleared of 1 run (100%), 0.0 deaths a run; about 2 minutes a boss",
        )
        self.assertEqual(
            guildrun.Rate(2, 2, 0, 0, 30, 1).words(),
            "2 cleared of 2 runs (100%), 0.0 deaths a run; about 30 seconds a boss",
        )
        self.assertEqual(guildrun.Rate(0, 0, 0).words(), "no runs yet")
        self.assertEqual(
            guildrun.Rate(3, 0, 0, 0, 0, 0).words(),
            "0 cleared of 3 runs (0%), 0.0 deaths a run",
        )


if __name__ == "__main__":
    unittest.main()
