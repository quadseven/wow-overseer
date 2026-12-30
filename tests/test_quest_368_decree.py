"""The decree that proves quest 368's live box names each stage of the quest.

Ticket #3147's live box is provable only in a proving world: quest 368 is level
9 and every live quester is far over its take band. The shipped decree
quest-368-at-quest-level was disproven on both arms with one ledger check at 45
minutes, so a failed arm could not say whether no hunt was asked for, no murloc
died, no scale dropped, or the hand-in never went through.

This suite holds the property the repin gives the ticket: among the decrees that
prove #3147's live box, at least one lints strict, gives the run an hour or
more, and carries an end check for each of the four stages before its ledger
check. The stage names and the one-hour window are hand-worked from the quest's
world rows (five scales at 40 percent is about a dozen kills; the nearest
in-band dropper is 670 yards from the giver; a hunt row runs at most 480
seconds), and from the shipped decree's single-check, 45-minute shape, which
fails this property and is why the repin exists.
"""

import pathlib
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads

DECREE_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
TICKET = 3147
STAGES = (
    "scale-hunt-was-asked",
    "a-murloc-was-killed-for-a-scale",
    "a-scale-was-looted",
    "quest-368-was-handed-in",
)
MINUTES_WANTED = 60


def decrees_proving_the_ticket():
    """(path, doc) of every decree whose proves names ticket #3147."""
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


class Quest368Decree(unittest.TestCase):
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

    def test_the_hunt_checks_read_the_row_the_scale_hunt_writes(self):
        for _path, doc in decrees_proving_the_ticket():
            for row in doc.get("observe", []):
                if row.get("name") in STAGES[:3]:
                    with self.subTest(check=row["name"]):
                        self.assertIn("item:2859 count:5", row["sql"])

    def test_the_loot_check_asks_for_the_scale(self):
        # loot_count counts every item off the corpse, cloth included.
        rows = [
            row
            for _path, doc in decrees_proving_the_ticket()
            for row in doc.get("observe", [])
            if row.get("name") == "a-scale-was-looted"
        ]
        self.assertTrue(rows)
        for row in rows:
            self.assertNotIn("loot_count", row["sql"])
            self.assertIn("'$.loot_items'), '2859')", row["sql"])


if __name__ == "__main__":
    unittest.main()
