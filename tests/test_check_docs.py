"""tools/check_docs.sh validates the AGENTS.md repo-specific part (#4221).

On main the repo part opens with an H1 (`# wow-overseer`) and carries nine
H2 headings instead of the standard six, so check_docs fails. After the
#4221 restructure the repo part has no H1, six H2 headings in order, and a
closing `<!-- repo-specific end -->` marker, so check_docs prints OK.
"""

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "check_docs.sh"


class CheckDocsTest(unittest.TestCase):
    def test_script_exists(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT.relative_to(ROOT)}")

    def test_check_docs_passes_on_head(self):
        result = subprocess.run(
            ["bash", str(SCRIPT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"check_docs failed: {result.stdout}{result.stderr}",
        )

    def test_check_docs_fails_on_broken_agents_md(self):
        # An H1 in the repo-specific part must make check_docs fail.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            shutil.copy(ROOT / "CLAUDE.md", tmp_path / "CLAUDE.md")
            (tmp_path / "AGENTS.md").write_text(
                "<!-- repo-specific below -->\n"
                "# bad H1 in repo part\n"
                "## This repo\n"
                "content\n"
                "<!-- repo-specific end -->\n"
            )
            result = subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=tmp_path,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertNotEqual(
                result.returncode,
                0,
                "check_docs should fail on an H1 in the repo-specific part",
            )
            self.assertIn("H1", result.stderr)


if __name__ == "__main__":
    unittest.main()
