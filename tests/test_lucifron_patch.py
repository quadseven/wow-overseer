"""Patch 0025 dispels Lucifron's Impending Doom first in Molten Core (#2107).

The curated Molten Core spell facts in docs/MC-SPELL-FACTS.md and
data/mc-spells.json identify Impending Doom (19702, Magic, a friendly dispel)
and Lucifron's Curse (19703). This inventory is not treated as an exhaustive
list of every Lucifron ability. The pinned mod-playerbots
(AC_MODULE_SHA in UPSTREAM-PINS.env) answers a magic dispel with the first
party member carrying any magic debuff, so the dispel can land elsewhere
while Impending Doom runs. Patch 0025 is this repo's test copy of the
change; whether the realm port into the applied patch series has landed is
tracked in docs/HISTORY.md.

The hunk builds on the Gehennas patch (realm series 0054): its context
lines - the MOLTEN_CORE_MAP and SPELL_GEHENNAS_CURSE constants and the
three-argument PartyMemberToDispelPredicate of the Gehennas branch - are
0054's output, and these tests prove the hunk refuses a tree without them.

CI carries no fork source, so the hunk is proven two ways without one, in
the same shape as the Majordomo patch tests: the pre-image of
PartyMemberToDispel.cpp is rebuilt from the hunk's own context and removed
lines, 0025 is applied with git apply, and the applied region must equal a
hand-worked expected block written from docs/MC-SPELL-FACTS.md and issue
#2107 - not read back out of the patch. The full-series check against the
pinned fork stays opt-in (PLAYERBOTS_SERIES_DIR and PLAYERBOTS_SRC), and it
no longer passes on an arbitrary directory: it names the pinned commit,
requires an ordered series with exactly one matching Lucifron port, and
applies every patch in that series. The check fails when the port is absent
or differs from this copy.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERIES_DIR = ROOT / "patches/mod-playerbots"
PATCH = SERIES_DIR / "0025-lucifron-impending-doom-dispels-first.patch"
TARGET = "src/Ai/Base/Value/PartyMemberToDispel.cpp"
MC_BOSS_SPELLS = json.loads((ROOT / "data/mc-spells.json").read_text(encoding="utf-8"))[
    "boss_spells"
]

# The applied hunk region, hand-worked from docs/MC-SPELL-FACTS.md and issue
# #2107: on map 409 a magic dispel asks for a member carrying aura 19702
# before the generic choice, with the Gehennas curse branch (0054) keeping
# its place. The first window is hunk one's post-image (the constants
# block); the second is hunk two's (the Impending Doom branch above the
# generic tail). One unchanged line between them - the Gehennas branch's own
# `if (Unit* target = ...)` - is read by no hunk and stays outside both.
EXPECTED_CONSTANTS_WINDOW = [
    "",
    "    constexpr uint32 MOLTEN_CORE_MAP = 409;",
    "    constexpr uint32 SPELL_GEHENNAS_CURSE = 19716;",
    "    constexpr uint32 SPELL_LUCIFRON_IMPENDING_DOOM = 19702;",
    "    if (dispelType == DISPEL_CURSE && botAI->GetBot()->GetMapId() == MOLTEN_CORE_MAP)",
    "    {",
    "        PartyMemberToDispelPredicate gehennas(botAI, dispelType, SPELL_GEHENNAS_CURSE);",
]

EXPECTED_DOOM_WINDOW = [
    "            return target;",
    "    }",
    "",
    "    if (dispelType == DISPEL_MAGIC && botAI->GetBot()->GetMapId() == MOLTEN_CORE_MAP)",
    "    {",
    "        PartyMemberToDispelPredicate impendingDoom(botAI, dispelType, SPELL_LUCIFRON_IMPENDING_DOOM);",
    "        if (Unit* target = FindPartyMember(impendingDoom))",
    "            return target;",
    "    }",
    "",
    "    PartyMemberToDispelPredicate predicate(botAI, dispelType);",
    "    return FindPartyMember(predicate);",
    "}",
]

# Every line the patch may add, in file order: the constant in hunk one,
# then the branch in hunk two. Compared with assertEqual, so a renamed
# constant, a reordered branch or an extra line all fail.
EXPECTED_ADDED = EXPECTED_CONSTANTS_WINDOW[3:4] + EXPECTED_DOOM_WINDOW[3:10]


def added_for(text, filename):
    for match in re.finditer(
        r"^diff --git a/(\S+) b/.*?(?=^diff --git |\Z)", text, re.M | re.S
    ):
        if match.group(1).endswith("/" + filename):
            return match.group(0)
    raise AssertionError("patch does not touch " + filename)


def added_lines(block):
    return [
        line[1:]
        for line in block.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def removed_lines(block):
    return [
        line[1:]
        for line in block.splitlines()
        if line.startswith("-") and not line.startswith("---")
    ]


def context_lines(block):
    return [line[1:] for line in block.splitlines() if line.startswith(" ")]


def preimage_lines(block):
    """The pre-image the hunk itself describes: filler up to the first
    hunk, then each hunk's context and removed lines at its recorded
    offset, filler between hunks. Only the hunk regions carry real
    content; git apply reads no other line of this tree."""
    out = []
    for hunk in re.split(r"(?m)^(?=@@ )", block)[1:]:
        head, *rest = hunk.splitlines()
        start = int(re.match(r"@@ -(\d+)", head).group(1))
        while len(out) < start - 1:
            out.append("// filler")
        for line in rest:
            if line.startswith((" ", "-")):
                out.append(line[1:])
            elif line == "":
                out.append("")
    return out


def git_apply(tree, patch, check=False):
    cmd = ["git", "apply"] + (["--check"] if check else []) + [str(patch)]
    return subprocess.run(cmd, cwd=tree, capture_output=True, text=True)


def pinned_module_sha():
    for line in (ROOT / "UPSTREAM-PINS.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("AC_MODULE_SHA="):
            return line.split("=", 1)[1].strip()
    raise AssertionError("UPSTREAM-PINS.env carries no AC_MODULE_SHA")


class LucifronImpendingDoomPatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = PATCH.read_text(encoding="utf-8")
        cls.block = added_for(cls.text, "PartyMemberToDispel.cpp")

    def setUp(self):
        self.assertTrue(PATCH.is_file(), "Lucifron patch 0025 is missing")

    def test_patch_touches_only_the_party_member_to_dispel_value(self):
        files = re.findall(r"^diff --git a/(\S+) b/", self.text, re.M)
        self.assertEqual([TARGET], files)

    def test_patch_adds_exactly_the_expected_lines(self):
        self.assertEqual(EXPECTED_ADDED, added_lines(self.block))
        self.assertEqual([], removed_lines(self.block))

    def test_impending_doom_is_matched_by_its_spell_id_on_molten_core_magic_dispels(
        self,
    ):
        added = "\n".join(added_lines(self.block))
        self.assertIn("constexpr uint32 SPELL_LUCIFRON_IMPENDING_DOOM = 19702;", added)
        # MOLTEN_CORE_MAP is declared by the Gehennas hunk (context), so read the whole block.
        self.assertIn("constexpr uint32 MOLTEN_CORE_MAP = 409;", self.block)
        self.assertIn(
            "if (dispelType == DISPEL_MAGIC && botAI->GetBot()->GetMapId() == MOLTEN_CORE_MAP)",
            added,
        )
        self.assertIn(
            "PartyMemberToDispelPredicate impendingDoom(botAI, dispelType, SPELL_LUCIFRON_IMPENDING_DOOM);",
            added,
        )
        self.assertEqual(
            {"dispel": 1, "name": "Impending Doom"}, MC_BOSS_SPELLS["19702"]
        )
        self.assertEqual(
            {"dispel": 2, "name": "Gehennas' Curse"}, MC_BOSS_SPELLS["19716"]
        )

    def test_gehennas_branch_keeps_its_place_and_the_patch_removes_nothing(self):
        # The branch is context, never added or removed: an empty removal
        # list plus the branch present in the context lines is what "left
        # as it was" means for this hunk.
        self.assertEqual([], removed_lines(self.block))
        context = "\n".join(context_lines(self.block))
        self.assertIn("DISPEL_CURSE", context)
        self.assertIn("constexpr uint32 SPELL_GEHENNAS_CURSE = 19716;", context)
        self.assertIn("PartyMemberToDispelPredicate gehennas(", context)

    def test_hunk_applies_to_0054s_output_and_yields_the_expected_region(self):
        block = self.block
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            path = tree / TARGET
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(preimage_lines(block)) + "\n", encoding="utf-8")
            result = git_apply(tree, PATCH)
            self.assertEqual(0, result.returncode, result.stderr)
            applied = path.read_text(encoding="utf-8").splitlines()
            for expected in (EXPECTED_CONSTANTS_WINDOW, EXPECTED_DOOM_WINDOW):
                self.assertTrue(
                    any(
                        applied[start : start + len(expected)] == expected
                        for start in range(len(applied))
                    ),
                    "applied source does not contain the expected window: "
                    + repr(expected),
                )

    def test_hunk_refuses_a_tree_without_the_gehennas_lines(self):
        lines = preimage_lines(self.block)
        # 0054's additions in the pre-image: the two constants and the whole
        # curse branch (lines 37-45). Blank them at the same offsets so the
        # hunk's context cannot match at any offset.
        for index in range(36, 45):
            lines[index] = "// the tree carries no Gehennas patch line here"
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            path = tree / TARGET
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.assertNotEqual(0, git_apply(tree, PATCH, check=True).returncode)


class LucifronSeriesAppliesTest(unittest.TestCase):
    """Opt-in: needs a checkout of the pinned fork and the realm series."""

    @classmethod
    def setUpClass(cls):
        cls.series = os.environ.get("PLAYERBOTS_SERIES_DIR")
        cls.source = os.environ.get("PLAYERBOTS_SRC")

    def test_series_applies_to_the_pinned_source_when_available(self):
        if not self.series or not self.source:
            self.skipTest(
                "set PLAYERBOTS_SERIES_DIR and PLAYERBOTS_SRC to run the apply check"
            )
        pinned = subprocess.run(
            ["git", "-C", self.source, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        self.assertEqual(
            pinned_module_sha(),
            pinned,
            "PLAYERBOTS_SRC must be the pinned fork checkout "
            + pinned_module_sha()
            + " (UPSTREAM-PINS.env AC_MODULE_SHA), got "
            + pinned,
        )
        patches = sorted(
            name for name in os.listdir(self.series) if name.endswith(".patch")
        )
        self.assertTrue(patches, "the realm patch series is empty")
        self.assertTrue(
            all(re.match(r"\d{4}-", name) for name in patches),
            "every realm patch name must start with its NNNN number",
        )
        numbers = [int(name[:4]) for name in patches]
        self.assertTrue(
            all(a <= b for a, b in zip(numbers, numbers[1:], strict=False)),
            "the realm series must be applied in ascending patch order",
        )
        expected_added = added_lines(
            added_for(PATCH.read_text(encoding="utf-8"), "PartyMemberToDispel.cpp")
        )
        lucifron = []
        for name in patches:
            realm_text = (pathlib.Path(self.series) / name).read_text(encoding="utf-8")
            try:
                realm_block = added_for(realm_text, "PartyMemberToDispel.cpp")
            except AssertionError:
                continue
            if any(
                "SPELL_LUCIFRON_IMPENDING_DOOM" in line
                for line in added_lines(realm_block)
            ):
                lucifron.append((name, realm_block))
        self.assertEqual(
            1,
            len(lucifron),
            "the realm series must contain exactly one Lucifron port matching "
            "the behavior under test",
        )
        _, realm_block = lucifron[0]
        self.assertEqual([], removed_lines(realm_block))
        self.assertEqual(
            expected_added,
            added_lines(realm_block),
            "the realm Lucifron patch and this test copy disagree; the applied "
            "one wins, so make this copy match the realm patch",
        )
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp) / "fork"
            shutil.copytree(self.source, tree)
            for name in patches:
                result = git_apply(tree, pathlib.Path(self.series) / name)
                self.assertEqual(0, result.returncode, name + ": " + result.stderr)
            applied = (tree / TARGET).read_text(encoding="utf-8")
            self.assertIn("SPELL_LUCIFRON_IMPENDING_DOOM = 19702", applied)
            self.assertIn(
                "PartyMemberToDispelPredicate predicate(botAI, dispelType);", applied
            )
            self.assertLess(
                applied.index("SPELL_LUCIFRON_IMPENDING_DOOM = 19702"),
                applied.index(
                    "PartyMemberToDispelPredicate predicate(botAI, dispelType);"
                ),
                "the Impending Doom branch must sit above the generic magic choice",
            )


if __name__ == "__main__":
    unittest.main()
