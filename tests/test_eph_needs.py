"""`needs`: a scene no image could play before a commit newer than the fix has no control."""

import json
import pathlib
import unittest

import test_eph_submit as harness
from eph_fakes import FIX, OLD, OLD_DB, OLD_WS, SHA
from ephemeral import decide, lint, submit

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCENE = "5ce0e" + "0" * 35
WHY = "before it nobody could open the door"
REPO = "quadseven/mod-dungeon-clear"
FIX_LINE = f"fix: {{repo: {REPO}, commit: {FIX}}}"
RAID_SCENE = "bcf003fe765247750174477df05ce36a5c293211"  # mod-overseer #1545's merge


def needs(repo=REPO, commit=SCENE, why=WHY):
    return f'needs: {{repo: {repo}, commit: "{commit}", why: "{why}"}}'


def with_needs(line):
    text = harness.CHECKED.replace(FIX_LINE, FIX_LINE + "\n" + line)
    if line not in text:
        raise AssertionError("the sample decree's fix line has moved")
    return text


class LintNeeds(unittest.TestCase):
    def problems(self, line):
        found = map(str, lint.lint_text(with_needs(line)))
        return [problem for problem in found if "decree.needs" in problem]

    def test_a_newer_commit_with_a_reason_passes(self):
        self.assertEqual(self.problems(needs()), [])

    def test_each_wrong_part_is_named(self):
        for line, said in (
            (needs(repo="quadseven/mod-overseer"), "decree.needs.repo"),
            (needs(commit="abc1234"), "decree.needs.commit"),
            (needs(commit="TODO"), "decree.needs.commit"),
            (needs(commit=FIX), "is the fix itself"),
            (needs(why=" "), "decree.needs.why"),
            (f'needs: {{repo: {REPO}, commit: "{SCENE}"}}', "why"),
            ("needs: later", "decree.needs"),
        ):
            with self.subTest(line=line):
                found = self.problems(line)
                self.assertTrue(found and said in found[0], found)


class SubmitNeeds(harness.Base):
    def setUp(self):
        super().setUp()
        self.resolves = lambda ref: True
        self.history = pathlib.Path(self.tmp.name) / "history.json"
        old = {
            "worldserver": OLD_WS,
            "dbimport": OLD_DB,
            "pin": OLD,
            "dungeon_clear_commit": OLD,
        }
        self.history.write_text(json.dumps([old]), encoding="utf-8")
        self.compare(SHA, "ahead")  # the live image holds the fix
        self.compare(OLD, "behind")  # an old image without it is there to be picked
        self.compare(SCENE, "ahead")  # the scene's commit holds the fix
        self.scene_in(SHA, "ahead")  # the live image can play the scene

    def scene_in(self, pin, status):
        path = f"repos/{REPO}/compare/{SCENE}...{pin}"
        self.fake_gh.answers[("GET", path)] = {"status": status}

    def auto(self, text, **args):
        return self.submit(
            text, control="auto", control_history=str(self.history), **args
        )

    def refused(self, said, text=None, **args):
        with self.assertRaisesRegex(submit.SubmitError, said) as caught:
            self.auto(text or with_needs(needs()), **args)
        self.assertEqual(self.cluster.of("jobs"), [])
        return caught.exception

    def test_without_needs_the_old_image_is_the_control(self):
        rec = self.auto(harness.CHECKED)
        self.assertFalse(rec["no_control"])
        self.assertEqual(rec["runs_wanted"], {"control": 3, "treatment": 3})

    def test_the_treatment_runs_alone_and_the_record_says_why(self):
        rec = self.auto(with_needs(needs()))
        self.assertTrue(rec["no_control"])
        self.assertEqual(rec["runs_wanted"], {"treatment": 3})
        self.assertEqual([r["arm"] for r in rec["runs"]], ["treatment"] * 3)
        (said,) = [d for d in rec["fidelity_deltas"] if d.startswith("control arm:")]
        self.assertTrue(said.startswith("control arm: none, because the scene needs"))
        self.assertIn(WHY, said)
        self.assertNotIn("predates every image set", said)

    def test_three_passes_are_evidence_and_never_a_proof(self):
        rec = self.auto(with_needs(needs()))
        for verdict, outcome in (("PASS", "pass-uncontrolled"), ("FAIL", "disproven")):
            with self.subTest(verdict=verdict):
                res = {r["run_id"]: {"verdict": verdict, "decree_sha256": rec["decree_sha256"]}
                       for r in rec["runs"]}  # fmt: skip
                self.assertEqual(decide.decide(rec, res)["outcome"], outcome)

    def test_a_scene_commit_without_the_fix_is_refused(self):
        self.compare(SCENE, "behind")
        error = self.refused("a control may exist")
        self.assertNotIsInstance(error, submit.NoControlError)

    def test_an_unreadable_comparison_is_refused(self):
        self.compare(SCENE, "")
        error = self.refused("could not be checked")
        self.assertNotIsInstance(error, submit.NoControlError)

    def test_a_live_image_that_cannot_play_the_scene_is_refused(self):
        for status in ("behind", ""):
            with self.subTest(status=status):
                self.scene_in(SHA, status)
                self.refused("treatment image is not known to hold needs.commit")

    def test_a_control_asked_for_by_name_is_refused(self):
        self.refused("so every image that can play it holds the fix", arm="control")

    def test_images_named_by_hand_do_not_go_round_it(self):
        with self.assertRaisesRegex(submit.SubmitError, "from --control auto"):
            self.submit(with_needs(needs()), **harness.CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])


class ShippedRaidTrials(unittest.TestCase):
    """A raid ordered from outside forms in no proving world before mod-overseer #1545."""

    def test_the_five_with_an_older_fix_name_it(self):
        for name in (
            "raid-door-names-a-seat-saved-to-another-copy",
            "raid-pre-form-bag-room-sale",
            "raid-ritual-summons-stranded-leader",
            "raid-straggler-summon-at-stone",
            "raid-under-quorum-at-door",
        ):
            with self.subTest(name=name):
                path = ROOT / "data" / "decrees" / f"{name}.yaml"
                doc = lint.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(doc["needs"]["commit"], RAID_SCENE)
                self.assertEqual(doc["needs"]["repo"], doc["fix"]["repo"])


if __name__ == "__main__":
    unittest.main()
