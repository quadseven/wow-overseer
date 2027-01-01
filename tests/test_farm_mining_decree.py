"""The farm:mining decree proves the gathering-tool fix, not the strategy grant.

The ticket (#2466) first pinned 6b1445a, which granted the gather and loot
strategies on a farm job. Its proving treatment received the farm order and
still gained no Mining, so that merge is not the change a rerun can isolate:
a control from before it differs from a current treatment by everything
since. The gathering-tool fix (e4f6cfc, a farm order buys the trade tool a
member is missing) landed after that failed run, and the ticket's remaining
box is a valid run against it. The cast is Mining 5 of 75 with the Mining
spell, bag room and position, and no level, gold, gear or item.

The three farm:mining decrees (#2466, #2479, #2482) must also start with room
to mine: the farm planner answers TOWN, before any walk, while a member has no
more than GATHER_MIN_FREE_SLOTS free slots.
"""

import pathlib
import re
import unittest

import farmjob
import gatheraim
from ephemeral import lint
from ephemeral.miniyaml import loads

DECREES = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
DECREE = DECREES / "farm-job-grants-gather-and-loot-strategies.yaml"
REACH = DECREES / "farm-order-covers-the-leader-and-nearby-members.yaml"
DWELL = DECREES / "farm-dwells-and-picks-copper-ore.yaml"
# What a miner picks up on the way before the ore: a pick bought for the order,
# and a stack each of ore, stone, gem and creature loot.
PICKED_UP = 5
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
        self.assertEqual(cast["set"]["free_backpack_slots"], 12)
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


class NoLetterSendsTheFamilyAway(unittest.TestCase):
    def test_each_decree_starts_only_when_nobody_has_mail(self):
        """A seed that did not empty the mailboxes is INVALID, never red."""
        for path in (DECREE, REACH, DWELL):
            with self.subTest(decree=path.stem):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(lint.lint_text(text), [])
                by_name = {o["name"]: o for o in loads(text)["observe"]}
                check = by_name["nobody-has-mail"]
                self.assertEqual(
                    (check["role"], check["when"]), ("precondition", "start")
                )
                self.assertIn("FROM mail WHERE receiver IN (@cast)", check["sql"])
                self.assertEqual(check["expect"], {"scalar": "= 0"})

    def test_what_is_under_trial_is_not_seeded(self):
        """The tool purchase is the fix, so a pick in both arms would hide it."""
        seeded = loads(DECREE.read_text(encoding="utf-8"))["cast"][0]["set"]
        self.assertNotIn("items", seeded)


class FarmMiningDecreesLeaveRoomToMine(unittest.TestCase):
    """The seed frees the slots first and then puts each item in one of them
    (ephemeral/compiler.py `_member`), so a seeded pick costs a freed slot."""

    def starting_room(self, path):
        seeded = loads(path.read_text(encoding="utf-8"))["cast"][0]["set"]
        return seeded["free_backpack_slots"] - len(seeded.get("items") or [])

    def test_the_family_may_still_gather_after_its_first_loot(self):
        for path in (DECREE, REACH, DWELL):
            with self.subTest(decree=path.stem):
                room = self.starting_room(path) - PICKED_UP
                self.assertEqual(gatheraim.bags_block_gathering({"Miner": room}), "")

    def test_four_slots_less_a_seeded_pick_is_a_family_sent_to_town(self):
        # The room the first decrees started with, and why no vein was mined.
        self.assertIn(
            "yields the travel column", gatheraim.bags_block_gathering({"Miner": 3})
        )


class FarmReachDecree(unittest.TestCase):
    def test_the_criterion_is_the_ticket_box_word_for_word(self):
        # The open box of #2479; only an exact match lets a proven run tick it.
        text = REACH.read_text(encoding="utf-8")
        self.assertEqual(lint.lint_text(text), [])
        self.assertEqual(
            loads(text)["proves"][0]["criterion"],
            "In a valid proving run, the farm order proceeds for the leader and "
            "nearby members while a scattered member has a different job, and at "
            "least one covered member gains Mining skill or Copper Ore; control "
            "fails and treatment passes.",
        )


class FarmDwellDecree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DWELL.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)
        cls.logs = {
            o["name"]: o["log"]["pattern"] for o in cls.doc["observe"] if "log" in o
        }

    def test_it_lints_and_seeds_the_tool_the_order_needs(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["cast"][0]["set"]["items"], [{"name": "Mining Pick", "count": 1}]
        )

    def line(self, seconds):
        """The bridge's line for a leader who has stood at a vein `seconds`."""
        here = {"map_id": 1, "zone_id": 17, "pos_x": 0.0, "pos_y": 0.0}
        vein = gatheraim.Spawn(map_id=1, x=0.0, y=0.0, z=0.0, zone_id=17, lock_id=38)
        far = gatheraim.Spawn(map_id=1, x=300.0, y=0.0, z=0.0, zone_id=17, lock_id=38)
        reads = farmjob.Reads(
            skills={},
            levels={},
            leader_at=here,
            spawns=(vein, far),
            zone_levels={},
            stood_since=1000.0,
            now=1000.0 + seconds,
        )
        step = farmjob._hop([vein, far], reads, "mining skill", 17)
        return f"farm: family Zug {step.action}: {step.line}"

    def test_a_dwell_that_only_began_does_not_count(self):
        # Run 5a17fb logged "0 of 120 seconds" twice and never stayed.
        dwell = self.logs["the-bridge-logged-a-dwell-at-a-node"]
        self.assertIsNone(re.search(dwell, self.line(0)))
        for seconds in (60, 99, 119):
            self.assertIsNotNone(re.search(dwell, self.line(seconds)))

    def test_the_hop_after_the_full_dwell_counts(self):
        hop = self.logs["the-family-hopped-after-the-dwell"]
        self.assertIsNone(re.search(hop, self.line(119)))
        self.assertIsNotNone(re.search(hop, self.line(120)))


if __name__ == "__main__":
    unittest.main()
