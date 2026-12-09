"""One stall verdict for the quest ledger's reasons (#3767).

The quester pass stores a stall as the stall sentence alone or followed by a
detail after ";" or ",". Every form is a stall to the ledger. The ", " forms
(unsourced, with or without a required item) also name missing world data, so
the ticket filer keeps titling them "is broken" (#3494); that split lives in
questledger.is_unsourced_stall instead of in a punctuation check.
"""

import sys
import pathlib
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from _stub_modules import PYMYSQL, stub_modules  # noqa: E402

with stub_modules(pymysql=PYMYSQL):
    import questledger as ql
    import questtickets as qt
    import questers
    from apiv2 import quests as api_quests


def stalled_row(reason):
    return {
        "quest": 42,
        "guid": 7,
        "character_name": "Tharn",
        "state": ql.BROKEN,
        "reason": reason,
    }


def unsourced_item_stall(item=841):
    return ql.format_reason(ql.BrokenKind.STALLED_UNSOURCED_ITEM, item)


class EveryStallFormIsAStall(unittest.TestCase):
    def test_the_bare_sentence_is_a_stall(self):
        self.assertTrue(ql.is_stall(ql.STALLED))

    def test_every_suffixed_stall_the_quester_pass_writes_is_a_stall(self):
        for reason in (
            questers.STALLED_UNSOURCED,
            unsourced_item_stall(),
            questers.STALLED_INSTANCE_CHEST,
            questers.STALLED_GROUP_ONLY,
            ql.format_reason(ql.BrokenKind.STALLED_BLOCKED_ROUTE, "no transport"),
        ):
            with self.subTest(reason=reason):
                self.assertTrue(ql.is_stall(reason))

    def test_a_refusal_or_a_word_glued_to_the_sentence_is_not(self):
        for reason in (
            questers.REFUSED_TAKE,
            questers.FAILED,
            ql.STALLED + "x",
            "",
            None,
        ):
            with self.subTest(reason=reason):
                self.assertFalse(ql.is_stall(reason))


class OnlyTheUnsourcedFormNamesMissingWorldData(unittest.TestCase):
    def test_the_comma_forms_are_unsourced(self):
        for reason in (questers.STALLED_UNSOURCED, unsourced_item_stall()):
            with self.subTest(reason=reason):
                self.assertTrue(ql.is_unsourced_stall(reason))

    def test_the_bare_and_semicolon_forms_are_not(self):
        for reason in (
            questers.STALLED,
            questers.STALLED_INSTANCE_CHEST,
            questers.STALLED_GROUP_ONLY,
            None,
        ):
            with self.subTest(reason=reason):
                self.assertFalse(ql.is_unsourced_stall(reason))


class TheTicketFilerTitlesFromTheLedger(unittest.TestCase):
    def test_a_semicolon_stall_only_ticket_is_titled_stalled(self):
        rows = [stalled_row(questers.STALLED_GROUP_ONLY)]
        self.assertTrue(qt.title(42, None, rows).startswith("Quest 42 stalled"))

    def test_an_unsourced_stall_is_titled_broken(self):
        for reason in (questers.STALLED_UNSOURCED, unsourced_item_stall()):
            with self.subTest(reason=reason):
                rows = [stalled_row(reason)]
                self.assertFalse(qt._has_stall(rows))
                self.assertTrue(
                    qt.title(42, None, rows).startswith("Quest 42 is broken")
                )

    def test_a_refusal_beside_a_stall_is_not_stall_only(self):
        rows = [
            stalled_row(questers.STALLED),
            stalled_row(questers.REFUSED_TAKE),
        ]
        self.assertFalse(qt._stall_only(rows))


class TheSentenceHasOneHome(unittest.TestCase):
    def test_the_sentence_is_written_once_in_the_source(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        sentence = '"' + ql.STALLED + '"'
        found = [
            str(path.relative_to(root))
            for path in (
                root / "questers.py",
                root / "questtickets.py",
                root / "questledger.py",
                root / "apiv2" / "quests.py",
            )
            if sentence in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(found, ["questledger.py"])

    def test_every_reader_takes_the_sentence_from_the_ledger(self):
        # questers keeps its name for the sentence, bound to the ledger's own
        # object; the readers' copies are gone, so none can drift.
        self.assertIs(questers.STALLED, ql.STALLED)
        for module, name in (
            (qt, "STALL_REASON"),
            (qt, "STALLED_REASON"),
            (api_quests, "STALL_REASON"),
        ):
            with self.subTest(name=f"{module.__name__}.{name}"):
                self.assertFalse(hasattr(module, name))


if __name__ == "__main__":
    unittest.main()
