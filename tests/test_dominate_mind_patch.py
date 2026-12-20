"""Patch 0026 keeps a mind-controlled raider out of every target list (#2107).

Lucifron's two Flamewaker Protectors (creature 12119) cast Dominate Mind
(spell 20604; the realm's SmartAI rows for 12119 cast 20604 and 20605). The
pinned mod-playerbots (AC_MODULE_SHA in UPSTREAM-PINS.env) already refuses
a charmed raider for healing (PartyMemberToHeal) and drops one that became
the current target (InvalidTargetValue). The candidate list is the gap:
AttackersValue::IsPossibleTarget feeds the damage, tank and taunt target
values, and has no rule for a charmed player. A charmed raider is hostile to
the bots, so a PvP-flagged one passes every check there.

Patch 0026 adds the rule. This repo carries no fork source in CI, so the
hunk is proven without one, the way the Lucifron patch is: its pre-image is
rebuilt from the hunk's own context, the patch is applied with git apply,
and the applied region must equal a block written here from the ticket, not
read back out of the patch. The check against the pinned fork is opt-in
(PLAYERBOTS_SRC) and also proves the unpatched pin lacks the rule.
"""

import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATCH = (
    ROOT
    / "patches/mod-playerbots/0026-a-mind-controlled-teammate-is-never-an-attack-target.patch"
)
TARGET = "src/Ai/Base/Value/AttackersValue.cpp"

# The rule as the ticket states it: a charmed player on the bot's own team,
# matched by original team so the charm's faction change does not hide it.
EXPECTED_ADDED = [
    "    // A mind-controlled teammate (Dominate Mind from Lucifron's Flamewaker Protectors) turns hostile to the bots for",
    "    // as long as the charm lasts, but it is still a raid member: never an attack or taunt target.",
    "    if (attacker->IsPlayer() && attacker->IsCharmed() &&",
    "        attacker->ToPlayer()->GetTeamId(true) == bot->GetTeamId(true))",
    "        return false;",
    "",
]

# The applied region: the rule sits after the immunity check and before the
# relationship, PvP, unflagged-player and creature checks it must outrank.
EXPECTED_REGION = [
    "        attacker->IsImmunedToDamage(SPELL_SCHOOL_MASK_MAGIC))",
    "        return false;",
    "",
    *EXPECTED_ADDED,
    "    // Relationship checks",
    "    if (attacker->IsFriendlyTo(bot))",
]


def pinned_module_sha():
    for line in (ROOT / "UPSTREAM-PINS.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("AC_MODULE_SHA="):
            return line.split("=", 1)[1].strip()
    raise AssertionError("UPSTREAM-PINS.env carries no AC_MODULE_SHA")


def hunks(text):
    return re.split(r"(?m)^(?=@@ )", text)[1:]


def added_lines(text):
    return [
        line[1:]
        for line in text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def removed_lines(text):
    return [
        line[1:]
        for line in text.splitlines()
        if line.startswith("-") and not line.startswith("---")
    ]


def preimage(text):
    """Filler up to the hunk's start line, then its context and removed lines."""
    found = hunks(text)
    if len(found) != 1:
        raise AssertionError("the patch must be one hunk, found %d" % len(found))
    head, *rest = found[0].splitlines()
    start = int(re.match(r"@@ -(\d+)", head).group(1))
    out = ["// filler"] * (start - 1)
    # git reads a wholly empty hunk line as an empty context line (a copy whose
    # trailing space was stripped, as the realm tree's 0064 is).
    out += [line[1:] for line in rest if line == "" or line.startswith((" ", "-"))]
    return out


def git_apply(tree, check=False):
    cmd = ["git", "apply"] + (["--check"] if check else []) + [str(PATCH)]
    return subprocess.run(cmd, cwd=tree, capture_output=True, text=True)


class DominateMindPatchTest(unittest.TestCase):
    def setUp(self):
        self.text = PATCH.read_text(encoding="utf-8")

    def test_patch_touches_only_the_attackers_value(self):
        files = re.findall(r"^diff --git a/(\S+) b/", self.text, re.M)
        self.assertEqual([TARGET], files)

    def test_patch_adds_exactly_the_rule_and_removes_nothing(self):
        self.assertEqual(EXPECTED_ADDED, added_lines(self.text))
        self.assertEqual([], removed_lines(self.text))

    def test_rule_matches_a_charmed_player_of_the_bots_own_team_by_original_team(self):
        added = "\n".join(added_lines(self.text))
        self.assertIn("attacker->IsPlayer()", added)
        self.assertIn("attacker->IsCharmed()", added)
        self.assertIn("GetTeamId(true) == bot->GetTeamId(true)", added)

    def test_hunk_applies_and_puts_the_rule_ahead_of_the_checks_it_must_outrank(self):
        with tempfile.TemporaryDirectory() as tree:
            target = pathlib.Path(tree, TARGET)
            target.parent.mkdir(parents=True)
            target.write_text("\n".join(preimage(self.text)) + "\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            done = git_apply(tree)
            self.assertEqual(0, done.returncode, done.stderr)
            applied = target.read_text(encoding="utf-8").splitlines()
        self.assertIn(EXPECTED_REGION[0], applied, "the immunity check is gone")
        start = applied.index(EXPECTED_REGION[0])
        self.assertEqual(EXPECTED_REGION, applied[start : start + len(EXPECTED_REGION)])

    def test_hunk_refuses_a_tree_without_the_immunity_check_it_follows(self):
        with tempfile.TemporaryDirectory() as tree:
            target = pathlib.Path(tree, TARGET)
            target.parent.mkdir(parents=True)
            lines = [
                line
                for line in preimage(self.text)
                if "SPELL_SCHOOL_MASK_MAGIC" not in line
            ]
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            self.assertNotEqual(0, git_apply(tree, check=True).returncode)


class DominateMindPinnedSourceTest(unittest.TestCase):
    """Opt-in: PLAYERBOTS_SRC is a checkout of the pinned fork."""

    def setUp(self):
        self.source = os.environ.get("PLAYERBOTS_SRC")
        if not self.source:
            self.skipTest("set PLAYERBOTS_SRC to the pinned fork to run this check")
        head = subprocess.run(
            ["git", "-C", self.source, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        self.assertEqual(pinned_module_sha(), head, "PLAYERBOTS_SRC is not the pin")

    def pinned_file(self, path):
        return subprocess.run(
            ["git", "-C", self.source, "show", "HEAD:" + path],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def test_the_unpatched_pin_has_no_charmed_teammate_rule_in_the_candidate_check(
        self,
    ):
        body = self.pinned_file(TARGET)
        possible = body.split("bool AttackersValue::IsPossibleTarget", 1)[1]
        possible = possible.split("bool AttackersValue::IsValidTarget", 1)[0]
        self.assertNotIn("IsCharmed", possible)

    def test_the_pin_already_refuses_a_charmed_raider_for_healing(self):
        heal = self.pinned_file("src/Ai/Base/Value/PartyMemberToHeal.cpp")
        self.assertIn("!player->IsCharmed()", heal)

    def test_the_patch_applies_to_the_pinned_fork(self):
        with tempfile.TemporaryDirectory() as tree:
            archive = subprocess.run(
                ["git", "-C", self.source, "archive", "HEAD", "src/Ai/Base/Value"],
                capture_output=True,
                check=True,
            ).stdout
            subprocess.run(["tar", "-x", "-C", tree], input=archive, check=True)
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            done = git_apply(tree)
            self.assertEqual(0, done.returncode, done.stderr)
            body = pathlib.Path(tree, TARGET).read_text(encoding="utf-8")
        # On the real pin too, the rule lands between the immunity check and
        # the relationship checks it must outrank.
        self.assertIn("\n".join(EXPECTED_REGION), body)


if __name__ == "__main__":
    unittest.main()
