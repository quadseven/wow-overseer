"""The decree that proves quest 354's live box names each step of the quest.

The first decree, quest-354-at-quest-level, was disproven on both arms with one
ledger check, so a failed arm could not say whether no hunt was asked for, a full
bag stopped it, nothing died, nothing was looted, or the hand-in never went through
(#3021).
"""

import pathlib
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads

DECREE_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
TICKET = 3021
STAGES = (
    "a-hunt-was-asked",
    "no-hunt-was-refused-for-a-full-bag",
    "a-dropper-was-killed",
    "a-required-item-was-looted",
    "quest-354-was-handed-in",
)
MINUTES_WANTED = 60


def decrees_proving_the_ticket():
    """(path, doc) of every decree whose proves names ticket #3021."""
    out = []
    for path in sorted(DECREE_DIR.glob("*.yaml")):
        doc = loads(path.read_text(encoding="utf-8"))
        if any(p.get("issue") == TICKET for p in doc.get("proves", [])):
            out.append((path, doc))
    return out


def minutes_of(duration):
    """The minutes in a decree duration like 45m or 1h."""
    text = str(duration)
    return 60 * int(text[:-1]) if text.endswith("h") else int(text[:-1])


class Quest354Decree(unittest.TestCase):
    def test_every_decree_proving_the_ticket_lints_strict(self):
        proven = decrees_proving_the_ticket()
        self.assertTrue(proven)
        for path, _doc in proven:
            with self.subTest(decree=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(lint.lint_text(text), [])

    def test_one_decree_checks_each_stage_within_an_hour(self):
        for path, doc in decrees_proving_the_ticket():
            checks = [
                row
                for row in doc.get("observe", [])
                if row.get("role") == "check" and row.get("when") == "end"
            ]
            names = [str(row.get("name", "")) for row in checks]
            if not all(stage in names for stage in STAGES):
                continue
            with self.subTest(decree=path.name):
                self.assertGreaterEqual(minutes_of(doc["duration"]), MINUTES_WANTED)
                ledger = [
                    i
                    for i, c in enumerate(checks)
                    if "overseer_quest_ledger" in c["sql"]
                ]
                self.assertEqual(len(ledger), 1)
                for stage in STAGES:
                    self.assertLess(names.index(stage), ledger[0])
                return
        self.fail("no decree proving #%d names a check per stage %s" % (TICKET, STAGES))

    def test_the_hunt_checks_read_the_row_each_hunt_writes(self):
        for _path, doc in decrees_proving_the_ticket():
            for row in doc.get("observe", []):
                if row.get("name") in STAGES[:4]:
                    with self.subTest(check=row["name"]):
                        for creature, item in (
                            (1654, 2829),
                            (1655, 2828),
                            (1656, 2830),
                        ):
                            self.assertIn(
                                "hunt-spawn creature:%d item:%d count:1 "
                                % (creature, item),
                                row["sql"],
                            )

    def test_the_loot_check_asks_for_the_required_items(self):
        # loot_count counts every item off the corpse, cloth included.
        rows = [
            row
            for _path, doc in decrees_proving_the_ticket()
            for row in doc.get("observe", [])
            if row.get("name") == "a-required-item-was-looted"
        ]
        self.assertTrue(rows)
        for row in rows:
            self.assertNotIn("loot_count", row["sql"])
            for item in (2828, 2829, 2830):
                self.assertIn("'$.loot_items'), '%d')" % item, row["sql"])


if __name__ == "__main__":
    unittest.main()
