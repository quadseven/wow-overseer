"""`eph due` lists open waiting issues whose Proof line names a runnable decree."""

import base64
import hashlib
import json
import pathlib
import re
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from ephemeral import due

REPO = "example/repo"
MAIN_REPO = "quadseven/wow-overseer"
MOD_REPO = "quadseven/mod-overseer"


class FakeGh:
    def __init__(self, issues, decrees):
        self.issues = issues
        self.decrees = decrees
        self.error = None

    def api(self, path, method="GET", body=None, missing_ok=False, paginate=False):
        if self.error:
            raise self.error
        if "/issues?" in path:
            if isinstance(self.issues, dict):
                repo = path.removeprefix("repos/").split("/issues?", 1)[0]
                return self.issues.get(repo, [])
            return self.issues
        m = re.match(r"repos/([^/]+/[^/]+)/issues/(\d+)$", path)
        if m:
            repo, number = m.group(1), int(m.group(2))
            pool = (
                self.issues.get(repo, [])
                if isinstance(self.issues, dict)
                else self.issues
            )
            return next((it for it in pool if it.get("number") == number), None)
        did = path.split("/decrees/")[1].split(".yaml")[0]
        text = self.decrees.get(did)
        if text is None:
            return None
        return {
            "encoding": "base64",
            "content": base64.b64encode(text.encode()).decode(),
        }


def decree(did, issue, repo=REPO):
    return f'decree: v1\nid: {did}\nproves: [{{repo: {repo}, issue: {issue}, criterion: "x"}}]\n'


def issue(n, body, created_at="", labels=()):
    return {
        "number": n,
        "body": body,
        "created_at": created_at,
        "labels": [{"name": name} for name in labels],
    }


def versioned_batch(results_dir, did, name, decree_text, outcome):
    """One batch record naming the hash submit recorded; None leaves it pending."""
    d = pathlib.Path(results_dir) / did
    d.mkdir(exist_ok=True)
    (d / f"batch-{name}.json").write_text(
        json.dumps({"decree_sha256": hashlib.sha256(decree_text.encode()).hexdigest()})
    )
    if outcome is not None:
        (d / f"decision-{name}.json").write_text(json.dumps({"outcome": outcome}))


class DueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = SimpleNamespace(results_dir=tmp.name, decree_repo=REPO)

    def run_due(self, issues, decrees):
        return due.due(FakeGh(issues, decrees), self.cfg)

    def test_proof_line_present_is_due(self):
        got = self.run_due(
            [issue(5, "text\nProof: decree alpha\n")], {"alpha": decree("alpha", 5)}
        )
        self.assertEqual(got, [(REPO, 5, "alpha")])

    def test_default_runner_checks_both_proof_repositories(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = SimpleNamespace(results_dir=tmp.name, decree_repo=MAIN_REPO)
        gh = FakeGh(
            {
                MAIN_REPO: [issue(42, "Proof: decree main-proof", "2026-01-02")],
                MOD_REPO: [issue(1581, "Proof: decree enchant-proof", "2026-01-01")],
            },
            {
                "enchant-proof": decree("enchant-proof", 1581, repo=MOD_REPO),
                "main-proof": decree("main-proof", 42, repo=MAIN_REPO),
            },
        )

        self.assertEqual(
            due.due(gh, cfg),
            [(MOD_REPO, 1581, "enchant-proof"), (MAIN_REPO, 42, "main-proof")],
        )

    def test_numeric_proves_only_names_the_decree_repository(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = SimpleNamespace(results_dir=tmp.name, decree_repo=MAIN_REPO)
        gh = FakeGh(
            {MOD_REPO: [issue(1581, "Proof: decree numeric-proof")]},
            {"numeric-proof": "decree: v1\nid: numeric-proof\nproves: 1581\n"},
        )

        self.assertEqual(due.due(gh, cfg), [])

    def test_no_proof_line_is_skipped(self):
        self.assertEqual(
            self.run_due([issue(5, "no line")], {"alpha": decree("alpha", 5)}), []
        )

    def test_decree_missing_is_skipped(self):
        self.assertEqual(self.run_due([issue(5, "Proof: decree alpha")], {}), [])

    def test_decree_proving_another_issue_is_skipped(self):
        self.assertEqual(
            self.run_due(
                [issue(5, "Proof: decree alpha")], {"alpha": decree("alpha", 6)}
            ),
            [],
        )

    def test_already_submitted_is_skipped(self):
        d = pathlib.Path(self.cfg.results_dir) / "alpha"
        d.mkdir()
        (d / "batch-abc123.json").write_text("{}")
        self.assertEqual(
            self.run_due(
                [issue(5, "Proof: decree alpha")], {"alpha": decree("alpha", 5)}
            ),
            [],
        )

    def batches(self, *outcomes):
        # One batch per outcome; None leaves the batch undecided (pending).
        d = pathlib.Path(self.cfg.results_dir) / "alpha"
        d.mkdir(exist_ok=True)
        for i, outcome in enumerate(outcomes):
            (d / f"batch-b{i}.json").write_text("{}")
            if outcome is not None:
                (d / f"decision-b{i}.json").write_text(json.dumps({"outcome": outcome}))

    def alpha_due(self):
        return self.run_due(
            [issue(5, "Proof: decree alpha")], {"alpha": decree("alpha", 5)}
        )

    def test_an_unclear_batch_lets_the_decree_come_due_again(self):
        # An INVALID run posts nothing; without a retry the ticket is stuck.
        self.batches("unclear")
        self.assertEqual(self.alpha_due(), [(REPO, 5, "alpha")])

    def test_unclear_retries_stop_at_the_limit(self):
        self.batches(*["unclear"] * due.MAX_UNCLEAR_BATCHES)
        self.assertEqual(self.alpha_due(), [])

    def test_a_pending_or_decided_batch_keeps_its_slot(self):
        for outcomes in (("unclear", None), ("unclear", "disproven"), ("proven",)):
            with self.subTest(outcomes=outcomes):
                for p in (pathlib.Path(self.cfg.results_dir) / "alpha").glob("*"):
                    p.unlink()
                self.batches(*outcomes)
                self.assertEqual(self.alpha_due(), [])

    def test_an_unreadable_decision_keeps_its_slot(self):
        self.batches("unclear")
        (pathlib.Path(self.cfg.results_dir) / "alpha" / "decision-b0.json").write_text(
            "{"
        )
        self.assertEqual(self.alpha_due(), [])

    def test_a_decided_batch_of_an_older_decree_version_comes_due_again(self):
        # The control PASSed the old act; the rewritten decree has never run.
        versioned_batch(
            self.cfg.results_dir, "alpha", "b0",
            decree("alpha", 5) + "# the old act\n", "non-discriminating",
        )  # fmt: skip
        self.assertEqual(self.alpha_due(), [(REPO, 5, "alpha")])

    def test_a_decided_batch_of_the_current_version_keeps_its_slot(self):
        versioned_batch(
            self.cfg.results_dir,
            "alpha",
            "b0",
            decree("alpha", 5),
            "non-discriminating",
        )
        self.assertEqual(self.alpha_due(), [])

    def test_a_pending_batch_of_an_older_version_keeps_its_slot(self):
        versioned_batch(
            self.cfg.results_dir, "alpha", "b0", decree("alpha", 5) + "# old\n", None
        )
        self.assertEqual(self.alpha_due(), [])

    def test_unclear_batches_of_an_older_version_do_not_spend_the_limit(self):
        for i in range(due.MAX_UNCLEAR_BATCHES):
            versioned_batch(
                self.cfg.results_dir, "alpha", f"b{i}",
                decree("alpha", 5) + "# old\n", "unclear",
            )  # fmt: skip
        self.assertEqual(self.alpha_due(), [(REPO, 5, "alpha")])

    def test_order_is_kept_and_pull_requests_skipped(self):
        issues = [
            issue(9, "Proof: decree b", "2026-01-01"),
            {"number": 7, "body": "Proof: decree a", "pull_request": {}},
            issue(3, "Proof: decree a", "2026-01-02"),
        ]
        decrees = {"a": decree("a", 3), "b": decree("b", 9)}
        self.assertEqual(
            self.run_due(issues, decrees), [(REPO, 9, "b"), (REPO, 3, "a")]
        )

    def test_a_candidate_build_goes_before_every_older_ticket(self):
        ws, db = "sha256:" + "a" * 64, "sha256:" + "b" * 64
        world = f'world: {{image: {{candidate: {{worldserver: "{ws}", dbimport: "{db}"}}}}}}\n'
        issues = [
            issue(3, "Proof: decree a", "2026-01-01"),
            issue(5, "Proof: decree c", "2026-01-02"),
            issue(9, "Proof: decree b", "2026-01-03"),
        ]
        decrees = {
            "a": decree("a", 3),
            "c": decree("c", 5) + "world: {image: follow-dev}\n",
            "b": decree("b", 9) + world,
        }
        self.assertEqual(
            self.run_due(issues, decrees),
            [(REPO, 9, "b"), (REPO, 3, "a"), (REPO, 5, "c")],
        )

    def test_proof_regex_needs_whole_line(self):
        self.assertEqual(due.proof_decree("see Proof: decree a and more"), "")
        self.assertEqual(due.proof_decree("x\n  Proof: decree a-b\n"), "a-b")

    def test_numeric_proves_form(self):
        self.assertTrue(due.proves_issue({"proves": 5}, REPO, 5))
        self.assertFalse(due.proves_issue({"proves": 5}, REPO, 6))

    def test_the_due_command_prints_each_due_issue(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from ephemeral import __main__ as cli

        gh = FakeGh([issue(7, "Proof: decree a")], {"a": decree("a", 7)})
        buf = io.StringIO()
        with (
            mock.patch.object(cli, "_runner", lambda a: (self.cfg, None, gh)),
            redirect_stdout(buf),
        ):
            code = cli.main(["due"])
        self.assertEqual(code, 0)
        self.assertEqual(buf.getvalue(), f"{REPO}#7 a\n")


class SubmitDueTest(unittest.TestCase):
    """`submit --due N` submits the first N due decrees, skipping failed preflights."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = SimpleNamespace(results_dir=tmp.name, decree_repo=REPO)
        self.gh = FakeGh(
            [issue(1, "Proof: decree alpha"), issue(2, "Proof: decree beta"),
             issue(3, "Proof: decree gamma")],
            {"alpha": decree("alpha", 1), "beta": decree("beta", 2), "gamma": decree("gamma", 3)},
        )  # fmt: skip
        self.calls = []
        self.out = []

    def fake_submit(self, fail_dry=(), fail_real=()):
        def fn(path, opts):
            did = pathlib.Path(path).stem
            self.assertTrue(pathlib.Path(path).exists())
            self.assertEqual(opts["control"], "auto")
            self.calls.append((did, opts["dry_run"]))
            if opts["dry_run"] and did in fail_dry:
                raise ValueError("no control image set resolves")
            if not opts["dry_run"] and did in fail_real:
                raise ValueError("job refused")

        return fn

    DAY = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)

    def run_due(
        self,
        n,
        fn,
        opts=None,
        clock=lambda: datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc),
    ):
        return due.submit_due(
            self.cfg,
            self.gh,
            n,
            opts or {},
            fn,
            (RuntimeError,),
            out=self.out.append,
            clock=clock,
        )

    def test_submits_first_n_oldest_first(self):
        done, skipped = self.run_due(2, self.fake_submit())
        self.assertEqual([d[2] for d in done], ["alpha", "beta"])
        self.assertEqual(skipped, [])
        self.assertEqual(
            self.calls,
            [("alpha", True), ("alpha", False), ("beta", True), ("beta", False)],
        )

    def test_submit_due_includes_mod_overseer_tickets(self):
        self.cfg.decree_repo = MAIN_REPO
        self.gh = FakeGh(
            {MAIN_REPO: [], MOD_REPO: [issue(1581, "Proof: decree enchant-proof")]},
            {"enchant-proof": decree("enchant-proof", 1581, repo=MOD_REPO)},
        )

        done, skipped = self.run_due(1, self.fake_submit())

        self.assertEqual(done, [(MOD_REPO, 1581, "enchant-proof")])
        self.assertEqual(skipped, [])

    def test_failed_dry_run_is_skipped_and_recorded(self):
        done, skipped = self.run_due(2, self.fake_submit(fail_dry={"alpha"}))
        self.assertEqual([d[2] for d in done], ["beta", "gamma"])
        self.assertEqual(skipped, [(REPO, 1, "alpha", "no control image set resolves")])
        self.assertIn(
            f"skipped {REPO}#1 alpha: no control image set resolves", self.out
        )
        self.assertNotIn(("alpha", False), self.calls)

    def test_each_decree_is_tried_with_the_default_branchs_anchors(self):
        seen = []

        def fn(path, opts):
            beside = pathlib.Path(path).with_name("anchors.yaml")
            seen.append(beside.read_text(encoding="utf-8") if beside.exists() else None)

        self.run_due(1, fn)
        self.assertEqual(seen, [None, None])
        self.assertIn("using this tree's", self.out[0])
        seen.clear()
        self.gh.decrees["anchors"] = "anchors: {}\n"
        self.run_due(1, fn)
        self.assertEqual(seen, ["anchors: {}\n", "anchors: {}\n"])

    def test_failed_submit_is_skipped_too(self):
        done, skipped = self.run_due(1, self.fake_submit(fail_real={"alpha"}))
        self.assertEqual([d[2] for d in done], ["beta"])
        self.assertEqual(skipped[0][2:], ("alpha", "job refused"))

    def test_dry_run_creates_nothing(self):
        done, _ = self.run_due(1, self.fake_submit(), {"dry_run": True})
        self.assertEqual(len(done), 1)
        self.assertEqual(self.calls, [("alpha", True)])

    def test_submission_that_appears_during_dry_run_is_skipped(self):
        base = self.fake_submit()

        def racing(path, opts):
            base(path, opts)
            if opts["dry_run"] and pathlib.Path(path).stem == "alpha":
                (pathlib.Path(self.cfg.results_dir) / "alpha").mkdir()
                (
                    pathlib.Path(self.cfg.results_dir) / "alpha" / "batch.json"
                ).write_text("{}")

        done, skipped = self.run_due(1, racing)
        self.assertEqual([d[2] for d in done], ["beta"])
        self.assertEqual(skipped[0][2], "alpha")
        self.assertNotIn(("alpha", False), self.calls)

    def test_already_submitted_decree_is_not_due(self):
        (pathlib.Path(self.cfg.results_dir) / "alpha").mkdir()
        (pathlib.Path(self.cfg.results_dir) / "alpha" / "batch.json").write_text("{}")
        done, _ = self.run_due(1, self.fake_submit())
        self.assertEqual([d[2] for d in done], ["beta"])

    def test_zero_or_exhausted_due_list(self):
        self.assertEqual(self.run_due(0, self.fake_submit()), ([], []))
        done, _ = self.run_due(9, self.fake_submit())
        self.assertEqual(len(done), 3)

    def test_an_older_decided_batch_is_not_a_racing_submission(self):
        versioned_batch(
            self.cfg.results_dir, "alpha", "b0",
            decree("alpha", 1) + "# the old act\n", "disproven",
        )  # fmt: skip
        done, skipped = self.run_due(1, self.fake_submit())
        self.assertEqual([d[2] for d in done], ["alpha"])
        self.assertEqual(skipped, [])

    def test_a_second_decree_waits_for_the_first_batch(self):
        self.cfg.due_one_at_a_time = True
        base = self.fake_submit()

        def writing(path, opts):
            base(path, opts)
            if not opts["dry_run"]:
                did = pathlib.Path(path).stem
                d = pathlib.Path(self.cfg.results_dir) / did
                d.mkdir(exist_ok=True)
                (d / "batch-abc123.json").write_text("{}")

        done, skipped = self.run_due(2, writing)
        self.assertEqual([d[2] for d in done], ["alpha"])
        self.assertEqual(skipped, [])
        self.assertNotIn(("beta", True), self.calls)

    def test_an_earlier_undecided_batch_stops_the_queue(self):
        self.cfg.due_one_at_a_time = True
        d = pathlib.Path(self.cfg.results_dir) / "delta"
        d.mkdir()
        (d / "batch-abc123.json").write_text("{}")
        done, skipped = self.run_due(1, self.fake_submit())
        self.assertEqual((done, skipped), ([], []))
        self.assertEqual(self.calls, [])

    def test_unset_neither_an_undecided_batch_nor_the_night_holds_a_decree(self):
        d = pathlib.Path(self.cfg.results_dir) / "delta"
        d.mkdir()
        (d / "batch-abc123.json").write_text("{}")
        night = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)
        done, _ = self.run_due(2, self.fake_submit(), clock=lambda: night)
        self.assertEqual(len(done), 2)

    def test_night_window_sends_nothing(self):
        self.cfg.due_quiet_hours = (0, 7)
        night = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)
        done, skipped = self.run_due(1, self.fake_submit(), clock=lambda: night)
        self.assertEqual((done, skipped), ([], []))
        self.assertEqual(self.calls, [])
        self.assertTrue(any("quiet" in line or "00:00" in line for line in self.out))


class DueLabelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = SimpleNamespace(
            results_dir=tmp.name, decree_repo=REPO, due_label="prove-now"
        )
        self.gh = FakeGh(
            [
                issue(
                    1,
                    "Proof: decree alpha",
                    labels=("awaiting-live-check", "prove-now"),
                )
            ],
            {"alpha": decree("alpha", 1)},
        )
        self.calls = []
        self.out = []

    def fake_submit(self):
        def fn(path, opts):
            did = pathlib.Path(path).stem
            self.calls.append((did, opts["dry_run"]))
            self.assertTrue(pathlib.Path(path).exists())
            self.assertEqual(opts["control"], "auto")

        return fn

    def run_due(self, n=1, fn=None):
        day = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
        return due.submit_due(
            self.cfg,
            self.gh,
            n,
            {},
            fn or self.fake_submit(),
            (RuntimeError,),
            out=self.out.append,
            clock=lambda: day,
        )

    def test_only_one_label_means_not_sent(self):
        self.gh.issues[0]["labels"] = [{"name": "awaiting-live-check"}]
        done, skipped = self.run_due()
        self.assertEqual((done, skipped), ([], []))
        self.assertEqual(self.calls, [])
        self.assertTrue(any("prove-now" in line for line in self.out))

    def test_both_labels_means_sent(self):
        done, skipped = self.run_due()
        self.assertEqual([d[2] for d in done], ["alpha"])
        self.assertEqual(skipped, [])
        self.assertEqual(self.calls, [("alpha", True), ("alpha", False)])

    def test_label_taken_off_between_list_and_sending_is_not_sent(self):
        def taking_off(path, opts):
            did = pathlib.Path(path).stem
            self.calls.append((did, opts["dry_run"]))
            if opts["dry_run"]:
                self.gh.issues[0]["labels"] = [{"name": "awaiting-live-check"}]

        done, skipped = self.run_due(fn=taking_off)
        self.assertEqual(done, [])
        self.assertEqual(self.calls, [("alpha", True)])
        self.assertTrue(skipped)

    def test_github_unreadable_sends_nothing(self):
        self.gh.error = RuntimeError("github down")
        done, skipped = self.run_due()
        self.assertEqual((done, skipped), ([], []))
        self.assertEqual(self.calls, [])

    def test_label_absent_is_as_today(self):
        self.cfg.due_label = ""
        self.gh.issues[0]["labels"] = []
        done, _ = self.run_due()
        self.assertEqual([d[2] for d in done], ["alpha"])


class DueSettingsTest(unittest.TestCase):
    RAW = {
        "results_dir": "/r", "source_namespace": "s",
        "tools_image": "t@sha256:" + "a" * 64,
        "template_images": {"lean": "x", "full": "y"},
        "nodes": {"n": {"claim": "c", "max_worlds": 1}},
    }  # fmt: skip

    def test_the_pacing_is_off_unless_it_is_set(self):
        from ephemeral import runcfg

        cfg = runcfg.from_dict(self.RAW)
        self.assertFalse(cfg.due_one_at_a_time)
        self.assertEqual(tuple(cfg.due_quiet_hours), (0, 0))
        self.assertEqual(cfg.due_label, "")
        cfg = runcfg.from_dict(
            {
                **self.RAW,
                "due_one_at_a_time": True,
                "due_quiet_hours": [1, 2],
                "due_label": "prove-now",
            }
        )
        self.assertTrue(cfg.due_one_at_a_time)
        self.assertEqual(tuple(cfg.due_quiet_hours), (1, 2))
        self.assertEqual(cfg.due_label, "prove-now")
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**self.RAW, "due_one_at_a_time": "yes"})
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**self.RAW, "due_quiet_hours": [0]})
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**self.RAW, "due_label": 3})


if __name__ == "__main__":
    unittest.main()
