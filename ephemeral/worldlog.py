"""The last part of a world's logs, kept for a run that did not pass.

A finished world's pod is gone after minutes, so the runner comes too late for
its logs. The judge shares the log volume: for a FAIL or INVALID verdict it packs
the end of the server log and of the bridge log into a ConfigMap of its own,
beside the result. `collect` deletes it past an age and a total size.

The result carries none of this: the dispatcher lists every result on each pass.
A log that cannot be kept is said and never changes a verdict.
"""

import base64
import gzip
import os
import pathlib
import time

from . import batchstore

LABEL = "eph/log"
NAME_SUFFIX = "-log"
SERVER, BRIDGE = "server.log.gz", "bridge.log.gz"
# Two packed logs stay under the 1 MiB a ConfigMap may hold.
PACKED_CAP_BYTES = 300 * 1024
TAIL_BYTES = 8 * 1024 * 1024


def config_name(run_id):
    return batchstore.result_name(run_id) + NAME_SUFFIX


def pack_tail(path, cap=PACKED_CAP_BYTES, tail=TAIL_BYTES):
    """The end of the file, gzipped to `cap` bytes or fewer, cut at a line start."""
    with pathlib.Path(path).open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - tail))
        raw = f.read(tail)
    cut = size > len(raw)
    while True:
        if cut:
            raw = raw[raw.find(b"\n") + 1 :]
        packed = gzip.compress(raw, mtime=0)
        if len(packed) <= cap or not raw:
            return packed
        raw, cut = raw[len(raw) - len(raw) // 2 :], True


def configmap(result_cm, run_id, paths, out=print):
    """The log ConfigMap of one run, or None when there is no log to keep."""
    packed = {}
    for key, path in paths.items():
        if not path:
            continue
        try:
            packed[key] = base64.b64encode(pack_tail(path)).decode("ascii")
        except FileNotFoundError:
            continue
        except OSError as exc:
            out(f"log not kept: {key}: {type(exc).__name__}")
    if not packed:
        return None
    meta = result_cm["metadata"]
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": config_name(run_id),
            "namespace": meta["namespace"],
            "labels": {
                LABEL: "true",
                "eph/decree": meta["labels"]["eph/decree"],
                "eph/arm": meta["labels"]["eph/arm"],
            },
        },
        "binaryData": packed,
    }


def prune(kube, now, keep_days, keep_mib, out=print):
    """Delete kept logs past their age, then the oldest ones over the size limit."""
    found = []
    for cm in kube.list("configmaps", selector=LABEL):
        name = cm["metadata"]["name"]
        if name.startswith(batchstore.RESULT_PREFIX) and name.endswith(NAME_SUFFIX):
            size = sum(len(v) * 3 // 4 for v in (cm.get("binaryData") or {}).values())
            found.append((cm["metadata"]["creationTimestamp"], name, size))
    oldest = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - keep_days * 86400))
    total = 0
    for created, name, size in sorted(found, reverse=True):
        total += size
        if created < oldest or total > keep_mib * 1024 * 1024:
            kube.delete("configmaps", name)
            out(f"pruned {name}")
