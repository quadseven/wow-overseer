"""docs/DEPENDENCIES.md keeps verified commit provenance and audit scopes (#1858).

Operators and agents read docs/DEPENDENCIES.md before designing new bot
behaviour. These offline tests guard the doc contract: all nine tracked
upstream sources (seven pinned repos plus two fork upstreams) must appear with
full 40-character commit SHAs, vendored pin SHAs must match UPSTREAM-PINS.env,
every source must state explicit Read and Not read scopes, and retired stale
claims must not return.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "DEPENDENCIES.md"
PINS = ROOT / "UPSTREAM-PINS.env"

SHA40_RE = re.compile(r"\b[0-9a-f]{40}\b")

TRACKED_SOURCES = (
    "mod-playerbots/azerothcore-wotlk",
    "quadseven/mod-playerbots",
    "mod-playerbots/mod-playerbots",
    "quadseven/mod-dungeon-clear",
    "jrad7/mod-dungeon-clear",
    "DustinHendrickson/mod-ollama-chat",
    "noisiver/mod-junk-to-gold",
    "NathanHandley/mod-ah-bot-plus",
    "quadseven/mod-overseer",
)


def _parse_upstream_pins(text):
    """Return {owner/repo: 40-char pin sha} parsed from UPSTREAM-PINS.env."""
    env = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip()

    pins = {}
    for key, repo_url in env.items():
        if not key.endswith("_REPO"):
            continue
        sha_key = key.removesuffix("_REPO") + "_SHA"
        if sha_key not in env:
            continue
        match = re.search(r"github\.com/([^/\s]+/[^/\s]+?)(?:\.git)?$", repo_url)
        if match:
            pins[match.group(1)] = env[sha_key]
    return pins


def _section(text, heading):
    """Return the body under a `## <heading>` section."""
    pattern = rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)"
    match = re.search(pattern, text, re.M | re.S)
    if match is None:
        raise AssertionError(f"docs/DEPENDENCIES.md has no '## {heading}' section")
    return match.group(1)


def _module_table_rows(section_text):
    """Parse markdown table rows in `## The modules` keyed by `owner/repo`."""
    rows = {}
    for line in section_text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 5:
            continue
        repo = cells[0].strip("`")
        if "/" in repo and repo != "Repo":
            rows[repo] = cells
    return rows


def _scope_blocks(section_text):
    """Return {owner/repo: block_text} from the audit read scope section."""
    blocks = {}
    current = None
    for line in section_text.splitlines():
        match = re.match(r"^- \*\*`([^`]+)`\*\*:", line)
        if match:
            current = match.group(1)
            blocks[current] = [line]
        elif current is not None:
            blocks[current].append(line)
    return {repo: "\n".join(lines) for repo, lines in blocks.items()}


class DependenciesDocContractTest(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")
        self.pins = _parse_upstream_pins(PINS.read_text(encoding="utf-8"))
        self.table_rows = _module_table_rows(_section(self.text, "The modules"))
        self.scope_blocks = _scope_blocks(
            _section(self.text, "Audit read scope (2026-12-13)")
        )

    def test_all_nine_tracked_sources_in_table_with_40_char_shas(self):
        self.assertEqual(len(TRACKED_SOURCES), 9)
        for repo in TRACKED_SOURCES:
            with self.subTest(repo=repo):
                self.assertIn(repo, self.table_rows)
                cells = self.table_rows[repo]
                pin_or_base_shas = SHA40_RE.findall(cells[2])
                audited_head_shas = SHA40_RE.findall(cells[3])
                self.assertTrue(
                    pin_or_base_shas,
                    f"{repo} missing 40-char pin/base SHA in column 3: {cells[2]!r}",
                )
                self.assertTrue(
                    audited_head_shas,
                    f"{repo} missing 40-char audited HEAD SHA in column 4: {cells[3]!r}",
                )

    def test_vendored_pins_match_upstream_pins_env(self):
        self.assertEqual(len(self.pins), 7)
        for repo, pin_sha in self.pins.items():
            with self.subTest(repo=repo, pin_sha=pin_sha):
                self.assertRegex(pin_sha, r"^[0-9a-f]{40}$")
                self.assertIn(repo, self.table_rows)
                pin_cell = self.table_rows[repo][2]
                self.assertIn(pin_sha, pin_cell)

    def test_explicit_read_and_not_read_scope_for_all_nine_sources(self):
        for repo in TRACKED_SOURCES:
            with self.subTest(repo=repo):
                self.assertIn(repo, self.scope_blocks)
                block = self.scope_blocks[repo]
                self.assertRegex(block, r"(?m)^\s+- Read:\s+\S+")
                self.assertRegex(block, r"(?m)^\s+- Not read:\s+\S+")

    def test_stale_claims_removed_and_2026_audit_updates_present(self):
        lower = self.text.lower()
        for retired in (
            "todo for magmadar's fear",
            "19 raid strategies",
        ):
            with self.subTest(retired=retired):
                self.assertNotIn(retired, lower)

        for expected in (
            "21 raid folders",
            "Aq40",
            "ZG",
            "Tremor Totem",
            "quadseven/prod",
            "Overseer.FamilyMenu.Enable",
            "Overseer.DeathLoopHold",
            "Playerbots.AutoGreaterBlessings",
            "SpellHistory",
            "CategoryWeight",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.text)


if __name__ == "__main__":
    unittest.main()
