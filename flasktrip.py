"""The flask trip: what an alchemist must hold before a flask is cast (#3765).

WHY THIS EXISTS. The guilds' master alchemists (Cave's Ugga at Alchemy 91 and
Bonkers' Uzza at 69, read live 2026-12-09) sit in the raid heads' families,
and while a Molten Core order stands, the family job is `raid:moltencore`,
so nothing crafts. The recorded decision (#3765, 2026-12-06) sends each of
them on a flask trip inside the finished-order gap: learn the recipe, earn
the skill, hold real reagents, and only then cast. This module is the trip's
decision layer: one alchemist, one recipe, facts in, the next step out. The
bridge pass that reads the facts and walks the trip is a later slice, the
same planner-first shape deathparty (#2277) shipped.

THE FOUR GATES, AND WHY THEY ARE A HEAD FIRST. A cast the worldserver would
refuse teaches nothing and, worse, reads as progress. Every gate below is a
fact a walk or a read can settle BEFORE the cast row is written:

    recipe   the alchemist holds the craft spell. THE SAVED TABLE CANNOT
             ANSWER THIS: `character_spell` misses a recipe granted at
             runtime (craft.py's infra#3695 header measured it, and
             recipebook.py states the rule), so `known` carries only
             worldserver-recorded proofs - a crafted line for the spell, or
             a `use` of the teaching item that was not refused as already
             known. Absent proof is treated as unlearned, and the refusal
             is cheap: the trip hunts or buys the recipe item, and the
             worldserver's own refusal stays the one referee.
    rank     the realm's own floor, not SkillLineAbility's grant rank: the
             teaching item's `RequiredSkillRank` for a recipe-item recipe
             and `trainer_spell.ReqSkillRank` for a trainer one, the same
             two-source read raidcraft.Consumable.floor documents.
    reagents the BAGS hold every reagent, not the bank and not the mail:
             DriveCraft casts against the real bags, so a trip that counted
             a bank stack would order a refused cast.
    lab      only when the recipe demands a spell focus. On this realm's
             md5-verified Spell.dbc no flask, elixir, potion or oil names
             one (raidcraft.Consumable.focus documents the measurement:
             Alchemy Lab is focus 663 and six other spells need it), so the
             three flasks below read focus 0 and no lab is demanded. The
             gate is still carried as data, because it is the field that
             would have to change if a realm rebuild ever made it true, and
             the tests exercise it both ways. The lab objects themselves
             were read live from the realm 2026-12-09: nine
             `gameobject_template` rows named Alchemy Lab, every one
             type GOOBER with data0 = 663, spawned on five maps.

NO INVENTED SUCCESS. Nothing here records a craft. The cast step is an order
the caller may write, and the only completion this route accepts is the
worldserver's own crafted record, read by the production pass the profession
loop already runs. A trip whose reagent counts this repo has never measured
stands down at the reagent gate rather than guess one, the same
grow-entry-by-entry rule craft.py's recipe table states. Fire Protection
Potion (7257) is the live case: spellreagents.json lacks it, raidcraft's
verified block covers its Greater sibling (17574) and not it, and
raidsupply's Make row carries classic's counts but marks them not yet
checked against the running worldserver - so its row carries no reagents
and the gate refuses it until a lane verifies them the way raidcraft's
block was made. Flask of Chromatic Resistance (17638) is left out of the
table altogether for the same reason.

PURE: facts in, a Step out. No MySQL, no clock, no Discord, no job writes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SOURCE = "flasktrip"

# SpellFocusObject.dbc id of the Alchemy Lab (raidcraft's measured block),
# confirmed live 2026-12-09: every gameobject_template row named Alchemy
# Lab on this realm is type GOOBER with data0 = 663.
ALCHEMY_LAB_FOCUS = 663

# The steps a trip can be in. LEARN and BUY name the recipebook routes (its
# `use` verb rides a cast row); HUNT is the recipe item this repo cannot buy,
# so the trip's group work finds one; TRAIN is the rank the floor asks;
# GATHER carries the bag shortfall; CAST is the only step that may write a
# cast, and STAND_DOWN is the honest refusal. The lab gate answers
# STAND_DOWN or CAST (with `aim` on the lab's spawn) - there is no separate
# lab step, because "go stand at the lab" is the cast's walk, not a state.
LEARN = "learn"
BUY = "buy"
HUNT = "hunt"
TRAIN = "train"
GATHER = "gather"
STAND_DOWN = "stand down"
CAST = "cast"


@dataclass(frozen=True)
class Trip:
    """One recipe the trip can serve, with the realm's own facts.

    `floor` is the realm's gate (raidcraft.Consumable.floor's two-source
    rule), NOT SkillLineAbility's grant rank, which reads 1 for almost every
    recipe and would let a bracket start three hundred points early.
    `focus` is Spell.dbc's RequiresSpellFocus, 0 for every flask, potion,
    elixir and oil measured on this realm. `reagents` is
    ((item entry, per-cast count), ...), EMPTY when this repo has never
    measured the counts - an empty tuple refuses rather than guesses.
    `vendor_recipe` is whether some vendor sells the teaching item, which
    makes the recipe a purchase instead of a hunt.
    """

    spell: int
    name: str
    item: int
    recipe_item: int
    floor: int
    focus: int = 0
    reagents: tuple = ()
    vendor_recipe: bool = False
    note: str = ""


# THE TRIPS. Every row's spell, item, name, floor and focus are
# raidcraft.CONSUMABLES' measured fields, restated here so a Trip is
# self-contained, and tests/test_flasktrip.py cross-holds every one of them to
# raidcraft so the two tables cannot drift. The reagents are raidcraft's
# md5-verified Spell.dbc block, entry by entry - the same read that settled
# raidgoals.RECIPES' reagent lines. Fire Protection Potion (7257) is the one
# row whose counts were never read: spellreagents.json lacks it, raidcraft's
# block covers its Greater sibling and not it, and raidsupply's Make row
# carries classic's counts (1x Small Flame Sac, 1x Fadeleaf, 1x Leaded Vial
# from the vendor) but marks them not yet checked against this realm's
# Spell.dbc, so its `reagents` stays empty and the reagent gate stands the
# trip down until a lane verifies them the way raidcraft's block was made.
# Flask of Chromatic Resistance (17638) is left out for the same reason:
# raidcraft's row names its rank and teaching item but its reagents were
# never read, and a trip with guessed reagents is a trip that gathers the
# wrong thing.
FIRE_PROTECTION_POTION = Trip(
    7257,
    "Fire Protection Potion",
    6049,
    6055,
    165,
    focus=0,
    reagents=(),
    vendor_recipe=True,
    note="the entry fire potion (raidsupply's low bracket). Recipe item "
    "6055, no trainer row, sold by vendors (15 silver); alchemy 165. "
    "raidsupply's Make row carries classic's counts - 1x Small Flame Sac "
    "(4402), 1x Fadeleaf (3818), 1x Leaded Vial (3372, vendor) - but marks "
    "them not yet checked against the running worldserver, so the reagent "
    "gate stands it down",
)
GREATER_FIRE_PROTECTION_POTION = Trip(
    17574,
    "Greater Fire Protection Potion",
    13457,
    13494,
    290,
    focus=0,
    reagents=((7068, 1), (13463, 1), (8925, 1)),
    vendor_recipe=False,
    note="absorbs 1950 fire damage - the Molten Core potion, the one "
    "raidgoals counts five of per member per night. Taught by Recipe: "
    "Greater Fire Protection Potion (item 13494, rank 290); no trainer "
    "row, and a looted copy is the only road to it (raidsupply's "
    "TOP_RECIPES: LBRS). Reagents are raidcraft's md5-verified block, the "
    "read that settled raidgoals' lines",
)
TRIPS: tuple = (
    FIRE_PROTECTION_POTION,
    GREATER_FIRE_PROTECTION_POTION,
    Trip(
        17635,
        "Flask of the Titans",
        13510,
        13519,
        300,
        focus=0,
        reagents=((8846, 7), (13423, 3), (13468, 1), (8925, 1)),
        vendor_recipe=False,
        note="+1200 health for two hours, survives death - the tank flask. "
        "Taught by Recipe: Flask of the Titans (item 13519); its "
        "Stonescale Oil reagent is itself raidcraft's 17551 craft",
    ),
    Trip(
        17636,
        "Flask of Distilled Wisdom",
        13511,
        13520,
        300,
        focus=0,
        reagents=((13463, 7), (13467, 3), (13468, 1), (8925, 1)),
        vendor_recipe=False,
        note="+2000 mana for two hours - the healer flask. Taught by "
        "Recipe: Flask of Distilled Wisdom (item 13520)",
    ),
    Trip(
        17637,
        "Flask of Supreme Power",
        13512,
        13521,
        300,
        focus=0,
        reagents=((13463, 7), (13465, 3), (13468, 1), (8925, 1)),
        vendor_recipe=False,
        note="+150 spell damage for two hours - the caster flask. Taught "
        "by Recipe: Flask of Supreme Power (item 13521)",
    ),
)


def trip_for(spell: int) -> Trip | None:
    """The trip for a craft spell, or None when the table does not carry it."""
    for trip in TRIPS:
        if trip.spell == int(spell):
            return trip
    return None


@dataclass(frozen=True)
class Alchemist:
    """The alchemist as the caller read them this pass.

    `known` holds spell ids with a worldserver-recorded proof only (a
    crafted line, or a teaching item's use that was not refused); an empty
    set is the honest start, never evidence of ignorance - see the module
    docstring for why `character_spell` is not the source. `bags` is item
    entry -> count in the bags, the only store the cast reads.
    """

    name: str
    skill: int = 0
    known: frozenset = frozenset()
    bags: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Lab:
    """A standing lab object the caller verified this pass: the focus id its
    gameobject_template data0 carries and the spawn a walk can aim at."""

    focus: int
    spawn: str = ""
    where: str = ""


@dataclass(frozen=True)
class Step:
    """The trip's next step. `kind` is one of the step words above; `short`
    carries ((entry, shortfall), ...) for a GATHER; `aim` names what a walk
    serves (a lab spawn for a lab cast). A CAST step's `why` names every
    gate it passed, so a reader can check the order against the facts."""

    kind: str
    why: str
    short: tuple = ()
    aim: str = ""


def _shortfall(trip: Trip, bags: dict) -> tuple:
    """((entry, shortfall), ...) for every reagent the bags are short of,
    entry order as the trip carries them (a fixed order a test pins)."""
    out = []
    for entry, per_cast in trip.reagents:
        held = int((bags or {}).get(entry, 0) or 0)
        if held < int(per_cast):
            out.append((entry, int(per_cast) - held))
    return tuple(out)


def decide(trip: Trip, alchemist: Alchemist, labs: tuple = ()) -> Step:
    """The trip's next step, first failed gate first.

    The gates run in one fixed order - recipe, rank, reagents, lab, cast -
    so a caller can never read two answers from one set of facts, and a
    test pins the order. The last gate is the only one that answers CAST,
    and only when the lab gate passes: a recipe demanding a focus stands
    down until a verified lab object stands in it.
    """
    if trip.spell not in (alchemist.known or frozenset()):
        held = int((alchemist.bags or {}).get(trip.recipe_item, 0) or 0)
        if held:
            return Step(
                LEARN,
                "%s does not hold %s yet, and the teaching item (entry %d) "
                "is in the bags, so the trip uses it and learns the recipe"
                % (alchemist.name, trip.name, trip.recipe_item),
            )
        if trip.vendor_recipe:
            return Step(
                BUY,
                "%s does not hold %s yet, and its recipe item (entry %d) is "
                "vendor-sold on this realm, so the trip buys it"
                % (alchemist.name, trip.name, trip.recipe_item),
            )
        return Step(
            HUNT,
            "%s does not hold %s yet, and its recipe item (entry %d) has no "
            "trainer and no vendor on this realm, so the trip hunts the drop"
            % (alchemist.name, trip.name, trip.recipe_item),
        )
    if int(alchemist.skill or 0) < trip.floor:
        return Step(
            TRAIN,
            "%s crafts %s at alchemy %d, under the realm's own floor of %d "
            "(the teaching item's RequiredSkillRank), so the trip trains "
            "the rank first" % (alchemist.name, trip.name, alchemist.skill, trip.floor),
        )
    if not trip.reagents:
        return Step(
            STAND_DOWN,
            "%s's reagent counts have never been read off this realm "
            "(spellreagents.json, raidcraft's block and raidsupply's notes "
            "all lack them), so the trip gathers nothing and casts nothing "
            "rather than invent a count" % trip.name,
        )
    short = _shortfall(trip, alchemist.bags)
    if short:
        return Step(
            GATHER,
            "%s is short of %d reagent(s) the cast eats from the bags: %s"
            % (
                alchemist.name,
                len(short),
                ", ".join("entry %d short %d" % pair for pair in short),
            ),
            short=short,
        )
    if trip.focus:
        lab = next(
            (one for one in (labs or ()) if int(one.focus) == int(trip.focus)), None
        )
        if lab is None:
            return Step(
                STAND_DOWN,
                "%s demands spell focus %d and no verified lab object stands "
                "in it this pass, so no cast is written" % (trip.name, trip.focus),
            )
        return Step(
            CAST,
            "%s holds %s, alchemy %d meets the floor of %d, every reagent "
            "is in the bags, and a verified lab (focus %d) stands at %s"
            % (
                alchemist.name,
                trip.name,
                alchemist.skill,
                trip.floor,
                lab.focus,
                lab.where or lab.spawn or "the verified lab",
            ),
            aim=lab.spawn,
        )
    return Step(
        CAST,
        "%s holds %s, alchemy %d meets the floor of %d, every reagent is in "
        "the bags, and the recipe demands no spell focus on this realm"
        % (alchemist.name, trip.name, alchemist.skill, trip.floor),
    )
