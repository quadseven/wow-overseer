"""The fire resistance plan for the raid's tanks and healers (#759).

WHY THIS EXISTS. raidsupply sets a fire resistance target per seat (the main
tank 200, every other tank 120, a healer 60) and the guild made one piece,
Wizardweave Leggings, which only cloth wearers can use. The tank fire sets in
`data/bis/situational.json` were read by nothing, so a tank reached level 60
wearing whatever fire resistance dropped by chance. This module reads those
sets and names, per seat, the next piece that closes the gap and where it
comes from, so the Raid tab and the bridge log say it, and so the dungeon
planner (preraid) can count a run that drops one for a family tank.

WHAT IT READS. Two committed files, both under `data/bis/`:

  situational.json  `tank_fire_resistance.sets`: per class (warrior, druid)
                    and phase (pre-raid, post-raid), one list of item ids a
                    slot. `fire_resistance_by_slot.slots`: every uncommon or
                    better piece with 10 or more fire resistance at required
                    level 50 to 60, with its fire resistance and armour type.
  items.json        each listed item's name, fire resistance, required level
                    and sources (dungeon, raid, craft, quest, ...).

WHO WEARS WHICH SET. A warrior, a paladin and a death knight wear the warrior
(plate) set; a druid the druid set. A tank of any other class, and every
healer, plans from the by-slot list, filtered to the armour its class wears at
level 60 (a back is cloth for everybody; a neck, ring, trinket or held off
hand is no armour type at all).

WHICH PIECE IS NEXT. The pre-raid set first, because it drops in the level 52
to 60 dungeons and the leatherworking and blacksmithing trades make it; the
post-raid set once the pre-raid set has nothing left to give. Within that, the
piece that adds the most fire resistance over what the seat wears in its slot
(the weaker of a pair of rings or trinkets). For the by-slot list a piece whose
source the item book knows comes before one it does not, since a piece with no
known road is no plan.

THE DARK IRON ROAD (#480). The blacksmith pieces on that list have a road of
their own, set out at the foot of this file: Thorium Brotherhood reputation,
Lokhtos's plans, the smelt, the Black Forge and the Black Anvil.

PURE MODULE: committed data and rows in, a plan and sentences out.
"""

from __future__ import annotations

import functools
import os
from dataclasses import dataclass

import gearscore
import towntrip

# THE TARGETS, PER SEAT. The Ragnaros tank first, as classic guilds asked
# (raidgoals' own range tops out at the same 200); other tanks next, because
# one of them takes over when the first dies; healers second. A convention,
# as raidsupply says of its own numbers: Molten Core gates nobody on it.
MAIN_TANK = "main tank"
TANK = "tank"
HEALER = "healer"
FIRE_TARGET = {MAIN_TANK: 200, TANK: 120, HEALER: 60}

WARRIOR, PALADIN, HUNTER, ROGUE, PRIEST = 1, 2, 3, 4, 5
DEATH_KNIGHT, SHAMAN, MAGE, WARLOCK, DRUID = 6, 7, 8, 9, 11

# The tank set a class wears (situational.json `tank_fire_resistance.sets`).
SET_OF_CLASS = {
    WARRIOR: "warrior",
    PALADIN: "warrior",
    DEATH_KNIGHT: "warrior",
    DRUID: "druid",
}
PHASES = ("pre-raid", "post-raid")

# The heaviest armour a class wears at level 60 (item_template subclass:
# 1 cloth, 2 leather, 3 mail, 4 plate).
CLOTH, LEATHER, MAIL, PLATE = 1, 2, 3, 4
ARMOUR_OF_CLASS = {
    WARRIOR: PLATE,
    PALADIN: PLATE,
    DEATH_KNIGHT: PLATE,
    HUNTER: MAIL,
    SHAMAN: MAIL,
    ROGUE: LEATHER,
    DRUID: LEATHER,
    PRIEST: CLOTH,
    MAGE: CLOTH,
    WARLOCK: CLOTH,
}
ARMOUR = 4  # item_template class
MISC = 0  # armour subclass: neck, ring, trinket, held in the off hand

# The situational slot names, as equipment slots (EQUIPMENT_SLOT_*).
SLOTS = {
    "head": (0,),
    "neck": (1,),
    "shoulders": (2,),
    "chest": (4,),
    "waist": (5,),
    "legs": (6,),
    "feet": (7,),
    "wrist": (8,),
    "hands": (9,),
    "finger": (10, 11),
    "trinket": (12, 13),
    "back": (14,),
    "main_hand": (15,),
    "off_hand": (16,),
    "ranged": (17,),
}

# Source kinds in the order a reader cares about: what a run or a trade gets.
_KIND_ORDER = ("dungeon", "craft", "quest", "raid", "chest", "world_drop")
NO_SOURCE = "no source in the item book"


@dataclass(frozen=True)
class Piece:
    """One fire resistance piece a seat could plan for."""

    entry: int
    name: str
    fire: int
    slot: str  # the situational slot name
    required_level: int = 0
    source: str = NO_SOURCE
    phase: str = ""  # the tank set phase, "" for the by-slot list

    @property
    def known(self) -> bool:
        return self.source != NO_SOURCE


@dataclass(frozen=True)
class Next:
    """The next piece for one seat: which, in which slot, and what it adds."""

    piece: Piece
    slot: int  # the equipment slot it replaces
    gain: int  # fire resistance over what the seat wears there

    @property
    def said(self) -> str:
        return "%s (%s, +%d fire resistance; %s)" % (
            self.piece.name,
            self.piece.slot.replace("_", " "),
            self.gain,
            self.piece.source,
        )


@dataclass(frozen=True)
class FirePlan:
    """One seat's fire resistance plan: the target, the worn total, and the
    next piece that closes the gap (None when nothing planned adds to it)."""

    name: str
    seat: str  # main tank, tank or healer
    target: int
    worn: int
    next: Next | None

    @property
    def short(self) -> int:
        return max(0, self.target - self.worn)

    @property
    def line(self) -> str:
        head = "%s (%s) %d/%d" % (self.name, self.seat, self.worn, self.target)
        if not self.short:
            return head + ", at target"
        if self.next is None:
            return head + ", no planned piece adds to it"
        return "%s, next %s" % (head, self.next.said)


def _source(sources) -> str:
    """Where a piece comes from, said, from items.json `sources`."""
    found: dict = {}
    for src in sources or ():
        kind = str(src.get("type") or "")
        if kind == "dungeon" or kind == "raid":
            what = str(src.get("instance") or "")
        elif kind == "craft":
            what = " ".join(
                str(p) for p in (src.get("profession"), src.get("skill")) if p
            )
        elif kind == "quest":
            what = "quest %d" % int(src.get("quest") or 0)
        else:
            what = ""
        names = found.setdefault(kind, [])
        if what and what not in names:
            names.append(what)
    words = {
        "dungeon": "drops in",
        "raid": "drops in",
        "craft": "made by",
        "quest": "reward of",
        "chest": "a chest",
        "world_drop": "a world drop",
    }
    out = []
    for kind in sorted(
        found,
        key=lambda k: _KIND_ORDER.index(k) if k in _KIND_ORDER else len(_KIND_ORDER),
    ):
        if kind not in words:
            continue
        names = found[kind]
        out.append(("%s %s" % (words[kind], " and ".join(names))).strip())
    return "; ".join(out) or NO_SOURCE


def _piece(entry, slot: str, phase: str = "", row: dict | None = None) -> Piece:
    """A Piece for `entry`, named and sourced from items.json; `row` is the
    by-slot list's own row, which carries the fire resistance when the item
    book has no entry for it."""
    book = gearscore.load_item_book().get(str(int(entry))) or {}
    row = row or {}
    return Piece(
        entry=int(entry),
        name=str(book.get("name") or "item %d" % int(entry)),
        fire=int(book.get("fire_res") or row.get("fire_res") or 0),
        slot=slot,
        required_level=int(book.get("req") or row.get("req") or 0),
        source=iron_source(entry) or _source(book.get("sources")),
        phase=phase,
    )


@functools.lru_cache(maxsize=None)
def tank_pieces(class_id: int) -> tuple:
    """The class's tank fire set, pre-raid first, as Pieces with fire
    resistance on them; () for a class with no set."""
    name = SET_OF_CLASS.get(int(class_id or 0))
    if name is None:
        return ()
    sets = gearscore.load_situational()["tank_fire_resistance"]["sets"]
    out = []
    for phase in PHASES:
        for slot, entries in (sets.get("%s_%s" % (name, phase)) or {}).items():
            if slot not in SLOTS:
                continue
            for entry in entries:
                piece = _piece(entry, slot, phase)
                if piece.fire > 0:
                    out.append(piece)
    return tuple(out)


def wears(row: dict, class_id: int) -> bool:
    """Whether a class wears a by-slot row's piece at level 60."""
    if int(row.get("item_class") or 0) != ARMOUR:
        return False
    sub = int(row.get("item_subclass") or 0)
    if sub == MISC:
        return True
    heaviest = ARMOUR_OF_CLASS.get(int(class_id or 0))
    return heaviest is not None and sub == heaviest


@functools.lru_cache(maxsize=None)
def slot_pieces(class_id: int) -> tuple:
    """Every by-slot fire resistance piece the class wears, as Pieces.
    A back is cloth, which every class wears."""
    slots = gearscore.load_situational()["fire_resistance_by_slot"]["slots"]
    out = []
    for slot, rows in slots.items():
        if slot not in SLOTS:
            continue
        for row in rows or ():
            if slot == "back" or wears(row, class_id):
                out.append(_piece(row["id"], slot, "", row))
    return tuple(out)


def pieces_for(seat: str, class_id: int) -> tuple:
    """The pieces a seat plans from: its class's tank set for a tank that has
    one, else the by-slot list for its armour."""
    if seat in (TANK, MAIN_TANK):
        found = tank_pieces(class_id)
        if found:
            return found
    return slot_pieces(class_id)


def planned_entries(seat: str, class_id: int) -> frozenset:
    """The item entries a seat's plan names, for the dungeon planner."""
    return frozenset(p.entry for p in pieces_for(seat, class_id))


@functools.lru_cache(maxsize=1)
def catalog_entries() -> frozenset:
    """Every item entry the fire plan names, for any class."""
    found = set()
    for class_id in ARMOUR_OF_CLASS:
        found.update(piece.entry for piece in tank_pieces(class_id))
        found.update(piece.entry for piece in slot_pieces(class_id))
    return frozenset(found)


def carries(entry) -> bool:
    """Whether `entry` is a piece the fire plan carries."""
    try:
        number = int(entry)
    except (TypeError, ValueError):
        return False
    return number in catalog_entries()


def _worn_in(slot_fire, slots: tuple) -> tuple:
    """(equipment slot, fire worn there) a piece for `slots` would replace:
    the weaker of a pair."""
    return min(((s, int(slot_fire(s))) for s in slots), key=lambda sf: sf[1])


def next_piece(pieces, slot_fire, level: int = 0) -> Next | None:
    """The next piece out of `pieces` (in plan order) for a seat whose worn
    fire resistance per equipment slot is `slot_fire(slot)`; None when no
    piece adds any. `level`, when known, leaves out a piece the seat cannot
    wear yet.

    The first phase that still adds anything is the one planned (the pre-raid
    set before the post-raid one); within it a piece with a known source
    first, then the biggest gain, then plan order.
    """
    best = None
    for order, piece in enumerate(pieces or ()):
        if level and piece.required_level > level:
            continue
        slot, worn = _worn_in(slot_fire, SLOTS[piece.slot])
        gain = piece.fire - worn
        if gain <= 0:
            continue
        phase = PHASES.index(piece.phase) if piece.phase in PHASES else 0
        key = (phase, not piece.known, -gain, order)
        if best is None or key < best[0]:
            best = (key, Next(piece, slot, gain))
    return None if best is None else best[1]


def plan(name: str, seat: str, class_id: int, worn_fire, level: int = 0) -> FirePlan:
    """One seat's FirePlan. `worn_fire` is ((equipment slot, fire resistance),
    ...) off the worn items, as raidsupply.Raider carries it."""
    worn = tuple((int(s), int(f)) for s, f in worn_fire or ())

    def slot_fire(slot: int) -> int:
        return sum(f for s, f in worn if s == slot)

    total = sum(f for _s, f in worn)
    target = FIRE_TARGET.get(seat, 0)
    nxt = None
    if total < target:
        nxt = next_piece(pieces_for(seat, class_id), slot_fire, level)
    return FirePlan(name, seat, target, total, nxt)


# ---------------------------------------------------------------------------
# THE DARK IRON ROAD (#480)
#
# Nothing on this road fails loudly in the world. A plan bought a rank early is
# simply absent from the vendor's list; a smelt cast at an ordinary forge
# returns a numeric SpellCastResult and no bar; a craft at the wrong anvil does
# the same. The order is the whole pipeline, so the order is what is modelled:
# reputation, the plan, the smelt, the bars, the reagents, the anvil.
#
# WHAT WAS READ FROM THE REALM, AND WHAT COULD NOT BE. Read from the realm's
# acore_world on 2026-10-26 (SELECT only):
#   * plan entries, prices and skill: item_template (entry, BuyPrice,
#     RequiredSkillRank, spellid_2). The Leggings plan is 17052; 17060 is
#     Plans: Dark Iron Destroyer.
#   * the rank Lokhtos sells each plan at: conditions, source type 23 (vendor)
#     group 12944, condition 5 (reputation rank) on faction 59, whose rank mask
#     240 is Friendly, 224 Honored, 192 Revered and 128 Exalted. Gauntlets are
#     Revered, not Honored.
#   * the turn-ins: quest_template / quest_template_addon. Lokhtos's five Favor
#     quests (6642-6646) need 9000 standing (Honored) before he takes them;
#     below that the reputation is Master Smith Burninate's (What the Flux?
#     first, then the Fiery Flux and Gaining Acceptance turn-ins).
# The bar and reagent counts of each craft live in the client's Spell.dbc,
# which this realm's spell_dbc table does not override, so they could not be
# read; they are the classic recipe counts, used to say a step and to size
# the ore kept for bars, never to spend gold.
# ---------------------------------------------------------------------------

CLASSIC_SKILL = 300
NEUTRAL, FRIENDLY, HONORED, REVERED, EXALTED = (
    "Neutral",
    "Friendly",
    "Honored",
    "Revered",
    "Exalted",
)
# Thorium Brotherhood points at which each rank starts.
RANK_VALUE = {NEUTRAL: 0, FRIENDLY: 3000, HONORED: 9000, REVERED: 21000, EXALTED: 42000}
_RANKS = tuple(RANK_VALUE)

DARK_IRON_ORE, DARK_IRON_BAR = 11370, 11371
FIERY_CORE, LAVA_CORE, CORE_LEATHER = 17010, 17011, 17012
BLOOD_OF_THE_MOUNTAIN = 11382
INCENDOSAUR_SCALE, DARK_IRON_RESIDUE = 18944, 18945
WHAT_THE_FLUX_ITEM = 18922
IRON_BAR, HEAVY_LEATHER, KINGSBLOOD, COAL = 3575, 4234, 3356, 3857
ITEM_NAMES = {
    DARK_IRON_ORE: "Dark Iron Ore",
    DARK_IRON_BAR: "Dark Iron Bar",
    FIERY_CORE: "Fiery Core",
    LAVA_CORE: "Lava Core",
    CORE_LEATHER: "Core Leather",
    BLOOD_OF_THE_MOUNTAIN: "Blood of the Mountain",
    INCENDOSAUR_SCALE: "Incendosaur Scale",
    DARK_IRON_RESIDUE: "Dark Iron Residue",
    WHAT_THE_FLUX_ITEM: "Secret Plans: Fiery Flux",
    IRON_BAR: "Iron Bar",
    HEAVY_LEATHER: "Heavy Leather",
    KINGSBLOOD: "Kingsblood",
    COAL: "Coal",
}
ORE_PER_BAR = 8

# Burninate's reputation ladder. What the Flux? opens the repeatable supply
# quests through Friendly; Gaining Acceptance carries Friendly to Honored.
WHAT_THE_FLUX = 7722
BURNINATE = 14624
NEUTRAL_TURNINS = (
    (8241, ((INCENDOSAUR_SCALE, 2), (IRON_BAR, 4), (COAL, 1))),
    (8242, ((INCENDOSAUR_SCALE, 2), (HEAVY_LEATHER, 10), (COAL, 1))),
    (7736, ((INCENDOSAUR_SCALE, 2), (KINGSBLOOD, 4), (COAL, 1))),
)
FRIENDLY_TURNIN = (7737, ((DARK_IRON_RESIDUE, 4),))
DARK_IRON_QUESTS = frozenset(
    {WHAT_THE_FLUX, FRIENDLY_TURNIN[0]} | {quest for quest, _needs in NEUTRAL_TURNINS}
)

# Lokhtos's turn-ins: (quest, ((item, count), ...)). quest_template_addon gives
# every one of them RequiredMinRepValue 9000 on faction 59.
TURNINS = (
    (6642, ((DARK_IRON_ORE, 10),)),
    (6643, ((FIERY_CORE, 1),)),
    (6644, ((LAVA_CORE, 1),)),
    (6645, ((CORE_LEATHER, 2),)),
    (6646, ((BLOOD_OF_THE_MOUNTAIN, 1),)),
)
TURNIN_MIN_STANDING = RANK_VALUE[HONORED]

# NEVER HANDED IN. Fiery Core and Lava Core are reagents of every Dark Iron
# piece, and Fiery Core, Lava Core and Core Leather are what the Flarecore
# tailoring pieces (raidsupply's other fire road) are made of. Their counts
# are in Spell.dbc, out of reach of a SELECT, so none is spared for
# reputation: a core handed to Lokhtos is a core a tank's piece goes without.
KEPT_FOR_CRAFTS = frozenset({FIERY_CORE, LAVA_CORE, CORE_LEATHER})

GRIND, BUY, LEARN, SMELT, GATHER, CRAFT = (
    "grind",
    "buy",
    "learn",
    "smelt",
    "gather",
    "craft",
)
VENDOR = "Lokhtos Darkbargainer"
LOKHTOS = 12944
FORGE = "the Black Forge in Blackrock Depths"
ANVIL = "the Black Anvil in Blackrock Depths"
SMELT_TRAINER = "The Spectral Chalice (Mining 230, with a Star Ruby)"
LOWER_LADDER = (
    "Master Smith Burninate's turn-ins (What the Flux? first, then Restoring "
    "Fiery Flux Supplies to Friendly and Gaining Acceptance, Dark Iron Residue, "
    "to Honored)"
)


@dataclass(frozen=True)
class IronPlan:
    """One Dark Iron plan, the piece it makes and what the piece costs."""

    entry: int
    name: str
    rank: str
    piece: int
    piece_name: str
    fire: int
    teaches: int
    bars: int
    reagents: tuple  # ((item, count), ...) besides the bars
    price: int = 0  # item_template.BuyPrice, copper
    skill: int = 0  # item_template.RequiredSkillRank


def _iron(entry, rank, piece, piece_name, fire, teaches, bars, reagents, price, skill):
    return IronPlan(
        entry, "Plans: " + piece_name, rank, piece, piece_name, fire, teaches,
        bars, reagents, price, skill,
    )  # fmt: skip


PLANS = (
    _iron(17051, FRIENDLY, 17014, "Dark Iron Bracers", 18, 20874, 4,
          ((FIERY_CORE, 2), (LAVA_CORE, 2)), 70000, 295),
    _iron(19206, HONORED, 19148, "Dark Iron Helm", 35, 23636, 6,
          ((FIERY_CORE, 4), (LAVA_CORE, 4)), 60000, 300),
    _iron(19207, REVERED, 19164, "Dark Iron Gauntlets", 28, 23637, 6,
          ((FIERY_CORE, 3), (LAVA_CORE, 3)), 80000, 300),
    _iron(17052, REVERED, 17013, "Dark Iron Leggings", 30, 20876, 8,
          ((FIERY_CORE, 4), (LAVA_CORE, 4)), 180000, 300),
    _iron(20040, EXALTED, 20039, "Dark Iron Boots", 28, 24399, 6,
          ((FIERY_CORE, 3), (LAVA_CORE, 3)), 80000, 300),
)  # fmt: skip
_PIECES = {p.piece: p for p in PLANS}


def rank_index(rank: str) -> int:
    return _RANKS.index(rank)


@dataclass(frozen=True)
class IronStep:
    kind: str
    said: str
    plan: IronPlan | None = None


@dataclass(frozen=True)
class IronPipeline:
    plan: IronPlan | None
    step: IronStep | None

    @property
    def done(self) -> bool:
        return self.plan is None

    @property
    def line(self) -> str:
        if self.step is None:
            return "Dark Iron: every piece is made"
        return "Dark Iron: " + self.step.said


def skill_note() -> str:
    """Why the item book's skill numbers are not trusted."""
    realm = sorted({p.skill for p in PLANS})
    return (
        "the item book gives these crafts skill 315 and 320 but the classic "
        "cap is %d; the realm's item_template asks %s for the plans and is the "
        "authority" % (CLASSIC_SKILL, " and ".join(str(s) for s in realm))
    )


def _count(item: int, n: int) -> str:
    return "%d %s" % (n, ITEM_NAMES[item])


def _missing(plan: IronPlan, held: dict) -> tuple:
    return tuple(
        (item, need - held.get(item, 0))
        for item, need in plan.reagents
        if held.get(item, 0) < need
    )


def _grind_step(plan: IronPlan, rank: str) -> IronStep:
    if rank_index(rank) < rank_index(HONORED):
        said = "raise Thorium Brotherhood to %s with %s to buy %s" % (
            plan.rank,
            LOWER_LADDER,
            plan.name,
        )
        return IronStep(GRIND, said, plan)
    quests = ", ".join(_count(*needs[0]) for _q, needs in TURNINS)
    said = "raise Thorium Brotherhood to %s with %s's turn-ins (%s) to buy %s" % (
        plan.rank,
        VENDOR,
        quests,
        plan.name,
    )
    return IronStep(GRIND, said, plan)


def _buy_step(plan: IronPlan) -> IronStep:
    said = "buy %s from %s, who sells it at %s" % (plan.name, VENDOR, plan.rank)
    return IronStep(BUY, said, plan)


def _learn_step(plan: IronPlan) -> IronStep:
    said = "learn the Dark Iron smelt from %s before %s" % (SMELT_TRAINER, plan.name)
    return IronStep(LEARN, said, plan)


def _bars_step(plan: IronPlan, short: int) -> IronStep:
    said = "smelt %s from %s at %s" % (
        _count(DARK_IRON_BAR, short) + "s",
        _count(DARK_IRON_ORE, short * ORE_PER_BAR),
        FORGE,
    )
    return IronStep(SMELT, said, plan)


def _gather_step(plan: IronPlan, missing: tuple) -> IronStep:
    said = "gather %s for %s" % (
        ", ".join(_count(i, n) for i, n in missing),
        plan.piece_name,
    )
    return IronStep(GATHER, said, plan)


def _craft_step(plan: IronPlan) -> IronStep:
    said = "make %s (%d fire resistance) at %s" % (plan.piece_name, plan.fire, ANVIL)
    return IronStep(CRAFT, said, plan)


def _step_for(plan, known, rank, smelt_known, held) -> IronStep:
    if plan.entry not in known:
        if rank_index(rank) < rank_index(plan.rank):
            return _grind_step(plan, rank)
        return _buy_step(plan)
    if not smelt_known:
        return _learn_step(plan)
    short = plan.bars - held.get(DARK_IRON_BAR, 0)
    if short > 0:
        return _bars_step(plan, short)
    missing = _missing(plan, held)
    if missing:
        return _gather_step(plan, missing)
    return _craft_step(plan)


def iron_plan(known=(), rank=NEUTRAL, smelt_known=False, held=None, made=()):
    """The next step of the Dark Iron road for a guild that knows the plans
    `known`, stands at `rank`, has (or lacks) the smelt, holds the items in
    `held` ({entry: count}) and has made the pieces `made`."""
    plan = next((p for p in PLANS if p.piece not in made), None)
    if plan is None:
        return IronPipeline(None, None)
    step = _step_for(plan, set(known), rank, smelt_known, held or {})
    return IronPipeline(plan, step)


def iron_source(entry) -> str:
    """The road to the Dark Iron piece `entry`, said; "" for any other item."""
    plan = _PIECES.get(int(entry))
    if plan is None:
        return ""
    return "made at %s from %s, bought from %s at %s with the Thorium Brotherhood" % (
        ANVIL,
        plan.name,
        VENDOR,
        plan.rank,
    )


IRON_ROAD = (
    "Dark Iron plate (blacksmithing): reputation with the Thorium Brotherhood "
    "for Lokhtos's plans, the smelt for Dark Iron bars at the Black Forge, and "
    "the piece made at the Black Anvil; first step for a guild with nothing yet: "
    + iron_plan().line
    + "; "
    + skill_note()
)


# ---------------------------------------------------------------------------
# THE ERRAND THE ROAD'S NEXT STEP BECOMES (#480)
#
# overseer_command takes kind='quest' (a take or a turn-in) and kind='buy'
# (entry:N count:N max:N) and nothing for a smelt, a learn, a gather or a craft:
# those steps are said in the log line only.
#
# THE SAME GATES AS EVERY OTHER COUNTER ERRAND (craft_supply.pole_errand). A
# row is written only for a member standing at Lokhtos (his plans are in the
# reachable stock), with a free bag slot and the plan's price for a buy, and
# with something spare to hand in for a turn-in. A member who is not at the
# counter gets a walk (`walk_to`, the plan entry Lokhtos stocks) rather than
# a row the executor would refuse for range.
#
# OFF UNLESS ASKED FOR. The pass runs only with DARK_IRON_ENABLED=1. Learn,
# smelt, gather and craft still have no executor, and none of the counter rows
# has been seen to land live.
# ---------------------------------------------------------------------------

SMELT_SPELL = 14891  # Smelt Dark Iron
SOURCE = "overseer:dark-iron"
TOWN_CLAIMANT = "dark-iron"
REFUSED_RETRY_MINUTES = 360
ENABLE_ENV = "DARK_IRON_ENABLED"


def dark_iron_enabled(environ=None) -> bool:
    """Whether the Dark Iron pass may queue anything. Off unless set to 1."""
    env = os.environ if environ is None else environ
    value = str(env.get(ENABLE_ENV, "0")).strip()
    if value not in {"0", "1"}:
        raise ValueError("%s must be 0 or 1, not %r" % (ENABLE_ENV, value))
    return value == "1"


@dataclass(frozen=True)
class Smith:
    """What the world says of one blacksmith, read by the bridge."""

    name: str
    learned: frozenset = frozenset()
    standing: int = 0
    level: int = 60
    held: tuple = ()  # ((entry, count), ...)
    in_log: frozenset = frozenset()  # quest ids in the quest log
    rewarded: frozenset | None = frozenset()  # completed prerequisite quests
    money: int = 0
    free_slots: int = 0
    stocks: frozenset = frozenset()  # entries a reachable vendor sells

    def has(self, entry: int) -> int:
        return dict(self.held).get(entry, 0)


@dataclass(frozen=True)
class IronTurn:
    """One blacksmith's answer: the road, and the row, note or walk it makes."""

    pipe: IronPipeline
    errand: towntrip.Errand | None = None
    note: str = ""
    walk_to: int = 0  # an item entry Lokhtos stocks, when he is out of reach
    walk_npc: int = 0  # an NPC entry to reach before taking or turning in a quest


def spare(held: dict, made=()) -> dict:
    """What can be handed in without starving a planned piece.

    Ore is kept for every bar the unmade pieces still need; cores and leather
    are kept whole (KEPT_FOR_CRAFTS); Blood of the Mountain makes nothing here.
    """
    bars_needed = sum(p.bars for p in PLANS if p.piece not in made)
    bars_short = max(0, bars_needed - held.get(DARK_IRON_BAR, 0))
    out = {}
    for item in ITEM_NAMES:
        if item in KEPT_FOR_CRAFTS or item == DARK_IRON_BAR:
            continue
        have = held.get(item, 0)
        if item == DARK_IRON_ORE:
            have -= bars_short * ORE_PER_BAR
        if have > 0:
            out[item] = have
    return out


def _turnin(held: dict, made) -> int:
    """The first turn-in whose items are all spare, else 0."""
    free = spare(held, made)
    for quest, needs in TURNINS:
        if all(free.get(item, 0) >= n for item, n in needs):
            return quest
    return 0


def _burninate_turnin(smith: Smith) -> tuple[int, str]:
    """The next Burninate quest and its item preconditions, or a reason to wait."""
    if smith.level < 45:
        return 0, "%s is below level 45 for Burninate's reputation quests" % smith.name
    if smith.rewarded is None:
        return 0, "%s has no readable rewarded-quest history" % smith.name

    held = dict(smith.held)
    if WHAT_THE_FLUX not in smith.rewarded:
        if WHAT_THE_FLUX not in smith.in_log:
            return WHAT_THE_FLUX, ""
        if held.get(WHAT_THE_FLUX_ITEM, 0) < 1:
            return 0, "%s is still looking for Secret Plans: Fiery Flux" % smith.name
        return WHAT_THE_FLUX, ""

    turnins = (
        NEUTRAL_TURNINS if smith.standing < RANK_VALUE[FRIENDLY] else (FRIENDLY_TURNIN,)
    )
    active = next((row for row in turnins if row[0] in smith.in_log), None)
    if active is not None:
        choices = (active,)
    else:
        choices = turnins

    for quest, needs in choices:
        missing = [
            (item, count - held.get(item, 0))
            for item, count in needs
            if held.get(item, 0) < count
        ]
        if not missing:
            return quest, ""
        if active is not None:
            detail = ", ".join(
                "%d %s" % (count, ITEM_NAMES[item]) for item, count in missing
            )
            return 0, "%s needs %s for Burninate quest:%d" % (smith.name, detail, quest)

    return 0, "%s has no complete Burninate turn-in set" % smith.name


def _at_lokhtos(stocks) -> bool:
    return any(p.entry in stocks for p in PLANS)


def iron_member(
    smith: Smith, made=(), blocked=frozenset(), nearby_npcs=frozenset()
) -> IronTurn:
    """The road and the next counter row for one blacksmith.

    `made` is the pieces the guild has crafted (a durable record: the craft
    events, never the piece in somebody's bags, which is traded, worn or
    banked). `blocked` is (member, command) rows already pending or refused
    inside REFUSED_RETRY_MINUTES; those are not written again.
    """
    held = dict(smith.held)
    standing = smith.standing
    pipe = iron_plan(
        known={p.entry for p in PLANS if p.teaches in smith.learned},
        rank=rank_for(standing),
        smelt_known=SMELT_SPELL in smith.learned,
        held=held,
        made=set(made),
    )
    step = pipe.step
    if step is None or step.kind not in (GRIND, BUY):
        return IronTurn(pipe)
    plan = step.plan
    if step.kind == GRIND:
        if standing < TURNIN_MIN_STANDING:
            quest, note = _burninate_turnin(smith)
            if not quest:
                return IronTurn(pipe, note=note)
            if BURNINATE not in nearby_npcs:
                return IronTurn(
                    pipe,
                    note="%s needs Burninate for quest:%d" % (smith.name, quest),
                    walk_npc=BURNINATE,
                )
            verb = "turnin" if quest in smith.in_log else "take"
            errand = towntrip.Errand(
                smith.name, "quest", "%s quest:%d" % (verb, quest), step.said
            )
        else:
            quest = _turnin(held, made)
            if not quest:
                return IronTurn(
                    pipe,
                    note="%s holds nothing spare to hand in (cores "
                    "and leather are kept for the pieces and Flarecore)" % smith.name,
                )
            if not _at_lokhtos(smith.stocks):
                return IronTurn(
                    pipe,
                    note="%s is not at %s for a turn-in" % (smith.name, VENDOR),
                    walk_to=plan.entry,
                )
            verb = "turnin" if quest in smith.in_log else "take"
            errand = towntrip.Errand(
                smith.name, "quest", "%s quest:%d" % (verb, quest), step.said
            )
    else:
        if plan.entry not in smith.stocks:
            return IronTurn(
                pipe,
                note="%s is not at %s to buy %s" % (smith.name, VENDOR, plan.name),
                walk_to=plan.entry,
            )
        if smith.free_slots < 1:
            return IronTurn(
                pipe, note="%s has no free bag slot for %s" % (smith.name, plan.name)
            )
        if smith.money < plan.price:
            return IronTurn(
                pipe,
                note="%s cannot afford %s (%d copper against %d)"
                % (smith.name, plan.name, plan.price, smith.money),
            )
        errand = towntrip.Errand(
            smith.name,
            "buy",
            "entry:%d count:1 max:%d" % (plan.entry, plan.price),
            step.said,
            plan.price,
        )
    if (errand.member, errand.command) in blocked:
        return IronTurn(
            pipe,
            note="%s %s is pending or was refused, so it is "
            "not written again" % (smith.name, errand.command),
        )
    return IronTurn(pipe, errand=errand)


def iron_log(member: str, pipe: IronPipeline) -> str:
    """The line the Live criteria name: the member and the step it chose."""
    if pipe.step is None:
        return "dark iron: %s: every piece is made" % member
    return "dark iron: %s step %s: %s" % (member, pipe.step.kind, pipe.step.said)


def rank_for(standing: int) -> str:
    """The Thorium Brotherhood rank a standing value falls in."""
    reached = [r for r in _RANKS if RANK_VALUE[r] <= standing]
    return reached[-1] if reached else NEUTRAL
