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


SIX = (
    "This repo",
    "Read this before changing bot behaviour",
    "Build, test, lint",
    "Checks on a pull request",
    "How it ships",
    "How work moves here",
)
BEGIN = "<!-- BEGIN fleet-rules v0.0.0 (managed by Pulumi): replaced. -->\n"
END = "<!-- END fleet-rules -->\n"
BLOCK = "## Fleet rules\n\ntext\n"
REPO_END = "<!-- repo-specific end -->\n"


def headings(*names):
    return "".join(f"## {name}\n\ntext\n\n" for name in names)


class TheGeneratedFleetBlock(unittest.TestCase):
    """The provisioning run puts a block with its own H2 above the repo's text
    and a Pitfalls heading below it; neither is a drifted outline."""

    def check(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "CLAUDE.md").write_text("Read AGENTS.md.\n")
            (root / "AGENTS.md").write_text(
                "# Shared\n\n<!-- repo-specific below -->\n" + body
            )
            return subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=30,
            )

    def test_the_block_and_the_pitfalls_heading_pass(self):
        got = self.check(
            BEGIN + BLOCK + END + headings(*SIX) + REPO_END + headings("Pitfalls")
        )
        self.assertEqual(got.returncode, 0, got.stderr)

    def test_the_six_headings_alone_still_pass(self):
        got = self.check(headings(*SIX) + REPO_END)
        self.assertEqual(got.returncode, 0, got.stderr)

    def test_a_drifted_outline_below_the_block_fails(self):
        outlines = {
            "extra": (*SIX, "Another"),
            "missing": SIX[:-1],
            "order": (SIX[1], SIX[0], *SIX[2:]),
            "pitfalls first": ("Pitfalls", *SIX),
            "pitfalls twice": (*SIX, "Pitfalls", "Pitfalls"),
        }
        for name, outline in outlines.items():
            with self.subTest(outline=name):
                got = self.check(BEGIN + BLOCK + END + headings(*outline) + REPO_END)
                self.assertNotEqual(got.returncode, 0)
                self.assertIn("six expected headings", got.stderr)

    def test_the_blocks_heading_outside_the_markers_fails(self):
        got = self.check(BLOCK + headings(*SIX) + REPO_END)
        self.assertNotEqual(got.returncode, 0)

    def test_a_block_that_never_ends_fails(self):
        got = self.check(BEGIN + BLOCK + headings(*SIX) + REPO_END)
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("six expected headings", got.stderr)


if __name__ == "__main__":
    unittest.main()
