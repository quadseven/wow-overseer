#!/usr/bin/env python3
"""Run the tests/test_*.py modules in parallel subprocesses, across the
runner's cores, and fail if any module fails (#1290).

`python3 -m unittest discover -s tests` runs the ~12,600-test suite on one
core: about nine minutes of a 4-core CI runner. The time is spread evenly
over ~450 modules and no module leans on another's state, so the modules
split across processes. Each runs exactly as discover would import it: cwd
at the repo root, the tests dir first on the path.

Modules go out in batches, largest file first, so a heavy module does not
begin last and hold the run open alone. A batch is one module or a run of
small ones adding up to about the same size: one process per small module
pays interpreter start-up and imports ~450 times, which costs the CI runner
more than a tenth of its cores. Each batch's output prints under a
`===== <modules> =====` header as it finishes, then one total line:
`Parallel unittest total: Ran N tests across M modules`. A module with no
tests in it (unittest's exit code 5, "NO TESTS RAN") passes, as it does
under discover. A batch that exits 0 without unittest's own `Ran N tests`
line fails: something ended the worker before the runner spoke (an
`os._exit`, a patched `sys.exit`), and counting it as passed would shrink
the total silently. Local `python3 -m unittest discover -s tests` still
works.

CI can also split the discovered modules into deterministic, disjoint shards
with `--shards N --shard I` (1-based). The hosted unittest job runs three
shards in parallel and the aggregate job result feeds the one required
verdict. With no selector this runs the full suite, as local and lane checks
do.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
from pathlib import Path

# unittest's exit code when the modules loaded but held no tests (3.12+).
NO_TESTS_RAN = 5

# Batches per worker: enough that the last ones to finish are small.
BATCHES_PER_WORKER = 8

RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)


def discovered_modules(tests_dir: Path) -> list[tuple[str, int]]:
    """The modules `unittest discover -s tests -p 'test_*.py'` would load,
    with their file sizes, largest first. tests/ is not a package, so
    discover does not recurse and neither does this."""
    paths = [p for p in tests_dir.glob("test_*.py") if p.stem.isidentifier()]
    sized = [(p.stem, p.stat().st_size) for p in paths]
    sized.sort(key=lambda m: (-m[1], m[0]))
    return sized


def shard_modules(
    modules: list[tuple[str, int]], shard: int, shards: int
) -> list[tuple[str, int]]:
    """Every `shard`-th module of the size-ordered list, 1-based.

    The partition is deterministic and disjoint, and taking one module at a
    time spreads the largest modules across shards instead of stacking them
    all in one."""
    if shards < 1:
        raise ValueError("shards must be at least 1")
    if not 1 <= shard <= shards:
        raise ValueError(f"shard must be between 1 and {shards}")
    return [module for i, module in enumerate(modules) if i % shards == shard - 1]


def batched(modules: list[tuple[str, int]], workers: int) -> list[list[str]]:
    """Cut the size-ordered modules into runs of about equal total size."""
    target = sum(size for _, size in modules) / (workers * BATCHES_PER_WORKER)
    batches: list[list[str]] = []
    current: list[str] = []
    filled = 0
    for name, size in modules:
        current.append(name)
        filled += size
        if filled >= target:
            batches.append(current)
            current, filled = [], 0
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
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run_batch, b, tests_dir): b for b in batches}
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            result = future.result()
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

    for batch in sorted(failed):
        print(f"FAILED in: {batch}")
    print(
        f"Parallel unittest total: Ran {total} tests across {len(modules)} modules",
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
