"""Strategy trigger tests for Lucifron, Gehennas and Shazzrah (#2107).

Each test compiles the pinned fork's own trigger, value and strategy code
(tests/fixtures/playerbots-pin) with the realm patch's test copy applied, runs
a scenario against the stand-ins in tests/playerbots_cpp/standins.h, and checks
what the bots choose. Each box also runs on the pin alone, where the same
scenario must show the gap the patch closes. See tests/playerbots_pin.py.

A C++ compiler is needed (CXX, else c++). Without one the tests skip locally
and fail in CI.
"""

import os
import pathlib
import re
import tempfile
import unittest

import playerbots_pin as pin

DOMINATE_MIND = [("0026", ["src/Ai/Base/Value/AttackersValue.cpp"])]
GEHENNAS = [
    (
        "0054",
        ["src/Ai/Base/Value/PartyMemberToDispel.cpp", "src/Bot/PlayerbotAI.cpp"],
    )
]
SHAZZRAH = GEHENNAS + [
    (
        "0055",
        [
            "src/Bot/PlayerbotAI.cpp",
            "src/Ai/Raid/MC/MCStrategy.cpp",
            "src/Ai/Raid/MC/MCScripts.cpp",
            "src/Ai/Raid/MC/MCTriggers.h",
            "src/Ai/Raid/MC/MCActions.h",
        ],
    )
]
# The headers MCScripts.cpp includes that the stand-ins cover.
STANDIN_HEADERS = (
    "AiObjectContext.h",
    "AllSpellScript.h",
    "Group.h",
    "ObjectAccessor.h",
    "Playerbots.h",
    "Spell.h",
    "SpellInfo.h",
    "Timer.h",
)


def run(harness, patches, build_units):
    try:
        pin.compiler()
    except pin.NoCompiler as missing:
        if os.environ.get("CI"):
            raise AssertionError(f"CI needs a C++ compiler: {missing}") from missing
        raise unittest.SkipTest(str(missing)) from missing
    with tempfile.TemporaryDirectory() as tmp:
        tree = pin.pinned_tree(tmp, patches)
        units, defines = build_units(tree)
    return pin.compile_and_run(harness, units, defines)


def read(tree, path):
    return (tree / path).read_text(encoding="utf-8")


def dominate_mind_units(tree):
    code = pin.function(
        read(tree, "src/Ai/Base/Value/AttackersValue.cpp"),
        "bool AttackersValue::IsPossibleTarget(",
    ) + pin.function(
        read(tree, "src/Ai/Base/Value/PartyMemberToHeal.cpp"),
        "bool PartyMemberToHeal::Check(",
    )
    return {"under_test.inc": code}, ()


def gehennas_units(tree):
    party = read(tree, "src/Ai/Base/Value/PartyMemberValue.cpp")
    dispel = read(tree, "src/Ai/Base/Value/PartyMemberToDispel.cpp")
    cure = read(tree, "src/Ai/Base/Trigger/CureTriggers.cpp")
    core = read(tree, "src/Bot/PlayerbotAI.cpp")
    code = "".join(
        [
            pin.functions(party, "Unit* PartyMemberValue::FindPartyMember("),
            pin.function(party, "bool PartyMemberValue::Check("),
            pin.class_block(dispel, "PartyMemberToDispelPredicate"),
            pin.function(dispel, "Unit* PartyMemberToDispel::Calculate("),
            pin.function(
                cure, "Value<Unit*>* PartyMemberNeedCureTrigger::GetTargetValue("
            ),
            pin.function(cure, "bool PartyMemberNeedCureTrigger::IsActive("),
            pin.function(core, "inline int strcmpi("),
            pin.functions(core, "bool PlayerbotAI::HasAuraToDispel("),
            pin.function(core, "bool PlayerbotAI::canDispel("),
        ]
    )
    return {"under_test.inc": code}, ()


def gate_mark(patch_text):
    """ShazzrahGateMark as 0055 adds it to MCHelpers.h.

    That hunk sits on MCHelpers.h lines earlier realm patches add, so it does
    not apply to the pin; the struct comes from the patch's added lines.
    """
    added = "\n".join(
        line[1:]
        for line in patch_text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    return re.search(
        r"^struct ShazzrahGateMark\n\{.*?^\};\n", added, re.M | re.S
    ).group(0)


def shazzrah_units(tree):
    code = pin.function(
        read(tree, "src/Ai/Raid/MC/MCStrategy.cpp"),
        "void RaidMcStrategy::InitTriggers(",
    )
    units = {"under_test.inc": None}
    scripts = tree / "src/Ai/Raid/MC/MCScripts.cpp"
    if not scripts.exists():
        units["under_test.inc"] = code
        return units, ()
    code += pin.function(
        read(tree, "src/Bot/PlayerbotAI.cpp"), "bool PlayerbotAI::CastTankTaunt("
    )
    units["under_test.inc"] = code
    units["MCScripts.cpp"] = scripts.read_text(encoding="utf-8")
    for header in STANDIN_HEADERS:
        units[header] = '#include "standins.h"\n'
    mark = gate_mark(pin.patch_path("0055").read_text(encoding="utf-8"))
    units["MCHelpers.h"] = (
        '#pragma once\n#include "standins.h"\nnamespace MoltenCoreHelpers\n{\n'
        + mark
        + "}\n"
    )
    units["MCTriggers.h"] = '#pragma once\n#include "standins.h"\n' + pin.class_block(
        read(tree, "src/Ai/Raid/MC/MCTriggers.h"), "McShazzrahGateTrigger"
    )
    units["MCActions.h"] = '#pragma once\n#include "standins.h"\n' + pin.class_block(
        read(tree, "src/Ai/Raid/MC/MCActions.h"), "McShazzrahRetakeAction"
    )
    return units, ("HAVE_MC_SCRIPTS",)


class DominateMindTriggerTest(unittest.TestCase):
    """Box 1: a Dominate Mind raider is neither attacked, taunted nor healed."""

    @classmethod
    def setUpClass(cls):
        cls.patched = run("dominate_mind.cpp", DOMINATE_MIND, dominate_mind_units)

    def test_a_charmed_raider_is_not_an_attack_or_taunt_candidate(self):
        self.assertEqual("0", self.patched["charmed_attack_by_tank"])

    def test_a_charmed_raider_is_not_a_heal_candidate(self):
        self.assertEqual("0", self.patched["charmed_heal"])

    def test_the_raider_is_a_teammate_again_when_the_charm_ends(self):
        self.assertEqual("0", self.patched["before_attack"])
        self.assertEqual("1", self.patched["before_heal"])
        self.assertEqual("0", self.patched["after_attack"])
        self.assertEqual("1", self.patched["after_heal"])

    def test_the_protector_and_a_charmed_enemy_stay_targets(self):
        self.assertEqual("1", self.patched["protector_attack"])
        self.assertEqual("1", self.patched["charmed_enemy_attack"])

    def test_on_the_pin_alone_the_tank_can_pick_the_charmed_raider(self):
        pinned = run("dominate_mind.cpp", [], dominate_mind_units)
        self.assertEqual("1", pinned["charmed_attack_by_tank"])


class GehennasCurseTriggerTest(unittest.TestCase):
    """Box 3: the party decurse trigger takes Gehennas' Curse before Lucifron's."""

    @classmethod
    def setUpClass(cls):
        cls.patched = run("gehennas_curse.cpp", GEHENNAS, gehennas_units)

    def test_in_molten_core_the_gehennas_cursed_tank_is_decursed_first(self):
        # The party walk reaches healers before tanks: only the priority
        # makes the trigger pass over the healer's Lucifron's Curse.
        self.assertEqual("tank", self.patched["in_molten_core"])

    def test_the_ordinary_choice_stands_without_the_curse_or_outside_molten_core(self):
        self.assertEqual("healer", self.patched["outside_molten_core"])
        self.assertEqual("healer", self.patched["no_gehennas_curse"])
        self.assertEqual("healer", self.patched["gehennas_cursed_dead"])
        self.assertEqual("none", self.patched["no_curse"])

    def test_on_the_pin_alone_the_trigger_decurses_the_healer_first(self):
        pinned = run("gehennas_curse.cpp", [], gehennas_units)
        self.assertEqual("healer", pinned["in_molten_core"])


class ShazzrahGateTriggerTest(unittest.TestCase):
    """Box 2: the main tank re-taunts Shazzrah within 3 seconds of each Gate."""

    @classmethod
    def setUpClass(cls):
        cls.patched = {
            k: int(v)
            for k, v in run("shazzrah_gate.cpp", SHAZZRAH, shazzrah_units).items()
        }

    def assertWithinThreeSeconds(self, delay):
        self.assertGreaterEqual(delay, 0, "no taunt on Shazzrah after the Gate")
        self.assertLessEqual(delay, 3000)

    def test_the_main_tank_taunts_on_the_first_strategy_tick_after_the_gate(self):
        self.assertWithinThreeSeconds(self.patched["gate"])
        self.assertEqual(100, self.patched["gate"])

    def test_each_gate_is_retaken(self):
        self.assertWithinThreeSeconds(self.patched["first_gate"])
        self.assertWithinThreeSeconds(self.patched["second_gate"])

    def test_a_taunt_on_cooldown_is_used_when_ready_inside_the_window(self):
        self.assertEqual(2500, self.patched["taunt_ready_at_2500"])

    def test_the_trigger_lapses_after_three_seconds(self):
        self.assertEqual(-1, self.patched["taunt_ready_at_3500"])

    def test_only_the_main_tank_taunts(self):
        self.assertEqual(-1, self.patched["not_main_tank"])

    def test_on_the_pin_alone_no_taunt_follows_the_gate(self):
        pinned = run("shazzrah_gate.cpp", [], shazzrah_units)
        self.assertEqual("-1", pinned["gate"])


class PinnedFixtureTest(unittest.TestCase):
    """Opt-in: PLAYERBOTS_SRC is a checkout holding the pinned fork commit."""

    def test_the_fixture_matches_the_pinned_fork(self):
        source = os.environ.get("PLAYERBOTS_SRC")
        if not source:
            self.skipTest(
                "set PLAYERBOTS_SRC to a fork checkout to compare the fixture"
            )
        for path, ranges in pin.MANIFEST.items():
            with self.subTest(path=path):
                expected = pin.excerpt(pin.pinned_text(source, path), ranges)
                self.assertEqual(
                    expected, (pin.FIXTURE / path).read_text(encoding="utf-8")
                )

    def test_the_fixture_holds_exactly_the_manifest(self):
        held = {
            p.relative_to(pin.FIXTURE).as_posix()
            for p in pathlib.Path(pin.FIXTURE).rglob("*")
            if p.is_file()
        }
        self.assertEqual(set(pin.MANIFEST), held)


if __name__ == "__main__":
    unittest.main()
