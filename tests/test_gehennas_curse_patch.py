"""Realm patch 0054: a curse dispel in Molten Core takes Gehennas' Curse first (#2107).

patches/mod-playerbots/0054 is a byte-identical copy of the realm tree's patch
of the same name; the realm applies its own, so these tests also fail when the
copy drifts from it (opt-in, PLAYERBOTS_SERIES_DIR). CI carries no fork source,
so the trigger is proven without one: the hunk is applied with git apply to a
pre-image rebuilt from its own context, and the applied Calculate() must equal
a block written here from the ticket and docs/MC-SPELL-FACTS.md, not read back
out of the patch. The aura id and dispel type come from data/mc-spells.json.
"""

import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERIES = ROOT / "patches/mod-playerbots"
PATCH = SERIES / "0054-gehennas-curse-takes-priority.patch"
TARGET = "src/Ai/Base/Value/PartyMemberToDispel.cpp"
BOSS_SPELLS = json.loads((ROOT / "data/mc-spells.json").read_text(encoding="utf-8"))[
    "boss_spells"
]
DISPEL_CURSE = 2

# The applied Calculate(): on map 409 a curse dispel asks for a member carrying
# Gehennas' Curse before the generic choice, which is the fallback.
EXPECTED_CALCULATE = [
    "Unit* PartyMemberToDispel::Calculate()",
    "{",
    "    uint32 dispelType = atoi(qualifier.c_str());",
    "",
    "    constexpr uint32 MOLTEN_CORE_MAP = 409;",
    "    constexpr uint32 SPELL_GEHENNAS_CURSE = 19716;",
    "    if (dispelType == DISPEL_CURSE && botAI->GetBot()->GetMapId() == MOLTEN_CORE_MAP)",
    "    {",
    "        PartyMemberToDispelPredicate gehennas(botAI, dispelType, SPELL_GEHENNAS_CURSE);",
    "        if (Unit* target = FindPartyMember(gehennas))",
    "            return target;",
    "    }",
    "",
    "    PartyMemberToDispelPredicate predicate(botAI, dispelType);",
    "    return FindPartyMember(predicate);",
    "}",
]


def file_block(text, filename):
    for match in re.finditer(
        r"^diff --git a/(\S+) b/.*?(?=^diff --git |\Z)", text, re.M | re.S
    ):
        if match.group(1).endswith("/" + filename):
            return match.group(0)
    raise AssertionError("patch does not touch " + filename)


def preimage(block):
    out = []
    for hunk in re.split(r"(?m)^(?=@@ )", block)[1:]:
        head, *rest = hunk.splitlines()
        start = int(re.match(r"@@ -(\d+)", head).group(1))
        while len(out) < start - 1:
            out.append("// filler")
        out += [line[1:] if line else "" for line in rest if line[:1] in (" ", "-", "")]
    return out


class GehennasCursePatchTest(unittest.TestCase):
    def setUp(self):
        self.text = PATCH.read_text(encoding="utf-8")

    def test_the_curse_id_is_gehennas_curse_and_a_curse_dispel_in_the_data(self):
        self.assertEqual("Gehennas' Curse", BOSS_SPELLS["19716"]["name"])
        self.assertEqual(DISPEL_CURSE, BOSS_SPELLS["19716"]["dispel"])

    def test_patch_touches_the_dispel_value_and_the_aura_filter_only(self):
        files = re.findall(r"^diff --git a/(\S+) b/", self.text, re.M)
        self.assertEqual(
            [
                TARGET,
                "src/Bot/PlayerbotAI.cpp",
                "src/Bot/PlayerbotAI.h",
            ],
            files,
        )

    def test_applied_calculate_prefers_gehennas_curse_on_map_409_curse_dispels(self):
        block = file_block(self.text, "PartyMemberToDispel.cpp")
        # The hunks cover the predicate and Calculate(); the pre-image places
        # Calculate() where the pinned file has it, so build it from the hunk
        # that holds the function and apply the whole block to it.
        with tempfile.TemporaryDirectory() as tree:
            target = pathlib.Path(tree, TARGET)
            target.parent.mkdir(parents=True)
            target.write_text("\n".join(preimage(block)) + "\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            done = subprocess.run(
                ["git", "apply", str(PATCH), "--include", TARGET],
                cwd=tree,
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, done.returncode, done.stderr)
            applied = target.read_text(encoding="utf-8").splitlines()
        start = applied.index(EXPECTED_CALCULATE[0])
        self.assertEqual(
            EXPECTED_CALCULATE, applied[start : start + len(EXPECTED_CALCULATE)]
        )

    def test_the_aura_filter_is_optional_so_every_other_caller_is_unchanged(self):
        self.assertIn("return HasAuraToDispel(target, dispelType, 0);", self.text)
        self.assertIn(
            "if (!spellInfo || (requiredSpellId && spellInfo->Id != requiredSpellId))",
            self.text,
        )


class GehennasCurseRealmCopyTest(unittest.TestCase):
    def test_the_copy_is_byte_identical_to_the_realm_patch(self):
        series = os.environ.get("PLAYERBOTS_SERIES_DIR")
        if not series:
            self.skipTest("set PLAYERBOTS_SERIES_DIR to the realm patch tree")
        realm = pathlib.Path(series) / PATCH.name
        self.assertTrue(realm.exists(), "the realm tree has no patch " + PATCH.name)
        self.assertEqual(realm.read_bytes(), PATCH.read_bytes())


if __name__ == "__main__":
    unittest.main()
