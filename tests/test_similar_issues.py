"""Before the quest filer opens an issue, it looks for an open one."""

import pathlib
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import questtickets as qt
    import similar_issues as si

from test_questtickets import FakeGitHub, Store, row  # noqa: E402


def issue(number, title, pr=False):
    out = {"number": number, "title": title, "body": ""}
    if pr:
        out["pull_request"] = {"url": "x"}
    return out


class OpenIssuesGitHub(FakeGitHub):
    """FakeGitHub with the open-issue scan and comments the client uses."""

    def __init__(self, open_issues=(), fail=False):
        super().__init__()
        self.open_issues, self.fail, self.comments = list(open_issues), fail, []

    def pages(self, path, key=None):
        self.calls.append(("GET", path, None))
        if self.fail:
            raise RuntimeError("search refused")
        return list(self.open_issues)

    def comment(self, number, text):
        self.comments.append((number, text))


def quest(qid, title):
    return types.SimpleNamespace(
        id=qid, title=title, zone_name="The Barrens", level=23, time_allowed=0
    )


def run_pass(store, github, catalogue=()):
    with mock.patch.object(qt, "MAX_PER_PASS", 5):
        return qt.run(store, qt.Client(github), catalogue, "")


class TheScorer(unittest.TestCase):
    def test_the_same_quest_matches_whatever_the_wording(self):
        found = si.find(
            "Quest 843 is broken: Gann's Reclamation",
            [issue(5, "unrelated"), issue(77, "Quest 843 stalled: an old title")],
        )
        self.assertEqual(found.match, 77)

    def test_another_quest_with_the_same_words_never_matches(self):
        found = si.find(
            "Quest 843 is broken: Gann's Reclamation",
            [issue(78, "Quest 844 is broken: Gann's Reclamation")],
        )
        self.assertIsNone(found.match)
        self.assertEqual(
            found.related, ((78, "Quest 844 is broken: Gann's Reclamation"),)
        )

    def test_without_a_signature_the_words_decide(self):
        self.assertEqual(
            si.find(
                "Gann's Reclamation fails at the journal",
                [issue(9, "Gann's Reclamation fails at the journal")],
            ).match,
            9,
        )
        self.assertIsNone(
            si.find(
                "Gann's Reclamation fails at the journal",
                [issue(9, "The journal drop")],
            ).match
        )

    def test_pull_requests_and_malformed_rows_are_skipped(self):
        found = si.find(
            "Quest 843 is broken: Gann's Reclamation",
            [
                issue(77, "Quest 843 is broken", pr=True),
                {"number": "x", "title": 3},
                None,
            ],
        )
        self.assertEqual(found, si.Verdict(None))

    def test_at_most_three_related_issues_best_first(self):
        found = si.find(
            "Quest 843 is broken: Gann's Reclamation journal",
            [
                issue(1, "Quest 1 is broken: Gann's Reclamation journal"),
                issue(2, "Quest 2 is broken: Gann's Reclamation"),
                issue(3, "Quest 3 is broken: Reclamation"),
                issue(4, "Quest 4 is broken: Gann's journal"),
                issue(5, "Quest 5 is broken: Westfall Stew"),
            ],
        )
        self.assertIsNone(found.match)
        self.assertEqual([n for n, _ in found.related], [1, 2, 4])


class TheFilerAsksFirst(unittest.TestCase):
    def test_a_matching_open_issue_is_commented_and_none_is_opened(self):
        github = OpenIssuesGitHub([issue(77, "Quest 843 stalled: Gann's Reclamation")])
        store = Store([row(843)])
        done = run_pass(store, github, [quest(843, "Gann's Reclamation")])
        self.assertEqual((done["filed"], done["matched"]), (0, 1))
        self.assertEqual(github.issues(), [])
        self.assertEqual([n for n, _ in github.comments], [77])
        self.assertIn("<!-- questtickets: matched quest=843 -->", github.comments[0][1])
        self.assertEqual(store.rows[0]["ticket"], 77)

    def test_a_below_threshold_scan_opens_a_new_issue_with_related_links(self):
        github = OpenIssuesGitHub(
            [
                issue(11, "Quest 844 is broken: Gann's Reclamation"),
                issue(12, "Quest 845 is broken: Gann's Reclamation"),
                issue(13, "Quest 846 is broken: Gann's Reclamation"),
                issue(14, "Quest 847 is broken: Gann's Reclamation"),
                issue(15, "Quest 62 is broken: The Fargodeep Mine"),
            ]
        )
        store = Store([row(843)])
        done = run_pass(store, github, [quest(843, "Gann's Reclamation")])
        self.assertEqual((done["filed"], done["matched"]), (1, 0))
        text = github.issues()[0][2]["body"]
        self.assertIn("## Related open issues", text)
        linked = [line for line in text.splitlines() if line.startswith("- #")]
        self.assertEqual(len(linked), 3)
        self.assertNotIn("#15", text)
        self.assertEqual(github.comments, [])

    def test_a_scan_that_fails_files_a_new_issue(self):
        github = OpenIssuesGitHub(fail=True)
        store = Store([row(843)])
        done = run_pass(store, github, [quest(843, "Gann's Reclamation")])
        self.assertEqual((done["filed"], done["matched"]), (1, 0))
        self.assertNotIn("## Related open issues", github.issues()[0][2]["body"])

    def test_the_open_issues_are_read_once_per_pass(self):
        github = OpenIssuesGitHub([issue(5, "unrelated")])
        store = Store([row(843), row(844, 8)])
        run_pass(store, github, [quest(843, "A"), quest(844, "B")])
        scans = [c for c in github.calls if c[1] == "/issues?state=open"]
        self.assertEqual(len(scans), 1)


if __name__ == "__main__":
    unittest.main()
