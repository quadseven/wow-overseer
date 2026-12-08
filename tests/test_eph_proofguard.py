"""The awaiting-live-check guard keeps the label only with a runnable proof."""

import base64
import unittest

from ephemeral import proofguard

REPO = "quadseven/wow-overseer"
MOD = "quadseven/mod-overseer"


def decree(did, issue, repo=REPO):
    return f'decree: v1\nid: {did}\nproves: [{{repo: {repo}, issue: {issue}, criterion: "x"}}]\n'


def b64(text):
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


class FakeGh:
    def __init__(self, body, main=None, pulls=None, comments=None):
        self.body = body
        self.main = main or {}  # decree id -> text on main
        self.pulls = pulls or {}  # head sha -> set of decree ids
        self.comments = comments or []
        self.writes = []

    def api(self, path, method="GET", body=None, missing_ok=False, paginate=False):
        if method != "GET":
            self.writes.append((method, path, body))
            return {}
        if "/contents/data/decrees/" in path:
            did = path.split("/decrees/")[1].split(".yaml")[0]
            ref = path.split("?ref=")[1]
            if ref == "main":
                return b64(self.main[did]) if did in self.main else None
            return b64("x") if did in self.pulls.get(ref, set()) else None
        if "/pulls?" in path:
            return [{"head": {"sha": sha}} for sha in self.pulls]
        if path.endswith("/comments?per_page=100"):
            return self.comments
        if "/issues/" in path:
            return {"body": self.body}
        raise AssertionError(path)


def event(n=7, label="awaiting-live-check", action="labeled", **issue):
    return {
        "action": action,
        "label": {"name": label},
        "issue": dict({"number": n, "state": "open"}, **issue),
    }


def run(gh, ev, repo=REPO):
    return proofguard.run(gh, ev, repo, out=lambda *_: None)


class Guard(unittest.TestCase):
    def test_no_proof_line_takes_the_label_off_and_says_what_to_add(self):
        gh = FakeGh("## Why\nno proof here\n")
        self.assertEqual(run(gh, event()), "removed")
        self.assertIn(
            ("DELETE", f"repos/{REPO}/issues/7/labels/awaiting-live-check", None),
            gh.writes,
        )
        post = [w for w in gh.writes if w[0] == "POST"]
        self.assertEqual(len(post), 1)
        self.assertIn(proofguard.MARKER, post[0][2]["body"])
        self.assertIn("Proof: decree <id>", post[0][2]["body"])

    def test_a_decree_on_main_that_proves_the_ticket_keeps_the_label(self):
        gh = FakeGh("Proof: decree d1\n", main={"d1": decree("d1", 7)})
        self.assertEqual(run(gh, event()), "kept")
        self.assertEqual(gh.writes, [])

    def test_a_mod_overseer_ticket_is_matched_by_repo(self):
        gh = FakeGh("Proof: decree d1\n", main={"d1": decree("d1", 7, repo=MOD)})
        self.assertEqual(run(gh, event(), repo=MOD), "kept")
        gh = FakeGh("Proof: decree d1\n", main={"d1": decree("d1", 7)})
        self.assertEqual(run(gh, event(), repo=MOD), "removed")

    def test_a_decree_on_main_that_proves_another_ticket_is_refused(self):
        gh = FakeGh("Proof: decree d1\n", main={"d1": decree("d1", 8)})
        self.assertEqual(run(gh, event()), "removed")
        self.assertIn(
            "does not name", [w for w in gh.writes if w[0] == "POST"][0][2]["body"]
        )

    def test_a_decree_still_in_an_open_pull_request_keeps_the_label(self):
        gh = FakeGh("Proof: decree d2\n", pulls={"abc": {"d2"}, "def": set()})
        self.assertEqual(run(gh, event()), "kept")

    def test_a_named_decree_that_exists_nowhere_is_refused(self):
        gh = FakeGh("Proof: decree ghost\n", pulls={"abc": {"d2"}})
        self.assertEqual(run(gh, event()), "removed")

    def test_a_read_proof_keeps_the_label_but_a_bare_one_does_not(self):
        gh = FakeGh(
            "Proof: read characters.level for the family after a week of play\n"
        )
        self.assertEqual(run(gh, event()), "kept")
        gh = FakeGh("Proof: read x\n")
        self.assertEqual(run(gh, event()), "removed")

    def test_a_read_proof_needs_ten_characters_as_the_ticket_states(self):
        # #3890: "`Proof: read <check>` (10 characters or more)". Worked
        # examples: "123456789" is 9 characters, "1234567890" is 10.
        self.assertEqual(run(FakeGh("Proof: read 123456789\n"), event()), "removed")
        self.assertEqual(run(FakeGh("Proof: read 1234567890\n"), event()), "kept")

    def test_a_repeat_edits_the_marker_comment_instead_of_posting(self):
        old = [{"id": 55, "body": proofguard.MARKER + "\nold"}]
        gh = FakeGh("nothing\n", comments=old)
        self.assertEqual(run(gh, event()), "removed")
        self.assertEqual([w[0] for w in gh.writes], ["DELETE", "PATCH"])
        self.assertEqual(gh.writes[1][1], f"repos/{REPO}/issues/comments/55")

    def test_other_labels_actions_pulls_and_closed_issues_are_ignored(self):
        gh = FakeGh("nothing\n")
        self.assertEqual(run(gh, event(label="bug")), "ignored")
        self.assertEqual(run(gh, event(action="unlabeled")), "ignored")
        self.assertEqual(run(gh, event(pull_request={})), "ignored")
        self.assertEqual(run(gh, event(state="closed")), "ignored")
        self.assertEqual(gh.writes, [])


if __name__ == "__main__":
    unittest.main()
