"""Quest 307's decree proves the chest pass, not the catalogue wording.

The ticket (#2735) reads item 2640 x4 from gameobject 271, Miners' League
Crates (loot 1677, 10 spawns), at QuestLevel 15. Its first decree pinned
774fe1c, which changed only questcatalogue.py and questtickets.py so a
ticket counts gameobject loot as a source, and both proving arms failed
the same way. The behaviour under proof is the quester chest pass
(d9e347c, questers.chest_spots), the same fix the quest 77, 151 and 808
chest decrees name. No giver is in the ticket and the crate has ten
spawns, so no anchor here can resolve to exactly one spawn; the decree
seeds no position rather than inventing one.
"""

import pathlib
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads

DECREE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "decrees"
    / "filthy-paws-quest-307-completable.yaml"
)
CHEST_PASS = "d9e347ce008eead0d121c4fda824846d56054713"
BOX = "Live: A quester can finish this quest, or the ticket says why no one can"


class FilthyPawsDecree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DECREE.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)

    def test_it_lints_strict_and_carries_the_live_box_as_written(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 2735, "criterion": BOX}],
        )

    def test_the_fix_is_the_chest_pass_not_the_catalogue_wording(self):
        self.assertEqual(
            self.doc["fix"],
            {"repo": "quadseven/wow-overseer", "commit": CHEST_PASS},
        )

    def test_the_cast_is_at_quest_level_with_bag_room_and_no_position(self):
        cast = self.doc["cast"][0]
        self.assertEqual(cast["who"], "Durga")
        self.assertEqual(cast["set"]["level"], 15)
        self.assertEqual(cast["set"]["quests"], {"307": "incomplete"})
        self.assertEqual(cast["set"]["free_backpack_slots"], 2)
        self.assertNotIn("at", cast["set"])
        self.assertIn("level 15 to 15", cast["ceiling"])
        self.assertIn("no items, gold, gear, or position", cast["ceiling"])

    def test_the_checks_name_the_crate_row_and_the_completed_ledger_row(self):
        by_name = {o["name"]: o for o in self.doc["observe"]}
        crate = by_name["the-quester-opened-a-miners-league-crate"]
        self.assertEqual(crate["role"], "check")
        self.assertIn("command = 'use-gameobject 271'", crate["sql"])
        self.assertIn("source = 'guildjobs:quester:Durga'", crate["sql"])
        done = by_name["quest-307-was-completed-in-ledger"]
        self.assertEqual(done["role"], "check")
        self.assertIn("state = 'completed'", done["sql"])
        for name in (
            "quest-307-was-never-rewarded",
            "no-completed-ledger-row-at-the-start",
        ):
            self.assertEqual(by_name[name]["role"], "precondition")
            self.assertEqual(by_name[name]["when"], "start")


if __name__ == "__main__":
    unittest.main()
