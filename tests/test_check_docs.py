"""tools/check_docs.sh validates the AGENTS.md repo-specific part (#4221).

On main the repo part opens with an H1 (`# wow-overseer`) and carries nine
H2 headings instead of the standard six, so check_docs fails. After the
#4221 restructure the repo part has no H1, six H2 headings in order, and a
closing `<!-- repo-specific end -->` marker, so check_docs prints OK.
"""

import pathlib
import subprocess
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


if __name__ == "__main__":
    unittest.main()
