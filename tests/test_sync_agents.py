"""tools/sync_agents.sh must not wipe the repo half of AGENTS.md.

The script accepts a marker by substring, then keeps the repo half only
from a whole line that is exactly `<!-- repo-specific below -->`. A
trailing space or a CR still contains that text, so the substring check
passes and the split keeps nothing. The write would then replace
AGENTS.md with the template alone and exit 0. A dirty marker must leave
the file unchanged and exit nonzero.
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "sync_agents.sh"
MARKER = b"<!-- repo-specific below -->"
REPO_LINE = b"## This repo\nkeep this repo line\n"


class SyncAgentsDirtyMarker(unittest.TestCase):
    def run_sync(self, agents: bytes):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "AGENTS.md").write_bytes(agents)
            bindir = root / "bin"
            bindir.mkdir()
            curl = bindir / "curl"
            curl.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' '# shared template' '<!-- repo-specific below -->'\n",
                encoding="utf-8",
            )
            curl.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
            result = subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            return result, (root / "AGENTS.md").read_bytes()

    def test_exact_marker_keeps_the_repo_half(self):
        agents = b"# old shared\n" + MARKER + b"\n" + REPO_LINE
        result, after = self.run_sync(agents)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"# shared template\n", after)
        self.assertIn(b"keep this repo line\n", after)
        self.assertNotIn(b"# old shared\n", after)

    def test_trailing_space_on_the_marker_leaves_the_file(self):
        agents = b"# old shared\n" + MARKER + b" \n" + REPO_LINE
        result, after = self.run_sync(agents)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("exact", result.stderr)
        self.assertEqual(after, agents)

    def test_cr_on_the_marker_leaves_the_file(self):
        agents = (
            b"# old shared\r\n" + MARKER + b"\r\n" + REPO_LINE.replace(b"\n", b"\r\n")
        )
        result, after = self.run_sync(agents)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("exact", result.stderr)
        self.assertEqual(after, agents)


if __name__ == "__main__":
    unittest.main()
