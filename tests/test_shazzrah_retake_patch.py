"""Patch 0024 re-takes Shazzrah after a Gate changes its victim (#2107).

The patch is vendored for the realm patch series, which is built elsewhere.
These tests pin the main-tank trigger and the action's boss-targeting order.
The fork check is opt-in: it runs only when PLAYERBOTS_SRC names the pinned
playerbot checkout, and no CI job sets it, so in CI it skips. Run it by hand
to prove the complete series applies to the pinned source.
"""

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERIES_DIR = ROOT / "patches/mod-playerbots"
PATCH = SERIES_DIR / "0024-shazzrah-main-tank-retakes-threat-after-gate.patch"
SERIES = (
    "0004-loot-needs-a-free-bag-slot.patch",
    "0005-wander-npc-can-be-aimed.patch",
    "0016-a-mage-only-conjures-food-at-a-usable-rank.patch",
    "0017-casters-hold-on-a-majordomo-add-with-magic-reflection.patch",
    "0018-melee-step-off-a-majordomo-add-with-damage-shield.patch",
    "0019-majordomo-healers-are-the-first-target-elites-after.patch",
    "0020-the-tank-retakes-the-majordomo-adds-it-held-after-teleport-target.patch",
    "0021-majordomo-add-holds-also-apply-to-area-target-selection.patch",
    "0022-sulfuron-priests-first-interrupts-and-a-bomb-follower.patch",
    "0023-prune-guild-ads-from-ai-playerbot-texts.patch",
    PATCH.name,
)


def added_for(text, filename):
    for match in re.finditer(
        r"^diff --git a/(\S+) b/.*?(?=^diff --git |\Z)", text, re.M | re.S
    ):
        if match.group(1).endswith("/" + filename):
            return " ".join(
                " ".join(
                    line[1:]
                    for line in match.group(0).splitlines()
                    if line.startswith("+") and not line.startswith("+++")
                ).split()
            )
    raise AssertionError("patch does not touch " + filename)


class ShazzrahRetakePatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = PATCH.read_text(encoding="utf-8") if PATCH.exists() else ""
        cls.strategy = added_for(cls.text, "MCStrategy.cpp") if cls.text else ""
        cls.trigger = added_for(cls.text, "MCTriggers.cpp") if cls.text else ""
        cls.action = added_for(cls.text, "MCActions.cpp") if cls.text else ""
        cls.trigger_context = (
            added_for(cls.text, "MCTriggerContext.h") if cls.text else ""
        )
        cls.action_context = (
            added_for(cls.text, "MCActionContext.h") if cls.text else ""
        )

    def test_patch_is_numbered_after_the_existing_series_and_ascii(self):
        self.assertTrue(PATCH.is_file(), "Shazzrah patch is missing")
        self.assertTrue(PATCH.name.startswith("0024-"))
        self.text.encode("ascii")

    def test_main_tank_trigger_requires_shazzrah_to_be_attacking_someone_else(self):
        self.assertIn("bool McShazzrahRetakeThreatTrigger::IsActive()", self.trigger)
        self.assertIn(
            "if (!PlayerbotAI::IsMainTank(bot) || !bot->IsAlive()) return false;",
            self.trigger,
        )
        self.assertIn('AI_VALUE2(Unit*, "find target", "shazzrah")', self.trigger)
        self.assertIn(
            "boss && boss->IsAlive() && boss->IsInCombat() && boss->GetVictim() && "
            "boss->GetVictim() != bot",
            self.trigger,
        )

    def test_strategy_wires_only_the_main_tank_retake_action(self):
        self.assertIn(
            'new TriggerNode("mc shazzrah retake threat", '
            '{ NextAction("mc shazzrah retake threat", ACTION_RAID) }));',
            self.strategy,
        )
        self.assertIn(
            'creators["mc shazzrah retake threat"] = '
            "&RaidMcTriggerContext::shazzrah_retake_threat;",
            self.trigger_context,
        )
        self.assertIn(
            'creators["mc shazzrah retake threat"] = '
            "&RaidMcActionContext::shazzrah_retake_threat;",
            self.action_context,
        )

    def test_action_selects_shazzrah_before_using_the_class_taunt(self):
        self.assertIn(
            "bool McShazzrahRetakeThreatAction::Execute(Event event)", self.action
        )
        self.assertIn('AI_VALUE2(Unit*, "find target", "shazzrah")', self.action)
        self.assertIn("if (bot->GetVictim() != boss) return Attack(boss);", self.action)
        self.assertIn(
            'botAI->DoSpecificAction("taunt spell", event, true)', self.action
        )
        # Retarget comes before the taunt: the taunt only runs on a tick where
        # the tank already has Shazzrah as its victim.
        self.assertLess(
            self.action.index("return Attack(boss);"),
            self.action.index('DoSpecificAction("taunt spell"'),
        )

    def test_patch_touches_only_molten_core_strategy_files(self):
        files = re.findall(r"^diff --git a/(\S+) b/", self.text, re.M)
        self.assertEqual(
            [
                "src/Ai/Raid/MC/MCActionContext.h",
                "src/Ai/Raid/MC/MCActions.cpp",
                "src/Ai/Raid/MC/MCActions.h",
                "src/Ai/Raid/MC/MCStrategy.cpp",
                "src/Ai/Raid/MC/MCTriggerContext.h",
                "src/Ai/Raid/MC/MCTriggers.cpp",
                "src/Ai/Raid/MC/MCTriggers.h",
            ],
            files,
        )

    def test_series_applies_to_the_pinned_source_when_available(self):
        source = os.environ.get("PLAYERBOTS_SRC")
        if not source:
            self.skipTest("set PLAYERBOTS_SRC to the pinned playerbot checkout")
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp) / "fork"
            shutil.copytree(source, tree)
            for name in SERIES:
                result = subprocess.run(
                    ["git", "apply", str(SERIES_DIR / name)],
                    cwd=tree,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, result.returncode, name + ": " + result.stderr)


if __name__ == "__main__":
    unittest.main()
