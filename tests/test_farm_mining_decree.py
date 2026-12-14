"""The farm:mining decree proves the gathering-tool fix, not the strategy grant.

The ticket (#2466) first pinned 6b1445a, which granted the gather and loot
strategies on a farm job. Its proving treatment received the farm order and
still gained no Mining, so that merge is not the change a rerun can isolate:
a control from before it differs from a current treatment by everything
since. The gathering-tool fix (e4f6cfc, a farm order buys the trade tool a
member is missing) landed after that failed run, and the ticket's remaining
box is a valid run against it. The cast is unchanged: Mining 5 of 75 with
the Mining spell, bag room and position, and no level, gold, gear or item.
"""

import pathlib
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads

DECREE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "decrees"
    / "farm-job-grants-gather-and-loot-strategies.yaml"
)
TOOL_FIX = "e4f6cfc37031d4cd78f1e8ddf36a9ac6f923f058"
BOX = (
    "A valid proving run shows a farm:mining family gain Mining skill "
    "in treatment while control fails."
)


class FarmMiningDecree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DECREE.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)

    def test_it_lints_and_carries_the_remaining_box_as_written(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 2466, "criterion": BOX}],
        )

    def test_the_fix_is_the_gathering_tool_merge_not_the_strategy_grant(self):
        self.assertEqual(
            self.doc["fix"],
            {"repo": "quadseven/wow-overseer", "commit": TOOL_FIX},
        )

    def test_the_cast_and_ceiling_are_unchanged(self):
        cast = self.doc["cast"][0]
        self.assertEqual(cast["who"], "family:zug")
        self.assertEqual(cast["set"]["skills"], {"Mining": {"value": 5, "max": 75}})
        self.assertEqual(cast["set"]["spells_add"], [2575])
        self.assertEqual(cast["set"]["free_backpack_slots"], 4)
        self.assertIn("no level, gold, gear or item", cast["ceiling"])
        self.assertEqual(
            self.doc["act"][0]["roster"], {"who": "family:zug", "job": "farm:mining"}
        )

    def test_the_check_is_a_mining_rise_over_the_seeded_five(self):
        by_name = {o["name"]: o for o in self.doc["observe"]}
        rose = by_name["a-mining-number-rose"]
        self.assertEqual(rose["role"], "check")
        self.assertIn("skill = 186 AND value > 5", rose["sql"])
        self.assertEqual(
            by_name["the-farm-order-was-delivered"]["role"], "precondition"
        )


if __name__ == "__main__":
    unittest.main()
