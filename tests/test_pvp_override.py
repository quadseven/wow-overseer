"""Direct unit tests for `pvpgear.parse_override` (#4008).

`parse_override` reads the `PVP_BG_MIN_PER_TEAM` override ("wsg=5,ab=8") as a
{battleground key: players a team needs} map. A part that names no battleground
or no positive number is ignored, the key is read case-insensitively, and a
repeated key keeps its last value. The function itself does not change; this
module only names it.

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
    def test_zero_negative_and_non_decimal(self):
        self.assertEqual(parsed("wsg=0,ab=-3,av=x"), {})

    def test_multiple_equals_and_decimal(self):
        self.assertEqual(parsed("ab=8=9"), {})
        self.assertEqual(parsed("av=10.5"), {})


class TestParseOverrideIgnoresAnUnknownBattlegroundOrAnEmptyValue(unittest.TestCase):
    def test_unknown_key_and_empty_value(self):
        self.assertEqual(parsed("eots=5,wsg="), {})

    def test_empty_string_and_none(self):
        self.assertEqual(parsed(""), {})
        self.assertEqual(parsed(None), {})


class TestParseOverrideKeepsTheLastOfARepeatedKey(unittest.TestCase):
    def test_repeated_key_keeps_last(self):
        self.assertEqual(parsed("wsg=5,wsg=7"), {"wsg": 7})


if __name__ == "__main__":
    unittest.main()
