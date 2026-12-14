"""check.yml's `check verdict` job and .github/scripts/ci_verdict.py.

The verdict is the check meant to be required on main. It runs on every pull
request and passes only when every job in check.yml reached `success`, or with
a logged skip when the `changes` job found no listed path. The first half
drives the script with the `needs` shapes GitHub hands it. The second half
reads check.yml as text (the suite is stdlib only) and pins the wiring that
makes the verdict mean something: its exact name, `if: always()`, a `needs:`
list that covers every job, and suites gated on `changes`.
"""

import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "ci_verdict.py"
CHECK_YML = ROOT / ".github" / "workflows" / "check.yml"

_spec = importlib.util.spec_from_file_location("ci_verdict", SCRIPT)
ci_verdict = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_verdict)


def _needs(suites="true", changes="success", **results):
    jobs = {"unittest": "success", "lint": "success"}
    jobs.update(results)
    needs = {name: {"result": r, "outputs": {}} for name, r in jobs.items()}
    needs["changes"] = {"result": changes, "outputs": {"suites": suites}}
    return needs


class VerdictTest(unittest.TestCase):
    def test_all_green_passes(self):
        passed, lines = ci_verdict.verdict(_needs())
        self.assertTrue(passed)
        self.assertEqual(lines, ["ok   unittest: success", "ok   lint: success"])

    def test_any_non_success_suite_fails(self):
        for job in ("unittest", "lint"):
            for result in ("cancelled", "skipped", "failure"):
                with self.subTest(job=job, result=result):
                    passed, lines = ci_verdict.verdict(_needs(**{job: result}))
                    self.assertFalse(passed)
                    self.assertIn(f"FAIL {job}: {result}", "\n".join(lines))

    def test_untouched_paths_pass_with_a_logged_skip(self):
        needs = _needs(suites="false", unittest="skipped", lint="skipped")
        passed, lines = ci_verdict.verdict(needs)
        self.assertTrue(passed)
        self.assertIn("skipped by design", lines[0])

    def test_an_unclassified_diff_fails_closed(self):
        # Even with suites=false: a changes job that did not succeed proves nothing.
        for changes in ("failure", "cancelled", "skipped"):
            with self.subTest(changes=changes):
                self.assertFalse(
                    ci_verdict.verdict(_needs(suites="false", changes=changes))[0]
                )

    def test_a_garbled_changes_output_fails_closed(self):
        for suites in ("", None, "yes"):
            with self.subTest(suites=suites):
                self.assertFalse(ci_verdict.verdict(_needs(suites=suites))[0])

    def test_a_job_missing_from_needs_fails_closed(self):
        needs = _needs()
        del needs["lint"]
        self.assertFalse(ci_verdict.verdict(needs)[0])
        del needs["changes"]
        self.assertFalse(ci_verdict.verdict(needs)[0])


class CliTest(unittest.TestCase):
    def _run(self, needs_json):
        env = {**os.environ, "NEEDS_JSON": needs_json}
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_exit_codes(self):
        ok = self._run(json.dumps(_needs()))
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertIn("check verdict: pass", ok.stdout)
        bad = self._run(json.dumps(_needs(unittest="cancelled")))
        self.assertEqual(bad.returncode, 1)
        self.assertIn("::error::", bad.stdout)
        for garbled in ("not json", "[]", "null"):
            with self.subTest(garbled=garbled):
                self.assertEqual(self._run(garbled).returncode, 1)


def _jobs(text):
    """{job id: its block of lines} for check.yml's top-level jobs."""
    body = text.split("\njobs:\n", 1)[1]
    jobs = {}
    current = None
    for line in body.splitlines():
        header = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if header:
            current = header.group(1)
            jobs[current] = []
        elif current is not None:
            jobs[current].append(line)
    return {k: "\n".join(v) for k, v in jobs.items()}


class WiringTest(unittest.TestCase):
    def setUp(self):
        self.jobs = _jobs(CHECK_YML.read_text(encoding="utf-8"))

    def test_verdict_job_is_named_exactly(self):
        named = [
            jid
            for jid, block in self.jobs.items()
            if re.search(r"^    name: check verdict\s*$", block, re.M)
        ]
        self.assertEqual(named, ["verdict"])

    def test_verdict_runs_always_and_needs_every_other_job(self):
        block = self.jobs["verdict"]
        self.assertRegex(block, r"(?m)^    if: always\(\)\s*$")
        needs = re.search(r"(?m)^    needs: \[([^\]]*)\]\s*$", block)
        self.assertIsNotNone(needs)
        listed = sorted(n.strip() for n in needs.group(1).split(","))
        self.assertEqual(listed, sorted(j for j in self.jobs if j != "verdict"))
        self.assertEqual(set(listed), {ci_verdict.CHANGES, *ci_verdict.SUITES})
        self.assertIn("NEEDS_JSON: ${{ toJSON(needs) }}", block)
        self.assertIn("python3 .github/scripts/ci_verdict.py", block)

    def test_every_suite_waits_on_changes(self):
        for name in ci_verdict.SUITES:
            with self.subTest(job=name):
                block = self.jobs[name]
                self.assertRegex(block, r"(?m)^    needs: changes\s*$")
                self.assertIn(
                    f"if: needs.changes.outputs.{ci_verdict.OUTPUT} == 'true'", block
                )

    def test_unittest_is_a_three_shard_matrix_feeding_the_verdict(self):
        # The job id stays `unittest`, so uses.needs.unittest.result is the
        # matrix's aggregate result and a failed shard fails the verdict.
        block = self.jobs["unittest"]
        self.assertRegex(block, r"(?m)^    strategy:\s*$")
        self.assertIn("fail-fast: false", block)
        self.assertRegex(block, r"(?m)^        shard: \[1, 2, 3\]\s*$")
        self.assertIn("--shards 3 --shard ${{ matrix.shard }}", block)

    def test_changes_exports_the_output_the_verdict_reads(self):
        block = self.jobs["changes"]
        self.assertIn(
            f"{ci_verdict.OUTPUT}: ${{{{ steps.scope.outputs.{ci_verdict.OUTPUT} }}}}",
            block,
        )


def _classify_script():
    """The `run: |` body of check.yml's `Classify changed files` step."""
    lines = CHECK_YML.read_text(encoding="utf-8").splitlines()
    start = next(
        i for i, line in enumerate(lines) if "name: Classify changed files" in line
    )
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body = []
    for line in lines[run + 1 :]:
        if line.strip() and not line.startswith(" " * 10):
            break
        body.append(line[10:])
    return "\n".join(body) + "\n"


class ClassifyStepTest(unittest.TestCase):
    """Runs the real classifier step against a scratch git repo."""

    def setUp(self):

        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.step = self.tmp / "step.sh"
        self.step.write_text(_classify_script())
        self._git("init", "-q", "-b", "main")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "guide.md").write_text("x\n")
        (self.repo / "notes.md").write_text("x\n")
        self.base = self._commit("base")

    def _git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _commit(self, msg):
        self._git("add", "-A")
        self._git("commit", "-q", "-m", msg)
        return self._git("rev-parse", "HEAD")

    def _classify(self, head, base=None):
        out = self.tmp / "github_output"
        out.write_text("")
        env = {
            **os.environ,
            "EVENT": "pull_request",
            "BASE_SHA": base or self.base,
            "HEAD_SHA": head,
            "GITHUB_OUTPUT": str(out),
        }
        proc = subprocess.run(
            ["bash", "-e", str(self.step)],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return proc, out.read_text()

    def test_an_unlisted_change_is_out_of_scope(self):
        (self.repo / "notes.md").write_text("y\n")
        proc, out = self._classify(self._commit("notes"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out, "suites=false\n")

    def test_a_rename_out_of_a_listed_path_is_in_scope(self):
        self._git("mv", "docs/guide.md", "guide-moved.md")
        proc, out = self._classify(self._commit("move"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out, "suites=true\n")

    def test_a_non_ascii_name_in_a_listed_path_is_in_scope(self):
        (self.repo / "docs" / "café.md").write_text("x\n")
        proc, out = self._classify(self._commit("accent"))
        self.assertEqual(out, "suites=true\n", proc.stdout)

    def test_file_names_print_with_workflow_commands_stopped(self):
        (self.repo / "::warning::x").write_text("x\n")
        proc, _ = self._classify(self._commit("crafted"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        stdout = proc.stdout.splitlines()
        stop = [
            i for i, line in enumerate(stdout) if line.startswith("::stop-commands::")
        ]
        self.assertEqual(len(stop), 1, proc.stdout)
        token = stdout[stop[0]].split("::")[2]
        self.assertRegex(token, r"^[0-9a-f]{32}$")
        resume = stdout.index(f"::{token}::")
        named = [i for i, line in enumerate(stdout) if "::warning::x" in line]
        self.assertTrue(named)
        self.assertTrue(all(stop[0] < i < resume for i in named))

    def test_a_diff_that_cannot_be_computed_fails_closed(self):
        proc, out = self._classify("0" * 40)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
