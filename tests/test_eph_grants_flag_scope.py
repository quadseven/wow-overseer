"""The grant flags live only in the ephemeral and rehearsal examples and their guard.

No tracked file outside the ephemeral package, its example configs, the
tests and the docs (so the Dockerfiles, units, env examples and workflows too) may carry the
harness grants line or either variable that carries it (EPH_HARNESS_GRANTS,
REHEARSAL_GRANTS_ENABLED), so a copy of one of those
files cannot enable grants there. The rule itself is
`ephemeral.rehearsal.grant_flag_carriers`; these tests pin it.
"""

import io
import pathlib
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout

from ephemeral import __main__ as cli
from ephemeral import rehearsal

ROOT = pathlib.Path(__file__).resolve().parent.parent
FLAG_TEXT = "grants: enabled"
FLAG_NAME = "EPH_HARNESS_GRANTS"
REHEARSAL_FLAG_NAME = "REHEARSAL_GRANTS_ENABLED"
is_deployment_file = rehearsal.is_deployment_file
carriers = rehearsal.grant_flag_carriers


def tracked_files():
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [p for p in out.split("\0") if p]


def read_file(rel):
    path = ROOT / rel
    if not path.is_file():  # a submodule entry
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


class GrantsFlagScopeTest(unittest.TestCase):
    def test_no_organic_deployment_file_carries_the_grants_line(self):
        files = tracked_files()
        self.assertTrue(
            [f for f in files if is_deployment_file(f)],
            "the scan found no file at all",
        )
        self.assertEqual(carriers(files, read_file), [])

    def test_the_allowed_file_is_the_one_that_carries_it(self):
        text = (ROOT / "data/ephemeral/config.example.env").read_text(encoding="utf-8")
        self.assertIn(FLAG_NAME, text)

    def test_the_rule_names_both_variables_and_the_line(self):
        self.assertEqual(
            set(rehearsal.GRANT_FLAG_MARKERS),
            {FLAG_TEXT, FLAG_NAME, REHEARSAL_FLAG_NAME},
        )

    def test_the_allowed_file_is_the_one_that_carries_the_rehearsal_flag(self):
        text = (ROOT / "data/rehearsal/config.example.env").read_text(encoding="utf-8")
        self.assertIn(REHEARSAL_FLAG_NAME, text)
        self.assertIn(FLAG_TEXT, text)

    def test_the_scan_names_a_unit_file_that_gains_the_line(self):
        files = ["systemd/metric-watcher.service", "data/ephemeral/config.example.env"]
        texts = {
            "systemd/metric-watcher.service": "[Service]\nEnvironment=EPH_HARNESS_GRANTS=grants: enabled\n",
            "data/ephemeral/config.example.env": "EPH_HARNESS_GRANTS=grants: enabled\n",
        }
        self.assertEqual(
            carriers(files, texts.__getitem__), ["systemd/metric-watcher.service"]
        )

    def test_the_scan_names_a_workflow_that_gains_the_variable(self):
        files = [".github/workflows/build.yml"]
        texts = {".github/workflows/build.yml": "env:\n  EPH_HARNESS_GRANTS: x\n"}
        self.assertEqual(
            carriers(files, texts.__getitem__), [".github/workflows/build.yml"]
        )

    def test_the_scan_names_a_unit_file_that_gains_the_rehearsal_variable(self):
        files = ["systemd/metric-watcher.service"]
        texts = {
            "systemd/metric-watcher.service": "[Service]\nEnvironment=REHEARSAL_GRANTS_ENABLED=1\n"
        }
        self.assertEqual(
            carriers(files, texts.__getitem__), ["systemd/metric-watcher.service"]
        )


class GrantsScopeCommandTest(unittest.TestCase):
    """`eph grants-scope` is the entry point that runs the rule on a checkout."""

    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(list(argv))
        return code, buf.getvalue()

    def test_this_checkout_passes(self):
        code, out = self.run_cli("grants-scope", "--root", str(ROOT))
        self.assertEqual(code, 0, out)
        self.assertIn("ok: none of", out)

    def test_a_checkout_whose_unit_gains_the_flag_fails_and_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            unit = pathlib.Path(tmp) / "systemd" / "metric-watcher.service"
            unit.parent.mkdir()
            unit.write_text(
                "[Service]\nEnvironment=REHEARSAL_GRANTS_ENABLED=1\n", encoding="utf-8"
            )
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            code, out = self.run_cli("grants-scope", "--root", tmp)
        self.assertEqual(code, 1)
        self.assertIn("systemd/metric-watcher.service: carries a grant flag", out)


if __name__ == "__main__":
    unittest.main()
