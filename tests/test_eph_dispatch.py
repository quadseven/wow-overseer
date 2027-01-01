"""eph dispatch: one dispatcher, a node budget, the disk rule, backfill, early stop."""

import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from eph_fakes import CLASSES, FakeCluster, make_cfg
from ephemeral import dispatch, kube

GIB = 1024**3
T0 = datetime(2026, 11, 15, 10, 0, 0, tzinfo=timezone.utc).timestamp()


def iso(offset=0):
    return datetime.fromtimestamp(T0 + offset, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def job(
    rid,
    arm,
    claim="client-data-a",
    klass="lean",
    age=0,
    suspend=True,
    finished=None,
    started=None,
):
    c = CLASSES[klass]
    status = {}
    if finished:
        status["conditions"] = [
            {"type": finished, "status": "True", "reason": "X", "message": "m"}
        ]
    if started is not None:
        status["startTime"] = iso(started)
        status["active"] = 1
    return {
        "metadata": {
            "name": f"eph-{rid}", "namespace": "wow-ephemeral",
            "creationTimestamp": iso(-age),
            "labels": {"eph/arm": arm, "eph/class": klass, "eph/batch": rid[:6], "eph/decree": "d"},
        },
        "spec": {"suspend": suspend, "template": {"spec": {
            "initContainers": [
                {"name": "mysql", "restartPolicy": "Always", "resources": {
                    "requests": {"ephemeral-storage": c["EPHEMERAL_REQUEST"]},
                    "limits": {"ephemeral-storage": c["EPHEMERAL_LIMIT"]},
                }},
                {"name": "ws", "restartPolicy": "Always", "resources": {
                    "requests": {"cpu": c["WS_CPU_REQUEST"], "memory": c["WS_MEMORY"], "ephemeral-storage": "64Mi"},
                    "limits": {"ephemeral-storage": "512Mi"},
                }},
            ],
            "containers": [{"name": "judge", "resources": {
                "requests": {"cpu": "150m", "memory": "256Mi", "ephemeral-storage": "32Mi"},
                "limits": {"ephemeral-storage": "128Mi"},
            }}],
            "volumes": [
                {"name": "client-data", "persistentVolumeClaim": {"claimName": claim}},
                {"name": "datadir", "emptyDir": {"sizeLimit": c["DATADIR_LIMIT"]}},
                {"name": "logs", "emptyDir": {"sizeLimit": "256Mi"}},
            ],
        }}},
        "status": status,
    }  # fmt: skip


class Base(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_cfg(self.tmp.name)
        # The rules below are each node's own; RelocateTest turns moves back on.
        self.cfg.relocate_waiting = False
        self.c = FakeCluster()
        self.c.now = iso()
        for node in self.cfg.nodes:
            self.c.put("nodes", "", node, {})
        self.kube = kube.Kubectl("wow-ephemeral", runner=self.c)
        self.c.put("resourcequotas", "wow-ephemeral", "wow-ephemeral", {
            "status": {"hard": {"requests.cpu": "10", "requests.memory": "36Gi"},
                       "used": {"requests.cpu": "0", "requests.memory": "0"}}})  # fmt: skip
        self.free(node_a=0.5, node_b=0.5)
        self.now = T0
        self.logs = []

    def free(self, **pct):
        for k, v in pct.items():
            self.c.node_stats["node-" + k[-1]] = {"node": {"fs": {
                "availableBytes": int(100 * GIB * v), "capacityBytes": 100 * GIB}}}  # fmt: skip

    def add(self, *a, **kw):
        j = job(*a, **kw)
        self.c.put("jobs", "wow-ephemeral", j["metadata"]["name"], j)
        return j

    def result(self, rid, verdict):
        self.c.put("configmaps", "wow-ephemeral", f"eph-result-{rid}", {
            "metadata": {"labels": {"eph/verdict": verdict, "eph/arm": "x", "eph/decree": "d"}},
            "data": {"verdict": verdict}})  # fmt: skip

    def tick(self):
        d = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now, out=self.logs.append
        )
        d.holder = "me"
        return d.tick()

    def suspended(self, rid):
        return self.c.objs[("jobs", "wow-ephemeral", f"eph-{rid}")]["spec"]["suspend"]


class BudgetTest(Base):
    def test_namespace_quota_never_requests_relocation(self):
        self.cfg.relocate_waiting = True
        self.c.of("resourcequotas")[0]["status"]["used"]["requests.cpu"] = "10"
        self.add("eeeee1-c1", "control")
        with patch.object(dispatch.Dispatcher, "_relocate") as move:
            move.return_value = None
            self.tick()
            move.assert_not_called()

    def test_starts_at_most_the_node_cap(self):
        for i in range(1, 8):
            self.add(f"aaaaa{i}-c1", "control", age=100 - i)
        self.tick()
        running = [j for j in self.c.of("jobs") if j["spec"]["suspend"] is False]
        self.assertEqual(len(running), 5)

    def test_second_node_takes_one_and_only_one(self):
        self.add("bbbbb1-c1", "control", claim="client-data-b", age=9)
        self.add("bbbbb2-c1", "control", claim="client-data-b", age=8)
        self.tick()
        self.assertFalse(self.suspended("bbbbb1-c1"))
        self.assertTrue(self.suspended("bbbbb2-c1"))

    def test_full_world_is_not_started_on_a_lean_only_node(self):
        self.add("ccccc1-c1", "control", claim="client-data-b", klass="full")
        self.tick()
        self.assertTrue(self.suspended("ccccc1-c1"))

    def test_unknown_claim_is_never_started(self):
        self.add("ddddd1-c1", "control", claim="client-data-organic")
        self.tick()
        self.assertTrue(self.suspended("ddddd1-c1"))

    def test_quota_headroom_is_respected(self):
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"]["used"] = {
            "requests.cpu": "9500m", "requests.memory": "1Gi"}  # fmt: skip
        self.add("eeeee1-c1", "control")
        self.tick()
        self.assertTrue(self.suspended("eeeee1-c1"))

    def test_cpu_request_fits_exactly_at_the_quota_boundary(self):
        status = self.c.of("resourcequotas")[0]["status"]
        status["hard"]["requests.cpu"] = "10100m"
        status["used"]["requests.cpu"] = "8700m"
        self.add("eeeee2-c1", "control")
        queued = self.c.objs[("jobs", "wow-ephemeral", "eph-eeeee2-c1")]
        spec = queued["spec"]["template"]["spec"]
        spec["initContainers"][0]["resources"]["requests"]["cpu"] = "250m"
        self.assertEqual(self.tick(), ["eeeee2-c1"])

    def test_started_but_not_yet_scheduled_worlds_count(self):
        for i in range(1, 4):
            self.add(
                f"fffff{i}-c1", "control", suspend=False
            )  # unsuspended, no pod yet
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"][
            "hard"
        ]["requests.cpu"] = "4"
        self.add("fffff9-c1", "control")
        self.tick()
        self.assertTrue(self.suspended("fffff9-c1"))

    def test_finished_jobs_do_not_count(self):
        for i in range(1, 6):
            self.add(f"11111{i}-c1", "control", suspend=False, finished="Complete")
        self.add("222222-c1", "control")
        self.tick()
        self.assertFalse(self.suspended("222222-c1"))

    def test_ordinary_init_overlaps_earlier_sidecars_and_pod_overhead(self):
        queued = job("aa0010-c1", "control")
        spec = queued["spec"]["template"]["spec"]
        spec["initContainers"] = [
            {"restartPolicy": "Always", "resources": {"requests": {"cpu": "600m", "memory": "200Mi"}}},
            {"resources": {"requests": {"cpu": "800m", "memory": "700Mi"}}},
            {"restartPolicy": "Always", "resources": {"requests": {"cpu": "300m", "memory": "100Mi"}}},
        ]  # fmt: skip
        spec["containers"] = [
            {"resources": {"requests": {"cpu": "100m", "memory": "100Mi"}}}
        ]
        spec["overhead"] = {"cpu": "50m", "memory": "64Mi"}
        self.assertEqual(dispatch._job_quota_usage(queued, "requests.cpu"), 1450)
        self.assertEqual(
            dispatch._job_quota_usage(queued, "requests.memory"), 964 * 1024**2
        )


class StorageQuotaTest(Base):
    def quota(self, resource, hard, used=None):
        quota = self.c.of("resourcequotas")[0]
        status = quota["status"]
        quota["spec"] = {"hard": {**status["hard"], resource: hard}}
        if used is not None:
            status["hard"][resource] = hard
            status["used"][resource] = used
        return status

    def test_full_namespace_storage_requests_keep_a_world_suspended(self):
        self.quota("requests.ephemeral-storage", "12Gi", "12Gi")
        self.add("aa0001-c1", "control")
        self.assertEqual(self.tick(), [])
        self.assertTrue(self.suspended("aa0001-c1"))

    def test_storage_requests_fit_only_when_both_sidecars_and_judge_fit(self):
        status = self.quota("requests.ephemeral-storage", "12Gi", "10145Mi")
        self.add("aa0002-c1", "control")
        self.assertEqual(self.tick(), [])
        status["used"]["requests.ephemeral-storage"] = "10144Mi"
        self.assertEqual(self.tick(), ["aa0002-c1"])

    def test_storage_reserves_pending_jobs_and_same_tick_admissions_across_nodes(self):
        self.quota("requests.ephemeral-storage", "4300Mi", "0")
        self.add("aa0003-c1", "control", suspend=False)
        self.add("aa0004-c1", "control", claim="client-data-b", age=2)
        self.add("aa0005-c1", "control", age=1)
        self.assertEqual(self.tick(), ["aa0004-c1"])
        self.assertTrue(self.suspended("aa0005-c1"))

    def test_created_pod_is_already_in_storage_quota_used(self):
        self.quota("requests.ephemeral-storage", "4288Mi", "2144Mi")
        self.add("aa0011-c1", "control", suspend=False)
        self.add("aa0012-c1", "control")
        self.assertEqual(self.tick(), [])
        running = self.c.objs[("jobs", "wow-ephemeral", "eph-aa0011-c1")]
        running["status"]["active"] = 1
        self.assertEqual(self.tick(), ["aa0012-c1"])

    def test_configured_storage_requests_wait_for_quota_status(self):
        status = self.quota("requests.ephemeral-storage", "12Gi")
        self.add("aa0006-c1", "control")
        self.assertEqual(self.tick(), [])
        status["hard"]["requests.ephemeral-storage"] = "12Gi"
        self.assertEqual(self.tick(), [])
        status["used"]["requests.ephemeral-storage"] = "0"
        self.assertEqual(self.tick(), ["aa0006-c1"])

    def test_storage_limits_can_block_with_request_headroom(self):
        self.quota("requests.ephemeral-storage", "12Gi", "0")
        self.quota("limits.ephemeral-storage", "24Gi", "21Gi")
        self.add("aa0007-c1", "control")
        self.assertEqual(self.tick(), [])
        self.assertTrue(self.suspended("aa0007-c1"))

    def test_storage_limit_includes_overhead_at_quota_boundary(self):
        status = self.quota("limits.ephemeral-storage", "4Gi", "321Mi")
        self.add("aa0013-c1", "control")
        queued = self.c.of("jobs")[0]
        queued["spec"]["template"]["spec"]["overhead"] = {"ephemeral-storage": "64Mi"}
        self.assertEqual(self.tick(), [])
        status["used"]["limits.ephemeral-storage"] = "320Mi"
        self.assertEqual(self.tick(), ["aa0013-c1"])

    def test_overhead_does_not_create_a_storage_limit(self):
        queued = job("aa0014-c1", "control")
        spec = queued["spec"]["template"]["spec"]
        spec["overhead"] = {"ephemeral-storage": "64Mi"}
        for container in spec["initContainers"] + spec["containers"]:
            del container["resources"]["limits"]
        self.assertEqual(
            dispatch._job_quota_usage(queued, "limits.ephemeral-storage"), 0
        )

    def test_namespace_pod_quota_counts_one_for_each_new_world(self):
        self.quota("pods", "2", "1")
        self.add("aa0008-c1", "control", age=2)
        self.add("aa0009-c1", "control", claim="client-data-b", age=1)
        self.assertEqual(self.tick(), ["aa0008-c1"])
        self.assertTrue(self.suspended("aa0009-c1"))


class DiskTest(Base):
    def test_refuses_when_node_would_drop_under_twenty_percent_free(self):
        self.free(node_a=0.23)  # a lean world reserves 2.75 GiB: 20.25 percent is left
        self.add("333333-c1", "control")
        self.tick()
        self.assertFalse(self.suspended("333333-c1"))
        self.c.objs[("jobs", "wow-ephemeral", "eph-333333-c1")]["spec"]["suspend"] = (
            True
        )
        self.free(node_a=0.21)  # 18.25 percent would be left
        self.tick()
        self.assertTrue(self.suspended("333333-c1"))

    def test_a_fixed_floor_admits_a_large_node_under_the_percentage(self):
        # 20% of a big disk reserves too much. A 10 GiB floor on
        # this 100 GiB node admits a world that leaves 12.25 GiB free.
        self.cfg.min_free_gib, self.cfg.min_free_hard_percent = 10, 5
        self.add("a1a1a1-c1", "control")
        self.free(node_a=0.15)
        self.tick()
        self.assertFalse(self.suspended("a1a1a1-c1"))

    def test_a_fixed_floor_still_refuses_under_its_size(self):
        self.cfg.min_free_gib, self.cfg.min_free_hard_percent = 10, 5
        self.add("a2a2a2-c1", "control")
        self.free(node_a=0.10)  # 7.25 GiB would be left
        self.tick()
        self.assertTrue(self.suspended("a2a2a2-c1"))
        self.assertTrue(any("floor of 10 GiB" in line for line in self.logs))

    def test_the_hard_percentage_wins_over_a_small_fixed_floor(self):
        self.cfg.min_free_gib, self.cfg.min_free_hard_percent = 2, 12
        self.add("a3a3a3-c1", "control")
        self.free(node_a=0.13)  # 10.25 GiB left, under the 12 GiB hard floor
        self.tick()
        self.assertTrue(self.suspended("a3a3a3-c1"))

    def test_the_floor_settings_are_validated(self):
        from ephemeral import runcfg

        raw = {
            "results_dir": "/r", "source_namespace": "s",
            "tools_image": "t@sha256:" + "a" * 64,
            "template_images": {"lean": "x", "full": "y"},
            "nodes": {"n": {"claim": "c", "max_worlds": 1}},
        }  # fmt: skip
        self.assertEqual(runcfg.from_dict(raw).min_free_gib, 0)
        self.assertEqual(runcfg.from_dict({**raw, "min_free_gib": 40}).min_free_gib, 40)
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**raw, "min_free_gib": -1})
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**raw, "min_free_hard_percent": 30})

    def test_a_zero_cap_node_is_not_asked_for_its_disk(self):
        self.cfg.nodes["node-b"].max_worlds = 0
        del self.c.node_stats["node-b"]
        self.add("444444-c1", "control", claim="client-data-b")
        self.tick()
        self.assertFalse(any("node stats unreadable" in line for line in self.logs))
        self.assertFalse(
            any(
                "nodes/node-b/proxy/stats/summary" in " ".join(a)
                for a, _ in self.c.calls
            )
        )

    def test_refuses_when_stats_cannot_be_read(self):
        del self.c.node_stats["node-a"]
        self.add("444444-c1", "control")
        self.tick()
        self.assertTrue(self.suspended("444444-c1"))
        self.assertTrue(any("disk" in line for line in self.logs))

    def test_refuses_on_garbage_stats(self):
        self.c.node_stats["node-a"] = {"node": {"fs": {"capacityBytes": 0}}}
        self.add("555555-c1", "control")
        self.tick()
        self.assertTrue(self.suspended("555555-c1"))

    def test_worlds_admitted_this_pass_reserve_their_disk(self):
        self.free(node_a=0.25)  # room for one world's reservation, not two
        self.add("666666-c1", "control", age=5)
        self.add("666666-t1", "treatment", age=4)
        self.tick()
        started = [j for j in self.c.of("jobs") if j["spec"]["suspend"] is False]
        self.assertEqual(len(started), 1)

    def test_recently_started_worlds_still_reserve_their_disk(self):
        self.free(node_a=0.25)
        self.add("777777-c1", "control", suspend=False, started=-10)
        self.add("777777-t1", "treatment")
        self.tick()
        self.assertTrue(self.suspended("777777-t1"))


class MemoryTest(Base):
    """A node whose free memory cannot hold a world is not given one."""

    def put_pod(self, node, memory, phase="Pending"):
        """A pod of this namespace bound to `node`, requesting `memory`."""
        self._pod_n = getattr(self, "_pod_n", 0) + 1
        self.c.put("pods", "wow-ephemeral", f"pod-{self._pod_n}", {
            "spec": {"nodeName": node, "containers": [
                {"resources": {"requests": {"memory": memory}}}]},
            "status": {"phase": phase}})  # fmt: skip

    def published(self):
        doc = self.c.objs[("configmaps", "wow-ephemeral", "eph-node-memory")]
        return json.loads(doc["data"]["free.json"])

    def test_a_node_without_memory_for_the_world_refuses_it_and_says_why(self):
        self.free(node_a=0.9)
        job_need = dispatch.job_memory(job("aa0001-c1", "control"))
        self.assertGreater(job_need, 256 * 1024**2)  # the worldserver sidecar counts
        self.c.node_memory["node-a"] = "16Gi"
        self.put_pod("node-a", "14Gi", "Running")
        self.add("aa0001-c1", "control")
        self.tick()
        self.assertTrue(self.suspended("aa0001-c1"))
        self.assertTrue(
            any("memory: node lacks room for the world" in line for line in self.logs)
        )

    def test_a_node_with_room_starts_it(self):
        self.free(node_a=0.9)
        self.c.node_memory["node-a"] = "32Gi"
        self.put_pod("node-a", "4Gi", "Running")
        self.add("aa0002-c1", "control")
        self.tick()
        self.assertFalse(self.suspended("aa0002-c1"))

    def test_finished_pods_do_not_count_against_the_node(self):
        self.free(node_a=0.9)
        self.c.node_memory["node-a"] = "16Gi"
        self.put_pod("node-a", "14Gi", "Succeeded")
        self.add("aa0003-c1", "control")
        self.tick()
        self.assertFalse(self.suspended("aa0003-c1"))

    def test_worlds_admitted_this_pass_reserve_their_memory(self):
        self.free(node_a=0.9)
        need = dispatch.job_memory(job("aa0004-c1", "control"))
        self.c.node_memory["node-a"] = str(need + need // 2)  # room for one, not two
        self.add("aa0004-c1", "control", age=5)
        self.add("aa0004-t1", "treatment", age=4)
        self.tick()
        started = [j for j in self.c.of("jobs") if j["spec"]["suspend"] is False]
        self.assertEqual(len(started), 1)

    def test_an_unreadable_node_is_not_a_memory_refusal(self):
        self.free(node_a=0.9)
        self.add("aa0005-c1", "control")
        self.tick()
        self.assertFalse(self.suspended("aa0005-c1"))

    def test_no_pod_list_leaves_the_namespace(self):
        self.free(node_a=0.9)
        self.c.node_memory.update({"node-a": "16Gi", "node-b": "16Gi"})
        self.put_pod("node-a", "2Gi", "Running")
        self.add("aa0006-c1", "control")
        self.tick()
        pod_calls = [argv for argv, _ in self.c.calls if "pods" in argv]
        self.assertTrue(pod_calls)
        for argv in pod_calls:
            self.assertEqual(argv[argv.index("-n") + 1], "wow-ephemeral")
            self.assertNotIn("--all-namespaces", argv)
            self.assertNotIn("-A", argv)

    def test_each_node_summary_is_read_once_per_tick(self):
        self.free(node_a=0.9, node_b=0.9)
        self.c.node_memory.update({"node-a": "16Gi", "node-b": "16Gi"})
        self.add("aa0007-c1", "control")
        self.tick()
        reads = [
            argv[-1] for argv, _ in self.c.calls if "stats/summary" in " ".join(argv)
        ]
        self.assertEqual(sorted(reads), [
            "/api/v1/nodes/node-a/proxy/stats/summary",
            "/api/v1/nodes/node-b/proxy/stats/summary"])  # fmt: skip

    def test_a_tick_publishes_free_memory_for_every_configured_node(self):
        self.free(node_a=0.9, node_b=0.9)
        self.c.node_memory.update({"node-a": "32Gi", "node-b": "8Gi"})
        self.put_pod("node-a", "4Gi", "Running")
        self.tick()
        free = self.published()["free"]
        self.assertEqual(free, {"node-a": 28 * GIB, "node-b": 8 * GIB})
        self.assertIn("at", self.published())

    def test_the_next_tick_updates_the_published_map(self):
        self.free(node_a=0.9, node_b=0.9)
        self.c.node_memory.update({"node-a": "32Gi", "node-b": "8Gi"})
        self.tick()
        self.put_pod("node-a", "20Gi", "Running")
        self.tick()
        self.assertEqual(self.published()["free"]["node-a"], 12 * GIB)

    def test_never_nodes_are_not_published(self):
        self.free(node_a=0.9, node_b=0.9)
        self.c.node_memory.update({"node-a": "32Gi", "node-b": "8Gi"})
        self.cfg.never_nodes = ["node-b"]
        self.tick()
        self.assertEqual(set(self.published()["free"]), {"node-a"})

    def test_an_unreadable_node_is_published_as_null(self):
        self.free(node_a=0.9, node_b=0.9)
        self.c.node_memory["node-a"] = "32Gi"  # node-b has no allocatable memory
        self.tick()
        self.assertEqual(self.published()["free"], {"node-a": 32 * GIB, "node-b": None})

    def test_a_failed_publish_is_logged_and_the_tick_goes_on(self):
        self.free(node_a=0.9, node_b=0.9)
        self.c.node_memory.update({"node-a": "32Gi", "node-b": "8Gi"})
        self.add("aa0008-c1", "control")
        self.c.fail = {"eph-node-memory": 1}
        self.tick()
        self.assertTrue(
            any("could not publish node memory" in line for line in self.logs)
        )
        self.assertFalse(self.suspended("aa0008-c1"))

    def test_other_namespaces_pods_count_by_working_set(self):
        self.free(node_a=0.9)
        self.c.node_memory["node-a"] = "16Gi"
        self.c.node_stats["node-a"]["pods"] = [{
            "podRef": {"name": "other", "namespace": "not-ours"},
            "containers": [{"name": "c", "memory": {"workingSetBytes": 14 * GIB}}]}]  # fmt: skip
        self.add("aa0009-c1", "control")
        self.tick()
        self.assertTrue(self.suspended("aa0009-c1"))
        self.assertTrue(
            any("memory: node lacks room for the world" in line for line in self.logs)
        )

    def test_this_namespaces_pods_in_the_summary_are_not_counted_twice(self):
        self.free(node_a=0.9)
        self.c.node_memory["node-a"] = "16Gi"
        self.c.node_stats["node-a"]["pods"] = [{
            "podRef": {"name": "ours", "namespace": "wow-ephemeral"},
            "containers": [{"name": "c", "memory": {"workingSetBytes": 14 * GIB}}]}]  # fmt: skip
        self.add("aa0010-c1", "control")
        self.tick()
        self.assertFalse(self.suspended("aa0010-c1"))


class QueueTest(Base):
    def test_oldest_first(self):
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"][
            "hard"
        ]["requests.cpu"] = "1500m"
        self.add("888888-c1", "control", age=50)
        self.add("999999-c1", "control", age=500)
        self.tick()
        self.assertFalse(self.suspended("999999-c1"))
        self.assertTrue(self.suspended("888888-c1"))

    def test_a_candidate_starts_before_an_older_job_and_stops_no_running_one(self):
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"][
            "hard"
        ]["requests.cpu"] = "1500m"
        self.add("999999-c1", "control", age=500)
        self.add("888888-c1", "control", age=50)
        jobs = {j["metadata"]["name"]: j for j in self.c.of("jobs")}
        jobs["eph-888888-c1"]["metadata"]["labels"]["eph/first"] = "1"
        self.tick()
        self.assertFalse(self.suspended("888888-c1"))
        self.assertTrue(self.suspended("999999-c1"))
        self.add("777777-c1", "control", age=20)
        jobs = {j["metadata"]["name"]: j for j in self.c.of("jobs")}
        jobs["eph-777777-c1"]["metadata"]["labels"]["eph/first"] = "1"
        self.tick()
        self.assertFalse(self.suspended("888888-c1"))
        self.assertTrue(self.suspended("777777-c1"))

    def test_small_job_backfills_past_a_waiting_big_one(self):
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"][
            "hard"
        ]["requests.cpu"] = "1500m"
        self.add("aaaaaa-c1", "control", klass="full", age=100)
        self.add("bbbbbb-c1", "control", klass="lean", age=50)
        self.tick()
        self.assertTrue(self.suspended("aaaaaa-c1"))
        self.assertFalse(self.suspended("bbbbbb-c1"))

    def test_nothing_skips_a_head_that_waited_thirty_minutes(self):
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"][
            "hard"
        ]["requests.cpu"] = "1500m"
        self.add("cccccc-c1", "control", klass="full", age=31 * 60)
        self.add("dddddd-c1", "control", klass="lean", age=50)
        self.tick()
        self.assertTrue(self.suspended("cccccc-c1"))
        self.assertTrue(self.suspended("dddddd-c1"))


class EarlyStopTest(Base):
    def test_second_runs_wait_for_the_first_pair(self):
        for rid, arm in (
            ("abc123-c1", "control"),
            ("abc123-t1", "treatment"),
            ("abc123-c2", "control"),
            ("abc123-t2", "treatment"),
        ):
            self.add(rid, arm)
        self.tick()
        self.assertFalse(self.suspended("abc123-c1"))
        self.assertFalse(self.suspended("abc123-t1"))
        self.assertTrue(self.suspended("abc123-c2"))
        self.assertTrue(self.suspended("abc123-t2"))

    def _pair(self, c1, t1):
        for rid, arm in (("abc123-c1", "control"), ("abc123-t1", "treatment")):
            self.add(rid, arm, suspend=False, finished="Complete")
        self.add("abc123-c2", "control")
        self.add("abc123-t2", "treatment")
        self.result("abc123-c1", c1)
        self.result("abc123-t1", t1)
        self.tick()

    def test_fail_then_pass_releases_the_rest(self):
        self._pair("FAIL", "PASS")
        self.assertFalse(self.suspended("abc123-c2"))
        self.assertFalse(self.suspended("abc123-t2"))

    def test_control_pass_stops_and_removes_the_rest(self):
        self._pair("PASS", "PASS")
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-abc123-c2"), self.c.objs)
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-abc123-t2"), self.c.objs)

    def test_treatment_fail_stops(self):
        self._pair("FAIL", "FAIL")
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-abc123-c2"), self.c.objs)

    def test_invalid_first_pair_stops(self):
        self._pair("INVALID", "PASS")
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-abc123-t2"), self.c.objs)

    def _later_runs(self, age):
        for rid, arm in (("abc123-c2", "control"), ("abc123-t2", "treatment")):
            self.add(rid, arm, age=age)

    def test_runs_whose_first_pair_is_gone_are_removed(self):
        # No Job and no result for either first run: nothing can ever release these.
        self._later_runs(age=3600)
        self.tick()
        for rid in ("abc123-c2", "abc123-t2"):
            self.assertNotIn(("jobs", "wow-ephemeral", f"eph-{rid}"), self.c.objs)
            self.assertIn(
                ("configmaps", "wow-ephemeral", f"eph-result-{rid}"), self.c.objs
            )
        self.assertTrue(any("can never start" in line for line in self.logs))

    def test_one_lost_first_run_strands_the_rest(self):
        self.add("abc123-t1", "treatment", suspend=False)
        self._later_runs(age=3600)
        self.tick()
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-abc123-c2"), self.c.objs)

    def test_a_batch_still_being_submitted_is_left_alone(self):
        self._later_runs(age=60)
        self.tick()
        self.assertTrue(self.suspended("abc123-c2"))
        self.assertTrue(self.suspended("abc123-t2"))


class SynthesisTest(Base):
    def test_a_finished_job_without_a_result_becomes_invalid(self):
        self.add("abc999-c1", "control", suspend=False, finished="Failed")
        self.tick()
        cm = self.c.objs[("configmaps", "wow-ephemeral", "eph-result-abc999-c1")]
        self.assertEqual(cm["data"]["verdict"], "INVALID")
        self.assertEqual(cm["metadata"]["labels"]["eph/verdict"], "INVALID")
        self.assertIn("no result", json.loads(cm["data"]["result.json"])["reasons"][0])

    def test_a_world_that_failed_keeps_the_failed_container_and_seed_logs(self):
        # The pods go with the Job, so the cause is read before anything removes it.
        self.add("abc997-c1", "control", suspend=False, finished="Failed")
        pod = "eph-abc997-c1-x1y2z"
        self.c.put("pods", "wow-ephemeral", pod, {
            "metadata": {"labels": {"job-name": "eph-abc997-c1"}},
            "status": {"initContainerStatuses": [
                {"name": "seed", "state": {"terminated": {"exitCode": 0}}},
                {"name": "seed-conf", "state": {"terminated": {
                    "exitCode": 1, "reason": "Error"}}},
                {"name": "worldserver", "state": {"waiting": {
                    "reason": "PodInitializing"}}},
            ]},
        })  # fmt: skip
        lines = "\n".join(f"line {i}" for i in range(100))
        self.c.pod_logs[(pod, "seed-conf")] = (
            lines + "\noverride key not present in mod_overseer.conf.dist: X"
        )
        self.c.pod_logs[(pod, "seed")] = "applied 4 statements"
        self.tick()
        res = json.loads(
            self.c.objs[("configmaps", "wow-ephemeral", "eph-result-abc997-c1")][
                "data"
            ]["result.json"]
        )
        self.assertIn("container seed-conf exited 1", res["reasons"][0])
        tails = {c["name"]: c["tail"] for c in res["logs"]["pod_containers"]}
        self.assertEqual(list(tails), ["seed-conf", "seed"])
        self.assertEqual(len(tails["seed-conf"]), dispatch.FAILURE_LOG_LINES)
        self.assertIn("not present", tails["seed-conf"][-1])
        self.assertEqual(tails["seed"], ["applied 4 statements"])

    def test_a_world_with_no_pod_left_says_so(self):
        self.add("abc996-c1", "control", suspend=False, finished="Failed")
        self.tick()
        res = json.loads(
            self.c.objs[("configmaps", "wow-ephemeral", "eph-result-abc996-c1")][
                "data"
            ]["result.json"]
        )
        self.assertIn("no pod is left", res["logs"]["error"])

    def test_an_existing_result_is_not_overwritten(self):
        self.add("abc998-c1", "control", suspend=False, finished="Complete")
        self.result("abc998-c1", "PASS")
        self.tick()
        self.assertEqual(
            self.c.objs[("configmaps", "wow-ephemeral", "eph-result-abc998-c1")][
                "data"
            ]["verdict"],
            "PASS",
        )


BAD_IMAGE = "registry.example.com/db@sha256:" + "9" * 64


class StuckPullTest(Base):
    """A started world whose pod never pulls an image gives its slot back."""

    def pod(self, rid, age, reason="ImagePullBackOff", init=True, phase="Pending"):
        status = {"phase": phase}
        waiting = {
            "name": "mysql",
            "image": BAD_IMAGE,
            "state": {"waiting": {"reason": reason, "message": "pull refused"}},
        }
        status["initContainerStatuses" if init else "containerStatuses"] = [waiting]
        if reason == "Unschedulable":
            status = {
                "phase": "Pending",
                "conditions": [{"type": "PodScheduled", "status": "False",
                                "reason": "Unschedulable"}],
            }  # fmt: skip
        self.c.put("pods", "wow-ephemeral", f"eph-{rid}-x1y2z", {
            "metadata": {"labels": {"job-name": f"eph-{rid}", "eph/arm": "control"},
                         "creationTimestamp": iso(-age)},
            "status": status,
        })  # fmt: skip

    def result_of(self, rid):
        cm = self.c.objs.get(("configmaps", "wow-ephemeral", f"eph-result-{rid}"))
        return cm and json.loads(cm["data"]["result.json"])

    def test_a_pull_failure_past_the_grace_is_invalid_and_frees_the_node(self):
        self.add("aaa111-c1", "control", claim="client-data-b", suspend=False,
                 started=-20 * 60, age=20 * 60)  # fmt: skip
        self.pod("aaa111-c1", age=20 * 60)
        self.add("bbb222-c1", "control", claim="client-data-b", age=35 * 60)
        self.tick()
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-aaa111-c1"), self.c.objs)
        res = self.result_of("aaa111-c1")
        self.assertEqual(res["verdict"], "INVALID")
        self.assertIn("ImagePullBackOff", res["reasons"][0])
        self.assertIn(BAD_IMAGE, res["reasons"][0])
        self.assertIn("mysql", res["reasons"][0])
        cm = self.c.objs[("configmaps", "wow-ephemeral", "eph-result-aaa111-c1")]
        self.assertEqual(cm["metadata"]["labels"]["eph/verdict"], "INVALID")
        self.assertFalse(self.suspended("bbb222-c1"))

    def test_a_main_container_pull_failure_counts_too(self):
        self.add("aaa112-c1", "control", suspend=False, started=-20 * 60)
        self.pod("aaa112-c1", age=20 * 60, reason="ErrImagePull", init=False)
        self.tick()
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-aaa112-c1"), self.c.objs)
        self.assertIn("ErrImagePull", self.result_of("aaa112-c1")["reasons"][0])

    def test_a_pull_failure_inside_the_grace_is_left_alone(self):
        self.add("aaa113-c1", "control", claim="client-data-b", suspend=False,
                 started=-5 * 60)  # fmt: skip
        self.pod("aaa113-c1", age=5 * 60)
        self.add("bbb223-c1", "control", claim="client-data-b")
        self.tick()
        self.assertIn(("jobs", "wow-ephemeral", "eph-aaa113-c1"), self.c.objs)
        self.assertIsNone(self.result_of("aaa113-c1"))
        self.assertTrue(self.suspended("bbb223-c1"))

    def test_a_pod_pending_for_cpu_is_not_a_pull_failure(self):
        self.add("aaa114-c1", "control", suspend=False, started=-20 * 60)
        self.pod("aaa114-c1", age=20 * 60, reason="Unschedulable")
        self.tick()
        self.assertIn(("jobs", "wow-ephemeral", "eph-aaa114-c1"), self.c.objs)
        self.assertIsNone(self.result_of("aaa114-c1"))

    def test_a_pod_still_creating_is_not_a_pull_failure(self):
        self.add("aaa115-c1", "control", suspend=False, started=-20 * 60)
        self.pod("aaa115-c1", age=20 * 60, reason="PodInitializing")
        self.tick()
        self.assertIn(("jobs", "wow-ephemeral", "eph-aaa115-c1"), self.c.objs)

    def test_a_refused_pod_list_leaves_the_tick_working(self):
        self.add("aaa116-c1", "control", claim="client-data-b", suspend=False,
                 started=-20 * 60)  # fmt: skip
        self.pod("aaa116-c1", age=20 * 60)
        self.add("bbb226-c1", "control")
        self.c.fail["pods"] = 1
        self.tick()
        self.assertIn(("jobs", "wow-ephemeral", "eph-aaa116-c1"), self.c.objs)
        self.assertFalse(self.suspended("bbb226-c1"))
        self.assertTrue(any("pods unreadable" in line for line in self.logs))

    def test_a_suspended_or_finished_job_is_never_judged_by_its_pod(self):
        self.add("aaa117-c1", "control", suspend=False, finished="Failed")
        self.result("aaa117-c1", "INVALID")
        self.pod("aaa117-c1", age=20 * 60)
        self.tick()
        self.assertIn(("jobs", "wow-ephemeral", "eph-aaa117-c1"), self.c.objs)

    def test_a_failed_result_write_keeps_the_job_for_the_next_pass(self):
        self.add("aaa118-c1", "control", suspend=False, started=-20 * 60)
        self.pod("aaa118-c1", age=20 * 60)
        self.c.fail["eph-result-aaa118-c1"] = 1
        self.tick()
        self.assertIn(("jobs", "wow-ephemeral", "eph-aaa118-c1"), self.c.objs)

    def test_a_stuck_first_control_stops_its_batch_on_the_same_pass(self):
        self.add("abc777-c1", "control", suspend=False, started=-20 * 60)
        self.add("abc777-t1", "treatment", suspend=False, finished="Complete")
        self.result("abc777-t1", "PASS")
        self.pod("abc777-c1", age=20 * 60)
        self.add("abc777-c2", "control")
        self.tick()
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-abc777-c2"), self.c.objs)

    def test_the_grace_is_a_runner_setting(self):
        self.cfg.image_pull_grace_seconds = 60
        self.add("aaa119-c1", "control", suspend=False, started=-5 * 60)
        self.pod("aaa119-c1", age=5 * 60)
        self.tick()
        self.assertNotIn(("jobs", "wow-ephemeral", "eph-aaa119-c1"), self.c.objs)


class UnschedulableTest(Base):
    """A started world the scheduler refuses for memory goes back to the queue (#3570)."""

    MESSAGE = "0/10 nodes are available: 1 Insufficient memory, 9 node(s) didn't match Pod's node affinity."

    def pod(self, rid, age, message=MESSAGE):
        self.c.put("pods", "wow-ephemeral", f"eph-{rid}-x1y2z", {
            "metadata": {"labels": {"job-name": f"eph-{rid}", "eph/arm": "control"},
                         "creationTimestamp": iso(-age)},
            "status": {"phase": "Pending", "conditions": [
                {"type": "PodScheduled", "status": "False", "reason": "Unschedulable",
                 "message": message}]},
        })  # fmt: skip

    def job_obj(self, rid):
        return self.c.objs[("jobs", "wow-ephemeral", f"eph-{rid}")]

    def result_of(self, rid):
        return self.c.objs.get(("configmaps", "wow-ephemeral", f"eph-result-{rid}"))

    def test_a_world_unscheduled_for_memory_past_the_grace_is_suspended_with_its_reason(
        self,
    ):
        self.add("ccc111-c1", "control", suspend=False, started=-20 * 60, age=20 * 60)
        self.pod("ccc111-c1", age=20 * 60)
        self.tick()
        j = self.job_obj("ccc111-c1")
        self.assertTrue(j["spec"]["suspend"])
        why = j["metadata"]["annotations"]["eph/requeued"]
        self.assertIn("unscheduled for memory", why)
        self.assertIn("Insufficient memory", why)
        self.assertTrue(
            any(
                "ccc111-c1" in line and "back in the queue" in line
                for line in self.logs
            )
        )
        # Nothing ran, so it is not an INVALID run.
        self.assertIsNone(self.result_of("ccc111-c1"))

    def test_the_requeued_world_gives_its_slot_to_the_next_waiting_job(self):
        self.add("ccc112-c1", "control", claim="client-data-b", suspend=False,
                 started=-20 * 60, age=20 * 60)  # fmt: skip
        self.pod("ccc112-c1", age=20 * 60)
        self.add("ddd222-c1", "control", claim="client-data-b", age=35 * 60)
        self.tick()
        self.assertTrue(self.suspended("ccc112-c1"))
        self.assertFalse(self.suspended("ddd222-c1"))

    def test_inside_the_grace_it_is_left_alone(self):
        self.add("ccc113-c1", "control", suspend=False, started=-5 * 60)
        self.pod("ccc113-c1", age=5 * 60)
        self.tick()
        self.assertFalse(self.suspended("ccc113-c1"))

    def test_a_pod_unschedulable_for_another_reason_is_left_alone(self):
        self.add("ccc114-c1", "control", suspend=False, started=-20 * 60)
        self.pod("ccc114-c1", age=20 * 60,
                 message="0/10 nodes are available: 1 Insufficient cpu.")  # fmt: skip
        self.tick()
        self.assertFalse(self.suspended("ccc114-c1"))

    def test_a_refused_pod_list_skips_the_check_and_keeps_the_tick(self):
        self.add("ccc115-c1", "control", suspend=False, started=-20 * 60)
        self.pod("ccc115-c1", age=20 * 60)
        self.c.fail["pods"] = 2
        self.tick()
        self.assertFalse(self.suspended("ccc115-c1"))

    def test_the_grace_is_a_runner_setting(self):
        self.cfg.unschedulable_grace_seconds = 60
        self.add("ccc116-c1", "control", suspend=False, started=-5 * 60)
        self.pod("ccc116-c1", age=5 * 60)
        self.tick()
        self.assertTrue(self.suspended("ccc116-c1"))

    def test_a_requeued_first_run_keeps_the_rest_of_its_batch(self):
        """A requeued first control is waiting, not lost: its batch must survive.

        Before the fix the requeue dropped the Job from the pass's list, so
        the lost-first-run check removed every later run as INVALID on the
        same pass (batches 2f2244 and 0fcd51 on 2026-12-10)."""
        self.add("ccc117-c1", "control", suspend=False, started=-20 * 60,
                 age=40 * 60)  # fmt: skip
        self.pod("ccc117-c1", age=20 * 60)
        for rid, arm in (("ccc117-t1", "treatment"), ("ccc117-c2", "control"),
                         ("ccc117-t2", "treatment")):  # fmt: skip
            self.add(rid, arm, age=40 * 60)
        self.tick()
        self.assertTrue(self.suspended("ccc117-c1"))
        for rid in ("ccc117-t1", "ccc117-c2", "ccc117-t2"):
            self.assertIn(("jobs", "wow-ephemeral", f"eph-{rid}"), self.c.objs)
            self.assertIsNone(self.result_of(rid))
        self.assertFalse(any("can never start" in line for line in self.logs))

    def test_a_requeued_world_is_not_started_again_on_the_same_pass(self):
        self.add("ccc118-c1", "control", suspend=False, started=-20 * 60,
                 age=40 * 60)  # fmt: skip
        self.pod("ccc118-c1", age=20 * 60)
        started = self.tick()
        self.assertNotIn("ccc118-c1", started)
        self.assertTrue(self.suspended("ccc118-c1"))


class LeaseTest(Base):
    def test_second_dispatcher_is_refused_while_the_lease_is_live(self):
        a = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now, out=lambda *_: None
        )
        a.holder = "one"
        a.tick()
        b = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now + 10, out=lambda *_: None
        )
        b.holder = "two"
        with self.assertRaises(dispatch.LeaseHeld):
            b.tick()

    def test_an_expired_lease_is_taken_over_and_the_holder_renews(self):
        a = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now, out=lambda *_: None
        )
        a.holder = "one"
        a.tick()
        a.tick()
        b = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now + 3600, out=lambda *_: None
        )
        b.holder = "two"
        b.tick()
        lease = self.c.objs[
            ("leases.coordination.k8s.io", "wow-ephemeral", "eph-dispatcher")
        ]
        self.assertEqual(lease["spec"]["holderIdentity"], "two")

    def test_a_lost_race_is_refused(self):
        a = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now, out=lambda *_: None
        )
        a.holder = "one"
        a.tick()
        self.c.fail["replace"] = 1
        with self.assertRaises(dispatch.LeaseHeld):
            a.tick()


class StandbyTest(Base):
    LEASE = ("leases.coordination.k8s.io", "wow-ephemeral", "eph-dispatcher")

    def dispatcher(self, holder, clock):
        d = dispatch.Dispatcher(self.cfg, self.kube, clock=clock, out=self.logs.append)
        d.holder = holder
        return d

    def test_a_standby_dispatcher_waits_for_a_live_lease_then_takes_over_by_itself(
        self,
    ):
        a = self.dispatcher("one", lambda: self.now)
        a.tick()
        clock = {"t": self.now + 10}
        b = self.dispatcher("two", lambda: clock["t"])
        naps = []

        def sleep(seconds):
            naps.append(seconds)
            clock["t"] += 3600  # the holder never renews: the lease runs out
            if len(naps) > 3:
                raise KeyboardInterrupt

        self.assertEqual(b.run(interval=15, sleep=sleep, standby=True), 0)
        self.assertEqual(self.c.objs[self.LEASE]["spec"]["holderIdentity"], "")
        standby_lines = [m for m in self.logs if m.startswith("standby:")]
        self.assertEqual(len(standby_lines), 1)
        self.assertIn("held by one", standby_lines[0])
        self.assertTrue(any("standby over" in m for m in self.logs))
        self.assertEqual(naps[0], 15)

    def test_without_standby_a_held_lease_still_raises(self):
        self.dispatcher("one", lambda: self.now).tick()
        b = self.dispatcher("two", lambda: self.now + 10)
        with self.assertRaises(dispatch.LeaseHeld):
            b.run(sleep=lambda s: None)

    def test_once_keeps_the_strict_answer_even_in_standby(self):
        self.dispatcher("one", lambda: self.now).tick()
        b = self.dispatcher("two", lambda: self.now + 10)
        with self.assertRaises(dispatch.LeaseHeld):
            b.run(once=True, standby=True, sleep=lambda s: None)

    def test_a_standby_never_starts_a_world_while_it_waits(self):
        self.add("aaaaaa-c1", "control")
        self.dispatcher("one", lambda: self.now).tick()
        self.c.objs[("jobs", "wow-ephemeral", "eph-aaaaaa-c1")]["spec"]["suspend"] = (
            True
        )
        b = self.dispatcher("two", lambda: self.now + 10)
        calls = []

        def sleep(seconds):
            calls.append(seconds)
            if len(calls) > 2:
                raise KeyboardInterrupt

        b.run(sleep=sleep, standby=True)
        self.assertTrue(self.suspended("aaaaaa-c1"))

    def test_the_lease_is_released_when_the_loop_ends_so_a_successor_need_not_wait(
        self,
    ):
        a = self.dispatcher("one", lambda: self.now)
        self.assertEqual(a.run(once=True, sleep=lambda s: None), 0)
        self.assertEqual(self.c.objs[self.LEASE]["spec"]["holderIdentity"], "")
        b = self.dispatcher("two", lambda: self.now + 1)
        b.tick()  # no LeaseHeld: it is free the moment the first one is gone
        self.assertEqual(self.c.objs[self.LEASE]["spec"]["holderIdentity"], "two")

    def test_release_leaves_a_lease_another_dispatcher_now_holds(self):
        a = self.dispatcher("one", lambda: self.now)
        a.tick()
        self.dispatcher("two", lambda: self.now + 3600).tick()
        a.release()
        self.assertEqual(self.c.objs[self.LEASE]["spec"]["holderIdentity"], "two")

    def test_a_dispatcher_that_never_held_the_lease_releases_nothing(self):
        self.dispatcher("one", lambda: self.now).tick()
        b = self.dispatcher("two", lambda: self.now + 10)
        with self.assertRaises(dispatch.LeaseHeld):
            b.tick()
        b.release()
        self.assertEqual(self.c.objs[self.LEASE]["spec"]["holderIdentity"], "one")

    def test_a_failed_release_is_logged_and_never_raised(self):
        a = self.dispatcher("one", lambda: self.now)
        a.tick()
        self.c.fail["replace"] = 1
        a.release()
        self.assertTrue(any("could not release" in m for m in self.logs))


class QuantityTest(unittest.TestCase):
    def test_quantities(self):
        self.assertEqual(dispatch.quantity("250m"), 0.25)
        self.assertEqual(dispatch.quantity("3584Mi"), 3584 * 1024**2)
        self.assertEqual(dispatch.quantity("2Gi"), 2 * GIB)
        self.assertEqual(dispatch.quantity("768M"), 768 * 10**6)
        self.assertEqual(dispatch.quantity("4"), 4)
        with self.assertRaises(ValueError):
            dispatch.quantity("lots")


class ReviewFixesTest(Base):
    def test_a_result_without_its_verdict_label_is_skipped_not_a_crash(self):
        d = dispatch.Dispatcher(
            self.cfg, self.kube, clock=lambda: self.now, out=self.logs.append
        )
        d.kube = type(
            "K",
            (),
            {
                "list": lambda s, kind, selector=None, namespace=None: [
                    {"metadata": {"name": "eph-result-abc123-c1"}},
                    {
                        "metadata": {
                            "name": "eph-result-abc123-t1",
                            "labels": {"eph/verdict": "PASS"},
                        }
                    },
                ]
            },
        )()
        self.assertEqual(d._verdicts(), {"abc123-t1": "PASS"})

    def test_a_head_that_can_never_fit_does_not_block_an_honest_job(self):
        self.add("badbad-c1", "control", claim="client-data-organic", age=40 * 60)
        self.add("abcabc-c1", "control", age=50)
        self.tick()
        self.assertFalse(self.suspended("abcabc-c1"))
        self.assertTrue(self.suspended("badbad-c1"))

    def test_unreadable_disk_stats_log_the_reason(self):
        self.c.node_stats["node-a"] = {
            "node": {"fs": {"availableBytes": {}, "capacityBytes": 5}}
        }
        self.add("112233-c1", "control")
        self.tick()
        self.assertTrue(
            any("unreadable" in line and "112233" in line for line in self.logs)
        )


class CleanupTest(Base):
    """Withdrawn batches, a queue age limit and orphaned run inputs (#3407)."""

    def test_a_waiting_run_on_a_missing_node_ends_invalid(self):
        del self.c.objs[("nodes", "", "node-a")]
        del self.c.node_stats["node-a"]
        self.add("aaa101-c1", "control")

        self.assertEqual(self.tick(), [])
        self.assertFalse(self.has("jobs", "eph-aaa101-c1"))
        self.assertEqual(self.reasons("aaa101-c1"), ["its node left the cluster"])

    def test_a_waiting_run_on_a_live_node_can_retry_unreadable_disk_stats(self):
        del self.c.node_stats["node-a"]
        self.add("aaa101-c1", "control")

        self.assertEqual(self.tick(), [])
        self.assertTrue(self.suspended("aaa101-c1"))
        self.assertFalse(self.has("configmaps", "eph-result-aaa101-c1"))
        self.free(node_a=0.5)
        self.assertEqual(self.tick(), ["aaa101-c1"])

    def request(self, batch):
        self.c.put("configmaps", "wow-ephemeral", f"eph-withdraw-{batch}", {
            "metadata": {"labels": {"eph/withdraw": batch}}, "data": {"batch": batch}})  # fmt: skip

    def run_cm(self, rid):
        self.c.put("configmaps", "wow-ephemeral", f"eph-run-{rid}", {
            "metadata": {"labels": {"eph/run": rid}}, "data": {}})  # fmt: skip

    def has(self, plural, name):
        return (plural, "wow-ephemeral", name) in self.c.objs

    def reasons(self, rid):
        cm = self.c.objs[("configmaps", "wow-ephemeral", f"eph-result-{rid}")]
        return json.loads(cm["data"]["result.json"])["reasons"]

    def test_a_withdrawn_batch_loses_its_suspended_jobs_with_an_invalid_result_each(
        self,
    ):
        self.add("aaa001-c1", "control")
        self.add("aaa001-c2", "control")
        self.add("bbb002-c1", "control")
        self.request("aaa001")
        self.tick()
        for rid in ("aaa001-c1", "aaa001-c2"):
            self.assertFalse(self.has("jobs", f"eph-{rid}"))
            cm = self.c.objs[("configmaps", "wow-ephemeral", f"eph-result-{rid}")]
            self.assertEqual(cm["metadata"]["labels"]["eph/verdict"], "INVALID")
            self.assertIn("withdrawn", self.reasons(rid)[0])
        self.assertTrue(self.has("jobs", "eph-bbb002-c1"))
        self.assertFalse(self.has("configmaps", "eph-result-bbb002-c1"))
        self.assertFalse(self.has("configmaps", "eph-withdraw-aaa001"))

    def test_a_withdrawal_leaves_a_running_job_of_the_batch_alone(self):
        self.add("aaa003-c1", "control", suspend=False, started=-60)
        self.add("aaa003-c2", "control")
        self.request("aaa003")
        self.tick()
        self.assertTrue(self.has("jobs", "eph-aaa003-c1"))
        self.assertFalse(self.has("jobs", "eph-aaa003-c2"))

    def test_a_withdrawn_job_keeps_its_place_when_the_result_cannot_be_written(self):
        self.add("aaa004-c1", "control")
        self.request("aaa004")
        self.c.fail["eph-result-aaa004-c1"] = 1
        self.tick()
        self.assertTrue(self.has("jobs", "eph-aaa004-c1"))
        self.assertTrue(self.has("configmaps", "eph-withdraw-aaa004"))

    def test_a_request_with_a_malformed_batch_id_removes_nothing(self):
        self.add("aaa005-c1", "control")
        self.request("not-a-batch")
        self.tick()
        self.assertTrue(self.has("jobs", "eph-aaa005-c1"))
        self.assertFalse(self.has("configmaps", "eph-result-aaa005-c1"))

    def test_a_job_older_than_the_queue_limit_is_removed_with_an_invalid_result(self):
        self.cfg.queue_max_age_seconds = 3600
        self.add("aaa006-c1", "control", age=2 * 3600)
        self.add("aaa007-c1", "control", age=600)
        self.c.node_stats.clear()  # nothing may start, so only the age rule acts
        self.tick()
        self.assertFalse(self.has("jobs", "eph-aaa006-c1"))
        self.assertIn("queue_max_age_seconds", self.reasons("aaa006-c1")[0])
        self.assertTrue(self.has("jobs", "eph-aaa007-c1"))
        self.assertFalse(self.has("configmaps", "eph-result-aaa007-c1"))

    def test_the_queue_limit_defaults_to_a_day_and_spares_a_running_job(self):
        self.assertEqual(self.cfg.queue_max_age_seconds, 24 * 3600)
        self.add("aaa008-c1", "control", suspend=False, started=-60, age=3 * 86400)
        self.tick()
        self.assertTrue(self.has("jobs", "eph-aaa008-c1"))

    def test_a_run_configmap_with_no_job_and_a_result_is_deleted(self):
        self.run_cm("aaa009-c1")
        self.result("aaa009-c1", "PASS")
        self.tick()
        self.assertFalse(self.has("configmaps", "eph-run-aaa009-c1"))
        self.assertTrue(self.has("configmaps", "eph-result-aaa009-c1"))

    def test_a_run_configmap_whose_job_exists_or_has_no_result_is_kept(self):
        self.add("aaa010-c1", "control", suspend=False, finished="Complete")
        self.run_cm("aaa010-c1")
        self.result("aaa010-c1", "PASS")
        self.run_cm("aaa011-c1")  # no Job, but no result either
        self.tick()
        self.assertTrue(self.has("configmaps", "eph-run-aaa010-c1"))
        self.assertTrue(self.has("configmaps", "eph-run-aaa011-c1"))

    def test_a_withdrawn_batch_leaves_no_run_configmap_in_one_pass(self):
        self.add("aaa012-c1", "control")
        self.run_cm("aaa012-c1")
        self.request("aaa012")
        self.tick()
        self.assertFalse(self.has("jobs", "eph-aaa012-c1"))
        self.assertFalse(self.has("configmaps", "eph-run-aaa012-c1"))

    def test_every_cluster_call_stays_inside_the_declared_dispatcher_rules(self):
        self.add("aaa013-c1", "control")
        self.add("aaa014-c1", "control", age=3 * 86400)
        self.add("aaa015-c1", "control", suspend=False, started=-60)
        self.run_cm("aaa016-c1")
        self.result("aaa016-c1", "FAIL")
        self.request("aaa013")
        self.tick()
        plural = {
            "Job": "jobs",
            "ConfigMap": "configmaps",
            "Lease": "leases.coordination.k8s.io",
        }
        used = set()
        for argv, text in self.c.calls:
            a = argv[1:]
            while a and a[0] in ("--kubeconfig", "-n"):
                a = a[2:]
            verb, rest = a[0], a[1:]
            if verb in ("create", "replace"):
                used.add(
                    (
                        {"replace": "update"}.get(verb, verb),
                        plural[json.loads(text)["kind"]],
                    )
                )
            elif verb == "get" and rest[0] == "--raw":
                proxied = "/proxy/" in rest[1]
                used.add(("get", "nodes/proxy" if proxied else "nodes"))
            elif verb == "get":
                named = len(rest) > 1 and not rest[1].startswith("-")
                used.add(("get" if named else "list", rest[0]))
            else:
                used.add((verb, rest[0]))
        self.assertLessEqual(used, dispatch.DISPATCHER_RULES)
        self.assertIn(("delete", "configmaps"), used)
        self.assertEqual(
            {r for v, r in dispatch.DISPATCHER_RULES if v == "delete"},
            {"jobs", "configmaps"},
        )


class RelocateTest(Base):
    """A waiting Job its own node refuses moves to a node that admits it."""

    def setUp(self):
        super().setUp()
        self.cfg.relocate_waiting = True

    def claim(self, rid):
        spec = self.c.objs[("jobs", "wow-ephemeral", f"eph-{rid}")]["spec"]
        return dispatch.job_claim({"spec": spec})

    def owned_run_cm(self, rid):
        uid = self.c.objs[("jobs", "wow-ephemeral", f"eph-{rid}")]["metadata"]["uid"]
        self.c.put("configmaps", "wow-ephemeral", f"eph-run-{rid}", {"metadata": {
            "labels": {"eph/run": rid},
            "ownerReferences": [{"kind": "Job", "name": f"eph-{rid}", "uid": uid}],
        }, "data": {"decree.yaml": "id: d"}})  # fmt: skip

    def test_a_job_its_full_node_refuses_moves_to_a_free_node_and_starts(self):
        self.add(
            "bbbbb0-c1", "control", claim="client-data-b", suspend=False, started=-600
        )
        waiting = self.add("bbbbb1-c1", "control", claim="client-data-b", age=60)
        waiting["spec"]["selector"] = {"matchLabels": {"controller-uid": "u1"}}
        waiting["spec"]["template"]["metadata"] = {"labels": {
            "controller-uid": "u1", "job-name": "eph-bbbbb1-c1", "eph/run": "bbbbb1-c1"}}  # fmt: skip
        self.c.put("jobs", "wow-ephemeral", "eph-bbbbb1-c1", waiting)
        self.owned_run_cm("bbbbb1-c1")
        started = self.tick()
        self.assertEqual(started, ["bbbbb1-c1"])
        self.assertFalse(self.suspended("bbbbb1-c1"))
        self.assertEqual(self.claim("bbbbb1-c1"), "client-data-a")
        moved = self.c.objs[("jobs", "wow-ephemeral", "eph-bbbbb1-c1")]
        self.assertNotIn("selector", moved["spec"])
        self.assertEqual(
            moved["spec"]["template"]["metadata"]["labels"], {"eph/run": "bbbbb1-c1"}
        )
        self.assertEqual(moved["metadata"]["labels"]["eph/arm"], "control")
        # The run inputs survive the move: orphaned, not cascaded.
        self.assertIn(("configmaps", "wow-ephemeral", "eph-run-bbbbb1-c1"), self.c.objs)
        cm = self.c.objs[("configmaps", "wow-ephemeral", "eph-run-bbbbb1-c1")]
        self.assertEqual(cm["metadata"]["ownerReferences"], [])
        deletes = [a for a, _ in self.c.calls if "delete" in a and "eph-bbbbb1-c1" in a]
        self.assertTrue(deletes)
        self.assertIn("--cascade=orphan", deletes[0])
        self.assertIn("--wait=true", deletes[0])
        self.assertIn(
            "bbbbb1-c1: moved from node-b to node-a (node is at its cap of 1)",
            self.logs,
        )

    def test_a_drained_node_moves_its_queued_job_to_a_node_that_admits_it(self):
        """max_worlds 0 drains a node: nothing starts there, its queue moves."""
        self.cfg.nodes["node-b"].max_worlds = 0
        self.add("bbbbb2-c1", "control", claim="client-data-b", age=60)
        started = self.tick()
        self.assertEqual(started, ["bbbbb2-c1"])
        self.assertEqual(self.claim("bbbbb2-c1"), "client-data-a")
        self.assertIn(
            "bbbbb2-c1: moved from node-b to node-a (node is at its cap of 0)",
            self.logs,
        )

    def test_a_job_whose_claim_no_node_names_moves_to_a_node_that_admits_it(self):
        """A node's claim changed (a rename): its queued Jobs still name the old
        claim, which no configured node names any more. They move, not strand."""
        self.add("bbbbb3-c1", "control", claim="client-data-gone", age=60)
        started = self.tick()
        self.assertEqual(started, ["bbbbb3-c1"])
        self.assertEqual(self.claim("bbbbb3-c1"), "client-data-a")
        self.assertIn(
            "bbbbb3-c1: moved from ? to node-a (its node is not one the config allows)",
            self.logs,
        )

    def test_a_job_on_a_never_node_is_still_not_moved(self):
        self.cfg.never_nodes = ("node-b",)
        self.add("bbbbb4-c1", "control", claim="client-data-b", age=60)
        self.tick()
        self.assertTrue(self.suspended("bbbbb4-c1"))
        self.assertEqual(self.claim("bbbbb4-c1"), "client-data-b")

    def test_the_running_world_is_never_moved(self):
        self.add(
            "bbbbb0-c1", "control", claim="client-data-b", suspend=False, started=-600
        )
        self.tick()
        self.assertEqual(self.claim("bbbbb0-c1"), "client-data-b")
        self.assertFalse(any("delete" in a for a, _ in self.c.calls))

    def test_a_full_world_never_moves_to_a_lean_only_node(self):
        for i in range(5):
            self.add(f"aaaa0{i}-c1", "control", suspend=False, started=-600)
        self.add("aaaa10-c1", "control", klass="full", age=60)
        self.tick()
        self.assertTrue(self.suspended("aaaa10-c1"))
        self.assertEqual(self.claim("aaaa10-c1"), "client-data-a")

    def test_nothing_moves_when_no_other_node_admits_it(self):
        self.add(
            "bbbbb0-c1", "control", claim="client-data-b", suspend=False, started=-600
        )
        self.add("bbbbb1-c1", "control", claim="client-data-b", age=60)
        self.free(node_a=0.1)  # node-a would drop under 20 percent free disk
        # A refused destination must be skipped even if the verdict is truthy.
        with patch.object(
            dispatch.batchstore.FitVerdict, "__bool__", return_value=True
        ):
            self.tick()
        self.assertTrue(self.suspended("bbbbb1-c1"))
        self.assertEqual(self.claim("bbbbb1-c1"), "client-data-b")

    def test_a_quota_refusal_is_not_the_nodes_and_moves_nothing(self):
        self.c.objs[("resourcequotas", "wow-ephemeral", "wow-ephemeral")]["status"][
            "hard"
        ]["requests.cpu"] = "100m"
        self.add("bbbbb1-c1", "control", claim="client-data-b", age=60)
        self.tick()
        self.assertEqual(self.claim("bbbbb1-c1"), "client-data-b")
        self.assertFalse(any("delete" in a for a, _ in self.c.calls))

    def test_off_when_the_config_says_so(self):
        self.cfg.relocate_waiting = False
        self.add(
            "bbbbb0-c1", "control", claim="client-data-b", suspend=False, started=-600
        )
        self.add("bbbbb1-c1", "control", claim="client-data-b", age=60)
        self.tick()
        self.assertTrue(self.suspended("bbbbb1-c1"))
        self.assertEqual(self.claim("bbbbb1-c1"), "client-data-b")

    def test_a_failed_create_puts_the_job_back_on_its_node(self):
        self.add(
            "bbbbb0-c1", "control", claim="client-data-b", suspend=False, started=-600
        )
        self.add("bbbbb1-c1", "control", claim="client-data-b", age=60)
        self.c.fail["client-data-a"] = 1
        self.tick()
        self.assertTrue(self.suspended("bbbbb1-c1"))
        self.assertEqual(self.claim("bbbbb1-c1"), "client-data-b")
        self.assertTrue(any("moving to node-a failed" in m for m in self.logs))
        self.assertIn("bbbbb1-c1: put back on node-b", self.logs)

    def test_the_config_switch_must_be_a_boolean(self):
        from ephemeral import runcfg

        raw = {
            "results_dir": "/r", "source_namespace": "s",
            "tools_image": "t@sha256:" + "a" * 64,
            "template_images": {"lean": "x", "full": "y"},
            "nodes": {"n": {"claim": "c", "max_worlds": 1}},
        }  # fmt: skip
        self.assertTrue(runcfg.from_dict(raw).relocate_waiting)
        self.assertFalse(
            runcfg.from_dict({**raw, "relocate_waiting": False}).relocate_waiting
        )
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**raw, "relocate_waiting": "yes"})

    def test_max_worlds_zero_drains_and_a_negative_cap_is_refused(self):
        from ephemeral import runcfg

        raw = {
            "results_dir": "/r", "source_namespace": "s",
            "tools_image": "t@sha256:" + "a" * 64,
            "template_images": {"lean": "x", "full": "y"},
            "nodes": {"n": {"claim": "c", "max_worlds": 0}},
        }  # fmt: skip
        self.assertEqual(runcfg.from_dict(raw).nodes["n"].max_worlds, 0)
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**raw, "nodes": {"n": {"claim": "c", "max_worlds": -1}}})

    def test_a_move_stays_inside_the_declared_dispatcher_rules(self):
        self.add(
            "bbbbb0-c1", "control", claim="client-data-b", suspend=False, started=-600
        )
        self.add("bbbbb1-c1", "control", claim="client-data-b", age=60)
        self.tick()
        verbs = set()
        for argv, text in self.c.calls:
            a = argv[1:]
            while a and a[0] in ("--kubeconfig", "-n"):
                a = a[2:]
            if a[0] == "create" and '"kind": "Job"' in (text or ""):
                verbs.add(("create", "jobs"))
            if a[0] == "delete" and a[1] == "jobs":
                verbs.add(("delete", "jobs"))
                # kubectl delete --wait polls the Job by name until it is gone.
                verbs.add(("get", "jobs"))
        self.assertEqual(
            verbs, {("create", "jobs"), ("delete", "jobs"), ("get", "jobs")}
        )
        self.assertLessEqual(verbs, dispatch.DISPATCHER_RULES)

    def test_rolling_reserved_deployment_refuses_node_and_relocates(self):
        self.cfg.nodes["node-a"].reserved_deployments = ("loom/loom-station",)
        self.c.put(
            "deployments",
            "loom",
            "loom-station",
            {
                "metadata": {"generation": 2},
                "spec": {"replicas": 1},
                "status": {
                    "observedGeneration": 2,
                    "readyReplicas": 0,
                    "availableReplicas": 0,
                },
            },
        )
        self.add("ddddd0-c1", "control", claim="client-data-a", age=60)
        self.tick()
        self.assertFalse(self.suspended("ddddd0-c1"))
        self.assertEqual(self.claim("ddddd0-c1"), "client-data-b")
        self.assertTrue(
            any(
                "deployment loom/loom-station is rolling on node-a" in m
                for m in self.logs
            )
        )

    def test_rolling_reserved_deployment_holds_when_no_other_node_fits(self):
        self.cfg.nodes["node-a"].max_worlds = 1
        self.cfg.nodes["node-b"].reserved_deployments = ("loom/loom-station",)
        self.add(
            "ddddd1-c1", "control", claim="client-data-a", suspend=False, started=-600
        )
        self.c.put(
            "deployments",
            "loom",
            "loom-station",
            {
                "metadata": {"generation": 3},
                "spec": {"replicas": 1},
                "status": {
                    "observedGeneration": 2,
                    "readyReplicas": 1,
                    "availableReplicas": 1,
                },
            },
        )
        self.add("ddddd2-c1", "control", claim="client-data-b", age=60)
        self.tick()
        self.assertTrue(self.suspended("ddddd2-c1"))
        self.assertTrue(
            any(
                "deployment loom/loom-station is rolling on node-b" in m
                for m in self.logs
            )
        )
        # Once the rollout settles, the world starts on node-b.
        self.c.put(
            "deployments",
            "loom",
            "loom-station",
            {
                "metadata": {"generation": 3},
                "spec": {"replicas": 1},
                "status": {
                    "observedGeneration": 3,
                    "readyReplicas": 1,
                    "availableReplicas": 1,
                },
            },
        )
        self.tick()
        self.assertFalse(self.suspended("ddddd2-c1"))
        self.assertEqual(self.claim("ddddd2-c1"), "client-data-b")

    def test_reserved_deployments_config_validation(self):
        from ephemeral import runcfg

        raw = {
            "results_dir": "/r", "source_namespace": "s",
            "tools_image": "t@sha256:" + "a" * 64,
            "template_images": {"lean": "x", "full": "y"},
            "nodes": {
                "n": {
                    "claim": "c",
                    "max_worlds": 1,
                    "reserved_deployments": ["loom/loom-station"],
                }
            },
        }  # fmt: skip
        self.assertEqual(
            runcfg.from_dict(raw).nodes["n"].reserved_deployments,
            ("loom/loom-station",),
        )
        for bad in (["no-slash"], ["/name"], ["ns/"], "loom/loom-station", [123]):
            with self.assertRaises(runcfg.ConfigError):
                runcfg.from_dict(
                    {
                        **raw,
                        "nodes": {
                            "n": {
                                "claim": "c",
                                "max_worlds": 1,
                                "reserved_deployments": bad,
                            }
                        },
                    }
                )


class LockedNodeTest(Base):
    """A node locked for new work (spec.unschedulable) is left out."""

    def test_locked_machine_is_left_out(self):
        self.c.objs[("nodes", "", "node-b")]["spec"] = {"unschedulable": True}
        self.add("b10001-c1", "control", claim="client-data-b")
        self.tick()
        self.assertTrue(self.suspended("b10001-c1"))
        self.assertTrue(
            any("locked" in line or "unschedulable" in line for line in self.logs)
        )

    def test_unlocked_machine_is_taken(self):
        self.c.objs[("nodes", "", "node-b")]["spec"] = {"unschedulable": False}
        self.add("b10002-c1", "control", claim="client-data-b")
        self.assertEqual(self.tick(), ["b10002-c1"])

    def test_no_answer_about_the_machine_means_as_today(self):
        # The node object cannot be read (missing_ok -> None); the disk stats
        # still stand, so it is not treated as gone and the job starts as before.
        del self.c.objs[("nodes", "", "node-b")]
        self.add("b10003-c1", "control", claim="client-data-b")
        self.assertEqual(self.tick(), ["b10003-c1"])


if __name__ == "__main__":
    unittest.main()
