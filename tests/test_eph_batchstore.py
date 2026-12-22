"""`ephemeral/batchstore`: shared naming, persistence, proves normalization,
verdict validation, checkbox ticking, and the dispatch fit verdict."""

import hashlib
import json
import pathlib
import tempfile
import unittest

from ephemeral import batchstore


def write_batch(results_dir, decree_id, batch, record, decision_outcome=None):
    """Write a batch record and optional decision into the results dir."""
    d = pathlib.Path(results_dir) / decree_id
    d.mkdir(parents=True, exist_ok=True)
    (d / f"batch-{batch}.json").write_text(
        json.dumps(record, indent=2, sort_keys=True), encoding="utf-8"
    )
    if decision_outcome is not None:
        (d / f"decision-{batch}.json").write_text(
            json.dumps({"outcome": decision_outcome}, indent=2), encoding="utf-8"
        )


def make_record(decree_id, batch, decree_sha, runs_wanted=None, proves=None):
    return {
        "batch": batch,
        "decree_id": decree_id,
        "decree_sha256": decree_sha,
        "proves": proves if proves is not None else 1,
        "runs_wanted": runs_wanted or {"control": 3, "treatment": 3},
        "runs": [
            {"run_id": "aaaaaa-c1", "arm": "control", "n": 1},
            {"run_id": "aaaaaa-c2", "arm": "control", "n": 2},
            {"run_id": "aaaaaa-c3", "arm": "control", "n": 3},
            {"run_id": "aaaaaa-t1", "arm": "treatment", "n": 1},
            {"run_id": "aaaaaa-t2", "arm": "treatment", "n": 2},
            {"run_id": "aaaaaa-t3", "arm": "treatment", "n": 3},
        ],
    }


class NamingTest(unittest.TestCase):
    def test_batch_dir_and_record_path(self):
        self.assertEqual(
            str(batchstore.batch_dir("/results", "my-decree")),
            "/results/my-decree",
        )
        self.assertEqual(
            str(batchstore.record_path("/results", "my-decree", "abcdef")),
            "/results/my-decree/batch-abcdef.json",
        )
        self.assertEqual(
            str(batchstore.decision_path("/results", "my-decree", "abcdef")),
            "/results/my-decree/decision-abcdef.json",
        )

    def test_result_name(self):
        self.assertEqual(batchstore.result_name("aaaaaa-c1"), "eph-result-aaaaaa-c1")


class PersistenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.results_dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_and_load_batch(self):
        record = make_record("my-decree", "abcdef", hashlib.sha256(b"x").hexdigest())
        p = batchstore.save_batch(self.results_dir, "my-decree", "abcdef", record)
        self.assertTrue(p.exists())
        loaded = batchstore.load_batch(self.results_dir, "my-decree", "abcdef")
        self.assertEqual(loaded["batch"], "abcdef")
        self.assertEqual(loaded["decree_id"], "my-decree")

    def test_load_missing_batch_returns_none(self):
        self.assertIsNone(batchstore.load_batch(self.results_dir, "nope", "000000"))

    def test_save_and_load_decision(self):
        batchstore.save_decision(
            self.results_dir, "my-decree", "abcdef", {"outcome": "proven"}
        )
        loaded = batchstore.load_decision(self.results_dir, "my-decree", "abcdef")
        self.assertEqual(loaded["outcome"], "proven")

    def test_iter_batches(self):
        sha = hashlib.sha256(b"decree-text").hexdigest()
        write_batch(self.results_dir, "d1", "aaaaaa", make_record("d1", "aaaaaa", sha))
        write_batch(self.results_dir, "d1", "bbbbbb", make_record("d1", "bbbbbb", sha))
        write_batch(self.results_dir, "d2", "cccccc", make_record("d2", "cccccc", sha))
        found = list(batchstore.iter_batches(self.results_dir))
        self.assertEqual(len(found), 3)
        ids = {(did, batch) for did, batch, _ in found}
        self.assertIn(("d1", "aaaaaa"), ids)
        self.assertIn(("d1", "bbbbbb"), ids)
        self.assertIn(("d2", "cccccc"), ids)


class ProvesNormalizationTest(unittest.TestCase):
    def test_numeric_proves(self):
        entries = batchstore.normalize_proves(42, default_repo="quadseven/wow-overseer")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["repo"], "quadseven/wow-overseer")
        self.assertEqual(entries[0]["issue"], 42)

    def test_list_proves(self):
        proves = [
            {"repo": "quadseven/wow-overseer", "issue": 7, "criterion": "Live: ..."},
            {"repo": "quadseven/mod-overseer", "issue": 9, "criterion": "other"},
        ]
        entries = batchstore.normalize_proves(proves)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["issue"], 7)
        self.assertEqual(entries[1]["issue"], 9)

    def test_invalid_proves_returns_empty(self):
        self.assertEqual(batchstore.normalize_proves("not-a-number"), [])
        self.assertEqual(batchstore.normalize_proves(None), [])
        self.assertEqual(batchstore.normalize_proves([1, 2, 3]), [])


class HasActiveSubmissionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.results_dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_dir_means_no_submission(self):
        self.assertFalse(batchstore.has_active_submission(self.results_dir, "d1"))

    def test_empty_dir_means_no_submission(self):
        d = pathlib.Path(self.results_dir) / "d1"
        d.mkdir()
        self.assertFalse(batchstore.has_active_submission(self.results_dir, "d1"))

    def test_decided_batch_holds_slot(self):
        sha = hashlib.sha256(b"text").hexdigest()
        write_batch(
            self.results_dir,
            "d1",
            "aaaaaa",
            make_record("d1", "aaaaaa", sha),
            decision_outcome="proven",
        )
        self.assertTrue(batchstore.has_active_submission(self.results_dir, "d1", sha))

    def test_older_version_does_not_hold_slot(self):
        sha_new = hashlib.sha256(b"new").hexdigest()
        sha_old = hashlib.sha256(b"old").hexdigest()
        write_batch(
            self.results_dir,
            "d1",
            "aaaaaa",
            make_record("d1", "aaaaaa", sha_old),
            decision_outcome="proven",
        )
        # Old hash != current hash: the batch does not hold the slot.
        self.assertFalse(
            batchstore.has_active_submission(self.results_dir, "d1", sha_new)
        )

    def test_three_unclear_batches_mean_submission_still_held(self):
        sha = hashlib.sha256(b"text").hexdigest()
        for i in range(3):
            write_batch(
                self.results_dir,
                "d1",
                f"aaaa0{i}",
                make_record("d1", f"aaaa0{i}", sha),
                decision_outcome="unclear",
            )
        # MAX_UNCLEAR_BATCHES unclear batches hold the slot.
        self.assertTrue(batchstore.has_active_submission(self.results_dir, "d1", sha))

    def test_two_unclear_batches_do_not_hold_slot(self):
        sha = hashlib.sha256(b"text").hexdigest()
        for i in range(2):
            write_batch(
                self.results_dir,
                "d1",
                f"aaaa0{i}",
                make_record("d1", f"aaaa0{i}", sha),
                decision_outcome="unclear",
            )
        self.assertFalse(batchstore.has_active_submission(self.results_dir, "d1", sha))

    def test_unreadable_decision_means_submitted(self):
        sha = hashlib.sha256(b"text").hexdigest()
        d = pathlib.Path(self.results_dir) / "d1"
        d.mkdir()
        (d / "batch-aaaaaa.json").write_text(
            json.dumps({"decree_sha256": sha}), encoding="utf-8"
        )
        # No decision file at all -> unreadable -> submitted.
        self.assertTrue(batchstore.has_active_submission(self.results_dir, "d1", sha))


class DecreeHashTest(unittest.TestCase):
    def test_hash_is_deterministic(self):
        h1 = batchstore.decree_hash("hello")
        h2 = batchstore.decree_hash("hello")
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)

    def test_different_texts_different_hashes(self):
        self.assertNotEqual(batchstore.decree_hash("a"), batchstore.decree_hash("b"))


class ResultConfigMapTest(unittest.TestCase):
    def test_non_object_result_is_invalid(self):
        for raw in ("null", "[]", "1"):
            decoded = batchstore.decode_result({"result.json": raw, "verdict": "PASS"})
            self.assertEqual(decoded["verdict"], "INVALID")

    def test_encode_and_decode_result(self):
        result = {"verdict": "PASS", "reasons": [], "assertions": []}
        data = batchstore.encode_result(result)
        self.assertIn("result.json", data)
        decoded = batchstore.decode_result(data)
        self.assertEqual(decoded["verdict"], "PASS")

    def test_decode_invalid_result(self):
        decoded = batchstore.decode_result({})
        self.assertEqual(decoded["verdict"], "INVALID")

    def test_decode_malformed_json(self):
        decoded = batchstore.decode_result({"result.json": "not json"})
        self.assertEqual(decoded["verdict"], "INVALID")


class FitVerdictTest(unittest.TestCase):
    def test_fit_verdict_bool(self):
        self.assertTrue(bool(batchstore.FitVerdict(True, "", False)))
        self.assertFalse(bool(batchstore.FitVerdict(False, "cap", False)))

    def test_fit_verdict_repr(self):
        v = batchstore.FitVerdict(False, "disk full", False)
        self.assertIn("disk full", repr(v))
        self.assertIn("never=False", repr(v))


class VerdictForTest(unittest.TestCase):
    def test_verdict_for_returns_stored_verdict(self):
        record = make_record("d1", "aaaaaa", hashlib.sha256(b"x").hexdigest())
        results = {
            "aaaaaa-c1": {"verdict": "PASS", "decree_sha256": record["decree_sha256"]}
        }
        self.assertEqual(batchstore.verdict_for(record, results, "aaaaaa-c1"), "PASS")

    def test_verdict_for_missing_result(self):
        record = make_record("d1", "aaaaaa", hashlib.sha256(b"x").hexdigest())
        self.assertIsNone(batchstore.verdict_for(record, {}, "aaaaaa-c1"))

    def test_verdict_for_invalid_verdict(self):
        record = make_record("d1", "aaaaaa", hashlib.sha256(b"x").hexdigest())
        results = {
            "aaaaaa-c1": {"verdict": "WEIRD", "decree_sha256": record["decree_sha256"]}
        }
        self.assertEqual(
            batchstore.verdict_for(record, results, "aaaaaa-c1"), "INVALID"
        )

    def test_verdict_for_wrong_sha(self):
        record = make_record("d1", "aaaaaa", hashlib.sha256(b"x").hexdigest())
        results = {
            "aaaaaa-c1": {
                "verdict": "PASS",
                "decree_sha256": hashlib.sha256(b"y").hexdigest(),
            }
        }
        self.assertEqual(
            batchstore.verdict_for(record, results, "aaaaaa-c1"), "INVALID"
        )


class CheckboxTickingTest(unittest.TestCase):
    def test_tick_criterion_matches_and_ticks(self):
        body = "- [ ] unit tests\n- [ ] Live: the family leaves\n- [x] done\n"
        new_body, refusal = batchstore.tick_criterion(body, "the family leaves")
        self.assertEqual(refusal, "")
        self.assertIn("- [x] Live: the family leaves", new_body)
        self.assertEqual(batchstore.unticked(new_body), 1)

    def test_tick_criterion_no_match(self):
        body = "- [ ] other\n"
        new_body, refusal = batchstore.tick_criterion(body, "nothing like it")
        self.assertEqual(refusal, "no checkbox matches the decree criterion")
        self.assertEqual(new_body, body)

    def test_tick_criterion_already_ticked(self):
        body = "- [x] Live: the family leaves\n"
        new_body, refusal = batchstore.tick_criterion(body, "the family leaves")
        self.assertEqual(refusal, "")
        self.assertEqual(new_body, body)

    def test_tick_criterion_ambiguous(self):
        body = "- [ ] Live: the family leaves\n- [ ] Live: the family leaves\n"
        _new_body, refusal = batchstore.tick_criterion(body, "the family leaves")
        self.assertEqual(refusal, "multiple checkboxes match the decree criterion")

    def test_tick_criterion_ignores_fenced_code(self):
        body = "```\n- [ ] The family leaves.\n```\n- [ ] Rollout.\n"
        new_body, refusal = batchstore.tick_criterion(body, "the family leaves")
        self.assertEqual(refusal, "no checkbox matches the decree criterion")
        self.assertEqual(batchstore.unticked(new_body), 1)

    def test_unticked_counts_boxes(self):
        body = "- [ ] one\n- [x] two\n- [ ] three\n"
        self.assertEqual(batchstore.unticked(body), 2)


class SafeReasonTest(unittest.TestCase):
    def test_safe_reason_collapses_whitespace(self):
        self.assertEqual(batchstore.safe_reason("  a   b  "), "a b")

    def test_safe_reason_withholds_private_name(self):
        self.assertEqual(
            batchstore.safe_reason(
                "failed on myhost.example.com", private_names=("myhost.example.com",)
            ),
            "[reason withheld by privacy guard]",
        )

    def test_safe_reason_withholds_ip(self):
        self.assertEqual(
            batchstore.safe_reason("failed at 192.0.2.1"),
            "[reason withheld by privacy guard]",
        )

    def test_safe_reason_withholds_pod_name(self):
        self.assertEqual(
            batchstore.safe_reason("pod eph-aaaaaaa-c1-abc123 failed"),
            "[reason withheld by privacy guard]",
        )

    def test_safe_reason_withholds_run_name(self):
        self.assertEqual(
            batchstore.safe_reason("run eph-aaaaaa-c1 started"),
            "[reason withheld by privacy guard]",
        )


class WantedPairsTest(unittest.TestCase):
    def test_equal_arm_counts(self):
        record = {"runs_wanted": {"control": 3, "treatment": 3}}
        self.assertEqual(batchstore.wanted_pairs(record), (3, 3))

    def test_unequal_arm_counts(self):
        record = {"runs_wanted": {"control": 1, "treatment": 3}}
        self.assertEqual(batchstore.wanted_pairs(record), (None, 3))

    def test_missing_runs_wanted_defaults(self):
        record = {}
        self.assertEqual(batchstore.wanted_pairs(record), (3, 3))
