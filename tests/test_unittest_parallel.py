"""The parallel unittest runner CI uses in place of `unittest discover` (#1290).

check.yml runs every tests/test_*.py module in its own subprocess across the
runner's cores. These tests build small throwaway suites and run the script
the way CI does, so the runner cannot quietly turn a failure green, drop a
module, or miscount what ran:

- one failing test, in any one module, fails the whole run;
- a module that holds no tests (unittest's exit code 5) is not a failure;
- the reported total equals what `unittest discover` counts for the same dir;
- check.yml really calls the runner, not discover;
- the lane check (.loom/validation.conf) calls the same runner CI does (#1434);
- a module that used to lean on another module's pymysql stub passes alone,
  with no pymysql installed, the way a batch of the lane check runs it (#1434).
"""

import os
import pathlib
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from test_check_locally import printed

HERE = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = HERE / ".github" / "scripts" / "unittest_parallel.py"
CHECK_YML = HERE / ".github" / "workflows" / "check.yml"
LANE_CONF = HERE / ".loom" / "validation.conf"

PASSING = """
    import unittest

    class T(unittest.TestCase):
        def test_a(self):
            pass

        def test_b(self):
            pass
"""

# Imports a helper that sits next to the tests, the way most of this suite
# imports its fixtures: the runner must put the tests dir on the path.
USES_HELPER = """
    import unittest

    import helper

    class T(unittest.TestCase):
        def test_helper(self):
            self.assertEqual(helper.VALUE, 3)
"""

FAILING = """
    import unittest

    class T(unittest.TestCase):
        def test_ok(self):
            pass

        def test_broken(self):
            self.assertEqual(1, 2)
"""

EMPTY = """
    VALUE = "a test module with no TestCase in it"
"""

# Ends the worker with status 0 before unittest prints its count: an
# `os._exit` reached from a test, or a `sys.exit` a test patched away.
QUIET_EXIT = """
    import os
    import unittest

    class T(unittest.TestCase):
        def test_a(self):
            os._exit(0)
"""


def build_suite(root, modules):
    tests = pathlib.Path(root) / "tests"
    tests.mkdir()
    (tests / "helper.py").write_text("VALUE = 3\n", encoding="utf-8")
    for name, body in modules.items():
        (tests / f"{name}.py").write_text(textwrap.dedent(body), encoding="utf-8")
    return tests


def run_parallel(tests, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--tests-dir", str(tests), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


def parallel_total(output):
    found = re.findall(
        r"^Parallel unittest total: Ran (\d+) tests? across (\d+) modules?$",
        output,
        re.M,
    )
    if not found:
        raise AssertionError(f"no total line in output:\n{output}")
    return int(found[-1][0]), int(found[-1][1])


class ParallelRunnerTest(unittest.TestCase):
    def test_script_exists(self):
        self.assertTrue(SCRIPT.is_file(), f"{SCRIPT} is missing")

    def test_a_failing_test_in_one_module_fails_the_run(self):
        with tempfile.TemporaryDirectory() as root:
            tests = build_suite(
                root,
                {"test_one": PASSING, "test_two": FAILING, "test_three": USES_HELPER},
            )
            result = run_parallel(tests)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertRegex(output, r"(?m)^FAILED in: .*\btest_two\b")
        self.assertIn("FAIL: test_broken (test_two.", output)
        self.assertEqual(parallel_total(output), (5, 3))

    def test_a_worker_that_exits_zero_without_a_count_fails_the_run(self):
        with tempfile.TemporaryDirectory() as root:
            tests = build_suite(root, {"test_one": PASSING, "test_quiet": QUIET_EXIT})
            result = run_parallel(tests)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertRegex(output, r"(?m)^FAILED in: .*\btest_quiet\b")
        self.assertIn("no test count in the output", output)
        self.assertEqual(parallel_total(output), (2, 2))

    def test_a_module_with_no_tests_passes(self):
        with tempfile.TemporaryDirectory() as root:
            tests = build_suite(root, {"test_one": PASSING, "test_empty": EMPTY})
            result = run_parallel(tests)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(parallel_total(output), (2, 2))

    def test_the_total_matches_unittest_discover(self):
        modules = {
            "test_one": PASSING,
            "test_two": PASSING,
            "test_three": USES_HELPER,
            "test_empty": EMPTY,
        }
        with tempfile.TemporaryDirectory() as root:
            tests = build_suite(root, modules)
            # Not a test module by discover's pattern: the runner must skip it too.
            (tests / "helper_test.py").write_text(
                textwrap.dedent(FAILING), encoding="utf-8"
            )
            serial = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    str(tests),
                    "-p",
                    "test_*.py",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=120,
            )
            result = run_parallel(tests)
        serial_out = serial.stdout + serial.stderr
        self.assertEqual(serial.returncode, 0, serial_out)
        counted = int(re.findall(r"^Ran (\d+) tests? in ", serial_out, re.M)[-1])
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(parallel_total(output), (counted, len(modules)))


class CheckWorkflowTest(unittest.TestCase):
    def _unittest_block(self):
        text = CHECK_YML.read_text(encoding="utf-8")
        match = re.search(r"(?ms)^  unittest:\n(.*?)(?=^  \S)", text)
        self.assertIsNotNone(match, "check.yml has no unittest job")
        return match.group(1)

    def test_check_runs_the_parallel_runner(self):
        text = CHECK_YML.read_text(encoding="utf-8")
        cmd = re.search(r"^\s*test-cmd:\s*\"(.*)\"\s*$", text, re.M)
        self.assertIsNotNone(cmd, "check.yml has no quoted unittest test-cmd")
        cmd = cmd.group(1)
        self.assertIn(
            "python3 .github/scripts/compile_check.py --min-python 3.12 &&", cmd
        )
        self.assertIn(
            "--with-requirements tests/requirements.txt python3 .github/scripts/unittest_parallel.py",
            cmd,
        )
        self.assertNotIn("unittest discover", cmd)

    def test_the_hosted_unittest_job_is_a_three_shard_matrix(self):
        block = self._unittest_block()
        self.assertRegex(block, r"(?m)^    strategy:\s*$")
        self.assertIn("fail-fast: false", block)
        self.assertRegex(block, r"(?m)^        shard: \[1, 2, 3\]\s*$")
        self.assertIn("--shards 3 --shard ${{ matrix.shard }}", block)


def runner_call(command):
    """The runner script and its arguments in the last `&&` step of a shell
    command: what follows the `python3` that runs it, minus interpreter flags
    such as -B, so CI's `uv run ... python3 X` and the lane's `python3 -B X`
    compare as the same call."""
    step = command.split("&&")[-1].split()
    at = len(step) - 1 - step[::-1].index("python3")
    return [arg for arg in step[at + 1 :] if not arg.startswith("-")]


# The hosted unittest job's matrix selector. The local wrapper strips it so
# local and lane runs execute the complete suite (#3853).
HOSTED_SHARD = re.compile(
    r"\s+--shards\s+\d+\s+--shard\s+\$\{\{ matrix\.shard \}\}\s*$"
)


def without_hosted_shard(command):
    return HOSTED_SHARD.sub("", command)


class LaneCheckTest(unittest.TestCase):
    """The lane runs .loom/validation.conf before it pushes. It used to run
    `unittest discover` on one core, about ten minutes a check and two
    checks a ticket, while CI ran the parallel runner in about a minute
    (#1434). The two must run the same suite runner, so a change to one
    cannot leave the other behind."""

    def lane_check(self):
        lines = LANE_CONF.read_text(encoding="utf-8").splitlines()
        checks = [line for line in lines if line.startswith("check:")]
        self.assertEqual(len(checks), 1, "validation.conf needs one check: line")
        command = checks[0].removeprefix("check:").strip()
        if command == "bash scripts/check-locally.sh all":
            # Follow the canonical wrapper's public command report, not a
            # second copy of the CI command. The parity assertions stay below.
            return printed()["unittest"]
        return command

    def ci_check(self):
        text = CHECK_YML.read_text(encoding="utf-8")
        cmd = re.search(r"^\s*test-cmd:\s*\"(.*)\"\s*$", text, re.M)
        self.assertIsNotNone(cmd, "check.yml has no quoted unittest test-cmd")
        return without_hosted_shard(cmd.group(1))

    def test_the_lane_runs_the_runner_ci_runs(self):
        self.assertEqual(runner_call(self.lane_check()), runner_call(self.ci_check()))
        self.assertEqual(
            runner_call(self.lane_check()), [".github/scripts/unittest_parallel.py"]
        )

    def test_the_lane_does_not_run_discover(self):
        self.assertNotIn("unittest discover", self.lane_check())

    def test_the_hosted_selector_is_the_only_difference(self):
        text = CHECK_YML.read_text(encoding="utf-8")
        cmd = re.search(r"^\s*test-cmd:\s*\"(.*)\"\s*$", text, re.M).group(1)
        self.assertIn("--shards 3 --shard ${{ matrix.shard }}", cmd)
        self.assertNotIn("--shard", without_hosted_shard(cmd))
        self.assertEqual(without_hosted_shard(cmd), self.lane_check())

    def test_the_comparison_sees_a_difference(self):
        self.assertNotEqual(
            runner_call("ruff check . && python3 -B -m unittest discover -s tests"),
            runner_call(self.ci_check()),
        )
        with mock.patch(
            f"{__name__}.printed",
            return_value={"unittest": "python3 -B -m unittest discover -s tests"},
        ):
            self.assertNotEqual(
                runner_call(self.lane_check()), runner_call(self.ci_check())
            )


# Runs unittest on the named modules with pymysql unimportable, as on a lane
# machine without it installed. A stub a test module installs itself still
# works: sys.modules is read before any finder.
NO_PYMYSQL = """
import importlib.abc
import sys
import unittest


class NoPyMySQL(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == "pymysql" or name.startswith("pymysql."):
            raise ModuleNotFoundError(f"No module named {name!r}")
        return None


sys.meta_path.insert(0, NoPyMySQL())
unittest.main(module=None, argv=["unittest", *sys.argv[1:]])
"""


class EachModuleStandsAloneTest(unittest.TestCase):
    """The runner splits the modules into batches whose make-up changes with
    the core count, so no module may lean on a stub another module left in
    sys.modules. Under discover these four passed only because an earlier
    module (alphabetically) had stubbed pymysql; on the lane, without
    pymysql, whichever batch held one of them failed, and which batch that
    was changed from run to run (#1434)."""

    MODULES = (
        "test_member_gold",
        "test_named_aims",
        "test_named_places",
        "test_orders",
    )

    def test_each_passes_alone_without_pymysql(self):
        for module in self.MODULES:
            with self.subTest(module=module):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", NO_PYMYSQL, module],
                    cwd=HERE,
                    env={**os.environ, "PYTHONPATH": str(HERE / "tests")},
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()


def _load_parallel():
    import importlib.util

    spec = importlib.util.spec_from_file_location("unittest_parallel", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


up = _load_parallel()


class TheWorkerCount(unittest.TestCase):
    """Off CI the pool is capped so a lane host is not oversubscribed; the
    LOOM_CHECK_WORKERS variable overrides it, and CI keeps every core."""

    def test_off_ci_the_pool_is_capped_at_four(self):
        self.assertEqual(up.worker_count(500, env={}, cpus=12), 4)

    def test_the_variable_overrides_the_cap(self):
        self.assertEqual(
            up.worker_count(500, env={"LOOM_CHECK_WORKERS": "2"}, cpus=12), 2
        )
        self.assertEqual(
            up.worker_count(500, env={"LOOM_CHECK_WORKERS": "10"}, cpus=12), 10
        )

    def test_a_bad_value_falls_back_to_the_cap(self):
        for bad in ("0", "-3", "many", ""):
            self.assertEqual(
                up.worker_count(500, env={"LOOM_CHECK_WORKERS": bad}, cpus=12), 4
            )

    def test_ci_keeps_every_core(self):
        self.assertEqual(
            up.worker_count(500, env={"GITHUB_ACTIONS": "true"}, cpus=4), 4
        )
        self.assertEqual(
            up.worker_count(500, env={"GITHUB_ACTIONS": "true"}, cpus=16), 16
        )

    def test_never_more_workers_than_modules_or_fewer_than_one(self):
        self.assertEqual(up.worker_count(2, env={}, cpus=12), 2)
        self.assertEqual(up.worker_count(0, env={}, cpus=12), 1)


class ShardSelectionTest(unittest.TestCase):
    """CI splits the discovered modules into three deterministic, disjoint
    shards (#3853). The local and lane default stays the full suite."""

    def test_shards_are_deterministic_and_disjoint(self):
        modules = [(f"test_{i:02d}", 1000 - i * 10) for i in range(10)]
        shards = [up.shard_modules(modules, i, 3) for i in (1, 2, 3)]
        self.assertEqual([len(shard) for shard in shards], [4, 3, 3])
        names = [name for shard in shards for name, _ in shard]
        self.assertEqual(sorted(names), sorted(name for name, _ in modules))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(shards, [up.shard_modules(modules, i, 3) for i in (1, 2, 3)])

    def test_shards_spread_the_largest_modules(self):
        modules = [("a", 100), ("b", 80), ("c", 60), ("d", 40), ("e", 20), ("f", 10)]
        shards = [up.shard_modules(modules, i, 3) for i in (1, 2, 3)]
        self.assertEqual(
            [[name for name, _ in s] for s in shards],
            [
                ["a", "d"],
                ["b", "e"],
                ["c", "f"],
            ],
        )
        sizes = [sum(size for _, size in shard) for shard in shards]
        self.assertLessEqual(max(sizes) - min(sizes), max(size for _, size in modules))

    def test_bad_shard_arguments_raise(self):
        for shard, shards in ((0, 3), (4, 3), (1, 0), (0, 0)):
            with self.subTest(shard=shard, shards=shards):
                with self.assertRaises(ValueError):
                    up.shard_modules([], shard, shards)

    def test_every_discovered_module_is_in_exactly_one_shard(self):
        modules = up.discovered_modules(HERE / "tests")
        self.assertGreater(len(modules), 0)
        shards = [up.shard_modules(modules, i, 3) for i in (1, 2, 3)]
        names = [name for shard in shards for name, _ in shard]
        self.assertEqual(len(names), len(modules))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), {name for name, _ in modules})

    @staticmethod
    def inventory(output):
        for line in output.splitlines():
            if line.startswith("Shard ") and " modules: " in line:
                return set(line.split(" modules: ", 1)[1].split())
        raise AssertionError(f"no shard inventory line in output:\n{output}")

    def test_three_shards_run_every_module_once(self):
        modules = {f"test_{letter}": PASSING for letter in "abcdefg"}
        inventories = []
        counts = []
        with tempfile.TemporaryDirectory() as root:
            tests = build_suite(root, modules)
            for shard in (1, 2, 3):
                result = run_parallel(tests, "--shards", "3", "--shard", str(shard))
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, output)
                self.assertIn(f"Parallel unittest: shard {shard}/3:", output)
                inventories.append(self.inventory(output))
                counts.append(parallel_total(output)[1])
        self.assertEqual(set().union(*inventories), set(modules))
        self.assertEqual(sum(len(found) for found in inventories), len(modules))
        self.assertEqual(sum(counts), len(modules))

    def test_no_selector_runs_every_module(self):
        modules = {f"test_{letter}": PASSING for letter in "abcdef"}
        with tempfile.TemporaryDirectory() as root:
            result = run_parallel(build_suite(root, modules))
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(parallel_total(output), (2 * len(modules), len(modules)))
        self.assertNotIn("Shard ", output)

    def test_an_out_of_range_shard_fails_loudly(self):
        with tempfile.TemporaryDirectory() as root:
            tests = build_suite(root, {"test_one": PASSING})
            result = run_parallel(tests, "--shards", "3", "--shard", "4")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--shard must be between 1 and 3", output)

    def test_zero_shards_fails_loudly(self):
        with tempfile.TemporaryDirectory() as root:
            result = run_parallel(
                build_suite(root, {"test_one": PASSING}), "--shards", "0"
            )
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--shards must be at least 1", output)

    def test_an_empty_shard_fails_loudly(self):
        with tempfile.TemporaryDirectory() as root:
            result = run_parallel(
                build_suite(root, {"test_one": PASSING}),
                "--shards",
                "5",
                "--shard",
                "4",
            )
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("shard 4/5 has no modules", output)
