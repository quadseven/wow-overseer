"""Pure bag-pressure and vendor-sale decisions for the family economy loop."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

import disposition
import fireplan
import gear
import jobs
import places
import raidlineup
import raidroles
import travel
import whiteweapon

# The trade-range judgement, re-exported for `handover` (#189) so there is one
# opinion about "standing together" and gear keeps its single importer.
TRADE_YARDS = gear.TRADE_YARDS
GIVE = gear.GIVE
MAIL = gear.MAIL
spots_from_rows = gear.spots_from_rows
within_trade_range = gear._within_trade_range

# Armor material classification, re-exported for equipscore and gearup so gear keeps its single importer.
ARMOR_CLOTH = gear.ARMOR_CLOTH
ITEM_CLASS_ARMOR = gear.ITEM_CLASS_ARMOR
ARMOR_MATERIAL_INVTYPES = gear.ARMOR_MATERIAL_INVTYPES
preferred_armor_subclass = gear.preferred_armor_subclass
armor_material_tier = gear.armor_material_tier

# The two item classes that are worn: weapons and armour. A bag is class 1 and
# is deliberately not here, because an empty bag is still slots.
EQUIPMENT_CLASSES = frozenset({2, 4})

# `item_template.bonding` as the core writes it. 3 is bind-on-use, which is
# still tradable while it sits in the bag, and 4 is a quest binding that the
# quest_item gate refuses long before binding is consulted. A value outside
# this map is a fact we do not have, and a row we cannot read the binding of
# is dropped rather than guessed at.
_BONDING = {
    0: disposition.BIND_NONE,
    1: disposition.BIND_ON_PICKUP,
    2: disposition.BIND_ON_EQUIP,
    3: disposition.BIND_NONE,
}

# item_instance.flags bit 1: ITEM_FIELD_FLAG_SOULBOUND.
_INSTANCE_SOULBOUND = 0x1


# EVERY (QUEST, ITEM) PAIR THE WORLD NAMES, READ IN ONE PASS (#4473). A quest
# names an item in eleven columns, which no index covers, so asking "which
# quest names this item" of quest_template itself scans every quest again for
# each carried stack. This turns the eleven columns into rows: quest_template
# is joined to the numbers 1 to 11, so it is read once, and the reader looks
# the item up in the result. DISTINCT is what keeps it one read: MySQL merges
# a plain derived table into the statement around it and scans again for each
# stack, and it never merges one with DISTINCT.
_QUEST_ITEM_COLUMNS = (
    "RequiredItemId1",
    "RequiredItemId2",
    "RequiredItemId3",
    "RequiredItemId4",
    "RequiredItemId5",
    "RequiredItemId6",
    "ItemDrop1",
    "ItemDrop2",
    "ItemDrop3",
    "ItemDrop4",
    "StartItem",
)
_QUEST_ITEM_CASE = (
    "CASE n.n "
    + " ".join(
        f"WHEN {n} THEN q.{column}" for n, column in enumerate(_QUEST_ITEM_COLUMNS, 1)
    )
    + " END"
)
_QUEST_ITEMS_SQL = (
    f"SELECT DISTINCT q.ID, q.AllowableRaces, {_QUEST_ITEM_CASE} AS item "  # noqa: S608 - module constants only
    "FROM acore_world.quest_template q JOIN ("
    + " UNION ALL ".join(
        f"SELECT {n} AS n" for n in range(1, len(_QUEST_ITEM_COLUMNS) + 1)
    )
    + f") n ON {_QUEST_ITEM_CASE} <> 0"
)

# WHETHER A QUEST ITEM IS STILL A QUEST ITEM (#144), as one SQL expression
# both readers splice in: bridge._VENDOR_ITEMS_SQL, which decides the sale,
# and map_server's Bags read, which says on the page what will happen. One
# spelling, so the page and the vendor cannot disagree about a stack.
#
# It used to be `it.class = 12` alone, which made every turn-in leftover a
# quest item for ever: measured on the dev family 2026-09-22, 85 of 259
# carried stacks were quest-class and 43 of them were asked for by no quest
# in the holder's log. A class-12 stack is a quest item when it starts a
# quest, or when a quest in the holder's log (a character_queststatus row
# whose status is not 0, QUEST_STATUS_NONE: complete-but-not-turned-in and
# failed-but-retryable still need the item; rewarded quests live in
# character_queststatus_rewarded and never appear here)
# names it as required, as a drop it collects, or as the item it hands out
# at the start. Anything else is ordinary goods, and `sellable` still asks
# for quality 1 or less and a vendor price, so a leftover with no price is
# never offered. Expects the aliases `it` (item_template), `ii`
# (item_instance) and `ci` (character_inventory).
#
# A QUEST STARTER IS A QUEST ITEM ONLY UNTIL ITS QUEST IS DONE (#233). It
# used to be `it.startquest > 0` alone, so a starter stayed protected for
# ever after its quest was turned in. It now asks the holder's own
# character_queststatus_rewarded for the quest it starts.
# A TURN-IN NOBODY IS ON (#4693). At the level cap a priced white quest-class
# item that no quest in the holder's log names is not held for a quest it could
# still take: such a turn-in pays no experience there, no pass takes it, and
# the stacks filled the bags a class quest and a run need. The items the fire
# plan turns in for reputation stay. A holder whose level is unread keeps its
# stacks, and an item with no vendor price is untouched, so nothing here lets a
# destroy through.
LEVEL_CAP = 60
_SPARE_TURNIN_SQL = (
    "(it.class = 12 AND it.Quality <= 1 AND it.SellPrice > 0 "  # noqa: S608 - module constants only
    "AND it.entry NOT IN (%d, %d) "
    "AND COALESCE((SELECT chl.level FROM characters chl "
    "WHERE chl.guid = ci.guid), 0) >= %d)"
    % (fireplan.INCENDOSAUR_SCALE, fireplan.DARK_IRON_RESIDUE, LEVEL_CAP)
)

# The same test for a stack of any class: does an open quest name it, or does
# it start a quest not yet rewarded? QUEST_NEEDED_SQL gates it to class 12;
# the guild sale also asks it of a consumable (#1592), which a quest may name.
STACK_QUEST_NEEDED_SQL = (
    "((it.startquest > 0 AND NOT EXISTS ("  # noqa: S608 - module constants only
    "SELECT 1 FROM character_queststatus_rewarded qr "
    "WHERE qr.guid = ci.guid AND qr.quest = it.startquest)) OR EXISTS ("
    "SELECT 1 FROM character_queststatus qs "
    "JOIN acore_world.quest_template qt ON qt.ID = qs.quest "
    "WHERE qs.guid = ci.guid AND qs.status <> 0 AND ii.itemEntry IN ("
    "qt.RequiredItemId1, qt.RequiredItemId2, qt.RequiredItemId3, "
    "qt.RequiredItemId4, qt.RequiredItemId5, qt.RequiredItemId6, "
    "qt.ItemDrop1, qt.ItemDrop2, qt.ItemDrop3, qt.ItemDrop4, qt.StartItem))"
    # A QUEST THE HOLDER HAS NOT TAKEN YET (#2607): the item belongs to a quest
    # it could still do, so the answer is to go and finish it, not to sell or
    # destroy the item. Counts a quest not rewarded whose race gate lets the
    # holder's race take it (AllowableRaces 0 is every race), at any level.
    # The two holder tests sit in the MAX and not in the WHERE (#4473): with
    # them in the WHERE, MySQL walks the whole list of pairs for each stack
    # instead of looking the item up by key.
    " OR (NOT " + _SPARE_TURNIN_SQL + " AND COALESCE((SELECT MAX("
    "NOT EXISTS (SELECT 1 FROM character_queststatus_rewarded qr2 "
    "WHERE qr2.guid = ci.guid AND qr2.quest = qt2.ID) "
    "AND (qt2.AllowableRaces = 0 OR (qt2.AllowableRaces & (1 << ("
    "(SELECT ch.race FROM characters ch WHERE ch.guid = ci.guid) - 1))) <> 0)) "
    "FROM (" + _QUEST_ITEMS_SQL + ") qt2 WHERE qt2.item = ii.itemEntry), 0)))"
)
QUEST_NEEDED_SQL = "(it.class = 12 AND " + STACK_QUEST_NEEDED_SQL + ")"

# A QUEST IN THE HOLDER'S OWN LOG NAMES THE ITEM, OF ANY CLASS. The loot policy
# asks this of every carried stack it is about to sell, destroy or disenchant:
# a quest the holder is on (a character_queststatus row whose status is not 0)
# that requires the item, drops it, or hands it out at the start. It is the
# log half of STACK_QUEST_NEEDED_SQL without its class gate, because a common
# trade good (a bomb, a bar, a cloth) is quest-named too. Expects the aliases
# `it` (item_template) and `ii` (item_instance); the holder is ii.owner_guid.
LOG_QUEST_NEEDED_SQL = (
    "EXISTS (SELECT 1 FROM character_queststatus qs "
    "JOIN acore_world.quest_template qt ON qt.ID = qs.quest "
    "WHERE qs.guid = ii.owner_guid AND qs.status <> 0 AND ii.itemEntry IN ("
    "qt.RequiredItemId1, qt.RequiredItemId2, qt.RequiredItemId3, "
    "qt.RequiredItemId4, qt.RequiredItemId5, qt.RequiredItemId6, "
    "qt.ItemDrop1, qt.ItemDrop2, qt.ItemDrop3, qt.ItemDrop4, qt.StartItem))"
)


# THE DARKMOON DECK CARDS (#2607). A card is "<Ace to Eight> of <Beasts,
# Elementals, Portals or Warlords>", a deck is "<suit> Deck", and a finished
# deck turns in for a "Darkmoon Card:" trinket. Itemplan applies the set
# threshold to cards; the ordinary sale and destroy passes still protect every
# Darkmoon item unless itemplan explicitly routes a failed listing to vendor.
_DARKMOON_RANKS = ("Ace", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight")
# A deck's ranks in order, for a reader that lists what is held or missing.
DARKMOON_RANKS = _DARKMOON_RANKS
_DARKMOON_SUITS = ("Beasts", "Elementals", "Portals", "Warlords")
_DARKMOON_CARDS = {
    "%s of %s" % (rank, suit): (rank, suit)
    for rank in _DARKMOON_RANKS
    for suit in _DARKMOON_SUITS
}
_DARKMOON_NAMES = frozenset(
    set(_DARKMOON_CARDS) | {"%s Deck" % s for s in _DARKMOON_SUITS}
)
KEPT_DARKMOON = "Darkmoon item reserved for the item plan"


def darkmoon_card(name: str) -> tuple[str, str] | None:
    """Return a recognized card's (rank, deck suit), excluding decks/trinkets."""
    return _DARKMOON_CARDS.get(str(name or "").strip())


def is_darkmoon(name) -> bool:
    """A Darkmoon card, deck or deck trinket by its name."""
    text = str(name or "").strip()
    return text in _DARKMOON_NAMES or text.startswith("Darkmoon Card:")


def owner_keeps(name: str, keep_names) -> bool:
    """Has the owner marked this item by name as never-dispose (tracker-009c6e25)?

    A LIST OF NAMES, NOT OF GUIDS, and deliberately. The owner types this,
    and a guid is a number that changes every time an item is re-looted while
    "Dervish Buckler" is the thing he means. Matched case-insensitively on the
    whole name for the same reason - "dervish buckler" is the same mark.

    The list is passed in rather than read from the environment here, because
    this module is pure and the seam is worth more than the convenience: a
    test can hand it a mark, and bridge.py can hand it the deployment's.
    """
    if not keep_names:
        return False
    return str(name).strip().casefold() in {
        str(k).strip().casefold() for k in keep_names if str(k).strip()
    }


@dataclass(frozen=True)
class ItemForSale:
    quality: int
    quest_item: bool = False
    reagent: bool = False
    profession_needed: bool = False
    sell_price: int = 0


# ITEM_QUALITY_UNCOMMON. The world's destroy verb refuses anything above it
# unless the row says `allow:quality`, and this side never says it.
DESTROY_MAX_QUALITY = 2
# The build fact the module reports (`overseer_build.destroy_starter = 'starter'`)
# when it accepts `allow:starter` on `destroy` rows (#3731).
DESTROY_STARTER_CAPABILITY_FACT = "destroy_starter"
DESTROY_STARTER_CAPABILITY = "starter"
# Approved grey-starter ceiling at LEVEL_CAP (60): quest levels 1..47 release,
# while 48+ (such as Yeti Hides and Williden's Journal) and scaling (<= 0) stay.
GREY_STARTER_MAX_QUEST_LEVEL = 47
# High-value attunement/raid quest starters kept unconditionally alongside the
# level ceiling (Blackhand's Command, General Drakkisath's Command, Essence of
# Eranikus).
GREY_STARTER_KEEP_ENTRIES = frozenset({18987, 12780, 10454})
_GREY_STARTER_EXCLUDED_ENTRIES = GREY_STARTER_KEEP_ENTRIES | frozenset(
    {fireplan.INCENDOSAUR_SCALE, fireplan.DARK_IRON_RESIDUE}
)


_GREY_STARTER_HOLDER_EXPRS = frozenset({"ci.guid", "ii.owner_guid"})


def grey_starter_sql(holder_guid_expr: str = "ci.guid") -> str:
    """SQL predicate for a zero-price grey quest starter at level cap (#3731).

    Expects aliases `it` (item_template), `ii` (item_instance), and one of the
    known holder guid columns (`ci.guid` in `_VENDOR_ITEMS_SQL`, `ii.owner_guid`
    in `_EPIC_FACTS_SQL`). Only matches general non-class starters with
    `0 < QuestLevel <= 47`, `SellPrice = 0`, `Quality <= 2`, holder level >= 60
    (unread 0 fails closed), and no active quest in the holder's log naming the
    item or matching `it.startquest`.
    """
    if holder_guid_expr not in _GREY_STARTER_HOLDER_EXPRS:
        raise ValueError(f"unsupported holder_guid_expr: {holder_guid_expr!r}")
    excluded = ", ".join(str(e) for e in sorted(_GREY_STARTER_EXCLUDED_ENTRIES))
    return (
        "(it.startquest > 0 AND it.SellPrice = 0 AND it.Quality <= %d "  # noqa: S608 - module constants only
        "AND it.entry NOT IN (%s) "
        "AND COALESCE((SELECT chl.level FROM characters chl "
        "WHERE chl.guid = %s), 0) >= %d "
        "AND EXISTS (SELECT 1 FROM acore_world.quest_template sq "
        "LEFT JOIN acore_world.quest_template_addon sqa ON sqa.ID = sq.ID "
        "WHERE sq.ID = it.startquest AND sq.QuestLevel > 0 "
        "AND sq.QuestLevel <= %d AND COALESCE(sqa.AllowableClasses, 0) = 0) "
        "AND NOT EXISTS (SELECT 1 FROM character_queststatus qs0 "
        "WHERE qs0.guid = %s AND qs0.quest = it.startquest AND qs0.status <> 0) "
        "AND NOT EXISTS (SELECT 1 FROM character_queststatus qs "
        "JOIN acore_world.quest_template qt ON qt.ID = qs.quest "
        "WHERE qs.guid = %s AND qs.status <> 0 AND ii.itemEntry IN ("
        "qt.RequiredItemId1, qt.RequiredItemId2, qt.RequiredItemId3, "
        "qt.RequiredItemId4, qt.RequiredItemId5, qt.RequiredItemId6, "
        "qt.ItemDrop1, qt.ItemDrop2, qt.ItemDrop3, qt.ItemDrop4, qt.StartItem)))"
        % (
            DESTROY_MAX_QUALITY,
            excluded,
            holder_guid_expr,
            LEVEL_CAP,
            GREY_STARTER_MAX_QUEST_LEVEL,
            holder_guid_expr,
            holder_guid_expr,
        )
    )


GREY_STARTER_SQL = grey_starter_sql("ci.guid")


@dataclass(frozen=True)
class SellCandidate:
    """A carried stack the world executor may offer to a vendor."""

    holder: str
    item_guid: int
    count: int
    item: ItemForSale
    allow_starter: bool = False
    allow_bound: bool = False


def vendor_candidates(rows: Iterable[dict], keep_names=()) -> tuple[SellCandidate, ...]:
    """Select only explicitly classified, safe carried vendor goods.

    The adapter supplies flags from world data. Missing flags are dangerous
    and therefore become False only for positive facts such as ``quest_item``;
    unknown identity, price, or count keeps the row out of the action queue.

    `keep_names` is the owner's own never-dispose mark and is checked on this
    path as well as the gear path, because a mark the owner has to remember to
    put on the right one of two lists is not a protection.
    """
    out = []
    for row in rows:
        candidate, _why = _vendor_reading(row, keep_names)
        if candidate is not None:
            out.append(candidate)
    return tuple(out)


# Why a carried row is not offered to a vendor, in the words the bag hold
# names it by (#986). One reading decides both the sale and the reason, so the
# reason a hold gives cannot disagree with the sale the pass would write.
KEPT_TABARD = "the guild tabard"
KEPT_BY_OWNER = "kept by the owner"
KEPT_UNREAD = "sale facts unread"
# A stack a vendor may be offered and the row writer would refuse (#4485).
KEPT_BY_POLICY = "kept by the guild's loot, bank or keep rules"
KEPT_QUEST = "a quest item"
KEPT_REAGENT = "a reagent"
KEPT_PROFESSION = "profession stock"
KEPT_RECIPE = "recipe waiting for the item plan"
KEPT_QUALITY = "uncommon or better"
KEPT_NO_PRICE = "no vendor price"
KEPT_CONSUMABLE = "food, drink or a potion its own AI uses"
# Item class 0 in item_template: food, drink, potions, scrolls, bandages.
CONSUMABLE_CLASS = 0
RECIPE_CLASS = 9
# What this module's sale never takes as a reagent: item class 5 (the Ankh), and
# class 15 subclass 1, where the symbols, candles, runes and powders of the class
# spells are (#2622). Which of them a holder needs is the item plan's to say.
REAGENT_SQL = "(it.class = 5 OR (it.class = 15 AND it.subclass = 1))"

_SALE_FLAGS = ("quest_item", "reagent", "profession_needed")


def _early_refusal(row: dict, keep_names=()) -> str:
    """Why a row is kept before its sale facts are read; '' when none applies."""
    try:
        if int(row.get("entry", 0)) == GUILD_TABARD_ENTRY:
            return KEPT_TABARD
    except (TypeError, ValueError):
        return KEPT_UNREAD
    if owner_keeps(row.get("name", ""), keep_names):
        return KEPT_BY_OWNER
    if is_darkmoon(row.get("name", "")):
        return KEPT_DARKMOON
    if _class_of(row) == RECIPE_CLASS:
        return KEPT_RECIPE
    return ""


def _vendor_reading(row: dict, keep_names=()) -> tuple:
    """(SellCandidate, '') for a row a vendor may be offered, else (None, why)."""
    early = _early_refusal(row, keep_names)
    if early:
        return None, early
    try:
        item = ItemForSale(
            quality=int(row["quality"]),
            quest_item=bool(row.get("quest_item", True)),
            reagent=bool(row.get("reagent", True)),
            profession_needed=bool(row.get("profession_needed", True)),
            sell_price=int(row["sell_price"]),
        )
        candidate = SellCandidate(
            holder=str(row["holder"]),
            item_guid=int(row["item_guid"]),
            count=int(row.get("count", 0)),
            item=item,
        )
    except (KeyError, TypeError, ValueError):
        return None, KEPT_UNREAD
    if candidate.item_guid <= 0 or candidate.count <= 0:
        return None, KEPT_UNREAD
    # A CONSUMABLE THAT IS NOT GREY STAYS IN THE BAG (wow-overseer#2017). Its
    # own AI eats, drinks and drinks potions from it between pulls; the healer
    # that sold its only drink stalled eight dungeon clears in two days on
    # "low mana". The guild rule (vendorsale.verdict) keeps the same class.
    # A row without the column keeps the old answer: every adapter that reads
    # carried goods for this pass selects it.
    if item.quality >= 1 and _class_of(row) == CONSUMABLE_CLASS:
        return None, KEPT_CONSUMABLE
    if sellable(item):
        return candidate, ""
    if any(flag not in row for flag in _SALE_FLAGS):
        return None, KEPT_UNREAD
    if item.quest_item:
        return None, KEPT_QUEST
    if item.reagent:
        return None, KEPT_REAGENT
    if item.profession_needed:
        return None, KEPT_PROFESSION
    if item.quality > 1:
        return None, KEPT_QUALITY
    return None, KEPT_NO_PRICE


def _class_of(row: dict):
    """The row's item_template class, or None when it was not read."""
    try:
        return int(row["item_class"])
    except (KeyError, TypeError, ValueError):
        return None


def vendor_refusal(row: dict, keep_names=()) -> str:
    """Why `vendor_candidates` leaves this carried row out; '' when it sells."""
    return _vendor_reading(row, keep_names)[1]


def freeable_greys(rows, keep_names=()) -> dict:
    """name -> (gear.Freeable,) for the cheapest grey a vendor would buy.

    The make-room half of a full receiver's hand-off (#550). One per member,
    lowest total value first and guid to break a tie, so two passes over
    unchanged bags propose the same stack. Quality 0 is the "grey" a player
    throws away; quest items, reagents, profession stock and the owner's keep
    mark are already refused by `_vendor_reading`, and an unreadable row is
    left out rather than guessed at.
    """
    best: dict = {}
    for row in rows or ():
        candidate, _why = _vendor_reading(row, keep_names)
        if candidate is None or int(candidate.item.quality) != 0:
            continue
        try:
            name = str(row["name"])
            entry = int(row["entry"])
        except (KeyError, TypeError, ValueError):
            continue
        key = (
            int(candidate.item.sell_price) * int(candidate.count),
            int(candidate.item_guid),
        )
        if candidate.holder not in best or key < best[candidate.holder][0]:
            best[candidate.holder] = (
                key,
                gear.Freeable(guid=int(candidate.item_guid), entry=entry, name=name),
            )
    return {name: (free,) for name, (_key, free) in best.items()}


# How many kept items a floor reason names by name.
FLOOR_REASON_EXAMPLES = 3


def floor_reason(name: str, sellable: int, rows: Iterable[dict], keep_names=()) -> str:
    """One sentence on what a vendor can do for `name`, a member at the floor.

    `sellable` is the vendor pass's own count for the member (bridge
    `_sellable_per_holder` plus lockbox and clearance sales), `rows` its
    carried rows as `vendor_candidates` reads them. A member with something
    to sell is told how much; one with nothing is told exactly what it
    carries instead, by reason and by the first items' names, because "no
    town pass has made room" alone held a family five hours with nobody able
    to say why (#986).
    """
    if sellable > 0:
        return "%s carries %d stack(s) a vendor will buy" % (name, sellable)
    kept: dict[str, int] = {}
    examples = []
    for row in rows or ():
        if str(row.get("holder", "")) != str(name):
            continue
        why = vendor_refusal(row, keep_names) or KEPT_BY_POLICY
        kept[why] = kept.get(why, 0) + 1
        if len(examples) < FLOOR_REASON_EXAMPLES:
            examples.append("%s (%s)" % (row.get("name") or "an unnamed item", why))
    if not kept:
        return (
            "%s carries nothing a vendor will buy, and no carried item was read" % name
        )
    counts = ", ".join(
        "%d %s" % (count, why)
        for why, count in sorted(kept.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    return "%s carries nothing a vendor will buy: %d stack(s) kept (%s), e.g. %s" % (
        name,
        sum(kept.values()),
        counts,
        ", ".join(examples),
    )


# ITEM_CLASS_QUEST in item_template.class.
QUEST_CLASS = 12

# Guild Tabard (item 5976) is the family's persistent guild identity. It is
# bought again when the current copy is sold, so it is never vendor stock.
GUILD_TABARD_ENTRY = 5976


def destroy_candidates(
    rows: Iterable[dict], keep_names=(), *, allow_starter: bool = False
) -> tuple[SellCandidate, ...]:
    """Released quest items no vendor will buy, for the world's destroy verb.

    A class-12 stack that QUEST_NEEDED_SQL no longer protects and that has a
    sell price goes down the ordinary sell path. One with NO price can never
    leave the bags that way: the core's sale refuses SellPrice 0. The world
    executor destroys such a stack on a `destroy guid:<n> count:<n>` row
    (tracker-bb9e82a5), re-checking the holder's quest log itself.

    When `allow_starter` is True (only once the running module advertises
    `overseer_build.destroy_starter = 'starter'`, #3731), rows explicitly
    marked `grey_starter` are also accepted regardless of item class (covering
    the class-4 BoP and class-15 starters without widening `item_class`
    generally) and emit `allow:starter` (plus `allow:bound` for equipment-class
    starters).

    NARROW ON PURPOSE. Only a price of exactly 0, only Uncommon or below, never
    a reagent, a profession's stock, a kept starter entry, a Darkmoon item or
    an owner-kept name. Everything else keeps its existing route.
    """
    out = []
    for row in rows:
        if owner_keeps(row.get("name", ""), keep_names) or is_darkmoon(
            row.get("name", "")
        ):
            continue
        try:
            item_class = int(row["item_class"])
            entry = int(row.get("entry") or 0)
            is_released_leftover = (
                item_class == QUEST_CLASS
                and "quest_item" in row
                and not bool(row["quest_item"])
            )
            is_grey_starter = allow_starter and bool(row.get("grey_starter"))
            if not is_released_leftover and not is_grey_starter:
                continue
            if is_grey_starter and entry in _GREY_STARTER_EXCLUDED_ENTRIES:
                continue
            if int(row["sell_price"]) != 0 or int(row["quality"]) > DESTROY_MAX_QUALITY:
                continue
            if bool(row.get("reagent", True)) or bool(
                row.get("profession_needed", True)
            ):
                continue
            starter_flag = is_grey_starter and not is_released_leftover
            candidate = SellCandidate(
                holder=str(row["holder"]),
                item_guid=int(row["item_guid"]),
                count=int(row["count"]),
                item=ItemForSale(quality=int(row["quality"]), sell_price=0),
                allow_starter=starter_flag,
                allow_bound=starter_flag and item_class in EQUIPMENT_CLASSES,
            )
        except (KeyError, TypeError, ValueError):
            continue
        if candidate.holder and candidate.item_guid > 0 and candidate.count > 0:
            out.append(candidate)
    return tuple(out)


def destroy_command(candidate: SellCandidate) -> str:
    """The world's destroy grammar: the whole stack, with explicit flags only
    when set (`allow:bound` / `allow:starter`)."""
    parts = ["destroy", "guid:%d" % candidate.item_guid, "count:%d" % candidate.count]
    if candidate.allow_bound:
        parts.append("allow:bound")
    if candidate.allow_starter:
        parts.append("allow:starter")
    return " ".join(parts)


def vendor_batch(
    candidates: Iterable[SellCandidate],
) -> tuple[str, tuple[SellCandidate, ...]]:
    """Choose one holder's safe stacks for a single vendor errand.

    The world executor sells items carried by the character named on each
    command. Sending every holder to one leader's vendor position makes all
    but the leader fail the core's interaction-range check, so one pass must
    be scoped to one travelling holder.
    """
    grouped: dict[str, list[SellCandidate]] = {}
    for candidate in candidates:
        if not isinstance(candidate, SellCandidate) or not candidate.holder:
            continue
        grouped.setdefault(candidate.holder, []).append(candidate)
    if not grouped:
        return "", ()
    holder = sorted(grouped)[0]
    return holder, tuple(grouped[holder])


def vendor_holders_to_queue(
    candidates: Iterable[SellCandidate],
    *,
    leader: str,
    leader_at_counter: bool,
    holder_at_counter,
    leader_walking: bool,
    leader_leaving: bool = False,
) -> tuple:
    """Which candidate holders may receive sell rows this pass.

    The leader's arrival owns the family's vendor trip, but a sale is judged on
    the SELLER's own range, so the leader standing at the counter does not make
    a follower's rows work. The world refuses a sale from a seller out of reach
    at once and does not hold the row until the seller catches up
    (tracker-f0240794 stopped that). Measured on wow-dev 2026-11-08: the
    leader of one family sold at a counter in a city while four followers
    1,600 to 4,300 yards away were written the same pass and all four answered
    `vendor not in range`, again every few minutes (wow-overseer#1962: 133
    refused sell rows in the day before the ship, 509 after). So the leader
    stands as its own holder and every other holder queues only when it is at
    a counter itself.

    A LEADER NOT AT A COUNTER GETS ROWS ONLY WHILE IT WALKS TO ONE (#297).
    `leader_walking` is whether the leader carries this pass's vendor aim. The
    leader used to be queued on the premise that it was on its way, and when
    another errand held its travel column it was on its way nowhere. Measured
    on wow-dev 2026-09-24: the Horde leader held a trainer walk the economy may
    not take, and 57 sell rows written from where it stood all answered
    `vendor not in range`, until the item memory refused those items outright.

    AND WALKING TO ONE IS NOT ENOUGH EITHER (#4222). The world refuses a sale
    out of reach at once and holds nothing (tracker-f0240794), so a row
    written on the way is a refusal: Jug's nine on wow-dev 2026-12-12 came
    back `vendor not in range` at 66.7 yards. `leader_walking` no longer
    queues anything; the next pass writes the rows once the leader stands at
    the counter. A leader read at a counter while another pass's errand holds
    its column (`leader_leaving`) is walking off it: Grug's six, read 7.3
    yards from the counter, were refused at 17 yards on the way to an
    auctioneer.
    """
    holders = sorted(
        {
            candidate.holder
            for candidate in candidates
            if getattr(candidate, "holder", "")
        }
    )
    return tuple(
        name
        for name in holders
        if (
            name == leader
            and (leader_at_counter or holder_at_counter(name))
            and not leader_leaving
        )
        or (name != leader and holder_at_counter(name))
    )


def leader_leaving(current_aim, aimed: bool) -> bool:
    """Is the leader walking off the counter on another pass's errand?

    True when the leader's travel column, read before this pass asked for the
    vendor aim, carried another errand and this pass did not take it (#4222:
    the auction pass held 'auctioneer' on Grug and walked him off the counter
    nine seconds before his rows were written). A refused ask on an empty
    column is not leaving: the town slot also refuses for reasons that leave
    the leader standing (a starved pass owed the free column, a dead or
    instanced leader), and a leader standing in sell reach keeps its rows.
    The vendor keyword is our own errand, whoever wrote it.
    """
    aim = str(current_aim or "").strip()
    return bool(aim) and aim != "vendor" and not aimed


# THE MODULE'S SELL REACH (#4222). DoSell refuses `vendor not in range` unless
# the core's GetNPCIfCanInteractWith passes for a vendor, and that gate is
# INTERACTION_DISTANCE, five yards. It refuses at once and holds nothing
# (tracker-f0240794). The town box (bridge TOWN_COUNTER_YARDS, 8) is wider on
# purpose for the buy, bank and repair passes and stays as it is; only a sell
# row waits for this. Measured on wow-dev 2026-12-12: Grug read 7.3 yards from
# Kyra Boucher, inside the town box, and all six rows written there were
# refused. A centre distance is read against it, which is never looser than
# the core's own check.
SELL_REACH_YARDS = 5.0


def in_sell_reach(offsets) -> bool:
    """Is a seller with these (dx, dy, dz) to its nearest vendor in reach?

    None, or an offset that does not read as a number, is not in reach: a
    row written on a guess is a refusal.
    """
    if not offsets:
        return False
    try:
        yards = sum(float(axis) ** 2 for axis in offsets) ** 0.5
    except (TypeError, ValueError):
        return False
    return yards <= SELL_REACH_YARDS


def at_sell_counter(town_vendor, offsets) -> bool:
    """At a counter a sale can be made from: inside the town box AND inside the
    module's sell reach (#4222). The vendor errand step reads this, so a
    leader standing in the box but out of reach is AIM and the vendor keyword
    walks it the last yards to the same nearest vendor; the module closes the
    gap (CounterArrival::CloseTheGap) and the next pass writes the rows."""
    return bool(town_vendor) and in_sell_reach(offsets)


def town_run_needed(
    used: int, slots: int, minimum_free: int = 2, pressure_percent: int = 90
) -> bool:
    """Return whether bag pressure warrants a vendor run."""
    if slots <= 0 or used < 0 or used > slots:
        return False
    free = slots - used
    return free <= minimum_free or used * 100 >= slots * pressure_percent


# The world-side town trip uses the same boundary. If this is lower, the module
# can walk the family to a vendor and hold it there while the bridge refuses to
# write the sale rows that are the trip's transaction.
TOWN_RUN_FREE_SLOTS = 3


def family_town_run_needed(
    free_slots: dict[str, int],
    minimum_free: int = TOWN_RUN_FREE_SLOTS,
    sellable: dict[str, int] | None = None,
) -> bool:
    """Return whether any measured family member needs a vendor visit.

    The bridge's capacity query returns free slots rather than used and total
    counts. A conservative pressure floor is enough for the trigger: a
    member at or below it can no longer reliably receive loot or materials.
    Unknown and negative readings fail closed, so a broken read cannot send
    the family on a blind trip.

    `sellable` IS THE "COULD A VENDOR EVEN HELP?" HALF (tracker-e3de33e8), and
    without it this predicate asks only half the question. Measured live
    2026-09-19: Og sat at 0 free slots of 62 while carrying 20 recipes, 16
    quest items, 7 green armour pieces and 6 gems - every one of them
    deliberately protected - plus a single spare bag. Selling everything a
    vendor would accept lifts him to 1, still under a trigger of 3, so the
    pressure he raised could never be answered and never cleared. The vendor
    pass took the travel column on that pressure every cycle, wrote no sale,
    and starved gathering for hours; tracker-658926c2 had to bound the urgent path
    precisely because this predicate kept re-arming it.

    So a member only counts when a vendor trip could actually lift them past
    the trigger: `free + sellable > minimum_free`. A member nobody can
    relieve is a real problem - it is just not a VENDOR problem, and the
    relief has to come from the guild bank or a hand-off instead.

    Omitting a name from `sellable` reads as "nothing to sell", which keeps
    the existing fail-closed bias: an unknown read must not send the family
    on a blind trip. Passing `None` disables the half entirely and preserves
    the original behaviour for callers that only want "is anyone low".
    """
    if not free_slots or minimum_free < 0:
        return False
    low = [
        (name, free)
        for name, free in free_slots.items()
        if isinstance(free, int) and free >= 0 and free <= minimum_free
    ]
    if not low:
        return False
    if sellable is None:
        return True
    for name, free in low:
        offered = sellable.get(name, 0)
        if not isinstance(offered, int) or offered < 0:
            continue
        if free + offered > minimum_free:
            return True
    return False


# THE ROOM A VENDOR TRIP MAKES AT THE FLOOR IS THE FAMILY'S. One walk to a
# counter sells every holder's stacks, so the slots it frees for the members
# at the floor are counted together and not one member at a time. The bar is
# the trigger's own width: a trip that frees fewer slots than the floor is
# wide leaves the family where it was, and the ordinary sale wait
# (vendor_wait_trip below) is the route for that.
FAMILY_SALE_SLOTS = TOWN_RUN_FREE_SLOTS


def family_sale_slots(free_slots: dict, sellable: dict) -> int:
    """The free slots a vendor trip would free for the members it lifts.

    THE LIFT, NOT THE COLLECTIVE COUNT (#1309). One walk to a counter sells
    every holder's stacks, so the slots it frees at the floor are the family's.
    `family_town_run_needed` asks a different question - whether selling lifts
    a member past the trigger, which is what the campaign needs to open - and
    it asks it of one member at a time, so a family whose members at the floor
    each carry a few stacks, none of them enough to clear the trigger alone,
    never cleared the bar on anybody.

    Measured on the dev realm 2026-10-19: Grog, Og and Ugga, each carrying
    stacks a vendor would buy, and a family held at the floor by Bork, whose
    68 stacks (34 uncommon or better, 24 profession stock, 5 a quest item and
    5 with no vendor price) no vendor will buy at all. The vendor pass took
    no trip, wrote no sale rows, and logged "no vendor within reach" for the
    three of them on every pass, so the health endpoint read them as stuck
    for 2.2 hours.

    A family that is not at the floor frees nothing: there is nothing to
    relieve then. A member nobody can relieve - one who carries nothing a
    vendor will buy - contributes nothing, which is the half that kept the
    vendor pass off a column it could not use (tracker-e3de33e8).

    A member the vendor cannot lift past the trigger contributes nothing
    either: selling his stacks leaves him at the floor, so the trip frees the
    floor for nobody. Only stacks that take a member past
    `TOWN_RUN_FREE_SLOTS` count, the same test `family_town_run_needed`
    applies per member. A family held at the floor by a member who carries
    only what it keeps, while its questing members loot a few vendor stacks
    between them, used to re-arm the trip on every pass: the trip took the
    leader's walk, sold those stacks, left the floor where it was, and the
    bag-room hold never ended. Zug's family read "waits for bag room" for
    2.2 hours on exactly that (2026-10-20).

    ONLY THE FLOOR'S STACKS COUNT (#1243). A slot freed in the bags of a
    member with room is not a slot in anybody's at the floor. Counting them
    re-armed the trip for a family held there by a member who carries only
    what it keeps: its questing members loot three vendor stacks between them
    in minutes, so every pass took the leader's walk for a sale that left the
    floor where it was, and the bag-room hold never ended.

    THIS IS NOT THE CAMPAIGN'S QUESTION. Whether the run may open is
    `campaign_resume_short`'s, per member and at the resume floor, and it is
    unchanged: a family whose binding member cannot be lifted still cannot
    run. What the trip buys here is the room the goods leave behind and the
    goods themselves, and a member at the floor who carries things it cannot
    sell is stuck on exactly that until a vendor takes them.

    THE COLLECTIVE COUNT IS `family_shared_sale_slots` below, and the two
    answer different questions: this one asks whether the trip lifts a
    member off the floor, which is what the bag-room hold asks before it
    waits on a trip.
    """
    freed = 0
    for name, free in (free_slots or {}).items():
        if not (isinstance(free, int) and 0 <= free <= TOWN_RUN_FREE_SLOTS):
            continue
        offered = (sellable or {}).get(name, 0)
        if not isinstance(offered, int) or offered <= 0:
            continue
        if free + offered <= TOWN_RUN_FREE_SLOTS:
            # Selling this member's stacks leaves him at the floor: the trip
            # does not make room for him, so it frees the floor for nobody.
            continue
        freed += offered
    return freed


def family_shared_sale_slots(free_slots: dict, sellable: dict) -> int:
    """The free slots ONE WALK TO A COUNTER frees for the members at the floor.

    THE COLLECTIVE COUNT (#1204), NOT THE LIFT (#1309). One walk to a counter
    sells every holder's stacks, so the slots it frees at the floor are the
    family's, counted together and not one member at a time. A family whose
    members at the floor each carry a few stacks a vendor would buy - none of
    them enough to clear the trigger of 3 free slots alone - never clears the
    bar on anybody, and the vendor pass sat in counter mode writing no sale
    while every holder with something to sell logged "no vendor within reach"
    on every pass. Measured on the dev realm 2026-10-19: Grog, Og and Ugga,
    each carrying stacks a vendor would buy, and a family held at the floor by
    Bork, whose 68 stacks no vendor will buy at all.

    Only the floor's stacks count (#1243): a slot freed in a bag with room is
    no slot at the floor. A member nobody can relieve - one who carries
    nothing a vendor will buy - contributes nothing, which keeps the vendor
    pass off a column it could not use. A family that is not at the floor
    frees nothing: there is nothing to
    relieve then.

    WHY THIS IS NOT `family_sale_slots` (#1309). That one counts the stacks
    of the members the trip LIFTS off the floor, and that is the question
    the bag-room HOLD asks before it waits on a trip: a hold that waits on a
    trip which cannot lift the member that pins the family waits for ever,
    and Zug's family read "waits for bag room" for 2.2 hours on 2026-10-20.
    This one asks what the trip is WORTH: the goods it moves and the room it
    makes for the family. The vendor pass asks both, and the shared sale goes
    when either answers yes.
    """
    freed = 0
    for name, free in (free_slots or {}).items():
        if not (isinstance(free, int) and 0 <= free <= TOWN_RUN_FREE_SLOTS):
            continue
        offered = (sellable or {}).get(name, 0)
        if not isinstance(offered, int) or offered <= 0:
            continue
        freed += offered
    return freed


def vendor_trip_makes_room(free_slots: dict, sellable: dict) -> bool:
    """Whether a vendor trip would make room for the family at the floor.

    The bag-room reason the hold waits on: a sale that lifts one member past
    the trigger (`family_town_run_needed`, which `family_sale_slots` counts
    the same way per member). The dungeon quest hold asks this before it
    waits on that trip, so it never waits on a trip that will not go (#1243).

    NOT THE SHARED SALE (#1204). Whether the trip is worth taking is
    `family_shared_sale_slots`'s question and the vendor pass's; this one
    asks whether the trip would lift the member that pins the family, which
    is the narrower thing the hold needs to know.
    """
    return (
        family_town_run_needed(free_slots, sellable=sellable)
        or family_sale_slots(free_slots, sellable) >= FAMILY_SALE_SLOTS
    )


# A MEMBER NO VENDOR CAN CLEAR IS NOT HELD FOR ONE (#1261). A member at the
# floor whose every stack is kept (nothing a vendor will buy), or whose vendor
# visits have changed nothing VENDOR_VISIT_LIMIT times, cannot be helped by
# another town pass, so holding the family for it waits for a thing that never
# comes. Such a member is left out of the gates' floor reading: the family
# proceeds, and the bridge logs one line naming the member and why.
VENDOR_VISIT_LIMIT = 3


def floor_kept_count(name: str, rows: Iterable[dict], keep_names=()) -> int:
    """How many of `name`'s carried stacks the vendor pass keeps."""
    return sum(
        1
        for row in rows or ()
        if str(row.get("holder", "")) == str(name)
        and (vendor_refusal(row, keep_names) or KEPT_BY_POLICY)
    )


def vendor_cannot_clear(
    name: str, sellable: dict, visits_unchanged: dict, limit: int = VENDOR_VISIT_LIMIT
) -> str:
    """Why no vendor can make room for `name`, or '' when one still might.

    `sellable` is the vendor pass's read (name -> stacks a vendor will buy; a
    member it has not read is absent and is never called unclearable on that
    alone), `visits_unchanged` name -> module vendor visits that reported
    nothing changed.
    """
    if name in (sellable or {}) and int(sellable[name]) <= 0:
        return "nothing a vendor will buy"
    seen = int((visits_unchanged or {}).get(name, 0))
    if seen >= limit:
        return "%d vendor visits changed nothing" % seen
    return ""


# TOWN FIRST, THEN THE DUNGEON (#265). A campaign that was withheld at
# TOWN_RUN_FREE_SLOTS and let go again at TOWN_RUN_FREE_SLOTS + 1 flapped: one
# sale lifted a member to four, the run opened, the first loot put him back at
# three, and the module walked the family out. Measured on wow-dev 2026-09-23 as
# an evacuation every ten seconds while every counter sat on another map. So the
# campaign was let go at three and taken back only when every member had room
# for a run's worth of loot: eight free slots each.
#
# THE WAIT'S BAND IS ONE SLOT WIDE NOW (#2116). tracker-b7ac1234 (live since roll 103,
# 2026-11-08) ended the walk-out: a member with no bag room leaves the drop and
# the run keeps clearing, so loot taking a member back to three costs a drop,
# not the run. The module still refuses to open a run while any member has three
# or fewer free slots, which is the one thing left for the bridge to wait for.
# Measured on wow-dev 2026-11-08: a five-member family with 12, 12, 11, 7 and 4
# free slots waited the whole 45 minute ceiling on "below 8" and then cleared
# Blackrock Depths with no evacuation; a run that started with a member at no
# free slots cleared it too. Eight free slots each cost 46 to 53
# minutes between runs, every run, for no run saved. The wait therefore reads
# CAMPAIGN_ADMIT_FREE_SLOTS, below.
CAMPAIGN_RESUME_FREE_SLOTS = 8

# What the ADMISSION gate asks of a family held in town (#2116): the module's
# own start floor plus one. CAMPAIGN_RESUME_FREE_SLOTS above stays the room
# other passes keep for a run's loot (a material hand-out, a bank withdrawal);
# only the wait, and the trips and caps that serve the wait, read this one.
CAMPAIGN_ADMIT_FREE_SLOTS = TOWN_RUN_FREE_SLOTS + 1

# The resume floor is a hysteresis band, not a new wall. A member the town
# passes cannot lift to it (everything it carries is protected, say) would hold
# the campaign in town for ever, so after this long in town the campaign goes
# back in at the ordinary floor, which the module's own bag check still guards.
CAMPAIGN_RESUME_CEILING_SECONDS = 45 * 60


# ONE BOUNDED VENDOR STOP BEFORE A RUN, WHEN IT WOULD MAKE A RUN'S ROOM. The
# admission floor above lets a family in at four free slots each, and a run
# fills that in the first fight: on wow-dev 2026-11-15 two families went into
# Blackrock Depths at 4 to 5 free slots each carrying 11 to 19 stacks a vendor
# would buy, reached none free inside, and left every blue drop on the corpse
# for hours (the module only destroys grey stacks inside a run, and walks out
# only for a drop that stays stranded for ten minutes). The module cannot make
# the room once the party is inside, so the bridge makes it before the door: a
# member below the run's room (CAMPAIGN_RESUME_FREE_SLOTS) who carries at least
# STOCK_UP_MIN_SELLABLE stacks a vendor will buy holds the run for ONE trip.
# The wait is bounded by its own short ceiling, not the 45 minute one #2116
# measured, and it asks nothing of a member nobody can lift.
STOCK_UP_MIN_SELLABLE = 4
STOCK_UP_CEILING_SECONDS = 15 * 60


def stock_up_short(
    free_slots: dict,
    sellable: dict | None,
    held_seconds: float = 0.0,
) -> tuple:
    """Members a sale would lift to a run's room, sorted; () when none or late."""
    if not sellable or held_seconds >= STOCK_UP_CEILING_SECONDS:
        return ()
    short = []
    for name, free in (free_slots or {}).items():
        offered = sellable.get(name)
        if not isinstance(free, int) or not isinstance(offered, int):
            continue
        if (
            free >= 0
            and free < CAMPAIGN_RESUME_FREE_SLOTS
            and offered >= STOCK_UP_MIN_SELLABLE
        ):
            short.append(str(name))
    return tuple(sorted(short))


def campaign_resume_short(
    free_slots: dict,
    held_seconds: float = 0.0,
    resume: int = CAMPAIGN_ADMIT_FREE_SLOTS,
    ceiling: float = CAMPAIGN_RESUME_CEILING_SECONDS,
    sellable: dict | None = None,
) -> tuple:
    """Members still short of the resume floor, sorted; () when the run may go.

    Asked of a campaign that is NOT armed (its job is off the family): a fresh
    start, or one handed to town for bag room. An armed campaign is asked only
    `family_town_run_needed`, which is what makes this a band and not a flap.
    An unknown or negative reading blocks nothing, the same fail-open rule
    `family_town_run_needed` keeps for the same reason: a broken read must not
    hold a campaign in town. Past `ceiling` seconds in town nothing is short.

    With `sellable` (the last vendor read), members a sale would lift to a
    run's room are short too, for STOCK_UP_CEILING_SECONDS only.
    """
    if held_seconds >= ceiling:
        return ()
    below = {
        str(name)
        for name, free in (free_slots or {}).items()
        if isinstance(free, int) and 0 <= free < resume
    }
    below.update(stock_up_short(free_slots, sellable, held_seconds))
    return tuple(sorted(below))


def bag_room_made(free_slots: dict, sellable: dict | None = None) -> bool:
    """Whether the family has the bag room a waiting campaign asks for (#2116).

    The two questions the admission gate asks, at once: nobody at or below
    TOWN_RUN_FREE_SLOTS (the module's own start floor) and nobody short of the
    resume floor. A reading nobody took is no room made: an errand must not end
    on a read that failed.
    """
    return (
        bool(free_slots)
        and not family_town_run_needed(free_slots)
        and not campaign_resume_short(free_slots, sellable=sellable)
    )


# WHAT THE ECONOMY PASS DOES THIS CYCLE (#225). Three answers, not a bool,
# because the middle one is new. "trip" takes the travel column and writes
# sales; "counter" writes sales only for holders already at a vendor and takes
# no aim; "none" writes nothing.
def town_first_trip_worth(
    free_slots: dict,
    sellable: dict | None,
    resume: int = CAMPAIGN_ADMIT_FREE_SLOTS,
    stock_up: bool = False,
) -> bool:
    """Whether a family held in town for bag room should walk to a vendor.

    A campaign handed to town (#265) goes back in only when every member has
    `resume` free slots, but the ordinary vendor trigger is
    TOWN_RUN_FREE_SLOTS. A member between the two was below the resume floor
    and above the trigger, so no trip was worth taking and the family stood
    idle until the resume ceiling. Measured on wow-dev 2026-09-24: the Horde
    family at 4 to 10 free slots with 14 to 18 sellable items each, Ragefire
    withheld, and every cycle logging "no vendor trip is worth taking".

    While the hold lasts the trigger is the resume floor: a trip is worth
    taking when selling lifts a member short of it to at least `resume`.
    `stock_up` adds the stop the run is held for (stock_up_short).
    """
    return family_town_run_needed(
        free_slots, minimum_free=resume - 1, sellable=sellable
    ) or (stock_up and bool(stock_up_short(free_slots, sellable)))


# Two hours before a raid-head bag-floor trip retries for a member that stayed
# under 8 free slots after the previous trip (#3731).
RAID_HEAD_FLOOR_COOLDOWN_SECONDS = 7200.0


def _present_level_cap_heads(
    free_slots: dict[str, int],
    head_set: set[str],
    levels: dict[str, int],
) -> dict[str, int]:
    """Return present raid heads when every one is read at `LEVEL_CAP`, else {}."""
    present = {name: free for name, free in free_slots.items() if name in head_set}
    if not present:
        return {}
    for name in present:
        lvl = levels.get(name)
        if not isinstance(lvl, int) or lvl < LEVEL_CAP:
            return {}
    return present


def raid_head_floor_trip_worth(
    free_slots: dict[str, int],
    sellable: dict[str, int] | None,
    heads: Iterable[str] = (),
    floor: int = CAMPAIGN_RESUME_FREE_SLOTS,
    levels: dict[str, int] | None = None,
    cooldown_until: dict[str, float] | None = None,
    now: float = 0.0,
) -> bool:
    """Whether a level-60 raid-leading head family has a member below `floor`
    (8 free slots) whom a vendor visit can lift to `floor` (#3731).

    Fails closed when `levels` is unread or any present head is under level 60,
    and skips heads still inside their two-hour post-trip cooldown.
    """
    head_set = {str(h) for h in (heads or ()) if h}
    if not head_set or not free_slots or sellable is None or floor <= 0 or not levels:
        return False
    present_heads = _present_level_cap_heads(free_slots, head_set, levels)
    if not present_heads:
        return False
    cd = cooldown_until or {}
    eligible = {
        name: free
        for name, free in present_heads.items()
        if float(cd.get(name, 0.0)) <= float(now)
    }
    if not eligible:
        return False
    return family_town_run_needed(eligible, minimum_free=floor - 1, sellable=sellable)


def raid_head_floor_cooldown_update(
    cooldowns: dict[str, float],
    free_slots: dict[str, int],
    finished_names: Iterable[str],
    now: float,
    *,
    floor: int = CAMPAIGN_RESUME_FREE_SLOTS,
    cooldown_seconds: float = RAID_HEAD_FLOOR_COOLDOWN_SECONDS,
) -> dict[str, float]:
    """Clear cooldowns for members now at or above `floor`, and arm a two-hour
    cooldown for any member in `finished_names` still under `floor` (#3731)."""
    out = dict(cooldowns or {})
    for name, free in (free_slots or {}).items():
        if isinstance(free, int) and free >= floor:
            out.pop(name, None)
    for name in finished_names or ():
        free = (free_slots or {}).get(name)
        if isinstance(free, int) and 0 <= free < floor:
            out[name] = float(now) + float(cooldown_seconds)
    return out


# THE HOLD AT THE FLOOR HAS A WAY OUT. A member at or below
# TOWN_RUN_FREE_SLOTS shuts the dungeon door (the module will not open a run
# for a party that cannot loot), and the bridge kept the family in town on the
# town run job until a town pass made room. Nothing bounded that wait. Measured
# on the dev realm 2026-10-05: Grog at 0 free slots with nothing a vendor would
# take, both campaigns held in town for over three hours, and the family
# earned almost no experience. So the hold is judged on evidence: while some
# member is at the floor, the clock restarts whenever any of them gains a slot
# over the most it has had in this hold, and once BAG_HOLD_STUCK_SECONDS pass
# with no gain no town pass is making room. The hold is then released: the
# family goes back to questing, and stays released until nobody is at the
# floor, so a slot freed by eating does not walk it back to town. The
# campaign stays queued and goes in the moment every member has room.
BAG_HOLD_STUCK_SECONDS = CAMPAIGN_RESUME_CEILING_SECONDS

# How long a hold may stand with no gain before it says, in the log and in the
# campaign's withheld reason, exactly why no town pass is making room (#986):
# what each member at the floor carries that a vendor will not buy, and how
# the last town pass ended. The stuck list calls a hold stuck at 30 minutes.
BAG_HOLD_REASON_SECONDS = 30 * 60

# How long a hold at the bag floor may stand with no gain and no town pass
# making room before it is forgotten: the family is no longer held at the
# floor, the stuck list stops reporting it, and the family is free to take
# another route (banker, mailbox, or next town). This is the #872 bound - no
# banker/vendor wait longer than 2 hours.
BAG_HOLD_FORGET_SECONDS = 2 * 3600

# A reading this much older than the last one is a gap, not a cadence. A
# gap starts the hold again only when the old hold had already released or
# none of the held members is still at the floor: a slow queue pass, or a family on
# another town errand whose bags the gate never read, is not evidence the
# hold ended (#3615). The gate reads the bags before it admits a family
# and a reading with nobody at the floor clears the hold, so an unreleased
# hold whose member is still at the floor is the same hold.
BAG_HOLD_GAP_SECONDS = 600.0


@dataclass(frozen=True)
class BagHoldProgress:
    """One family's hold at the floor: the best free slots each held member
    has had in it, when one last gained, when it was last read, and whether
    the hold has been released for want of any gain."""

    best: tuple = ()
    since: float = 0.0
    seen: float = 0.0
    released: bool = False


def bag_hold_progress(
    previous: BagHoldProgress | None,
    free_slots: dict,
    now: float,
    floor: int = TOWN_RUN_FREE_SLOTS,
    window: float = BAG_HOLD_STUCK_SECONDS,
    running: bool = False,
) -> BagHoldProgress | None:
    """The hold after this reading, or None when nobody is at the floor.

    A member is held at `free <= floor`; an unknown or negative reading holds
    nobody, the same fail-open rule `campaign_resume_short` keeps. A member
    who joins the hold is not a gain, and one who drops back is not a loss:
    the best each has had is what a gain is measured against, so a slot won
    and lost again does not keep restarting the clock. `window` seconds with
    no gain releases the hold, and a released hold stays released.

    NOT WHILE A TOWN PASS IS RUNNING (#986). `running` is whether the family
    is on its town errand. A pass still under way has not failed to make
    room: releasing the hold under it ended the errand (its campaign ceiling
    no longer saw bag pressure) on its walk to the vendor, before it sold or
    banked anything. The window keeps counting; the hold is released on the
    first reading after the pass ends, if no slot came of it.
    """
    held = {
        str(name): free
        for name, free in (free_slots or {}).items()
        if isinstance(free, int) and 0 <= free <= floor
    }
    if not held:
        return None
    if previous is None:
        return BagHoldProgress(best=tuple(sorted(held.items())), since=now, seen=now)
    before = dict(previous.best)
    if now - previous.seen > BAG_HOLD_GAP_SECONDS and (
        previous.released or not set(held).intersection(before)
    ):
        return BagHoldProgress(best=tuple(sorted(held.items())), since=now, seen=now)
    gained = any(free > before.get(name, free) for name, free in held.items())
    best = {name: max(free, before.get(name, free)) for name, free in held.items()}
    since = now if gained else previous.since
    return BagHoldProgress(
        best=tuple(sorted(best.items())),
        since=since,
        seen=now,
        released=previous.released or (not running and now - since >= window),
    )


def bag_hold_stuck(progress: BagHoldProgress | None) -> tuple:
    """The held members, sorted, once the hold is released; () while it is
    still making room or nobody is held."""
    if progress is None or not progress.released:
        return ()
    return tuple(name for name, _free in progress.best)


VENDOR_MODE_TRIP = "trip"
VENDOR_MODE_COUNTER = "counter"
VENDOR_MODE_NONE = "none"


def vendor_pass_mode(trip_worth: bool, withheld: bool, in_run: bool) -> str:
    """Whether the economy pass travels, sells where it stands, or stops.

    `trip_worth` is `family_town_run_needed` with the sellable half. It asks
    whether SELLING alone can lift somebody past the trigger. For a campaign
    withheld for bag space the answer can be no when a bag would still clear
    it. Measured on wow-dev 2026-09-23: the leader at 2 free slots with 1
    sellable item, a trip worth 3 against a trigger of 3, so the pass returned
    here every cycle. The Jev sell interlude called this same pass and wrote
    no sale in 45 minutes.

    SO A WITHHELD CAMPAIGN SELLS AT THE COUNTER, WITHOUT TRAVELLING. The bag
    trip owns the aim (`townslot.Slot.reserve`) and walks the family to a
    vendor that stocks a bag. Every vendor buys, so the sales are written
    there. A trip this pass cannot justify is still not taken, which keeps
    tracker-e3de33e8's reason for the gate intact.

    AND A QUIET CYCLE SELLS AT THE COUNTER TOO (the tidy order, 2026-09-27).
    The trigger decides whether the family WALKS to a vendor, never whether a
    member already standing at one may sell. Measured on wow-dev that day, the
    first family carried 67 sellable stacks at 12 to 21 free slots each, and
    every cycle logged "no vendor trip is worth taking" while members passed
    vendors on other errands. Counter mode takes no trip and claims no column,
    so the gate's reason (tracker-e3de33e8) still holds; `withheld` now changes
    nothing this function returns and is kept for the callers' logging.
    """
    if trip_worth:
        return VENDOR_MODE_TRIP
    if not in_run:
        return VENDOR_MODE_COUNTER
    return VENDOR_MODE_NONE


# A sustained vendor wait with no reachable NPC can pin a member at the floor.
# The bridge records `no_vendor`, not a creature or distance, so the wait has
# no candidate to time out into another route. A fresh 30-minute wait with
# sellable goods can trigger a vendor trip, unless an active dungeon owns travel.
VENDOR_WAIT_TRIP_SECONDS = 30 * 60

# How long a family with an active campaign above the bag floor may wait with
# sellable goods or at least VENDOR_WAIT_BANK_MIN_STACKS planned bank deposits
# before the campaign yields the traveller for one bounded trip (#1983).
# Bounded by CAMPAIGN_RESUME_CEILING_SECONDS (45m), and after a trip that sold
# or banked nothing the two-hour clock starts again from zero so a family never
# loses more than one trip in two hours.
VENDOR_WAIT_WITHHOLD_SECONDS = 2 * 3600
VENDOR_WAIT_BANK_MIN_STACKS = 3


@dataclass(frozen=True)
class VendorWaitWithhold:
    """One family's bounded vendor/bank-wait campaign withhold (#1983).

    `since` is the monotonic start of the active trip window (0.0 while in
    cooldown). `cooldown_until` is the monotonic time before which no new
    withhold may begin. `progressed` is True once the current window has
    written a sale or bank deposit.
    """

    since: float = 0.0
    cooldown_until: float = 0.0
    progressed: bool = False


def vendor_wait_needs_trip(
    sellable_counts: dict | None,
    bank_moves: int = 0,
) -> bool:
    """Whether the family has goods a vendor or bank trip would clear (#1983)."""
    has_sale = any(
        isinstance(count, int) and count > 0
        for count in (sellable_counts or {}).values()
    )
    has_bank = isinstance(bank_moves, int) and bank_moves >= VENDOR_WAIT_BANK_MIN_STACKS
    return has_sale or has_bank


def vendor_wait_withholds_campaign(
    wait_seconds: int,
    sellable_counts: dict | None,
    in_run: bool,
    *,
    farming: bool = False,
    raid_called: bool = False,
    staging: bool = False,
    bank_moves: int = 0,
    held_seconds: float = 0.0,
    ceiling: float = CAMPAIGN_RESUME_CEILING_SECONDS,
    cooldown_remaining: float = 0.0,
) -> bool:
    """Whether a sustained vendor or bank wait yields the campaign's travel (#1983)."""
    if in_run or farming or raid_called or staging:
        return False
    if cooldown_remaining > 0.0 or held_seconds >= ceiling:
        return False
    return wait_seconds >= VENDOR_WAIT_WITHHOLD_SECONDS and vendor_wait_needs_trip(
        sellable_counts, bank_moves=bank_moves
    )


def vendor_wait_withhold_step(
    previous: VendorWaitWithhold | None,
    *,
    wait_seconds: int,
    sellable_counts: dict | None,
    in_run: bool,
    now: float,
    farming: bool = False,
    raid_called: bool = False,
    staging: bool = False,
    bank_moves: int = 0,
    ceiling: float = CAMPAIGN_RESUME_CEILING_SECONDS,
    cooldown: float = VENDOR_WAIT_WITHHOLD_SECONDS,
) -> tuple[bool, VendorWaitWithhold | None]:
    """Advance one family's vendor/bank-wait campaign withhold (#1983).

    Returns `(withholds, next_state)`. While `withholds` is True, the campaign
    yields the leader's travel column for up to `ceiling` (45m). Once the
    ceiling expires without clearing the need, `next_state` enters a `cooldown`
    (2h) from `now` so the family never loses more than one trip in two hours.
    """
    if previous is not None and now < previous.cooldown_until:
        return False, previous
    active_since = previous.since if previous is not None else 0.0
    held = max(0.0, now - active_since) if active_since > 0.0 else 0.0
    if active_since > 0.0 and held >= ceiling:
        return False, VendorWaitWithhold(since=0.0, cooldown_until=now + cooldown)
    if not vendor_wait_withholds_campaign(
        wait_seconds,
        sellable_counts,
        in_run,
        farming=farming,
        raid_called=raid_called,
        staging=staging,
        bank_moves=bank_moves,
        held_seconds=held,
        ceiling=ceiling,
    ):
        if active_since > 0.0 and not previous.progressed:
            return False, VendorWaitWithhold(since=0.0, cooldown_until=now + cooldown)
        return False, None
    if active_since > 0.0:
        return True, previous
    return True, VendorWaitWithhold(since=now)


def vendor_wait_mark_progress(
    previous: VendorWaitWithhold | None,
) -> VendorWaitWithhold | None:
    """Record that the active withhold window wrote a sale or bank deposit."""
    if previous is None or previous.since <= 0.0 or previous.progressed:
        return previous
    return replace(previous, progressed=True)


def vendor_wait_after_empty_trip(
    previous: VendorWaitWithhold | None,
    now: float,
    cooldown: float = VENDOR_WAIT_WITHHOLD_SECONDS,
) -> VendorWaitWithhold | None:
    """Restart the two-hour clock from zero after a trip that sold/banked nothing."""
    if previous is None or previous.since <= 0.0 or previous.progressed:
        return previous
    return VendorWaitWithhold(since=0.0, cooldown_until=now + cooldown)


def vendor_wait_trip(
    wait_seconds: int,
    sellable_counts: dict[str, int],
    in_run: bool,
    farming: bool = False,
) -> bool:
    """Take a vendor turn after a sustained wait, unless a dungeon owns travel.

    A family on a farm order is left out: its own town phase takes the vendor
    trip, and a seller that cannot finish (one held in a dungeon) would
    otherwise take the leader's column again and again and split the family.
    """
    return (
        not in_run
        and not farming
        and wait_seconds >= VENDOR_WAIT_TRIP_SECONDS
        and any(count > 0 for count in sellable_counts.values())
    )


def aim_step_in_mode(step: str, mode: str) -> str:
    """The vendor errand step once the pass mode is known (#225).

    In counter mode the bag trip owns the traveller, so an `aim` becomes a
    `hold`: the column is left as it is. Every other step is unchanged.
    """
    if mode == VENDOR_MODE_COUNTER and step == VENDOR_ERRAND_AIM:
        return VENDOR_ERRAND_HOLD
    return step


def counter_holders(holders, mode: str, leader_at_counter: bool, at_counter) -> set:
    """Holders that may get sell rows in this pass mode (#225).

    In counter mode this pass takes no trip, so a walking leader is not
    heading to a counter for these rows. Only a holder at a vendor, or every
    holder once the leader stands at one, sells. Other modes are unchanged.
    """
    if mode != VENDOR_MODE_COUNTER or leader_at_counter:
        return set(holders)
    return {h for h in holders if at_counter(h)}


# WHAT A VENDOR ERRAND SHOULD DO NEXT. Three words rather than two booleans at
# the call site, because the interesting answer is the middle one and a pair of
# flags is exactly how it stayed invisible: "not aiming" and "giving the column
# back" are opposite intentions that both read as "no write this pass".
VENDOR_ERRAND_AIM = "aim"
VENDOR_ERRAND_HOLD = "hold"
VENDOR_ERRAND_RELEASE = "release"


def vendor_errand_step(
    at_counter: bool,
    sales_outstanding: int,
    pressure: bool = False,
    sale_counts: dict[str, int | None] | None = None,
) -> str:
    """What to do with the leader's `travel_npc` this pass (tracker-8352ce91).

    THE ERRAND HAD NO TERMINAL PATH, AND THAT IS THE WHOLE BUG. `travel_npc` was
    written by the economy and cleared by nobody, so `TravelHoldsTheWheel` stood
    the quest drive down for ever: measured 2026-09-13, all five inside one shop
    in Gadgetzan for over half an hour, with the guild bank pass refused the
    column every cycle (tracker-8cabd791). mod-overseer will not clear it and refuses
    on purpose - see `bridge._release_trade_errand` for that half.

    RELEASED ON COMPLETION, NEVER ON SUSPICION, which is the distinction a first
    draft of this got wrong. The errand was neither stale nor an orphan write:
    the leader had arrived, 4.4 yards from the merchant against the core's 5.0
    yard interact gate, and the sales were landing, seventeen `delivered` in
    half an hour. Releasing one for LOOKING finished breaks the half that works.
    The only thing allowed to end it is the queue emptying, because that is the
    one fact saying the trip has nothing left to do.

    NOT KNOWING IS A REASON TO HOLD. A negative count is what the bridge reports
    when it could not read the queue at all. Holding a cycle too long costs a
    cycle; releasing a live errand costs the rows already queued against the
    counter the character then walks away from.

    AND `hold` IS A REAL ANSWER, NOT A DO-NOTHING. Re-asserting the keyword on a
    leader already at the counter makes the aim book erase its own state and
    read a standing errand as a new one, which releases and re-takes the 300
    second counter hold. Measured every fifteen seconds for hours: the ceiling
    was never once reached, so nothing ever collected it.
    """
    if not at_counter:
        return VENDOR_ERRAND_AIM
    # A counter reading without a queued sale is not completion while the
    # family is still under the pressure that caused this trip.  The bridge
    # can observe the leader at a vendor before follower sellers have arrived;
    # releasing here would send the party back to questing with the bags full.
    # A measured empty sale plan cannot relieve protected inventory. Keep the
    # counter for unread members and pending follower sales, but let banking
    # take its turn once every member has no remaining vendor work.
    known_empty = bool(sale_counts) and all(
        count == 0 for count in sale_counts.values()
    )
    if pressure and not known_empty:
        return VENDOR_ERRAND_HOLD
    # THE SAME QUESTION `stranded_errand_step` ANSWERS, ASKED IN ONE PLACE. A
    # leader standing at the counter and a follower nobody is walking differ in
    # everything EXCEPT what ends the errand, and "a quiet queue is the only
    # thing that may end one" is the rule this pair of functions exists to
    # protect. Two copies of it would be two chances for a later edit to make
    # one of them release on something softer.
    return stranded_errand_step(sales_outstanding)


# HOW LONG A LEADER MAY STAND AT A COUNTER, WITH NOTHING QUEUED, AFTER THE
# MODULE HAS SAID THE ERRAND IS DONE, BEFORE THE BRIDGE HANDS THE COLUMN BACK.
# The module declares the errand done the moment the leader is in range and is
# fenced from clearing a column it did not write, so the aim stays and the
# module reads the standing aim as a new walk every poll, the watch counting
# each as a restart. Under bag pressure `vendor_errand_step` holds, because the
# followers' sales may not be written yet; this is the bound on that hold, the
# same shape as the 120 second lease (tracker-8cabd791): an errand that cannot finish
# must not hold the one travel column for ever.
COUNTER_DONE_RELEASE_SECONDS = 120.0


def counter_done_step(
    since: float | None,
    now: float,
    at_counter: bool,
    sales_outstanding: int,
    module_done: bool,
) -> tuple[float | None, bool]:
    """(clock, release) for a vendor errand the module says is done.

    The clock starts when the leader is in the town box, nothing is queued
    and the module has reported the errand finished. It survives a flicker
    of that report (the walk re-armed and finished again). Any queued sale,
    an unreadable queue (-1) or a leader leaving the town box clears it.
    RELEASE only once the clock has run
    COUNTER_DONE_RELEASE_SECONDS. Never on one reading: nothing in this
    function releases for LOOKING finished.
    """
    if not at_counter or sales_outstanding != 0:
        return None, False
    if since is None:
        return (now if module_done else None), False
    return since, (now - since) >= COUNTER_DONE_RELEASE_SECONDS


# Leader -> when the module first said a vendor errand was done with nothing
# queued. In memory only: a restart restarts the clock, which costs one more
# bounded wait.
_COUNTER_DONE_SINCE: dict[str, float] = {}


def bound_pressure_hold(
    step: str,
    leader: str,
    now: float,
    vendor,
    current_aim: str,
    outstanding: int,
    intent: dict,
) -> str:
    """Bound a vendor aim after the module reports arrival.

    The town box witnesses the module's arrival even beyond sell reach.
    Once the module has left the economy intent and the empty queue's clock
    expires, hand back the aim whether settlement is holding or asking to
    close the last yards.
    """
    # A clock nobody has asked about for this long belongs to a leader that has
    # gone, so the map cannot grow with leaders that come and go.
    for name, started in list(_COUNTER_DONE_SINCE.items()):
        if now - started > COUNTER_DONE_RELEASE_SECONDS * 10:
            del _COUNTER_DONE_SINCE[name]
    # An absent intent row is no word from the module, so it never starts the
    # clock: "done" is a row that is present and no longer holds the economy
    # errand.
    since, release = counter_done_step(
        _COUNTER_DONE_SINCE.get(leader),
        now,
        bool(vendor) and current_aim == "vendor",
        outstanding,
        bool(intent) and str(intent.get("current_kind") or "") != "economy",
    )
    if since is None:
        _COUNTER_DONE_SINCE.pop(leader, None)
        return step
    _COUNTER_DONE_SINCE[leader] = since
    if not (release and step in (VENDOR_ERRAND_HOLD, VENDOR_ERRAND_AIM)):
        return step
    _COUNTER_DONE_SINCE.pop(leader, None)
    return VENDOR_ERRAND_RELEASE


def _position_map(position: dict | None) -> int | None:
    """Map id from a settled snapshot row, or None when it cannot be read."""
    if not position:
        return None
    try:
        return int(position.get("map_id"))
    except (AttributeError, TypeError, ValueError):
        return None


# How far from the leader, on the leader's own map, a member may stand and still
# be left to the family's trip. townerrand.WALK_YARDS is the same number: it is
# how far the errand will send a family on foot, so a member further than that
# is not reached by the trip it is waiting for. A member thousands of yards off
# on the same map held its whole family out of its next dungeon run for most of
# a three hour gap (wow-overseer#2117); any distance between a walk and such a
# spread catches it, and a member inside a walk was never the problem.
SAME_MAP_FAR_YARDS = 600.0


def stranded_distance(leader_pos: dict | None, member_pos: dict | None) -> float | None:
    """Planar yards between two settled rows on one map, else None.

    None means the two cannot be compared (a different map, a missing row, or
    a coordinate that is not a number); the caller never guesses a distance.
    """
    if not leader_pos or not member_pos:
        return None
    try:
        if int(leader_pos.get("map_id")) != int(member_pos.get("map_id")):
            return None
        dx = float(leader_pos.get("pos_x")) - float(member_pos.get("pos_x"))
        dy = float(leader_pos.get("pos_y")) - float(member_pos.get("pos_y"))
    except (AttributeError, TypeError, ValueError):
        return None
    return (dx * dx + dy * dy) ** 0.5


def _stranded_vendor_candidate(
    name: str,
    leader: str,
    leader_map: int,
    positions: dict,
    free_slots: dict,
    resume: int,
) -> bool:
    """Whether one member is away from the leader and short on bag room.

    Away means another map, or the leader's map but further than
    SAME_MAP_FAR_YARDS (wow-overseer#2117): the family's town trip sells only
    for the members who stand at the vendor with the leader.
    """
    if name == leader:
        return False
    free = (free_slots or {}).get(name)
    if type(free) is not int or not 0 <= free < resume:
        return False
    member_pos = (positions or {}).get(name)
    member_map = _position_map(member_pos)
    if member_map is None:
        return False
    if member_map != leader_map:
        return True
    far = stranded_distance((positions or {}).get(leader), member_pos)
    return far is not None and far > SAME_MAP_FAR_YARDS


def stranded_vendor_aims(
    names: Iterable[str],
    leader: str,
    positions: dict,
    free_slots: dict,
    pressure: bool,
    in_run: bool,
    resume: int = CAMPAIGN_ADMIT_FREE_SLOTS,
    at_counter: frozenset = frozenset(),
    inside: frozenset = frozenset(),
) -> tuple[str, ...]:
    """Names of cut-off members that need their own local vendor errand.

    A MEMBER INSIDE AN INSTANCE IS NEVER AIMED (#2280). `inside` is the set of
    names the caller read on an instance map. A vendor aim written there is
    inert while the run's hold stands, then walks the member out of the
    dungeon the moment the run stops clearing: on the dev realm 2026-11-12 the
    tank was sent out of Blackrock Depths that way, died on the walk, and the
    run was left without its tank. That errand belongs between runs.

    A MEMBER ALREADY STANDING AT A COUNTER IS NOT AIMED (#2215). It has done
    what the aim is for, and the module holds it there for a few minutes so the
    sell rows find it in range; a fresh aim ends that hold at once ("sent
    somewhere else"). Seen on the dev realm: a member reached a counter and
    was re-aimed under a minute later, and what it carried never sold.
    `at_counter` is the set of names the caller read at a counter.
    """
    if not pressure or in_run or not leader:
        return ()
    leader_map = _position_map((positions or {}).get(leader))
    if leader_map is None:
        return ()
    return tuple(
        sorted(
            str(name)
            for name in names or ()
            if name not in at_counter
            and name not in inside
            and _stranded_vendor_candidate(
                name, leader, leader_map, positions, free_slots, resume
            )
        )
    )


def members_inside_instance(
    names: Iterable[str], live_maps, instance_maps
) -> frozenset:
    """Names read on an instance map, from `live_maps` (name -> map id).

    An unreadable `live_maps` (None) names nobody: a missing read must not
    stop an errand that is otherwise right, and the run guards that read the
    same map still hold."""
    maps = {int(m) for m in instance_maps or ()}
    return frozenset(
        str(name)
        for name in names or ()
        if (live_maps or {}).get(name) is not None
        and int((live_maps or {})[name]) in maps
    )


def step_after_yield(step: str) -> str:
    """The vendor step the pass goes on with once the leader's visit yielded.

    A vendor yield ends the LEADER's idle visit and hands its aim back. It does
    not end the pass: the pass is also the only writer of sell rows for members
    standing at a counter, and returning on a yield skipped them (#2215: a
    member stood at a counter for its whole five minute hold with sellable
    stacks and the pass yielded before it queued one). The pass carries on
    holding, so it takes no aim and still writes rows for those at a counter.
    """
    return VENDOR_ERRAND_HOLD if step == "yield" else step


def stranded_errand_step(
    sales_outstanding: int, bag_pressure_hold: bool = False
) -> str:
    """What to do with a `vendor` aim nobody is walking to a vendor (tracker-0f653edc).

    THE ERRAND THAT IS RELEASED BY NOBODY. `vendor_errand_step` above settles
    the errand the LEADER carries, and `bridge._settle_vendor_errand` hands it
    back by naming `_head_now()`. A `vendor` aim that ends up on a FOLLOWER is
    therefore released by nothing at all: the release names a character that is
    not the one carrying the column, so the UPDATE matches no row. Measured on
    wow-dev 2026-09-13 20:20, with tracker-1d25033d deployed, `overseer_roster` held
    `Bork | lead=0 | travel_npc=vendor` while Grug led - and at 20:45 it still
    did, with Bork's own sell queue holding 0 `pending` and 0 `claimed` rows
    against 358 `delivered`.

    IT IS NOT INERT, WHICH IS WHY IT NEEDS A TERMINAL PATH AND NOT A SHRUG.
    `bridge._aimed_names` counts a non-empty `travel_npc` as aimed,
    `_give_them_a_life` hands every aimed character `nc +new rpg`, and
    mod-overseer's `CanBeSentToNpc(botAI)` is exactly
    `botAI->HasStrategy("new rpg", ...)`. So `TravelHoldsTheWheel` -
    `!travelTarget.empty() && (CanBeSentToNpc(botAI) || MaySteerItself(name))` -
    makes itself true off the stale column and stands that follower's quest
    drive down for ever, exactly as the leader's was. mod-overseer will not
    clear it either: `vendor` is one of the four aims `IsMaintenanceErrand`
    covers, so `TravelAimBook::Release` reaches "errand done, releasing" and
    then skips the column write (the tracker-69680773 fence). The bridge is the only
    side that can, and it was naming the wrong character.

    NO `at_counter` ARGUMENT, AND THE ABSENCE IS THE POINT. Arrival is the
    leader's completion half because the leader is the one the aim WALKS -
    releasing a leader still on the road would cancel the journey the errand
    exists to make. A follower's aim walks nobody: mod-overseer's
    `AimedMover::RefuseInFormation` answers "'Ugga' was sent to 'vendor' but
    does not carry `new rpg` - nothing walks it anywhere. Followers travel by
    following the leader; aim the leader instead", and `bridge._head_now` never
    borrows the lead for an economy errand, so a follower carrying one is not
    on its way anywhere and will not be. There is no journey to cancel, so
    asking where it is standing would be asking a question whose answer cannot
    change what should happen.

    WHICH LEAVES EXACTLY ONE HONEST SIGNAL, AND IT IS THE SAME ONE tracker-1d25033d
    ARGUED FOR: that character's own `kind='sell'` queue going quiet. NOT a
    timeout, NOT "the column looks stale", NOT "the family is not in town" -
    every one of those releases an errand for LOOKING finished, which is the
    half of this the coordinator corrected on tracker-8352ce91 and which would break
    the working half all over again. `bridge._outstanding_sales` returns -1 for
    "could not read", and a hold on any non-zero covers that with no special
    case: not knowing is a reason to hold.

    PER CHARACTER AND NOT PER FAMILY, which the leader's half does not need.
    The leader's errand is settled against the whole family's queue because the
    leader has to be standing at the counter while ANY holder's rows execute -
    the family walks as one. A stranded aim is the opposite shape by
    construction: it is on one row, it moves one character nowhere, and holding
    it open because a SIBLING still has rows outstanding would leave it latched
    on exactly the realm state that produced this defect.
    """
    if bag_pressure_hold:
        return VENDOR_ERRAND_HOLD
    if sales_outstanding != 0:
        return VENDOR_ERRAND_HOLD
    return VENDOR_ERRAND_RELEASE


def sellable(item: ItemForSale) -> bool:
    """Sell only safe vendor goods: never rare, quest, reagent, or needed."""
    return (
        item.quality <= 1
        and not item.quest_item
        and not item.reagent
        and not item.profession_needed
        and item.sell_price > 0
    )


def protection_counts(rows: Iterable[dict]) -> dict[str, int]:
    """Summarise why carried rows are protected from the vendor pass.

    This is an observation only.  It does not change the sale decision and it
    deliberately counts overlapping reasons: a rare quest reagent belongs in
    all three buckets because each fact is independently important to an
    operator diagnosing full bags.  Rows missing any sale fact are counted as
    ``unknown``; the sale selector already fails closed for those rows, and
    the summary must make that hidden pressure visible rather than calling it
    junk.

    The bridge supplies rows from the world and logs this result.  Keeping the
    aggregation here makes the explanation testable without a database and
    prevents the HTTP or SQL adapters from growing another inventory opinion.
    """
    counts = {
        "rows": 0,
        "quest": 0,
        "reagent": 0,
        "profession": 0,
        "rare_or_better": 0,
        "unknown": 0,
    }
    required = ("quality", "sell_price", "quest_item", "reagent", "profession_needed")
    for row in rows:
        counts["rows"] += 1
        if any(key not in row for key in required):
            counts["unknown"] += 1
        if bool(row.get("quest_item", False)):
            counts["quest"] += 1
        if bool(row.get("reagent", False)):
            counts["reagent"] += 1
        if bool(row.get("profession_needed", False)):
            counts["profession"] += 1
        try:
            if int(row.get("quality", -1)) >= 3:
                counts["rare_or_better"] += 1
        except (TypeError, ValueError):
            counts["unknown"] += 1
    return counts


def bag_purchase_allowed(
    money: int, price: int, empty_position: bool, reserve: int = 10000
) -> bool:
    """Buy a bag only when a real slot exists and the reserve remains."""
    return empty_position and price > 0 and money >= price + reserve


# ---------------------------------------------------------------------------
# BUYING A BAG (#150)
#
# `bag_purchase_allowed` had no caller. Measured on wow-dev 2026-09-22 the
# second family (levels 12 to 16) carried only the 16-slot backpack each,
# four empty bag positions apiece, 8 to 20 silver in their purses, and Zug's
# client was showing the "Full Bags" tutorial. The cheapest general bag in
# this realm's vendor tables is the 6-slot Small Brown Pouch at 5 silver.
#
# BOUGHT, NEVER GRANTED. Every purchase is a kind='buy' row that mod-overseer's
# DoBuy executes as the character at a vendor in reach, paying the vendor's
# price. Nothing here writes a GM command or creates an item.

# What stays in the purse after a bag is bought: 100 copper (1 silver) per
# character level. A level 13 keeps 1300 copper (13 silver) back for repairs,
# food and training; a level 60 keeps 6000 copper (60 silver). A judgement,
# not a measurement: it is the floor below which a bag stops being worth more
# than the next repair bill.
BAG_RESERVE_PER_LEVEL = 100


def bag_reserve(level: int) -> int:
    """The copper a character keeps after buying a bag."""
    return BAG_RESERVE_PER_LEVEL * max(1, int(level))


@dataclass(frozen=True)
class BagOffer:
    """One general-purpose bag a vendor in reach stocks, at its list price."""

    entry: int
    name: str
    slots: int
    price: int


@dataclass(frozen=True)
class BagBuyer:
    """One character's side of a purchase, as the caller measured it.

    `stocks` is what the vendors in reach of THIS character sell, because
    DoBuy answers on the buyer's own range. `open_positions` counts empty worn
    positions, or one bought bank position when `bank` is true. A bank buyer's
    size cap and excluded entries match the placement pass.
    """

    name: str
    level: int
    money: int
    open_positions: int
    free_slots: int
    stocks: frozenset = frozenset()
    bank: bool = False
    max_slots: int = 0  # 0 leaves worn-bag purchases unrestricted
    excluded_entries: frozenset = frozenset()
    min_slots: int = 0
    min_free_slots: int = 1


@dataclass(frozen=True)
class BagPurchase:
    """A paid bag purchase. Bank bags wait as cargo for the bank-placement pass."""

    buyer: str
    entry: int
    name: str
    slots: int
    price: int
    why: str
    bank: bool = False

    @property
    def command(self) -> str:
        """What mod-overseer's ParseBuyRequest reads. `max` caps the spend at
        the list price, which a reputation discount can only lower."""
        return "entry:%d count:1 max:%d" % (int(self.entry), int(self.price))

    @property
    def equip_command(self) -> str:
        """The playerbot equip verb that moves it into the empty position."""
        return "e Hitem:%d:0" % int(self.entry)


def open_bag_positions(members) -> dict:
    """name -> empty bag positions the family's own spare bags will not fill.

    `members` are bag_upgrade.Member values. A spare bag anybody in the family
    carries empty is going to be handed to (or put on by) somebody with an
    empty position, so buying one while a spare exists spends coin on a bag the
    family already owns. The spares are counted against the family's open
    positions in name order, the order bag_upgrade.plan_family_bags fills them.
    """
    spares = sum(
        1 for m in members for bag in m.carried if bag.used == 0 and not bag.bound
    )
    out = {}
    for member in sorted(members, key=lambda m: m.name):
        empty = max(0, int(member.positions) - len(member.worn))
        own_bound = sum(
            1
            for b in member.carried
            if b.bound and b.used == 0 and b.general and b.entry > 0
        )
        empty = max(0, empty - own_bound)
        filled = min(empty, spares)
        spares -= filled
        out[member.name] = empty - filled
    return out


def reserve_yields(buyer: BagBuyer, campaign_waiting: bool) -> bool:
    """Does this buyer's reserve give way to the bag (#88)?

    Yes only when both hold: an operator-ordered dungeon campaign is waiting
    for this family, and this buyer is one of the members whose free slots
    hold it back (`TOWN_RUN_FREE_SLOTS`, the line `bridge._drive_dungeon`
    withholds on). The bag is then the one purchase standing between the
    family and the run the operator asked for.

    WHY THE RESERVE YIELDS RATHER THAN A SIBLING BUYING THE BAG. Measured on
    wow-dev 2026-09-22: Zug held 2149 copper against a 2000 copper reserve at
    level 20, and the pouch in reach cost 500, so the purchase was held back
    every cycle while his three free slots withheld Ragefire Chasm from the
    whole family. A sibling purchase would need a buy that skips the equip,
    a hand-over the next cycle within trade range, and a way to stop the
    family's other empty positions taking the pouch first. The yield is one
    condition on facts this module already has, it spends the buyer's own
    coin, and it cannot fire outside the case that blocks a campaign. The
    first dungeon run refills a purse of 16 silver many times over.
    """
    return bool(campaign_waiting) and 0 <= buyer.free_slots <= TOWN_RUN_FREE_SLOTS


def bag_offer_fits(buyer: BagBuyer, offer: BagOffer) -> bool:
    """The purchase and the vendor walk agree on usable bank bags."""
    return (
        offer.price > 0
        and offer.slots > 0
        and (not buyer.max_slots or offer.slots <= buyer.max_slots)
        and offer.slots >= buyer.min_slots
        and offer.entry not in buyer.excluded_entries
    )


def bag_purchase_has_room(buyer: BagBuyer) -> bool:
    """A worn bag can land directly in its empty position; bank bags are cargo."""
    required = max(1, int(buyer.min_free_slots))
    return buyer.free_slots >= required or (not buyer.bank and buyer.open_positions > 0)


def bag_purchases(buyers, offers, campaign_waiting: bool = False) -> tuple:
    """A usable bag each buyer can afford, and a note for each who cannot.

    One bag per buyer per pass: the next pass sees the bag it bought. The
    cheapest offer the buyer's own vendors stock is the only one considered
    (ties go to the bigger bag, then the lower entry), and it is bought only
    when `bag_purchase_allowed` says the reserve survives it and there is a
    valid destination for it: backpack space or an empty worn bag position.
    Returns (purchases, notes).

    A bank buyer instead takes the largest usable bag the same reserve
    permits: bank bag positions are limited, and a cheap tiny bag consumes
    one just as surely as a larger bag. Ties go to the cheaper offer.

    `campaign_waiting` says an operator-ordered dungeon campaign is queued
    for this family; `reserve_yields` decides which buyers it frees from the
    reserve.
    """
    by_entry = {}
    for offer in offers:
        if offer.price > 0 and offer.slots > 0:
            by_entry[int(offer.entry)] = offer
    purchases, notes = [], []
    for buyer in sorted(buyers, key=lambda b: b.name):
        if buyer.open_positions <= 0:
            continue
        stocked = sorted(
            (
                by_entry[e]
                for e in buyer.stocks
                if e in by_entry and bag_offer_fits(buyer, by_entry[e])
            ),
            key=lambda o: (o.price, -o.slots, o.entry),
        )
        if not stocked:
            notes.append(
                "%s has an empty bag position and no vendor in reach "
                "stocks a bag" % buyer.name
            )
            continue
        offer = stocked[0]
        reserve = bag_reserve(buyer.level)
        yielded = reserve_yields(buyer, campaign_waiting)
        if yielded:
            reserve = 0
        if buyer.bank:
            affordable = [
                o
                for o in stocked
                if bag_purchase_allowed(buyer.money, o.price, True, reserve=reserve)
            ]
            if affordable:
                offer = min(affordable, key=lambda o: (-o.slots, o.price, o.entry))
        if not bag_purchase_allowed(buyer.money, offer.price, True, reserve=reserve):
            notes.append(
                "%s cannot spare %d copper for %s (%d in the purse, "
                "%d kept back at level %d)"
                % (
                    buyer.name,
                    offer.price,
                    offer.name,
                    buyer.money,
                    reserve,
                    buyer.level,
                )
            )
            continue
        if not bag_purchase_has_room(buyer):
            notes.append(
                "%s has no free slot for %s to land in; a sell pass "
                "has to run first" % (buyer.name, offer.name)
            )
            continue
        purchases.append(
            BagPurchase(
                buyer=buyer.name,
                entry=offer.entry,
                name=offer.name,
                slots=offer.slots,
                price=offer.price,
                why=(
                    "%d empty %sbag position(s), %d copper in the purse, %d kept "
                    "back"
                    % (
                        buyer.open_positions,
                        "bank " if buyer.bank else "",
                        buyer.money,
                        reserve,
                    )
                )
                + (
                    "; the reserve yields because %d free slot(s) hold back "
                    "the family's dungeon campaign" % buyer.free_slots
                    if yielded
                    else ""
                ),
                bank=buyer.bank,
            )
        )
    return tuple(purchases), tuple(notes)


# ---------------------------------------------------------------------------
# WALKING TO A VENDOR THAT STOCKS A BAG (#206)
#
# `bag_purchases` buys only where the family already stands. Measured on the
# dev realm 2026-09-22: the second family stood in Ratchet at vendor 8307,
# which sells no bags, and logged "no vendor in reach stocks a bag" every
# cycle while Jazzik (creature 3498), forty yards away, sold the Small Brown
# Pouch and the Brown Leather Satchel. Nothing sent them there, and the
# dungeon coordinator will not open a run while a member has three or fewer
# free slots, so the family's first dungeon waited on a pouch.
#
# The trip is one aim on the leader, written as the vendor's bare creature
# entry through the town slot. mod-overseer resolves that to the nearest
# spawn this character may deal with, holds the leader at the counter on
# arrival (CounterRoleForNpcFlags), and the purchase pass buys there on its
# next cycle, exactly as it would at any other counter.

# How far the family may be walked for a bag: a walk across a town or to the
# next settlement over, never a cross-zone trip. Measured on map 1: Jazzik is
# 48 yards from the Ratchet counter the family stood at, and the Crossroads
# bag vendors (3487, 3481) are 309 and 389 yards from where the second family
# stood an hour later. The next ones out (K'waii, Jark) are over 1,200 yards
# from either spot, which is a journey, not an errand.
BAG_VENDOR_MAX_YARDS = 500.0

# Within this many yards of the chosen vendor's spawn the leader is already
# there, and re-aiming would only make mod-overseer arrive, release and be
# asked again. A follower still outside the counter's reach closes the gap by
# following. Wider than the 8-yard counter box because a spawn row is where a
# vendor was placed, not where it stands after wandering.
BAG_VENDOR_HERE_YARDS = 10.0

# How far a home may be from where the leader stands and still be "this
# town". Mirrors mod-overseer's CAMPAIGN_HOME_TOWN_YARDS (#348): comfortably
# wider than a town and far narrower than the gap to the next one.
CAMPAIGN_HOME_TOWN_YARDS = 250.0


@dataclass(frozen=True)
class BagVendor:
    """One creature entry that stocks a general bag, and its nearest spawn.

    Read from acore_world.npc_vendor joined to the creature spawns and
    item_template (class 1, subclass 0), never hand-authored. `yards` is the
    2D distance from the leader, the measure ResolveTravelTarget ranks by.
    """

    entry: int
    name: str
    map_id: int
    yards: float
    faction: int = 0
    offers: tuple = ()


def bag_vendors_from_rows(rows) -> tuple:
    """BagVendor per creature entry, from one row per (vendor, bag)."""
    grouped: dict = {}
    for row in rows or ():
        try:
            entry = int(row["entry"])
            offer = BagOffer(
                entry=int(row["item"]),
                name=str(row.get("item_name") or ""),
                slots=int(row["slots"]),
                price=int(row["price"]),
            )
            spot = (
                str(row.get("name") or ""),
                int(row["map_id"]),
                float(row["yards"]),
                int(row.get("faction") or 0),
            )
        except (KeyError, TypeError, ValueError):
            continue
        if entry <= 0 or offer.price <= 0 or offer.slots <= 0:
            continue
        seen = grouped.setdefault(entry, [spot, []])
        seen[1].append(offer)
    return tuple(
        BagVendor(
            entry=entry,
            name=spot[0],
            map_id=spot[1],
            yards=spot[2],
            faction=spot[3],
            offers=tuple(sorted(offers, key=lambda o: (o.price, -o.slots, o.entry))),
        )
        for entry, (spot, offers) in grouped.items()
    )


@dataclass(frozen=True)
class Standing:
    """Where one family member is, whether it is fighting, and its home.

    `map_id` is None when the snapshot has no fresh row. `home_map` is None
    when character_homebind has no row, which reads as "not bound here".
    """

    name: str
    map_id: int | None = None
    x: float = 0.0
    y: float = 0.0
    in_combat: bool = False
    job: str = ""
    home_map: int | None = None
    home_x: float = 0.0
    home_y: float = 0.0
    race: int = 0


def _number(value, cast, default=None):
    try:
        return default if value is None else cast(value)
    except (TypeError, ValueError):
        return default


def standing_from_rows(rows) -> dict:
    """name -> Standing, from bridge._fetch_bag_trip_facts rows."""
    out = {}
    for row in rows or ():
        name = str(row.get("name") or "")
        if not name:
            continue
        out[name] = Standing(
            name=name,
            map_id=_number(row.get("map_id"), int),
            x=_number(row.get("pos_x"), float, 0.0),
            y=_number(row.get("pos_y"), float, 0.0),
            in_combat=bool(_number(row.get("in_combat"), int, 0)),
            job=str(row.get("job") or ""),
            home_map=_number(row.get("home_map"), int),
            home_x=_number(row.get("home_x"), float, 0.0),
            home_y=_number(row.get("home_y"), float, 0.0),
            race=_number(row.get("race"), int, 0),
        )
    return out


def _yards(ax, ay, bx, by) -> float:
    return ((float(ax) - float(bx)) ** 2 + (float(ay) - float(by)) ** 2) ** 0.5


def bind_pending(standing: dict, leader: str) -> tuple:
    """Names whose campaign bind may not have landed yet (#206, tracker-3be3976f).

    A dungeon campaign walks each member to the campaign's inn and holds it
    there to bind, and a vendor aim taken meanwhile cancels that hold
    (tracker-3be3976f). The bridge cannot read the campaign's inn, so it asks
    the question it can answer: a member on a dungeon job whose home is not in
    the town the leader stands in may still be waiting for that bind. Once
    character_homebind shows this town, the bind has landed and a town errand
    no longer competes with it. Unknown reads count as pending.
    """
    here = standing.get(leader)
    out = []
    for name in sorted(standing):
        member = standing[name]
        if not jobs.is_dungeon_job(member.job):
            continue
        if (
            here is None
            or here.map_id is None
            or member.home_map is None
            or int(member.home_map) != int(here.map_id)
            or _yards(member.home_x, member.home_y, here.x, here.y)
            > CAMPAIGN_HOME_TOWN_YARDS
        ):
            out.append(name)
    return tuple(out)


@dataclass(frozen=True)
class BagTrip:
    """The one walk to a bag vendor, or why none is taken.

    `target` is the `travel_npc` value (a bare creature entry) and is '' when
    no aim should be written; `why_not` is never empty then.
    """

    target: str = ""
    vendor: BagVendor | None = None
    buyers: tuple = ()
    why_not: str = ""


def _trip_blocked(leader: str, standing: dict, in_run: bool) -> str:
    """Why no trip may be taken at all right now, or '' when one may."""
    if not leader:
        return "nobody leads the family, and a follower aimed at a vendor does not walk"
    if in_run:
        return "a dungeon run is in progress; the bag trip waits until it ends"
    fighting = sorted(name for name, s in standing.items() if s.in_combat)
    if fighting:
        return "%s in combat; the bag trip waits" % ", ".join(fighting)
    pending = bind_pending(standing, leader)
    if pending:
        return (
            "%s on a dungeon job and not yet bound in this town; the bag trip "
            "waits for the campaign bind to land (tracker-3be3976f)"
            % ", ".join(pending)
        )
    here = standing.get(leader)
    if here is None or here.map_id is None:
        return "nothing can say where %s is standing" % leader
    return ""


def trip_blocked(leader: str, standing: dict, in_run: bool) -> str:
    """Why no walk to a counter may be taken now, or ''; the gear errand's
    vendor walk asks the same question as the bag trip."""
    return _trip_blocked(leader, standing, in_run)


def _trip_walkers(buyers, standing: dict, map_id: int) -> list:
    """Buyers with a position to fill and a valid bag destination, who stand
    on the leader's map and so can follow it to a counter."""
    out = []
    for buyer in sorted(buyers or (), key=lambda b: b.name):
        spot = standing.get(buyer.name)
        if (
            buyer.open_positions > 0
            and bag_purchase_has_room(buyer)
            and spot is not None
            and spot.map_id is not None
            and int(spot.map_id) == map_id
        ):
            out.append(buyer)
    return out


def _trip_vendors(vendors, map_id: int, max_yards: float) -> list:
    """Stocking vendors on the leader's map within the cap, nearest first."""
    return sorted(
        (
            v
            for v in (vendors or ())
            if int(v.map_id) == map_id and float(v.yards) <= max_yards and v.offers
        ),
        key=lambda v: (float(v.yards), int(v.entry)),
    )


def _served_at(vendor: BagVendor, walkers) -> tuple:
    """Who can buy a usable bag at this vendor and keep the level reserve."""
    return tuple(
        b.name
        for b in walkers
        if any(
            bag_offer_fits(b, o)
            and bag_purchase_allowed(
                b.money, o.price, True, reserve=bag_reserve(b.level)
            )
            for o in vendor.offers
        )
    )


def bag_vendor_trip(
    buyers,
    vendors,
    *,
    leader: str,
    standing: dict,
    in_run: bool = False,
    max_yards: float = BAG_VENDOR_MAX_YARDS,
) -> BagTrip:
    """Where to walk the family so a member who wants a bag can buy one.

    `buyers` are the BagBuyers whose own reach stocks no bag. `vendors` are
    BagVendors measured from the leader. The nearest vendor within
    `max_yards` on the leader's map at which at least one buyer can afford
    that vendor's cheapest bag (with the level reserve kept back and a free
    valid destination for it) is chosen; ties go to the lower entry.

    NEVER OVER SOMETHING MORE IMPORTANT. No trip while a dungeon run is in
    progress, while anybody in the family is fighting, or while a campaign
    bind may still be pending (`bind_pending`). No trip either once nobody
    who can afford a bag lacks one, which is what stops it repeating.
    """
    blocked = _trip_blocked(leader, standing, in_run)
    if blocked:
        return BagTrip(why_not=blocked)
    map_id = int(standing[leader].map_id)
    walkers = _trip_walkers(buyers, standing, map_id)
    if not walkers:
        return BagTrip(
            why_not="nobody on %s's map wants a bag and has a free slot for one"
            % leader
        )
    usable = _trip_vendors(vendors, map_id, max_yards)
    if not usable:
        return BagTrip(
            why_not="no vendor within %d yards of %s on map %d stocks a bag"
            % (int(max_yards), leader, map_id)
        )
    for vendor in usable:
        served = _served_at(vendor, walkers)
        if not served:
            continue
        if float(vendor.yards) <= BAG_VENDOR_HERE_YARDS:
            return BagTrip(
                vendor=vendor,
                buyers=served,
                why_not="%s already stands at %s; the purchase "
                "waits for the buyers to reach the counter"
                % (leader, vendor.name or "an unnamed creature (%d)" % vendor.entry),
            )
        target = travel.resolve(str(int(vendor.entry)))
        if not target or len(target) > travel.COLUMN_WIDTH:
            return BagTrip(
                why_not="vendor entry %r cannot be named in travel_npc"
                % (vendor.entry,)
            )
        return BagTrip(target=target, vendor=vendor, buyers=served)
    return BagTrip(
        why_not="nobody who wants a bag can spare the price of the cheapest "
        "one within %d yards and keep the level reserve" % int(max_yards)
    )


def bag_trip_report(trip: BagTrip, leader: str) -> str:
    """One log sentence naming the vendor, its faction and who it serves."""
    if not trip.target:
        return trip.why_not
    vendor = trip.vendor
    return "%s is aimed at %s (faction %d, %d yards) so %s can buy %s" % (
        leader,
        places.creature_words(vendor.entry, name=vendor.name or ""),
        vendor.faction,
        int(vendor.yards),
        ", ".join(trip.buyers),
        vendor.offers[0].name,
    )


def item_binding(row) -> str:
    """How this particular copy is bound, which is not what the template says.

    SOULBOUND IS A FACT ABOUT THE INSTANCE. A bind-on-equip green somebody
    wore once is bound forever and its template still reads `bonding = 2`.
    Measured 2026-09-05: of the 111 bind-on-equip greens the family carries,
    38 are already soulbound in `item_instance.flags`. Reading the template
    alone calls those 38 tradable and holds them for an auction house that can
    never list them, which is exactly the bag that never empties.
    """
    flags = int(row.get("instance_flags", 0) or 0)
    if flags & _INSTANCE_SOULBOUND:
        return disposition.BIND_ON_PICKUP
    return _BONDING.get(int(row.get("bonding", -1) or 0), "")


def gear_candidates(
    rows: Iterable[dict],
    family,
    available=None,
    fits=None,
    keep_names=(),
    spare=frozenset(),
) -> tuple[SellCandidate, ...]:
    """Carried equipment whose only honest route is a vendor (tracker-5272ad60).

    `disposition.decide` makes every judgement; this is the adapter that turns
    world rows into the items it wants and drops the rows it cannot describe.
    Only a VENDOR verdict becomes a candidate, because a sale is the only
    thing the caller can write today; a KEEP, or an AUCTION or BANK verdict
    withheld for want of an executor, produces nothing and the item stays put.

    THE SIBLING-UPGRADE QUESTION IS STILL NOT ANSWERED HERE, and still must
    not be - but it is now ANSWERABLE, and `fits` is where the answer arrives
    (tracker-009c6e25). It maps item guid to one of disposition's FIT_* values, as
    `gear.claims` computed them from the same class- and role-aware opinion
    that decides hand-offs. One opinion, consulted twice, rather than a second
    one grown next to it.

    `fits=None` means nobody asked, every row is FIT_UNASKED, and this
    function behaves exactly as it did before the gate existed. That default
    is the fail-closed one: on a world image where the gear facts cannot be
    read, the pass keeps everything instead of falling back to a level proxy
    that sells the soulbound upgrades their holders should be wearing.

    `keep_names` is the owner's never-dispose mark, checked before anything
    else and before any row is even parsed. `spare` is the guids
    `bankpolicy.redundant` named as copies past what the family can wear.
    """
    if available is None:
        available = disposition.EXECUTABLE_TODAY
    fits = fits or {}
    out = []
    for row in rows:
        if owner_keeps(row.get("name", ""), keep_names):
            continue
        try:
            binding = item_binding(row)
            if not binding:
                continue
            item_class = int(row["item_class"])
            item = disposition.Item(
                name=str(row["name"]),
                holder=str(row["holder"]),
                quality=int(row["quality"]),
                known=True,
                binding=binding,
                quest_item=item_class == 12,
                equipment=item_class in EQUIPMENT_CLASSES,
                required_level=int(row["required_level"]),
                sell_price=int(row["sell_price"]),
                # Handed straight through so disposition's trade-tool gate
                # can read them (tracker-e52c7bb4); missing on an older world image
                # means 0, which is "not a tool" and leaves this path exactly
                # as it was.
                item_class=item_class,
                bag_family=int(row.get("bag_family", 0) or 0),
            )
            holder = str(row["holder"])
            guid = int(row["item_guid"])
            count = int(row.get("count", 0))
            level = int(row["level"])
        except (KeyError, TypeError, ValueError):
            continue
        if guid <= 0 or count <= 0 or not holder:
            continue
        verdict = disposition.decide(
            item,
            family,
            character_level=level,
            available=available,
            # An item the gate never reached is UNASKED, not "nobody wants
            # it": the two answers differ by exactly one irreversible sale.
            family_fit=fits.get(guid, disposition.FIT_UNASKED),
            # `bankpolicy.redundant`: copies past one per member who can wear
            # the piece. The caller counted them; this only passes the word.
            spare=guid in spare,
        )
        if verdict.route != disposition.VENDOR:
            continue
        out.append(
            SellCandidate(
                holder=holder,
                item_guid=guid,
                count=count,
                # Carried only so the insert path has one shape to write. The
                # decision above is disposition's, not `sellable`'s, which refuses
                # every uncommon on purpose and would refuse these too.
                item=ItemForSale(quality=item.quality, sell_price=item.sell_price),
            )
        )
    return tuple(out)


def corps_bag_kept(row: dict) -> bool:
    """Is this carried bag one the guild corps sewed and still owes a guildmate?

    A corps bag is a ladder bag (guildcorps.BAG_ITEMS) whose crafter is the
    holder: the master made it to post, so it is stock, not a spare (#1667).
    The vendor pass runs in a different cycle from the corps and cannot see
    who is waiting, so the rule is conservative: a master's own crafted
    ladder bag is never sold. A bag the holder bought or looted has no
    crafter and stays sellable.

    guildcorps is imported here, not at the top: it reaches armory through
    guildroute, and armory imports this module, so a top import is a cycle.
    """
    import guildcorps

    try:
        return int(row["entry"]) in guildcorps.BAG_ITEMS and bool(row["self_made"])
    except (KeyError, TypeError, ValueError):
        return False


def corps_bags_kept(rows: Iterable[dict]) -> frozenset:
    """The item guids of the crafted corps bags each holder keeps (#1667, #1967).

    `corps_bag_kept` says which rows are corps stock; this keeps at most
    guildcorps.CORPS_BAG_STOCK of each bag per holder, the lowest guids first
    so the same bags are kept every pass. The rest are spares: a stock the
    corps cannot post in any time that matters only fills the bags, and Oz's
    23 Woolen Bags held his family's dungeon for bag room.
    """
    import guildcorps

    stock: dict = {}
    for row in rows:
        if not corps_bag_kept(row):
            continue
        try:
            key = (str(row["holder"]), int(row["entry"]))
            guid = int(row["item_guid"])
        except (KeyError, TypeError, ValueError):
            continue
        stock.setdefault(key, []).append(guid)
    return frozenset(
        guid
        for guids in stock.values()
        for guid in sorted(guids)[: guildcorps.CORPS_BAG_STOCK]
    )


def bag_candidates(
    rows: Iterable[dict], equipped_slots: dict, keep_names=()
) -> tuple[SellCandidate, ...]:
    """Redundant carried bags whose only honest route is a vendor (tracker-46b5833a).

    A carried Container (item_class 1) is a candidate only when it is
    unbound AND would be no better than every bag its holder already has
    equipped - selling it can never cost capacity, only reclaim the slot it
    occupies. `equipped_slots` maps holder name to the ContainerSlots of
    every bag that holder currently has equipped; a holder missing from it
    is unknown and every row of theirs is kept, the same fail-closed default
    as the rest of this module.

    THE UPGRADE QUESTION IS NOT ANSWERED HERE. A bag that beats the smallest
    bag its holder has equipped is not a vendor candidate even if nobody has
    equipped it yet - it should be equipped instead, and that decision is
    deliberately left to a separate path. Refusing it here rather than
    guessing "nobody wants it" is the same fail-closed shape `gear_candidates`
    already uses for the equipment it is unsure about.

    Only BIND_NONE bags are offered. A bind-on-equip bag that happens not to
    be an upgrade is still withheld - it is one accidental `/equip` away from
    being useful, and that judgement is out of scope for this pass.
    """
    rows = list(rows)
    corps_stock = corps_bags_kept(rows)
    out = []
    for row in rows:
        if row.get("bank_reserved"):
            continue
        if owner_keeps(row.get("name", ""), keep_names):
            continue
        if row.get("item_guid") in corps_stock:
            continue
        try:
            if int(row["item_class"]) != 1:
                continue
            if item_binding(row) != disposition.BIND_NONE:
                continue
            holder = str(row["holder"])
            guid = int(row["item_guid"])
            count = int(row.get("count", 0))
            container_slots = int(row["container_slots"])
            sell_price = int(row["sell_price"])
            quality = int(row["quality"])
        except (KeyError, TypeError, ValueError):
            continue
        if guid <= 0 or count <= 0 or not holder or sell_price <= 0:
            continue
        sizes = equipped_slots.get(holder)
        if not sizes:
            continue
        if container_slots > min(sizes):
            continue
        out.append(
            SellCandidate(
                holder=holder,
                item_guid=guid,
                count=count,
                item=ItemForSale(quality=quality, sell_price=sell_price),
            )
        )
    return tuple(out)


# ---------------------------------------------------------------------------
# AN EPIC A GUILD MEMBER COULD WEAR IS NEVER SOLD OR DESTROYED (#2385)
#
# Read on the dev realm on 2026-11-13: the families sold 16 bind-on-equip
# classic epics of required level 36 to 48 to vendors in ten days, because the
# family-fit gate asks only the five members of a family, all at 60, and a
# level 44 epic fits none of them. Both family guilds held every class, many
# members below that level. The operator's rule: an epic or better is kept
# while any member of either guild could EVER wear it (the class can use the
# armour or weapon type at the level cap, and the required level is at most
# the cap), and it is the gear routing's to place. Only an epic nobody in the
# guilds could ever equip may be disenchanted or sold.
#
# A SOULBOUND EPIC CAN ONLY EVER BE ITS HOLDER'S, so for one the holder's
# class is the question; the guilds' classes answer it when that was not read.
#
# FAIL CLOSED: an unread item fact, or no guild classes at all, keeps it.
#
# A BIND-ON-EQUIP RARE THAT IS SOMEBODY'S UPGRADE IS KEPT TOO (#2389). Read on
# the dev realm on 2026-11-13: since 2026-10-30 the families sold 183
# bind-on-equip rares of required level 60 or below, for the same reason the
# epics went. The operator's rule: a quality 3 piece is kept when its copy is
# still bind-on-equip (a soulbound rare keeps today's behaviour), a class in
# either guild could wear it, AND some guild member would wear it over what
# they wear now. That last question is the equip judge's (equipscore.choose,
# which imports this module), so the caller hands it in as `upgrade`: a
# callable from the row to the members who would wear it, () for nobody, or
# None when it could not read, which keeps the rare. Without a judge a rare is
# not this rule, as before.
EPIC_QUALITY = 4
RARE_QUALITY = 3
GUILD_LEVEL_CAP = LEVEL_CAP


def _read_int(value):
    """The integer `value` holds, or None when it holds none."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _epic_wearer_classes(row: dict, guild_classes) -> frozenset:
    classes = frozenset(
        c for c in (_read_int(v) for v in (guild_classes or ())) if c and c > 0
    )
    flags = _read_int(row.get("instance_flags")) or 0
    holder_class = _read_int(row.get("holder_class")) or 0
    if flags & _INSTANCE_SOULBOUND and holder_class > 0:
        return frozenset({holder_class})
    return classes


def _class_could_ever_wear(holding, class_id: int) -> bool:
    character = gear.CharacterState("", int(class_id), GUILD_LEVEL_CAP)
    return bool(
        gear.usable_by_class(holding, int(class_id))
        and gear.wearable_armor(holding, character)
        and gear.class_wields(holding, character)
    )


def _rare_in_question(row: dict, quality: int, upgrade) -> bool:
    """Is this a quality 3 copy the rare rule asks about: a judge was given,
    and the copy is still bind-on-equip? An unread binding is asked about."""
    if quality != RARE_QUALITY or upgrade is None:
        return False
    flags = _read_int(row.get("instance_flags")) or 0
    if flags & _INSTANCE_SOULBOUND:
        return False
    bonding = _read_int(row.get("bonding"))
    return bonding is None or _BONDING.get(bonding) == disposition.BIND_ON_EQUIP


def epic_kept(row: dict, guild_classes, upgrade=None) -> bool:
    """Is this an epic or better that some guild member could ever wear, or
    a bind-on-equip rare a guild member would wear over what they wear now?

    `row` carries the item's `quality`, `required_level`, `item_class`,
    `subclass`, `inventory_type` and `allowable_class`, and for the soulbound
    case `instance_flags` and `holder_class`; a rare also `bonding`.
    `guild_classes` is every class (item_template class id) among the roster
    families and their guilds' members. `upgrade(row)` names the members who
    would wear a rare (None when unread); it is asked only after every other
    gate passes. True means the item must not be sold, destroyed or
    disenchanted.
    """
    quality = _read_int(row.get("quality"))
    if quality is None:
        return True
    rare = _rare_in_question(row, quality, upgrade)
    if quality < EPIC_QUALITY and not rare:
        return False
    item_class = _read_int(row.get("item_class"))
    inventory_type = _read_int(row.get("inventory_type"))
    required_level = _read_int(row.get("required_level"))
    if item_class is None or inventory_type is None or required_level is None:
        return True
    if item_class not in EQUIPMENT_CLASSES or inventory_type == 0:
        return False
    if required_level > GUILD_LEVEL_CAP:
        return False
    classes = _epic_wearer_classes(row, guild_classes)
    if not classes:
        return True
    if not _could_be_worn(row, quality, item_class, inventory_type, classes):
        return False
    if rare:
        wanted = upgrade(row)
        return wanted is None or bool(wanted)
    return True


def _could_be_worn(row, quality, item_class, inventory_type, classes) -> bool:
    """Could some class among `classes` ever wear this piece at the cap?"""
    required_level = _read_int(row.get("required_level")) or 0
    allowable = _read_int(row.get("allowable_class"))
    subclass = _read_int(row.get("subclass"))
    holding = gear.Holding(
        holder="",
        guid=0,
        entry=_read_int(row.get("entry")) or 0,
        name=str(row.get("name") or ""),
        quality=quality,
        item_level=_read_int(row.get("item_level")) or 0,
        required_level=required_level,
        allowable_class=-1 if allowable is None else allowable,
        inventory_type=inventory_type,
        item_class=item_class,
        item_subclass=gear.SUBCLASS_UNSTATED if subclass is None else subclass,
    )
    return any(_class_could_ever_wear(holding, c) for c in classes)


def epic_kept_line(row: dict, holder: str, wanted_by=None) -> str:
    """The one log line a refused sale of a kept epic or rare writes.
    `wanted_by` names who would wear a kept rare, when the judge said.

    It says only what is true today: the gear routing executor
    (gearroutingexec.py) runs as a dry run, so a kept piece stays where it is
    until a hand-off pass moves it.
    """
    what = "an epic a guild member can wear"
    if (_read_int(row.get("quality")) or 0) < EPIC_QUALITY:
        what = "a bind-on-equip rare that is an upgrade for %s" % (
            ", ".join(wanted_by) if wanted_by else "a guild member"
        )
    return "kept %s: %s; it stays in %s's bags until gear routing places it" % (
        row.get("name") or "item %s" % row.get("item_guid"),
        what,
        holder,
    )


# ---------------------------------------------------------------------------
# THE FAMILY-FIT GATE, TRANSLATED (tracker-009c6e25)
#
# gear.py answers in names because that is what a hand-off needs: WHO should
# get it. disposition asks a coarser question - is disposal off the table -
# and answers in FIT_* values. This is the whole of the translation between
# them, and it lives here because bag_pressure is already the adapter between
# world rows and disposition, and because gear.py is deliberately
# dependency-free and must not learn about disposition to do it.


def can_equip_piece(piece, class_id: int, level: int) -> bool:
    """Whether a class at `level` can put on a looted piece it does not hold
    yet: gear.py's armour training and weapon skills, asked of the pre-raid
    plan's preraid.Item (#280). Kept here so a row still becomes a
    gear.Holding in one module."""
    holding = gear.Holding(
        holder="",
        guid=0,
        entry=int(piece.entry),
        name=str(piece.name),
        quality=int(piece.quality),
        item_level=int(piece.item_level),
        required_level=int(piece.required_level),
        allowable_class=int(piece.allowable_class),
        inventory_type=int(piece.inventory_type),
        item_class=int(piece.item_class),
        item_subclass=int(piece.subclass),
    )
    character = gear.CharacterState("", int(class_id), int(level))
    return bool(
        gear.wearable_armor(holding, character)
        and gear.wieldable_weapon(holding, character)
    )


def heaviest_armor(class_id: int, level: int) -> int:
    """gear.heaviest_armor, for a module that does not import gear."""
    return gear.heaviest_armor(class_id, level)


WEAPON_WAND = gear.WEAPON_WAND


def family_characters(equipped_rows, names) -> list:
    """The family's CharacterStates, each carrying its party role (#174).

    The role is `raidlineup.party_roles` over the family itself, the packing
    the Armory already shows: one tank, one healer, the rest damage. It is
    what lets `gear.would_wear` hand a two-hander to a damage-role paladin
    who happens to carry a shield, and still refuse one to the tank. Every
    family judgement in this module builds its characters here, so the
    hand-off, the claim that guards the sell path and the holder's own equip
    all read the same role and cannot disagree about the same piece.

    `names` is ONE family: the bridge passes its own roster, never two.

    THE TREE AND THE SEAT OUTRANK THE PACKING when the rows carry them
    (`spec_tab` from the roster, `tank_seat` from `overseer_raid_seat`): see
    `tree_tanks`. The packing is a guess from classes; the roster's tree is
    the operator's decision.
    """
    base = gear.characters_from_rows(equipped_rows, names)
    roles = raidlineup.party_roles(
        [{"name": c.name, "class_id": c.class_id} for c in base]
    )
    tanks, trees = tree_tanks(equipped_rows, names)
    if tanks:
        for name in list(roles):
            if name in tanks:
                roles[name] = raidlineup.TANK
            elif roles[name] == raidlineup.TANK and name in trees:
                # The packing's tank plays another tree: the tree's tank wins.
                roles[name] = raidlineup.DAMAGE
    return gear.characters_from_rows(equipped_rows, names, roles=roles)


# The trees that tank without a seat saying so: a Protection warrior and a
# Protection paladin. A Feral Combat druid is a cat as often as a bear, so it
# tanks only in a tank seat.
_TANK_TREES = ((1, "Protection"), (2, "Protection"))
_NO_TREE = 255


def tree_tanks(equipped_rows, names) -> tuple:
    """(tanks, named): who the roster's tree or a raid seat makes a tank, and
    who has a tree at all.

    `spec_tab` is `overseer_roster.spec_tab` (255 is "no tree chosen") and
    `tank_seat` counts the character's `overseer_raid_seat` rows whose role is
    tank. A row without either column says nothing, which leaves the packing.
    """
    wanted = {str(n) for n in names or ()}
    tree_tab = {cid: raidroles.tree_tab(cid, tree) for cid, tree in _TANK_TREES}
    tanks, named = set(), set()
    for row in equipped_rows or ():
        try:
            name, class_id = str(row["name"]), int(row["class_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if name not in wanted:
            continue
        try:
            seated = int(row.get("tank_seat") or 0) > 0
        except (TypeError, ValueError):
            seated = False
        if seated and class_id in raidlineup.TANKS:
            tanks.add(name)
        try:
            tab = int(row["spec_tab"])
        except (KeyError, TypeError, ValueError):
            continue
        if tab == _NO_TREE:
            continue
        named.add(name)
        if tree_tab.get(class_id) == tab:
            tanks.add(name)
    return tanks, named


# Warrior and paladin, guildrun.SHIELD_TANK_CLASSES: the classes that tank
# behind a shield.
_SHIELD_TANK_CLASSES = frozenset({1, 2})


def shield_tanks(equipped_rows, names) -> set:
    """Who plays, or is planned to play, the tank seat behind a shield.

    A warrior or paladin that `tree_tanks` names (the roster's tree or a raid
    tank seat), or whose raid plan tree (`target_tree`, overseer_raid_spec)
    tanks when no tree is chosen yet: guildrun's `Member.fit(TANK) == "spec"`
    over the same `raidroles` tables. A druid tanks in bear form and holds no
    shield, so it never counts.
    """
    tanks, named = tree_tanks(equipped_rows, names)
    wanted = {str(n) for n in names or ()}
    classes = {}
    for row in equipped_rows or ():
        try:
            name, class_id = str(row["name"]), int(row["class_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if name not in wanted:
            continue
        classes[name] = class_id
        if (
            name not in named
            and class_id in _SHIELD_TANK_CLASSES
            and raidroles.fits_seat(
                class_id, row.get("target_tree"), raidroles.SEAT_TANK
            )
        ):
            tanks.add(name)
    return {n for n in tanks if classes.get(n) in _SHIELD_TANK_CLASSES}


def family_fits(gear_rows, equipped_rows, names) -> dict:
    """item guid -> disposition.FIT_*, from the one gear opinion.

    A guid missing from the result is FIT_UNASKED at the point of use, which
    keeps the item. That is the right answer for every way this can come back
    short - no equipped rows on an older world image, a row gear.py could not
    describe, a holder nobody named - and it is why this returns only what it
    positively decided rather than a value for every row it was handed.
    """
    characters = family_characters(equipped_rows, names)
    holdings = gear.holdings_from_rows(gear_rows)
    holder_of = {int(h.guid): h.holder for h in holdings}
    fits = {}
    for guid, who in gear.claims(holdings, characters).items():
        if who == gear.UNJUDGEABLE:
            fits[guid] = disposition.FIT_UNJUDGEABLE
        elif who == gear.NOBODY:
            fits[guid] = disposition.FIT_NOBODY
        elif who == holder_of.get(guid):
            fits[guid] = disposition.FIT_HOLDER
        else:
            fits[guid] = disposition.FIT_SIBLING
    return fits


def floor_release_fits(
    fits, gear_rows, equipped_rows, names, held, plan, keep_names=()
) -> dict:
    """`fits` with what a member held at the floor will not wear let go (#1678).

    `gear.claimant` answers by item level, so a piece that beats the worn one
    is FIT_HOLDER and a ring is FIT_UNJUDGEABLE, and both are kept for ever.
    The equip pass answers by the spec's gear score (`equipscore.plan`), and on
    the dev realm on 2026-11-01 it chose 5 of the 29 pieces the first answer
    kept for a shaman at 1 free slot. Nothing wears the other 24 and nothing
    could sell them, so no town pass could make room.

    Only a member in `held` is judged again: `_bag_hold_stuck` puts it there
    once no town pass has given it a slot in BAG_HOLD_STUCK_SECONDS, so the
    second answer is asked only when the first one has cost the family a wait.
    A member `plan` could not score keeps every piece. A piece `plan` will put
    on or holds for a weapon skill stays, as do an owner-kept name and a piece
    above its holder's level, which the auction pass would not otherwise stop.
    So do a trade tool and a tradable piece gear.py cannot judge, a ring say,
    since a sibling's score was never asked. A piece a sibling would wear
    becomes FIT_SIBLING, which is not for sale. The rest are FIT_NOBODY. Bank keeps are applied after this, as for any sale.
    """
    out = dict(fits)
    characters = family_characters(equipped_rows, names)
    kept = _floor_kept_guids(gear_rows, plan) | _floor_above_level(
        gear_rows, characters
    )
    held = set(held) & set(plan.scored)
    for holding in gear.holdings_from_rows(gear_rows):
        guid = int(holding.guid)
        if (
            holding.holder in held
            and guid not in kept
            and not owner_keeps(holding.name, keep_names)
            and _floor_may_judge_again(fits.get(guid), holding)
        ):
            out[guid] = _floor_new_fit(holding, characters)
    return out


def _floor_kept_guids(gear_rows, plan) -> set:
    """Guids the gear score chose or holds for a skill, and every trade tool."""
    waiting = {(str(member), str(item)) for member, item, _skill in plan.waiting}
    kept = {int(equip.guid) for equip in plan.equips}
    for row in gear_rows or ():
        tool = disposition.tool_trades(
            int(row.get("entry", 0) or 0), int(row.get("bag_family", 0) or 0)
        )
        if tool or (str(row["holder"]), str(row["name"])) in waiting:
            kept.add(int(row["item_guid"]))
    return kept


def _floor_above_level(gear_rows, characters) -> set:
    """Guids of pieces their holder has not reached the level of."""
    levels = {c.name: int(c.level) for c in characters}
    return {
        int(row["item_guid"])
        for row in gear_rows or ()
        if int(row["required_level"]) > levels.get(str(row["holder"]), 0)
    }


def _floor_may_judge_again(fit, holding) -> bool:
    """Is this kept answer one the gear score may overrule? A tradable piece
    gear.py cannot judge is not: no sibling's score was asked about it."""
    if fit == disposition.FIT_UNJUDGEABLE:
        return bool(holding.soulbound)
    return fit == disposition.FIT_HOLDER


def _floor_new_fit(holding, characters) -> str:
    """FIT_SIBLING when a sibling would wear the piece, else FIT_NOBODY."""
    for character in characters:
        if (
            character.name != holding.holder
            and gear.is_upgrade_for(holding, character)[0]
        ):
            return disposition.FIT_SIBLING
    return disposition.FIT_NOBODY


def floor_release_lines(before, after, gear_rows) -> list:
    """One log line per stack `floor_release_fits` changed, with its reason."""
    lines = []
    for row in gear_rows or ():
        guid = int(row["item_guid"])
        if before.get(guid) == after.get(guid):
            continue
        if after.get(guid) == disposition.FIT_NOBODY:
            ending = "nobody in the family takes it, so it may be sold or listed"
        else:
            ending = "a sibling would wear it, so it stays in the family"
        lines.append(
            "%s's %s (guid %d): held at the floor and the gear score does not "
            "choose it; %s" % (row["holder"], row["name"], guid, ending)
        )
    return lines


# Bounded wait for a guildmate-upgrade piece before a member at or below the
# town-run floor may vendor it (#3731). The wait stands at zero free slots.
# A full bag does not open the sale.
GUILDMATE_UPGRADE_WAIT_SECONDS = 1800.0
_FLOOR_EPIC_QUALITY = 4


def _recipe_taught_spell(row: dict) -> int:
    """The spell this recipe teaches, or 0 when the row carries none."""
    try:
        return int(row.get("taught_spell") or row.get("spellid_2") or 0)
    except (TypeError, ValueError):
        return 0


def _recipe_required_skill(row: dict) -> int:
    """The trade skill this recipe needs, or 0 when it names none."""
    try:
        return int(row.get("required_skill") or 0)
    except (TypeError, ValueError):
        return 0


def _recipe_known_by_holder(row: dict, holder_known_spells) -> bool:
    """Is the recipe's taught spell already in its holder's known spells?"""
    taught = _recipe_taught_spell(row)
    known = {int(s) for s in (holder_known_spells or ()) if s is not None}
    return taught > 0 and taught in known


def _family_member_learns(req_skill: int, family_skills: dict) -> bool:
    """Does any family member hold the skill at a rank above zero?"""
    for skills in family_skills.values():
        if isinstance(skills, dict):
            if int(skills.get(req_skill, 0) or 0) > 0:
                return True
        elif skills and req_skill in skills:
            return True
    return False


def _recipe_unlearnable_by_family(row: dict, family_skills: dict | None) -> bool:
    """Does no member of the family have the skill this recipe needs (#3731)?

    Fail closed: without observed family skills, or when the recipe names no
    trade skill, this is not proof, so it returns False.
    """
    # The skills reader prepopulates member names before its query. A missing
    # table or column returns {name: {}} for each member, which is not proof
    # that the family cannot learn an unknown recipe.
    if not family_skills or not any(family_skills.values()):
        return False
    req_skill = _recipe_required_skill(row)
    if req_skill <= 0:
        return False
    return not _family_member_learns(req_skill, family_skills)


def recipe_useless_for_family(
    row: dict,
    *,
    holder_known_spells=(),
    family_skills: dict | None = None,
) -> bool:
    """Is this carried recipe already known by its holder, or unlearnable by
    every member of the family (#3731)?

    Returns True when:
      1. The recipe's taught spell (`taught_spell` or `spellid_2`, > 0) is in
         `holder_known_spells`; or
      2. `family_skills` contains observed skills, the recipe requires a trade
         skill (`required_skill > 0`), and no member holds that skill (rank > 0).

    Fail closed: when neither condition is positively established, returns
    False.
    """
    if _class_of(row) != RECIPE_CLASS:
        return False
    if _recipe_known_by_holder(row, holder_known_spells):
        return True
    return _recipe_unlearnable_by_family(row, family_skills)


def _floor_row_blocked(row: dict, keep_names=()) -> bool:
    """True when this carried row must never be sold for bag-floor relief."""
    if row.get("equipment_slot") is not None:
        return True
    if "quest_needed" in row:
        needed = row.get("quest_needed")
        if needed is None or bool(needed):
            return True
    if _class_of(row) == 12:
        return True
    try:
        entry = int(row.get("entry", 0) or 0)
        quality = int(row["quality"])
        sell_price = int(row["sell_price"])
        guid = int(row["item_guid"])
        count = int(row.get("count", 1) or 1)
    except (KeyError, TypeError, ValueError):
        return True
    if guid <= 0 or count <= 0 or sell_price <= 0 or quality >= _FLOOR_EPIC_QUALITY:
        return True
    if entry == GUILD_TABARD_ENTRY:
        return True
    name = str(row.get("name", "") or "")
    if owner_keeps(name, keep_names) or is_darkmoon(name):
        return True
    if disposition.tool_trades(entry, int(row.get("bag_family", 0) or 0)):
        return True
    return False


def _floor_sale_candidate(row, holder, tier):
    guid = int(row["item_guid"])
    count = int(row.get("count", 1) or 1)
    price = int(row["sell_price"])
    quality = int(row["quality"])
    candidate = SellCandidate(
        holder=holder,
        item_guid=guid,
        count=count,
        item=ItemForSale(quality=quality, sell_price=price),
    )
    # Of identical copies the highest guid goes first: the loot policy keeps the
    # lowest for the members the piece upgrades (#4485).
    if tier is None:
        key = (quality, price * count, -guid)
    else:
        key = (tier, quality, int(row.get("item_level", 0) or 0), price * count, -guid)
    return key, candidate


def _floor_gear_tier(guid, fit, free, declined, waited_seconds):
    # Listing order only. Zero free slots does not open a guildmate sale:
    # that sale waits GUILDMATE_UPGRADE_WAIT_SECONDS. This tier is not
    # that permission.
    if guid in declined or fit == disposition.FIT_NOBODY:
        return 0
    if fit == disposition.FIT_SIBLING and (
        free == 0
        or float(waited_seconds.get(guid, 0.0) or 0.0) >= GUILDMATE_UPGRADE_WAIT_SECONDS
    ):
        return 1
    if fit == disposition.FIT_UNJUDGEABLE and free == 0:
        return 2
    return None


def _floor_gear_options(
    rows, need, free_slots, fits, upgrades, declined, waited_seconds, taken, keep_names
):
    by_holder: dict[str, list] = {}
    for row in rows or ():
        holder = str(row.get("holder", "") or "")
        if holder not in need or _floor_row_blocked(row, keep_names):
            continue
        if _class_of(row) not in EQUIPMENT_CLASSES:
            continue
        guid = int(row["item_guid"])
        if guid in taken or guid in upgrades:
            continue
        fit = fits.get(guid)
        if fit == disposition.FIT_HOLDER and guid not in declined:
            continue
        tier = _floor_gear_tier(guid, fit, free_slots[holder], declined, waited_seconds)
        if tier is not None:
            by_holder.setdefault(holder, []).append(
                _floor_sale_candidate(row, holder, tier)
            )
    return by_holder


def _floor_recipe_options(rows, need, known_spells, family_skills, taken, keep_names):
    by_holder: dict[str, list] = {}
    for row in rows or ():
        holder = str(row.get("holder", "") or "")
        if holder not in need or _floor_row_blocked(row, keep_names):
            continue
        if _class_of(row) != RECIPE_CLASS:
            continue
        guid = int(row["item_guid"])
        if guid in taken or not recipe_useless_for_family(
            row,
            holder_known_spells=known_spells.get(holder, ()),
            family_skills=family_skills,
        ):
            continue
        by_holder.setdefault(holder, []).append(
            _floor_sale_candidate(row, holder, None)
        )
    return by_holder


def bag_floor_sales(
    free_slots: dict[str, int],
    gear_rows: Iterable[dict] = (),
    recipe_rows: Iterable[dict] = (),
    *,
    fits: dict | None = None,
    holder_upgrades: frozenset | set = frozenset(),
    declined_guids: frozenset | set = frozenset(),
    waited_seconds: dict | None = None,
    known_spells: dict | None = None,
    family_skills: dict | None = None,
    keep_names=(),
    already_selling: frozenset | set = frozenset(),
    existing_counts: dict[str, int] | None = None,
    floor: int = TOWN_RUN_FREE_SLOTS,
    target_free: int | None = None,
) -> tuple[SellCandidate, ...]:
    """Pick just enough carried items for each member at or below `floor` to
    reach `target_free` free slots (#3731).

    Order per holder at or below `floor`:
      1. Carried gear the gear drive declined (`declined_guids` or FIT_NOBODY),
         then carried gear kept for a guildmate (FIT_SIBLING) that has waited
         at least `GUILDMATE_UPGRADE_WAIT_SECONDS`. Zero free slots does not
         open that sale. The raw list still includes a guildmate piece on a
         member at 0 free slots, and FIT_UNJUDGEABLE at 0 free slots, so the
         relief can see them; that listing is not the old immediate yield.
         Cheapest / lowest quality and item level first.
      2. Recipes the holder already knows or no family member's profession can
         learn (`recipe_useless_for_family`).

    Never sells equipped gear, real upgrades for the holder itself
    (`holder_upgrades`, or FIT_HOLDER not in `declined_guids`), quest items an
    open quest needs (or unread quest log), owner-kept items, trade tools,
    epics, or items with no vendor price.
    """
    target = (floor + 1) if target_free is None else int(target_free)
    fits = fits or {}
    waited_seconds = waited_seconds or {}
    known_spells = known_spells or {}
    existing_counts = existing_counts or {}
    holder_upgrades = {int(g) for g in (holder_upgrades or ())}
    declined = {int(g) for g in (declined_guids or ())}
    taken = {int(g) for g in (already_selling or ())}

    need_by_holder: dict[str, int] = {}
    for name, free in (free_slots or {}).items():
        if isinstance(free, int) and not isinstance(free, bool) and 0 <= free <= floor:
            need = target - free - max(0, int(existing_counts.get(name, 0) or 0))
            if need > 0:
                need_by_holder[str(name)] = need
    if not need_by_holder:
        return ()

    gear_by_holder = _floor_gear_options(
        gear_rows,
        need_by_holder,
        free_slots,
        fits,
        holder_upgrades,
        declined,
        waited_seconds,
        taken,
        keep_names,
    )
    recipe_by_holder = _floor_recipe_options(
        recipe_rows, need_by_holder, known_spells, family_skills, taken, keep_names
    )

    out: list[SellCandidate] = []
    for holder in sorted(need_by_holder):
        need = need_by_holder[holder]
        picked: list[SellCandidate] = []
        for _key, cand in sorted(gear_by_holder.get(holder, ()), key=lambda p: p[0]):
            if len(picked) >= need:
                break
            picked.append(cand)
        if len(picked) < need:
            for _key, cand in sorted(
                recipe_by_holder.get(holder, ()), key=lambda p: p[0]
            ):
                if len(picked) >= need:
                    break
                picked.append(cand)
        out.extend(picked)
    return tuple(out)


# gear.claims' two answers that are not a name, re-exported so a reader of
# claimants never imports gear itself (this module is its one adapter).
CLAIM_NOBODY = gear.NOBODY
CLAIM_UNJUDGEABLE = gear.UNJUDGEABLE


def family_claimants(gear_rows, equipped_rows, names) -> dict:
    """item guid -> WHO gear.claims says should have it, for the Bags tab.

    family_fits' question with the name kept: the page says "gear for Ugga"
    where the sell path only needs "a sibling". Same rows, same opinion; the
    answer is a name, CLAIM_NOBODY or CLAIM_UNJUDGEABLE.
    """
    characters = family_characters(equipped_rows, names)
    return gear.claims(gear.holdings_from_rows(gear_rows), characters)


# ---------------------------------------------------------------------------
# WHAT A GUILD MEMBER SELLS AT A VENDOR (#771)
#
# vendorsale keeps a carried weapon or armor piece the member would wear and
# sells the rest. "Would wear" is gear.py's one opinion, read HERE like every
# other gear question: this module stays the one place a world row becomes a
# Holding or a CharacterState.


def member_characters(worn_rows) -> dict:
    """name -> gear.CharacterState from the members' worn rows (name,
    class_id, level, equipment_slot, inventory_type, item_level)."""
    rows = list(worn_rows or ())
    names = {str(r.get("name") or "") for r in rows} - {""}
    return {c.name: c for c in gear.characters_from_rows(rows, names)}


def own_piece(item) -> gear.Holding:
    """gear.Holding for one carried piece of a member (guildjobs.Carried)."""
    return gear.Holding(
        holder="",
        guid=int(item.guid),
        entry=int(item.entry),
        name=str(getattr(item, "name", "") or ""),
        quality=int(item.quality),
        item_level=int(getattr(item, "item_level", 0) or 0),
        required_level=int(getattr(item, "required_level", 0) or 0),
        allowable_class=int(getattr(item, "allowable_class", -1)),
        inventory_type=int(getattr(item, "inventory_type", 0) or 0),
        item_class=int(item.item_class),
        item_subclass=int(item.subclass),
    )


def has_slot_bucket(item) -> bool:
    """Whether gear.py weighs this piece against a worn slot at all (a ring, a
    neck, a trinket, a shirt or a tabard is not)."""
    return bool(gear.bucket_of(own_piece(item)))


def slot_bucket(item) -> str:
    """The gear.py slot bucket a carried piece fills ('' for one it cannot weigh)."""
    return gear.bucket_of(own_piece(item)) or ""


def holder_would_wear(item, character, level) -> tuple:
    """gear.would_wear for the holder's own piece, judged at `level`."""
    return gear.would_wear(own_piece(item), replace(character, level=int(level)))


def family_gifts(
    gear_rows,
    equipped_rows,
    names,
    keep_names=(),
    position_rows=None,
    free_slots=None,
    at_mailbox=None,
    freeables=None,
):
    """The carried pieces a sibling should be handed, and who should have them.

    THE OTHER HALF OF THE SAME PASS, AND THE BIGGER ONE (tracker-54ec8bfe). The
    family-fit gate has answered FIT_SIBLING about a carried piece since
    tracker-69662137, and `gear_candidates` above deliberately drops every verdict
    that is not VENDOR because a sale was the only thing the caller could
    write. On the measurement that shipped with that gate, 35 of 101 carried
    weapons and armour were upgrades a sibling should be wearing against 25
    that were nobody's - so the larger answer was the one being computed and
    thrown away every cycle, and the bag kept it.

    `gear.plan` has been the writer for exactly this since tracker-f32939f1 and
    has never had a production call site: bridge.py did not import gear at
    all, and the kind='give' rows on the realm come from materials.py and
    bag_upgrade.py. This is that call site, and it is an adapter and nothing
    else - who should get what is `gear.plan`'s to say, for the same reason
    `family_fits` refuses to re-decide what `gear.claims` already decided.

    IT CANNOT DISAGREE WITH `family_fits`, and that is structural rather than
    hoped for: both ask `gear.would_wear` of the holder and
    `gear.is_upgrade_for` of every sibling. `claimant` returns the first
    sibling by name and `plan` returns the one who gains most, which is a
    difference about WHO and never about WHETHER. tests/test_gear_handoff.py
    pins that.

    `keep_names` is the owner's never-dispose mark, applied before a row is
    parsed, exactly as it is on both halves of the vendor pass. A hand-off is
    not a disposal, but a mark on a name means leave that item alone, and an
    owner should not have to know which of three passes would have moved it.

    RETURNS A PLAN AND NOT A TUPLE OF GRANTS, because "nothing moved" and
    "nothing should move" were indistinguishable here and that cost a
    fortnight. `gear.deliverable` withholds a grant the world will refuse and
    says which wall it hit, one note per withheld grant, and the caller logs
    them. `position_rows` and `free_slots` default to "nobody asked" and the
    result is what it was before either gate existed; see `gear.deliverable`.

    `at_mailbox` names the holders standing at a mailbox now: a sibling who
    is not beside such a holder is posted the piece rather than waited for
    (#189's letter, for the family as for the guild). A soulbound piece never
    reaches here, so everything posted is mailable.

    THE NOTES ARE THE DELIVERY REFUSALS ONLY. `gear.plan` also notes every
    piece nobody in the family can use, which on a measured cycle is most of
    the bag and is the VENDOR half's business - it is already reported there,
    and repeating it here would bury the six lines that are actionable.

    `freeables` is the `bag_pressure.freeable_greys` read for the same
    family, handed through to `gear.deliverable` unchanged: a full sibling
    who stands beside the giver can give the giver a junk stack first, which
    is the one slot the hand-off needs (#550). None keeps the old refusal.
    """
    kept = [
        row for row in gear_rows if not owner_keeps(row.get("name", ""), keep_names)
    ]
    characters = family_characters(equipped_rows, names)
    holdings = gear.holdings_from_rows(kept)
    return gear.deliverable(
        gear.plan(holdings, characters).grants,
        position_rows=position_rows,
        free_slots=free_slots,
        at_mailbox=at_mailbox,
        freeables=freeables,
    )


def holder_equips(gear_rows, equipped_rows, names, keep_names=()) -> tuple:
    """The carried pieces their own holder should put on now (#146).

    An adapter and nothing else, the same contract `family_gifts` keeps:
    `gear.equips` decides, from `gear.claimant` naming the holder. The
    owner's never-dispose mark is honoured here too, because a marked item is
    one to leave alone and wearing it is not leaving it alone.
    """
    kept = [
        row for row in gear_rows if not owner_keeps(row.get("name", ""), keep_names)
    ]
    characters = family_characters(equipped_rows, names)
    return gear.equips(gear.holdings_from_rows(kept), characters)


def guild_equips(
    gear_rows, equipped_rows, member_names, family_names, keep_names=(), tanks=()
) -> tuple:
    """The carried pieces each non-family guild member should put on now.

    `holder_equips` for a guild: `gear.equips` decides, one member at a time.
    Each member is judged alone, so a guildmate better placed to wear a piece
    never keeps its holder from putting it on (nothing here hands a piece
    on), and no party role is packed across a guild the way a family's is.
    The family is skipped because `holder_equips` already serves it with its
    roles and Jev's plan. The owner's never-dispose mark is honoured.

    `tanks` is who plays the tank seat (`shield_tanks`). A shield tank carrying
    a shield wears it, as a player does; every other member keeps the unknown
    role and is judged as before.
    """
    family = {str(name) for name in (family_names or ())}
    names = [str(n) for n in (member_names or ()) if str(n) not in family]
    kept = [
        row for row in gear_rows if not owner_keeps(row.get("name", ""), keep_names)
    ]
    holdings = gear.holdings_from_rows(kept)
    roles = {str(n): gear.ROLE_TANK for n in tanks or ()}
    characters = gear.characters_from_rows(equipped_rows, names, roles=roles)
    out = []
    for character in characters:
        mine = [h for h in holdings if h.holder == character.name]
        out.extend(gear.equips(mine, [character]))
    return tuple(sorted(out, key=lambda e: (e.holder, e.slot, e.guid)))


def jev_equips(wanted, gear_rows, equipped_rows, names, plan, keep_names=()) -> tuple:
    """`holder_equips` with Jev's act plan applied (#95); `wanted` itself when
    there is no plan or it changes no equip.

    `plan.no_equip` is item guids to leave in the bags; `plan.equip` maps an
    item guid to why Jev puts it on its own holder. A chosen piece still has
    to pass gear.py's own can-wear rules and the owner's never-dispose mark,
    and it becomes the same `e Hitem:` row through `gear.chosen_equip`.
    """
    if plan is None or not (plan.equip or plan.no_equip):
        return tuple(wanted)
    withheld, chosen = plan.no_equip, plan.equip
    characters = {c.name: c for c in family_characters(equipped_rows, names)}
    picks = []
    for holding in gear.holdings_from_rows(gear_rows):
        reason = (chosen or {}).get(int(holding.guid))
        character = characters.get(holding.holder)
        if reason is None or character is None:
            continue
        if owner_keeps(holding.name, keep_names) or not can_wear(holding, character):
            continue
        pick = gear.chosen_equip(holding, character, reason)
        if pick is not None:
            picks.append(pick)
    return gear.merge_equips(wanted, withheld, picks)


# Re-exported so the bridge never imports gear itself (this module is its one
# adapter); see gear.equips_to_queue and gear.equip_entry.
Equip = gear.Equip
ROLE_TANK, ROLE_DAMAGE, ROLE_UNKNOWN = (
    gear.ROLE_TANK,
    gear.ROLE_DAMAGE,
    gear.ROLE_UNKNOWN,
)
equips_to_queue = gear.equips_to_queue
equip_room = gear.equip_room
latest_answers = gear.latest_answers
recent_asks = gear.recent_asks
retry_answers = gear.retry_answers
wearers_from_rows = gear.wearers_from_rows
items_from_rows = gear.items_from_rows
general_bag_room = gear.general_bag_room
worn_pieces = gear.worn_pieces
world_held = gear.world_held
equip_entry = gear.equip_entry
since_level_change = gear.since_level_change


def off_hand_refusal(
    row, class_id: int, level: int, role: str = gear.ROLE_UNKNOWN
) -> str:
    """gear.py's off-hand guards for one carried row (equipscore.py): why this
    piece is not for this character's off hand, or "". A caster's held piece
    is never a warrior's, a rogue's or a Retribution paladin's, and a shield
    tank holds a shield. The row becomes a Holding here, the one place that
    happens."""
    # The row carries every column holdings_from_rows reads (_SCORED_GEAR_SQL);
    # one it cannot read is no Holding, and no guard is asked.
    holdings = gear.holdings_from_rows([row])
    if not holdings:
        return ""
    character = gear.CharacterState(
        name=holdings[0].holder,
        class_id=int(class_id),
        level=int(level),
        role=str(role),
    )
    return gear._off_hand_refusal(holdings[0], character)


def guild_gear_gifts(
    gear_holdings,
    characters,
    family_names,
    members,
    position_rows=None,
    free_slots=None,
    at_mailbox=None,
    freeables=None,
):
    """Return useful BoE gear in family-first, guild-second order.

    `gear.plan` owns the class, slot and upgrade judgement. This adapter keeps
    that opinion at the existing `bag_pressure` gear boundary: the family
    gets first claim, then only observed-online non-family guild members see
    pieces left unclaimed. A guild name without observed presence is never
    evidence that a `give` can land.

    `freeables` is `freeable_greys` over the guildmates' carried rows: a full
    guildmate beside the family holder gives its cheapest grey to the holder
    first, then takes the piece, as the family pass does (#550).
    """
    family = {str(name) for name in (family_names or ())}
    by_name = {str(member.name): member for member in (members or ())}
    family_chars = [
        character for character in (characters or ()) if character.name in family
    ]
    guild_chars = [
        character
        for character in (characters or ())
        if character.name not in family
        and by_name.get(character.name) is not None
        and bool(by_name[character.name].online)
    ]
    first = tuple(gear.plan(gear_holdings, family_chars).grants)
    claimed = {int(grant.guid) for grant in first}
    remaining = [
        holding for holding in gear_holdings if int(holding.guid) not in claimed
    ]
    guild_grants = tuple(gear.plan(remaining, guild_chars).grants)
    # Family grants are claims used to reserve an item, not guild gifts. The
    # guild pass must never duplicate the family handoff writer.
    # A guildmate is rarely beside the family, so a holder standing at a
    # mailbox posts it instead (#189); otherwise the piece waits.
    return gear.deliverable(
        guild_grants,
        position_rows=position_rows,
        free_slots=free_slots,
        at_mailbox=at_mailbox,
        freeables=freeables,
    )


def guild_gear_gifts_from_rows(
    gear_rows,
    equipped_rows,
    family_names,
    members,
    position_rows=None,
    free_slots=None,
    at_mailbox=None,
    freeables=None,
):
    """Parse bridge rows and apply the guild BoE policy.

    Row parsing stays beside the existing family gear adapter. The bridge
    supplies facts only; this function owns the conversion and the
    family-first reservation before a guild recipient is considered.
    """
    names = [str(member.name) for member in (members or ())]
    # The family carries its party role, the same one every family pass in
    # this module reads. A guildmate whose roster tree or raid seat makes it a
    # tank is one here too (#550): that is the off tank a spare shield is
    # for. Any other guildmate has no role and keeps the off-hand guard.
    family = [str(n) for n in family_names or ()]
    roles = {c.name: c.role for c in family_characters(equipped_rows, family)}
    guild_tanks, _ = tree_tanks(equipped_rows, [n for n in names if n not in family])
    roles.update({name: gear.ROLE_TANK for name in guild_tanks})
    characters = gear.characters_from_rows(equipped_rows, names, roles=roles)
    holdings = gear.holdings_from_rows(gear_rows)
    return guild_gear_gifts(
        holdings,
        characters,
        family_names,
        members,
        position_rows=position_rows,
        free_slots=free_slots,
        at_mailbox=at_mailbox,
        freeables=freeables,
    )


# ---------------------------------------------------------------------------
# THE GUILD'S LOOT, ROUTED (#174)
#
# The adapter half of gear.route_plan: guildmates' carried rows become
# Holdings, online guild members become Candidates (the family carrying its
# party role), and gear decides. Re-exported below so the bridge, and a second
# scorer beside the ranking, never import gear themselves.

# item_template.bonding values that are bound before anybody equips anything:
# bind on pickup (1) and quest (4). Bind on equip (2) and bind on use (3)
# still trade from a bag, unless the INSTANCE is soulbound, which
# gear.holdings_from_rows reads.
_BOUND_TEMPLATES = frozenset({1, 4})


def guild_route_holdings(rows) -> list:
    """Holdings for guildmates' carried gear; nothing bound gets through."""
    kept = []
    for row in rows or ():
        try:
            if int(row.get("bonding", 0) or 0) in _BOUND_TEMPLATES:
                continue
        except (TypeError, ValueError):
            continue
        kept.append(row)
    return [h for h in gear.holdings_from_rows(kept) if not h.soulbound]


def guild_route_candidates(equipped_rows, members, family_names) -> list:
    """Candidates for every ONLINE guild member, the family carrying roles.

    `members` are guildshare.Member rows. A member who is not online is not
    a candidate: neither a trade nor a mailbox collection happens for
    somebody who is not there.
    """
    family = [str(n) for n in family_names or ()]
    online = [str(m.name) for m in members or () if m.online]
    roles = {c.name: c.role for c in family_characters(equipped_rows, family)}
    characters = gear.characters_from_rows(equipped_rows, online, roles=roles)
    kin = set(family)
    return [gear.Candidate(character=c, family=c.name in kin) for c in characters]


def guild_routes_from_rows(gear_rows, equipped_rows, family_names, members):
    """gear.route_plan over the rows: who in the guild gains most, per item."""
    return gear.route_plan(
        guild_route_holdings(gear_rows),
        guild_route_candidates(equipped_rows, members, family_names),
    )


def white_weapon_reasons(gear_rows, equipped_rows, family_names, members, grants=()):
    """whiteweapon.reasons over the guild route's rows and routes (#2372):
    one named reason per white weapon worn at 50 and up, from gear.py's
    one opinion of who gains what."""
    return whiteweapon.reasons(
        equipped_rows,
        guild_route_candidates(equipped_rows, members, family_names),
        guild_route_holdings(gear_rows),
        grants,
        gain_of=gear.upgrade_gain,
        wears=gear.would_wear,
        clear_gain=gear.CLEAR_GAIN,
    )


@dataclass(frozen=True)
class GearReach:
    """What the bank policy needs to know about one carried or banked piece
    of gear (bankpolicy, #320), from the one gear opinion.

    `holder_wears` is the class, armour, weapon-skill and level rules alone,
    never an upgrade test: a second set is gear its holder CAN wear, not gear
    it should wear today. `later_wearers` are the other family members who
    can wear it once they reach its required level. Only the families count
    (the operator's "natural things only" rule): a guild member's
    factory-granted level is not a character growing into a piece.
    """

    bucket: str
    holder_role: str
    holder_class: int
    holder_level: int
    holder_wears: bool
    later_wearers: tuple = ()


def _wears_at(holding, character, level) -> bool:
    """Class, armour, weapon skill and level at `level`; never an upgrade test."""
    bare = replace(character, equipped={}, level=level)
    return bool(gear.can_wear(holding, bare)[0])


def gear_reach(gear_rows, equipped_rows, family_names) -> dict:
    """item guid -> GearReach, for the family's gear rows (#320).

    The adapter between world rows and gear.py for the bank policy, the way
    this module is for every other gear question: `gear_rows` are carried or
    banked pieces and `equipped_rows` the family's worn rows.
    """
    family = [str(n) for n in family_names or ()]
    characters = {c.name: c for c in family_characters(equipped_rows, family)}
    out = {}
    for holding in gear.holdings_from_rows(gear_rows):
        holder = characters.get(holding.holder)
        if holder is None:
            continue
        level = max(int(holder.level), int(holding.required_level))
        out[int(holding.guid)] = GearReach(
            bucket=gear.bucket_of(holding),
            holder_role=holder.role,
            holder_class=int(holder.class_id),
            holder_level=int(holder.level),
            holder_wears=_wears_at(holding, holder, level),
            later_wearers=tuple(
                sorted(
                    c.name
                    for c in characters.values()
                    if c.name != holding.holder
                    and int(c.level) < int(holding.required_level)
                    and _wears_at(
                        holding, c, max(int(c.level), int(holding.required_level))
                    )
                )
            ),
        )
    return out


def guild_bank_keeps(gear_rows, equipped_rows, family_names, members) -> dict:
    """item guid -> why, for the family's bind-on-equip gear the guild bank
    should keep (#194).

    THE MIDDLE OF THREE HOMES FOR A BoE EXTRA. A guildmate it upgrades today
    gets it (`guild_gear_gifts`); nobody at all is the auction house's
    (`auction.plan_sales`). Between them is the piece nobody in the guild can
    use YET: a guild member below its required level who will wear it on
    reaching that level, the way a guild keeps a blue for the alt coming up
    behind. `gear.would_wear` is asked at the required level, so the class,
    armour-training and weapon-skill rules are the ones every hand-off uses.

    Every guild member counts, online or not: the bank waits for them.
    """
    family = [str(n) for n in family_names or ()]
    names = [str(m.name) for m in members or ()]
    roles = {c.name: c.role for c in family_characters(equipped_rows, family)}
    characters = gear.characters_from_rows(equipped_rows, names, roles=roles)
    keeps = {}
    for holding in guild_route_holdings(gear_rows):
        if any(
            gear.upgrade_gain(holding, c)[0] > 0
            for c in characters
            if c.name != holding.holder
        ):
            continue
        later = sorted(
            c.name
            for c in characters
            if c.name != holding.holder
            and c.level < int(holding.required_level)
            and gear.would_wear(holding, replace(c, level=int(holding.required_level)))[
                0
            ]
        )
        if later:
            keeps[int(holding.guid)] = (
                "%s is bind-on-equip and %s can wear it at level %d, so the "
                "guild bank keeps it"
                % (holding.name, later[0], int(holding.required_level))
            )
    return keeps


def weakest_slot_of(name, class_id, level, equipped: dict):
    """gear.weakest_slot for a character described by bucket -> item level."""
    return gear.weakest_slot(
        gear.CharacterState(
            name=str(name), class_id=int(class_id), level=int(level), equipped=equipped
        )
    )


# Re-exported so no caller outside this adapter imports gear (see above).
guild_route_deliverable = gear.route_deliverable
rank_receivers = gear.rank_receivers


def guild_route(holder, taker, guid, entry, name, gain, family, reason):
    """One hand-over as gear.Route, for callers that decided it elsewhere.

    The gear routing executor (gearroutingexec.py) takes its routes from the
    routing report, not from `gear.route_plan`; this builds the same shape
    `guild_route_deliverable` and the bridge's writer take, so gear keeps its
    single importer. It decides nothing.
    """
    return gear.Route(
        holder=holder,
        taker=taker,
        guid=int(guid),
        entry=int(entry),
        name=name,
        gain=int(gain),
        family=bool(family),
        fills_weakest=False,
        reason=reason,
    )


def recipe_gifts(
    gear_rows, holders_by_skill, keep_names=(), position_rows=None, free_slots=None
):
    """The carried recipes that belong in another member's bag (tracker-a5cf68aa).

    THE THIRD HAND-OFF, AND THE ONE NOTHING WAS EVEN ASKING ABOUT. `gear.plan`
    moves a piece somebody would WEAR and `family_fits` guards what may be
    SOLD; both judge by slot and item level, so both are structurally blind to
    a Pattern. Measured on the live realm 2026-09-13, that blindness is not
    theoretical: 13 of the 15 recipes the family carries are in the bag of
    somebody who can never learn them, and no pass in this process had ever
    looked at one. See the banner above `disposition.LEARNER_UNASKED` for the
    full table and for why the skill RANK is deliberately not consulted.

    AN ADAPTER AND NOTHING ELSE, the same contract `family_gifts` above keeps.
    `disposition.learners` decides who may claim a recipe and
    `disposition.decide` decides whether that claim beats every other route;
    this only turns world rows into that question and the answer into the
    `gear.Grant` shape the insert path already takes. Re-deciding either here
    is how two answers grow apart.

    IT GOES THROUGH `gear.deliverable` FOR THE SAME REASONS THE GEAR HALF
    DOES, and not because a recipe is gear: 343 of 755 trade rows died on
    `characters are too far apart` and Og was measured at 62 of 62 slots used
    with eight pieces waiting for him. A recipe crossing the family hits both
    of those walls identically, so it gets the same verb choice and the same
    room budget rather than a second copy of that hard-won logic.

    `keep_names` is applied before a row is parsed, exactly as it is on every
    other half of this pass. An owner should not have to know which of four
    passes would have moved the thing they marked.
    """
    kept = [
        row for row in gear_rows if not owner_keeps(row.get("name", ""), keep_names)
    ]
    learner_options = disposition.learner_options(kept, holders_by_skill)
    # Nothing is reachable by any route but GIVE for a recipe, and the
    # module is told exactly that rather than being handed ALL_ROUTES and
    # trusted to avoid the ones that do not ship.
    family = disposition.Family()
    grants = []
    remaining = dict(free_slots or {})
    for row in kept:
        try:
            guid = int(row["item_guid"])
            holder = str(row["holder"]).strip()
            item_class = int(row["item_class"])
            item = disposition.Item(
                name=str(row["name"]),
                quality=int(row["quality"]),
                known=True,
                # A recipe's template bonding is read the same way the gear
                # half reads it, through the INSTANCE flag, because a recipe
                # that has been used is soulbound while its template is not.
                binding=item_binding(row) or disposition.BIND_ON_PICKUP,
                quest_item=item_class == 12,
                item_class=item_class,
                bag_family=int(row.get("bag_family", 0) or 0),
                required_skill=int(row.get("required_skill", 0) or 0),
                sell_price=int(row["sell_price"]),
            )
            entry = int(row.get("entry", 0) or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if guid <= 0 or not holder:
            continue
        options = learner_options.get(guid, ())
        if options and free_slots is not None:
            learner = next(
                (
                    candidate
                    for candidate in options
                    if candidate in remaining and int(remaining[candidate]) > 0
                ),
                options[0],
            )
        else:
            learner = options[0] if options else disposition.LEARNER_UNASKED
        if learner == holder:
            continue
        verdict = disposition.decide(
            item,
            family,
            available=disposition.EXECUTABLE_TODAY,
            learner=learner,
        )
        if verdict.route != disposition.GIVE:
            continue
        # SOULBOUND IS REFUSED HERE AND AGAIN BY THE WORLD. DoGuild and
        # DoTrade both refuse a bound item on their own side, and so does
        # this, because a row that can only ever be refused is a row that
        # should not have been written - the same discipline the gear half
        # keeps by leaning on `gear.is_upgrade_for`.
        if item.binding == disposition.BIND_ON_PICKUP:
            continue
        grants.append(
            gear.Grant(
                holder=holder,
                taker=learner,
                entry=entry,
                name=item.name,
                guid=guid,
                reason=verdict.why,
                said=f"{holder} trade {learner} {item.name}.",
            )
        )
        if free_slots is not None and learner in remaining:
            remaining[learner] = max(0, int(remaining[learner]) - 1)
    return gear.deliverable(
        grants,
        position_rows=position_rows,
        free_slots=free_slots,
    )


# ---------------------------------------------------------------------------
# WHAT JEV'S SHADOW PASS READS OFF GEAR (#95)
#
# jev_items asks Jev the questions the gear passes answer, and records both
# answers. It needs the same Holdings and CharacterStates, and gear.py's own
# reasons, so it reads them HERE: this module stays the one place a world row
# becomes a Holding, and jev_items never grows a second opinion on gear.
# Its CharacterStates come from `family_characters` above, the one builder
# family_fits reads too, party roles included (#174).

WEAPON_CLASS = gear.ITEM_CLASS_WEAPON


def carried_holdings(gear_rows) -> list:
    """gear.Holding per carried piece, as family_fits reads them."""
    return gear.holdings_from_rows(gear_rows)


def can_wear(holding, character) -> bool:
    """Class mask, armour training and required level: gear.py's rules for
    whether a character can put a piece on at all, better or not."""
    return bool(
        gear.usable_by_class(holding, character.class_id)
        and gear.wearable_armor(holding, character)
        and int(character.level) >= int(holding.required_level)
    )


def wear_reason(holding, character) -> tuple:
    """gear.py's (yes, why) for this character: `would_wear` for the holder,
    who needs no hand-off, and `is_upgrade_for` for anybody else."""
    if character.name == holding.holder:
        return gear.would_wear(holding, character)
    return gear.is_upgrade_for(holding, character)


# ---------------------------------------------------------------------------
# A SALE THE ENCHANTER CAN BREAK DOWN INSTEAD (#2411, #1978). Both family
# enchanters stood at Enchanting 1 on 2026-11-13 with no dust at all, while
# the sale paths walked disenchantable greens to vendors every day. Every
# Enchanting rung (craft.RECIPES) eats dust, essence or shards, and only
# disenchanting makes them. So a stack a sale path has already chosen to let go
# is offered to the enchanter first:
#
#   the holder IS an enchanter whose skill reaches the item  -> disenchant it
#   a bind-on-equip item another family member can break down -> give it to
#     that enchanter (the next pass, its holder, disenchants it)
#   anything else (soulbound off the enchanter, skill too low,
#     not gear, wrong quality, no DisenchantID)               -> the sale stands
#
# It runs AFTER `_epic_blocks` and the keep marks in the bridge, so it never
# widens what may leave the guild: it only changes where a stack that is
# already leaving goes. The core's own CheckCast gate is copied exactly
# (Spell::CheckItems, SPELL_EFFECT_DISENCHANT): weapon or armour, quality
# uncommon to epic, a DisenchantID, and RequiredDisenchantSkill at or below the
# caster's Enchanting, where -1 means it can never be broken down.
DISENCHANT = "disenchant"
GIVE_TO_ENCHANTER = "give"
DISENCHANT_CLASSES = frozenset({2, 4})  # weapon, armour
DISENCHANT_QUALITIES = frozenset({2, 3, 4})  # uncommon, rare, epic


@dataclass(frozen=True)
class DisenchantFacts:
    """What the core reads about one item before it lets anyone disenchant it.

    `soulbound` is item_instance.flags bit 1. Every field is required: an
    unread item is not routed and its sale stands.
    """

    item_class: int
    quality: int
    disenchant_id: int
    required_skill: int
    soulbound: bool


def disenchantable(facts: DisenchantFacts, skill: int) -> bool:
    """Would the core let a caster at Enchanting `skill` break this down?"""
    return (
        facts.item_class in DISENCHANT_CLASSES
        and facts.quality in DISENCHANT_QUALITIES
        and facts.disenchant_id > 0
        and 0 <= facts.required_skill <= int(skill or 0)
    )


def disenchant_route(holder: str, facts, enchanters: dict):
    """(kind, enchanter) for a stack a sale path chose, or None to sell it.

    `enchanters` is {name: Enchanting skill} for the enchanters in the
    holder's own family; the holder is one of them when it is an enchanter.
    `facts` None (unread) keeps the sale. The highest skill wins a give, and a
    name breaks a tie, so the answer never depends on dict order.
    """
    if facts is None:
        return None
    if disenchantable(facts, enchanters.get(holder, 0)):
        return DISENCHANT, holder
    if facts.soulbound:
        return None
    able = sorted(
        (
            name
            for name, skill in enchanters.items()
            if name != holder and disenchantable(facts, skill)
        ),
        key=lambda name: (-int(enchanters[name]), name),
    )
    return (GIVE_TO_ENCHANTER, able[0]) if able else None


def disenchant_arrivals(gifts, carried_by: dict) -> tuple:
    """(enchanter, item guid) for each routed gift that has actually landed.

    `gifts` is (enchanter, command) pairs from this route's give rows, whose
    command is exactly `guid:N`; `carried_by` maps an item guid to the member
    carrying it now. A gift still in transit, refused for full bags, or moved
    on to somebody else is not an arrival, so no named disenchant is written
    for it and none can time out waiting for an item that is not there
    (#2411). Repeat rows name an item once, in gift order.
    """
    out = []
    seen = set()
    for enchanter, command in gifts:
        text = str(command or "")
        if not enchanter or not text.startswith("guid:"):
            continue
        digits = text[len("guid:") :]
        if not digits.isdigit():
            continue
        guid = int(digits)
        if guid <= 0 or guid in seen or carried_by.get(guid) != enchanter:
            continue
        seen.add(guid)
        out.append((str(enchanter), guid))
    return tuple(out)


# Sell-first thresholds for families at the bag floor near a vendor (#2571).
SELL_FIRST_MIN_SALES = 3
NEARBY_VENDOR_SELL_YARDS = 150.0
SELL_FIRST_WINDOW_SECONDS = CAMPAIGN_RESUME_CEILING_SECONDS
SELL_FIRST_COOLDOWN_SECONDS = 2 * 3600.0


@dataclass(frozen=True)
class SellFirstState:
    """Bounded window and cooldown for a family's sell-first yield (#2571)."""

    started: float = 0.0
    cooldown_until: float = 0.0


def sell_first_allow(state: SellFirstState, now: float) -> tuple[bool, SellFirstState]:
    """Whether sell-first may yield a bank/guild-bank/mail walk at `now` (#2571).

    Ends 45 minutes after it began (`SELL_FIRST_WINDOW_SECONDS`) and enters a
    2-hour cooldown (`SELL_FIRST_COOLDOWN_SECONDS`) unless a sale lands first.
    """
    if state.cooldown_until and now < state.cooldown_until:
        return False, state
    if state.started <= 0.0:
        return True, SellFirstState(started=now)
    if now - state.started >= SELL_FIRST_WINDOW_SECONDS:
        return False, SellFirstState(cooldown_until=now + SELL_FIRST_COOLDOWN_SECONDS)
    return True, state


def sell_first_on_empty_visit(state: SellFirstState, now: float) -> SellFirstState:
    """End an active sell-first yield when a vendor visit passes with no gain."""
    if state.started <= 0.0:
        return state
    return SellFirstState(cooldown_until=now + SELL_FIRST_COOLDOWN_SECONDS)


def sell_first_on_sale(state: SellFirstState) -> SellFirstState:
    """Clear the sell-first window and cooldown once a sale lands."""
    return SellFirstState()


def sell_aim_protected(
    current_aim: str, *, held_at_stone: bool = False, raid_door: bool = False
) -> bool:
    """Whether a member's current travel aim must never be overwritten to sell."""
    if held_at_stone or raid_door:
        return True
    low = str(current_aim or "").strip().lower()
    return "stay" in low or "stone" in low


def sell_first_blocks_walk(
    free_slots: dict,
    sellable: dict,
    vendor_yards: float | None,
    target_yards: float | None,
    *,
    floor: int = TOWN_RUN_FREE_SLOTS,
    min_sales: int = SELL_FIRST_MIN_SALES,
) -> bool:
    """Whether a family bank/guild-bank/mail walk yields to a nearer vendor (#2571).

    True while any member who can come is at or under `floor` and holds at
    least `min_sales` planned sales, a vendor of its side is known
    (`vendor_yards is not None`), and the walk target is farther than that
    vendor (`target_yards is None` or `target_yards > vendor_yards`).
    """
    if vendor_yards is None:
        return False
    if not any(
        free is not None
        and int(free) <= floor
        and int((sellable or {}).get(name) or 0) >= min_sales
        for name, free in (free_slots or {}).items()
    ):
        return False
    return target_yards is None or float(target_yards) > float(vendor_yards)
