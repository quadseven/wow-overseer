"""Patch 0025 dispels Lucifron's Impending Doom first in Molten Core (#2107).

Lucifron's Molten Core debuffs, per docs/MC-SPELL-FACTS.md, are Impending
Doom (19702, Magic) and Lucifron's Curse (19703, Curse). The patch is the
test copy of the realm patch ported to quadseven/infra. These tests pin the
dispel branch's text and its order. The C++ trigger test needs the fork
build, which CI does not have, so the apply check is opt-in: it runs only
when PLAYERBOTS_SERIES_DIR names a directory holding the full realm
mod-playerbots series and PLAYERBOTS_SRC names the pinned checkout.
"""

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATCH = ROOT / "patches/mod-playerbots/0025-lucifron-impending-doom-dispels-first.patch"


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


class LucifronImpendingDoomPatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = PATCH.read_text(encoding="utf-8") if PATCH.exists() else ""

    def setUp(self):
        self.assertTrue(PATCH.is_file(), "Lucifron patch 0025 is missing")

    def test_patch_touches_only_the_party_member_to_dispel_value(self):
        files = re.findall(r"^diff --git a/(\S+) b/", self.text, re.M)
        self.assertEqual(["src/Ai/Base/Value/PartyMemberToDispel.cpp"], files)

    def test_impending_doom_is_matched_by_its_spell_id_on_molten_core_magic_dispels(
        self,
    ):
        block = added_for(self.text, "PartyMemberToDispel.cpp")
        added = "\n".join(added_lines(block))
        self.assertIn("constexpr uint32 SPELL_LUCIFRON_IMPENDING_DOOM = 19702;", added)
        # MOLTEN_CORE_MAP is declared by the Gehennas hunk (context), so read the whole block.
        self.assertIn("constexpr uint32 MOLTEN_CORE_MAP = 409;", block)
        self.assertIn(
            "if (dispelType == DISPEL_MAGIC && botAI->GetBot()->GetMapId() == MOLTEN_CORE_MAP)",
            added,
        )
        self.assertIn(
            "PartyMemberToDispelPredicate impendingDoom(botAI, dispelType, SPELL_LUCIFRON_IMPENDING_DOOM);",
            added,
        )

    def test_impending_doom_is_preferred_before_the_generic_magic_choice(self):
        block = added_for(self.text, "PartyMemberToDispel.cpp")
        added = "\n".join(added_lines(block))
        self.assertIn("if (Unit* target = FindPartyMember(impendingDoom))", added)
        self.assertIn("return target;", added)
        # The generic predicate is a context line, so the order is read from the
        # hunk's post-image: the Impending Doom block sits above it.
        post = "\n".join(
            line[1:]
            for line in block.splitlines()
            if line.startswith(("+", " ")) and not line.startswith(("+++", "---"))
        )
        self.assertLess(
            post.index("impendingDoom(botAI"),
            post.index("PartyMemberToDispelPredicate predicate(botAI, dispelType);"),
        )

    def test_gehennas_curse_branch_is_left_as_it_was(self):
        block = added_for(self.text, "PartyMemberToDispel.cpp")
        added = "\n".join(added_lines(block))
        self.assertNotIn("SPELL_GEHENNAS_CURSE", added)
        self.assertNotIn("DISPEL_CURSE", added)

    def test_series_applies_to_the_pinned_source_when_available(self):
        series = os.environ.get("PLAYERBOTS_SERIES_DIR")
        source = os.environ.get("PLAYERBOTS_SRC")
        if not series or not source:
            self.skipTest(
                "set PLAYERBOTS_SERIES_DIR and PLAYERBOTS_SRC to run the apply check"
            )
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp) / "fork"
            shutil.copytree(source, tree)
            for name in sorted(os.listdir(series)):
                if not name.endswith(".patch"):
                    continue
                result = subprocess.run(
                    [
                        "git",
                        "apply",
                        "--whitespace=error",
                        str(pathlib.Path(series) / name),
                    ],
                    cwd=tree,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, result.returncode, name + ": " + result.stderr)


if __name__ == "__main__":
    unittest.main()
