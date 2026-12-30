"""A guild member with Apprentice Riding and no mount buys one (#779).

WHY THIS EXISTS. Read on the dev realm on 2026-10-10: 94 of the 97 members of
the two family guilds at level 20 or above had no Riding skill (762), and
nothing walked a member to a mount vendor. The riding walk
(guildjobs.riding_step, #810) buys the skill; this module is the other half.
Riding without a mount is a skill with nothing to ride.

THE CHOICE. A member at Apprentice Riding's level that holds Riding, knows no
mount, and whose purse covers the mount after what it keeps for its class
spells (purse.Order.held_before(purse.RIDING), the same reserve the riding walk
spends above) buys a mount and uses the item:
on 3.3.5 a mount item teaches its mount spell through the generic learning
spell 483 or 55884 (quadseven/mod-overseer's `use entry:` learn row), and the
item is gone after. A member already carrying an unused mount item uses it and
buys nothing.

WHICH SELLER (#2642). On this world every mount seller of a side sells to every
race of that side and asks no reputation, and a member's own race's seller may
stand across the water. So any of them on the member's map will do: the one it
stands beside, else its own race's, else the nearest. Of that seller's mounts it
takes the fastest its Riding and its gold allow, then the cheapest.

WHAT THE WORLD SAYS, AND WHAT IS WRITTEN DOWN HERE. The prices, the items and
the skill rank each item needs are read from the world at run time (npc_vendor
and item_template; bridge._MOUNT_STOCK_SQL), never written here. What is
written here is which creature is each race's mount vendor (MOUNT_VENDORS),
checked against AzerothCore's own creature_template and npc_vendor data:
every one sells its race's riding mounts and nothing else.

WHO IS LEFT OUT, AND WHY. A paladin or a warlock (CLASS_MOUNT_CLASSES) learns
its mount from its own class trainer at 20, a class spell the purchase order
already saves for; it does not walk to a race's vendor.

NATURAL ONLY. Nothing here grants anything: the member pays the vendor with
its own gold, and only gold above its class spell reserve.

PURE MODULE: facts in, a Decision out. No MySQL, no clock.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import purse

ACTION = "mount"

# item_template.class and .subclass of a mount item (ITEM_CLASS_MISC,
# ITEM_SUBCLASS_MOUNT).
MOUNT_CLASS = 15
MOUNT_SUBCLASS = 5

# Race id -> the creature entry of that race's mount vendor. Checked against
# AzerothCore's creature_template and npc_vendor (2026-10-19).
# Gold sellers only: an honor seller's items carry the price 0, which `choose`
# would take for the cheapest.
MOUNT_VENDORS = {
    1: 384,  # Human: Katie Hunter, Elwynn Forest
    2: 3362,  # Orc: Ogunaro Wolfrunner, Orgrimmar
    3: 1261,  # Dwarf: Veron Amberstill, Dun Morogh
    4: 4730,  # Night Elf: Lelanai, Darnassus
    5: 4731,  # Undead: Zachariah Post, Tirisfal Glades
    6: 3685,  # Tauren: Harb Clawhoof, Mulgore
    7: 7955,  # Gnome: Milli Featherwhistle, Dun Morogh
    8: 7952,  # Troll: Zjolnir, Durotar
    10: 16264,  # Blood Elf: Winaestra, Eversong Woods
    11: 17584,  # Draenei: Torallius the Pack Handler, Azuremyst Isle
}

# Paladin and warlock: their mount is a class spell (Summon Warhorse, Summon
# Felsteed) from their own trainer.
CLASS_MOUNT_CLASSES = frozenset({2, 9})

# A seller this near sells without a walk. From middle to middle: the core's five
# yards start at the edge of both, and a purchase went through at 7.4. The module
# ends a walk to a point 5 yards off (attunestep.BESIDE_YARDS).
BESIDE_YARDS = 7.0

USE = "use"
BUY = "buy"

# The module's reason for a vendor buy the bags have no slot for
# (EQUIP_ERR_INVENTORY_FULL). Read live 2026-10-27 (#1593): every mount buy
# since the walk went live came back so, and the walk was aimed again.
BAGS_FULL_REASON = "bags cannot take the item"


@dataclass(frozen=True)
class Offer:
    """One mount a vendor sells, as the world reads it."""

    vendor: int
    entry: int
    price: int
    # item_template.RequiredSkillRank: the Riding value the item needs.
    rank: int
    map_id: int
    name: str = ""
    # item_template.AllowableRace and .RequiredReputationFaction, and where the
    # vendor stands. Unread (0, None), only the vendor's own race buys it.
    races: int = 0
    reputation: int = 0
    x: float | None = None
    y: float | None = None


@dataclass(frozen=True)
class Facts:
    """What the bridge read for one member: whether it knows a mount spell
    already, and the stock of the mount vendors (Offer rows)."""

    knows_mount: bool = False
    offers: tuple = ()


@dataclass(frozen=True)
class Decision:
    """`kind` is USE (the member carries the item), BUY (it buys the item from
    the vendor and uses it, `beside` when it stands there already) or ""
    (nothing now, `why` says why when it is worth saying)."""

    kind: str = ""
    offer: Offer | None = None
    why: str = ""
    beside: bool = False


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def offer_from_row(row) -> Offer:
    """An Offer from one bridge._MOUNT_STOCK_SQL row."""
    return Offer(
        _int(row.get("vendor")),
        _int(row.get("entry")),
        max(0, _int(row.get("price"))),
        _int(row.get("rank")),
        _int(row.get("map_id"), -1),
        str(row.get("name") or ""),
        races=_int(row.get("races")),
        reputation=_int(row.get("reputation")),
        x=_spot(row.get("x")),
        y=_spot(row.get("y")),
    )


def _spot(value) -> float | None:
    return None if value is None else float(value)


def wants_mount(level, class_id, riding_max) -> bool:
    """Is this member one whose mount comes from a race's vendor and that can
    ride one now: Apprentice Riding's level, Riding learned (its ceiling at
    Apprentice's or above), and not a paladin or a warlock."""
    return (
        _int(level) >= purse.APPRENTICE.level
        and _int(riding_max) >= purse.APPRENTICE.ceiling
        and _int(class_id) not in CLASS_MOUNT_CLASSES
    )


def may_buy(race, offer) -> bool:
    """Whether the world sells `offer` to a member of `race`: its own race's
    vendor always, another's when the item names the race and wants no
    reputation."""
    if offer.vendor == MOUNT_VENDORS.get(_int(race)):
        return True
    named = offer.races > 0 and offer.races & (1 << max(0, _int(race) - 1))
    return bool(named) and not offer.reputation


def _yards(offer, x, y) -> float:
    if None in (x, y, offer.x, offer.y):
        return math.inf
    return math.hypot(offer.x - float(x), offer.y - float(y))


def choose(race, riding_value, offers, gold, x=None, y=None) -> Offer | None:
    """The mount to buy out of `offers`: of the seller the member stands beside,
    else of its own race's, else of the nearest, the fastest that `gold` pays
    for, then the cheapest, then the lower entry. Without the gold for any, the
    cheapest. None when none of them sells it a mount it can ride."""
    usable = [
        o
        for o in offers
        if may_buy(race, o) and 0 < o.rank <= _int(riding_value) and o.entry > 0
    ]
    if not usable:
        return None
    own = MOUNT_VENDORS.get(_int(race))

    def turn(offer):
        yards = _yards(offer, x, y)
        return (yards > BESIDE_YARDS, offer.vendor != own, yards, offer.vendor)

    seller = min(usable, key=turn).vendor
    stock = [o for o in usable if o.vendor == seller]
    paid = [o for o in stock if o.price <= gold]
    if paid:
        return min(paid, key=lambda o: (-o.rank, o.price, o.entry))
    return min(stock, key=lambda o: (o.price, o.entry))


def _carried_mount(carried, offers, riding_value) -> Offer | None:
    """The mount item the member carries and can use, None when none. An item
    the stock does not list still counts (a gift or a drop); its rank is
    unknown, so the module's learn row is left to judge it."""
    by_entry = {o.entry: o for o in offers}
    for entry, item_class, subclass in carried:
        if _int(item_class) != MOUNT_CLASS or _int(subclass) != MOUNT_SUBCLASS:
            continue
        held = by_entry.get(_int(entry)) or Offer(0, _int(entry), 0, 0, -1)
        if held.rank <= _int(riding_value):
            return held
    return None


def _no_offer(name, race, riding_value) -> Decision:
    """Why the race's vendor has nothing for the member."""
    if _int(race) not in MOUNT_VENDORS:
        return Decision(why="no mount vendor is known for %s's race" % name)
    return Decision(
        why="%s's mount vendor sells nothing its Riding %d can ride"
        % (name, _int(riding_value))
    )


def decide(
    name,
    level,
    class_id,
    race,
    riding,
    money,
    reserve,
    map_id,
    carried,
    facts,
    x=None,
    y=None,
) -> Decision:
    """The member's mount decision.

    `riding` is its Riding skill as (value, max); `reserve` the copper kept
    ahead of riding in its purchase order (its class spells); `carried` the
    (entry, item class, subclass) of what it carries; `facts` a Facts; `x` and
    `y` where it stands on `map_id`.
    """
    value, ceiling = (tuple(riding) + (0, 0))[:2]
    if facts is None or facts.knows_mount:
        return Decision()
    if not wants_mount(level, class_id, ceiling):
        return Decision()
    offers = tuple(facts.offers)
    held = _carried_mount(carried, offers, value)
    if held is not None:
        return Decision(USE, held)
    gold = _int(money) - max(0, _int(reserve))
    here = [o for o in offers if map_id is not None and o.map_id == _int(map_id)]
    near = choose(race, value, here, gold, x, y)
    offer = near or choose(race, value, offers, gold)
    if offer is None:
        return _no_offer(name, race, value)
    if gold < offer.price:
        return Decision(
            offer=offer,
            why="%s saves for a mount (%s, after %s kept for its class spells; "
            "it holds %s)"
            % (
                name,
                purse.money(offer.price),
                purse.money(reserve),
                purse.money(money),
            ),
        )
    if near is None:
        return Decision(
            offer=offer,
            why="%s can buy a mount for %s and every mount vendor of its side "
            "stands on another map" % (name, purse.money(offer.price)),
        )
    return Decision(BUY, offer, beside=_yards(offer, x, y) <= BESIDE_YARDS)
