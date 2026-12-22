"""Whether the family should be out gathering right now, or standing crafting.

Pure module, same seam as bag_pressure.py, disposition.py and craft_supply.py:
facts about held reagents in, a job mode and a sentence out. Nothing here talks
to MySQL, to Discord or to the worldserver.

WHY THIS EXISTS (tracker-5d5deae9, the keystone of tracker-a5cf68aa). `job='craft'` is a
PERMISSION in mod_overseer.cpp's DriveCraft - "jobIt->second != 'craft'" skips
anyone it was not told about - and the SAME column read one layer up stands the
quest drive down for every non-quest value. So the two halves of a profession
exclude each other by construction:

  * on `job='craft'` nobody gathers, so a family that runs out of its own
    reagent stands still for ever;
  * on `job='quest'` DriveCraft skips everyone, so a family sitting on a
    mountain of reagents never casts anything.

Measured live 2026-09-13 19:15, with all five on `job='craft'` and every one of
them carrying a correct standing errand:

    Bork   Light Leather (2881)          needs Ruined Leather Scraps (2934)  0
    Grog   Rough Blasting Powder (3918)  needs Rough Stone (2835)            0
    Grug   Rough Sharpening Stone (2660) needs Rough Stone (2835)            0
    Og     Bolt of Linen Cloth (2963)    needs 2x Linen Cloth (2589)         1
    Ugga   Minor Healing Potion (2330)   needs Peacebloom (2447)             0

DriveCraft's reagent pre-filter skips all five and it skips them SILENTLY - a
bare `continue`, no log line, no row in any table - so "employed and producing
nothing" looks exactly like "busy". The operator has been alternating the
column by hand all afternoon. This module is what stops that being a person's
job, and `report` below is what stops the starvation being invisible.

WHAT IT DECIDES, AND WHAT IT DELIBERATELY DOES NOT. It answers one question:
given what each character's own recipe consumes and what they are carrying,
should the family be in the gathering mode or the crafting mode. It does NOT
choose recipes (craft.craft_errand), it does NOT buy anything
(craft_supply.py), and it writes nothing at all - `bridge._craft_rhythm_once`
is the only caller and it goes through `bridge._set_job`, which is the
sanctioned write path precisely because it asks `jobs.why_not` first.

IT NEVER WRITES `travel_npc`, AND THAT IS A RULE RATHER THAN AN OVERSIGHT. This
project has been burned repeatedly by a second writer for that column
(tracker-8cabd791, tracker-8352ce91, tracker-2ecc0e42): a background pass that latches it pins
the family in a shop for half an hour. The only sanctioned writers are the
existing economy passes. This module's whole output is a job mode.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, replace

import craft
import craft_supply
import fireplan
import gatherband
import guildcorps
import jobs
import professions

# ---------------------------------------------------------------------------
# THE TWO MODES, AND WHY THE GATHERING ONE IS `quest` AND NOT `farm`.
#
# `farm` is the obvious answer and it is the wrong one. It is a real entry in
# jobs.MODES ("gather deliberately for a named material") and a real entry in
# mod_overseer.cpp's own JobModes(), so DoJob would accept it happily - and
# then nothing whatsoever would happen. `farm` is not in `jobs.IMPLEMENTED`,
# so `bridge._set_job` refuses it outright through `jobs.why_not`; and even if
# it did not, mod_overseer.cpp reads every non-quest value as "the quest drive
# stands down, full stop, until each mode gets its own drive built". Setting
# `farm` would stand the family down harder than `craft` does, with nothing in
# its place. That is tracker-f3ef4205's whole lesson, one mode along.
#
# `quest` is the mode that actually gathers, and the evidence is not a guess.
# craft.py's own docstring records it: "GATHERING trades (mining, herbalism,
# skinning) already climb on their own as a side effect of ordinary
# `job='quest'` play (verified live: Ugga's herbalism sat at 132/225 with no
# drive ever built for it)". The operator measured the other half the same day:
# five minutes of `job='quest'` earned the family +2,400 XP. Roaming picks
# things up; that is the whole mechanism, and it needs no new drive.
#
# READ OUT OF `jobs.IMPLEMENTED` RATHER THAN SPELLED, the same shape and the
# same reasoning as `craft_supply.VENDOR_ROLE` reading its keyword out of
# `travel.ROLES`: a second spelling of a mode name is a second thing to get
# wrong, and a mode dropped from IMPLEMENTED becomes a StopIteration at import
# - which the container's own startup surfaces at once - instead of an order
# refused six hours later with the family idle in between.
MODE_GATHER = next(mode for mode in jobs.IMPLEMENTED if mode == "quest")
MODE_CRAFT = next(mode for mode in jobs.IMPLEMENTED if mode == craft.MODE)


def is_gathering(mode) -> bool:
    """Whether a standing job sends the character out to pick nodes.

    A farm order is a gathering trip too: the bots reach a node only through
    the `gather` and `loot` strategies, so the life pass must hand them out
    for it as it does for the quest job.
    """
    return mode == MODE_GATHER or jobs.is_farm_job(mode)


# What one character's own reagents say about them. Four words rather than a
# pair of booleans, because the interesting answers are the middle two and a
# flag pair is exactly how they would collapse into each other: BETWEEN means
# "keep doing whatever you are doing" and UNJUDGED means "this module has no
# opinion at all", and those are opposite things that both read as "not short".
SHORT = "short"
BETWEEN = "between"
STOCKED = "stocked"
UNJUDGED = "unjudged"
ROUTED = "routed"


@dataclass(frozen=True)
class Reagent:
    """One gathered material a recipe consumes, and how much of it per cast.

    `per_cast` IS THE UNIT EVERYTHING HERE COUNTS IN, and it is carried per
    reagent for the same reason `craft_supply.REAGENTS` carries one: a flat
    unit count cannot be compared across recipes. Bolt of Runecloth eats four
    Runecloth a cast and Rough Sharpening Stone eats one Rough Stone, so
    "twenty units" is five casts of the first and twenty of the second. The
    thresholds below are in CASTS, which is the only unit in which "enough to
    be worth sitting down for" means the same thing for every recipe.
    """

    entry: int
    label: str
    per_cast: int


# ---------------------------------------------------------------------------
# THE GATHERED REAGENT PER RECIPE (tracker-5d5deae9).
#
# THIS IS NOT A THIRD COPY OF A MAP THAT ALREADY EXISTS TWICE. That was the
# first thing checked, because `craft_supply.REAGENT` and
# `craft_supply.REAGENTS` really do hold a spell-to-reagent map and a third
# would be a third thing to keep in step. They hold the BOUGHT half and only
# the bought half - every entry in both is a vendor good, and their own module
# docstring is explicit that a gathered item "must never" appear in them,
# because `reagent_errand` would then log "no reachable vendor stocks it" for
# ever. The GATHERED half had no machine-readable home at all: it existed only
# inside `craft.Recipe.note`, which is free prose the module's own docstring
# says is "for a human reading this table, not for anything the code checks".
# So this table is the missing half of a partition, not a duplicate of either
# existing one, and `test_craft_rhythm.py` holds it to being exactly that: no
# item entry may appear both here and in either craft_supply table, and every
# spell named here must be a real `craft.RECIPES` entry.
#
# THE PROSE IS STILL THE ANCHOR, WHICH IS WHAT KEEPS THIS FROM DRIFTING.
# `test_every_reagent_is_the_one_the_recipe_note_names` requires the exact
# string "<per_cast>x <label>" to appear in that recipe's own `note`. So a
# quantity changed in one place and not the other fails on the pull request,
# and an entry invented here for a reagent the recipe does not use cannot be
# added at all. The note remains the single human-readable source of truth;
# this table is a machine-readable projection of it that cannot disagree.
#
# EVERY LINE BELOW WAS VERIFIED AGAINST THE RUNNING WORLDSERVER'S OWN
# `Spell.dbc`, NOT AGAINST A WIKI. That file (/azerothcore/env/dist/data/dbc/
# Spell.dbc in the worldserver pod, 49839 records x 234 fields) is the one the
# server itself loaded, so it cannot disagree with the world the family lives
# in - the same source tracker-fedba3eb used to catch two wrong facts in the
# Tailoring table, and the same one `acore_world` cannot substitute for
# (`spell_dbc` holds 4492 override rows, none of them these, and
# `skilllineability_dbc` is an empty shell). The parse was proved against a
# known-good value before any new fact was read off it: spell 2963 resolves to
# Reagent[0]=2589, ReagentCount[0]=2, which is exactly what tracker-fedba3eb
# established by hand. Reagent[] is fields 52-59 and ReagentCount[] 60-67.
#
# Every row here is cross-checked against the recipe note and its spell's
# reagent data. The per-row test below keeps the machine-readable projection
# aligned with that human-readable record.
#
# WHAT "GATHERED" MEANS HERE, AND HOW IT WAS DECIDED. A reagent is gathered if
# the family can obtain it by killing, mining, skinning, herbing or fishing -
# which is to say, by ordinary `job='quest'` roaming. That was settled against
# acore_world rather than by judgement, on two facts per item:
#
#   BUYABLE means at least one `npc_vendor` row with `maxcount = 0`. That is
#   the bar `craft_supply` already holds every one of its own entries to
#   ("confirmed sold with unlimited stock"), and on this world it partitions
#   the two sets perfectly with no overlap at all. Measured: all 143 Empty
#   Vial rows, all 156 Coarse Thread rows, all 220 Weak Flux rows - every
#   vendor row of every craft_supply reagent - carry maxcount = 0. Not one
#   vendor row of any reagent below does.
#
#   THAT DISTINCTION IS LOAD-BEARING AND IT CORRECTS THE ISSUE'S OWN PROSE.
#   tracker-5d5deae9 and tracker-a5cf68aa both state that none of the five live materials
#   is vendor-buyable. Six NPCs do in fact sell Peacebloom, twelve sell
#   Bruiseweed, and one sells Linen Cloth. Every one of those rows is limited
#   stock on a restock timer: 1 to 3 units every 3600 to 43200 seconds. A
#   counter that offers two Peacebloom every two and a half hours is not a
#   supply line for a loop that consumes one per cast at roughly three casts a
#   minute, and `craft_supply.REAGENT` would be wrong to name it. The issues'
#   conclusion is right; the reason they give for it is not, and the correct
#   reason is the one this table is built on.
#
#   GATHERABLE means the item appears in this world's own loot tables. Each
#   was counted directly: Linen Cloth has 788 `creature_loot_template` rows,
#   Rough Stone 78 plus 10 `gameobject_loot_template` (mining nodes), Ruined
#   Leather Scraps 13 `skinning_loot_template`, Peacebloom 97 plus 6 herb
#   nodes, Thick Leather 318 skinning rows. Nothing below has zero.
#
# WHAT IS DELIBERATELY ABSENT, AND WHY THE GAPS MATTER MORE THAN THE ENTRIES.
# A recipe with no entry here is UNJUDGED (see `stand`), which means this
# module declines to have an opinion and says so out loud rather than guessing.
# Three kinds of recipe are left out on purpose:
#
#   OWN-CRAFTED INTERMEDIATES. Lesser Healing Potion (2337) consumes a Minor
#   Healing Potion, Linen Belt (8776) a Bolt of Linen Cloth, and Barbaric
#   Shoulders (7151) and Guardian Gloves (7156) a Cured Heavy Hide. Cured Heavy
#   Hide was checked against every loot table and every vendor on this world
#   and has zero rows in all of them: it exists only because somebody cast
#   3818. No gathering trip produces any of these, so calling a character short
#   of one "go and gather" would send the family out for something roaming
#   cannot return with.
#
#   SMELTED BARS. Every Engineering recipe consuming Copper, Bronze, Silver,
#   Steel, Mithril or Thorium Bar is absent for the same reason and it is the
#   sharper case, because it is not obvious: Copper Bar, Steel Bar, Mithril Bar
#   and Thorium Bar have ZERO rows in npc_vendor and zero in every loot table
#   on this world. A bar is smelted from ore by the Mining skill, and nothing
#   in this codebase drives smelting. So Grog's Engineering has a hard ceiling
#   at skill 31 (Handful of Copper Bolts, 1x Copper Bar) that no amount of
#   gathering will lift, and this module's job is to say so rather than to send
#   the family roaming for an item the world will never drop. Filed as its own
#   gap rather than papered over here.
#
#   THE BARS STAY ABSENT AND THE ORE HAS NOW ARRIVED (tracker-e2e899e1 -> #3747 ->
#   #3748). The obvious fix was to name a smelt spell in `craft_spell` and let
#   DriveCraft cast it, since smelting is the same SPELL_EFFECT_CREATE_ITEM
#   shape as everything else here. Checked against the running worldserver's own
#   Spell.dbc, that alone does not work: EVERY smelt spell in the game carries
#   `RequiresSpellFocus = 3`, which SpellFocusObject.dbc resolves to "Forge",
#   and DriveCraft casts in place. So tracker-e977da5e added the focus field and left
#   BOTH the bars and the ore out of this table, with an explicit reason for the
#   ore: "adding Copper Ore here would make Grog read as SHORT and send the
#   whole family mining for something he still could not turn into a bar, which
#   is the deadlock `rhythm`'s own UNJUDGED rule exists to prevent. The ore
#   entries belong in the same change that lands the forge aim, not before it."
#
#   THIS IS THAT CHANGE, SO THAT REASONING INVERTS - and it inverts completely
#   rather than partially, which is the bit worth being precise about. The
#   deadlock tracker-e977da5e feared needs BOTH halves to be true: the ore must be
#   judgeable AND the ore must be useless. `bridge._forge_once` walks the
#   leader to a spawned Forge and `craft.RECIPES` now carries Smelt Copper, so
#   the second half is false: a mining trip that comes back with Copper Ore
#   produces Copper Bars, which is the item Grog's Engineering has been stalled
#   on since skill 31. "Grog is SHORT of Copper Ore, send the family mining" is
#   now a true and actionable sentence, and 2657's entry below is what lets
#   this module say it. It is also nearly free: Rough Stone, which Grug's
#   Blacksmithing and Grog's own blasting powders already want, comes off the
#   SAME copper veins, so one trip restocks the ore and the stone together.
#
#   THE BARS THEMSELVES STILL DO NOT BELONG HERE, and that is not an oversight
#   left over from the old reasoning. `GATHERED` means "a gathering trip
#   produces this". Copper Bar is produced by a CAST, so it is an own-crafted
#   intermediate exactly like Minor Healing Potion and Cured Heavy Hide above,
#   and a character short of one is still correctly UNJUDGED here - sending the
#   family roaming would not return with one. What answers a character short of
#   bars is `errand` below, which hands them the smelt instead of the spend.
#   See craft.py's "MINING AND SMELTING" comment for the measurements.
#
#   PURELY VENDOR-SUPPLIED RECIPES. There are none in craft.RECIPES today -
#   every recipe that names a bought reagent also names a gathered one - but if
#   one is ever added, it belongs to craft_supply and not here, and the absence
#   of an entry is what keeps this module from sending the family roaming for a
#   vial.
#
# A RECIPE'S BOUGHT REAGENTS ARE SIMPLY NOT LISTED. Embossed Leather Gloves
# needs 3x Light Leather AND 2x Coarse Thread; only the Light Leather is here,
# because the thread is `craft_supply.REAGENTS`' business and is already bought
# on its own pass. The two modules answer different halves of the same recipe
# and neither needs to know the other's half.
#
# WHAT THIS TABLE STILL CANNOT SEE, SAID PLAINLY. It knows that a reagent is
# gatherable SOMEWHERE on this world; it does not know whether THIS character
# can currently reach it. Medium Leather comes off creatures a skinner needs
# far more than Bork's Skinning 12 to skin. That is not a hole this module can
# close honestly - the gathering-skill-to-creature-level map is not in the
# world database in any form Python can read - and it does not need to be: a
# character is only ever aimed at a recipe `craft.recipe_for` picked for the
# crafting skill they already hold, and by the time Leatherworking is at 126
# the Skinning that fed it is long past 12. It is recorded because the next
# reader will wonder, and because a future bracket could break the assumption.
GATHERED: dict[int, tuple[Reagent, ...]] = {
    # Cooking uses ingredients the member already carries, after the crew's
    # craft step has cast Basic Campfire.
    2538: (Reagent(2672, "Stringy Wolf Meat", 1),),
    2540: (Reagent(769, "Chunk of Boar Meat", 1),),
    8607: (Reagent(3173, "Bear Meat", 1),),
    2545: (Reagent(2675, "Crawler Claw", 1),),
    3397: (Reagent(3730, "Big Bear Meat", 1),),
    15855: (Reagent(12184, "Raptor Flesh", 1),),
    18243: (Reagent(13759, "Raw Nightfin Snapper", 1),),
    24801: (Reagent(20424, "Sandworm Meat", 1),),
    # TAILORING - the bolt family. Cloth is a humanoid kill drop, which is why
    # Og needs no gathering PROFESSION at all to restock: he needs to be out
    # in the world killing things, which is exactly what MODE_GATHER is.
    2963: (Reagent(2589, "Linen Cloth", 2),),
    2964: (Reagent(2592, "Wool Cloth", 3),),
    3839: (Reagent(4306, "Silk Cloth", 4),),
    3865: (Reagent(4338, "Mageweave Cloth", 4),),
    18401: (Reagent(14047, "Runecloth", 4),),
    # FIRST AID - the same Linen the bolts want, which is the competition
    # tracker-a5cf68aa names between Tailoring and First Aid for one material.
    # Nothing here arbitrates that; both simply read as short at once, and one
    # gathering trip answers both. And it is not a hypothetical competition:
    # live on 2026-09-13 the whole family held ONE Linen Cloth between them
    # (Og's), because Og's own Bolt of Linen Cloth errand consumes two per cast
    # of the exact item Linen Bandage consumes one of. One gathering trip does
    # answer both, but a short trip answers whichever asks first.
    3275: (Reagent(2589, "Linen Cloth", 1),),
    # The bandage ladder above 59 (operator, 2026-10-05). Cloth alone, a
    # humanoid kill drop, per Spell.dbc; see craft.RECIPES' First Aid comment.
    # Every rung is a trainer purchase, so only a member that has bought it
    # is ever aimed at one (guildjobs._open_recipe for the guild crew,
    # `_bandage_recipe` for the family, #2432).
    3276: (Reagent(2589, "Linen Cloth", 2),),
    3277: (Reagent(2592, "Wool Cloth", 1),),
    3278: (Reagent(2592, "Wool Cloth", 2),),
    7928: (Reagent(4306, "Silk Cloth", 1),),
    7929: (Reagent(4306, "Silk Cloth", 2),),
    10840: (Reagent(4338, "Mageweave Cloth", 1),),
    10841: (Reagent(4338, "Mageweave Cloth", 2),),
    18629: (Reagent(14047, "Runecloth", 1),),
    18630: (Reagent(14047, "Runecloth", 2),),
    #
    # COOKING is absent for a different reason and it is not a gap in this
    # table: every Cooking recipe reachable below the family's 75 cap requires
    # RequiresSpellFocus 4 ("Cooking Fire"), so craft.RECIPES carries none of
    # them. Charred Wolf Meat (2538, 1x Stringy Wolf Meat 2672) was here and is
    # removed with it. The reagent was never the blocker - see craft.RECIPES'
    # Cooking comment for the one cast that unblocks the whole ladder.
    # ENGINEERING - the blasting powders only. Every other bracket consumes a
    # smelted bar; see the module comment above for why they are absent and
    # why that is a real ceiling rather than a gap in this table.
    3918: (Reagent(2835, "Rough Stone", 1),),
    3929: (Reagent(2836, "Coarse Stone", 1),),
    3945: (Reagent(2838, "Heavy Stone", 1),),
    12585: (Reagent(7912, "Solid Stone", 2),),
    19788: (Reagent(12365, "Dense Stone", 2),),
    # MINING - the ore a smelt consumes, which is the entry tracker-e977da5e wrote
    # down as deferred and this change lands (see the block above). Copper Ore
    # is gathered exactly the way Rough Stone is - 14 `gameobject_loot_template`
    # rows, the copper veins the family's two miners already walk past - so a
    # character short of it reads SHORT and one trip serves every stone-eater in
    # the family at the same time. The Copper BAR this produces is not here and
    # must not be: it comes off a cast, not a walk.
    2657: (Reagent(2770, "Copper Ore", 1),),
    # Smelt Tin (#2415), the Bronze rung's supply cast: Tin Ore is gathered
    # the same way, and the Tin BAR it produces is not here for the same
    # reason the Copper Bar is not.
    3304: (Reagent(2771, "Tin Ore", 1),),
    fireplan.SMELT_SPELL: (
        Reagent(fireplan.DARK_IRON_ORE, "Dark Iron Ore", fireplan.ORE_PER_BAR),
    ),
    # ALCHEMY - herbs, every one of them a herb-node gather plus a long tail of
    # creature drops. The vial each of these also needs is craft_supply's.
    # Lesser Healing Potion (2337) lists only its Briarthorn: its Minor
    # Healing Potion is the previous bracket's own output, fed by BOLT_FED.
    2337: (Reagent(2450, "Briarthorn", 1),),
    2330: (Reagent(2447, "Peacebloom", 1), Reagent(765, "Silverleaf", 1)),
    3447: (Reagent(2453, "Bruiseweed", 1), Reagent(2450, "Briarthorn", 1)),
    3173: (Reagent(785, "Mageroyal", 1), Reagent(3820, "Stranglekelp", 1)),
    7181: (Reagent(3357, "Liferoot", 1), Reagent(3356, "Kingsblood", 1)),
    # THE TWO RAID-CONSUMABLE BRACKETS craft.RECIPES GAINED (see its RAID
    # CONSUMABLES block). Neither adds a material this table did not already
    # gather for a neighbour: Elixir of Fortitude (3450) names the SAME two
    # herbs as Elixir of Greater Defense (11450) directly below, and Elixir of
    # Greater Agility (11467) names Sungrass, which Superior Healing Potion
    # (11457) already wants, and Goldthorn, which three entries here already
    # want. So the family gathers exactly what it gathered before and the
    # output changes from vendor trash to something forty raiders drink.
    3450: (Reagent(3355, "Wild Steelbloom", 1), Reagent(3821, "Goldthorn", 1)),
    11449: (Reagent(3820, "Stranglekelp", 1), Reagent(3821, "Goldthorn", 1)),
    11450: (Reagent(3355, "Wild Steelbloom", 1), Reagent(3821, "Goldthorn", 1)),
    11457: (Reagent(8838, "Sungrass", 1), Reagent(3358, "Khadgar's Whisker", 1)),
    11460: (Reagent(8836, "Arthas' Tears", 1),),
    11467: (Reagent(8838, "Sungrass", 1), Reagent(3821, "Goldthorn", 1)),
    17553: (Reagent(8838, "Sungrass", 2), Reagent(8839, "Blindweed", 2)),
    17556: (
        Reagent(13464, "Golden Sansam", 2),
        Reagent(13465, "Mountain Silversage", 1),
    ),
    # BLACKSMITHING - the stone family, mining byproduct. Grug and Grog are
    # short of the same Rough Stone from different trades, which is the
    # cheapest possible case for a family-wide mode: one trip serves both.
    2660: (Reagent(2835, "Rough Stone", 1),),
    3320: (Reagent(2835, "Rough Stone", 2),),
    # 2665 Coarse Sharpening Stone is GONE from craft.RECIPES - its realm learn
    # floor is 75, not the guide's 65, and Coarse Grinding Stone already owns
    # 75-90 with a better grey. See craft.py's COLOUR BANDS block.
    3326: (Reagent(2836, "Coarse Stone", 2),),
    3337: (Reagent(2838, "Heavy Stone", 3),),
    # 9920 Solid Grinding Stone is GONE from craft.RECIPES, replaced at the
    # same 200-209 bracket by 9918 Solid Sharpening Stone - identical rank and
    # colour band, same Solid Stone, ONE per cast instead of four, and a weapon
    # buff a raider carries instead of an armour reagent. So this line is
    # four times cheaper to keep stocked than the one it replaces. See
    # craft.py's RAID CONSUMABLES block. Do not re-add 9920 here without
    # re-adding it there.
    9918: (Reagent(7912, "Solid Stone", 1),),
    16641: (Reagent(12365, "Dense Stone", 1),),
    # LEATHERWORKING - skinning output throughout. Light Leather and Heavy
    # Leather are BOTH own-crafted (2881, 20649) and skinned directly (31 and
    # 84 skinning_loot_template rows), so unlike Cured Heavy Hide a gathering
    # trip genuinely does restock them and they belong here.
    2881: (Reagent(2934, "Ruined Leather Scraps", 3),),
    2152: (Reagent(2318, "Light Leather", 1),),
    9058: (Reagent(2318, "Light Leather", 2),),
    3756: (Reagent(2318, "Light Leather", 3),),
    3763: (Reagent(2318, "Light Leather", 6),),
    2167: (Reagent(2319, "Medium Leather", 4),),
    7135: (Reagent(2319, "Medium Leather", 12),),
    20649: (Reagent(2319, "Medium Leather", 5),),
    3818: (Reagent(4235, "Heavy Hide", 1),),
    3780: (Reagent(4234, "Heavy Leather", 5),),
    # Heavy Leather is skinned, so it is judged; the Cured Heavy Hide each of
    # these also eats is 3818's own output and is fed by BOLT_FED.
    7151: (Reagent(4234, "Heavy Leather", 8),),
    7156: (Reagent(4234, "Heavy Leather", 4),),
    10487: (Reagent(4304, "Thick Leather", 5),),
    10507: (Reagent(4304, "Thick Leather", 5),),
    10548: (Reagent(4304, "Thick Leather", 14),),
    10558: (Reagent(4304, "Thick Leather", 16),),
    # 19049 Wicked Leather Gauntlets is a pattern recipe and is not a rung;
    # 19052 Wicked Leather Bracers is the trainer-taught rung beside it.
    19052: (Reagent(8170, "Rugged Leather", 8),),
    19082: (Reagent(8170, "Rugged Leather", 14), Reagent(14047, "Runecloth", 10)),
}


# ---------------------------------------------------------------------------
# THE HYSTERESIS. TWO NUMBERS, AND THE GAP BETWEEN THEM IS THE DESIGN.
#
# A family that flips mode every poll is strictly worse than one stuck in
# either: each flip costs five `overseer_command` rows and a worldserver round
# trip, it abandons whatever the family was standing at, and it produces
# neither skill-ups nor materials. So the question is not "how much is enough"
# but "how far apart must 'enough to sit down' and 'too little to bother' be".
#
# BOTH NUMBERS ARE IN CASTS, never in units - see `Reagent.per_cast`.
#
# WHY 3 IS THE FLOOR. Below three casts there is nothing left to do: a session
# that short ends inside one poll, so the five command rows buy almost nothing.
# It is not lower because "out" and "briefly between stacks" are different
# states and only the first is worth a trip; it is not higher because the cost
# of an unnecessary gathering trip is genuinely low, for a reason that is easy
# to miss and is argued below.
#
# WHY 12 IS THE CEILING, AND WHY IT IS NOT 50. The honest upper bound would be
# one save interval of crafting (see the staleness argument below), which at
# the measured cast rate is thirty to fifty casts. It is 12 instead because
# 12 is inside what this family has actually been MEASURED to accumulate for
# its thinnest reagent, and 50 is not: on the night Alchemy went 1 to 14, Ugga
# held 13 Peacebloom and 20 Silverleaf, which is thirteen casts of Minor
# Healing Potion and no more. A threshold above what the family can reach is a
# threshold that never fires, and "the family never crafts again" is a worse
# failure than "the crafting session was shorter than ideal". Og's 279 Linen
# Cloth (139 casts) shows the other end of the same distribution; 12 clears the
# thin end with a little room and the fat end by an order of magnitude.
#
# THE RATIO IS THE POINT: STOCKED is four times SHORT, and the 3-to-11 band
# between them is where nobody changes anything. A family already crafting
# keeps crafting down through the band until it hits 3; a family already
# gathering keeps gathering up through the band until every member clears 12.
# That is an ordinary Schmitt trigger, and the band is what stops a single
# reagent hovering at one boundary from re-aiming the whole family every poll.
#
# ---------------------------------------------------------------------------
# WHY A TABLE THAT IS MINUTES STALE IS SAFE TO DECIDE ON, WHICH IS NOT OBVIOUS
# AND WAS VERY NEARLY THE REASON TO ABANDON THIS SHAPE.
#
# Held counts come from `item_instance`, which is written on the player-save
# timer. That timer was read off the running worldserver's own config rather
# than assumed: `PlayerSaveInterval = 900000` with `PlayerSave.AdditionalSaves
# = 0`, so FIFTEEN MINUTES, not the "a few minutes" the surrounding modules
# say. At the measured cast rate (Og: six Bolts of Linen in three minutes;
# Ugga: seven Minor Healing Potions in two) that is thirty to fifty casts of
# drift between the truth and the reading. Compared against thresholds of 3 and
# 12, the reading can be wrong by four times the whole band.
#
# IT IS SAFE ANYWAY, AND THE REASON IS STRUCTURAL RATHER THAN LUCKY. Each
# threshold is only ever consulted as an EXIT from the mode the family is
# already in, and in each mode the drift runs in the direction that makes that
# exit conservative:
#
#   CRAFTING. The count only falls. A stale reading therefore OVERSTATES the
#   stock, so the `short` exit fires LATE and never early. It is not possible
#   for staleness to send a family gathering while they still held reagents.
#
#   GATHERING. The count only rises. A stale reading therefore UNDERSTATES the
#   stock, so the `stocked` exit fires LATE and never early. It is not possible
#   for staleness to sit a family down to craft with empty bags.
#
# So staleness costs LATENESS, bounded by the save interval, and never costs a
# WRONG MODE. That is the whole of why a stale table is usable here, and it is
# why neither threshold carries a staleness margin: a margin would buy nothing
# that the direction of the drift does not already guarantee.
#
# THE RESIDUAL IS NAMED RATHER THAN HIDDEN. A crafting session can in truth end
# up to one save interval before the database admits it, and for that window
# the family stands still. That window is bounded at 900 seconds, it is
# strictly better than the unbounded idle this issue is about, and `report`
# names every starved character by reagent so the window is visible while it
# lasts. Shortening it wants a time-boxed craft session rather than a bigger
# threshold, and that is a follow-up, not this change.
#
# ONE HAPPY CONSEQUENCE WORTH RECORDING: because the inputs themselves only
# change every 900 seconds, and the decision is a pure function of those
# inputs, a flip-every-poll oscillation is arithmetically impossible at any
# poll faster than the save timer - consecutive polls simply read the same
# numbers and reach the same answer. The hysteresis above is therefore not
# protection against fast chatter, which cannot happen; it is protection
# against the family crossing a single boundary and being dragged back over it
# by the next genuine reading.
SHORT_CASTS = 3
STOCK_CASTS = 12


@dataclass(frozen=True)
class Stand:
    """Where one character stands on its own recipe's gathered reagents.

    `casts` is how many more casts the THINNEST reagent allows, which is the
    only number that matters: a recipe needing a herb and a leaf is stopped by
    whichever one runs out first, and Ugga holding seven Silverleaf against
    zero Peacebloom can cast exactly nothing.

    `why` is never empty, for the reason `craft_supply.SupplyTrip` gives for
    its own: a verdict that cannot say why is the silent idle this whole family
    of modules exists to end.
    """

    name: str
    craft_spell: int = 0
    verdict: str = UNJUDGED
    casts: int = 0
    thinnest: str = ""
    why: str = ""
    thinnest_entry: int = 0


@dataclass(frozen=True)
class Rhythm:
    """What the family's `job` should be, and whether that is a change.

    `mode` is '' for a pass that should write nothing at all, the same "'' means
    nobody" convention `craft_supply.SupplyTrip.target` and
    `professions.traveller` both use. `changed` is the caller's whole write
    gate: re-asserting a mode the family is already in would insert five
    `overseer_command` rows every poll for ever, which is command spam rather
    than a decision.
    """

    mode: str = ""
    changed: bool = False
    why: str = ""
    stands: tuple = ()


def casts_in_hand(craft_spell: int, held: dict) -> int | None:
    """How many more casts of this recipe the gathered reagents allow.

    None means "this module has no opinion about this recipe" - no GATHERED
    entry, which is either a recipe whose non-bought reagents are own-crafted
    or smelted, or one nothing has verified yet. A caller must not invent a
    fallback; the same permission discipline `craft.recipe_for` holds for a
    profession with no bracket.

    `held` is `{item entry: count carried}`, read from the world's own
    item_instance, exactly the shape `craft_supply.craft_reagent_errands`
    already takes. A reagent absent from it is zero held, not unknown: the
    bridge's own count query LEFT JOINs and returns 0 for a character carrying
    none, so an absent key can only mean the caller did not ask, and the
    fail-closed reading of that is "they have none".
    """
    reagents = GATHERED.get(int(craft_spell or 0))
    if not reagents:
        return None
    return min(
        int(held.get(r.entry, 0)) // r.per_cast for r in reagents if r.per_cast > 0
    )


# WHAT A SMELT EATS THAT NO GATHERING TRIP RETURNS (#2415). Smelt Bronze
# (2659) eats 1x Copper Bar (2840) and 1x Tin Bar (3576), both off a cast,
# so GATHERED cannot judge it: `casts_in_hand` answered None, the errand
# choice read that as ore for 0 casts, and the Bronze rung was never cast
# at all. Not GATHERED, for BAG_FEED's reason: a bar comes off a cast, not
# a walk, so a miner short of one must not send the family gathering for it.
SMELT_FED: dict[int, tuple[Reagent, ...]] = {
    2659: (Reagent(2840, "Copper Bar", 1), Reagent(3576, "Tin Bar", 1)),
}
# The supply cast for each bar Smelt Bronze eats, Tin first (#2415): the bar
# entry, then the smelt that makes it. Smelt Copper (2657) is the rung below
# Bronze and auto-learned; Smelt Tin (3304) is craft.RUNG_SUPPLY's.
_BRONZE_SUPPLY = ((3576, 3304), (2840, 2657))


def _smelt_casts(spell: int, held: dict) -> int:
    """Casts of a smelt the bags allow: its bars, else its gathered ore."""
    fed = SMELT_FED.get(int(spell or 0))
    if fed:
        return min(int(held.get(r.entry, 0) or 0) // r.per_cast for r in fed)
    return casts_in_hand(spell, held) or 0


def _bronze_supply(name: str, smelt: int, held: dict):
    """(spell, why) for the bar Smelt Bronze is missing, or (0, '').

    A bar is supplied only while none is in hand and its ore is: one Tin Bar
    in the bags is a Bronze cast waiting, not a reason to smelt Tin down to
    the last ore, and a miner with neither bar nor ore keeps its craft
    errand the way a miner with no Copper Ore always has. Any other smelt
    has no supply cast.
    """
    if smelt != 2659:
        return 0, ""
    for bar, supply in _BRONZE_SUPPLY:
        label = next(r.label for r in SMELT_FED[2659] if r.entry == bar)
        ore = casts_in_hand(supply, held) or 0
        if int(held.get(bar, 0) or 0) < 1 and ore >= 1:
            return supply, (
                "%s smelts (spell %d, ore for %d cast(s)) first: Smelt Bronze "
                "(2659) eats a %s and none is in hand" % (name, supply, ore, label)
            )
    return 0, ""


def town_stop_crafts(standing: dict, held_by: dict) -> dict:
    """name -> craft_spell of the smelts worth a forge walk on a town stop.

    The family is not walked to a forge to stand there empty-handed. An Anvil
    is DriveCraft's own walk, which counts the reagents itself. `held_by` is
    name -> `casts_in_hand`'s `held`.
    """
    out = {}
    for name, spell in standing.items():
        if craft.focus_for(spell) not in craft.FOCUS_AIMS:
            continue
        if _smelt_casts(spell, held_by.get(name, {})):
            out[name] = spell
    return out


@dataclass(frozen=True)
class Errand:
    """Which of a character's two possible recipes it should be casting.

    `smelting` is not derivable from `spell` by the caller without re-reading
    `craft.RECIPES`, and the one caller that needs it - the forge pass's log
    line, and `bridge._craft_once`'s - would then be a third reader of that
    table. Carried here instead.

    `why` is never empty, the same rule `Stand.why` holds and for the same
    reason: this decision silently swaps what a character spends its whole
    crafting session on, and a swap nobody can explain is indistinguishable
    from the planner having lost track of the recipe.
    """

    name: str
    spell: int = 0
    smelting: bool = False
    why: str = ""


# What a family's bags are made from (#215), counted so `bag_errand` can tell
# a tailor holding bolts for a bag from one holding the linen to weave them.
BOLT_OF_LINEN = 2996
LINEN_CLOTH = 2589
BOLTS_PER_BAG = 3
LINEN_PER_BOLT = 2
BOLT_OF_LINEN_SPELL = 2963


def guild_bag(value: int, floor, held: dict):
    """The biggest bag this tailor can sew that beats the guild's smallest.

    THE GUILD'S BAGS (operator, 2026-10-05): the family are the guild's master
    crafters, and a tailor sews the biggest bag its skill allows for whoever
    in the guild wears the smallest one. `floor` is that smallest bag in
    slots, 0 for an empty bag position, None when it was not read. The
    ladder is guildcorps.BAGS: trainer-taught (a playerbot's trainer recipes
    reach it without a pattern), inside the classic ruleset, and a bag whose
    reagent is neither a bolt nor vendor thread (Small Silk Pack's Heavy
    Leather) only while that reagent is in hand. None: no such bag.
    """
    if floor is None:
        return None
    for bag in sorted(guildcorps.BAGS, key=lambda b: b.slots, reverse=True):
        if bag.source != "trainer" or not guildcorps._classic(bag):
            continue
        if bag.learn_rank > value or bag.slots <= int(floor):
            continue
        if all(
            int(held.get(entry, 0) or 0) >= need
            for entry, need in bag.reagents[1:]
            if not guildcorps._vendor_reagent(entry)
        ):
            # A FULL STOCK SEWS NO MORE (#1967): the floor reads 0 while any
            # guildmate has an empty position, so without this the tailor
            # sewed for ever (Oz, 47 Woolen Bags) and the vendor pass kept
            # them all. Past the stock they are sold as spares.
            if int(held.get(bag.makes, 0) or 0) >= guildcorps.CORPS_BAG_STOCK:
                return None
            return bag
    return None


def _guild_bag_errand(name: str, value: int, bag, held: dict, floor: int):
    """Sew `bag` with its bolts in hand, else weave the bolts toward it.

    THE THREAD COMES BY POST (operator, 2026-10-05: shopping is the
    maintenance crew's work). The family never walks to a vendor for it;
    guildcorps.shop_steps has a crew member buy it and post it. So a bag is
    sewn only with its thread already in the bags, and with the bolts in hand
    and the thread still on its way there is no bag errand: the tailor's
    ladder goes on until the letter is taken out.
    """
    bolt_entry, need = bag.reagents[0]
    bolt = guildcorps.BOLT_OF[int(bolt_entry)]
    bolts = int(held.get(bolt_entry, 0) or 0)
    if bolts >= need:
        if any(
            int(held.get(entry, 0) or 0) < int(count)
            for entry, count in bag.reagents[1:]
            if guildcorps._vendor_reagent(entry)
        ):
            return None
        return Errand(
            name=name,
            spell=bag.spell,
            why="%s sews a %s (%d slots) for the guild, whose smallest bag is "
            "%d slots; %s holds %d %s"
            % (name, bag.name, bag.slots, floor, name, bolts, bolt.name),
        )
    if value < bolt.learn_rank:
        return None
    return Errand(
        name=name,
        spell=bolt.spell,
        why="%s weaves %s toward a %s (%d slots) for the guild, whose smallest "
        "bag is %d slots; %d of the %d it takes are in hand"
        % (name, bolt.name, bag.name, bag.slots, floor, bolts, need),
    )


def bag_errand(
    name: str,
    skills: dict,
    held: dict,
    primaries=None,
    bags_wanted: int = 0,
    floor=None,
):
    """A tailor's bag errand, ahead of its ladder, or None (#215).

    BAGS FOR THE FAMILY FIRST. The Horde family carries 16-slot backpacks and
    little coin, and a tailor makes bags out of looted linen. So while
    anybody in the family has an empty bag position no spare bag will fill
    (`bag_pressure.open_bag_positions`, summed by the caller), a tailor past
    the Linen Bag's minimum skill works toward a bag before it climbs:

      * with the bolts for one bag, it sews the bag, and reads STOCKED
        (`BAG_FEED`), so the rhythm sits the family down to craft;
      * short of bolts, it weaves Bolt of Linen Cloth toward one, and that
        errand reads short of linen when there is none, so the rhythm sends
        the family out to kill humanoids, which is where linen comes from.

    The finished bag is a spare in the tailor's bags, and the family bag
    hand-over (`bag_upgrade.plan_family_bags`) gives it to whoever has the
    empty position. None means no bag errand: nobody wants a bag, this
    character is no tailor, or its skill has not reached the recipe.

    THE GUILD COMES FIRST WHEN ITS BAGS WERE READ (`floor`, `guild_bag`): a
    bigger bag than the guild's smallest, sewn or woven toward, and posted by
    the corps (guildcorps.master_step) from the next mailbox.
    """
    trades = professions.assigned(name) if primaries is None else primaries
    if "tailoring" not in trades:
        return None
    value = int(skills.get("tailoring", 0) or 0)
    guild = guild_bag(value, floor, held)
    if guild is not None:
        made = _guild_bag_errand(name, value, guild, held, int(floor))
        if made is not None:
            return made
    if bags_wanted <= 0:
        return None
    bag = craft.LINEN_BAG
    if value < bag.min_skill:
        return None
    bolts = int(held.get(BOLT_OF_LINEN, 0) or 0)
    if bolts >= BOLTS_PER_BAG:
        return Errand(
            name=name,
            spell=bag.spell_id,
            why="%s sews a %s: the family has %d empty bag position(s) and "
            "%s holds %d Bolt of Linen Cloth"
            % (name, bag.name, bags_wanted, name, bolts),
        )
    return Errand(
        name=name,
        spell=BOLT_OF_LINEN_SPELL,
        why="%s weaves Bolt of Linen Cloth toward a %s: the family has %d "
        "empty bag position(s), and %d bolt(s) of the %d a bag takes are in "
        "hand" % (name, bag.name, bags_wanted, bolts, BOLTS_PER_BAG),
    )


# What a bag errand is judged on (#215). Not GATHERED: a bolt comes off a
# cast, not a walk. `bag_errand` names the bag only with a bag's bolts in
# hand, so the bag's stand reads STOCKED and the rhythm lets the tailor sew.
BAG_FEED: dict[int, tuple[Reagent, ...]] = {
    craft.LINEN_BAG.spell_id: (
        Reagent(BOLT_OF_LINEN, "Bolt of Linen Cloth", BOLTS_PER_BAG),
    ),
    # The guild's bigger bags (`guild_bag`), each judged on its own bolts.
    **{
        bag.spell: (
            Reagent(
                int(bag.reagents[0][0]),
                guildcorps.BOLT_OF[int(bag.reagents[0][0])].name,
                int(bag.reagents[0][1]),
            ),
        )
        for bag in guildcorps.BAGS
        if bag.source == "trainer"
        and bag.spell != craft.LINEN_BAG.spell_id
        and guildcorps._classic(bag)
        and int(bag.reagents[0][0]) in guildcorps.BOLT_OF
    },
}


# A LADDER RUNG THAT EATS THE TAILOR'S OWN BOLTS, and the bolt that feeds it
# (the operator, 2026-10-05: "we need Og to level up tailoring"). Linen Belt
# and Woolen Bag each consume a bolt the tailor weaves itself, and no gathering
# trip returns with a bolt, so GATHERED cannot judge them. Before this table a
# tailor who reached either rung with no bolts in hand was aimed at it anyway,
# DriveCraft refused the cast for reagents on every poll, and the skill stood
# still with cloth in the bags. Now `errand` weaves the bolt first: the bolt
# rung's own stand judges the cloth, so a tailor with no cloth reads SHORT and
# the family goes out to kill the humanoids that drop it.
#
# Every count is Spell.dbc's (md5 543b9fe61355b6a77a01714d52fea2e5), read with
# craft.py's two anchors asserted first:
#   8776 Linen Belt   1x Bolt of Linen Cloth (2996), from 2963
#   3757 Woolen Bag   3x Bolt of Woolen Cloth (2997), from 2964
# and every rung of craft.RECIPES' TAILORING 145-300 block the same way, each
# eating Silk (4305, from 3839), Mageweave (4339, from 3865) or Runecloth
# (14048, from 18401) bolts.
# A bolt woven past its own grey grants no point; it is cast for the rung it
# feeds, which does.
_SILK = (3839, 4305, "Bolt of Silk Cloth")
_MAGEWEAVE = (3865, 4339, "Bolt of Mageweave")
_RUNECLOTH = (18401, 14048, "Bolt of Runecloth")


def _fed(bolt, per_cast: int) -> tuple[int, Reagent]:
    weave, entry, label = bolt
    return weave, Reagent(entry, label, per_cast)


BOLT_FED: dict[int, tuple[int, Reagent]] = {
    8776: (2963, Reagent(2996, "Bolt of Linen Cloth", 1)),
    3757: (2964, Reagent(2997, "Bolt of Woolen Cloth", 3)),
    8760: _fed(_SILK, 2),  # Azure Silk Hood
    8762: _fed(_SILK, 3),  # Silk Headband
    8791: _fed(_SILK, 4),  # Crimson Silk Vest
    8799: _fed(_SILK, 4),  # Crimson Silk Pantaloons
    12053: _fed(_MAGEWEAVE, 2),  # Black Mageweave Gloves
    12065: _fed(_MAGEWEAVE, 4),  # Mageweave Bag
    18402: _fed(_RUNECLOTH, 3),  # Runecloth Belt
    18417: _fed(_RUNECLOTH, 5),  # Runecloth Gloves
    # THE SAME SHAPE OFF THE TAILOR'S BENCH: a rung that eats its own earlier
    # output. Spell.dbc counts, same md5 and anchors as above:
    #   2337 Lesser Healing Potion   1x Minor Healing Potion (118), from 2330
    #   7151 Barbaric Shoulders      1x Cured Heavy Hide (4236), from 3818
    #   7156 Guardian Gloves         1x Cured Heavy Hide (4236), from 3818
    2337: (2330, Reagent(118, "Minor Healing Potion", 1)),
    7151: (3818, Reagent(4236, "Cured Heavy Hide", 1)),
    7156: (3818, Reagent(4236, "Cured Heavy Hide", 1)),
}


def _bolt_first(name: str, spend: int, held: dict):
    """(spell, why) for a bolt-fed rung: the bolt while short, else the rung.

    `why` is '' when nothing changed, so a caller keeps its own sentence.
    """
    fed = BOLT_FED.get(int(spend or 0))
    if fed is None:
        return spend, ""
    weave, bolt = fed
    bolts = int(held.get(bolt.entry, 0) or 0)
    if bolts >= bolt.per_cast:
        return spend, ""
    return weave, (
        "%s weaves %s (spell %d) first: its ladder rung (spell %d) eats %d a "
        "cast and %d is in hand"
        % (name, bolt.label, weave, spend, bolt.per_cast, bolts)
    )


def _crew_reagents_first(name: str, spend: int, held: dict):
    """(spell, why) for a rung whose thread and dye the crew posts: the rung
    while they are in the bags, else the bolt weave that feeds it.

    The maintenance crew buys these (guildcorps.shop_steps) and the family
    never walks to a vendor for them, so a rung with its thread still on the
    way would be refused on every poll; the tailor weaves meanwhile, and
    `why` is '' when nothing changed.
    """
    fed = BOLT_FED.get(int(spend or 0))
    if int(spend or 0) not in guildcorps.CREW_RUNGS or fed is None:
        return spend, ""
    missing = [
        label
        for entry, label, _price, per_cast in craft_supply.REAGENTS[int(spend)]
        if int(held.get(entry, 0) or 0) < int(per_cast)
    ]
    if not missing:
        return spend, ""
    return fed[0], (
        "%s weaves (spell %d) while the crew posts %s for the rung (spell %d)"
        % (name, fed[0], " and ".join(missing), spend)
    )


# WHAT AN ENCHANTING RUNG EATS THAT NO VENDOR SELLS (#2411): the dust,
# essences and shards disenchanting yields, and for a rod the smith's rod, the
# lower Runed Rod and the pearl. Spell.dbc (543b9fe6...) counts, read with the
# same anchors as craft.py. The vendor half (Copper Rod, Simple Wood) is
# craft_supply.REAGENTS'. Not GATHERED: no gathering trip returns with dust,
# so a short enchanter must not send the family out; it keeps its other
# trade (`_enchant_first`) until the disenchant route fills its bags.
STRANGE_DUST, LESSER_MAGIC, GREATER_MAGIC = 10940, 10938, 10939
LESSER_ASTRAL, GREATER_ASTRAL, SOUL_DUST = 10998, 11082, 11083
LESSER_MYSTIC, GREATER_MYSTIC, VISION_DUST = 11134, 11135, 11137
LESSER_NETHER, GREATER_NETHER, DREAM_DUST = 11174, 11175, 11176
LESSER_ETERNAL, ILLUSION_DUST = 16202, 16204
DISENCHANT_FED: dict[int, tuple[Reagent, ...]] = {
    7418: (Reagent(STRANGE_DUST, "Strange Dust", 1),),
    7457: (Reagent(STRANGE_DUST, "Strange Dust", 3),),
    14807: (Reagent(GREATER_MAGIC, "Greater Magic Essence", 1),),
    7857: (
        Reagent(STRANGE_DUST, "Strange Dust", 4),
        Reagent(LESSER_ASTRAL, "Lesser Astral Essence", 1),
    ),
    13501: (Reagent(SOUL_DUST, "Soul Dust", 2),),
    13642: (Reagent(LESSER_MYSTIC, "Lesser Mystic Essence", 1),),
    13661: (Reagent(VISION_DUST, "Vision Dust", 1),),
    13746: (Reagent(VISION_DUST, "Vision Dust", 3),),
    13822: (Reagent(LESSER_NETHER, "Lesser Nether Essence", 2),),
    13939: (
        Reagent(DREAM_DUST, "Dream Dust", 2),
        Reagent(GREATER_NETHER, "Greater Nether Essence", 1),
    ),
    20008: (Reagent(LESSER_ETERNAL, "Lesser Eternal Essence", 3),),
    20028: (Reagent(ILLUSION_DUST, "Illusion Dust", 8),),
    # The rods (craft.ROD_RECIPES).
    7421: (
        Reagent(STRANGE_DUST, "Strange Dust", 1),
        Reagent(LESSER_MAGIC, "Lesser Magic Essence", 1),
    ),
    7795: (
        Reagent(6338, "Silver Rod", 1),
        Reagent(STRANGE_DUST, "Strange Dust", 6),
        Reagent(GREATER_MAGIC, "Greater Magic Essence", 3),
        Reagent(craft.RUNED_COPPER_ROD, "Runed Copper Rod", 1),
    ),
    13628: (
        Reagent(11128, "Golden Rod", 1),
        Reagent(5500, "Iridescent Pearl", 1),
        Reagent(GREATER_ASTRAL, "Greater Astral Essence", 2),
        Reagent(SOUL_DUST, "Soul Dust", 2),
        Reagent(craft.RUNED_SILVER_ROD, "Runed Silver Rod", 1),
    ),
    13702: (
        Reagent(11144, "Truesilver Rod", 1),
        Reagent(7971, "Black Pearl", 1),
        Reagent(GREATER_MYSTIC, "Greater Mystic Essence", 2),
        Reagent(VISION_DUST, "Vision Dust", 2),
        Reagent(craft.RUNED_GOLDEN_ROD, "Runed Golden Rod", 1),
    ),
}
ENCHANTING = "enchanting"


def enchanting_rung(name: str, skills: dict, primaries=None) -> int:
    """The Enchanting rung this character's skill reaches, or 0.

    Asked apart from `craft.craft_errand`'s trade order on purpose: an
    enchanter whose bags hold disenchanted reagents enchants FIRST, whatever
    its other trade (`_enchant_first`). The dust exists only for this, and the
    other trade's greens are what disenchanting eats (#2411).
    """
    trades = professions.assigned(name) if primaries is None else primaries
    value = int(skills.get(ENCHANTING, 0) or 0)
    if ENCHANTING not in trades or not value:
        return 0
    recipe = craft.recipe_for(craft.SKILL_IDS[ENCHANTING], value)
    return recipe.spell_id if recipe is not None else 0


def _enchant_first(name: str, rung: int, held: dict, other: int, known=None):
    """(spell, why) for an Enchanting rung: its rod while none of its tier is
    held, the rung while its disenchanted reagents are, else `other`, the
    character's next trade's rung (`craft.craft_errand` with Enchanting
    skipped). A rung or rod not yet bought (`craft.holds`) also yields to
    `other`; the learn errand buys it. `why` is '' when the rung stands.
    """
    if int(rung or 0) not in DISENCHANT_FED:
        return rung, ""
    rod = craft.rod_for(rung, held)
    cast = rod.spell_id if rod is not None else int(rung)
    if not craft.holds(cast, known):
        return other, (
            "%s does not hold its Enchanting %s (spell %d) yet, so it keeps "
            "its other trade (spell %d) until its learn errand buys it"
            % (name, "rod" if rod is not None else "rung", cast, int(other or 0))
        )
    for reagent in DISENCHANT_FED[cast]:
        have = int(held.get(reagent.entry, 0) or 0)
        if have < reagent.per_cast:
            return other, (
                "%s holds %d %s of the %d its Enchanting %s (spell %d) eats, "
                "so it keeps its other trade (spell %d) until disenchanting "
                "fills its bags"
                % (
                    name,
                    have,
                    reagent.label,
                    reagent.per_cast,
                    "rod" if rod is not None else "rung",
                    cast,
                    int(other or 0),
                )
            )
    if rod is None:
        return rung, ""
    return cast, (
        "%s makes its %s (spell %d) first: its Enchanting rung (spell %d) "
        "needs that rod and it holds none of that tier" % (name, rod.name, cast, rung)
    )


def _enchant_entries(rung) -> set:
    """Every entry `_enchant_first` reads for this rung: its reagents, every
    Runed Rod, and each rod recipe's reagents. Empty for any other rung."""
    if int(rung or 0) not in DISENCHANT_FED:
        return set()
    out = {r.entry for r in DISENCHANT_FED[int(rung)]}
    out.update(craft.ROD_TIERS)
    for rod in craft.ROD_MADE_BY.values():
        out.update(r.entry for r in DISENCHANT_FED[rod])
    return out


def _crew_entries(spend) -> set:
    """The thread and dye entries of a crew-supplied rung, else none."""
    spell = int(spend or 0)
    if spell not in guildcorps.CREW_RUNGS:
        return set()
    return {entry for entry, _label, _price, _q in craft_supply.REAGENTS[spell]}


def feeds(craft_spell: int) -> tuple:
    """The reagents a stand on this recipe counts: GATHERED, then BAG_FEED,
    an Enchanting rung's or rod's DISENCHANT_FED (#2411), then a smelt's
    bars (#2415)."""
    spell = int(craft_spell or 0)
    return (
        GATHERED.get(spell)
        or BAG_FEED.get(spell)
        or DISENCHANT_FED.get(spell)
        or SMELT_FED.get(spell, ())
    )


def _smelt_entries(spell) -> set:
    """Every entry the smelt choice reads: its ore, and for Smelt Bronze
    both bars and the ore behind each supply cast (#2415)."""
    spell = int(spell or 0)
    out = {r.entry for r in GATHERED.get(spell, ())}
    out.update(r.entry for r in SMELT_FED.get(spell, ()))
    if spell == 2659:
        for _bar, supply in _BRONZE_SUPPLY:
            out.update(r.entry for r in GATHERED.get(supply, ()))
    return out


def reagents_to_count(
    name: str, skills: dict, primaries=None, bags_wanted: int = 0, floor=None
) -> set:
    """Every item entry a decision about this character could need to count.

    THE UNION OF BOTH CANDIDATES, ASKED BEFORE EITHER IS CHOSEN, which is the
    only order that works: `errand` picks between the spend and the smelt by
    comparing what is held for each, so a caller that fetched counts for the
    chosen recipe would have to choose first, and choosing needs the counts.
    One extra item entry per miner is the whole cost.

    A SET OF ENTRIES RATHER THAN A QUERY, because this module talks to nothing.
    `bridge._fetch_item_counts` takes (name, entry) pairs and batches one round
    trip per DISTINCT entry across the family, so handing it a couple more
    entries costs nothing per character.
    """
    wanted = set()
    spend = craft.craft_errand(name, skills, primaries)
    enchant = enchanting_rung(name, skills, primaries)
    if enchant:
        # The rung, its rods and the trade an unfed enchanter keeps (#2411).
        wanted |= _enchant_entries(enchant)
        spend = craft.craft_errand(name, skills, primaries, skip=(ENCHANTING,))
    # The rung's cloth whether or not it is held: the book is read after the
    # counts, and a bought rung (#2432) is cast from the same count.
    bandage = _bandage_rung(skills)
    if bandage is not None:
        wanted.update(r.entry for r in GATHERED.get(bandage.spell_id, ()))
    fed = BOLT_FED.get(int(spend or 0))
    if fed is not None:
        weave, bolt = fed
        wanted.add(bolt.entry)
        wanted.update(r.entry for r in GATHERED.get(weave, ()))
    wanted.update(_crew_entries(spend))
    wanted.update(r.entry for r in GATHERED.get(int(spend or 0), ()))
    wanted |= _smelt_entries(craft.smelt_errand(name, skills, primaries))
    trades = professions.assigned(name) if primaries is None else primaries
    if bags_wanted > 0 and "tailoring" in trades:
        wanted.update((BOLT_OF_LINEN, LINEN_CLOTH))
    if floor is not None and "tailoring" in trades:
        wanted |= _guild_bag_entries()
    return wanted


def _guild_bag_entries() -> set:
    """Every ladder bag's own reagents and its bolt's cloth: which bag is
    chosen depends on what is held, so all of them are counted first."""
    out = set()
    for bag in guildcorps.BAGS:
        out.add(int(bag.makes))  # the stock already sewn (#1967)
        out.update(int(entry) for entry, _ in bag.reagents)
        bolt = guildcorps.BOLT_OF.get(int(bag.reagents[0][0]))
        if bolt is not None:
            out.update(int(entry) for entry, _ in bolt.reagents)
    return out


FIRST_AID = "first aid"


def _bandage_rung(skills: dict):
    """The First Aid rung this character's skill value has reached, or None."""
    value = int((skills or {}).get(FIRST_AID, 0) or 0)
    if not value:
        return None
    return craft.recipe_for(craft.SKILL_IDS[FIRST_AID], value)


def _bandage_recipe(skills: dict, known=None):
    """The First Aid bandage this character holds for its skill value, or None.

    A rung it holds without a trainer (craft.SECONDARY_AUTO_LEARNED: Linen
    Bandage, 1 to 59), or a trainer rung its spellbook `known` holds (#2432:
    the learn errand buys Heavy Linen Bandage, and Linen Bandage is grey at
    60). A rung absent from the book, or any trainer rung when the book was
    not read, is not named: DriveCraft drops a recipe the character does not
    know.
    """
    recipe = _bandage_rung(skills)
    if recipe is None or not craft.secondary_held(recipe.spell_id, known):
        return None
    return recipe


def _bandage_errand(name: str, skills: dict, held: dict, idle: Errand, known=None):
    """Bandage from the cloth in hand while the craft cannot run, or None.

    WHY THE FAMILY'S FIRST AID SAT AT 1 (2026-10-05). `craft.craft_errand`
    answers a secondary only when no primary recipe exists, and every family
    member holds a primary with a recipe at every value. So `craft_spell` was
    always the primary's, and a member out of its own reagent stood on
    job='craft' casting nothing while carrying the Linen Cloth a Linen
    Bandage eats: on wow-dev all five of the second family carried 83 to 355
    Linen Cloth each, every one at First Aid 1/75.

    THE RULE, THE SMELT'S OWN SHAPE: BANDAGE ONLY WHEN THE CRAFT CANNOT RUN.
    `idle` is the errand the spend-or-smelt choice made; it is replaced only
    when it casts nothing (judged short, 0 casts in hand), never while it
    smelts or casts, and never with cloth that errand itself eats: a tailor
    one Linen Cloth short of a bolt keeps that cloth for the bolt.
    """
    if idle.smelting or casts_in_hand(idle.spell, held) != 0:
        return None
    recipe = _bandage_recipe(skills, known)
    if recipe is None or recipe.spell_id == idle.spell:
        return None
    taken = {r.entry for r in feeds(idle.spell)}
    if any(r.entry in taken for r in GATHERED.get(recipe.spell_id, ())):
        return None
    casts = casts_in_hand(recipe.spell_id, held) or 0
    if casts < 1:
        return None
    return Errand(
        name=name,
        spell=recipe.spell_id,
        why="%s makes %s (spell %d) for its First Aid, %d cast(s) of cloth in "
        "hand, because its craft errand (spell %d) has reagents for 0 cast(s)"
        % (name, recipe.name, recipe.spell_id, casts, idle.spell),
    )


def errand(
    name: str,
    skills: dict,
    held: dict,
    primaries=None,
    bags_wanted: int = 0,
    floor=None,
    known=None,
    dark_iron_enabled: bool = False,
) -> Errand:
    """Spend, smelt or bandage? The one `craft_spell` this character should carry.

    The bag errand first, then the spend-or-smelt choice below
    (`_spend_or_smelt`), then a bandage when that choice casts nothing
    (`_bandage_errand`).

    ONLY A RECIPE THE CHARACTER HOLDS (#769). `known` is its spellbook
    (character_spell), or None when it was not read. A trainer rung absent
    from it (`craft.holds`) is never named: DriveCraft drops such an errand
    every cycle ("does not know the recipe"), 14 times a day for Og's Bolt of
    Woolen Cloth. The learn errand guildjobs.recipes_due writes buys it.
    """
    bag = bag_errand(name, skills, held, primaries, bags_wanted, floor)
    if bag is not None and craft.holds(bag.spell, known):
        return bag
    chosen = _spend_or_smelt(name, skills, held, primaries, known, dark_iron_enabled)
    return _bandage_errand(name, skills, held, chosen, known) or chosen


def _unheld_why(name: str, spell: int) -> str:
    """The sentence for a rung left uncast because it is not held yet."""
    label = next(
        (r.name for r in craft.known_recipes() if r.spell_id == int(spell)),
        "spell %d" % int(spell),
    )
    return (
        "%s's ladder names %s (%d), a trainer recipe it does not hold, so no "
        "craft errand is written for it; its learn errand walks it to its "
        "trainer to buy it" % (name, label, int(spell))
    )


def _smelt_choice(name, skills, held, primaries, known, dark_iron_enabled, spend):
    """(smelt, supplying, refusal): the smelt this character may cast, with
    Smelt Bronze's supply cast first (#2415), or the Errand that refuses it
    - a trainer recipe not held, or Dark Iron while it is disabled."""
    smelt = craft.smelt_errand(name, skills, primaries)
    if smelt and not craft.holds(smelt, known):
        return 0, "", Errand(name=name, spell=spend, why=_unheld_why(name, smelt))
    if smelt == fireplan.SMELT_SPELL and not dark_iron_enabled:
        return (
            0,
            "",
            Errand(name=name, spell=spend, why="Dark Iron smelting is disabled"),
        )
    supply, supplying = _bronze_supply(name, smelt, held)
    if supply and not craft.holds(supply, known):
        return 0, "", Errand(name=name, spell=spend, why=_unheld_why(name, supply))
    return supply or smelt, supplying, None


def _spend_or_smelt(
    name: str,
    skills: dict,
    held: dict,
    primaries=None,
    known=None,
    dark_iron_enabled: bool = False,
) -> Errand:
    """Spend, or smelt? The choice `errand` makes after the bag errand.

    THE ALTERNATION tracker-29f4693e ASKED FOR, AND IT LIVES HERE RATHER THAN IN
    `craft` FOR THE REASON THAT ISSUE GAVE: "a character holds one
    `craft_spell`, so something must choose when Grog smelts ore into bars and
    when he spends bars on bolts. This needs held-inventory counts that
    `craft.craft_errand` deliberately cannot see, so it belongs with
    `craft_rhythm`, not `craft`." This module already reads held counts to
    decide the family's MODE; deciding one character's recipe from the same
    numbers is the same question one level down, and it needs no new input.

    THE RULE, IN ONE LINE: SMELT ONLY WHEN THERE IS ORE AND THE CRAFT CANNOT
    RUN. Spelled out, in the order the branches below take:

      * A character with no smeltable gathering trade keeps its craft errand.
        Nothing changes for Og, Ugga or Bork, ever.
      * A miner holding no ore keeps its craft errand. This matters more than
        it looks: it is what makes a miner short of BOTH read as short of the
        thing `GATHERED` can send the family after, rather than reading as
        short of ore for a smelt that would produce a bar nobody is waiting
        for.
      * A miner holding ore smelts IF its crafting recipe cannot run - either
        because it is short of that recipe's own gathered reagent (0 casts in
        hand) or because `casts_in_hand` has no opinion about it at all. That
        second case is the one this whole chain of issues is about: every
        bar-consuming Engineering bracket is UNJUDGED here precisely because a
        bar is not gathered, so "no opinion" is exactly the signature of a
        recipe waiting on a smelt.
      * Otherwise it spends. A miner who CAN craft, crafts.

    WHY THE CRAFT WINS THE TIE RATHER THAN THE SMELT. tracker-a5cf68aa is about the
    crafting trades; Mining is the supply line, not the goal. A miner who can
    cast its real recipe should be casting it, and the bars it is not smelting
    this session are not lost - the ore keeps. The reverse preference would
    have every miner smelt down to its last ore before crafting anything, which
    maximises Mining and stalls Blacksmithing and Engineering, which is the
    exact complaint tracker-e2e899e1 was filed about wearing different clothes.

    AND THE SMELT CANNOT STARVE THE CRAFT OF ITS OWN REAGENT, because the two
    never consume the same item. Copper Ore feeds only the smelt; Rough Stone
    feeds only the powders and the sharpening stones. They arrive on the same
    mining trip and are spent by different recipes.

    `primaries` serves another family (#215): its members' trades are the
    ones they hold.
    """
    enchant = enchanting_rung(name, skills, primaries)
    if enchant:
        other = craft.craft_errand(
            name, skills, primaries, skip=(ENCHANTING,), known=known
        )
        rung, enchanting = _enchant_first(name, enchant, held, other, known)
    else:
        rung, enchanting = craft.craft_errand(name, skills, primaries, known=known), ""
    spend, weaving = _bolt_first(name, rung, held)
    if not weaving:
        spend, weaving = _crew_reagents_first(name, spend, held)
    weaving = weaving or enchanting
    for spell in (rung, spend):
        if not craft.holds(spell, known):
            spend, weaving = 0, _unheld_why(name, spell)
            break
    smelt, supplying, refusal = _smelt_choice(
        name, skills, held, primaries, known, dark_iron_enabled, spend
    )
    if refusal is not None:
        return refusal

    if not smelt:
        return Errand(
            name=name,
            spell=spend,
            why=weaving
            or "%s has no smeltable gathering trade at a value any bracket "
            "covers, so there is no choice to make and its craft errand "
            "(spell %d) stands"
            % (name, spend),
        )

    ore = _smelt_casts(smelt, held)
    if ore < 1:
        return Errand(
            name=name,
            spell=spend,
            why="%s could smelt with spell %d but holds reagents for %d cast(s), so "
            "its craft errand (spell %d) stands and the gathering trip that "
            "restocks one restocks the other" % (name, smelt, ore, spend),
        )

    casts = casts_in_hand(spend, held)
    if casts is None:
        return Errand(
            name=name,
            spell=smelt,
            smelting=True,
            why=supplying
            or "%s smelts (spell %d, reagents for %d cast(s)) because no "
            "gathering trip produces what its craft errand (spell %d) "
            "consumes - a smelted bar or an own-crafted intermediate - so "
            "casting is the only thing that can move it"
            % (name, smelt, ore, spend),
        )
    if casts < 1:
        return Errand(
            name=name,
            spell=smelt,
            smelting=True,
            why=supplying
            or "%s smelts (spell %d, reagents for %d cast(s)) because its "
            "craft errand (spell %d) has reagents for %d cast(s) - the "
            "smelt's material is here and the craft's own is not"
            % (name, smelt, ore, spend, casts),
        )
    return Errand(
        name=name,
        spell=spend,
        why="%s spends rather than smelts: its craft errand (spell %d) has "
        "reagents for %d cast(s) in hand, and the %d smelt cast(s) keep "
        "until it runs out" % (name, spend, casts, ore),
    )


def stand(name: str, craft_spell: int, held: dict) -> Stand:
    """One character's verdict on its own recipe, and the sentence for it."""
    spell = int(craft_spell or 0)
    if not spell:
        return Stand(
            name=name,
            why="%s has no standing craft errand, so there is nothing to be "
            "short of - craft.craft_errand found no recipe in any bracket "
            "this character's skills reach" % name,
        )

    bag = BAG_FEED.get(spell)
    if bag:
        bolts = int(held.get(bag[0].entry, 0))
        casts = bolts // bag[0].per_cast
        return Stand(
            name=name,
            craft_spell=spell,
            verdict=STOCKED if casts >= 1 else SHORT,
            casts=casts,
            thinnest=bag[0].label,
            why="%s holds %d %s, enough for %d bag(s) for the guild (spell %d)"
            % (name, bolts, bag[0].label, casts, spell),
            thinnest_entry=bag[0].entry,
        )

    fed = DISENCHANT_FED.get(spell) or SMELT_FED.get(spell)
    if fed:
        # AN ENCHANTER IS SAT DOWN, NEVER SENT OUT (#2411). Its errand is an
        # Enchanting rung or rod only while a cast of dust is in hand
        # (`_enchant_first`), and no gathering trip returns with dust, so a
        # short enchanter argues for nothing; a stocked one sits the family
        # down to craft like any stocked crafter. A bar-fed smelt (#2415)
        # reads the same way: no gathering trip returns with a bar either.
        thin = min(fed, key=lambda r: int(held.get(r.entry, 0)) // r.per_cast)
        casts = int(held.get(thin.entry, 0)) // thin.per_cast
        stocked = casts >= STOCK_CASTS
        return Stand(
            name=name,
            craft_spell=spell,
            verdict=STOCKED if stocked else UNJUDGED,
            casts=casts,
            thinnest=thin.label,
            why="%s holds %d %s, enough for %d casts of spell %d - "
            "%s"
            % (
                name,
                int(held.get(thin.entry, 0)),
                thin.label,
                casts,
                spell,
                "enough to sit down for"
                if stocked
                else "a cast, not a gathering trip, fills it, so this "
                "argues for neither",
            ),
            thinnest_entry=thin.entry,
        )

    reagents = GATHERED.get(spell)
    if not reagents:
        return Stand(
            name=name,
            craft_spell=spell,
            why="%s's recipe (spell %d) names no reagent a gathering trip "
            "produces - every reagent it needs is vendor-bought "
            "(craft_supply's business), own-crafted, or a smelted bar, so "
            "this pass has no opinion about %s and leaves the rest of the "
            "family to decide" % (name, spell, name),
        )

    # THE THINNEST REAGENT DECIDES, and it is named, because "Ugga is short"
    # and "Ugga is short of Peacebloom while carrying seven Silverleaf" are
    # different sentences and only the second can be acted on.
    thin = min(reagents, key=lambda r: int(held.get(r.entry, 0)) // r.per_cast)
    casts = int(held.get(thin.entry, 0)) // thin.per_cast
    carried = int(held.get(thin.entry, 0))

    if casts < SHORT_CASTS:
        verdict = SHORT
        why = (
            "%s holds %d %s against %d per cast, enough for %d more - short "
            "of the %d it takes to be worth staying put"
            % (name, carried, thin.label, thin.per_cast, casts, SHORT_CASTS)
        )
    elif casts >= STOCK_CASTS:
        verdict = STOCKED
        why = (
            "%s holds %d %s, enough for %d casts of spell %d - at or past "
            "the %d that makes a crafting session worth sitting down for"
            % (name, carried, thin.label, casts, spell, STOCK_CASTS)
        )
    else:
        verdict = BETWEEN
        why = (
            "%s holds %d %s, enough for %d casts of spell %d - between the "
            "%d that would send the family gathering and the %d that would "
            "sit it down, so %s argues for neither"
            % (name, carried, thin.label, casts, spell, SHORT_CASTS, STOCK_CASTS, name)
        )

    return Stand(
        name=name,
        craft_spell=spell,
        verdict=verdict,
        casts=casts,
        thinnest=thin.label,
        why=why,
        thinnest_entry=thin.entry,
    )


def standing_mode(job_by_name: dict, exempt=()) -> str:
    """The one mode the whole family is currently in, or '' if they disagree.

    A JOB IS FAMILY-WIDE BY CONSTRUCTION (jobs.py's docstring has the full
    argument: mod-overseer gates `new rpg` to the leader alone, so a per
    character mode is tracker-1ab73de6's 937-yard scatter one layer up). The column
    is per row all the same, and a fan-out can land partially - `_set_job`
    itself counts written against called and reports the difference. So the
    rows CAN disagree, and when they do this module must not act: deciding a
    transition from a mode that is not uniformly held would write over whatever
    half-landed order is still settling. '' means "ask again next pass", which
    is the honest answer and costs one cycle.

    `exempt` names members left out of the vote: a member sitting out the
    family's campaign to craft (standin.py) keeps its own job='craft' while
    the rest of the family runs, and that is not a half-landed order.
    """
    skip = set(exempt or ())
    modes = {
        str(mode or "").strip()
        for name, mode in job_by_name.items()
        if name not in skip
    }
    if len(modes) != 1:
        return ""
    return modes.pop()


def member_rhythms(stands, job_by_name: dict) -> list:
    """(name, Rhythm) for each member, judged on its own (#2395).

    For a family in individual mode (individual.py): each member alternates
    between gathering and crafting on its own reagents and its own job, so
    one short member no longer pulls the rest off their crafting. A member
    whose own job is neither mode, or that has no row, gets the same no-op
    `rhythm` gives a family on another job.
    """
    out = []
    for one in tuple(stands or ()):
        own = str((job_by_name or {}).get(one.name, "") or "").strip()
        out.append((one.name, rhythm((one,), own)))
    return out


def rhythm(stands, standing: str) -> Rhythm:
    """The mode the family should be in, given where everyone stands.

    ONLY EVER BETWEEN THE TWO MODES THIS OWNS. If `standing` is anything else -
    `dungeon` while a campaign runs, `train` while somebody walks to a trainer,
    `rest` - this returns no mode at all. That is not caution for its own sake:
    the dungeon coordinator's SOLE trigger is the leader's `job` being
    `dungeon` (tracker-da1b2fe7/tracker-f3c8be9f), so a pass that helpfully switched the
    family to `quest` mid-run would end the run. A background decision must
    never outrank a standing order it knows nothing about.

    ANY SHORT MEANS GATHER; ALL STOCKED MEANS CRAFT; ANYTHING ELSE HOLDS. The
    asymmetry is a fact about the world rather than a preference. A gathering
    trip is NON-EXCLUSIVE: the family roams together and every member picks up
    their own reagents on the same walk, so one trip serves all five at once.
    A crafting session is EXCLUSIVE: it produces nothing for a member who has
    no materials, and leaves them standing at a counter in exactly the silent
    idle tracker-5d5deae9 was filed about. So one short member is enough to make
    gathering the better use of everyone's time, while crafting has to earn
    every member before it is worth sitting the family down.

    Gathering is also never wasted, which is what makes that asymmetry cheap.
    tracker-a5cf68aa wants Skinning, Mining and Herbalism maxed too, and those climb
    only while roaming; the same roaming earns the levels the higher-rank
    trainers need. An unnecessary gathering trip still makes progress on three
    of the professions the epic is about. An unnecessary crafting session makes
    none on any of them.

    UNJUDGED MEMBERS ARE EXCLUDED FROM THE VOTE ENTIRELY, and that is what
    stops a deadlock rather than a nicety. Grog's Engineering hits a hard
    ceiling at skill 31, where the recipe wants a smelted Copper Bar that this
    world drops nowhere and sells nowhere. Counting him as permanently short
    would hold the other four in gathering mode for ever, waiting for an item
    no walk can return with. He is named in `report` instead, every pass, which
    is the visibility half of the same issue.
    """
    stands = tuple(stands or ())
    if standing not in (MODE_GATHER, MODE_CRAFT):
        return Rhythm(
            why="The family is on job=%r, which this pass does not arbitrate - "
            "it alternates %s and %s and nothing else, so a standing order "
            "for anything else is left exactly where it is."
            % (standing or "nothing agreed", MODE_GATHER, MODE_CRAFT),
            stands=stands,
        )

    routed = [s for s in stands if s.verdict == ROUTED]
    judged = [s for s in stands if s.verdict not in (UNJUDGED, ROUTED)]
    routed_plan = _route_rhythm_plan(stands, standing, routed, judged)
    if routed_plan is not None:
        return routed_plan

    short = [s for s in judged if s.verdict == SHORT]
    if short:
        wanted = MODE_GATHER
        why = (
            "%s cannot cast: %s. One walk restocks all of them at once, so "
            "the family gathers."
            % (", ".join(s.name for s in short), "; ".join(s.why for s in short))
        )
    elif all(s.verdict == STOCKED for s in judged):
        wanted = MODE_CRAFT
        why = (
            "Every crafter with a gathered recipe is stocked for at least "
            "%d casts (%s), so the family sits down and crafts."
            % (STOCK_CASTS, "; ".join("%s %d" % (s.name, s.casts) for s in judged))
        )
    else:
        wanted = standing
        why = (
            "Nobody is under %d casts and not everybody is over %d, so the "
            "family stays on job=%s rather than re-aiming across the band "
            "(%s)."
            % (
                SHORT_CASTS,
                STOCK_CASTS,
                standing,
                "; ".join("%s %d" % (s.name, s.casts) for s in judged),
            )
        )

    return Rhythm(mode=wanted, changed=wanted != standing, why=why, stands=stands)


def _route_rhythm_plan(stands, standing, routed, judged):
    """Handle routed shortages before the normal gather-versus-craft vote."""
    if not judged:
        if routed:
            return Rhythm(
                mode=MODE_CRAFT,
                changed=standing != MODE_CRAFT,
                why="Every actionable reagent shortage has a buy route, so "
                "the family crafts while those routes are supplied.",
                stands=stands,
            )
        return Rhythm(
            why="Nobody in the family holds a recipe whose reagents a "
            "gathering trip produces, so there is no reason here to change "
            "job=%s." % standing,
            stands=stands,
        )
    if routed and all(s.verdict == STOCKED for s in judged):
        return Rhythm(
            mode=MODE_CRAFT,
            changed=standing != MODE_CRAFT,
            why="Every gatherable reagent is stocked; remaining shortages "
            "have buy routes, so the family crafts while those routes are "
            "supplied.",
            stands=stands,
        )
    return None


def report(plan: Rhythm) -> str:
    """One line for the log, naming what a person would otherwise have to run
    a query to discover.

    THIS IS HALF THE DELIVERABLE, NOT DECORATION. tracker-5d5deae9's own words: "a
    character with a correct errand and no materials is indistinguishable from
    one with nothing to do", because DriveCraft's reagent pre-filter is a bare
    `continue`. So every pass says which characters are starved, of what, and
    by how much - whether or not the mode changes - and names the members it
    could form no opinion about, because a permanently unjudged member is the
    one thing here that will never fix itself.
    """
    said = plan.why
    unjudged = [s for s in plan.stands if s.verdict == UNJUDGED]
    if unjudged:
        said += " No opinion formed about: " + "; ".join(s.why for s in unjudged)
    routed = [s for s in plan.stands if s.verdict == ROUTED]
    if routed:
        said += " Routed to buy: " + "; ".join(s.why for s in routed)
    if plan.mode and not plan.changed:
        said += " Already on job=%s, so nothing is written." % plan.mode
    return said


# The gathering trades a walk to a field serves (#215). Skinning is left out
# for the reason `gatheraim.lowest_gatherer` gives: it comes off corpses, so
# roaming is already the walk. wow-overseer#2269 gap 3 decided this stays the
# case: Skinning does not join NODE_TRADES and gets no separate walk. A family
# short only of leather roams to kill beasts, which is the skinning walk.
NODE_TRADES = frozenset({"herbalism", "mining"})


def short_of_nodes(stands, primaries: dict) -> bool:
    """Whether a SHORT member of another family works a node trade (#215).

    Such a member is short of herbs or ore, which come off nodes, so the
    family is better walked to a field of them than left to roam. A family
    short only of cloth or leather roams, since killing is how both come.
    """
    return any(
        stand.verdict == SHORT and NODE_TRADES & set(primaries.get(stand.name, ()))
        for stand in stands
    )


# ---------------------------------------------------------------------------
# MATERIAL REQUESTS (#476). mod-overseer's DriveCraft writes one
# `material-request` overseer_event row when it skips a craft for a reagent the
# crafter is short of: the character, the recipe (`subject_id`), the reagent
# item (`item_guid`) and a detail "short 4x Copper Bar (needs 6, has 2)". It
# writes one row per open request and nothing while that request stays open.
#
# Each request is ROUTED once: to a GATHER errand when the family can produce
# the reagent (a member holds the trade, or it drops off kills, so roaming is
# the gathering), else to a BUY on the auction house. A gather route is a SHORT
# stand for its gatherer, which sends the family out (`rhythm`); a buy route is
# an `auction.Need` the auction pass buys for (`auction.requested_needs`).
#
# PENDING IS KEYED BY CHARACTER AND REAGENT, not by recipe: two recipes short
# of one reagent are one errand. A route stays pending until the bags hold what
# the request needs, then it is closed and kept until its event ages out of the
# read window, so re-reading the same row acts on nothing. The window runs on
# the EVENT's clock (`Route.seen`, its last_seen), not the route's: a request
# the module still reports keeps its route, so it is never routed twice. The row's identity
# is its id AND its occurrence count: the module reuses one row per hour, so a
# request that closes and opens again within the hour bumps the count.
MATERIAL_REQUEST = "material-request"
ROUTE_GATHER, ROUTE_BUY = "gather", "buy"
# item_template class 7 (Trade Goods), by subclass: the gathering trade that
# produces it, and the subclasses that drop off kills (5 cloth, 8 meat).
TRADE_GOODS = 7
GATHER_TRADES = {6: "skinning", 7: "mining", 9: "herbalism"}
KILL_DROPS = frozenset({5, 8})
# A gather route that has not closed in this long goes to the house instead, so
# a reagent no node gives (a smelted bar files under metal and stone) never
# holds the family out gathering for ever.
GATHER_SECONDS = 2 * 3600
# How far back the bridge reads request rows, and so how long a route is kept.
READ_SECONDS = 24 * 3600
# A refreshed last_seen moves a route's `seen` only when it moves this much.
SEEN_SLACK_SECONDS = 60

_REQUEST_DETAIL = re.compile(r"^short (\d+)x (.+) \(needs (\d+), has (\d+)\)$")


@dataclass(frozen=True)
class MaterialRequest:
    """One `material-request` event row, as the module wrote it."""

    character: str
    recipe: int
    entry: int
    label: str = ""
    short: int = 0
    need: int = 0
    event_id: int = 0
    occurrence: int = 0
    # Seconds since the row's last_seen when it was read; `take_requests`
    # turns it into the caller's clock as `Route.seen`.
    age: float = 0.0


@dataclass(frozen=True)
class Route:
    """Where one request went: `how` is ROUTE_GATHER or ROUTE_BUY, `who` the
    member gathering (or the requester buying), `since` the caller's clock
    when it was routed, `closed` once the bags held what it needed. `seen` is
    the caller's clock at the event's latest last_seen (None: `since`), and
    `base` what a gatherer other than the requester already carried of the
    reagent when it was routed, so only what it gathers since counts.

    `unanswered` is set for a buy route whose reagent the house WAS read and
    listed none of: the purchase cannot be filled, so `requested_stands` must
    not mark the shortage `ROUTED` and silence the vote as a supplied route
    does. False also means "not read" - an unread house is not a house with
    nothing in it (#3643)."""

    request: MaterialRequest
    how: str
    who: str
    why: str = ""
    since: float = 0.0
    closed: bool = False
    seen: float | None = None
    base: int = 0
    unanswered: bool = False


def material_request(row) -> MaterialRequest | None:
    """The request in one overseer_event row, or None for a row that is not."""
    match = _REQUEST_DETAIL.match(str(row.get("detail") or "").strip())
    name = str(row.get("character_name") or "")
    entry = int(row.get("item_guid") or 0)
    if not match or not name or entry <= 0:
        return None
    return MaterialRequest(
        character=name,
        recipe=int(row.get("subject_id") or 0),
        entry=entry,
        label=match.group(2),
        short=int(match.group(1)),
        need=int(match.group(3)),
        event_id=int(row.get("id") or 0),
        occurrence=int(row.get("occurrences") or 0),
        age=max(0.0, float(row.get("age") or 0)),
    )


_TOOL_DETAIL = re.compile(r"^need 1x (.+) \(a tool, kept in the bank\)$")


def tool_request(row) -> MaterialRequest | None:
    """Read the module's tool shortage separately from gathered reagents."""
    match = _TOOL_DETAIL.fullmatch(str(row.get("detail") or "").strip())
    name = str(row.get("character_name") or "").strip()
    entry = int(row.get("item_guid") or 0)
    recipe = int(row.get("subject_id") or 0)
    event_id = int(row.get("id") or 0)
    if not match or not name or min(entry, recipe, event_id) <= 0:
        return None
    return MaterialRequest(
        character=name,
        recipe=recipe,
        entry=entry,
        label=match.group(1),
        short=1,
        need=1,
        event_id=event_id,
        occurrence=int(row.get("occurrences") or 0),
        age=max(0.0, float(row.get("age") or 0)),
    )


def _request_key(request: MaterialRequest) -> str:
    return "%s:%d" % (request.character, request.entry)


def skinning_skill_floor(level) -> int:
    """Invert `guildjobs.skinnable_level` for one creature level."""
    level = int(level)
    if level <= 0:
        return 0
    required = (level - 10) * 10 if level <= 20 else level * 5
    return max(0, required)


def zone_minimums(lock_ids, skinning_levels=()) -> dict:
    """Minimum gathering skill that can work any source measured in a zone.

    `lock_ids` are the zone's node locks. `skinning_levels` are the levels of
    its creatures with a skinning loot table. A missing trade means no source
    of that trade was measured in the zone, not that its minimum is zero.
    """
    locks = {int(lock) for lock in lock_ids or ()}
    out = {}
    for trade, bands in gatherband.BANDS.items():
        required = [int(bands[lock]) for lock in locks if lock in bands]
        if required:
            out[trade] = min(required)

    skinning = []
    for value in skinning_levels or ():
        level = int(value)
        if level <= 0:
            continue
        skinning.append(skinning_skill_floor(level))
    if skinning:
        out["skinning"] = min(skinning)
    return out


def route_request(
    request: MaterialRequest, kind, skills: dict, zone_minimums=None
) -> tuple:
    """(how, who, why) for one request.

    `kind` is the reagent's (item class, subclass), None when unread; `skills`
    is {name: {trade: value}} for the family. When `zone_minimums` is present,
    a gatherer must meet the current zone's minimum source requirement. The
    requester is asked first among members who can actually gather there.
    """
    label = request.label or "item %d" % request.entry
    if kind is None:
        return (
            ROUTE_BUY,
            request.character,
            "%s is not in item_template here, so it is bought" % label,
        )
    item_class, subclass = int(kind[0]), int(kind[1])
    if item_class == TRADE_GOODS and subclass in KILL_DROPS:
        return (
            ROUTE_GATHER,
            request.character,
            "%s drops off kills, so %s roams for it" % (label, request.character),
        )
    trade = GATHER_TRADES.get(subclass, "") if item_class == TRADE_GOODS else ""
    if not trade:
        return (
            ROUTE_BUY,
            request.character,
            "%s comes from no gathering trade, so it is bought" % label,
        )
    if zone_minimums is not None:
        return _route_zone_source(request, label, trade, skills, zone_minimums)
    holders = sorted(
        (name for name, trades in skills.items() if int(trades.get(trade, 0)) > 0),
        key=lambda name: (name != request.character, name.casefold()),
    )
    if holders:
        return (
            ROUTE_GATHER,
            holders[0],
            "%s holds %s, which gathers %s" % (holders[0], trade, label),
        )
    return (
        ROUTE_BUY,
        request.character,
        "nobody in the family holds %s for %s, so it is bought" % (trade, label),
    )


def _route_zone_source(request, label, trade, skills, zone_minimums):
    """Gather only when a family member meets a measured zone source floor."""
    minimum = (zone_minimums or {}).get(trade)
    if minimum is None:
        return (
            ROUTE_BUY,
            request.character,
            "no %s source was measured in the current zone, so %s is bought"
            % (trade, label),
        )
    minimum = int(minimum)
    holders = sorted(
        (
            (name, int(trades.get(trade, 0)))
            for name, trades in skills.items()
            if int(trades.get(trade, 0)) > 0 and int(trades.get(trade, 0)) >= minimum
        ),
        key=lambda row: (row[0] != request.character, row[0].casefold()),
    )
    if holders:
        who, value = holders[0]
        return (
            ROUTE_GATHER,
            who,
            "%s skill %d meets the current-zone minimum %d, so %s gathers "
            "on the way" % (trade, value, minimum, label),
        )
    highest = max((int(held.get(trade, 0)) for held in skills.values()), default=0)
    return (
        ROUTE_BUY,
        request.character,
        "the highest %s skill is %d, below the current-zone minimum %d, "
        "so %s is bought" % (trade, highest, minimum, label),
    )


def _same_event(route: Route, request: MaterialRequest) -> bool:
    return (route.request.event_id, route.request.occurrence) == (
        request.event_id,
        request.occurrence,
    )


def _largest_per_key(requests) -> dict:
    """One request per character and reagent: the one needing the most."""
    out: dict = {}
    for request in requests or ():
        key = _request_key(request)
        if key not in out or request.need > out[key].need:
            out[key] = request
    return out


def route_clock(route: Route) -> float:
    """The clock a route ages by: its event's latest read, else its routing."""
    return route.since if route.seen is None else route.seen


_seen = route_clock


def _refresh(pending, requests, now: float) -> None:
    """Move each route's `seen` up to the latest read of the request it answers.

    An open route answers every request for its character and reagent (the
    module may write a fresh row while the shortage lasts); a closed one only
    the row it acted on, since a new row after it closed is a new request.
    """
    for request in requests or ():
        key = _request_key(request)
        route = pending.get(key)
        if route is None or (route.closed and not _same_event(route, request)):
            continue
        seen = float(now) - request.age
        # The age is whole seconds against a fractional clock, so an unchanged
        # last_seen reads a little later each pass; only a real move counts,
        # or every pass would rewrite the memo.
        if seen > _seen(route) + SEEN_SLACK_SECONDS:
            pending[key] = replace(route, seen=seen)


def take_requests(
    pending,
    requests,
    kinds: dict,
    skills: dict,
    held: dict,
    now: float,
    zone_minimums=None,
    listed=None,
    names=(),
) -> list:
    """Route every request not already acted on; return the new routes.

    `pending` is {key: Route} and is written in place. A request is skipped
    while a route for its character and reagent is open, when its own row was
    already acted on, or when `held` ({(name, entry): count}, the bags) already
    answers it. Every route a request still answers has its `seen` refreshed.
    `held` should carry each possible gatherer's count too: a gatherer's count
    at routing is its route's `base`.

    `listed` is entry -> live auction listings (None when the house was not
    read). An open buy route past GATHER_SECONDS whose reagent the house lists
    none of falls back to a family member who holds the gathering trade - the
    inverse of `escalate_requests` - so the rhythm can vote gathering instead
    of holding job=craft on a purchase with nothing to buy.

    `names` scopes the fallback to this family pass: a buy route owned by
    another family is left in place and is not reassigned to one of this
    family's gatherers.
    """
    _refresh(pending, requests, now)
    routed = []
    for key, request in sorted(_largest_per_key(requests).items()):
        known = pending.get(key)
        if known is not None and (not known.closed or _same_event(known, request)):
            continue
        if int(held.get((request.character, request.entry), 0)) >= request.need:
            continue
        how, who, why = route_request(
            request, kinds.get(request.entry), skills, zone_minimums
        )
        base = (
            int(held.get((who, request.entry), 0))
            if how == ROUTE_GATHER and who != request.character
            else 0
        )
        pending[key] = Route(
            request,
            how,
            who,
            why,
            float(now),
            seen=float(now) - request.age,
            base=base,
        )
        routed.append(pending[key])
    _fallback_buy_routes(pending, listed, kinds, skills, held, now, names)
    return routed


def _gatherers(route: Route, kinds, skills) -> list:
    """The family members who hold the trade that gathers the route's reagent,
    the route's own gatherer first and then its requester. Empty when no trade
    gathers the reagent (a kill drop, or a non-trade item) or nobody holds it."""
    kind = (kinds or {}).get(int(route.request.entry))
    if kind is None or not skills:
        return []
    item_class, subclass = int(kind[0]), int(kind[1])
    trade = GATHER_TRADES.get(subclass, "") if item_class == TRADE_GOODS else ""
    if not trade:
        return []
    requester = route.request.character
    return sorted(
        (name for name, trades in skills.items() if int(trades.get(trade, 0)) > 0),
        key=lambda name: (name != route.who, name != requester, name.casefold()),
    )


def _fallback_buy_routes(
    pending, listed, kinds, skills, held, now: float, names=()
) -> None:
    """Move an open buy route the house cannot answer to a family gatherer, once.

    The inverse of `escalate_requests`: a buy route open past GATHER_SECONDS
    whose reagent the house lists none of is routed to gather for a member who
    holds the trade, so the family leaves job=craft to gather it rather than
    casting nothing while a purchase has nothing to buy. The member is the
    route's own gatherer when it still holds the trade, and its base is kept
    then, so gathering already counted is not rebased. Every open buy route
    also carries whether the house was read and listed none of its reagent,
    recomputed on every pass, because that is the fact `requested_stands`
    needs the moment the route is routed rather than once the window has
    passed (#3643). Written in place.

    `names` scopes the fallback to this family pass: a buy route owned by
    another family is left in place and is not reassigned to one of this
    family's gatherers.
    """
    for key, route in sorted(pending.items()):
        if names and route.request.character not in names:
            continue
        if route.closed or route.how != ROUTE_BUY:
            continue
        entry = int(route.request.entry)
        # `listed is None` is "not read", never "none listed": an unread house
        # keeps its route supplied and keeps the purchase its window.
        unanswered = listed is not None and int(listed.get(entry, 0)) <= 0
        if route.unanswered != unanswered:
            pending[key] = route = replace(route, unanswered=unanswered)
        if now - route.since < GATHER_SECONDS:
            continue
        if listed is not None and listed.get(entry, 0) > 0:
            continue  # the house lists it, keep buying
        holders = _gatherers(route, kinds, skills)
        if not holders:
            continue
        who = holders[0]
        if who == route.who:
            base = route.base
        elif who == route.request.character:
            base = 0
        else:
            base = int(held.get((who, entry), 0))
        pending[key] = replace(
            route,
            how=ROUTE_GATHER,
            who=who,
            why="the house lists none of %s, so %s gathers it"
            % (route.request.label, who),
            base=base,
        )


def _answered(route: Route, held: dict) -> int:
    """What counts toward a route: the requester's bags, plus what a gatherer
    other than the requester has gathered since it was routed."""
    request = route.request
    count = int(held.get((request.character, request.entry), 0))
    if route.how == ROUTE_GATHER and route.who != request.character:
        count += max(0, int(held.get((route.who, request.entry), 0)) - route.base)
    return count


def settle_requests(pending, held: dict) -> list:
    """Close every open route the family's bags now answer.

    A gather route assigned to another member closes on what that gatherer
    has gathered for it as well as on the requester's own bags, so stock
    already gathered is never escalated into a purchase.
    """
    closed = []
    for key, route in sorted(pending.items()):
        if route.closed or _answered(route, held) < route.request.need:
            continue
        pending[key] = replace(route, closed=True)
        closed.append(pending[key])
    return closed


def escalate_requests(
    pending, now: float, listed=None, kinds=None, skills=None, names=None
) -> list:
    """Send every gather route open past GATHER_SECONDS to the house, once.

    When `names` is given, only routes owned by this family pass are touched:
    `names` is the set of characters the pass read, and a route whose
    requester is not among them belongs to another family's memo entry and is
    left in place. An unrelated pass escalating a zero-stock gather route
    owned elsewhere would rewrite another family's shared `_ClockMemo` and
    rebaseline its gathered stock. When `names` is omitted, every open
    overdue gather is bought, as it always was.

    A route whose reagent the house lists none of (`listed` None, the house
    not read, counts as none) stays a gather route while a family member can
    gather it: buying would move the family to a purchase nothing can make,
    and `take_requests` would route it straight back, rebasing what the
    gatherer has collected. It is bought the pass the house lists it. The
    route keeps its `who` and `base`, so the buy only changes how and why.
    Without `kinds` and `skills` no family member is counted as a gatherer, so
    every overdue gather is bought, as it always was.
    """
    moved = []
    for key, route in sorted(pending.items()):
        if names and route.request.character not in names:
            continue
        if (
            route.closed
            or route.how != ROUTE_GATHER
            or now - route.since < GATHER_SECONDS
        ):
            continue
        stocked = listed is not None and int(listed.get(route.request.entry, 0)) > 0
        if not stocked and _gatherers(route, kinds, skills):
            continue
        pending[key] = replace(
            route,
            how=ROUTE_BUY,
            why="gathering had not answered it in %d hours, so it is bought"
            % (GATHER_SECONDS // 3600),
        )
        moved.append(pending[key])
    return moved


def expire_requests(pending, now: float) -> list:
    """Forget every route whose event has left the read window; return them.

    The age is the event's (`Route.seen`), not the route's: a request still
    being read keeps its route however long ago it was routed.
    """
    old = [
        key
        for key, route in sorted(pending.items())
        if now - _seen(route) >= READ_SECONDS
    ]
    return [pending.pop(key) for key in old]


def open_routes(pending, how: str = "") -> list:
    """The open routes, of one kind when `how` is given, oldest first."""
    return sorted(
        (r for r in pending.values() if not r.closed and (not how or r.how == how)),
        key=lambda r: (r.since, r.request.character, r.request.entry),
    )


def requested_stands(stands, routes) -> tuple:
    """Apply open material routes to the stand that can answer each one.

    A buy route marks its shortage `ROUTED` - the family crafts while the
    purchase is supplied - EXCEPT one the house was read and listed none of.
    That purchase cannot be filled, so the stand stays `SHORT` and the vote in
    `rhythm` can choose gather instead of a family sitting on job=craft with
    nothing to cast (#3643).
    """
    routes = tuple(routes or ())
    asks = {r.who: r for r in routes if r.how == ROUTE_GATHER and not r.closed}
    buys = {
        (r.request.character, r.request.entry): r
        for r in routes
        if r.how == ROUTE_BUY and not r.closed
    }
    out = []
    for item in stands or ():
        route = asks.get(item.name)
        if route is not None and item.verdict != SHORT:
            request = route.request
            item = replace(
                item,
                verdict=SHORT,
                thinnest=request.label,
                thinnest_entry=request.entry,
                why="%s gathers %s's material-request: %s short %dx %s"
                % (
                    item.name,
                    request.character,
                    request.character,
                    request.short,
                    request.label,
                ),
            )
        if item.verdict == SHORT:
            route = buys.get((item.name, item.thinnest_entry))
            if route is not None and not route.unanswered:
                request = route.request
                item = replace(
                    item,
                    verdict=ROUTED,
                    why="%s short %dx %s is routed to buy: %s"
                    % (item.name, request.short, request.label, route.why),
                )
        out.append(item)
    return tuple(out)


def route_memo(route: Route, offset: float) -> dict:
    """A Route as JSON for the memo store, its clock in wall time."""
    return {
        "request": asdict(route.request),
        "how": route.how,
        "who": route.who,
        "why": route.why,
        "since": float(route.since) + offset,
        "closed": bool(route.closed),
        "seen": None if route.seen is None else float(route.seen) + offset,
        "base": int(route.base),
        "unanswered": bool(route.unanswered),
    }


def route_from_memo(value, offset: float) -> Route:
    """The Route `route_memo` stored, its clock back in monotonic time."""
    return Route(
        request=MaterialRequest(**value["request"]),
        how=str(value["how"]),
        who=str(value["who"]),
        why=str(value["why"]),
        since=float(value["since"]) - offset,
        closed=bool(value["closed"]),
        seen=None if value.get("seen") is None else float(value["seen"]) - offset,
        base=int(value.get("base") or 0),
        unanswered=bool(value.get("unanswered", False)),
    )


# ---------------------------------------------------------------------------
# ONE BOUNDED CRAFT WINDOW FOR ONE FAMILY (#2369, slice 1 of #2368).
#
# The operator wants the families to run in deliberate phases (dungeon, craft,
# quest) instead of being interrupted all day. This is the smallest slice: one
# scheduled craft window for the Cave family (roster family key "Grug", whose
# crafter is Grug himself, Mining and Blacksmithing). Inside the window the
# crafter is not offered a dungeon group or a town errand; the existing trade
# ladder, gather errands and profession loop are what it does. No new crafting
# or gathering verb lives here, and this planner writes no job at all - the
# bridge ticks it once per craft-rhythm cycle and every gate only reads the
# timestamped state it leaves in the bridge memo store.
#
# BOUNDED BY CONSTRUCTION. A window lasts at most CRAFT_WINDOW_MAX_SECONDS and
# is followed by CRAFT_WINDOW_COOLDOWN_SECONDS in which no new one opens, so a
# stuck window ends by itself: `craft_window_is_open` is a pure clock check
# (`started <= now < ends`) and never trusts a stored flag. A tick that arrives
# late still records the scheduled end, never the tick time stretched past it.
# An early close is recorded only when the crafter's absence is observed
# before the deadline; an absence first seen after it records the scheduled
# expiry, because nobody knows when after the deadline the crafter left. A
# stored state with a start but no end is incomplete data, not a window that
# ran: it closes quietly with no fabricated log row.
#
# THE SWITCH IS OFF BY DEFAULT (`CRAFT_PHASE` must say on explicitly, the
# familyseat.enabled shape), so shipping this changes no live behaviour until
# a realm turns it on.

CRAFT_WINDOW_ENV = "CRAFT_PHASE"
# Roster family key -> its crafter. Slice 1 is one family only.
CRAFT_WINDOW_SCHEDULE = {"Grug": "Grug"}
CRAFT_WINDOW_MAX_SECONDS = 2 * 3600
CRAFT_WINDOW_COOLDOWN_SECONDS = 6 * 3600
CRAFT_WINDOW_LOG_KEEP = 10
CRAFT_WINDOW_MEMO_KIND = "craft_window"
# A memo row outlives a window and its cool-down, then drops by itself; a lost
# row only skips what is left of the cool-down, which is the safe direction.
CRAFT_WINDOW_MEMO_SECONDS = (
    CRAFT_WINDOW_MAX_SECONDS + CRAFT_WINDOW_COOLDOWN_SECONDS + 3600
)
CRAFT_WINDOW_READ_SQL = (
    "SELECT subject, value, since FROM overseer_bridge_memo "
    "WHERE kind = %s AND subject = %s AND expires > UNIX_TIMESTAMP()"
)
CRAFT_WINDOW_PHASE = "craft"
CRAFT_WINDOW_IDLE = "idle"
CRAFT_WINDOW_REASON_OPENED = "the cool-down passed and the crafter is free of runs"
CRAFT_WINDOW_REASON_LENGTH = "the window reached its maximum length"
CRAFT_WINDOW_REASON_GONE = "the crafter is no longer on the roster"
# Box 4 of #2369: the crafter's Mining and Blacksmithing points (the
# `character_skills` ids) are read when a window opens and when it closes, so
# the log row of a window says what it gained. A window with no gain is a
# named failure; a window with a missing read on either side is `unread`.
CRAFT_WINDOW_POINT_SKILLS = {"mining": 186, "blacksmithing": 164}
CRAFT_WINDOW_VERDICT_GAIN = "gain"
CRAFT_WINDOW_VERDICT_NO_GAIN = "no gain"
CRAFT_WINDOW_VERDICT_UNREAD = "unread"


def craft_window_enabled(environ=None) -> bool:
    """Whether the craft window switch is on: explicit on only, off by default."""
    env = os.environ if environ is None else environ
    raw = str(env.get(CRAFT_WINDOW_ENV, "") or "").strip().lower()
    return raw in ("on", "1", "true", "yes")


@dataclass(frozen=True)
class CraftWindow:
    """One family's craft window state.

    `started`/`ends` stand together while a window stands (both None when
    idle); `last_end` is when the latest window ended (None: never ran), and
    `log` is the bounded phase history, newest last. Every row is
    {family, phase, start, end, reason}.
    """

    family: str
    crafter: str
    started: float | None = None
    ends: float | None = None
    last_end: float | None = None
    log: tuple = ()
    # The crafter's points read when the standing window opened (None: not
    # read, or no window stands).
    points_start: dict | None = None


@dataclass(frozen=True)
class CraftWindowFacts:
    """What the planner reads about one tick: the family's roster names, and
    whether a dungeon or guild run, an already-armed dungeon job, or a town
    errand is already under way (any of which keeps a new window closed)."""

    roster: frozenset = frozenset()
    in_run: bool = False
    armed: bool = False
    town_active: bool = False
    # The crafter's points now, {"mining": n, "blacksmithing": n}; None when
    # the read failed or the crafter has no row for a skill.
    points: dict | None = None


@dataclass(frozen=True)
class CraftWindowPlan:
    """The window's next state, and the log row this tick wrote (None: none)."""

    state: CraftWindow
    row: dict | None = None


def craft_window_is_open(state, now: float) -> bool:
    """Whether the window stands at `now`: a pure clock check, never a flag.

    Both timestamps must stand and `now` must lie inside them, so a stale
    stored state, an incomplete one (a start with no end), and a time before
    the recorded start all read as closed.
    """
    return bool(
        state is not None
        and state.started is not None
        and state.ends is not None
        and state.started <= now < state.ends
    )


def _craft_window_row(state: CraftWindow, start: float, end: float, reason: str):
    """One phase-log row: family, phase, start, end, reason."""
    return {
        "family": state.family,
        "phase": CRAFT_WINDOW_PHASE,
        "start": start,
        "end": end,
        "reason": reason,
    }


def craft_window_points(value) -> dict | None:
    """`value` as a complete points read, or None: every scheduled skill must
    stand as a plain number, so a partial or junk read never counts."""
    if not isinstance(value, dict):
        return None
    out = {}
    for name in CRAFT_WINDOW_POINT_SKILLS:
        got = value.get(name)
        if isinstance(got, bool) or not isinstance(got, (int, float)):
            return None
        out[name] = int(got)
    return out


def _craft_window_closed_row(state: CraftWindow, row: dict, after) -> dict:
    """The close row with the points proof: before, after, gain, verdict.

    The verdict compares the two reads only. Either read missing is
    `unread` (gain None), never a gain nobody saw; a gain of zero or less is
    `no gain`, the failure box 4 names, and the row already carries the
    window's start and end as its time range.
    """
    before = craft_window_points(state.points_start)
    after = craft_window_points(after)
    gain = None
    verdict = CRAFT_WINDOW_VERDICT_UNREAD
    if before is not None and after is not None:
        gain = sum(after.values()) - sum(before.values())
        verdict = (
            CRAFT_WINDOW_VERDICT_GAIN if gain > 0 else CRAFT_WINDOW_VERDICT_NO_GAIN
        )
    return dict(
        row,
        points_before=before,
        points_after=after,
        gain=gain,
        verdict=verdict,
    )


def _craft_window_logged(state: CraftWindow, row: dict) -> tuple:
    """The state's log plus `row`, bounded to the newest CRAFT_WINDOW_LOG_KEEP."""
    return (tuple(state.log) + (row,))[-CRAFT_WINDOW_LOG_KEEP:]


def plan_craft_window(
    state: CraftWindow,
    facts: CraftWindowFacts,
    now: float,
    enabled: bool = True,
) -> CraftWindowPlan:
    """The window's next state at `now`, and the log row it wrote, if any.

    Off, and nothing moves. Standing: unchanged inside its interval while the
    crafter is on the roster; closed at the recorded deadline once `now`
    reaches it (however late the tick), or at `now` when the crafter's
    absence is observed before it. Idle: opens only with the crafter on the
    roster, no run, armed job or town errand under way, and the cool-down
    since the last window passed.
    """
    now = float(now)
    if not enabled:
        return CraftWindowPlan(state)
    if state.started is not None:
        if state.ends is None:
            # Incomplete data is not a window that ran: close it quietly and
            # invent neither an end time nor a reason for it.
            return CraftWindowPlan(replace(state, started=None, ends=None))
        if now < state.started:
            return CraftWindowPlan(state)
        if now < state.ends and state.crafter in facts.roster:
            return CraftWindowPlan(state)
        if now >= state.ends:
            end, reason = float(state.ends), CRAFT_WINDOW_REASON_LENGTH
        else:
            end, reason = now, CRAFT_WINDOW_REASON_GONE
        row = _craft_window_closed_row(
            state,
            _craft_window_row(state, float(state.started), end, reason),
            facts.points,
        )
        closed = CraftWindow(
            state.family,
            state.crafter,
            last_end=end,
            log=_craft_window_logged(state, row),
        )
        return CraftWindowPlan(closed, row)
    if (
        state.crafter not in facts.roster
        or facts.in_run
        or facts.armed
        or facts.town_active
    ):
        return CraftWindowPlan(state)
    if (
        state.last_end is not None
        and now - state.last_end < CRAFT_WINDOW_COOLDOWN_SECONDS
    ):
        return CraftWindowPlan(state)
    ends = now + CRAFT_WINDOW_MAX_SECONDS
    row = _craft_window_row(state, now, ends, CRAFT_WINDOW_REASON_OPENED)
    opened = CraftWindow(
        state.family,
        state.crafter,
        started=now,
        ends=ends,
        last_end=state.last_end,
        log=_craft_window_logged(state, row),
        points_start=craft_window_points(facts.points),
    )
    return CraftWindowPlan(opened, row)


def craft_window_protected(states, now: float) -> frozenset:
    """The crafters inside an open window at `now`."""
    return frozenset(s.crafter for s in states or () if craft_window_is_open(s, now))


def craft_window_barred(crafters, names) -> bool:
    """Whether `names` hold a protected crafter.

    The crafter is the family's head and walker, so a family-wide dungeon
    start or town errand would pull it even though the start names the whole
    family; the gates therefore ask family-wide, not for the crafter alone.
    """
    return bool(set(crafters or ()) & set(names or ()))


def craft_window_encode(state: CraftWindow) -> dict:
    """A CraftWindow as JSON for the memo store."""
    return {
        "crafter": state.crafter,
        "started": state.started,
        "ends": state.ends,
        "last_end": state.last_end,
        "log": list(state.log),
        "points_start": state.points_start,
    }


def craft_window_decode(family: str, value) -> CraftWindow:
    """The CraftWindow a memo value stored; anything unreadable is a fresh,
    idle state for the scheduled family (which protects nobody, the safe
    reading of data nobody can parse)."""

    def num(key):
        got = value.get(key) if isinstance(value, dict) else None
        if isinstance(got, bool) or not isinstance(got, (int, float)):
            return None
        return float(got)

    fresh = CraftWindow(family, CRAFT_WINDOW_SCHEDULE.get(family, ""))
    if not isinstance(value, dict):
        return fresh
    rows = value.get("log")
    log = ()
    if isinstance(rows, list):
        log = tuple(r for r in rows if isinstance(r, dict))[-CRAFT_WINDOW_LOG_KEEP:]
    return CraftWindow(
        family,
        CRAFT_WINDOW_SCHEDULE.get(family, ""),
        started=num("started"),
        ends=num("ends"),
        last_end=num("last_end"),
        log=log,
        points_start=craft_window_points(
            value.get("points_start") if isinstance(value, dict) else None
        ),
    )


def craft_window_page(rows, now: float) -> list:
    """The read the site shows: one entry per scheduled family in `rows`
    (memo rows, `value` JSON text or already decoded), sorted, each with its
    current phase, its window's timestamps, and its bounded log. Unreadable
    rows are skipped rather than shown as a window that never stood."""
    out = []
    for row in sorted(rows or (), key=lambda r: str(r.get("subject") or "")):
        family = str(row.get("subject") or "")
        if family not in CRAFT_WINDOW_SCHEDULE:
            continue
        value = row.get("value")
        if isinstance(value, str):
            try:
                value = json.loads(value or "{}")
            except (TypeError, ValueError):
                continue
        state = craft_window_decode(family, value)
        open_now = craft_window_is_open(state, now)
        out.append(
            {
                "family": family,
                "crafter": state.crafter,
                "phase": CRAFT_WINDOW_PHASE if open_now else CRAFT_WINDOW_IDLE,
                "since": state.started if open_now else state.last_end,
                "ends": state.ends if open_now else None,
                "last_end": state.last_end,
                "points_start": state.points_start if open_now else None,
                "log": list(state.log),
            }
        )
    return out
