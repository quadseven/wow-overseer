"""A decree may name a server build the realm does not run yet."""

import json
import unittest
from unittest import mock

from ephemeral import candidate, imagecommit, submit

from eph_fakes import DB, FIX, OLD, OLD_BRIDGE, OLD_DB, OLD_WS, SHA, WS
from test_eph_submit import CHECKED, CONTROL, Base

NEW_WS, NEW_DB = "sha256:" + "7" * 64, "sha256:" + "8" * 64
BUILD, NEW = "0123456789abcdef", "e" * 40
LABELS = {
    "overseer.build": BUILD,
    "overseer.pin.core": "1" * 40,
    "overseer.pin.playerbots": "2" * 40,
    "overseer.pin.overseer": "3" * 40,
    "overseer.pin.dungeon-clear": NEW,
}
IMAGE = f'image: {{candidate: {{worldserver: "{NEW_WS}", dbimport: "{NEW_DB}"}}}}'
TRIAL = CHECKED.replace("image: follow-dev", IMAGE)


def path(ref):
    return ref.partition("@")[0]


class CandidateTest(Base):
    def setUp(self):
        super().setUp()
        self.labels = {
            f"{path(WS)}@{NEW_WS}": dict(LABELS),
            f"{path(DB)}@{NEW_DB}": dict(LABELS),
        }
        self.compare(NEW, "ahead")
        self.compare(OLD, "behind")

    def submit(self, text=TRIAL, **args):
        def image_labels(ref, creds, fetch=None):
            if ref not in self.labels:
                raise imagecommit.RegistryError("registry answered 404")
            return self.labels[ref]

        with mock.patch.object(imagecommit, "image_labels", image_labels):
            return super().submit(text, **{**CONTROL, **args})

    def refused(self, why, text=TRIAL, **args):
        with self.assertRaisesRegex(submit.SubmitError, why):
            self.submit(text, **args)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_the_treatment_plays_it_and_the_control_stays(self):
        rec = self.submit()
        want = {
            "treatment": (f"{path(WS)}@{NEW_WS}", f"{path(DB)}@{NEW_DB}"),
            "control": (OLD_WS, OLD_DB),
        }
        for run in rec["runs"]:
            got = run["images"]["worldserver"], run["images"]["dbimport"]
            self.assertEqual(got, want[run["arm"]])
        for job in self.cluster.of("jobs"):
            ws, db = want[job["metadata"]["labels"]["eph/arm"]]
            self.assertIn(ws, json.dumps(job))
            self.assertIn(db, json.dumps(job))
            self.assertNotIn(WS, json.dumps(job))

    def test_its_commit_is_the_images_own_and_the_record_says_candidate(self):
        rec = self.submit()
        self.assertEqual(rec["presence"]["treatment"], {"pin": NEW, "state": "present"})
        self.assertEqual(rec["candidate"], BUILD)
        self.assertTrue(rec["fidelity_deltas"][0].startswith(candidate.HEADLINE))
        self.assertIn(BUILD, rec["fidelity_deltas"][0])

    def test_all_its_jobs_ask_to_start_first_and_no_other_does(self):
        self.submit()
        labels = [j["metadata"]["labels"] for j in self.cluster.of("jobs")]
        self.assertEqual({got.get("eph/first") for got in labels}, {"1"})

    def auto(self, text=TRIAL, gone=()):
        """Submit with the control picked by the runner; the file knows only an old build."""
        path = self.decree.parent / "history.json"
        old = {"worldserver": OLD_WS, "dbimport": OLD_DB, "pin": OLD}
        old |= {"dungeon_clear_commit": OLD, "bridge": OLD_BRIDGE}
        path.write_text(json.dumps([old]))
        self.resolves = lambda ref: ref not in gone
        self.dist(SHA, "Overseer.RequireClient", "Overseer.Raid.RequireHeadClient")
        none = dict.fromkeys(CONTROL)
        rec = self.submit(text, **none, control="auto", control_history=str(path))
        said = [d for d in rec["fidelity_deltas"] if "chosen by" in d]
        got = {r["arm"]: r["images"] for r in rec["runs"]}["control"]
        return (got["worldserver"], got["dbimport"]), said

    def test_the_control_is_the_realms_own_build_when_that_lacks_the_fix(self):
        self.compare(SHA, "behind")
        got, said = self.auto()
        self.assertEqual(got, (WS, DB))
        self.assertEqual(len(said), 1)
        self.assertIn("as the build the realm runs", said[0])

    def test_the_control_comes_from_the_file_when_the_realm_has_the_fix(self):
        self.compare(SHA, "ahead")
        got, said = self.auto()
        self.assertEqual(got, (OLD_WS, OLD_DB))
        self.assertIn("from the history", said[0])

    def test_the_control_comes_from_the_file_when_the_realms_image_is_gone(self):
        self.compare(SHA, "behind")
        got, said = self.auto(gone=(DB,))
        self.assertEqual(got, (OLD_WS, OLD_DB))
        self.assertIn("from the history", said[0])

    def test_the_control_comes_from_the_file_when_the_world_has_a_bridge(self):
        self.compare(SHA, "behind")
        got, said = self.auto(TRIAL.replace("bridge: off", 'bridge: "on"'))
        self.assertEqual(got, (OLD_WS, OLD_DB))
        self.assertIn("from the history", said[0])

    def test_an_ordinary_trial_never_plays_the_realms_build_on_both_sides(self):
        self.compare(SHA, "ahead")
        got, said = self.auto(CHECKED)
        self.assertEqual(got, (OLD_WS, OLD_DB))
        self.assertIn("from the history", said[0])

    def test_without_the_field_nothing_changes(self):
        self.compare(SHA, "ahead")
        rec = self.submit(CHECKED)
        self.assertIsNone(rec["candidate"])
        self.assertNotIn(candidate.HEADLINE, "".join(rec["fidelity_deltas"]))
        images = {r["images"]["worldserver"] for r in rec["runs"]}
        self.assertEqual(images, {WS, OLD_WS})
        for job in self.cluster.of("jobs"):
            self.assertNotIn("eph/first", job["metadata"]["labels"])

    def test_a_candidate_without_the_fix_is_refused(self):
        self.compare(NEW, "behind")
        self.refused("treatment")

    def test_two_images_of_two_builds_are_refused(self):
        for key, value in (("overseer.build", "f" * 16), ("overseer.pin.core", SHA)):
            with self.subTest(label=key):
                self.labels[f"{path(DB)}@{NEW_DB}"] = {**LABELS, key: value}
                self.refused("not of one build")

    def test_an_image_that_does_not_say_its_commits_is_refused(self):
        for key in LABELS:
            for value in (None, "main"):
                with self.subTest(label=key, value=value):
                    said = {**LABELS, key: value}
                    if value is None:
                        del said[key]
                    self.labels = dict.fromkeys(self.labels, said)
                    self.refused("does not say which build")

    def test_an_image_the_registry_does_not_serve_is_refused(self):
        del self.labels[f"{path(DB)}@{NEW_DB}"]
        self.refused("could not be read")

    def test_the_build_the_realm_runs_is_no_candidate(self):
        live = TRIAL.replace(NEW_WS, WS.partition("@")[2])
        self.refused("follow-dev", live)

    def test_a_typed_commit_is_refused_beside_it(self):
        self.refused("treatment-pin", treatment_pin=FIX)

    def test_only_two_full_digests_and_nothing_else_lint(self):
        self.assertTrue(
            candidate.well_formed(
                {"candidate": {"worldserver": NEW_WS, "dbimport": NEW_DB}}
            )
        )
        good = {"worldserver": NEW_WS, "dbimport": NEW_DB}
        for bad in (
            {"worldserver": NEW_WS},
            {**good, "dbimport": "latest"},
            {**good, "dbimport": NEW_WS},
            {**good, "worldserver": f"other.example/ws@{NEW_WS}"},
            {**good, "pins": {"core": SHA}},
            {**good, "worldserver": 7},
            "newest",
            None,
        ):
            with self.subTest(bad=bad):
                self.assertFalse(candidate.well_formed({"candidate": bad}))
        self.assertFalse(candidate.well_formed({"candidate": good, "pr": "a/b#1"}))
        self.refused("lint", TRIAL.replace(NEW_DB, "latest"))


if __name__ == "__main__":
    unittest.main()
