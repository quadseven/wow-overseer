"""The pinned module's idle destination chooser carries the avoided zones.

The native half of the avoided-zone contract does not live in this repo: it
ships with the overseer module pin. The module loads the bridge's
`death_avoid_zones` memo into NewRpgInfo::avoidedZones, and a playerbots
patch vendored under the pin makes the idle destination chooser honor that
set - the grind and camp pickers refuse a destination whose zone the set
refuses, in both passes, so the death-memory fallback can never walk a
looper back into its death zone, and a bot already inside loses the wander
statuses so the module's own escape (hearth or level walk) owns the exit.

That work merged into the pin as "Route native idle RPG around death-loop
zones", and this repo's suite never ran it: a pin bump that dropped the
patch or the loader would have gone green here. This file is the witness,
over the vendored text, of the seams the ticket names:

  * the chooser refuses refused-zone destinations until the memo expires -
    the memo refresh drops the set when the row lapses;
  * a level gain clears it on the bridge side (deathavoid.plan drops the
    zones once the deaths clear - tests/test_deathavoid.py holds that),
    and the module then writes the empty set over the old one;
  * a looper standing inside gets a safe exit, not a quieter grind.

The behavioral proof of the selector itself is the pin's own replay test
(mod-overseer/tests/replay_death_avoid.py), which compiles the real
SelectRandomGrindPos before and after the patch and replays the scenarios:
inside exits before grinding, outside does not re-enter on the fallback,
and no safe spot means no destination in the refused zone. What this file
pins is that the seams the replay assumes - the patch applied, the memo
read, the set written - are still wired on the checked-out pin.
"""

import unittest

import modsource
from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import deathavoid

PATCH = (
    modsource.SUBMODULE
    / "patches"
    / "mod-playerbots"
    / "0031-idle-rpg-avoids-death-loop-zones.patch"
)
MODULE = modsource.MODULE


def added_lines(patch_text):
    """The patch's post-image, whitespace-normalized to one line."""
    lines = []
    for line in patch_text.splitlines():
        if line.startswith("+++") or not line.startswith("+"):
            continue
        lines.append(line[1:])
    return " ".join(" ".join(lines).split())


def module_text():
    text = modsource.read(MODULE)
    return " ".join(text.split())


class ThePinCarriesTheChooserContract(unittest.TestCase):
    def setUp(self):
        modsource.require()
        self.assertTrue(
            modsource.exists(PATCH),
            "the pin no longer carries the death-loop zone patch - the "
            "native destination chooser cannot honor the bridge's memo",
        )
        self.added = added_lines(modsource.read(PATCH))

    def test_the_grind_and_camp_selectors_reject_refused_zone_destinations(
        self,
    ):
        """A destination whose computed zone the refused set contains is
        skipped, and the check runs in BOTH passes - the second pass is the
        death-memory fallback, so the refusal is never what gets relaxed."""
        # The chooser reads a planner-supplied set, empty for ordinary bots.
        self.assertIn(
            "bool AllowsZone(uint32 zoneId) const "
            "{ return avoidedZones.count(zoneId) == 0; }",
            self.added,
        )
        # The same-zone pass is skipped outright when the bot stands inside
        # a refused zone: staying in zone is precisely what it must not do.
        self.assertIn(
            "bool const sameZoneOnly = !inCity && pass == 0 && "
            "(!info || info->AllowsZone(bot->GetZoneId()));",
            self.added,
        )
        # Outside that pass, the zone check still runs whenever the set is
        # non-empty - so the fallback pass refuses refused zones too.
        self.assertIn(
            "if (sameZoneOnly || (info && !info->avoidedZones.empty()))",
            self.added,
        )
        # The refusal itself, once for the grind selector and once for the
        # camp selector.
        refusal = "if (info && !info->AllowsZone(zoneId))"
        self.assertGreaterEqual(
            self.added.count(refusal),
            2,
            "both destination pickers must refuse a refused-zone spot",
        )

    def test_random_wandering_cannot_stay_inside_either(self):
        """The wander steps and the wander-npc target are refused in the
        avoided zone too - the whole native idle surface, not only the
        grind spot list."""
        self.assertIn(
            "if (!botAI->rpgInfo.avoidedZones.empty() && "
            "!botAI->rpgInfo.AllowsZone(map->GetZoneId(bot->GetPhaseMask(), dx, dy, dz)))",
            self.added,
        )
        self.assertIn(
            "if (object && !info.AllowsZone(object->GetZoneId()))",
            self.added,
        )
        self.assertIn("info.ChangeToIdle();", self.added)

    def test_a_looper_inside_its_avoided_zone_loses_the_wander_statuses(self):
        """The safe exit is the module's hearth or level walk, so the statuses
        that would keep the bot wandering, questing, gathering or fighting
        outdoors in its death zone stand down while it stands inside."""
        self.assertIn(
            "if (botAI->rpgInfo.avoidedZones.count(bot->GetZoneId()))",
            self.added,
        )
        for status in (
            "RPG_WANDER_RANDOM",
            "RPG_WANDER_NPC",
            "RPG_DO_QUEST",
            "RPG_DO_GATHER",
            "RPG_OUTDOOR_PVP",
        ):
            self.assertIn("case %s:" % status, self.added)

    def test_the_module_feeds_the_memo_into_the_chooser_until_it_expires(
        self,
    ):
        """The memo is the contract's carrier: the module reads it under an
        expiry filter every poll, writes the set straight into the chooser's
        info, and an expired or dropped row writes the empty set back over
        the old one."""
        text = module_text()
        # The two writers agree on the memo kind: the bridge's deathavoid.KIND
        # is the kind this module filters on.
        self.assertEqual("death_avoid_zones", deathavoid.KIND)
        self.assertIn(
            "OverseerDecisions::DEATH_AVOID_ZONES_KIND + \"') AND "
            'expires > UNIX_TIMESTAMP()"',
            text,
        )
        self.assertIn(
            "std::unordered_set<uint32> nativeZones(zones.begin(), zones.end());",
            text,
        )
        self.assertIn(
            "if (ai->rpgInfo.avoidedZones != nativeZones)",
            text,
        )
        self.assertIn(
            "ai->rpgInfo.avoidedZones = std::move(nativeZones);",
            text,
        )
        self.assertIn("ai->rpgInfo.ChangeToIdle();", text)
        # The read is polled, not one-shot: an expired memo is noticed while
        # the bot is still logged in.
        self.assertIn("DEATH_LOOP_HOLD_POLL_MS = 30000", text)


if __name__ == "__main__":
    unittest.main()
