"""Realm patch 0055: the main tank retakes Shazzrah within 3 seconds of a Gate (#2107).

patches/mod-playerbots/0055 is a byte-identical copy of the realm tree's patch
of the same name (it replaces the retired source patch 0024, #4217). The retake
is a strategy trigger, and no fork build runs in CI, so the trigger is proven
from the patch text and a small model of its window:

- the Gate listener records the cast and never casts from the spell callback;
- the trigger is live only for the main tank, only for GATE_WINDOW_MS (3000)
  after the recorded Gate, and only while Shazzrah's victim is someone else;
- the retake action goes through the ordinary taunt checks and clears the mark;
- the trigger is queued ahead of the ranged-move trigger in the strategy.

The Gate spell id (23139) is the realm patch's own value: the repo's spell data
lists only Shazzrah's Curse (19713), so this test pins the id and the realm
patch is the authority for it. The opt-in checks (PLAYERBOTS_SERIES_DIR) prove
the copy matches the realm patch.
"""

import os
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATCH = ROOT / "patches/mod-playerbots/0055-shazzrah-gate-taunt.patch"
WITHIN_SECONDS = 3


def added_by_file(text):
    out = {}
    for match in re.finditer(
        r"^diff --git a/(\S+) b/.*?(?=^diff --git |\Z)", text, re.M | re.S
    ):
        out[match.group(1)] = "\n".join(
            line[1:]
            for line in match.group(0).splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
    return out


def constant(source, name):
    return int(re.search(r"constexpr uint32 " + name + r" = (\d+);", source).group(1))


def gate_window_open(window_ms, cast_at_ms, now_ms):
    """The trigger's window test: closed once now is more than the window past the cast."""
    return now_ms - cast_at_ms <= window_ms


class ShazzrahGatePatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = PATCH.read_text(encoding="utf-8")
        cls.added = added_by_file(cls.text)
        cls.scripts = cls.added["src/Ai/Raid/MC/MCScripts.cpp"]

    def test_the_window_is_three_seconds(self):
        window = constant(self.scripts, "GATE_WINDOW_MS")
        self.assertEqual(WITHIN_SECONDS * 1000, window)

    def test_the_window_logic_retakes_within_three_seconds_and_not_after(self):
        window = constant(self.scripts, "GATE_WINDOW_MS")
        self.assertIn(
            "getMSTimeDiff(mark.castAt, getMSTime()) > GATE_WINDOW_MS", self.scripts
        )
        for elapsed, live in ((0, True), (1500, True), (3000, True), (3001, False)):
            with self.subTest(elapsed_ms=elapsed):
                self.assertEqual(
                    live, gate_window_open(window, 10_000, 10_000 + elapsed)
                )

    def test_the_gate_is_the_boss_spell_on_the_molten_core_map(self):
        self.assertEqual(23139, constant(self.scripts, "SPELL_SHAZZRAH_GATE"))
        self.assertEqual(12264, constant(self.scripts, "NPC_SHAZZRAH"))
        self.assertEqual(409, constant(self.scripts, "MOLTEN_CORE_MAP"))
        self.assertIn("spellInfo->Id != SPELL_SHAZZRAH_GATE", self.scripts)
        self.assertIn("boss->GetEntry() != NPC_SHAZZRAH", self.scripts)

    def test_the_trigger_is_live_only_for_the_main_tank_in_combat(self):
        target = self.scripts.split("Unit* ShazzrahGateTarget", 1)[1].split(
            "class ", 1
        )[0]
        for needle in (
            "tank->GetMapId() != MOLTEN_CORE_MAP",
            "!tank->IsInCombat()",
            "!PlayerbotAI::IsMainTank(tank)",
            "group->GetGUID() != mark.groupGuid",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, target)

    def test_the_trigger_is_quiet_once_the_tank_already_holds_shazzrah(self):
        self.assertIn("if (victim == tank)", self.scripts)
        self.assertIn("GateMemory(botAI)->Set({});", self.scripts)
        self.assertIn("return victim ? boss : nullptr;", self.scripts)

    def test_the_listener_records_the_gate_and_never_casts_from_the_callback(self):
        listener = self.scripts.split("class ShazzrahGateListener", 1)[1].split(
            "bool McShazzrahGateTrigger", 1
        )[0]
        self.assertIn(
            "GateMemory(botAI)->Set({boss->GetGUID(), group->GetGUID(), getMSTime()});",
            listener,
        )
        self.assertNotIn("CastTankTaunt", listener)
        self.assertNotIn("CastSpell", listener)

    def test_the_retake_reuses_the_class_taunts_and_their_cooldown_checks(self):
        action = self.scripts.split("bool McShazzrahRetakeAction::Execute", 1)[1]
        self.assertIn("botAI->CastTankTaunt(boss)", action)
        cast = self.added["src/Bot/PlayerbotAI.cpp"]
        for taunt in ('"dark command"', '"growl"', '"hand of reckoning"', '"taunt"'):
            self.assertIn(taunt, cast)
        self.assertIn("CanCastSpell(taunt, target) && CastSpell(taunt, target)", cast)

    def test_the_retake_is_queued_ahead_of_the_ranged_move_trigger(self):
        strategy = self.text.split("src/Ai/Raid/MC/MCStrategy.cpp", 1)[1].split(
            "diff --git", 1
        )[0]
        gate = strategy.find('new TriggerNode("mc shazzrah gate"')
        ranged = strategy.find('new TriggerNode("mc shazzrah ranged"')
        self.assertNotEqual(-1, gate, "the gate trigger is not registered")
        self.assertNotEqual(-1, ranged, "the ranged-move trigger is not registered")
        self.assertLess(gate, ranged)
        self.assertIn('NextAction("mc shazzrah retake", ACTION_RAID)', strategy)

    def test_the_trigger_action_value_and_script_are_registered(self):
        added = self.added
        self.assertIn('"mc shazzrah gate"', added["src/Ai/Raid/MC/MCTriggerContext.h"])
        self.assertIn('"mc shazzrah retake"', added["src/Ai/Raid/MC/MCActionContext.h"])
        self.assertIn('"shazzrah gate"', added["src/Ai/Base/ValueContext.h"])
        self.assertIn(
            "AddSC_MoltenCoreBotScripts();", added["src/Script/Playerbots.cpp"]
        )


class ShazzrahGateRealmCopyTest(unittest.TestCase):
    def test_the_copy_is_byte_identical_to_the_realm_patch(self):
        series = os.environ.get("PLAYERBOTS_SERIES_DIR")
        if not series:
            self.skipTest("set PLAYERBOTS_SERIES_DIR to the realm patch tree")
        realm = pathlib.Path(series) / PATCH.name
        self.assertTrue(realm.exists(), "the realm tree has no patch " + PATCH.name)
        self.assertEqual(realm.read_bytes(), PATCH.read_bytes())


if __name__ == "__main__":
    unittest.main()
