"""Molten Core supply (#275): what a raid night eats, the fire resistance each
role should wear, and what the guild corps makes or buys next to close the gap.

WHAT WAS ASKED FOR. Consumables per raid night of Molten Core (Greater Fire
Protection, Major Healing and Mana, Elixir of the Mongoose, a flask, Juju, food)
and fire resistance per role, tanks first; the guild's alchemists crafting the
potions, its gatherers feeding them, the auction house buying the rest within a
budget drawn from the guild bank, and all of it routed to the raiders who are
short. What a quest rewards or a vendor recipe teaches never goes to the
auction house (#778): on the dev realm it has no buyer and, since 2026-10-05,
no seller. Jev picks what to make or buy next (`raid_supply`).

WHAT THE REALM SAID (dev, read-only, 2026-09-23). Cave's forty raiders wore 10
fire resistance between them and held no Greater Fire Protection Potion and no
flask. Reagents come from the running worldserver's Spell.dbc (md5
543b9fe61355b6a77a01714d52fea2e5); recipe sources from `trainer_spell`,
`item_template`, `npc_vendor` and `creature_loot_template`:

    Greater Fire Protection  17574  Elemental Fire, Dreamfoil, Crystal Vial.
                                    Recipe 13494: no trainer, no vendor; drops
                                    in Lower Blackrock Spire (about 4 percent)
    Major Healing Potion     17556  2 Golden Sansam, Mountain Silversage, Vial.
                                    Trainer, rank 275; nearly every alchemist
                                    in the guild knows it
    Major Mana Potion        17580  3 Dreamfoil, 2 Icecap, Vial. Recipe 13501,
                                    sold by Magnus Frostwake for 3 gold
    Elixir of the Mongoose   17571  2 Mountain Silversage, 2 Plaguebloom, Vial.
                                    Recipe 13491, a drop
    The three flasks                Recipes 13519, 13521, 13520: boss drops in
                                    Upper Blackrock Spire, Scholomance and
                                    Stratholme
    Smoked Desert Dumplings  24801  Sandworm Meat; most of the guild's cooks
                                    know it
    Fire Protection Potion    7257  Small Flame Sac, Fadeleaf, Leaded Vial.
                                    Recipe 6055, Alchemy 165, sold for 15
                                    silver by Nandar Branson (Alliance,
                                    Hillsbrad) and Jeeda (Horde, Kalimdor);
                                    it stands in for the Greater potion
                                    until a guild crafter knows it (#892)
    Nightfin Soup            13931  Raw Nightfin Snapper, Refreshing Spring
                                    Water. Recipe 13945, Cooking 250, sold by
                                    Gikkix in Tanaris for 2 gold (#778)
    Juju Power, Juju Might          no vendor, no drop and no craft: the
                                    rewards of quests 4802 and 4806 at
                                    Witch Doctor Mau'ari in Everlook (#778)
    Wizardweave Leggings     18421  16 fire resistance. 4 Bolt of Runecloth,
                                    Dream Dust, Rune Thread; many tailors know it

EVERY PER-RAIDER NUMBER AND EVERY RESISTANCE TARGET IS A CONVENTION, as
raidgoals.py says of its own: Molten Core gates nobody on either. They are here
so the Raid tab has something to count against and the corps something to work
toward, and they are named constants so a reader can move them.

PURE MODULE: rows in, a plan and sentences out. The bridge reads the facts,
asks Jev, and writes the rows a step names through the corps' own runner. The
only verbs used are ones the module already has: walk-to-vendor,
walk-to-mailbox, `send` and `take-item` letters, a cast of a known recipe, `use`
of a carried recipe, an auction `buy`, `guild bank withdraw`, and the playerbot
equip command. Never a give, never a GM command.
"""

from __future__ import annotations

import functools
import hashlib
from dataclasses import dataclass, replace
from datetime import datetime, timezone

import auction
import classreagents
import classic
import armory
import fireplan
import guildcorps
import guildroute
import jev
import jev_choices
import purse
import raidlineup
import restsupply
import workorders

SOURCE = "raidsupply"
KIND = "raid_supply"

ALCHEMY = guildcorps.ALCHEMY
TAILORING = guildcorps.TAILORING
COOKING = guildcorps.COOKING

# The corps role that works each trade (guildcorps.ROLES).
ROLE_OF_SKILL = {ALCHEMY: "alchemist", TAILORING: "tailor", COOKING: "cook"}
ROLE_SKILL_WORDS = {ALCHEMY: "alchemy", TAILORING: "tailoring", COOKING: "cooking"}

# ---------------------------------------------------------------------------
# WHO A RAIDER IS, FOR THE PURPOSE OF A SHOPPING LIST.

TANK = "tank"
HEALER = "healer"
PHYSICAL = "physical"
CASTER = "caster"
MAIN_TANK = "main tank"
ROLE_ORDER = (TANK, HEALER, PHYSICAL, CASTER)

WARRIOR, PALADIN, HUNTER, ROGUE, PRIEST = 1, 2, 3, 4, 5
DEATH_KNIGHT, SHAMAN, MAGE, WARLOCK, DRUID = 6, 7, 8, 9, 11
# A damage dealer of these classes hits things; the rest cast.
PHYSICAL_CLASSES = frozenset({WARRIOR, PALADIN, HUNTER, ROGUE, DEATH_KNIGHT})
# A physical damage dealer that still spends mana.
MANA_PHYSICAL = frozenset({PALADIN, HUNTER})
# Cloth is these classes' own armor; anyone else gives up armor to wear it.
CLOTH_CLASSES = frozenset({PRIEST, MAGE, WARLOCK})


def role_of(lineup_role: str, class_id, raid_role: str = "") -> str:
    """tank, healer, physical or caster, from raidlineup's role, the talent
    tree's role where the lineup read one (a Shadow priest casts, an
    Enhancement shaman hits), and the class otherwise."""
    if lineup_role in (TANK, HEALER):
        return lineup_role
    if raid_role in ("melee", "ranged"):
        return PHYSICAL
    if raid_role == "caster":
        return CASTER
    return PHYSICAL if int(class_id or 0) in PHYSICAL_CLASSES else CASTER


@dataclass(frozen=True)
class Raider:
    """One placed raider, as the lineup and the paper doll read it."""

    name: str
    role: str
    class_id: int = 0
    main_tank: bool = False
    family: bool = False
    fire: int = 0  # worn fire resistance, summed
    worn_fire: tuple = ()  # (equipment slot, fire resistance) per worn item

    def slot_fire(self, slot) -> int:
        return sum(int(f) for s, f in self.worn_fire if int(s) == int(slot))


def _worn_fire(fire_rows, book=None) -> dict:
    """name -> ((equipment slot, fire resistance), ...) off the worn items."""
    active_book = armory.default_item_book() if book is None else book
    worn: dict = {}
    for row in fire_rows or ():
        name = str(row.get("name") or "")
        fire = armory.fire_resistance(row, active_book)
        if fire > 0:
            worn.setdefault(name, []).append((int(row.get("slot") or 0), fire))
    return worn


def raiders_from_lineup(lineup, classes, fire_rows=(), family=()) -> list:
    """Raider rows from a raidlineup result.

    `classes` maps a name to its class id; `fire_rows` are worn items with
    `name`, `slot` and `fire_res`. The main tank is the one the lineup named
    (raidlineup.MAIN_TANK), else the first tank it placed.
    """
    placed = [
        m
        for group in (lineup or {}).get("groups") or ()
        for m in group.get("members") or ()
        if str(m.get("name") or "")
    ]
    named = any(m.get("duty") == MAIN_TANK for m in placed)
    worn = _worn_fire(fire_rows)
    out, main_taken = [], False
    for member in placed:
        name = str(member.get("name"))
        role = role_of(
            member.get("role", "dps"),
            classes.get(name),
            str(member.get("raid_role") or ""),
        )
        main = (
            member.get("duty") == MAIN_TANK
            if named
            else role == TANK and not main_taken
        )
        main_taken = main_taken or main
        items = tuple(worn.get(name, ()))
        out.append(
            Raider(
                name=name,
                role=role,
                class_id=int(classes.get(name) or 0),
                main_tank=main,
                family=name in set(family or ()),
                fire=sum(f for _, f in items),
                worn_fire=items,
            )
        )
    return out


# ---------------------------------------------------------------------------
# WHAT A NIGHT EATS.


@dataclass(frozen=True)
class Make:
    """One craft that makes a supply, as the realm measured it.

    `reagents` are gathered or looted (entry, count) pairs, posted in by the
    guild; `vendor` are (entry, count, copper each) pairs a vendor sells.
    `recipe_item` is the item that teaches the craft, 0 for a trainer recipe;
    `recipe_price` is its vendor price, 0 when no vendor sells it;
    `recipe_skill` is the skill the recipe asks before it can be learned
    (`item_template.RequiredSkillRank`), 0 when unread. `recipe_vendors` are
    the RecipeVendors that sell the recipe, one per side; when named, a
    crafter buys only from its own side's, on the map it stands on.
    """

    spell: int
    skill: int
    reagents: tuple
    vendor: tuple = ()
    recipe_item: int = 0
    recipe_price: int = 0
    recipe_skill: int = 0
    recipe_vendors: tuple = ()


@dataclass(frozen=True)
class RecipeVendor:
    """A vendor that sells a recipe, and the side it serves (auction.team_of).

    The module walks only to a vendor whose faction will deal with the
    character, so a crafter of the other side would be refused at the counter.
    """

    team: str
    name: str
    map_id: int
    where: str


@dataclass(frozen=True)
class QuestSource:
    """A quest whose reward is a supply, as the world database has it (#778).

    `turn_in` are (entry, count) pairs the quest takes, and `title` is both
    the quest's name and the name of the item it takes (each E'ko quest is
    named for its E'ko); `reward` is how many of the supply one turn-in
    gives. The quest is repeatable.
    """

    quest: int
    title: str
    giver: str
    where: str
    turn_in: tuple
    reward: int
    min_level: int

    def said(self, name) -> str:
        return (
            "the reward for quest %d (%s): %d %s turned in to %s in %s, level %d and up, for %d %s"
            % (
                self.quest,
                self.title,
                sum(int(n) for _, n in self.turn_in),
                self.title,
                self.giver,
                self.where,
                self.min_level,
                self.reward,
                name,
            )
        )


@dataclass(frozen=True)
class Supply:
    """One thing a Molten Core night eats, per raider of each role."""

    entry: int
    name: str
    per_role: tuple  # (tank, healer, physical, caster)
    make: Make | None = None
    source: str = ""
    quest: QuestSource | None = None
    # The supply whose want this one fills while no guild crafter knows that
    # supply's craft and nobody carries its recipe (#892); 0 for none.
    stands_in: int = 0

    def per_raider(self, raider: Raider) -> int:
        count = dict(zip(ROLE_ORDER, self.per_role)).get(raider.role, 0)
        if self.entry == MAJOR_MANA and raider.role == PHYSICAL:
            return MANA_FOR_PHYSICAL if raider.class_id in MANA_PHYSICAL else 0
        return int(count)


CRYSTAL_VIAL = (8925, 1, 2500)
LEADED_VIAL = (3372, 1, 200)
SMALL_FLAME_SAC, FADELEAF = 4402, 3818
SPRING_WATER = (159, 1, 25)
# Basic Campfire (spell 818) burns one Simple Wood and needs Flint and Tinder
# carried. A trade goods vendor sells the wood for 38 copper in the 3.3.5
# item_template; a cook short of it buys a few fires' worth (#1897).
BASIC_CAMPFIRE, SIMPLE_WOOD, FLINT_AND_TINDER = 818, 4470, 4471
SIMPLE_WOOD_PRICE, CAMPFIRE_WOOD_BUY = 38, 5
RAW_NIGHTFIN_SNAPPER = 13759
ELEMENTAL_FIRE, DREAMFOIL, GOLDEN_SANSAM = 7068, 13463, 13464
MOUNTAIN_SILVERSAGE, PLAGUEBLOOM, ICECAP = 13465, 13466, 13467
BLACK_LOTUS, GROMSBLOOD, STONESCALE_OIL = 13468, 8846, 13423
SUNGRASS, THORIUM_ORE = 8838, 10620
SANDWORM_MEAT, BOLT_OF_RUNECLOTH, DREAM_DUST, RUNE_THREAD = 20424, 14048, 11176, 14341
GREATER_FIRE_PROTECTION, MAJOR_HEALING, MAJOR_MANA = 13457, 13446, 13444
COMBAT_HEALING, COMBAT_MANA = 18839, 18841
SUPERIOR_HEALING, SUPERIOR_MANA = 3928, 13443
GREATER_ARCANE_ELIXIR, ELIXIR_OF_GIANTS, GREATER_STONESHIELD_POTION = 13454, 9206, 13455
FIRE_PROTECTION = 6049
FIRE_PROTECTION_RECIPE = 6055
# Healing and mana potions that count toward the night's healing/mana supply
# (#2425), weighted by average heal/mana (Major 1400/1800 vs Combat/Superior
# 800/1200).
HEALING_POTIONS = frozenset({MAJOR_HEALING, COMBAT_HEALING, SUPERIOR_HEALING})
MANA_POTIONS = frozenset({MAJOR_MANA, COMBAT_MANA, SUPERIOR_MANA})
HONOR_POTIONS = frozenset({COMBAT_HEALING, COMBAT_MANA})
HEALING_EQUIV = {MAJOR_HEALING: 1400, COMBAT_HEALING: 800, SUPERIOR_HEALING: 800}
MANA_EQUIV = {MAJOR_MANA: 1800, COMBAT_MANA: 1200, SUPERIOR_MANA: 1200}
# Honor potion purchase constants (ExtendedCost 2354 = 1 honor, FlagsExtra 4 +
# BuyPrice 1000 = 10 silver, unlimited stock at both faction officers, #2425).
HONOR_POTION_PRICE_HONOR = 1
HONOR_POTION_PRICE_COPPER = 1000
# As many as a character may hold (item_template.maxcount), in one bag slot.
HONOR_POTION_TARGET = 10
HONOR_POTION_VENDORS = {
    "alliance": {
        "npc": 12781,
        "name": "Master Sergeant Biggins",
        "map_id": 0,
        "zone_id": 1519,
    },
    "horde": {
        "npc": 12793,
        "name": "Brave Stonehide",
        "map_id": 1,
        "zone_id": 1637,
    },
}


def needs_mana_potion(class_id, tree: str = "") -> bool:
    """Whether a raid seat is a healer or caster that buys Combat Mana Potions (#2425)."""
    cid = int(class_id or 0)
    if cid in (PRIEST, MAGE, WARLOCK):
        return True
    if cid in (PALADIN, SHAMAN, DRUID):
        return str(tree or "").strip().lower() not in (
            "protection",
            "retribution",
            "enhancement",
            "feral",
            "feral combat",
        )
    return False


def potion_have(entry: int, have: dict | None) -> int:
    """Effective count held toward `entry`: healing/mana stand-ins weighted by
    what they heal/restore relative to the Major potion (#2425)."""
    entry = int(entry)
    stock = have or {}
    if entry == MAJOR_HEALING:
        total = sum(int(stock.get(e, 0)) * w for e, w in HEALING_EQUIV.items())
        return total // HEALING_EQUIV[MAJOR_HEALING]
    if entry == MAJOR_MANA:
        total = sum(int(stock.get(e, 0)) * w for e, w in MANA_EQUIV.items())
        return total // MANA_EQUIV[MAJOR_MANA]
    return int(stock.get(entry, 0))


# Either fire potion is the night's fire protection (raidready.FIRE_PROTECTION).
FIRE_PER_ROLE = (4, 2, 2, 2)
EASTERN_KINGDOMS, KALIMDOR = 0, 1
MANA_FOR_PHYSICAL = 2

# THE NIGHT, per raider, in the order the heuristic works it: the fire potion
# first because Ragnaros is the night's wall, then the potions every role
# drinks, then the flasks, the elixir, food and Juju.
SUPPLIES = (
    Supply(
        GREATER_FIRE_PROTECTION,
        "Greater Fire Protection Potion",
        FIRE_PER_ROLE,
        Make(
            17574,
            ALCHEMY,
            ((ELEMENTAL_FIRE, 1), (DREAMFOIL, 1)),
            (CRYSTAL_VIAL,),
            13494,
        ),
        "Recipe 13494: no trainer and no vendor; it drops from Firebrand "
        "Invokers and Pyromancers in Lower Blackrock Spire (about 4 percent) "
        "and from a world-drop table, else the auction house",
    ),
    # THE VENDOR RECIPE STANDS IN FOR THE DROP (#892). Neither guild has an
    # alchemist at the Greater recipe's 290, and the recipe drops about 4
    # percent of the time in Lower Blackrock Spire, so until a guild crafter
    # knows spell 17574 the night's fire protection want is this potion's.
    # Spell 7257's reagents are classic's Spell.dbc entry, not yet checked
    # against the running worldserver's; the recipe, its 15 silver, its Alchemy
    # 165 and its two vendors as #892 read them from `item_template` and
    # `npc_vendor`; the Leaded Vial's 200 copper in LEADED_VIAL is the same
    # price craft_supply.py's REAGENT table holds for item 3372, which its
    # docstring records as the live world's item_template BuyPrice.
    Supply(
        FIRE_PROTECTION,
        "Fire Protection Potion",
        FIRE_PER_ROLE,
        Make(
            7257,
            ALCHEMY,
            ((SMALL_FLAME_SAC, 1), (FADELEAF, 1)),
            (LEADED_VIAL,),
            FIRE_PROTECTION_RECIPE,
            1500,
            165,
            (
                RecipeVendor(
                    "alliance", "Nandar Branson", EASTERN_KINGDOMS, "Hillsbrad"
                ),
                RecipeVendor("horde", "Jeeda", KALIMDOR, "Kalimdor"),
            ),
        ),
        "Recipe 6055 is sold for 15 silver by Nandar Branson (Alliance, "
        "Hillsbrad) and Jeeda (Horde, Kalimdor) and asks Alchemy 165; it "
        "stands in for the Greater potion until a guild crafter knows that",
        stands_in=GREATER_FIRE_PROTECTION,
    ),
    Supply(
        MAJOR_HEALING,
        "Major Healing Potion",
        (5, 2, 3, 2),
        Make(
            17556,
            ALCHEMY,
            ((GOLDEN_SANSAM, 2), (MOUNTAIN_SILVERSAGE, 1)),
            (CRYSTAL_VIAL,),
        ),
        "a trainer teaches it at Alchemy 275",
    ),
    Supply(
        MAJOR_MANA,
        "Major Mana Potion",
        (0, 5, 0, 3),
        Make(
            17580,
            ALCHEMY,
            ((DREAMFOIL, 3), (ICECAP, 2)),
            (CRYSTAL_VIAL,),
            13501,
            30000,
            recipe_skill=295,
        ),
        "Recipe 13501 is sold by Magnus Frostwake for 3 gold and drops from "
        "Darkmaster Gandling",
    ),
    Supply(
        13510,
        "Flask of the Titans",
        (1, 0, 0, 0),
        Make(
            17635,
            ALCHEMY,
            ((GROMSBLOOD, 7), (STONESCALE_OIL, 3), (BLACK_LOTUS, 1)),
            (CRYSTAL_VIAL,),
            13519,
        ),
        "Recipe 13519 drops from General Drakkisath (3 percent)",
    ),
    Supply(
        13511,
        "Flask of Distilled Wisdom",
        (0, 1, 0, 0),
        Make(
            17636,
            ALCHEMY,
            ((DREAMFOIL, 7), (ICECAP, 3), (BLACK_LOTUS, 1)),
            (CRYSTAL_VIAL,),
            13520,
        ),
        "Recipe 13520 drops from Balnazzar (3 percent)",
    ),
    Supply(
        13512,
        "Flask of Supreme Power",
        (0, 0, 0, 1),
        Make(
            17637,
            ALCHEMY,
            ((DREAMFOIL, 7), (MOUNTAIN_SILVERSAGE, 3), (BLACK_LOTUS, 1)),
            (CRYSTAL_VIAL,),
            13521,
        ),
        "Recipe 13521 drops from Ras Frostwhisper (4 percent)",
    ),
    Supply(
        13452,
        "Elixir of the Mongoose",
        (1, 0, 1, 0),
        Make(
            17571,
            ALCHEMY,
            ((MOUNTAIN_SILVERSAGE, 2), (PLAGUEBLOOM, 2)),
            (CRYSTAL_VIAL,),
            13491,
        ),
        "Recipe 13491 drops from Legashi and Jadefire Rogues (about 4 percent)",
    ),
    Supply(
        GREATER_ARCANE_ELIXIR,
        "Greater Arcane Elixir",
        (0, 0, 0, 1),
        Make(
            17573,
            ALCHEMY,
            ((DREAMFOIL, 3), (MOUNTAIN_SILVERSAGE, 1)),
            (CRYSTAL_VIAL,),
        ),
        "trainer teaches it at Alchemy 285",
    ),
    Supply(
        ELIXIR_OF_GIANTS,
        "Elixir of Giants",
        (0, 0, 1, 0),
        Make(
            11472,
            ALCHEMY,
            ((SUNGRASS, 1), (GROMSBLOOD, 1)),
            (CRYSTAL_VIAL,),
            9298,
        ),
        "Recipe 9298: world drop or auction house",
    ),
    Supply(
        GREATER_STONESHIELD_POTION,
        "Greater Stoneshield Potion",
        (1, 0, 0, 0),
        Make(
            17570,
            ALCHEMY,
            ((STONESCALE_OIL, 2), (THORIUM_ORE, 1)),
            (CRYSTAL_VIAL,),
            13490,
        ),
        "Recipe 13490: world drop or auction house",
    ),
    Supply(
        20452,
        "Smoked Desert Dumplings",
        (2, 0, 2, 0),
        Make(24801, COOKING, ((SANDWORM_MEAT, 1),)),
        "a quest teaches it, and most of the guild's cooks know it; Sandworm "
        "Meat drops in Silithus",
    ),
    # Spell 18243 and its reagents read from the worldserver's Spell.dbc
    # (md5 543b9fe61355b6a77a01714d52fea2e5); the recipe, its price, its
    # Cooking 250 and its one vendor from `item_template` and `npc_vendor`
    # on 2026-10-10 (#778).
    Supply(
        13931,
        "Nightfin Soup",
        (0, 2, 0, 2),
        Make(
            18243,
            COOKING,
            ((RAW_NIGHTFIN_SNAPPER, 1),),
            (SPRING_WATER,),
            13945,
            20000,
            250,
        ),
        "Recipe 13945 is sold by Gikkix in Tanaris for 2 gold and asks Cooking "
        "250; Raw Nightfin Snapper is fished",
    ),
    # QUEST REWARDS, NOT AUCTION LOTS (#778). Read from `quest_template`,
    # `quest_template_addon` (SpecialFlags 1, repeatable) and
    # `creature_queststarter` on 2026-10-10.
    Supply(
        12451,
        "Juju Power",
        (1, 0, 1, 0),
        None,
        "E'ko drops from the Winterfall furbolgs in Winterspring",
        QuestSource(
            4802,
            "Winterfall E'ko",
            "Witch Doctor Mau'ari",
            "Everlook",
            ((12431, 3),),
            3,
            55,
        ),
    ),
    Supply(
        12460,
        "Juju Might",
        (0, 0, 1, 0),
        None,
        "E'ko drops from the Frostmaul giants in Winterspring",
        QuestSource(
            4806,
            "Frostmaul E'ko",
            "Witch Doctor Mau'ari",
            "Everlook",
            ((12436, 3),),
            3,
            55,
        ),
    ),
)
SUPPLY_BY_ENTRY = {s.entry: s for s in SUPPLIES}


# The fire potion lines; the night wants one of them, and the fire gear after it.
FIRE_POTIONS = frozenset({GREATER_FIRE_PROTECTION, FIRE_PROTECTION})

# A seat can hold the guild's whole night of these and another seat can still
# be short, so the hand-out shares them even when the line is not short.
# Either fire potion fills the one fire want.
HANDOUT_POTIONS = frozenset({MAJOR_HEALING, MAJOR_MANA}) | FIRE_POTIONS

# THE RAID RECIPES NO VENDOR SELLS (#893): recipe item -> the craft spell it
# teaches, in the night's order (the fire potion first). A looted copy is the
# only road to each craft, so guildrun sends a 52-and-up group toward a door
# that drops one nobody in its guild knows, and clearance never sells one.
DROP_RECIPES = {
    s.make.recipe_item: s.make.spell
    for s in SUPPLIES
    if s.make and s.make.recipe_item and not s.make.recipe_price
}

# The four rare TOP drop recipes (#2420): Greater Fire Protection Potion
# (LBRS), Flask of the Titans (UBRS), Flask of Supreme Power (Scholomance),
# and Flask of Distilled Wisdom (Stratholme live).
TOP_RECIPES = (
    (13494, "Recipe: Greater Fire Protection Potion", 17574),
    (13519, "Recipe: Flask of the Titans", 17635),
    (13521, "Recipe: Flask of Supreme Power", 17637),
    (13520, "Recipe: Flask of Distilled Wisdom", 17636),
)


def top_recipes(knowers: dict, carriers=None) -> list:
    """Per-family acquisition status for the four TOP Molten Core recipes."""
    carriers = carriers or {}
    rows = []
    for entry, name, spell in TOP_RECIPES:
        who_knows = sorted(set(knowers.get(spell, ())))
        who_holds = sorted(set(carriers.get(entry, ())))
        acquired = bool(who_knows or who_holds)
        parts = []
        if who_knows:
            parts.append("known by %s" % ", ".join(who_knows))
        if who_holds:
            parts.append("held by %s" % ", ".join(who_holds))
        detail = "; ".join(parts) if parts else "not acquired"
        rows.append(
            {
                "entry": entry,
                "name": name,
                "spell": spell,
                "acquired": acquired,
                "knowers": who_knows,
                "carriers": who_holds,
                "line": "%s: %s" % (name, detail),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# FIRE RESISTANCE, PER ROLE. The Ragnaros tank first, as classic guilds asked
# (raidgoals' own range tops out at the same 200); other tanks next, because
# one of them takes over when the first dies; healers second. The numbers live
# in fireplan, which also plans the piece each seat gets next (#759).
FIRE_TARGET = fireplan.FIRE_TARGET


def fire_target(raider: Raider) -> int:
    if raider.main_tank:
        return FIRE_TARGET[MAIN_TANK]
    return FIRE_TARGET.get(raider.role, 0)


@dataclass(frozen=True)
class FireGear:
    """A fire resistance piece the guild can make, and who it is meant for."""

    entry: int
    name: str
    fire: int
    slot: int  # the equipment slot it goes in (EQUIPMENT_SLOT_*)
    make: Make
    wearers: frozenset


LEGS = 6
FIRE_GEAR = (
    FireGear(
        14132,
        "Wizardweave Leggings",
        16,
        LEGS,
        Make(
            18421,
            TAILORING,
            ((BOLT_OF_RUNECLOTH, 4), (DREAM_DUST, 1)),
            ((RUNE_THREAD, 1, 5000),),
        ),
        CLOTH_CLASSES,
    ),
)
FIRE_GEAR_BY_ENTRY = {g.entry: g for g in FIRE_GEAR}

# WHERE THE REST OF THE FIRE RESISTANCE COMES FROM, and why the corps does not
# make it. Said on the page so a tank's gap has a named road.
FIRE_ROADS = (
    "Enchant Cloak - Fire Resistance (+7): many of the guild's enchanters know "
    "it, but no executor applies an enchantment to another character's cloak",
    "Flarecore gloves, mantle, leggings and robe (tailoring): Fiery Core and "
    "Lava Core drop inside Molten Core, and the patterns are Thorium "
    "Brotherhood's, so they follow the first clears",
    fireplan.IRON_ROAD,
    "the auction house: no fire resistance piece worth wearing is listed",
    "a paladin's Fire Resistance Aura in the tank's group, which gear totals "
    "here do not count",
)

# ---------------------------------------------------------------------------
# THE PLAN.

MAKE = "make"
LEARN = "learn"
VENDOR_RECIPE = "vendor recipe"
QUEST = "quest"
BUY = "buy"
ROUTES = (MAKE, LEARN, VENDOR_RECIPE, QUEST, BUY)


@dataclass(frozen=True)
class Line:
    """One supply against the night: wanted, held, short, and how it closes."""

    entry: int
    name: str
    want: int
    have: int
    route: str
    said: str
    makers: tuple = ()

    @property
    def short(self) -> int:
        return max(0, self.want - self.have)


@dataclass(frozen=True)
class FireLine:
    raider: Raider
    target: int

    @property
    def short(self) -> int:
        return max(0, self.target - self.raider.fire)

    @property
    def seat(self) -> str:
        return MAIN_TANK if self.raider.main_tank else self.raider.role

    @functools.cached_property
    def plan(self) -> fireplan.FirePlan:
        """The seat's fire resistance plan (#759): the next piece out of its
        class's tank set or the by-slot list, and where it comes from."""
        r = self.raider
        return fireplan.plan(r.name, self.seat, r.class_id, r.worn_fire)

    @property
    def next_said(self) -> str:
        nxt = self.plan.next
        return "" if nxt is None else nxt.said


def standing_in(knowers, carriers=None) -> frozenset:
    """The stand-in supplies in force (#892): those whose `stands_in` supply,
    the one stood in for, is a make whose spell no guild crafter knows and
    whose recipe item nobody carries. The stand-in's own make is not read
    here; `make` below is the supply it stands in for."""
    out = set()
    for supply in SUPPLIES:
        if not supply.stands_in:
            continue
        make = SUPPLY_BY_ENTRY[supply.stands_in].make
        if not (knowers or {}).get(make.spell) and not (carriers or {}).get(
            make.recipe_item
        ):
            out.add(supply.entry)
    return frozenset(out)


def _wanted(supply, standing) -> bool:
    if supply.stands_in:
        return supply.entry in standing
    return not any(SUPPLY_BY_ENTRY[e].stands_in == supply.entry for e in standing)


def night_wants(raiders, standing=frozenset()) -> dict:
    """entry -> {raider name: count} for one night, only counts above zero.

    `standing` are the stand-in supplies in force (`standing_in`): each takes
    the want of the supply it stands in for, which then wants nothing.
    """
    out = {}
    for supply in SUPPLIES:
        if not _wanted(supply, standing):
            continue
        for raider in raiders or ():
            n = supply.per_raider(raider)
            if n > 0:
                out.setdefault(supply.entry, {})[raider.name] = n
    return out


def _route(make, knowers, carriers, vendor_recipes) -> str:
    if make is None:
        return BUY
    if knowers:
        return MAKE
    if carriers:
        return LEARN
    if make.recipe_item and make.recipe_price and make.recipe_item in vendor_recipes:
        return VENDOR_RECIPE
    return BUY


def _route_said(supply, route, knowers, short) -> str:
    if not short:
        return "stocked for the night"
    if route == MAKE:
        return "%d %s it: %s" % (
            len(knowers),
            "knows" if len(knowers) == 1 else "know",
            ", ".join(sorted(knowers)[:3]) + (" and more" if len(knowers) > 3 else ""),
        )
    if route == LEARN:
        return "a guild member carries the recipe and learns it first"
    if route == VENDOR_RECIPE:
        role = ROLE_OF_SKILL.get(supply.make.skill, "crafter")
        return "a %s buys the recipe at a vendor first; %s" % (role, supply.source)
    if route == QUEST:
        return "%s; %s" % (supply.quest.said(supply.name), supply.source)
    return "bought on the auction house within the guild's budget; " + supply.source


def supply_lines(raiders, have, knowers, carriers=None, vendor_recipes=()) -> list:
    """One Line per supply the night wants, in the heuristic's order.

    `have` maps an entry to what the guild holds of it; `knowers` maps a craft
    spell to the names who know it; `carriers` maps a recipe item to the names
    carrying one; `vendor_recipes` are recipe items a vendor on some crafter's
    map sells.
    """
    wants = night_wants(raiders, standing_in(knowers, carriers))
    lines = []
    for supply in SUPPLIES:
        want = sum((wants.get(supply.entry) or {}).values())
        if not want:
            continue
        make = supply.make
        who = tuple(sorted((knowers or {}).get(make.spell, ()))) if make else ()
        held = tuple((carriers or {}).get(make.recipe_item, ())) if make else ()
        route = (
            QUEST
            if supply.quest is not None
            else _route(make, who, held, frozenset(vendor_recipes or ()))
        )
        got = potion_have(supply.entry, have)
        lines.append(
            Line(
                supply.entry,
                supply.name,
                want,
                got,
                route,
                _route_said(supply, route, who, max(0, want - got)),
                who,
            )
        )
    return lines


def fire_lines(raiders) -> list:
    """Every raider with a fire resistance target, main tank first."""
    rows = [FireLine(r, fire_target(r)) for r in raiders or () if fire_target(r)]
    order = {TANK: 0, HEALER: 1}
    rows.sort(
        key=lambda f: (
            not f.raider.main_tank,
            order.get(f.raider.role, 2),
            -f.short,
            f.raider.name,
        )
    )
    return rows


# ---------------------------------------------------------------------------
# JEV: WHAT TO MAKE OR BUY NEXT.
#
# One Choice per guild per pass over the actionable options: make or buy each
# short supply, and make each fire resistance piece somebody short can wear.
# The heuristic takes the first actionable one in SUPPLIES order, with the fire
# gear after the fire potion. ACT by default above FOCUS_THRESHOLD; below it,
# or with no answer, the heuristic's focus stands. The focus only reorders the
# corps' steps and the auction's shopping list; it never adds a step the
# heuristic would not also take.

FOCUS_THRESHOLD = 0.6


def option_for(line) -> str:
    if isinstance(line, FireGear):
        return "fire:%d" % line.entry
    if line.route == QUEST:
        return "quest:%d" % line.entry
    return "%s:%d" % ("buy" if line.route == BUY else "make", line.entry)


def _verb(line) -> str:
    if line.route == BUY:
        return "buy on the auction house"
    if line.route == QUEST:
        return "earn by quest %d" % SUPPLY_BY_ENTRY[line.entry].quest.quest
    return "craft"


def options(lines, fire, gear_wanted) -> list:
    """(option, sentence) in the heuristic's order; only what is short."""
    out = []
    for line in lines:
        if line.short:
            verb = _verb(line)
            out.append(
                (
                    option_for(line),
                    "%s %d more %s (%d held of %d wanted)"
                    % (verb, line.short, line.name, line.have, line.want),
                )
            )
        if line.entry in FIRE_POTIONS:
            for gear in gear_wanted:
                short = [
                    f.raider.name
                    for f in fire
                    if f.short and f.raider.class_id in gear.wearers
                ]
                out.append(
                    (
                        option_for(gear),
                        "craft %s (%d fire resistance) for %s"
                        % (gear.name, gear.fire, ", ".join(short[:4])),
                    )
                )
    return out


def heuristic_focus(opts) -> str:
    return opts[0][0] if opts else ""


def policy(environ=None) -> jev.Policy:
    return jev.policy(
        KIND, environ=environ, default_mode=jev.ACT, default_threshold=FOCUS_THRESHOLD
    )


def question(guild, lines, fire, opts, budget_left):
    """(state, questions) for "what should the guild make or buy next"."""
    state = {
        "guild": guild,
        "raid": "Molten Core, one night, forty raiders",
        "supplies": [
            {
                "item": line.name,
                "wanted": line.want,
                "held": line.have,
                "route": line.route,
            }
            for line in lines
        ],
        "fire_resistance": [
            {
                "raider": f.raider.name,
                "role": "main tank" if f.raider.main_tank else f.raider.role,
                "worn": f.raider.fire,
                "target": f.target,
                "next_piece": f.next_said or "none planned",
            }
            for f in fire[:10]
        ],
        "auction_budget_copper": int(budget_left),
    }
    criteria = dict(opts)
    instructions = (
        "`guild` is a World of Warcraft guild preparing its first night in "
        "Molten Core. `supplies` is what the night needs against what the guild "
        "holds, and how each can be closed (make: a guild crafter knows the "
        "recipe; quest: a raider earns it from a quest; buy: only the auction "
        "house has it). `fire_resistance` is what "
        "each tank and healer wears against the target for Ragnaros, and the "
        "next piece its plan names. Choose the "
        "one thing the guild should make or buy next: what most raises the "
        "chance the raid succeeds, given what can actually be made and the "
        "auction budget."
    )
    return state, {"next": jev.choice(instructions, criteria)}


@dataclass(frozen=True)
class SupplyJudgment(jev_choices.DungeonJudgment):
    """One raid_supply choice, shaped for overseer_jev_judgment."""

    kind: str = KIND

    @property
    def signature(self) -> tuple:
        """What has to change for a new record to be worth writing."""
        return (
            self.heuristic,
            self.jev,
            self.jev and round(self.confidence or 0, 2),
            self.acted,
        )

    def line(self) -> str:
        answer = (
            "jev=%s conf=%.2f" % (self.jev, self.confidence or 0.0)
            if self.jev
            else "jev=-"
        )
        return (
            "raid supply: guild=%s focus=%s; kind=%s heuristic=%s %s status=%s "
            "latency_ms=%d mode=%s acted=%s facts=%r"
            % (
                self.subject,
                self.chosen,
                self.kind,
                self.heuristic,
                answer,
                self.status,
                self.latency_ms,
                self.mode,
                self.acted,
                self.facts,
            )
        )


async def ask(client, guild, lines, fire, opts, budget_left, rule):
    """The raid_supply judgment, or None when there is nothing to choose."""
    pick = heuristic_focus(opts)
    if rule.mode == jev.OFF or len(opts) < 2:
        return None
    facts = "; ".join("%s %d/%d" % (line.name, line.have, line.want) for line in lines)[
        :1000
    ]
    base = SupplyJudgment(
        subject=str(guild)[:12] or "?",
        heuristic=pick,
        heuristic_why="the first short supply in the night's order, the fire "
        "potion and fire gear first",
        mode=rule.mode,
        status="",
        facts=facts,
    )
    state, questions = question(guild, lines, fire, opts, budget_left)
    outcome = await client.ask(KIND, state, questions)
    if outcome.answers is None:
        return replace(base, status=outcome.status, latency_ms=outcome.latency_ms)
    answer = outcome.answers["next"]
    offered = {o for o, _ in opts}
    return replace(
        base,
        status=outcome.status,
        latency_ms=outcome.latency_ms,
        model=outcome.model,
        jev=answer.choice,
        confidence=answer.confidence,
        probabilities=answer.probabilities,
        acted=rule.acted(
            pick, answer.choice, answer.confidence, can_act=answer.choice in offered
        ),
    )


def focus_of(judgment, opts) -> str:
    """The option the plan works first: Jev's where it acted, else the heuristic's."""
    pick = heuristic_focus(opts)
    if judgment is None or judgment.acted != jev.JEV:
        return pick
    return judgment.jev


def _focused(items, focus, key):
    """`items` with the focused one moved to the front, the rest in order."""
    first = [i for i in items if key(i) == focus]
    return first + [i for i in items if key(i) != focus]


# ---------------------------------------------------------------------------
# THE STEPS. A crafter's step is the first of: post a finished item to the
# raider who needs it most, collect letters, learn a carried recipe, buy a
# vendor recipe, craft, buy the vendor's reagent, or ask the guild by post for
# the gathered ones. Built from guildcorps' own Step and Row, so the bridge
# runs them with the corps' runner, walks and cooldowns.

CRAFT_BATCH = 10
STEPS_PER_GUILD = 4
LETTERS_PER_GUILD = 2
COOLDOWN_MINUTES = {
    "craft": 5,
    "learn": 30,
    "buy": 120,
    "collect": 30,
    "post": 30,
    "supply": 120,
    "equip": 60,
}


def source_for(action, key) -> str:
    return "%s:%s:%d" % (SOURCE, action, int(key))


def _walk(action, key, cap) -> guildcorps.Row:
    return guildcorps.Row(
        "mail",
        guildroute.mailbox_walk_command(cap),
        "",
        source_for(action + "-walk", key),
    )


def _stack(member, entry):
    held = [h for h in member.carried if int(h.entry) == int(entry)]
    return max(held, key=lambda h: (int(h.count), -int(h.guid))) if held else None


def _can_make(member, make) -> int:
    if make.spell not in member.known:
        return 0
    counts = [member.count(e) // int(n) for e, n in make.reagents]
    counts += [member.count(e) // int(n) for e, n, _ in make.vendor]
    return min(counts) if counts else 0


def _gathered_casts(member, make) -> int:
    counts = [member.count(e) // int(n) for e, n in make.reagents]
    return min(counts) if counts else 0


def post_step(crafter, entry, name, recipients, cap, stack=None):
    """Post one stack to the first raider still short.

    `recipients` are (name, gap) in order. There is no split verb, so the whole
    stack goes; the craft batch is sized to the gaps, which keeps it close.
    `stack` is the one to send when the caller already chose a spare stack.
    Otherwise the largest stack of `entry` goes, which is the crafter's path.
    A spare stack of the other fire potion keeps that potion's own name.
    """
    chosen = _stack(crafter, entry) if stack is None else stack
    if chosen is None:
        return None
    posted = int(chosen.entry)
    supply = SUPPLY_BY_ENTRY.get(posted)
    posted_name = name
    if supply is not None and posted != int(entry):
        posted_name = supply.name
    taker = next((n for n, _ in recipients if n != crafter.name), None)
    if taker is None:
        return None
    return guildcorps.Step(
        crafter.name,
        "post",
        posted,
        "raid supply: %s posts %d %s to %s, who is short for Molten Core"
        % (crafter.name, int(chosen.count), posted_name, taker),
        rows=(
            guildcorps.Row(
                "mail",
                "send item:%d subject:%s" % (int(chosen.guid), posted_name[:40]),
                taker,
                source_for("post", posted),
            ),
        ),
        walk=_walk("post", posted, cap),
    )


def collect_step(member, entries, cap):
    ready = [x for x in member.mail if x.ready and int(x.entry) in entries]
    if not ready:
        return None
    return guildcorps.Step(
        member.name,
        "collect",
        int(ready[0].entry),
        "raid supply: %s walks to a mailbox to collect %d letter(s) for the raid"
        % (member.name, min(len(ready), 6)),
        rows=tuple(
            guildcorps.Row(
                "mail",
                "take-item mail:%d item:%d" % (int(x.mail_id), int(x.guid)),
                "",
                source_for("collect", x.entry),
            )
            for x in ready[:6]
        ),
        walk=_walk("collect", ready[0].entry, cap),
    )


def _buy_step(member, entry, count, price, what, cap):
    ceiling = (
        int(price)
        * int(count)
        * guildcorps.BUY_CEILING_NUM
        // guildcorps.BUY_CEILING_DEN
    )
    return guildcorps.Step(
        member.name,
        "buy",
        entry,
        "raid supply: %s walks to a vendor to buy %d %s" % (member.name, count, what),
        rows=(
            guildcorps.Row(
                "buy",
                "entry:%d count:%d max:%d" % (entry, count, ceiling),
                "",
                source_for("buy", entry),
            ),
        ),
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor item:%d%s" % (entry, guildroute.errand_cap_word(cap)),
            "",
            source_for("buy-walk", entry),
        ),
    )


def own_recipe_vendor(make, member):
    """The RecipeVendor of the member's own side, or None (an unread race).

    Matching the member's team is the point: RecipeVendor's note says a vendor
    of the other side refuses the character, so only the same-team vendor is
    one it can buy from."""
    team = auction.team_of(member.race)
    return next((v for v in make.recipe_vendors if team and v.team == team), None)


def _campfire_lacks(crafter) -> list:
    """The campfire's reagent and tool the crafter does not carry, by name."""
    return [
        what
        for entry, what in (
            (FLINT_AND_TINDER, "Flint and Tinder"),
            (SIMPLE_WOOD, "Simple Wood"),
        )
        if crafter.count(entry) < 1
    ]


def _cook_step(crafter, make, name, n, vendors, cap):
    """One campfire, then `n` casts while it burns (#1897), or the wood's buy.

    The bridge writes every row `repeat` times, so a cook batch keeps repeat 1
    and lists its casts: one fire row, then one row per dish. Without the
    campfire's tool, or without wood no vendor here sells, there is no step,
    so a fire the server refuses is never written pass after pass."""
    lacks = _campfire_lacks(crafter)
    if lacks == ["Simple Wood"] and SIMPLE_WOOD in vendors:
        return _buy_step(
            crafter,
            SIMPLE_WOOD,
            CAMPFIRE_WOOD_BUY,
            SIMPLE_WOOD_PRICE,
            "Simple Wood",
            cap,
        )
    if lacks:
        return None
    cast = guildcorps.Row("cast", str(make.spell), "", source_for("craft", make.spell))
    return guildcorps.Step(
        crafter.name,
        "craft",
        make.spell,
        "raid supply: %s crafts %d %s for Molten Core" % (crafter.name, n, name),
        rows=(
            guildcorps.Row(
                "cast", str(BASIC_CAMPFIRE), "", source_for("craft", make.spell)
            ),
            *(cast,) * n,
        ),
        repeat=1,
    )


def craft_step(crafter, make, name, want, vendors, cap):
    """The crafter's own step toward `want` more of this make, or None."""
    if make.spell not in crafter.known:
        held = _stack(crafter, make.recipe_item) if make.recipe_item else None
        if held is not None:
            return guildcorps.Step(
                crafter.name,
                "learn",
                make.recipe_item,
                "raid supply: %s learns %s from the recipe it carries"
                % (crafter.name, name),
                rows=(
                    guildcorps.Row(
                        "cast",
                        "use guid:%d" % int(held.guid),
                        "",
                        source_for("learn", make.recipe_item),
                    ),
                ),
            )
        if (
            make.recipe_price
            and make.recipe_item in vendors
            and crafter.skill(make.skill)[0] >= make.recipe_skill
        ):
            if crafter.money is not None and (
                crafter.money
                < make.recipe_price + purse.recipe_purse_floor(crafter.level)
            ):
                return None
            if not make.recipe_vendors:
                return _buy_step(
                    crafter,
                    make.recipe_item,
                    1,
                    make.recipe_price,
                    "the %s recipe" % name,
                    cap,
                )
            # Same side (own_recipe_vendor) and same continent, else a note.
            seller = own_recipe_vendor(make, crafter)
            if seller is not None and seller.map_id == crafter.map_id:
                return replace(
                    _buy_step(crafter, make.recipe_item, 1, make.recipe_price, "", cap),
                    said="raid supply: %s: %s buys Recipe: %s from %s in %s"
                    % (crafter.guild, crafter.name, name, seller.name, seller.where),
                )
        return None
    n = min(_can_make(crafter, make), CRAFT_BATCH, max(1, int(want)))
    if n > 0 and make.skill == COOKING:
        return _cook_step(crafter, make, name, n, vendors, cap)
    if n > 0:
        return guildcorps.Step(
            crafter.name,
            "craft",
            make.spell,
            "raid supply: %s crafts %d %s for Molten Core" % (crafter.name, n, name),
            rows=(
                guildcorps.Row(
                    "cast", str(make.spell), "", source_for("craft", make.spell)
                ),
            ),
            repeat=n,
        )
    casts = min(_gathered_casts(crafter, make), CRAFT_BATCH, max(1, int(want)))
    for entry, per, price in make.vendor:
        if casts > 0 and crafter.count(entry) < casts * per and entry in vendors:
            count = casts * per - crafter.count(entry)
            return _buy_step(
                crafter, entry, count, price, VENDOR_NAMES.get(entry, "reagents"), cap
            )
    return None


def letters_for(crafter, make, want, members, busy, room, recent, cap) -> list:
    """Letters from guildmates carrying the gathered reagents the crafter lacks."""
    casts = min(CRAFT_BATCH, max(1, int(want)))
    steps = []
    for entry, per in make.reagents:
        lacking = casts * int(per) - crafter.count(entry) - crafter.incoming(entry)
        if lacking <= 0:
            continue
        asked = (recent or {}).get(("to:" + crafter.name, "supply", int(entry)))
        if asked is not None and asked < COOLDOWN_MINUTES["supply"]:
            continue
        senders = sorted(
            (
                m
                for m in members
                if m.name != crafter.name
                and not m.family
                and m.online
                and m.name not in busy
                and not classic.stands_outside(m)
                and m.count(entry) > 0
            ),
            key=lambda m: (-m.count(entry), m.name),
        )
        for sender in senders:
            if lacking <= 0 or len(steps) >= room:
                break
            stack = _stack(sender, entry)
            steps.append(
                guildcorps.Step(
                    sender.name,
                    "supply",
                    entry,
                    "raid supply: %s posts %d of item %d to %s for the raid's potions"
                    % (sender.name, int(stack.count), entry, crafter.name),
                    rows=(
                        guildcorps.Row(
                            "mail",
                            "send item:%d subject:For the raid" % int(stack.guid),
                            crafter.name,
                            source_for("supply", entry),
                        ),
                    ),
                    walk=_walk("supply", entry, cap),
                )
            )
            busy.add(sender.name)
            lacking -= int(stack.count)
    return steps


def equip_step(raider_member, raider, gear):
    """A raider off the family puts on a fire resistance piece it carries."""
    stack = _stack(raider_member, gear.entry)
    if stack is None or raider.family or raider.class_id not in gear.wearers:
        return None
    if raider.slot_fire(gear.slot) >= gear.fire or raider.fire >= fire_target(raider):
        return None
    return guildcorps.Step(
        raider.name,
        "equip",
        gear.entry,
        "raid supply: %s puts on %s for %d fire resistance"
        % (raider.name, gear.name, gear.fire),
        rows=(
            guildcorps.Row(
                "bot", "e Hitem:%d:0" % gear.entry, "", source_for("equip", gear.entry)
            ),
        ),
    )


def _cooling(step, recent) -> bool:
    minutes = COOLDOWN_MINUTES.get(step.action, 30)
    age = (recent or {}).get((step.holder, step.action, int(step.key)))
    if age is not None and age < minutes:
        return True
    if step.action == "collect":
        # A collect the module refused for bag room waits as long as a corps
        # collect does (#2925): the bags stay full until something sells.
        full = (recent or {}).get(
            (step.holder, guildcorps.FULL_BAGS_COLLECT, int(step.key))
        )
        return full is not None and full < guildcorps.FULL_BAGS_COLLECT_MINUTES
    return False


@dataclass(frozen=True)
class GuildFacts:
    """One guild's facts for the supply plan, as the bridge read them."""

    guild: str
    members: tuple  # guildcorps.Member, every member of the guild
    raiders: tuple  # Raider
    posts: tuple  # guildcorps.Post
    vendors_by_map: dict
    seat_reagents: dict | None = None
    seat_drink: dict | None = None
    known_spells: dict | None = None
    guild_bank_reagents: dict | None = None
    guild_bank_drink: int = 0
    spell_reagents: dict | None = None


def guild_facts(guild, members, worn_rows, posts, vendors_by_map) -> GuildFacts:
    """One guild's GuildFacts from every family guild's corps Members.

    The raiders are the lineup the Raid tab shows, chosen by
    raidlineup.build_lineup over the same members with the family guaranteed.
    """
    crew = [m for m in members or () if m.guild == guild]
    names = {m.name for m in crew}
    family = {m.name for m in crew if m.family}
    lineup = raidlineup.build_lineup(
        [
            {
                "name": m.name,
                "level": m.level,
                "class_id": m.class_id,
                "talent_spells": m.talent_spells,
            }
            for m in crew
        ],
        guaranteed=family,
    )
    raiders = raiders_from_lineup(
        lineup,
        {m.name: m.class_id for m in crew},
        [r for r in worn_rows or () if r.get("name") in names],
        family,
    )
    return GuildFacts(
        guild, tuple(crew), tuple(raiders), tuple(posts), vendors_by_map or {}
    )


def with_seat_supply(facts: GuildFacts, extra: dict | None) -> GuildFacts:
    """Attach measured per-seat reagent, drink and spell rows to `facts`."""
    read = extra or {}
    if not any(
        k in read
        for k in (
            "seat_reagents",
            "seat_drink",
            "known_spells",
            "bank_reagents",
            "bank_drink",
            "spell_reagents",
        )
    ):
        return facts
    guild = facts.guild
    return replace(
        facts,
        seat_reagents=read.get("seat_reagents"),
        seat_drink=read.get("seat_drink"),
        known_spells=read.get("known_spells"),
        guild_bank_reagents=(read.get("bank_reagents") or {}).get(guild),
        guild_bank_drink=int((read.get("bank_drink") or {}).get(guild) or 0),
        spell_reagents=read.get("spell_reagents"),
    )


@dataclass(frozen=True)
class SupplyPlan:
    guild: str
    lines: tuple
    fire: tuple
    steps: tuple = ()
    notes: tuple = ()
    reagents: tuple = ()
    drink: tuple = ()


def fire_potion_lines(lines):
    """The night's fire potion supply lines, whichever potion stands in.

    The want sits on the Greater potion while a guild crafter knows its spell
    or carries its recipe, and on the vendor-recipe stand-in otherwise (#892,
    `standing_in`), so either entry can carry the shortfall. The two places
    that ask for a work order, this module's `fire_potion_orders` and the
    bridge's `_request_fire_potion_order`, both read the potion here (#486),
    so the two cannot ask for different ones.
    """
    return [line for line in lines or () if line.entry in FIRE_POTIONS]


def fire_potion_orders(lines):
    """The night's fire potion shortfalls as work orders, one per potion.

    The first intake for work orders (#1487): a consumable order for what the
    guilds are short of the night's fire potion (#486: whichever potion the
    supply works with, not only the Greater), requested by this module, or []
    when the night is not short. `standing_in` is per guild, so one guild's
    lines can name the Greater while another guild's name the stand-in; a
    potion short in any guild gets its own order (the first short line's
    count; the bridge's reconcile holds the open order at every guild's
    shortfall summed, #1873). workorderstore.request keeps one open order
    per item, so a potion asked twice is asked once.
    """
    out, seen = [], set()
    for line in fire_potion_lines(lines):
        if not line.short or line.name in seen:
            continue
        seen.add(line.name)
        out.append(workorders.consumable(line.name, line.short, requested_by=SOURCE))
    return out


def with_letters(members, letter_rows) -> list:
    """The members with the raid's letters added to what the corps read.

    The corps reads letters for its crew only; a raider's letters (the potions
    the corps posted it) come from `letter_rows`, which carry the receiver's
    `name`. A letter the member already has is not added twice.
    """
    extra = {}
    for row in letter_rows or ():
        letter = guildcorps.Letter(
            int(row.get("mail_id") or 0),
            int(row.get("item_guid") or 0),
            int(row.get("entry") or 0),
            int(row.get("count") or 1),
            bool(int(row.get("ready") or 0)),
        )
        extra.setdefault(str(row.get("name") or ""), []).append(letter)
    out = []
    for m in members or ():
        seen = {(x.mail_id, x.guid) for x in m.mail}
        more = tuple(
            x for x in extra.get(m.name, ()) if (x.mail_id, x.guid) not in seen
        )
        out.append(replace(m, mail=tuple(m.mail) + more) if more else m)
    return out


def hold_back(money_rows, ledger_rows) -> list:
    """guildbank.plan_deposits rows with each master's unspent raid gold held back.

    A master that withdrew gold for the raid and has not spent it yet would
    otherwise deposit it straight back at the next vault visit.
    """
    out = []
    for row in money_rows or ():
        name = str(row.get("name") or "")
        kept = reserve(*ledger(ledger_rows, name))
        if kept:
            row = dict(row, money=max(0, int(row.get("money") or 0) - kept))
        out.append(row)
    return out


def have_from(members) -> dict:
    """entry -> what the guild carries of it, and what is in its letters."""
    out = {}
    for m in members:
        for h in m.carried:
            out[int(h.entry)] = out.get(int(h.entry), 0) + int(h.count)
        for x in m.mail:
            out[int(x.entry)] = out.get(int(x.entry), 0) + int(x.count)
    return out


def _knowers(members, posts) -> dict:
    """craft spell -> names of the corps' crafters who know it."""
    posted = {p.name: p.role for p in posts}
    out = {}
    for m in members:
        role = posted.get(m.name)
        for make in _makes():
            if role == ROLE_OF_SKILL.get(make.skill) and make.spell in m.known:
                out.setdefault(make.spell, []).append(m.name)
    return out


def _makes():
    return [s.make for s in SUPPLIES if s.make] + [g.make for g in FIRE_GEAR]


def _covering(entry) -> frozenset:
    """Entries that fill the same night want as `entry`.

    Either fire protection potion fills the one fire want; Combat and Superior
    healing/mana potions count toward Major Healing/Mana (#2425). Everything
    else counts only as itself.
    """
    entry = int(entry)
    if entry in FIRE_POTIONS:
        return FIRE_POTIONS
    if entry in HEALING_POTIONS:
        return HEALING_POTIONS
    if entry in MANA_POTIONS:
        return MANA_POTIONS
    return frozenset({entry})


def _toward(member, entry) -> int:
    """Carried plus incoming of every entry that fills `entry`'s want."""
    if member is None:
        return 0
    return sum(member.count(e) + member.incoming(e) for e in _covering(entry))


def _own_keep(entry, member, wants) -> int:
    """How many of this want the member still needs once mail on the way counts.

    A name the night does not want any of keeps nothing. What is left in the
    bags after a post has to cover whatever the incoming mail does not.
    """
    need = 0
    for covered in _covering(entry):
        need = max(need, int((wants.get(covered) or {}).get(member.name, 0)))
    incoming = sum(member.incoming(e) for e in _covering(entry))
    return max(0, need - incoming)


def _spare_stack(member, entry, keep):
    """The largest carried stack in the cover whose removal leaves `keep`.

    There is no split verb, so a stack that would drop the holder under its
    own share stays. None when every stack is that kind.
    """
    cover = _covering(entry)
    held = [h for h in member.carried if int(h.entry) in cover and int(h.count) > 0]
    total = sum(int(h.count) for h in held)
    spare = [h for h in held if total - int(h.count) >= int(keep)]
    if not spare:
        return None
    return max(spare, key=lambda h: (int(h.count), -int(h.guid)))


def _recipients(entry, raiders, members_by_name, standing=frozenset()) -> list:
    """(name, gap) for raiders still short of `entry`: the main tank, then
    tanks, healers and the rest, the biggest gap first inside each.

    Either fire potion counts toward the one fire want.
    """
    wants = night_wants(raiders, standing).get(entry) or {}
    order = {TANK: 0, HEALER: 1, PHYSICAL: 2, CASTER: 3}
    short = []
    for r in raiders:
        m = members_by_name.get(r.name)
        gap = int(wants.get(r.name, 0)) - _toward(m, entry)
        if gap > 0:
            short.append((not r.main_tank, order.get(r.role, 4), -gap, r.name))
    return [(name, -neg) for _, _, neg, name in sorted(short)]


def _gear_recipients(gear, raiders, members_by_name) -> list:
    """(name, 1) for raiders under their fire target who can wear `gear`, would
    gain from it, and have none on the way."""
    out = []
    for f in fire_lines(raiders):
        r = f.raider
        m = members_by_name.get(r.name)
        on_way = (m.count(gear.entry) + m.incoming(gear.entry)) if m else 0
        if (
            f.short
            and r.class_id in gear.wearers
            and r.slot_fire(gear.slot) < gear.fire
            and not on_way
        ):
            out.append((r.name, 1))
    return out


def _crafters(role, members, posts, busy):
    names = [p.name for p in posts if p.role == role]
    by = {m.name: m for m in members}
    return [
        by[n]
        for n in names
        if n in by
        and by[n].online
        and n not in busy
        and not classic.stands_outside(by[n])
    ]


def _work_item(make, name, entry, recipients, facts, busy, recent, cap, room):
    """Steps for one supply or gear piece: a crafter's own step, else letters."""
    role = ROLE_OF_SKILL.get(make.skill)
    want = sum(gap for _, gap in recipients) or 1
    crafters = _crafters(role, facts.members, facts.posts, busy)
    # A crafter who knows the craft first, then one carrying the recipe.
    crafters.sort(
        key=lambda m: (
            make.spell not in m.known,
            _stack(m, make.recipe_item) is None,
            m.name,
        )
    )
    steps, notes = [], []
    for crafter in crafters:
        vendors = frozenset((facts.vendors_by_map or {}).get(crafter.map_id, ()))
        step = post_step(crafter, entry, name, recipients, cap)
        step = step or collect_step(crafter, SUPPLY_ENTRIES, cap)
        step = step or craft_step(crafter, make, name, want, vendors, cap)
        if step is not None and not _cooling(step, recent):
            busy.add(crafter.name)
            return [step], notes
        if step is not None:
            notes.append(
                "%s's %s for %s waits out its cooldown"
                % (crafter.name, step.action, name)
            )
            continue
        if make.spell in crafter.known and room > 0:
            letters = [
                s
                for s in letters_for(
                    crafter, make, want, facts.members, busy, room, recent, cap
                )
                if not _cooling(s, recent)
            ]
            if letters:
                return letters, notes
        notes.append(_why_not(crafter, make, name, facts.members))
    if not crafters:
        notes.append("no %s is free to make %s" % (role, name))
    return steps, notes


# The reagents by name, for the sentence that says which one the guild lacks.
REAGENT_NAMES = {
    ELEMENTAL_FIRE: "Elemental Fire",
    DREAMFOIL: "Dreamfoil",
    GOLDEN_SANSAM: "Golden Sansam",
    MOUNTAIN_SILVERSAGE: "Mountain Silversage",
    PLAGUEBLOOM: "Plaguebloom",
    ICECAP: "Icecap",
    BLACK_LOTUS: "Black Lotus",
    GROMSBLOOD: "Gromsblood",
    STONESCALE_OIL: "Stonescale Oil",
    SUNGRASS: "Sungrass",
    THORIUM_ORE: "Thorium Ore",
    RAW_NIGHTFIN_SNAPPER: "Raw Nightfin Snapper",
    SANDWORM_MEAT: "Sandworm Meat",
    BOLT_OF_RUNECLOTH: "Bolt of Runecloth",
    DREAM_DUST: "Dream Dust",
    SMALL_FLAME_SAC: "Small Flame Sac",
    FADELEAF: "Fadeleaf",
}


# What a vendor reagent is called in the step's sentence.
VENDOR_NAMES = {
    CRYSTAL_VIAL[0]: "vials",
    LEADED_VIAL[0]: "vials",
    RUNE_THREAD: "thread",
    SPRING_WATER[0]: "spring water",
}


def _why_not(crafter, make, name, members) -> str:
    """Why a crafter took no step toward `name`: the recipe, or which reagent."""
    skill = crafter.skill(make.skill)[0]
    if make.spell not in crafter.known and skill < make.recipe_skill:
        return "%s has %s %d of the %d the %s recipe asks" % (
            crafter.name,
            ROLE_SKILL_WORDS.get(make.skill, "skill"),
            skill,
            make.recipe_skill,
            name,
        )
    if make.spell not in crafter.known and make.recipe_vendors:
        seller = own_recipe_vendor(make, crafter)
        if seller is None:
            return "%s's side is not read, so no vendor of the %s recipe is named" % (
                crafter.name,
                name,
            )
        if seller.map_id != crafter.map_id:
            return "%s buys the %s recipe from %s in %s, on another continent" % (
                crafter.name,
                name,
                seller.name,
                seller.where,
            )
    if make.spell not in crafter.known:
        if (
            make.recipe_price
            and crafter.money is not None
            and crafter.money
            < make.recipe_price + purse.recipe_purse_floor(crafter.level)
        ):
            return "%s is short of gold for the %s recipe" % (crafter.name, name)
        return "%s does not know %s and carries no recipe for it" % (crafter.name, name)
    lacks = _campfire_lacks(crafter) if make.skill == COOKING else []
    if lacks and _can_make(crafter, make) > 0:
        return "%s holds what %s takes but no %s for the campfire" % (
            crafter.name,
            name,
            " or ".join(lacks),
        )
    missing = [
        REAGENT_NAMES.get(e, "item %d" % e)
        for e, n in make.reagents
        if sum(m.count(e) + m.incoming(e) for m in members) < int(n)
    ]
    if missing:
        return "%s knows %s, but nobody in the guild holds %s" % (
            crafter.name,
            name,
            " or ".join(missing),
        )
    return (
        "%s knows %s; the reagents are with members who cannot post them this pass"
        % (
            crafter.name,
            name,
        )
    )


def handout_steps(
    lines, facts, by_name, busy, recent, cap, room, standing=frozenset()
) -> list:
    """Post spare raid potions, then a short supply, then fire gear.

    Family bags stay with the family passes. Anyone else may post a stack of
    a healing, mana or fire protection potion, and a seated raider posts one
    only when the stacks left behind still cover that seat's own night. The
    guild total can already match the night and a seat can still be short.
    Either fire potion fills that one want, so a spare Greater stack can go
    to a seat short of the stand-in. Other supplies, and the fire gear, are
    still posted only by a member off the raid. One step per supply, at most
    `room`.
    """
    raiding = {r.name for r in facts.raiders}
    wants = night_wants(facts.raiders, standing)
    wanted = []
    seen = set()
    for line in lines:
        if int(line.entry) in HANDOUT_POTIONS:
            cover = _covering(line.entry)
            if cover in seen:
                continue
            seen.add(cover)
            wanted.append((int(line.entry), line.name, True))
        elif line.short:
            wanted.append((int(line.entry), line.name, False))
    wanted += [(g.entry, g.name, False) for g in FIRE_GEAR]
    steps = []
    for entry, name, potion in wanted:
        if len(steps) >= room:
            break
        gear = FIRE_GEAR_BY_ENTRY.get(entry)
        recipients = (
            _gear_recipients(gear, facts.raiders, by_name)
            if gear
            else _recipients(entry, facts.raiders, by_name, standing)
        )
        if not recipients:
            continue
        if potion:
            ranked = []
            for m in facts.members:
                if (
                    m.family
                    or not m.online
                    or m.name in busy
                    or classic.stands_outside(m)
                ):
                    continue
                stack = _spare_stack(m, entry, _own_keep(entry, m, wants))
                if stack is None:
                    continue
                carried = sum(m.count(e) for e in _covering(entry))
                ranked.append((m, stack, carried))
            ranked.sort(key=lambda item: (-item[2], item[0].name))
            holders = [(m, stack) for m, stack, _carried in ranked]
        else:
            holders = [
                (m, None)
                for m in sorted(
                    (
                        m
                        for m in facts.members
                        if m.name not in raiding
                        and not m.family
                        and m.online
                        and m.name not in busy
                        and not classic.stands_outside(m)
                        and m.count(entry) > 0
                    ),
                    key=lambda m: (-m.count(entry), m.name),
                )
            ]
        for holder, stack in holders:
            step = post_step(holder, entry, name, recipients, cap, stack)
            if step is not None and not _cooling(step, recent):
                steps.append(step)
                busy.add(holder.name)
                break
    return steps


SUPPLY_ENTRIES = frozenset(
    {s.entry for s in SUPPLIES}
    | HONOR_POTIONS
    | {g.entry for g in FIRE_GEAR}
    | {
        e
        for m in [s.make for s in SUPPLIES if s.make] + [g.make for g in FIRE_GEAR]
        for e, _ in m.reagents
    }
    | {
        e
        for m in [s.make for s in SUPPLIES if s.make] + [g.make for g in FIRE_GEAR]
        for e, _, _ in m.vendor
    }
    | {s.make.recipe_item for s in SUPPLIES if s.make and s.make.recipe_item}
    # The campfire's wood and tool, so a cook's own count and the wood's
    # vendors are read (#1897).
    | {SIMPLE_WOOD, FLINT_AND_TINDER}
)
SUPPLY_SPELLS = frozenset(
    m.spell for m in [s.make for s in SUPPLIES if s.make] + [g.make for g in FIRE_GEAR]
)


def plan_guild(
    facts, recent, busy, focus="", cap=guildroute.MAIL_RUN_YARDS
) -> SupplyPlan:
    """One guild's supply plan this pass: lines for the page, steps to run.

    `busy` is shared with the corps' own plan and is added to, so no member
    takes two steps. `focus` is the option Jev (or the heuristic) put first.
    """
    by_name = {m.name: m for m in facts.members}
    have = have_from(facts.members)
    knowers = _knowers(facts.members, facts.posts)
    carriers = {}
    for m in facts.members:
        for h in m.carried:
            carriers.setdefault(int(h.entry), []).append(m.name)
    vendor_recipes = (
        frozenset().union(*(facts.vendors_by_map or {}).values())
        if facts.vendors_by_map
        else frozenset()
    )
    lines = supply_lines(facts.raiders, have, knowers, carriers, vendor_recipes)
    standing = standing_in(knowers, carriers)
    fire = fire_lines(facts.raiders)
    steps, notes = [], []

    # Raiders first: a raider carrying fire gear it should wear puts it on, and
    # one with letters from the corps collects them. Neither needs a crafter.
    for raider in facts.raiders:
        member = by_name.get(raider.name)
        if member is None or raider.family or not member.online or raider.name in busy:
            continue
        if classic.stands_outside(member):
            continue
        step = None
        for gear in FIRE_GEAR:
            step = step or equip_step(member, raider, gear)
        step = step or collect_step(member, SUPPLY_ENTRIES, cap)
        if step is not None and not _cooling(step, recent):
            steps.append(step)
            busy.add(raider.name)
        if len(steps) >= STEPS_PER_GUILD // 2:
            break

    steps.extend(
        handout_steps(
            lines,
            facts,
            by_name,
            busy,
            recent,
            cap,
            STEPS_PER_GUILD - len(steps),
            standing,
        )
    )

    work = []
    for line in lines:
        supply = SUPPLY_BY_ENTRY[line.entry]
        if line.short and supply.make is not None and line.route != BUY:
            work.append((option_for(line), supply.make, supply.name, supply.entry))
        if line.entry in FIRE_POTIONS:
            for gear in FIRE_GEAR:
                work.append((option_for(gear), gear.make, gear.name, gear.entry))
    work = _focused(work, focus, key=lambda w: w[0])
    letters = 0
    for _option, make, name, entry in work:
        if len(steps) >= STEPS_PER_GUILD:
            break
        gear = FIRE_GEAR_BY_ENTRY.get(entry)
        recipients = (
            _gear_recipients(gear, facts.raiders, by_name)
            if gear
            else _recipients(entry, facts.raiders, by_name, standing)
        )
        if not recipients:
            continue
        taken, said = _work_item(
            make,
            name,
            entry,
            recipients,
            facts,
            busy,
            recent,
            cap,
            LETTERS_PER_GUILD - letters,
        )
        steps.extend(taken)
        letters += sum(1 for s in taken if s.action == "supply")
        notes.extend(said)
    reagent_lines = tuple(
        seat_reagent_lines(
            facts.raiders,
            facts.seat_reagents,
            known_spells=facts.known_spells,
            guild_bank_reagents=facts.guild_bank_reagents,
            spell_reagents=facts.spell_reagents,
        )
    )
    drink_lines = tuple(
        seat_drink_lines(
            facts.raiders,
            facts.seat_drink,
            guild_bank_drink=facts.guild_bank_drink,
        )
    )
    return SupplyPlan(
        facts.guild,
        tuple(lines),
        tuple(fire),
        tuple(steps),
        tuple(notes),
        reagent_lines,
        drink_lines,
    )


# ---------------------------------------------------------------------------
# THE AUCTION HOUSE AND THE GUILD BANK'S GOLD.
#
# THE BUDGET is a share of the guild bank's gold per day, capped. Only the
# guild master withdraws (the name comes from `guild.leaderguid`, never from a
# rank the bridge guesses), only through `guild bank withdraw <copper>` at a
# vault, and only what the wanted listings on its own house cost. What it
# withdrew and has not yet spent is held back from the guild bank pass's
# deposits (`reserve`), so the gold is not put straight back.
#
# THE LEDGER IS THE COMMAND LOG, so a restart forgets nothing: a withdrawal is
# an applied `bank withdraw` row under `raidsupply:withdraw`, and a purchase is
# an auction row whose source carries the copper it committed,
# `raidsupply:ah:<entry>:<copper>`.

BUDGET_PERCENT = 10
BUDGET_CAP_COPPER = 100 * 10000
MIN_WITHDRAW_COPPER = 10000
WITHDRAW_SOURCE = SOURCE + ":withdraw"
AH_SOURCE = SOURCE + ":ah"


def daily_budget(bank_copper) -> int:
    return max(0, min(int(bank_copper or 0) * BUDGET_PERCENT // 100, BUDGET_CAP_COPPER))


def ah_source(entry, copper) -> str:
    return "%s:%d:%d" % (AH_SOURCE, int(entry), int(copper))


def ledger(rows, master) -> tuple:
    """(withdrawn, spent) copper for this master over the rows given.

    `rows` carry target_name, command, source and status; the caller bounds
    them to the last day. A withdrawal counts once applied; a purchase counts
    as soon as it is queued, and stops counting only when it failed.
    """
    withdrawn = spent = 0
    for row in rows or ():
        if str(row.get("target_name") or "") != master:
            continue
        source = str(row.get("source") or "")
        status = str(row.get("status") or "")
        if source == WITHDRAW_SOURCE and status not in ("error", "unchanged"):
            words = str(row.get("command") or "").split()
            if (
                len(words) == 3
                and words[:2] == ["bank", "withdraw"]
                and words[2].isdigit()
            ):
                withdrawn += int(words[2])
        elif source.startswith(AH_SOURCE + ":") and status not in (
            "error",
            "unchanged",
        ):
            tail = source.rsplit(":", 1)[-1]
            spent += int(tail) if tail.isdigit() else 0
    return withdrawn, spent


def reserve(withdrawn, spent) -> int:
    """What the master withdrew for the raid and has not spent yet."""
    return max(0, int(withdrawn) - int(spent))


def market_needs(plan, master, focus="") -> list:
    """auction.Need rows for the master, in the plan's order, focus first.

    A supply only the auction house has; a recipe item nobody carries and no
    vendor sells, for a supply nobody knows; nothing the corps can make.
    """
    needs = []
    for line in _focused(list(plan.lines), focus, key=option_for):
        supply = SUPPLY_BY_ENTRY.get(line.entry)
        if not line.short or supply is None:
            continue
        if line.route == BUY:
            needs.append(auction.Need(master, line.entry, line.name, line.short))
            if supply.make is not None and supply.make.recipe_item:
                needs.append(
                    auction.Need(
                        master, supply.make.recipe_item, "recipe for " + line.name, 1
                    )
                )
    return needs


def market_cost(needs, listings, house) -> int:
    """What buying every need would cost at the cheapest listings, in copper."""
    total = 0
    for need in needs:
        left = int(need.short)
        for listing in auction.usable(listings, need.entry, house):
            if left <= 0:
                break
            total += int(listing.buyout)
            left -= int(listing.count)
    return total


def withdrawal(bank_copper, withdrawn, spent, cost) -> tuple:
    """(copper to withdraw now, why) for the guild master; 0 when nothing."""
    allowance = daily_budget(bank_copper) - int(withdrawn)
    need = int(cost) - reserve(withdrawn, spent)
    amount = min(allowance, need, int(bank_copper or 0))
    if cost <= 0:
        return 0, "nothing the raid needs is listed on the master's auction house"
    if allowance <= 0:
        return (
            0,
            "today's raid budget of %d copper is already withdrawn"
            % daily_budget(bank_copper),
        )
    if need <= 0:
        return 0, "the master still carries %d copper withdrawn for the raid" % reserve(
            withdrawn, spent
        )
    if amount < MIN_WITHDRAW_COPPER:
        return 0, "a withdrawal of %d copper is below the %d floor" % (
            max(0, amount),
            MIN_WITHDRAW_COPPER,
        )
    return amount, "the listings cost %d copper; %d of today's %d budget is left" % (
        int(cost),
        allowance,
        daily_budget(bank_copper),
    )


def plan_market(
    needs, listings, house, master, purse, withdrawn, spent, free_slots
) -> tuple:
    """(buys, notes): what the master buys where it stands, within the budget.

    The purse is what it withdrew for the raid and has not spent, and never
    more than it carries. Needs are bought in order, so the focus goes first.
    """
    left = min(int(purse or 0), reserve(withdrawn, spent))
    buys, notes = [], []
    if left <= 0:
        return [], ["the master has no unspent raid budget to buy with"]
    slots = int(free_slots or 0)
    for need in needs:
        if left <= 0:
            break
        got, said = auction.plan_buys(
            [need], listings, house, {master: left}, {master: slots}, cap=left
        )
        for buy in got:
            left -= int(buy.spend)
            slots -= 1
        buys.extend(got)
        notes.extend(said)
    return buys, notes


# ---------------------------------------------------------------------------
# HOW FAST EACH ALCHEMIST CLIMBS (#891).
#
# Every fire protection potion and flask a night eats is crafted, so the
# alchemists' skill is raid prep's long pole. tools/metric_watcher.py records
# each family crafter's trade skills in every snapshot, under crafter_key
# rather than a name, and the server hands this module the last week of them.
# The pace is the gain between the oldest and the newest snapshot inside the
# window, per elapsed day; a date is that pace carried forward, nothing more.

PACE_DAYS = 7
# The alchemy ranks a Molten Core night needs, lowest first.
ALCHEMY_RAID_RANKS = (
    (165, "Fire Protection Potion"),
    (275, "Major Healing Potion"),
    (290, "Greater Fire Protection Potion"),
    (300, "flasks"),
)


def crafter_key(name) -> str:
    """The metric snapshots' stand-in for a crafter's name. The watcher
    computes the same key, so the log never carries the name itself."""
    return hashlib.sha256(str(name).encode("utf-8")).hexdigest()[:12]


def _day(epoch) -> str:
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%d")


def _skill_points(snapshots, key, skill) -> list:
    """[(epoch, value)] for one crafter's skill, oldest first."""
    points = []
    for snap in snapshots or ():
        epoch = snap.get("snapshot_epoch")
        if epoch is None:
            continue
        for rows in (snap.get("crafters") or {}).values():
            for row in rows or ():
                value = (row.get("skills") or {}).get(skill)
                if row.get("crafter") == key and value is not None:
                    points.append((int(epoch), int(value)))
    return sorted(points)


def _read_failed_last(snapshots, key) -> bool:
    """Whether the newest snapshot lists `key` among its failed training
    reads, so a crafter missing from the log is not mistaken for no crafter."""
    latest = max(
        (s for s in snapshots or () if s.get("snapshot_epoch") is not None),
        key=lambda s: int(s["snapshot_epoch"]),
        default=None,
    )
    failures = (latest or {}).get("crafter_read_failures") or {}
    return any(key in (keys or ()) for keys in failures.values())


def alchemist_pace(name, snapshots) -> dict | None:
    """One alchemist's pace line, or None when no snapshot shows them holding
    alchemy."""
    key = crafter_key(name)
    points = _skill_points(snapshots, key, "alchemy")
    if not points:
        if _read_failed_last(snapshots, key):
            return {
                "name": name,
                "skill": None,
                "per_day": None,
                "ranks": [],
                "line": "%s's trade skills were not read in the newest metric "
                "snapshot: the training read failed." % name,
            }
        return None
    last_at, value = points[-1]
    window = [p for p in points if p[0] >= last_at - PACE_DAYS * 86400]
    first_at, first = window[0]
    out = {"name": name, "skill": value, "per_day": None, "ranks": []}
    if len(window) < 2 or last_at <= first_at:
        out["line"] = (
            "%s's alchemy is %d; the pace is not yet measured, since fewer "
            "than two metric snapshots carry it." % (name, value)
        )
        return out
    gained = value - first
    if gained <= 0:
        out["line"] = "%s's alchemy is %d: no gain in %d days." % (
            name,
            value,
            PACE_DAYS,
        )
        return out
    per_day = gained * 86400 / (last_at - first_at)
    out["per_day"] = round(per_day, 2)
    said = []
    for rank, what in ALCHEMY_RAID_RANKS:
        at = None if value >= rank else _day(last_at + (rank - value) / per_day * 86400)
        out["ranks"].append({"rank": rank, "for": what, "at": at})
        said.append(
            "%d (%s) %s" % (rank, what, "reached" if at is None else "around " + at)
        )
    out["line"] = (
        "%s's alchemy is %d, up %.1f points a day over the last %d days: %s."
        % (
            name,
            value,
            per_day,
            PACE_DAYS,
            "; ".join(said),
        )
    )
    return out


def level_60_line(snapshots) -> str:
    """The newest snapshot's projected date for 40 seats at level 60."""
    latest = max(
        (s for s in snapshots or () if s.get("snapshot_epoch") is not None),
        key=lambda s: int(s["snapshot_epoch"]),
        default=None,
    )
    if latest is None:
        return "No metric snapshot was read, so no level 60 date is projected."
    for field in ("xp_projection", "level_projection"):
        at = (latest.get(field) or {}).get("projected_at")
        if at:
            return (
                "The metric snapshots project 40 seats at level 60 around %s."
                % (str(at)[:10])
            )
    return "The metric snapshots do not yet project when 40 seats reach level 60."


def pace_lines(crafters, snapshots) -> list:
    """Every alchemist among `crafters` (the guild's family names) that the
    snapshots show, or one line saying none is measured yet."""
    lines = [alchemist_pace(name, snapshots) for name in crafters or ()]
    lines = [line for line in lines if line is not None]
    if lines:
        return lines
    return [
        {
            "name": "",
            "skill": None,
            "per_day": None,
            "ranks": [],
            "line": "The alchemists' pace is not yet measured: fewer than two "
            "metric snapshots carry this guild's alchemy.",
        }
    ]


# ---------------------------------------------------------------------------
# THE RAID TAB'S CARD.

SUPPLY_COLUMNS = ("supply", "wanted", "held", "short", "how it closes")
FIRE_COLUMNS = ("raider", "role", "target", "worn", "short", "next piece")
REAGENT_COLUMNS = ("raider", "needed", "carried", "short", "route")
DRINK_COLUMNS = ("raider", "role", "needed", "carried", "short", "route")
LOTUS_NOTE = (
    "Black Lotus is the hard ceiling: a single rare world spawn at Herbalism "
    "300. When it cannot be met, flasks are the first thing cut."
)

ROUTE_VENDOR = "vendor"
ROUTE_MAGE_CONJURE = "mage conjure"
ROUTE_GUILD_BANK = "guild bank"

REAGENT_BUFF_CASTS = 20
REAGENT_PORTAL_CASTS = classreagents.TARGET_STOCK

# Group-buff and portal spell IDs per buffer class; their reagent item entries
# and per-cast counts are read at run time from Spell.dbc / spellreagents.json
# via classreagents.load_spell_reagents(), never typed by hand.
BUFFER_SPELLS: dict[int, tuple[tuple[tuple[int, ...], int], ...]] = {
    PALADIN: (
        ((25782, 25916), REAGENT_BUFF_CASTS),  # Greater Blessing of Might (R1, R2)
        ((25894, 25918), REAGENT_BUFF_CASTS),  # Greater Blessing of Wisdom (R1, R2)
        ((25898,), REAGENT_BUFF_CASTS),  # Greater Blessing of Kings
        ((25899,), REAGENT_BUFF_CASTS),  # Greater Blessing of Sanctuary
    ),
    PRIEST: (
        ((21562, 21564), REAGENT_BUFF_CASTS),  # Prayer of Fortitude (R1, R2)
        ((27681,), REAGENT_BUFF_CASTS),  # Prayer of Spirit
        ((27683,), REAGENT_BUFF_CASTS),  # Prayer of Shadow Protection
    ),
    MAGE: (
        ((23028,), REAGENT_BUFF_CASTS),  # Arcane Brilliance
        ((10059,), REAGENT_PORTAL_CASTS),  # Portal: Stormwind
        ((11416,), REAGENT_PORTAL_CASTS),  # Portal: Ironforge
        ((11419,), REAGENT_PORTAL_CASTS),  # Portal: Darnassus
        ((11417,), REAGENT_PORTAL_CASTS),  # Portal: Orgrimmar
        ((11418,), REAGENT_PORTAL_CASTS),  # Portal: Undercity
        ((11420,), REAGENT_PORTAL_CASTS),  # Portal: Thunder Bluff
    ),
    DRUID: (
        ((21849, 21850), REAGENT_BUFF_CASTS),  # Gift of the Wild (R1, R2)
    ),
}

ALL_BUFFER_SPELL_IDS: tuple[int, ...] = tuple(
    dict.fromkeys(
        sid
        for specs in BUFFER_SPELLS.values()
        for ranks, _casts in specs
        for sid in ranks
    )
)


@dataclass(frozen=True)
class SeatReagentLine:
    """One buffer seat's group-buff and portal reagent state."""

    name: str
    class_id: int
    want: int
    have: int
    needed: dict
    carried: dict
    route: str

    @property
    def short(self) -> int:
        return max(0, self.want - self.have)


@dataclass(frozen=True)
class SeatDrinkLine:
    """One mana seat's drink state."""

    name: str
    role: str
    class_id: int
    want: int
    have: int
    route: str

    @property
    def short(self) -> int:
        return max(0, self.want - self.have)


def resolve_buffer_spells(
    spell_ids, spell_reagents: dict | None = None
) -> dict[int, tuple[tuple[int, int], ...]]:
    """Resolve `spell_ids` against Spell.dbc reagents; raises KeyError if unknown."""
    table = (
        classreagents.load_spell_reagents()
        if spell_reagents is None
        else spell_reagents
    )
    resolved: dict[int, tuple[tuple[int, int], ...]] = {}
    for sid in spell_ids:
        key = int(sid)
        pairs = table.get(key)
        if not pairs:
            raise KeyError("unknown spell id %d in Spell.dbc" % key)
        resolved[key] = tuple((int(e), max(1, int(c))) for e, c in pairs)
    return resolved


def buffer_reagent_entries(spell_reagents: dict | None = None) -> frozenset[int]:
    """Every reagent item entry named by BUFFER_SPELLS in Spell.dbc."""
    resolved = resolve_buffer_spells(ALL_BUFFER_SPELL_IDS, spell_reagents)
    return frozenset(entry for pairs in resolved.values() for entry, _ in pairs)


def seat_reagent_lines(
    raiders,
    seat_reagents: dict | None,
    *,
    known_spells: dict | None = None,
    guild_bank_reagents: dict | None = None,
    spell_reagents: dict | None = None,
) -> list[SeatReagentLine]:
    """Per-buffer-seat reagent counts for group buffs and portals (#2109)."""
    if seat_reagents is None:
        return []
    table = resolve_buffer_spells(ALL_BUFFER_SPELL_IDS, spell_reagents)
    gbank = guild_bank_reagents or {}
    lines = []
    for raider in raiders or ():
        specs = BUFFER_SPELLS.get(int(raider.class_id))
        if not specs:
            continue
        known = (known_spells or {}).get(raider.name) or ()
        needed: dict[int, int] = {}
        for ranks, casts in specs:
            sid = next((r for r in reversed(ranks) if r in known), ranks[-1])
            for entry, per_cast in table[sid]:
                want_entry = int(casts) * max(1, int(per_cast))
                if want_entry > needed.get(entry, 0):
                    needed[entry] = want_entry
        raw_carried = seat_reagents.get(raider.name) or {}
        carried = {e: max(0, int(raw_carried.get(e, 0))) for e in needed}
        have = sum(min(carried[e], w) for e, w in needed.items())
        want = sum(needed.values())
        short_entries = [e for e, w in needed.items() if carried[e] < w]
        route = (
            ROUTE_GUILD_BANK
            if any(int(gbank.get(e, 0)) > 0 for e in short_entries)
            else ROUTE_VENDOR
        )
        lines.append(
            SeatReagentLine(
                raider.name,
                int(raider.class_id),
                want,
                have,
                needed,
                carried,
                route,
            )
        )
    return lines


def seat_drink_lines(
    raiders,
    seat_drink: dict | None,
    *,
    guild_bank_drink: int = 0,
) -> list[SeatDrinkLine]:
    """Per-mana-seat drink counts for a night of Molten Core (#2109)."""
    if seat_drink is None:
        return []
    has_mage = any(int(r.class_id) == MAGE for r in (raiders or ()))
    if int(guild_bank_drink or 0) > 0:
        route = ROUTE_GUILD_BANK
    elif has_mage:
        route = ROUTE_MAGE_CONJURE
    else:
        route = ROUTE_VENDOR
    lines = []
    for raider in raiders or ():
        want = restsupply.drink_target(raider.class_id)
        if want <= 0:
            continue
        have = max(0, int(seat_drink.get(raider.name, 0)))
        lines.append(
            SeatDrinkLine(
                raider.name,
                raider.role,
                int(raider.class_id),
                want,
                have,
                route,
            )
        )
    return lines


def seat_supply_blockers(
    reagent_lines,
    drink_lines,
) -> list[str]:
    """Blocker sentences for seats short of group-buff reagents or drink (#2109)."""
    out = []
    for r in reagent_lines or ():
        if r.short:
            out.append(
                "%s carries %d/%d group-buff reagents (route: %s)."
                % (r.name, r.have, r.want, r.route)
            )
    for d in drink_lines or ():
        if d.short:
            out.append(
                "%s carries %d/%d drink (route: %s)."
                % (d.name, d.have, d.want, d.route)
            )
    return out


def herb_shortfall(
    raiders,
    have=None,
    guild: str = "",
) -> dict:
    """Per-guild herb and reagent shortfall for one night of Molten Core (#2425).

    Computed from the guild's seated `raiders` (`night_wants(raiders)`, where
    `Greater Fire Protection Potion` is the night's fire potion target) and the
    guild's `have` counts across bags, bank and the guild bank. Holding a
    crafted consumable reduces that consumable's craft shortfall before its
    reagents are summed; holding a raw reagent reduces that reagent's shortfall.
    """
    have = have or {}
    wants = night_wants(raiders)
    needed: dict[int, int] = {}
    for supply in SUPPLIES:
        if supply.make is None:
            continue
        want = sum((wants.get(supply.entry) or {}).values())
        if not want:
            continue
        short_casts = max(0, want - int(have.get(supply.entry, 0)))
        if not short_casts:
            continue
        for entry, per in supply.make.reagents:
            needed[int(entry)] = needed.get(int(entry), 0) + short_casts * int(per)
    herbs = []
    for entry, need in sorted(
        needed.items(), key=lambda kv: REAGENT_NAMES.get(kv[0], "item %d" % kv[0])
    ):
        name = REAGENT_NAMES.get(entry, "item %d" % entry)
        held = int(have.get(entry, 0))
        short = max(0, need - held)
        herbs.append(
            {
                "entry": entry,
                "name": name,
                "need": need,
                "held": held,
                "short": short,
                "line": "%s: %d needed, %d held, %d short" % (name, need, held, short),
            }
        )
    short_kinds = sum(1 for h in herbs if h["short"] > 0)
    prefix = "%s: " % guild if guild else ""
    return {
        "guild": guild,
        "line": "%s%d of %d herb and reagent kinds short for one night of Molten Core"
        % (prefix, short_kinds, len(herbs)),
        "herbs": herbs,
        "lotus_note": LOTUS_NOTE,
    }


def card(
    raiders,
    have,
    knowers,
    carriers=None,
    bank_copper=None,
    crafters=(),
    snapshots=(),
    unobtainable=(),
    guild: str = "",
    vendor_recipes=(),
    *,
    seat_reagents: dict | None = None,
    seat_drink: dict | None = None,
    known_spells: dict | None = None,
    bank_reagents: dict | None = None,
    bank_drink: int = 0,
    spell_reagents: dict | None = None,
) -> dict:
    """The supply section of one guild's readiness card; the page decides nothing.

    `have` counts bags, bank and guild bank, which is what the guild holds;
    the corps pass counts bags and letters, which is what it can move.
    `crafters` are the guild's family names and `snapshots` the metric
    watcher's records of the last week, for the alchemists' pace.
    `unobtainable` are sentences naming raid crafts this realm cannot teach.
    `vendor_recipes` are recipe entries sold by a vendor available to this
    guild's faction.
    """
    lines = supply_lines(raiders, have, knowers, carriers, vendor_recipes)
    fire = fire_lines(raiders)
    reagent_lines = seat_reagent_lines(
        raiders,
        seat_reagents,
        known_spells=known_spells,
        guild_bank_reagents=bank_reagents,
        spell_reagents=spell_reagents,
    )
    drink_lines = seat_drink_lines(
        raiders,
        seat_drink,
        guild_bank_drink=bank_drink,
    )
    short = [line for line in lines if line.short]
    fire_short = [f for f in fire if f.short]
    head = (
        "A night of Molten Core for %d raiders wants %d kinds of consumable; "
        "%d are short. %d of %d tanks and healers are under their fire "
        "resistance target."
        % (len(raiders), len(lines), len(short), len(fire_short), len(fire))
    )
    budget = (
        "The guild bank holds %d gold; the auction house may spend %d gold a "
        "day of it, withdrawn only by the guild master."
        % (int(bank_copper) // 10000, daily_budget(bank_copper) // 10000)
        if bank_copper is not None
        else "The guild bank's gold was not read, so no auction budget is stated."
    )
    return {
        "line": head,
        "budget_line": budget,
        "pace": pace_lines(crafters, snapshots),
        "level_60_line": level_60_line(snapshots),
        "unobtainable": list(unobtainable),
        "top_recipes": top_recipes(knowers, carriers),
        "herb_shortfall": herb_shortfall(raiders, have, guild=guild),
        "supply_columns": list(SUPPLY_COLUMNS),
        "supplies": [
            {
                "entry": line.entry,
                "short": line.short,
                "route": line.route,
                "cells": [
                    line.name,
                    str(line.want),
                    str(line.have),
                    str(line.short),
                    line.said,
                ],
            }
            for line in lines
        ],
        "fire_columns": list(FIRE_COLUMNS),
        "fire": [
            {
                "short": f.short,
                "cells": [
                    f.raider.name,
                    "main tank" if f.raider.main_tank else f.raider.role,
                    str(f.target),
                    str(f.raider.fire),
                    str(f.short),
                    f.next_said if f.short else "",
                ],
            }
            for f in fire
        ],
        "fire_line": (
            "Targets: the Ragnaros tank %d, other tanks %d, healers %d, from "
            "worn gear only. The next piece per seat is planned from the tank "
            "fire sets (warrior and druid, pre-raid first) and the by-slot "
            "list. The guild makes %s; the rest comes from: %s."
            % (
                FIRE_TARGET[MAIN_TANK],
                FIRE_TARGET[TANK],
                FIRE_TARGET[HEALER],
                ", ".join(
                    "%s (%d, for cloth wearers)" % (g.name, g.fire) for g in FIRE_GEAR
                ),
                "; ".join(FIRE_ROADS),
            )
        ),
        "basis": (
            "Per-raider counts and resistance targets are conventions, not the "
            "instance's rules: the Ragnaros tank carries 4 fire potions, 5 "
            "healing potions and the tank flask; healers 5 mana potions and "
            "their flask; physical damage 2 fire potions, the Mongoose elixir, "
            "dumplings and Juju; casters 3 mana potions and Supreme Power. "
            "Reagents were read from the worldserver's Spell.dbc and recipe "
            "sources from the realm's own tables."
        ),
        "reagent_columns": list(REAGENT_COLUMNS),
        "seat_reagents": [
            {
                "name": r.name,
                "want": r.want,
                "have": r.have,
                "short": r.short,
                "route": r.route,
                "cells": [
                    r.name,
                    str(r.want),
                    str(r.have),
                    str(r.short),
                    r.route if r.short else "",
                ],
            }
            for r in reagent_lines
        ],
        "drink_columns": list(DRINK_COLUMNS),
        "seat_drink": [
            {
                "name": d.name,
                "role": d.role,
                "want": d.want,
                "have": d.have,
                "short": d.short,
                "route": d.route,
                "cells": [
                    d.name,
                    d.role,
                    str(d.want),
                    str(d.have),
                    str(d.short),
                    d.route if d.short else "",
                ],
            }
            for d in drink_lines
        ],
        "seat_blockers": seat_supply_blockers(reagent_lines, drink_lines),
    }


def knowers_from_rows(spell_rows) -> dict:
    """craft spell -> names who know it, from {name, spell} rows."""
    out = {}
    for row in spell_rows or ():
        spell = int(row.get("spell") or 0)
        if spell in SUPPLY_SPELLS:
            out.setdefault(spell, []).append(str(row.get("name") or ""))
    return out


def have_from_holdings(holding_rows, guild_bank_rows=()) -> dict:
    """entry -> count across bags, bank and the guild bank, from item rows
    carrying `entry` and `count`."""
    out = {}
    for row in list(holding_rows or ()) + list(guild_bank_rows or ()):
        entry = int(row.get("entry") or 0)
        if entry in SUPPLY_ENTRIES:
            out[entry] = out.get(entry, 0) + int(row.get("count") or 0)
    return out


def summary(plan) -> str:
    """One log line for a guild's plan."""
    reagent_short = [
        "%s %d/%d" % (r.name, r.have, r.want) for r in plan.reagents if r.short
    ]
    drink_short = ["%s %d/%d" % (d.name, d.have, d.want) for d in plan.drink if d.short]
    short = [
        "%s %d/%d" % (line.name, line.have, line.want)
        for line in plan.lines
        if line.short
    ]
    fire = [
        "%s %d/%d%s"
        % (
            f.raider.name,
            f.raider.fire,
            f.target,
            " (next %s)" % f.next_said if f.next_said else "",
        )
        for f in plan.fire
        if f.short
    ][:4]
    quests = [
        "%s (quest %d)" % (line.name, SUPPLY_BY_ENTRY[line.entry].quest.quest)
        for line in plan.lines
        if line.short and line.route == QUEST
    ]
    return (
        "raid supply: %s: reagents short %s, drink short %s; short %s; "
        "fire resistance short %s; %d step(s)%s"
        % (
            plan.guild,
            ", ".join(reagent_short) or "nothing",
            ", ".join(drink_short) or "nothing",
            ", ".join(short) or "nothing",
            ", ".join(fire) or "nobody",
            len(plan.steps),
            "; by quest: " + ", ".join(quests) if quests else "",
        )
    )
