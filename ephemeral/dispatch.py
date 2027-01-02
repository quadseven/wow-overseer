"""`eph dispatch`: the only thing that starts worlds.

The queue is the set of suspended Jobs in the ephemeral namespace, oldest
first. A tick unsuspends a Job only when ALL of these hold:

- this process holds the `eph-dispatcher` Lease (one dispatcher, enforced by
  the cluster, not by good manners);
- the Job's node is one the config lists, never one it names as off limits, and
  takes the Job's class;
- the node's world count is under its cap;
- the namespace quota has room for the Job's pod count and resources, counting
  worlds this tick already started and worlds started before a pod exists;
- the node would still have its free-disk floor after the Job's disk
  (`disk_floor`: `min_free_percent` of capacity, or with `min_free_gib` the
  smaller of that and the fixed size, never under `min_free_hard_percent`)
  after the Job's disk and every recently started world's disk are counted. If the node's
  stats cannot be read, the answer is no.

Smaller Jobs may skip a head that does not fit (backfill), but once the head
has waited `head_wait_seconds` nothing may skip it. Runs after the first pair of
a batch start only when the first pair came out control FAIL, treatment PASS;
any other first pair stops the batch and its waiting Jobs are removed. So is a
waiting run whose batch lost a first run, with neither a Job nor a result left
for it: nothing could ever release it.

A batch withdrawn with `eph withdraw` (a request ConfigMap this dispatcher reads)
loses its suspended Jobs, each with an INVALID result naming the withdrawal. A
suspended Job that has waited longer than `queue_max_age_seconds` is removed the
same way, so an abandoned batch cannot hold the queue head. A run ConfigMap whose
Job is gone and whose result exists is deleted.

A started world whose pod has waited on an image pull failure for longer than
`image_pull_grace_seconds` gets an INVALID result naming the image and is
deleted, so one bad image cannot hold a node slot and the queue head until the
Job's deadline. A pod list that cannot be read skips only this check.

A waiting Job is bound to a node by its client-data claim, fixed at submit time,
and a suspended Job's volumes cannot change. When its own node refuses it for a
node reason (the node is at its cap, or lacks the disk or memory) and another
configured node that takes its class would admit it this tick, the Job is moved:
deleted with its dependents orphaned (the run ConfigMap survives), created again
under the same name with the other node's claim, still suspended, then started.
`relocate_waiting: false` in the runner config turns this off.
A started world whose pod the scheduler keeps refusing for memory past
`unschedulable_grace_seconds` is suspended again, freeing its slot and quota,
with the reason on the Job; it is admitted again only where it fits.
"""

import copy
import json
import os
import re
import socket
import time
from datetime import datetime, timezone

from . import batchstore
from .kube import KubeError

_Q = re.compile(r"^(\d+(?:\.\d+)?)(m|Ki|Mi|Gi|Ti|k|M|G|T)?$")
_MUL = {
    None: 1, "m": 0.001, "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
    "k": 10**3, "M": 10**6, "G": 10**9, "T": 10**12,
}  # fmt: skip
_REQUIRED_QUOTA = ("requests.cpu", "requests.memory")
# A world that wrote no result: the log lines kept per container, and the seed
# steps whose tails are always kept (see Dispatcher._failure_logs).
FAILURE_LOG_LINES = 40
LOG_LINE_CHARS = 300
DIAGNOSTIC_CONTAINERS = ("seed", "seed-conf")


def _failed_container(pod):
    """{name, state} of the first container that exited non-zero or never finished."""
    status = pod.get("status") or {}
    unfinished = None
    for key in ("initContainerStatuses", "containerStatuses"):
        for c in status.get(key) or []:
            state = c.get("state") or {}
            done = state.get("terminated") or (c.get("lastState") or {}).get(
                "terminated"
            )
            if done and done.get("exitCode", 0) != 0:
                return {
                    "name": c.get("name", ""),
                    "state": f"exited {done.get('exitCode')} ({done.get('reason', '')})",
                }
            if not state.get("terminated") and unfinished is None:
                kind = next(iter(state), "unknown")
                unfinished = {"name": c.get("name", ""), "state": f"was {kind}"}
    return unfinished


_OPTIONAL_QUOTA = (
    "requests.ephemeral-storage",
    "limits.memory",
    "limits.ephemeral-storage",
    "pods",
)
RESULT_PREFIX = batchstore.RESULT_PREFIX
# The lease holder publishes each node's free memory here each tick (see
# node_free_memory); the picker in submit reads it and ignores a stale map.
NODE_MEMORY_MAP = "eph-node-memory"
NODE_MEMORY_MAX_AGE_SECONDS = 15 * 60
# Kubelet waiting reasons that mean a container's image will not arrive by
# itself. A slow pull reads ContainerCreating or PodInitializing instead.
PULL_FAILURES = frozenset(
    {"ErrImagePull", "ImagePullBackOff", "InvalidImageName", "ErrImageNeverPull"}
)


# What the dispatcher asks of the cluster API, as (verb, resource). The Role that
# grants the dispatcher's ServiceAccount access lives with the cluster manifests,
# outside this repository; a test holds every call the code makes inside this set.
DISPATCHER_RULES = frozenset(
    {
        ("get", "leases.coordination.k8s.io"),
        ("create", "leases.coordination.k8s.io"),
        ("update", "leases.coordination.k8s.io"),
        ("get", "nodes"),
        ("get", "nodes/proxy"),
        ("get", "nodes/stats"),
        ("list", "resourcequotas"),
        ("list", "jobs"),
        ("get", "jobs"),
        ("create", "jobs"),
        ("patch", "jobs"),
        ("delete", "jobs"),
        ("list", "pods"),
        ("list", "configmaps"),
        ("get", "configmaps"),
        ("create", "configmaps"),
        ("patch", "configmaps"),
        ("delete", "configmaps"),
    }
)  # fmt: skip


# A batch's Jobs are created one after another, so a first run can be missing
# for a moment. After this long a missing one is not coming.
LOST_FIRST_RUN_GRACE_SECONDS = 15 * 60


class DispatchError(Exception):
    """The dispatcher cannot run (bad config or cluster answer)."""


class LeaseHeld(DispatchError):
    """Another dispatcher holds the lease, or this one lost a race for it."""


def quantity(text):
    m = _Q.match(str(text).strip())
    if not m:
        raise ValueError(f"not a quantity: {text!r}")
    v = float(m[1]) * _MUL[m[2]]
    return int(v) if v == int(v) and m[2] != "m" else v


def _quota_quantity(field, text):
    parsed = quantity(text)
    # CPU is measured in millicores at admission. Use integers so an exact
    # fit such as 100m + 200m = 300m stays an exact fit.
    return round(parsed * 1000) if field == "requests.cpu" else parsed


def _ts(text):
    return (
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


def _micro(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_micro(text):
    return (
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


# -- reading a Job ---------------------------------------------------------------


def finished(job):
    for c in (job.get("status") or {}).get("conditions", []):
        if c.get("type") in ("Complete", "Failed") and c.get("status") == "True":
            return c
    return None


def is_running(job):
    return job["spec"].get("suspend") is False and not finished(job)


def job_class(job):
    return job["metadata"].get("labels", {}).get(batchstore.JOB_LABEL_CLASS, "")


def job_claim(job):
    for v in job["spec"]["template"]["spec"].get("volumes", []):
        if "persistentVolumeClaim" in v:
            return v["persistentVolumeClaim"].get("claimName")
    return None


# Labels and fields the API server adds to a Job it created. A Job sent back
# with them is refused (the selector names the old uid), so a move drops them.
_JOB_SERVER_LABELS = (
    "controller-uid",
    "batch.kubernetes.io/controller-uid",
    "job-name",
    "batch.kubernetes.io/job-name",
)


def moved_job(job, claim):
    """A create-ready copy of a waiting Job whose client-data claim is `claim`."""
    old = job_claim(job)
    meta = job.get("metadata") or {}
    out = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            k: copy.deepcopy(meta[k])
            for k in ("name", "namespace", "labels", "annotations")
            if k in meta
        },
        "spec": copy.deepcopy(job["spec"]),
    }
    spec = out["spec"]
    spec.pop("selector", None)
    spec.pop("manualSelector", None)
    spec["suspend"] = True
    labels = (spec.get("template", {}).get("metadata") or {}).get("labels") or {}
    for key in _JOB_SERVER_LABELS:
        labels.pop(key, None)
    for v in spec["template"]["spec"].get("volumes", []):
        pvc = v.get("persistentVolumeClaim")
        if pvc is not None and pvc.get("claimName") == old:
            pvc["claimName"] = claim
    return out


def _job_quota_usage(job, field):
    """Effective consumption of one pod in a namespace quota dimension."""
    if field == "pods":
        return 1
    kind, resource = field.split(".", 1)
    spec = job["spec"]["template"]["spec"]

    def amount(container):
        resources = (container.get("resources") or {}).get(kind) or {}
        return _quota_quantity(field, resources.get(resource, 0))

    sidecars = init_peak = 0
    for container in spec.get("initContainers", []):
        allocated = amount(container)
        if container.get("restartPolicy") == "Always":
            sidecars += allocated
        else:
            # A regular init overlaps only the sidecars that started before it.
            init_peak = max(init_peak, sidecars + allocated)
    steady = sidecars + sum(amount(c) for c in spec.get("containers", []))
    total = max(steady, init_peak)
    # Kubernetes PodRequests always adds overhead. PodLimits only adds it
    # to an existing nonzero limit, so overhead cannot create a limit.
    if kind == "limits" and total == 0:
        return 0
    return total + _quota_quantity(field, (spec.get("overhead") or {}).get(resource, 0))


def _reserve_quota(used_extra, job):
    for field in used_extra:
        used_extra[field] += _job_quota_usage(job, field)


def disk_floor(cfg, cap):
    """The free bytes a node must keep after a world starts."""
    floor = cfg.min_free_percent * cap / 100
    if cfg.min_free_gib:
        floor = min(floor, cfg.min_free_gib * 1024**3)
        floor = max(floor, cfg.min_free_hard_percent * cap / 100)
    return floor


def job_disk(job):
    return sum(
        quantity(v["emptyDir"]["sizeLimit"])
        for v in job["spec"]["template"]["spec"].get("volumes", [])
        if "emptyDir" in v and v["emptyDir"].get("sizeLimit")
    )


def _spec_memory(spec):
    """Memory the scheduler counts for a pod spec: the containers plus the
    sidecar init containers (`restartPolicy: Always`), which keep running and
    so keep their request. A world's biggest request (the worldserver) is a
    sidecar, so counting only `containers` would miss it."""
    want = [c for c in spec.get("containers", [])]
    want += [
        c for c in spec.get("initContainers", []) if c.get("restartPolicy") == "Always"
    ]
    return sum(
        quantity(c["resources"]["requests"]["memory"])
        for c in want
        if (c.get("resources") or {}).get("requests", {}).get("memory")
    )


def job_memory(job):
    """Memory the scheduler must find for this Job's pod."""
    return _spec_memory(job["spec"]["template"]["spec"])


def _pod_memory(pod):
    return _spec_memory(pod.get("spec") or {})


def node_summary(kube, node):
    """The kubelet's stats summary for a node, read through the node proxy."""
    return kube.raw(f"/api/v1/nodes/{node}/proxy/stats/summary")


def node_address(kube, node):
    """The node's own address in the cluster, where its kubelet answers."""
    for a in kube.raw(f"/api/v1/nodes/{node}")["status"].get("addresses") or []:
        if a["type"] == "InternalIP":
            return a["address"]
    raise KubeError(f"node {node} names no InternalIP")


def node_free_memory(kube, node, summary=None, pods=None):
    """Free memory by the scheduler's count: allocatable memory on the node, less
    the requests of this namespace's unfinished pods bound to it, less the working
    set the kubelet summary reports for every other namespace's pods on it. No
    pod list leaves this namespace. `summary` and `pods` may be passed in when the
    caller already holds them. Raises KubeError, KeyError, TypeError, ValueError
    or AttributeError when the cluster cannot say."""
    alloc = quantity(
        kube.raw(f"/api/v1/nodes/{node}")["status"]["allocatable"]["memory"]
    )
    if pods is None:
        pods = kube.list("pods")
    if summary is None:
        summary = node_summary(kube, node)
    used = 0
    for p in pods:
        if (p.get("spec") or {}).get("nodeName") != node:
            continue
        if (p.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        used += _pod_memory(p)
    for p in summary.get("pods") or []:
        if (p.get("podRef") or {}).get("namespace") == kube.namespace:
            continue  # counted by request above
        for c in p.get("containers") or []:
            used += int((c.get("memory") or {}).get("workingSetBytes") or 0)
    return alloc - used


def read_node_memory(kube, now, max_age=NODE_MEMORY_MAX_AGE_SECONDS):
    """The free memory the lease holder last published, {node: bytes or None},
    or None when the map is missing, unreadable or older than `max_age` seconds."""
    try:
        cm = kube.get("configmaps", NODE_MEMORY_MAP, missing_ok=True)
        if cm is None:
            return None
        doc = json.loads(cm["data"]["free.json"])
        if now - _parse_micro(doc["at"]) > max_age:
            return None
        free = doc["free"]
        return free if isinstance(free, dict) else None
    except (KubeError, KeyError, TypeError, ValueError, AttributeError):
        return None


class Dispatcher:
    def __init__(
        self,
        cfg,
        kube,
        clock=time.time,
        out=print,
        owner=None,
        on_tick=None,
        kubelet=None,
    ):
        self.cfg, self.kube, self.clock, self.out = cfg, kube, clock, out
        self.kubelet = kubelet
        self._read_by = {}
        self.on_tick = on_tick
        who = f"{socket.gethostname()}-{os.getpid()}"
        self.holder = f"{owner}@{who}" if owner else who
        self.claim_node = {n.claim: n for n in cfg.nodes.values()}
        self._stats = {}
        self._free_mem = {}
        self._holding = False
        self._held, self._requeued = set(), set()

    def log(self, msg):
        self.out(msg)

    # -- the lease --
    def _lease(self):
        now = self.clock()
        spec = {
            "holderIdentity": self.holder,
            "leaseDurationSeconds": int(self.cfg.lease_seconds),
            "renewTime": _micro(now),
        }
        cur = self.kube.get(
            "leases.coordination.k8s.io", batchstore.LEASE_NAME, missing_ok=True
        )
        meta = {"name": batchstore.LEASE_NAME, "namespace": self.cfg.namespace}
        body = {
            "apiVersion": "coordination.k8s.io/v1",
            "kind": "Lease",
            "metadata": meta,
            "spec": spec,
        }
        try:
            if cur is None:
                spec["acquireTime"] = _micro(now)
                self.kube.create(body)
                self._holding = True
                return
            old = cur.get("spec", {})
            alive = (
                old.get("holderIdentity") not in (None, "", self.holder)
                and _parse_micro(old["renewTime"])
                + int(old.get("leaseDurationSeconds", 0))
                > now
            )
            if alive:
                raise LeaseHeld(
                    f"the dispatcher lease is held by {old.get('holderIdentity')}"
                )
            meta["resourceVersion"] = cur["metadata"]["resourceVersion"]
            spec["acquireTime"] = (
                old.get("acquireTime")
                if old.get("holderIdentity") == self.holder
                else _micro(now)
            )
            self.kube.replace(body)
            self._holding = True
        except KubeError as exc:
            raise LeaseHeld(f"could not take the dispatcher lease: {exc}") from exc

    def release(self):
        """Hand the lease back so the next dispatcher need not wait out its duration.

        Only a lease this process took is touched, and only while it still names
        this holder. A failure is logged, never raised: the lease then simply
        expires after `lease_seconds`, as it always did."""
        if not self._holding:
            return
        self._holding = False
        self._held, self._requeued = set(), set()
        try:
            cur = self.kube.get(
                "leases.coordination.k8s.io", batchstore.LEASE_NAME, missing_ok=True
            )
            if cur is None or cur.get("spec", {}).get("holderIdentity") != self.holder:
                return
            cur["spec"]["holderIdentity"] = ""
            cur["spec"]["renewTime"] = _micro(self.clock())
            self.kube.replace(cur)
            self.log(f"released the dispatcher lease held as {self.holder}")
        except KubeError as exc:
            self.log(f"could not release the dispatcher lease: {exc}")

    # -- cluster reads --
    def _read_summary(self, node):
        """The summary from the kubelet, or through the node proxy when that fails.

        One log line when a node's way changes, not one a tick, also when the
        kubelet's error reads differently each time."""
        way, why, summary = "the node proxy", "", None
        if self.kubelet is not None:
            try:
                summary = self.kubelet.summary(node_address(self.kube, node))
                way = "the kubelet"
            except (KubeError, KeyError, TypeError, AttributeError) as exc:
                why = f", not the kubelet ({type(exc).__name__}: {exc})"
        if summary is None:
            summary = node_summary(self.kube, node)
        if self._read_by.get(node) != way:
            self._read_by[node] = way
            self.log(f"node stats of {node} read through {way}{why}")
        return summary

    def _node_summary(self, node):
        """The node's kubelet summary, read once per tick; None when unreadable."""
        key = ("summary", node)
        if key not in self._stats:
            try:
                self._stats[key] = self._read_summary(node)
            except (KubeError, KeyError, TypeError, ValueError) as exc:
                self.log(f"node stats unreadable ({type(exc).__name__}): {exc}")
                self._stats[key] = None
        return self._stats[key]

    def _node_unschedulable(self, node):
        """Whether the cluster has locked the node for new work (spec.unschedulable).

        Read once per tick. A node the cluster cannot describe (Forbidden, a
        missing object, a read error) answers False: no answer is as today.
        """
        key = ("unschedulable", node)
        if key not in self._stats:
            try:
                doc = self.kube.get("nodes", node, namespace="", missing_ok=True)
            except KubeError as exc:
                self.log(f"node lock unreadable ({type(exc).__name__}): {exc}")
                self._stats[key] = False
            else:
                self._stats[key] = bool(
                    ((doc or {}).get("spec") or {}).get("unschedulable")
                )
        return self._stats[key]

    def _node_disk(self, node):
        if node not in self._stats:
            self._stats[node] = None
            summary = self._node_summary(node)
            if summary is not None:
                try:
                    fs = summary["node"]["fs"]
                    avail, cap = int(fs["availableBytes"]), int(fs["capacityBytes"])
                    self._stats[node] = (avail, cap) if cap > 0 and avail >= 0 else None
                except (KeyError, TypeError, ValueError) as exc:
                    self.log(f"node stats unreadable ({type(exc).__name__}): {exc}")
        return self._stats[node]

    def _node_free_memory(self, node):
        """Free memory this tick's publish computed, or None when unreadable."""
        return self._free_mem.get(node)

    def _publish_free_memory(self):
        """Read every configured node's free memory, publish the map, and return it.

        Runs once per tick under the lease. A node the cluster cannot describe is
        published as null, so the picker leaves it out. Never-nodes are not
        published."""
        free = {}
        try:
            pods = self.kube.list("pods")
        except KubeError as exc:
            self.log(f"pods unreadable ({type(exc).__name__}): {exc}")
            pods = None
        for name in self.cfg.nodes:
            if name in self.cfg.never_nodes or self.cfg.nodes[name].max_worlds <= 0:
                continue
            free[name] = None
            summary = self._node_summary(name)
            if summary is None or pods is None:
                continue
            try:
                free[name] = node_free_memory(self.kube, name, summary, pods)
            except (KubeError, KeyError, TypeError, ValueError, AttributeError) as exc:
                self.log(f"node memory unreadable ({type(exc).__name__}): {exc}")
        self._publish_node_memory(free)
        return free

    def _publish_node_memory(self, free):
        """Write the free-memory map to ConfigMap eph-node-memory. A failed write is
        logged and the tick goes on."""
        data = {"free.json": json.dumps({"at": _micro(self.clock()), "free": free})}
        try:
            if self.kube.get("configmaps", NODE_MEMORY_MAP, missing_ok=True) is None:
                self.kube.create(
                    {
                        "apiVersion": "v1",
                        "kind": "ConfigMap",
                        "metadata": {
                            "name": NODE_MEMORY_MAP,
                            "namespace": self.cfg.namespace,
                        },
                        "data": data,
                    }
                )
            else:
                self.kube.patch_merge("configmaps", NODE_MEMORY_MAP, {"data": data})
        except KubeError as exc:
            self.log(f"could not publish node memory: {exc}")

    def _deployment_ready(self, ref):
        """True when a guarded Deployment has all desired replicas ready."""
        key = ("deploy", ref)
        if key not in self._stats:
            ns, name = ref.split("/", 1)
            try:
                dep = self.kube.get("deployments", name, namespace=ns, missing_ok=True)
            except KubeError as exc:
                self.log(f"deployment {ref} unreadable ({type(exc).__name__}): {exc}")
                self._stats[key] = False
                return False
            if dep is None:
                self._stats[key] = True
                return True
            desired = (dep.get("spec") or {}).get("replicas")
            if desired is None:
                desired = 1
            meta = dep.get("metadata") or {}
            status = dep.get("status") or {}
            ready = status.get("readyReplicas") or 0
            available = status.get("availableReplicas") or 0
            obs_gen = status.get("observedGeneration")
            gen = meta.get("generation")
            stale = gen is not None and obs_gen is not None and obs_gen < gen
            self._stats[key] = (not stale) and ready >= desired and available >= desired
        return self._stats[key]

    def _rolling_reserved_deployment(self, node):
        """Return the first guarded deployment currently rolling on `node`, or None."""
        for ref in getattr(node, "reserved_deployments", ()):
            if not self._deployment_ready(ref):
                return ref
        return None

    def _quota(self):
        items = self.kube.list("resourcequotas")
        q = next(
            (i for i in items if i["metadata"]["name"] == self.cfg.namespace), None
        ) or (items[0] if items else None)
        if q is None:
            return None
        status = q.get("status") or {}
        hard, used = status.get("hard") or {}, status.get("used") or {}
        configured = (q.get("spec") or {}).get("hard") or {}
        dimensions = _REQUIRED_QUOTA + tuple(
            field for field in _OPTIONAL_QUOTA if field in hard or field in configured
        )
        try:
            return {
                field: (
                    _quota_quantity(field, hard[field]),
                    _quota_quantity(field, used[field]),
                )
                for field in dimensions
            }
        except (KeyError, ValueError):
            return None

    # -- one pass --
    def tick(self):
        self._lease()
        self._stats = {}
        self._requeued = set()
        self._free_mem = self._publish_free_memory()
        jobs = sorted(
            self.kube.list("jobs", selector=batchstore.JOB_LABEL_ARM),
            key=lambda j: (
                batchstore.JOB_LABEL_FIRST not in (j["metadata"].get("labels") or {}),
                j["metadata"]["creationTimestamp"],
                j["metadata"]["name"],
            ),
        )
        verdicts = self._verdicts()
        self._synthesize(jobs, verdicts)
        jobs = self._withdraw(jobs, verdicts)
        jobs = self._age_out(jobs, verdicts)
        jobs = self._drop_missing_nodes(jobs, verdicts)
        jobs = self._clear_stuck_pulls(jobs, verdicts)
        jobs = self._requeue_unschedulable(jobs)
        jobs = self._early_stop(jobs, verdicts)
        started = self._admit(jobs)
        self._sweep_run_configmaps(jobs, verdicts)
        return started

    @staticmethod
    def _waiting(job):
        return job["spec"].get("suspend") is True and not finished(job)

    def _drop_waiting(self, j, rid, why, verdicts):
        """INVALID result first, then delete the Job; True once the Job is gone."""
        if rid not in verdicts and not self._record_invalid(j, rid, why, verdicts):
            return False
        self.kube.delete("jobs", j["metadata"]["name"])
        return True

    def _drop_missing_nodes(self, jobs, verdicts):
        """Finish queued runs whose assigned Node is confirmed absent."""
        missing, gone = {}, set()
        for j in jobs:
            rid = batchstore.run_of_job(j)
            if not rid or not self._waiting(j):
                continue
            node = self.claim_node.get(job_claim(j))
            if (
                node is None
                or node.name in self.cfg.never_nodes
                or node.max_worlds <= 0
            ):
                continue
            name = node.name
            if name not in missing:
                missing[name] = False
                if self._node_disk(name) is None:
                    try:
                        missing[name] = (
                            self.kube.get("nodes", name, namespace="", missing_ok=True)
                            is None
                        )
                    except KubeError as exc:
                        self.log(f"could not confirm whether node {name} exists: {exc}")
            if missing[name] and self._drop_waiting(
                j, rid, "its node left the cluster", verdicts
            ):
                gone.add(j["metadata"]["name"])
        return [j for j in jobs if j["metadata"]["name"] not in gone]

    def _withdraw(self, jobs, verdicts):
        """Remove the suspended Jobs of every batch a withdraw request names."""
        gone = set()
        for req in self.kube.list("configmaps", selector=batchstore.LABEL_WITHDRAW):
            meta = req["metadata"]
            batch = (meta.get("labels") or {}).get(batchstore.LABEL_WITHDRAW, "")
            if not batchstore.BATCH_RE.match(batch):
                self.log(f"{meta['name']}: ignored, not a batch id")
                continue
            why = f"withdrawn: batch {batch} was withdrawn before this run started"
            clean = True
            for j in jobs:
                rid = batchstore.run_of_job(j)
                parsed = batchstore.parse_run(rid) if rid else None
                if not parsed or parsed[0] != batch or not self._waiting(j):
                    continue
                if self._drop_waiting(j, rid, why, verdicts):
                    gone.add(j["metadata"]["name"])
                    self.log(f"{rid}: removed, its batch was withdrawn")
                else:
                    clean = False
            if clean:
                self.kube.delete("configmaps", meta["name"])
        return [j for j in jobs if j["metadata"]["name"] not in gone]

    def _age_out(self, jobs, verdicts):
        """Remove suspended Jobs that have waited past `queue_max_age_seconds`."""
        limit, now, gone = self.cfg.queue_max_age_seconds, self.clock(), set()
        for j in jobs:
            rid = batchstore.run_of_job(j)
            if not rid or not self._waiting(j):
                continue
            try:
                waited = now - _ts(j["metadata"]["creationTimestamp"])
            except (KeyError, ValueError):
                continue
            if waited <= limit:
                continue
            why = (
                f"queue wait: waited {int(waited)}s without starting, "
                f"over queue_max_age_seconds ({int(limit)}s)"
            )
            if self._drop_waiting(j, rid, why, verdicts):
                gone.add(j["metadata"]["name"])
                self.log(f"{rid}: removed, it waited too long in the queue")
        return [j for j in jobs if j["metadata"]["name"] not in gone]

    def _sweep_run_configmaps(self, jobs, verdicts):
        """Delete run-input ConfigMaps whose Job is gone and whose result exists."""
        live = {batchstore.run_of_job(j) for j in jobs}
        for cm in self.kube.list("configmaps", selector=batchstore.JOB_LABEL_RUN):
            name = cm["metadata"]["name"]
            rid = (cm["metadata"].get("labels") or {}).get(batchstore.JOB_LABEL_RUN)
            gone = rid and rid not in live and rid in verdicts
            if gone and name == batchstore.run_cm_name(rid):
                self.kube.delete("configmaps", name)
                self.log(f"{rid}: run inputs removed, its Job is gone")

    def _verdicts(self):
        out = {}
        for cm in self.kube.list("configmaps", selector="eph/verdict"):
            name = cm["metadata"]["name"]
            verdict = (cm["metadata"].get("labels") or {}).get("eph/verdict")
            if name.startswith(RESULT_PREFIX) and verdict:
                out[name[len(RESULT_PREFIX) :]] = verdict
        return out

    def _synthesize(self, jobs, verdicts):
        for j in jobs:
            rid = batchstore.run_of_job(j)
            done = finished(j)
            if not rid or not done or rid in verdicts:
                continue
            reason = f"no result was written: job {done['type']} ({done.get('reason', '')}: {done.get('message', '')})"
            logs = self._failure_logs(j)
            failed = logs.get("failed_container")
            if failed:
                reason += f"; container {failed['name']} {failed['state']}"
            self._record_invalid(j, rid, reason, verdicts, logs=logs)

    def _failure_logs(self, job):
        """Why a world wrote no result: the failed container's log tail, plus the seed steps'.

        Read before the Job is removed, because its pods (and their logs) go with it.
        The seed and seed-conf tails are kept whatever failed: a world that boots on
        a config the seed-conf step dropped or a seed that refused looks like a
        world that never reached its scenario. Never raises.
        """
        name = job["metadata"]["name"]
        try:
            pods = self.kube.list("pods", selector=f"job-name={name}")
        except KubeError as exc:
            return {"error": f"pods unreadable: {exc}"[:LOG_LINE_CHARS]}
        if not pods:
            return {"error": "no pod is left to read (a deadline removes them)"}
        pod = pods[-1]
        pod_name = pod["metadata"]["name"]
        out = {"pod_containers": []}
        failed = _failed_container(pod)
        if failed:
            out["failed_container"] = failed
        wanted = [c for c in DIAGNOSTIC_CONTAINERS if c != (failed or {}).get("name")]
        if failed:
            wanted.insert(0, failed["name"])
        for container in wanted:
            try:
                text = self.kube.logs(pod_name, container, FAILURE_LOG_LINES)
            except KubeError as exc:
                lines = [f"log unreadable: {exc}"[:LOG_LINE_CHARS]]
            else:
                lines = [ln[:LOG_LINE_CHARS] for ln in (text or "").splitlines()]
            out["pod_containers"].append({"name": container, "tail": lines})
        return out

    @staticmethod
    def _pull_failure(pod):
        """(container, image, reason, message) of the first container stuck on its image."""
        status = pod.get("status") or {}
        for key in ("initContainerStatuses", "containerStatuses"):
            for c in status.get(key) or []:
                waiting = (c.get("state") or {}).get("waiting") or {}
                if waiting.get("reason") in PULL_FAILURES:
                    return (
                        c.get("name", ""),
                        c.get("image", ""),
                        waiting["reason"],
                        waiting.get("message", ""),
                    )
        return None

    def _clear_stuck_pulls(self, jobs, verdicts):
        """Record INVALID for, and delete, started worlds whose image never arrives."""
        running = {j["metadata"]["name"]: j for j in jobs if is_running(j)}
        if not running:
            return jobs
        try:
            pods = self.kube.list("pods", selector="job-name")
        except KubeError as exc:
            self.log(f"pods unreadable, image pull check skipped: {exc}")
            return jobs
        now, grace = self.clock(), self.cfg.image_pull_grace_seconds
        gone = set()
        for pod in pods:
            meta = pod.get("metadata") or {}
            name = (meta.get("labels") or {}).get("job-name")
            j = running.get(name)
            rid = batchstore.run_of_job(j) if j else None
            stuck = self._pull_failure(pod) if rid else None
            if not stuck or name in gone:
                continue
            try:
                age = now - _ts(meta["creationTimestamp"])
            except (KeyError, ValueError):
                continue
            if age <= grace:
                continue
            container, image, reason, message = stuck
            why = (
                f"image never pulled: container {container} image {image} "
                f"{reason} for over {int(grace)}s ({message})"
            )
            if rid not in verdicts and not self._record_invalid(
                j, rid, why, verdicts, image_pull_failed=True
            ):
                continue
            self.kube.delete("jobs", name)
            gone.add(name)
            self.log(f"{rid}: removed, its image never pulled")
        return [j for j in jobs if j["metadata"]["name"] not in gone]

    @staticmethod
    def _memory_unschedulable(pod):
        """The scheduler's message when the pod is unschedulable for memory, else None."""
        for c in (pod.get("status") or {}).get("conditions") or []:
            message = c.get("message") or ""
            if (
                c.get("type") == "PodScheduled"
                and c.get("status") == "False"
                and c.get("reason") == "Unschedulable"
                and "Insufficient memory" in message
            ):
                return message
        return None

    def _requeue_unschedulable(self, jobs):
        """Suspend again a started world whose pod waits for memory past the grace.

        The scheduler can still refuse a world `_fits` admitted (memory taken
        between the read and the start, wow-overseer#3570). A Job left
        unsuspended holds a world slot and its quota while its pod waits for
        ever, so past `unschedulable_grace_seconds` it is suspended again,
        which deletes the waiting pod and gives the slot and quota back. The
        reason goes on the Job (annotation `eph/requeued`) and in the log, and
        the next tick admits it again only where it fits. It is not an
        INVALID run: nothing ran.

        The requeued Job stays in the returned list, suspended, so the batch
        checks after this one still see it. Dropping it made a requeued first
        run look lost, and `_early_stop` then removed the rest of its batch
        as INVALID on the same pass. `_admit` skips it until the next tick.
        """
        self._requeued = set()
        running = {j["metadata"]["name"]: j for j in jobs if is_running(j)}
        if not running:
            return jobs
        try:
            pods = self.kube.list("pods", selector="job-name")
        except KubeError as exc:
            self.log(f"pods unreadable, unschedulable check skipped: {exc}")
            return jobs
        now, grace = self.clock(), self.cfg.unschedulable_grace_seconds
        requeued = set()
        for pod in pods:
            meta = pod.get("metadata") or {}
            name = (meta.get("labels") or {}).get("job-name")
            j = running.get(name)
            if j is None or name in requeued:
                continue
            message = self._memory_unschedulable(pod)
            if message is None:
                continue
            try:
                age = now - _ts(meta["creationTimestamp"])
            except (KeyError, ValueError):
                continue
            if age <= grace:
                continue
            rid = batchstore.run_of_job(j) or name
            why = (
                f"unscheduled for memory for over {int(grace)}s, back in the queue "
                f"({message[:200]})"
            )
            try:
                self.kube.patch_merge("jobs", name, {
                    "metadata": {"annotations": {"eph/requeued": why}},
                    "spec": {"suspend": True},
                })  # fmt: skip
            except KubeError as exc:
                self.log(f"{rid}: could not requeue: {exc}")
                continue
            requeued.add(name)
            self.log(f"{rid}: {why}")
        self._requeued = requeued
        return [
            {**j, "spec": {**j["spec"], "suspend": True}}
            if j["metadata"]["name"] in requeued
            else j
            for j in jobs
        ]

    def _record_invalid(self, j, rid, reason, verdicts, **extra):
        """Write the run's INVALID result ConfigMap; True once it exists."""
        labels = j["metadata"].get("labels", {})
        cm = {
            "apiVersion": "v1", "kind": "ConfigMap",
            "metadata": {
                "name": batchstore.result_name(rid), "namespace": self.cfg.namespace,
                "labels": {
                    "eph/decree": labels.get(batchstore.JOB_LABEL_DECREE, ""),
                    "eph/arm": labels.get(batchstore.JOB_LABEL_ARM, ""),
                    "eph/verdict": "INVALID",
                },
            },
            "data": batchstore.encode_result({
                    "verdict": "INVALID", "reasons": [reason], "run_id": rid,
                    "arm": labels.get(batchstore.JOB_LABEL_ARM, ""), "synthesized": True,
                    "assertions": [], "acts": [], **extra,
            }),
        }  # fmt: skip
        try:
            self.kube.create(cm)
        except KubeError as exc:
            self.log(f"could not record INVALID for {rid}: {exc}")
            return False
        verdicts[rid] = "INVALID"
        self.log(f"{rid}: INVALID, {reason}")
        return True

    @staticmethod
    def _batches(jobs, verdicts):
        """{batch: {"members": [(job, run id, n)], "arms": {arm}}} from Jobs and results."""
        out = {}

        def entry(batch):
            return out.setdefault(batch, {"members": [], "arms": set()})

        for j in jobs:
            rid = batchstore.run_of_job(j)
            parsed = batchstore.parse_run(rid) if rid else None
            if parsed:
                e = entry(parsed[0])
                e["members"].append((j, rid, parsed[2]))
                e["arms"].add(parsed[1])
        for rid in verdicts:
            parsed = batchstore.parse_run(rid)
            if parsed:
                entry(parsed[0])["arms"].add(parsed[1])
        return out

    @staticmethod
    def _first_pair(batch, arms, verdicts):
        """(decided, ok): is the first run of every arm in, and was it control FAIL, treatment PASS."""
        want = {"control": "FAIL", "treatment": "PASS"}
        first = {a: verdicts.get(batchstore.run_id(batch, a, 1)) for a in arms}
        decided = all(v is not None for v in first.values())
        return decided, decided and all(first[a] == want[a] for a in arms)

    def _early_stop(self, jobs, verdicts):
        """Drop waiting runs of a batch whose first pair was not control FAIL, treatment PASS,
        or can no longer be decided because a first run has no Job and no result."""
        gone, self._held = set(), set()
        for batch, info in self._batches(jobs, verdicts).items():
            decided, ok = self._first_pair(batch, info["arms"], verdicts)
            present = {rid for _, rid, _ in info["members"]}
            lost = [
                first
                for first in sorted(
                    batchstore.run_id(batch, a, 1) for a in info["arms"]
                )
                if first not in present and first not in verdicts
            ]
            for j, rid, n in info["members"]:
                waiting = j["spec"].get("suspend") is True and not finished(j)
                if n == 1 or not waiting or ok:
                    continue
                if decided:
                    self.kube.delete("jobs", j["metadata"]["name"])
                    gone.add(j["metadata"]["name"])
                    self.log(
                        f"{rid}: removed, the first pair of {batch} stopped the batch"
                    )
                elif lost and self._older_than(j, LOST_FIRST_RUN_GRACE_SECONDS):
                    why = (
                        f"can never start: {', '.join(lost)} of batch {batch} "
                        "left no Job and no result, so the first pair cannot be decided"
                    )
                    if self._drop_waiting(j, rid, why, verdicts):
                        gone.add(j["metadata"]["name"])
                        self.log(f"{rid}: removed, it {why}")
                    else:
                        self._held.add(j["metadata"]["name"])
                else:
                    self._held.add(j["metadata"]["name"])
        return [j for j in jobs if j["metadata"]["name"] not in gone]

    def _older_than(self, job, seconds):
        """False when the Job's age cannot be read."""
        try:
            return self.clock() - _ts(job["metadata"]["creationTimestamp"]) > seconds
        except (KeyError, ValueError):
            return False

    def _running_reservations(self, jobs, quota, now):
        per_node, reserved, used_extra = {}, {}, dict.fromkeys(quota or (), 0)
        for j in jobs:
            if not is_running(j):
                continue
            st = j.get("status") or {}
            # Quota can charge a new pod before the Job reports it active.
            # Reserve through that gap so a stale Job never frees quota early.
            if not st.get("active"):
                _reserve_quota(used_extra, j)
            node = self.claim_node.get(job_claim(j))
            if node is None:
                continue
            per_node[node.name] = per_node.get(node.name, 0) + 1
            start = st.get("startTime")
            if start and now - _ts(start) < self.cfg.settle_seconds:
                reserved[node.name] = reserved.get(node.name, 0) + job_disk(j)
        return per_node, reserved, used_extra

    def _admit(self, jobs):
        cfg = self.cfg
        quota = self._quota()
        now = self.clock()
        per_node, reserved, used_extra = self._running_reservations(jobs, quota, now)
        started = []
        reserved_mem = {}
        for j in jobs:
            if j["spec"].get("suspend") is not True or finished(j):
                continue
            name, rid = j["metadata"]["name"], batchstore.run_of_job(j)
            if name in self._held or name in self._requeued:
                continue
            verdict = self._fits(j, quota, used_extra, per_node, reserved, reserved_mem)
            # A Job whose claim no configured node names (the node's claim
            # changed, as after a rename) can never start where it is, but it
            # can still move; a Job on a never-node stays put.
            orphaned = verdict.never and self.claim_node.get(job_claim(j)) is None
            ok = verdict.fits
            if not verdict.fits and (orphaned or verdict.node_local):
                moved = self._relocate(
                    j,
                    verdict.reason,
                    quota,
                    used_extra,
                    per_node,
                    reserved,
                    reserved_mem,
                )
                if moved is not None:
                    j, ok = moved, True
            if ok:
                self.kube.patch_merge("jobs", name, {"spec": {"suspend": False}})
                node = self.claim_node[job_claim(j)].name
                per_node[node] = per_node.get(node, 0) + 1
                reserved[node] = reserved.get(node, 0) + job_disk(j)
                reserved_mem[node] = reserved_mem.get(node, 0) + job_memory(j)
                _reserve_quota(used_extra, j)
                started.append(rid)
                self.log(f"{rid}: started on {node}")
            else:
                self.log(f"{rid}: waits, {verdict.reason}")
                waited = now - _ts(j["metadata"]["creationTimestamp"])
                if waited > cfg.head_wait_seconds and not verdict.never:
                    self.log(f"{rid}: has waited {int(waited)}s, nothing may skip it")
                    break
        return started

    def _relocate(self, j, why, quota, used_extra, per_node, reserved, reserved_mem):
        """Move a waiting Job its node refuses to a node that admits it now.

        Returns the Job as created on the new node (still suspended), or None
        when no node takes it or the move could not be made."""
        if not getattr(self.cfg, "relocate_waiting", True):
            return None
        name, rid = j["metadata"]["name"], batchstore.run_of_job(j)
        here = self.claim_node.get(job_claim(j))
        order = list(self.cfg.nodes.values())
        # The node with the most free slots first; config order breaks a tie.
        order.sort(key=lambda n: per_node.get(n.name, 0) - n.max_worlds)
        for node in order:
            if node is here or node.name in self.cfg.never_nodes:
                continue
            if job_class(j) not in node.classes:
                continue
            moved = moved_job(j, node.claim)
            if not self._fits(
                moved, quota, used_extra, per_node, reserved, reserved_mem
            ).fits:
                continue
            try:
                # Orphan, never cascade: the run ConfigMap is owned by this Job,
                # and the moved Job needs it. --wait: the name must be free.
                self.kube.delete("jobs", name, cascade="orphan", wait=True)
            except KubeError as exc:
                self.log(f"{rid}: not moved, the delete failed: {exc}")
                return None
            try:
                made = self.kube.create(moved)
            except KubeError as exc:
                self.log(f"{rid}: moving to {node.name} failed: {exc}")
                try:
                    self.kube.create(moved_job(j, job_claim(j)))
                    self.log(f"{rid}: put back on {here.name if here else '?'}")
                except KubeError as again:
                    self.log(f"{rid}: LOST, it could not be put back: {again}")
                return None
            self.log(
                f"{rid}: moved from {here.name if here else '?'} to {node.name} ({why})"
            )
            return made
        return None

    def _fits(self, j, quota, used_extra, per_node, reserved, reserved_mem=None):
        cfg = self.cfg
        node = self.claim_node.get(job_claim(j))
        if node is None or node.name in cfg.never_nodes:
            return batchstore.FitVerdict(
                False, "its node is not one the config allows", True
            )
        if job_class(j) not in node.classes:
            return batchstore.FitVerdict(
                False, f"node does not take class {job_class(j)!r}", True
            )
        if self._node_unschedulable(node.name):
            return batchstore.FitVerdict(
                False,
                f"node {node.name} is locked (unschedulable)",
                False,
                node_local=True,
            )
        if per_node.get(node.name, 0) >= node.max_worlds:
            return batchstore.FitVerdict(
                False,
                f"node is at its cap of {node.max_worlds}",
                False,
                node_local=True,
            )
        rolling = self._rolling_reserved_deployment(node)
        if rolling is not None:
            return batchstore.FitVerdict(
                False,
                f"deployment {rolling} is rolling on {node.name}",
                False,
                node_local=True,
            )
        if quota is None:
            return batchstore.FitVerdict(
                False, "the namespace quota could not be read", False
            )
        for field, (hard, used) in quota.items():
            if used + used_extra[field] + _job_quota_usage(j, field) > hard:
                return batchstore.FitVerdict(
                    False, f"the namespace quota has no room for {field}", False
                )
        stats = self._node_disk(node.name)
        if stats is None:
            return batchstore.FitVerdict(
                False, "disk stats unreadable, refusing", False, node_local=True
            )
        avail, cap = stats
        left = avail - reserved.get(node.name, 0) - job_disk(j)
        floor = disk_floor(cfg, cap)
        if left < floor:
            return batchstore.FitVerdict(
                False,
                f"disk: node would drop under its floor of "
                f"{floor / 1024**3:.0f} GiB ({100 * floor / cap:.0f}%) free",
                False,
                node_local=True,
            )
        # Memory: the scheduler will not place a pod on a node whose free
        # requests cannot hold it, and `preemptionPolicy=Never` leaves it
        # Pending for ever while it holds a world slot. An unreadable node is
        # not a refusal here (the disk gate already refuses on its own stats).
        need = job_memory(j)
        if need:
            free = self._node_free_memory(node.name)
            if (
                free is not None
                and free - (reserved_mem or {}).get(node.name, 0) < need
            ):
                return batchstore.FitVerdict(
                    False,
                    "memory: node lacks room for the world",
                    False,
                    node_local=True,
                )
        return batchstore.FitVerdict(True, "", False)

    # -- the loop --
    def run(self, interval=15, once=False, sleep=time.sleep, standby=False):
        """Tick until stopped. With `standby`, a lease held by someone else is
        not fatal: wait and take it when it is released or expires, which lets a
        second dispatcher wait in the wings and take over by itself. `once`
        keeps the strict answer (the lease is held, so raise)."""
        waiting = None
        try:
            while True:
                try:
                    self.tick()
                except LeaseHeld as exc:
                    if not standby or once:
                        raise
                    if str(exc) != waiting:
                        waiting = str(exc)
                        self.log(f"standby: {exc}; checking every {interval}s")
                    sleep(interval)
                    continue
                if waiting is not None:
                    waiting = None
                    self.log(
                        f"standby over: this dispatcher now holds the lease as {self.holder}"
                    )
                if self.on_tick:
                    self.on_tick()
                if once:
                    return 0
                sleep(interval)
        except KeyboardInterrupt:
            return 0
        finally:
            self.release()
