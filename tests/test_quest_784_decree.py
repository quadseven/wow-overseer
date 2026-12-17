"""The decree that proves quest 784's live box names each kill objective.

Ticket #3676's live box is provable only in a proving world: the quest's
take band (minimum level 3, levelroute.ABOVE admits level 4,
questers.WORTH_BELOW drops level 12) sits under every live quester. The
shipped decree quest-784-at-quest-level was disproven on both arms with
one ledger check at 45 minutes, so a failed arm could not say which of
the quest's three kill objectives never moved.

This suite holds the property the repin gives the ticket: among the
decrees that prove #3676's live box, at least one lints strict, gives
the run an hour or more, and carries an end check per kill objective -
the sailor (3128, the quest's first objective), the marine (3129, the
second) and Benedict (3192, the third) - before its ledger check. Every
expectation is hand-worked from the quest's own rows (three kill
objectives) and the shipped decree's one-check, 45-minute shape, which
fails this property and is why the repin exists. The check names carry
the objective's creature entry, in the way the quest 498 repin named
its object checks, because the counter columns (mobcount1 to 3) key on
the objective's slot, not its entry.
"""

import pathlib
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads

DECREE_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
TICKET = 3676
OBJECTIVES = (3128, 3129, 3192)
# Hand-worked: the quest asks for 10 + 8 + 1 kills, and the shipped
# decree's 45-minute window was disproven twice with no intermediate
# counts, so the repinned window is one hour (60 minutes) or more.
MINUTES_WANTED = 60


def decrees_proving_the_ticket():
    """(path, doc) of every decree whose proves names ticket #3676."""
    out = []
    for path in sorted(DECREE_DIR.glob("*.yaml")):
        doc = loads(path.read_text(encoding="utf-8"))
        for proves in doc.get("proves", []):
            if proves.get("issue") == TICKET:
                out.append((path, doc))
                break
    return out


def minutes_of(duration):
    """The minutes in a decree duration like 45m or 1h."""
    if str(duration).endswith("h"):
        return 60 * int(str(duration)[:-1])
    return int(str(duration)[:-1])


class Quest784Decree(unittest.TestCase):
    def test_every_decree_proving_the_ticket_lints_strict(self):
        proven = decrees_proving_the_ticket()
        self.assertTrue(proven)
        for path, _doc in proven:
            with self.subTest(decree=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(lint.lint_text(text), [])

    def test_one_decree_checks_each_kill_objective_within_an_hour(self):
        proven = decrees_proving_the_ticket()
        self.assertTrue(proven)
        for path, doc in proven:
            checks = [
                row
                for row in doc.get("observe", [])
                if row.get("role") == "check" and row.get("when") == "end"
            ]
            named = {str(row.get("name", "")) for row in checks}
            if not all("objective-%d-moved" % entry in named for entry in OBJECTIVES):
                continue
            with self.subTest(decree=path.name):
                self.assertGreaterEqual(minutes_of(doc["duration"]), MINUTES_WANTED)
                ledger_check = [
                    row
                    for row in checks
                    if "overseer_quest_ledger" in row.get("sql", "")
                ]
                self.assertEqual(len(ledger_check), 1)
                return
        self.fail(
            "no decree proving #%d names a check per kill objective %s"
            % (TICKET, (OBJECTIVES,))
        )


if __name__ == "__main__":
    unittest.main()
