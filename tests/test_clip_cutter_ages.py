"""Direct unit tests for `clipcutter.ages_of` (#4004).

`ages_of(raw_ages, paths)` parses a poll's `ages=path:seconds,...` value into
`(ages, None)` or refuses the whole poll with `(None, (400, {"error": ...}))`.
Three refusal rules are pinned: a path the poll does not name or names twice, an
item with no colon, and an age that is not a whole number of ASCII seconds from
0 to `MAX_SEGMENT_AGE`. Each test pairs an assertion with a one-line mutation
that must fail it.

The function itself does not change; this module only names it.

Run:
    uv run --no-project --python 3.12 --with-requirements tests/requirements.txt \
        python3 -m unittest tests.test_clip_cutter_ages -v
"""

import unittest

import clipcutter


def aged(raw, paths=("a", "b")):
    return clipcutter.ages_of(raw, list(paths))


class TestAgesOfReadsEachNamedPath(unittest.TestCase):
    def test_a_and_b(self):
        self.assertEqual(aged("a:3,b:41"), ({"a": 3, "b": 41}, None))

    def test_b_zero(self):
        self.assertEqual(aged("b:0"), ({"b": 0}, None))

    def test_empty_value(self):
        self.assertEqual(aged(""), ({}, None))


class TestAgesOfRefusesAnUnnamedOrRepeatedPath(unittest.TestCase):
    def test_unnamed_path(self):
        self.assertEqual(aged("c:3")[0], None)
        self.assertEqual(aged("c:3")[1][0], 400)

    def test_repeated_path(self):
        self.assertEqual(aged("a:3,a:4")[0], None)
        self.assertEqual(aged("a:3,a:4")[1][0], 400)

    def test_no_colon_item(self):
        self.assertEqual(aged("a3")[0], None)
        self.assertEqual(aged("a3")[1][0], 400)


class TestAgesOfRefusesAnAgeOutsideWholeSeconds0ToMax(unittest.TestCase):
    def test_negative_age(self):
        self.assertEqual(aged("a:-1")[0], None)
        self.assertEqual(aged("a:-1")[1][0], 400)

    def test_decimal_age(self):
        self.assertEqual(aged("a:1.5")[0], None)
        self.assertEqual(aged("a:1.5")[1][0], 400)

    def test_empty_seconds(self):
        self.assertEqual(aged("a:")[0], None)
        self.assertEqual(aged("a:")[1][0], 400)

    def test_nondigit_seconds(self):
        self.assertEqual(aged("a:x")[0], None)
        self.assertEqual(aged("a:x")[1][0], 400)

    def test_age_beyond_max(self):
        self.assertEqual(
            aged("a:%d" % (clipcutter.MAX_SEGMENT_AGE + 1))[0], None
        )
        self.assertEqual(
            aged("a:%d" % (clipcutter.MAX_SEGMENT_AGE + 1))[1][0], 400
        )

    def test_non_ascii_digit(self):
        self.assertEqual(aged("a:\u0663")[0], None)
        self.assertEqual(aged("a:\u0663")[1][0], 400)

    def test_exactly_max_is_accepted(self):
        self.assertEqual(
            aged("a:%d" % clipcutter.MAX_SEGMENT_AGE),
            ({"a": clipcutter.MAX_SEGMENT_AGE}, None),
        )


if __name__ == "__main__":
    unittest.main()
