"""Direct tests for meter._int with infinite numbers and for meter.normalize
on a member with an infinite count.

These pin the refusal behavior that infinite floats escape _int as an
OverflowError and out of normalize to the meter route.
"""

import unittest

import meter


class TestIntTakesDefaultForInfinity(unittest.TestCase):

    def test_an_infinite_count_takes_the_default(self):
        self.assertEqual(meter._int(float("inf"), -5), -5)
        self.assertEqual(meter._int(float("-inf"), -5), -5)

    def test_a_member_with_an_infinite_count_does_not_raise(self):
        result = meter.normalize(
            {
                "members": [
                    {
                        "name": "Ugga",
                        "damage": float("inf"),
                        "dps": 5,
                        "threat_pct": float("-inf"),
                    }
                ],
                "seconds": float("inf"),
            }
        )
        self.assertEqual(result["seconds"], 1)
        member = result["members"][0]
        self.assertEqual(member["damage"], 0)
        self.assertEqual(member["dps"], 5)
        self.assertEqual(member["threat_pct"], -1)

    def test_other_bad_counts_keep_their_defaults(self):
        self.assertEqual(meter._int(float("nan"), -5), -5)
        self.assertEqual(meter._int("inf", -5), -5)
        self.assertEqual(meter._int(None, -5), -5)
        self.assertEqual(meter._int(7.9, -5), 7)


if __name__ == "__main__":
    unittest.main()
