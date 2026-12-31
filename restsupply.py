"""Food and drink a guild member buys with its own gold, so it rests between
fights (2026-10-10).

WHY THIS EXISTS. Read on the dev realm on 2026-10-10 at 01:00 America/New_York:
Femur, a level 14 Bonkers priest in Silverpine Forest, had been level 14 for 117
hours and died 57 times in 24 hours, most of them to bears of levels 11 to 13.
His bags held no food and no drink. mod-playerbots rests a bot by its EatAction
and DrinkAction, and without the `food` cheat (the realm's BotCheats is empty,
and the alt maintenance that hands out food is off) both use only food and
drink the bot carries. A bot with none never sits down: it rises from its corpse
at half health and mana and pulls the next bear. 119 of the two guilds' 142
members carried no food or drink at all.

WHAT A PLAYER DOES. Buys a stack of the best food and water its level may use
at the inn or the food vendor, with its own gold, and eats and drinks between
pulls. This is that errand for one guild member: when it carries fewer than
LOW_UNITS of food, or of drink for a class that drinks, it walks to a friendly
vendor in reach, sells its junk there, and buys food and drink for the next
stretch (up to FOOD_STACKS and DRINK_STACKS stacks, as the free bag slots
allow), spending at most half of its purse and the junk's price. Nothing is granted: the gold is
the member's own and the vendor is the world's.

WHICH VENDOR AND WHICH TIER (`plan`). The vendor that sells the most of what
the member wants, then the nearest. At that vendor, for each kind, the highest
tier whose required level the member has and of which its budget buys at least
MIN_UNITS, up to a STACK. A kind's budget is the half share split evenly over
the kinds wanted. A buy row counts purchases of the item's BuyCount, as the
module's `buy` grammar does, and its ceiling is the whole price.

PURE MODULE: facts in, buys out. No MySQL, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass

import raidroles
import raidteams

# The step's action word, in the command log's source (guildjobs.source_for).
ACTION = "supply"

# The game's own classification: item_template.spellcategory_1 is 11 for what
# is eaten and 59 for what is drunk (towntrip.CONSUMABLE_CATEGORY_*), the two
# numbers mod-playerbots' EatAction and DrinkAction look for.
FOOD_CATEGORY = 11
DRINK_CATEGORY = 59
KIND_WORDS = {FOOD_CATEGORY: "food", DRINK_CATEGORY: "drink"}

# The classes whose resource is mana: priest, mage, paladin, druid, shaman,
# hunter, warlock (towntrip.MANA_CLASSES, by class id). Only they drink.
MANA_CLASS_IDS = frozenset({2, 3, 5, 7, 8, 9, 11})

# A member carrying fewer units than this of a kind wants that kind.
LOW_UNITS = 5
# A raid seat at the raid's level that drinks wants its water before it is dry
# (#2571): a raid stands still until its slowest drinker is full again, and one
# boss takes most of a stack from a healer. A healer is short under two stacks,
# every other seat that drinks under one.
RAID_LEVEL = 60
RAID_LOW_DRINK = 20
RAID_HEALER_LOW_DRINK = 40
RAID_SEATS = frozenset(raidteams.seat_names())
# Never a trip for fewer than this many units of a kind, and never more than a
# stack (one bag slot).
MIN_UNITS = 5
STACK = 20
# At most this share of the purse and the junk's price goes on food and drink.
PURSE_SHARE = (1, 2)

# HOW MANY STACKS A TRIP BUYS (ticket 2621). Read on the dev realm on
# 2026-11-15: 213 supply buys were applied in 24 hours and 36 of the 38 seats
# that bought were empty again, because one stack of 20 is gone in a handful of
# pulls for a seat that fights alone. A wild bot carries two stacks of each
# kind, so a trip aims for two, and three of drink for the classes that cast
# the most (priest, mage), as far as the free bag slots, the half share of the
# purse and the vendor's stock allow. A seat that cannot afford more, or whose
# bags are unread, buys the one stack it always bought.
FOOD_STACKS = 2
DRINK_STACKS = 2
CASTER_DRINK_STACKS = 3
CASTER_CLASS_IDS = frozenset({5, 8})  # priest, mage

# New supply steps one guild starts in one pass.
STEPS_PER_GUILD = 6


@dataclass(frozen=True)
class Buy:
    """One purchase: `count` lots of `entry` at `vendor`, `units` items in all,
    for at most `ceiling` copper."""

    vendor: int
    vendor_name: str
    entry: int
    name: str
    category: int
    count: int
    units: int
    ceiling: int

    @property
    def command(self) -> str:
        """The kind='buy' row the module's DoBuy reads."""
        return "entry:%d count:%d max:%d" % (self.entry, self.count, self.ceiling)


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def drink_target(class_id) -> int:
    """Drink units wanted for `class_id`, or 0 for non-mana classes."""
    cid = _int(class_id)
    if cid not in MANA_CLASS_IDS:
        return 0
    stacks = CASTER_DRINK_STACKS if cid in CASTER_CLASS_IDS else DRINK_STACKS
    return stacks * STACK


def raid_drinker(member) -> bool:
    """Whether the member holds an approved raid seat, has the raid's level and
    is of a class that drinks."""
    return (
        member.name in RAID_SEATS
        and _int(member.level) >= RAID_LEVEL
        and _int(member.class_id) in MANA_CLASS_IDS
    )


def low_drink(member) -> int:
    """The units of drink under which the member wants more."""
    if not raid_drinker(member):
        return LOW_UNITS
    tree = getattr(member, "tree", "")
    if raidroles.fits_seat(member.class_id, tree, raidroles.SEAT_HEALER):
        return RAID_HEALER_LOW_DRINK
    return RAID_LOW_DRINK


def wanted(member) -> tuple:
    """The categories this member is short of, drink first for a class that
    drinks; () while its bags are unread."""
    food = getattr(member, "food", None)
    drink = getattr(member, "drink", None)
    out = []
    if _int(member.class_id) in MANA_CLASS_IDS and drink is not None:
        if int(drink) < low_drink(member):
            out.append(DRINK_CATEGORY)
    if food is not None and int(food) < LOW_UNITS:
        out.append(FOOD_CATEGORY)
    return tuple(out)


def empty(member) -> bool:
    """Whether the member carries nothing to eat, or (a class that drinks)
    nothing to drink: the one case its food comes ahead of its purchase order
    (purse.py). Unread bags are not empty."""
    food = getattr(member, "food", None)
    drink = getattr(member, "drink", None)
    if food is not None and int(food) <= 0:
        return True
    return (
        _int(member.class_id) in MANA_CLASS_IDS
        and drink is not None
        and int(drink) <= 0
    )


def budget(member, junk) -> int:
    """Copper the member spends on food and drink: PURSE_SHARE of its purse and
    of what its junk sells for at the same counter."""
    numerator, denominator = PURSE_SHARE
    total = max(0, _int(member.money)) + max(0, _int(junk))
    return total * numerator // denominator


def targets(member, kinds) -> dict:
    """The stacks of each wanted kind a trip aims for. A raid seat that still
    carries a few drinks buys only the stacks it lacks, at least one."""
    drink = (
        CASTER_DRINK_STACKS
        if _int(member.class_id) in CASTER_CLASS_IDS
        else DRINK_STACKS
    )
    have = _int(getattr(member, "drink", None))
    if raid_drinker(member) and have >= LOW_UNITS:
        drink = max(1, drink - -(-have // STACK))
    aims = {DRINK_CATEGORY: drink, FOOD_CATEGORY: FOOD_STACKS}
    return {k: aims[k] for k in kinds}


def allot(member, kinds, room) -> dict:
    """The stacks of each wanted kind that fit `room` bag slots: one for each
    kind first, then the second of each, so a small room is shared and never
    taken whole by drink. Unread room (None) is one stack of each kind."""
    if room is None:
        return {k: 1 for k in kinds}
    aims = targets(member, kinds)
    order = [
        k for i in range(max(aims.values(), default=0)) for k in kinds if i < aims[k]
    ]
    taken = order[: max(0, _int(room))]
    return {k: taken.count(k) for k in kinds if k in taken}


def _pick(level, rows, category, copper, stacks=1):
    """The Buys of one kind from one vendor's `rows` for `copper`, at most
    `stacks` of them, one row per stack; () when not even the minimum buys."""
    fits = [
        r
        for r in rows
        if _int(r.get("category")) == category
        and _int(r.get("required_level")) <= int(level)
        and _int(r.get("price")) > 0
        and _int(r.get("buy_count"), 1) > 0
    ]
    fits.sort(key=lambda r: (-_int(r.get("required_level")), _int(r.get("price"))))
    for r in fits:
        price, lot = _int(r.get("price")), _int(r.get("buy_count"), 1)
        per_stack = max(1, STACK // lot)
        lots = min(copper // price, per_stack * max(1, stacks))
        if lots * lot < MIN_UNITS:
            continue
        out = []
        while lots > 0 and len(out) < max(1, stacks):
            here = min(lots, per_stack)
            lots -= here
            if out and here * lot < MIN_UNITS:
                break
            out.append(
                Buy(
                    vendor=_int(r.get("vendor")),
                    vendor_name=str(r.get("vendor_name") or ""),
                    entry=_int(r.get("entry")),
                    name=str(r.get("item_name") or ""),
                    category=category,
                    count=here,
                    units=here * lot,
                    ceiling=here * price,
                )
            )
        return tuple(out)
    return ()


def _interleave(picked, room) -> tuple:
    """The Buys of every kind in stack order: the first stack of each kind,
    then the second of each, cut to `room` slots when it is known, so a room
    that runs out takes the later stacks and never a whole kind."""
    longest = max((len(p) for p in picked), default=0)
    buys = tuple(p[i] for i in range(longest) for p in picked if i < len(p))
    return buys if room is None else buys[: max(0, _int(room))]


def _at_vendor(member, stock, kinds, each, shares, room):
    """(kinds met, buys) at one vendor's `stock`."""
    picked = [_pick(member.level, stock, k, each, shares.get(k, 1)) for k in kinds]
    return sum(1 for p in picked if p), _interleave(picked, room)


def plan(member, rows, junk=0, room=None) -> tuple:
    """(buys, why not) for one member: the Buys at one vendor in reach, or ()
    and the reason when nothing is bought. `rows` are the friendly vendors'
    food and drink in reach (bridge._SUPPLY_VENDOR_SQL); `junk` the copper its
    junk sells for at the counter. `room` is the bag slots the buys may fill
    (None when the bags are unread: one stack of each kind)."""
    kinds = wanted(member)
    if not kinds:
        return (), ""
    words = " and ".join(KIND_WORDS[k] for k in kinds)
    if not rows:
        return (), "no vendor in reach sells %s %s" % (member.name, words)
    each = budget(member, junk) // len(kinds)
    shares = allot(member, kinds, room)
    vendors = {}
    for r in rows:
        vendors.setdefault(_int(r.get("vendor")), []).append(r)
    best = None
    for vendor, stock in vendors.items():
        met, buys = _at_vendor(member, stock, kinds, each, shares, room)
        if not met:
            continue
        yards = min(float(r.get("yards") or 0.0) for r in stock)
        key = (-met, yards, vendor)
        if best is None or key < best[0]:
            best = (key, buys)
    if best is None:
        return (
            (),
            "%s cannot afford %d of the %s a vendor in reach sells (%d copper)"
            % (member.name, MIN_UNITS, words, budget(member, junk)),
        )
    return best[1], ""


def said(member, buys) -> str:
    """The sentence the pass logs for a supply walk."""
    kinds = "food and drink"
    if len({b.category for b in buys}) == 1:
        kinds = KIND_WORDS[buys[0].category]
    units = {}
    for b in buys:
        units[b.entry] = (b.name, units.get(b.entry, (b.name, 0))[1] + b.units)
    return (
        "%s walks to %s to buy %s with its own gold, so it rests between fights: %s"
        % (
            member.name,
            buys[0].vendor_name or "a vendor",
            kinds,
            ", ".join(
                "%d %s" % (n, name or "item %d" % entry)
                for entry, (name, n) in units.items()
            ),
        )
    )
