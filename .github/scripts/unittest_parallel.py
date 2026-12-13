#!/usr/bin/env python3
"""Run the tests/test_*.py modules in parallel subprocesses, across the
runner's cores, and fail if any module fails (#1290).

`python3 -m unittest discover -s tests` runs the suite on one core. The modules
split across processes, each running as discover would import it: cwd at the
repo root, the tests dir first on the path.

Module weights come from `tests/unittest_timings.json` (measured seconds) when
present, with a deterministic file-size fallback for any unrecorded module.
Modules are ordered heaviest first with alphabetical tie-breaking, isolated as
singleton batches at the front of the queue when a module meets or exceeds the
target batch duration, and otherwise packed into duration-bounded batches so no
slow module lands in a large tail batch. Each batch's output prints under a
`===== <modules> =====` header as it finishes, then one total line:
`Parallel unittest total: Ran N tests across M modules`. A module with no
tests in it (unittest's exit code 5, "NO TESTS RAN") passes, as it does
under discover. A batch that exits 0 without unittest's own `Ran N tests`
line fails: something ended the worker before the runner spoke (an
`os._exit`, a patched `sys.exit`), and counting it as passed would shrink
the total silently. Local `python3 -m unittest discover -s tests` still
works.

CI can also split the discovered modules into deterministic, disjoint shards
with `--shards N --shard I` (1-based) using Longest Processing Time (LPT)
greedy bin-packing. The hosted unittest job runs three shards in parallel and
the aggregate job result feeds the one required verdict. With no selector this
runs the full suite, as local and lane checks do. Pass `--write-timings [PATH]`
to measure modules individually and refresh `tests/unittest_timings.json`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# unittest's exit code when the modules loaded but held no tests (3.12+).
NO_TESTS_RAN = 5

# Batches per worker: enough that the last ones to finish are small.
BATCHES_PER_WORKER = 8

# Cap modules per batch so hundreds of fast modules do not collapse into one
# giant tail batch dominated by Python import overhead.
MAX_MODULES_PER_BATCH = 20

# Committed per-module runtime manifest under the tests directory.
TIMINGS_FILENAME = "unittest_timings.json"

# Deterministic file-size fallback rate (10 KB/s) for unrecorded modules.
FALLBACK_BYTES_PER_SECOND = 10_000.0

RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)


def load_timings(path: Path) -> dict[str, float]:
    """Load per-module durations in seconds from a JSON manifest.

    Returns an empty dict when the manifest does not exist or cannot be parsed
    as a JSON object of module names to finite non-negative numbers.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        print(
            f"warning: could not read timings manifest {path}: {exc}",
            file=sys.stderr,
        )
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            f"warning: ignoring malformed timings manifest {path}: {exc}",
            file=sys.stderr,
        )
        return {}
    if not isinstance(parsed, dict):
        print(
            f"warning: ignoring timings manifest {path}: expected a JSON object",
            file=sys.stderr,
        )
        return {}
    timings: dict[str, float] = {}
    for name, value in parsed.items():
        if (
            isinstance(name, str)
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
        ):
            timings[name] = float(value)
    return timings


def write_timings(path: Path, timings: dict[str, float]) -> None:
    """Write a sorted, deterministic JSON map of module names to seconds."""
    normalized = {
        name: round(float(duration), 3)
        for name, duration in sorted(timings.items())
        if isinstance(name, str)
        and isinstance(duration, (int, float))
        and not isinstance(duration, bool)
        and math.isfinite(duration)
        and duration >= 0
    }
    path.write_text(
        json.dumps(normalized, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def fallback_weight(size_bytes: int) -> float:
    """Deterministic duration estimate in seconds from file byte size."""
    return max(0.0, size_bytes / FALLBACK_BYTES_PER_SECOND)


def discovered_modules(
    tests_dir: Path, timings: dict[str, float] | None = None
) -> list[tuple[str, float]]:
    """The modules `unittest discover -s tests -p 'test_*.py'` would load,
    with their duration weights (manifest seconds or file-size fallback),
    heaviest first with alphabetical tie-breaking. tests/ is not a package,
    so discover does not recurse and neither does this."""
    if timings is None:
        timings = load_timings(tests_dir / TIMINGS_FILENAME)
    paths = [p for p in tests_dir.glob("test_*.py") if p.stem.isidentifier()]
    weighted = [
        (
            p.stem,
            timings[p.stem] if p.stem in timings else fallback_weight(p.stat().st_size),
        )
        for p in paths
    ]
    weighted.sort(key=lambda m: (-m[1], m[0]))
    return weighted


def shard_modules(
    modules: list[tuple[str, float]], shard: int, shards: int
) -> list[tuple[str, float]]:
    """Partition modules into `shards` deterministic, disjoint shards using
    Longest Processing Time (LPT) greedy bin-packing, returning 1-based `shard`.

    Each module is assigned in descending weight order (alphabetical
    tie-breaking) to the shard with the lowest total weight so far, breaking
    ties by lowest shard index."""
    if shards < 1:
        raise ValueError("shards must be at least 1")
    if not 1 <= shard <= shards:
        raise ValueError(f"shard must be between 1 and {shards}")
    ordered = sorted(modules, key=lambda m: (-m[1], m[0]))
    bins: list[list[tuple[str, float]]] = [[] for _ in range(shards)]
    loads = [0.0] * shards
    for name, weight in ordered:
        idx = min(range(shards), key=lambda i: (loads[i], i))
        bins[idx].append((name, weight))
        loads[idx] += weight
    return bins[shard - 1]


def batched(modules: list[tuple[str, float]], workers: int) -> list[list[str]]:
    """Build work batches for a pool of `workers`.

    Heavy modules whose weight meets or exceeds the target batch duration are
    isolated into single-module batches at the front of the queue so they start
    immediately. Remaining modules are packed in descending weight order into
    duration-bounded batches so no slow module lands in a large tail batch."""
    if not modules:
        return []
    ordered = sorted(modules, key=lambda m: (-m[1], m[0]))
    slot_count = max(1, workers) * BATCHES_PER_WORKER
    total = sum(weight for _, weight in ordered)
    target = total / slot_count
    if target <= 0:
        chunk = max(1, (len(ordered) + slot_count - 1) // slot_count)
        return [
            [name for name, _ in ordered[i : i + chunk]]
            for i in range(0, len(ordered), chunk)
        ]
    batches: list[list[str]] = []
    remaining: list[tuple[str, float]] = []
    for name, weight in ordered:
        if weight >= target:
            batches.append([name])
        else:
            remaining.append((name, weight))
    current: list[str] = []
    filled = 0.0
    for name, weight in remaining:
        if current and (
            filled + weight > target or len(current) >= MAX_MODULES_PER_BATCH
        ):
            batches.append(current)
            current, filled = [], 0.0
        current.append(name)
        filled += weight
    if current:
        batches.append(current)
    return batches


def run_batch(batch: list[str], tests_dir: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(tests_dir), env.get("PYTHONPATH")])
    )
    return subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "-v", *batch],
        cwd=tests_dir.parent,
        env=env,
        text=True,
        capture_output=True,
    )


def _run_timed_batch(
    batch: list[str], tests_dir: Path
) -> tuple[subprocess.CompletedProcess[str], float]:
    started = time.monotonic()
    result = run_batch(batch, tests_dir)
    return result, time.monotonic() - started


def tests_ran(output: str) -> int:
    counts = RAN.findall(output)
    return int(counts[-1]) if counts else 0


# A lane host runs this beside other repos' checks: every core here plus
# theirs overloads the box (a lane Mac reached a 1-minute load of 31.5 and has
# panicked from oversubscription). So off CI the pool is capped, and the same
# variable loom's runner reads sets it, so a lane host sets one knob for both.
LOCAL_WORKER_CAP = 4
WORKERS_ENV = "LOOM_CHECK_WORKERS"


def worker_count(modules: int, env=None, cpus=None) -> int:
    """How many workers to run: LOOM_CHECK_WORKERS when set to a positive
    integer, else every core on GitHub Actions, else at most 4. Never more
    than there are modules, never fewer than one."""
    env = os.environ if env is None else env
    cpus = (os.cpu_count() or 1) if cpus is None else cpus
    raw = (env.get(WORKERS_ENV) or "").strip()
    if raw.isdigit() and int(raw) > 0:
        wanted = int(raw)
    elif env.get("GITHUB_ACTIONS") == "true":
        wanted = cpus
    else:
        wanted = min(cpus, LOCAL_WORKER_CAP)
    return max(1, min(modules, wanted))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tests-dir", type=Path, default=Path("tests"))
    parser.add_argument(
        "--shards",
        type=int,
        default=1,
        help="split the discovered modules into this many deterministic shards "
        "(default 1: the full suite)",
    )
    parser.add_argument(
        "--shard",
        type=int,
        default=1,
        help="which 1-based shard to run (default 1)",
    )
    parser.add_argument(
        "--write-timings",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help="measure each module individually and write sorted durations JSON "
        f"(default: <tests-dir>/{TIMINGS_FILENAME})",
    )
    args = parser.parse_args()
    if args.shards < 1:
        parser.error("--shards must be at least 1")
    if not 1 <= args.shard <= args.shards:
        parser.error(f"--shard must be between 1 and {args.shards}")
    tests_dir = args.tests_dir.resolve()

    discovered = discovered_modules(tests_dir)
    modules = discovered
    if args.shards > 1:
        modules = shard_modules(discovered, args.shard, args.shards)
        if not modules:
            parser.error(
                f"shard {args.shard}/{args.shards} has no modules; refusing "
                "an empty shard"
            )
    workers = worker_count(len(modules))
    if args.write_timings is not None:
        batches = [[name] for name, _ in modules]
    else:
        batches = batched(modules, workers)
    if args.shards > 1:
        print(
            f"Parallel unittest: shard {args.shard}/{args.shards}:"
            f" {len(modules)} of {len(discovered)} modules in {len(batches)}"
            f" batches on {workers} workers",
            flush=True,
        )
        print(
            f"Shard {args.shard}/{args.shards} modules:"
            f" {' '.join(name for name, _ in modules)}",
            flush=True,
        )
    else:
        print(
            f"Parallel unittest: {len(modules)} modules in {len(batches)} batches"
            f" on {workers} workers",
            flush=True,
        )
    total = 0
    failed: list[str] = []
    measured: dict[str, float] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_run_timed_batch, b, tests_dir): b for b in batches}
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            result, elapsed = future.result()
            output = result.stdout + result.stderr
            print(f"===== {' '.join(batch)} =====")
            print(output, end="" if output.endswith("\n") else "\n", flush=True)
            ran = tests_ran(output)
            total += ran
            if result.returncode == 0 and not RAN.search(output):
                print("no test count in the output; the worker ended early", flush=True)
                failed.append(" ".join(batch))
            elif result.returncode and not (
                result.returncode == NO_TESTS_RAN and ran == 0
            ):
                failed.append(" ".join(batch))
            elif len(batch) == 1:
                measured[batch[0]] = elapsed

    for batch in sorted(failed):
        print(f"FAILED in: {batch}")
    print(
        f"Parallel unittest total: Ran {total} tests across {len(modules)} modules",
        flush=True,
    )
    if args.write_timings is not None and not failed:
        timings_path = (
            tests_dir / TIMINGS_FILENAME
            if args.write_timings == ""
            else Path(args.write_timings)
        )
        updated = load_timings(timings_path) if args.shards > 1 else {}
        updated.update(measured)
        write_timings(timings_path, updated)
        print(
            f"Wrote timings for {len(measured)} modules to {timings_path}",
            flush=True,
        )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
