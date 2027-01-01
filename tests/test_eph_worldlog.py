"""The kept logs of a run that did not pass: written by the judge, cleared by collect."""

import base64
import dataclasses
import gzip
import json
import pathlib
import random
import tempfile
import unittest

from eph_fakes import FakeCluster, make_cfg
from ephemeral import collect, judge, kube, runcfg, worldlog
from test_eph_collect import Base

NOW = 1794787200.0  # 2026-11-16T00:00:00Z
NODES = {"node-a": {"claim": "client-data-a", "max_worlds": 1}}


def unpacked(cm, key):
    return gzip.decompress(base64.b64decode(cm["binaryData"][key])).decode()


class PackTailTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = pathlib.Path(tmp.name) / "Module.log"

    def test_a_small_log_is_kept_whole(self):
        self.path.write_text("first line\nlast line\n", encoding="utf-8")
        packed = worldlog.pack_tail(self.path)
        self.assertEqual(gzip.decompress(packed), b"first line\nlast line\n")

    def test_a_log_over_the_cap_keeps_its_end_in_whole_lines(self):
        rng = random.Random(7)  # noqa: S311 - filler text that packs badly
        lines = [f"{n} {rng.getrandbits(256):x}" for n in range(4000)]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        packed = worldlog.pack_tail(self.path, cap=20000)
        self.assertLessEqual(len(packed), 20000)
        kept = gzip.decompress(packed).decode().splitlines()
        self.assertGreater(len(kept), 100)
        self.assertEqual(kept, lines[-len(kept) :])

    def test_only_the_tail_of_a_large_file_is_read(self):
        self.path.write_text("old\n" * 1000 + "new\n" * 10, encoding="utf-8")
        packed = worldlog.pack_tail(self.path, tail=42)
        self.assertEqual(gzip.decompress(packed), b"new\n" * 10)

    def test_one_endless_line_ends_and_stays_under_the_cap(self):
        self.path.write_bytes(random.Random(7).randbytes(5000).replace(b"\n", b"x"))  # noqa: S311
        self.assertLessEqual(len(worldlog.pack_tail(self.path, cap=1000)), 1000)


class JudgeKeepsLogsTest(unittest.TestCase):
    """judge.run with an unreadable decree is INVALID without a database."""

    def run_judge(self, write=None, bridge=True):
        stored, out = [], []

        class Store:
            def write(self, cm):
                if write:
                    write(cm)
                stored.append(cm)

        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "Module.log").write_text("the raid wiped\n", encoding="utf-8")
            if bridge:
                (d / "Bridge.log").write_text("bridge up\n", encoding="utf-8")
            rc = judge.run(
                str(d / "missing.yaml"),
                {"EPH_NAMESPACE": "eph-ns", "EPH_RUN_ID": "abc123-t1", "EPH_ARM": "treatment"},
                store=Store(),
                log_path=str(d / "Module.log"),
                bridge_log_path=str(d / "Bridge.log"),
                out=out.append,
            )  # fmt: skip
        return rc, stored, "\n".join(out)

    def test_an_invalid_run_keeps_both_logs_after_its_result(self):
        rc, stored, _ = self.run_judge()
        self.assertEqual(rc, 0)
        self.assertEqual(
            [cm["metadata"]["name"] for cm in stored],
            ["eph-result-abc123-t1", "eph-result-abc123-t1-log"],
        )
        log = stored[1]
        self.assertEqual(unpacked(log, "server.log.gz"), "the raid wiped\n")
        self.assertEqual(unpacked(log, "bridge.log.gz"), "bridge up\n")
        self.assertEqual(log["metadata"]["namespace"], "eph-ns")
        # the dispatcher lists results by eph/verdict and must not list this one
        self.assertNotIn("eph/verdict", log["metadata"]["labels"])
        self.assertEqual(log["metadata"]["labels"]["eph/log"], "true")

    def test_the_real_store_takes_the_name_and_the_cap_fits_a_configmap(self):
        _, stored, _ = self.run_judge()
        bodies = []

        def http(method, url, headers, body):
            bodies.append(json.loads(body))
            return 201, b"{}"

        judge.ConfigMapStore("https://api.example.invalid", "t", "eph-ns", http).write(
            stored[1]
        )
        self.assertEqual(bodies[0]["metadata"]["name"], "eph-result-abc123-t1-log")
        self.assertLess(2 * worldlog.PACKED_CAP_BYTES, 1024 * 1024)

    def test_a_world_without_a_bridge_keeps_the_server_log_alone(self):
        _, stored, out = self.run_judge(bridge=False)
        self.assertEqual(list(stored[1]["binaryData"]), ["server.log.gz"])
        self.assertNotIn("not kept", out)

    def test_a_refused_log_leaves_the_verdict_and_the_exit_code(self):
        def refuse(cm):
            if cm["metadata"]["name"].endswith("-log"):
                raise judge.JudgeError("result ConfigMap refused with HTTP 413")

        rc, stored, out = self.run_judge(write=refuse)
        self.assertEqual(rc, 0)
        self.assertEqual([cm["data"]["verdict"] for cm in stored], ["INVALID"])
        self.assertIn("log not kept: result ConfigMap refused with HTTP 413", out)

    def test_an_unreadable_log_is_said_and_the_other_one_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = pathlib.Path(tmp) / "Bridge.log"
            good.write_text("bridge up\n", encoding="utf-8")
            out = []
            result = {"verdict": "FAIL", "run_id": "r-c1", "decree": "d", "arm": "control"}  # fmt: skip
            log = worldlog.configmap(
                judge.result_configmap(result, "eph-ns"),
                "r-c1",
                {worldlog.SERVER: tmp, worldlog.BRIDGE: str(good)},
                out.append,
            )
        self.assertEqual(list(log["binaryData"]), ["bridge.log.gz"])
        self.assertEqual(out, ["log not kept: server.log.gz: IsADirectoryError"])


class PassKeepsNoLogTest(unittest.TestCase):
    def test_a_pass_writes_its_result_only(self):
        stored = []

        class Store:
            def write(self, cm):
                stored.append(cm["metadata"]["name"])

        real = judge._judge
        self.addCleanup(setattr, judge, "_judge", real)
        judge._judge = lambda *a, **k: {
            "verdict": "PASS", "reasons": [], "decree": "d", "run_id": "r-t1",
            "arm": "treatment",
        }  # fmt: skip
        with tempfile.TemporaryDirectory() as tmp:
            log = pathlib.Path(tmp) / "Module.log"
            log.write_text("all good\n", encoding="utf-8")
            judge.run(
                str(log), {"EPH_NAMESPACE": "eph-ns"}, store=Store(),
                log_path=str(log), out=lambda line: None,
            )  # fmt: skip
        self.assertEqual(stored, ["eph-result-r-t1"])


def put_log(cluster, rid, created, size=30):
    cluster.put("configmaps", "wow-ephemeral", f"eph-result-{rid}-log", {
        "metadata": {"labels": {"eph/log": "true", "eph/decree": "demo-decree"},
                     "creationTimestamp": created},
        "binaryData": {"server.log.gz": base64.b64encode(b"x" * size).decode()}})  # fmt: skip


class PruneTest(unittest.TestCase):
    def setUp(self):
        self.c, self.out = FakeCluster(), []
        self.k = kube.Kubectl("wow-ephemeral", runner=self.c)

    def left(self):
        return [
            o["metadata"]["name"]
            for o in self.c.of("configmaps", "wow-ephemeral")
            if "eph/log" in o["metadata"].get("labels", {})
        ]

    def test_a_log_goes_after_its_days(self):
        put_log(self.c, "old-c1", "2026-11-10T23:59:59Z")
        put_log(self.c, "new-c1", "2026-11-11T00:00:01Z")
        worldlog.prune(self.k, NOW, 5, 16, self.out.append)
        self.assertEqual(self.left(), ["eph-result-new-c1-log"])
        self.assertEqual(self.out, ["pruned eph-result-old-c1-log"])

    def test_the_oldest_go_first_over_the_size(self):
        for hour, rid in ((1, "a-c1"), (3, "c-c1"), (2, "b-c1")):
            put_log(self.c, rid, f"2026-11-15T0{hour}:00:00Z", size=600 * 1024)
        worldlog.prune(self.k, NOW, 5, 1, self.out.append)
        self.assertEqual(self.left(), ["eph-result-c-c1-log"])

    def test_a_foreign_configmap_with_the_label_is_left_alone(self):
        self.c.put("configmaps", "wow-ephemeral", "eph-run-x", {
            "metadata": {"labels": {"eph/log": "true"},
                         "creationTimestamp": "2026-01-01T00:00:00Z"}})  # fmt: skip
        worldlog.prune(self.k, NOW, 5, 16, self.out.append)
        self.assertEqual(self.left(), ["eph-run-x"])


class CollectClearsLogsTest(Base):
    def test_collect_clears_an_old_log_and_a_dry_run_does_not(self):
        put_log(self.c, "old-c1", "2026-01-01T00:00:00Z")
        key = ("configmaps", "wow-ephemeral", "eph-result-old-c1-log")
        self.collect(post=False)
        self.assertIn(key, self.c.objs)
        self.collect()
        self.assertNotIn(key, self.c.objs)

    def test_a_kept_log_is_never_read_as_a_result(self):
        put_log(self.c, "abc123-c1", "2026-11-15T10:00:00Z")
        got = collect_results(self)
        self.assertEqual(got, {})

    def test_a_refused_delete_does_not_stop_collect(self):
        put_log(self.c, "old-c1", "2026-01-01T00:00:00Z")
        self.c.fail["delete"] = 1
        self.collect()
        self.assertTrue(any("log prune skipped" in line for line in self.logs))


def collect_results(case):
    return collect.Collector(case.cfg, case.k, case.gh, out=case.logs.append).fetch()


class ConfigTest(unittest.TestCase):
    def test_the_defaults_and_a_refused_zero(self):
        cfg = make_cfg("/results")
        self.assertEqual((cfg.log_keep_days, cfg.log_keep_mib), (5, 16))
        raw = dataclasses.asdict(cfg)
        for key in ("log_keep_days", "log_keep_mib"):
            with self.subTest(key), self.assertRaisesRegex(runcfg.ConfigError, key):
                runcfg.from_dict({**raw, "nodes": NODES, key: 0})


if __name__ == "__main__":
    unittest.main()
