"""Direct unit tests for `pvpgear.parse_override` (#4008).

`parse_override` reads the `PVP_BG_MIN_PER_TEAM` override ("wsg=5,ab=8") as a
{battleground key: players a team needs} map. A part that names no battleground
or no positive number is ignored, the key is read case-insensitively, and a
repeated key keeps its last value. The function itself does not change; this
module only names it.

Every bad input is asserted individually, so no bad part can vanish into an
empty aggregate and hide a parsing error.

Run:
    uv run --no-project --python 3.12 --with-requirements tests/requirements.txt \
        python3 -m unittest tests.test_pvp_override tests.test_pvp_cohort -v
"""

import unittest

import pvpgear


def parsed(text):
    return pvpgear.parse_override(text)


class TestParseOverrideReadsEachNamedBattleground(unittest.TestCase):
    def test_wsg_and_ab(self):
        self.assertEqual(parsed("wsg=5,ab=8"), {"wsg": 5, "ab": 8})

    def test_case_insensitive_key_and_spaces(self):
        self.assertEqual(parsed(" WSG = 5 , av=40"), {"wsg": 5, "av": 40})


class TestParseOverrideIgnoresANumberThatIsNotAPositiveWholeCount(unittest.TestCase):
    def test_zero_is_ignored(self):
        self.assertEqual(parsed("wsg=0"), {})

    def test_negative_is_ignored(self):
        self.assertEqual(parsed("ab=-3"), {})

    def test_non_decimal_is_ignored(self):
        self.assertEqual(parsed("av=x"), {})

    def test_multiple_equals_is_ignored(self):
        self.assertEqual(parsed("ab=8=9"), {})

    def test_decimal_is_ignored(self):
        self.assertEqual(parsed("av=10.5"), {})


class TestParseOverrideIgnoresAnUnknownBattlegroundOrAnEmptyValue(unittest.TestCase):
    def test_unknown_battleground_is_ignored(self):
        self.assertEqual(parsed("eots=5"), {})

    def test_empty_value_is_ignored(self):
        self.assertEqual(parsed("wsg="), {})

    def test_empty_string_is_ignored(self):
        self.assertEqual(parsed(""), {})

    def test_none_is_ignored(self):
        self.assertEqual(parsed(None), {})


class TestParseOverrideKeepsTheLastOfARepeatedKey(unittest.TestCase):
    def test_repeated_key_keeps_last(self):
        self.assertEqual(parsed("wsg=5,wsg=7"), {"wsg": 7})


if __name__ == "__main__":
    unittest.main()
