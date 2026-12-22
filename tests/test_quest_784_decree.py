"""The decree that proves quest 784's live box names each kill objective.

Ticket #3676's live box is provable only in a proving world. The shipped
decree quest-784-at-quest-level was disproven on both arms with one ledger
check, so a failed arm could not say which of the quest's three kill
objectives never moved.

This suite holds what the repin adds: among the decrees that prove #3676,
one carries an end check per kill objective, in the quest's order and before
its ledger check, and runs longer than the disproven decree. The objectives
come from the ticket's world rows: 3128 (sailor), 3129 (marine) and 3192
(Benedict).
"""

import pathlib
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads

DECREE_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
TICKET = 3676
DISPROVEN = "quest-784-at-quest-level"
# The required creatures in the ticket's World rows, in the quest's order.
OBJECTIVES = (3128, 3129, 3192)


def decrees_proving_the_ticket():
    """id -> the parsed decree, for every decree whose proves names #3676."""
    out = {}
    for path in sorted(DECREE_DIR.glob("*.yaml")):
        doc = loads(path.read_text(encoding="utf-8"))
        if any(proves.get("issue") == TICKET for proves in doc.get("proves", [])):
            out[doc["id"]] = doc
    return out


def end_checks(doc):
    """The decree's end checks, in the order it lists them."""
    return [
        row
        for row in doc.get("observe", [])
        if row.get("role") == "check" and row.get("when") == "end"
    ]


class Quest784Decree(unittest.TestCase):
    def test_every_decree_proving_the_ticket_lints_strict(self):
        for name in decrees_proving_the_ticket():
            with self.subTest(decree=name):
                text = (DECREE_DIR / (name + ".yaml")).read_text(encoding="utf-8")
                self.assertEqual(lint.lint_text(text), [])

    def test_one_decree_checks_each_kill_objective_in_a_longer_window(self):
        decrees = decrees_proving_the_ticket()
        wanted = ["objective-%d-moved" % entry for entry in OBJECTIVES]
        named = [
            doc
            for doc in decrees.values()
            if set(wanted) <= {row["name"] for row in end_checks(doc)}
        ]
        self.assertEqual(1, len(named), "one decree checks every kill objective")
        checks = end_checks(named[0])
        # The order names the first objective that stalled, then the ledger.
        self.assertEqual(wanted, [row["name"] for row in checks[: len(wanted)]])
        self.assertIn("overseer_quest_ledger", checks[-1]["sql"])
        # The disproven decree's own window is the floor, read from its file.
        self.assertGreater(
            lint.duration_seconds(named[0]["duration"]),
            lint.duration_seconds(decrees[DISPROVEN]["duration"]),
        )


if __name__ == "__main__":
    unittest.main()
