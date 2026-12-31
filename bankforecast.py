"""What the guild really needs in its bank, and what it can let go.

WHAT WAS ASKED FOR. The operator, 2026-10-10: the guild keeps "so much
linen". Once members have levelled their trades past a material the guild
does not need it, and it can go on the auction house for players who are
new. There must be a banking model that knows what the guild as a whole
needs for its goals.

WHAT THE REALM SAID (dev, read-only, 2026-10-10). Cave's one tab held 98 of
98 slots, 14 of them Linen Cloth (280), all deposited by one tailor between
2026-09-27 and 2026-09-29 after its own trade had climbed past linen. The
keeper rule (bank.storage_reason) stores any tradable material a family trade
claims and has no ceiling, and nothing has ever left a guild bank tab: the
module has no item verb that takes from one. Since 2026-10-06 the full tab
has sent every new keeper to the holder's personal bank instead. Measured
against that, the guild's crew ate 201 Linen Cloth in Linen Bandage casts in
seven days, and Cave's members held another 1,115 in their bags, banks and
post: the vault's linen was past anything the guild would eat in a fortnight.

THE MODEL, ONE MATERIAL AT A TIME.

  need     what the guild eats over HORIZON_DAYS: the crew's measured pace
           (`cast` rows over the last PACE_DAYS) times the horizon, plus what
           each family member's current rung still eats (the family crafts
           through its craft errand, which writes no rows to measure).
  ladder   the most every member can still eat: each trade's rungs
           (craft.RECIPES, reagents from craft_rhythm) from its skill to the
           ceiling its level can buy (guildjobs.RANKS). Need is never above it.
  target   need, plus SAFETY_STACKS full stacks while the ladder is not done.
           A ladder every member has climbed past has a target of nothing.
  surplus  what the guild holds past the target, counting the members' own
           stock first, because a material is eaten from the bags.

A gathered material is replenished as members play (cloth drops from every
humanoid), so the bank keeps the horizon's need and not the whole ladder's.

THE OTHER KINDS. A recipe is kept once for each member whose trade can reach
its rank at its level; past that it is surplus. A gem is surplus while nobody
cuts gems. A trade good no rung eats keeps SAFETY_STACKS stacks while somebody
works a trade that uses it (guildshare.FEEDS), and is surplus past them and
otherwise. A gem with a cutter keeps the same. Raid supplies and their
reagents (bankpolicy) are never sold. A grey item is junk. Anything else is
not judged here and is kept.

WHERE SURPLUS GOES, IN ORDER: into the hands of a member whose current rung
needs it and whose bags are short; else the auction house, at a fair price
read from the house's own history, when it beats the vendor by
disposition.AUCTION_BEATS_VENDOR_BY; else a vendor. A surplus item with no
price history and no vendor price is kept, because a guess is not a price.

WHAT IT CHANGES TODAY. The keeper rule sends the vault nothing the guild
already holds past its target (the holder's own bank takes it, as before),
and clearance lists or sells a carried material past the target at the fair
price. The vault's stacks to list leave it by a member's own hand
(`plan_withdrawals`): a member whose rank may withdraw from the tab stands at
the vault and takes the stack into an empty bag slot through mod-overseer's
`bank withdraw-item`, the core's own withdraw with its rank rights and daily
allowance, and clearance lists it from the bags at the fair price. A vendor stack
leaves the same way for a sale from the bags, and a give is taken by the member
it is for (`plan_surplus_withdrawals`).

NATURAL ONLY. Nothing here creates or grants anything. A member lists its own
stack, posts it to a guildmate, or sells it to a vendor: what a player does.

PURE MODULE apart from `read`, which runs SELECTs on a cursor it is handed.
"""

from __future__ import annotations

import math
import os
import statistics
from dataclasses import dataclass, field, replace

import armory
import bag_pressure
import bankpolicy
import boundgear
import craft
import craft_rhythm
import disposition
import dungeonquests
import guildbank
import guildjobs
import guildshare
import itemplan
import lockbox
import raidsupply
import raidteams

# How far ahead the bank keeps. Two weeks of measured eating: long enough to
# ride out a day the crew is away, short enough that a trade the guild has
# climbed past stops holding slots.
HORIZON_DAYS = 14
# The window the crew's pace is measured over.
PACE_DAYS = 7
# Full stacks kept above the need while somebody still climbs on it.
SAFETY_STACKS = 1
# Casts per skill point on a rung. A rung is chosen while it is orange or
# yellow, and a yellow cast misses a point now and then: five casts for four
# points is a judgement, named so it can be argued with.
CASTS_PER_POINT = (5, 4)
# An ask that expired did not sell, so it was too high: a fair price from
# asks alone is this fraction of their median.
EXPIRED_ASK = (3, 4)
# The classic ceilings by level when a trade has no measured rank table:
# Apprentice 75, Journeyman 150 at 10, Expert 225 at 20, Artisan 300 at 35.
LEVEL_CEILINGS = ((35, 300), (20, 225), (10, 150), (0, 75))

ITEM_CLASS_CONSUMABLE = 0
ITEM_CLASS_WEAPON = 2
ITEM_CLASS_GEM = 3
ITEM_CLASS_ARMOR = 4
ITEM_CLASS_TRADE_GOODS = 7
ITEM_CLASS_RECIPE = 9
POOR = 0
COMMON = 1
UNCOMMON = 2
QUEST_BONDING = 4
FISHING_POLE_SUBCLASS = 20
_UNBOUND_GEAR_BONDINGS = frozenset({0, 2, 3})
_SOULBOUND_FLAG = 0x1

CONSUMABLE_SCROLL = 4
CONSUMABLE_ENHANCEMENT = 6
# Crafted Leatherworking skill-up armor kits from craft.py (Light 2304,
# Heavy 4265, Thick 8173). Restricting subclass 6 to these keeps raid weapon
# oils and sharpening stones untouched.
SURPLUS_ARMOR_KITS = frozenset({2304, 4265, 8173})
RAID_GEAR_ENTRIES = frozenset(g.entry for g in raidsupply.FIRE_GEAR)

JEWELCRAFTING = guildshare.SKILL_LINES["jewelcrafting"]

# What a holding is, which is also the word the line shows.
NOW = "needed now"
LATER = "needed later"
RAID = "raid reserve"
SURPLUS = "surplus"
JUNK = "junk"
UNJUDGED = "not judged"

# What happens to a stack.
KEEP = "keep"
GIVE = "give"
SELL = "sell"
VENDOR = "vendor"

# What each action is called on a line, in the order a line names them.
ACTION_WORDS = ((KEEP, "keep"), (GIVE, "give"), (SELL, "list"), (VENDOR, "vendor"))

RAID_ENTRIES = frozenset(bankpolicy.RAID_REAGENTS) | frozenset(
    bankpolicy.RAID_CONSUMABLES
)


@dataclass(frozen=True)
class Member:
    """One guild member: level, skill line id -> value, known recipe spells,
    and whether it is family."""

    name: str
    level: int
    skills: dict = field(default_factory=dict)
    family: bool = False
    spells: frozenset = frozenset()
    class_id: int = 0

    def skill(self, skill_id) -> int:
        try:
            return int((self.skills or {}).get(int(skill_id), 0) or 0)
        except (TypeError, ValueError):
            return 0

    def knows(self, spell_id) -> bool:
        try:
            sid = int(spell_id or 0)
        except (TypeError, ValueError):
            return False
        return sid > 0 and sid in (self.spells or ())


@dataclass(frozen=True)
class Item:
    """An item template, as the vault and the forecast read it."""

    entry: int
    name: str
    item_class: int = ITEM_CLASS_TRADE_GOODS
    subclass: int = 0
    quality: int = 1
    max_stack: int = 1
    sell_price: int = 0
    required_skill: int = 0
    required_rank: int = 0
    spell_id: int = 0
    required_reputation: int = 0
    start_quest: int = 0
    bonding: int = 0
    lock_id: int = 0
    allowable_class: int = -1
    required_level: int = 0
    fire_res: int = 0
    inventory_type: int = 0
    required_spell: int = 0


@dataclass(frozen=True)
class Stack:
    """One stack in the guild bank."""

    guid: int
    entry: int
    count: int
    tab: int = 0
    random_property_id: int | None = 0


@dataclass
class Need:
    """What the guild eats of one material."""

    entry: int
    rungs: int = 0  # units the family's current rungs still eat
    ladder: int = 0  # the most every member can still eat
    pace: float = 0.0  # units a day, measured
    casts: int = 0  # the casts the pace was measured from
    # member -> units its current rung eats, for the hand-off.
    by_member: dict = field(default_factory=dict)

    @property
    def horizon(self) -> int:
        """Units eaten over the horizon, never above the ladder."""
        eaten = math.ceil(self.pace * HORIZON_DAYS) + self.rungs
        return min(self.ladder, eaten)


@dataclass(frozen=True)
class Decision:
    """What happens to one vault stack, and why."""

    stack: Stack
    item: str
    action: str  # KEEP, GIVE, SELL or VENDOR
    kind: str  # NOW, LATER, RAID, SURPLUS, JUNK or UNJUDGED
    why: str
    taker: str = ""
    price: int = 0  # copper per unit, for SELL
    # What this decision adds to the item's judgement: the price, the vendor
    # comparison, or the member's shortfall.
    note: str = ""
    # What a vendor pays for the whole stack, and the stack's class and
    # quality: the facts the vault's vendor withdrawal gates on (#2602).
    worth: int = 0
    item_class: int = -1
    quality: int = 0
    lock_id: int = 0
    class_book: bool = False
    surplus_green_gear: bool = False

    @property
    def line(self) -> str:
        if self.action == SELL:
            what = "list %d at %s each" % (self.stack.count, money(self.price))
        elif self.action == GIVE:
            what = "give %d to %s" % (self.stack.count, self.taker)
        else:
            what = "%s %d" % (self.action, self.stack.count)
        return "%s: %s (%s) - %s%s" % (
            self.item,
            what,
            self.kind,
            self.why,
            "; " + self.note if self.note else "",
        )


@dataclass(frozen=True)
class Line:
    """One item's forecast: what the vault holds, what the guild needs."""

    entry: int
    item: str
    vault: int
    stacks: int
    held: int  # guild-wide, vault included
    target: int
    kind: str
    why: str
    decisions: tuple = ()

    def count(self, action) -> int:
        return sum(1 for d in self.decisions if d.action == action)

    @property
    def summary(self) -> str:
        """`Linen Cloth: 14 stack(s) (280) in the vault, 1395 guild-wide, need
        777; list 14 at 5s 46c each - <why>`: one line per item, every
        decision on it named."""
        if not self.stacks:
            return (
                "%s: none in the vault, %d guild-wide, need %s; members hold %d past it - %s"
                % (
                    self.item,
                    self.held,
                    _need_words(self.target),
                    max(0, self.held - self.target),
                    self.why,
                )
            )
        parts = []
        notes = []
        for action, word in ACTION_WORDS:
            chosen = [d for d in self.decisions if d.action == action]
            if not chosen:
                continue
            if action == SELL:
                parts.append(
                    "list %d at %s each" % (len(chosen), money(chosen[0].price))
                )
            elif action == GIVE:
                takers = sorted({d.taker for d in chosen})
                parts.append("give %d to %s" % (len(chosen), ", ".join(takers)))
            else:
                parts.append("%s %d" % (word, len(chosen)))
            if action != KEEP and chosen[0].note:
                notes.append(chosen[0].note)
        return (
            "%s: %d stack(s) (%d) in the vault, %d guild-wide, need %s; %s - %s%s"
            % (
                self.item,
                self.stacks,
                self.vault,
                self.held,
                _need_words(self.target),
                ", ".join(parts),
                self.why,
                "".join("; " + n for n in notes),
            )
        )


@dataclass(frozen=True)
class Forecast:
    """The vault's lines, and what every other pass reads from them."""

    lines: tuple = ()
    # entry -> why, for every item the guild holds past its target: the
    # guild vault takes no more of it (bank._plan_deposits), and clearance
    # passes a carried stack to a short member, the house or a vendor.
    over_target: dict = field(default_factory=dict)
    # entry -> a fair copper price per unit, from the house's history.
    fair: dict = field(default_factory=dict)
    # entry -> the members whose current rung eats more of it than they carry.
    short: dict = field(default_factory=dict)
    # entry -> {member: units it may give up past its own rung}, for a
    # material past the target (clearance.material_surplus). Together no more
    # than the members hold past the target: see _release.
    release: dict = field(default_factory=dict)
    # The guild's name, for the headline.
    guild: str = ""
    # Every entry the forecast judged: the vault's, the ladders' and what the
    # guild's members carry (read). Empty when the forecast is unread.
    judged: frozenset = frozenset()
    # entry -> units the guild holds fewer of than it will eat (a material a
    # rung eats now, held guild-wide below its target). The vault may hold none
    # of it, so it has no line; lowrung.py reads it to send a feeder.
    starved: dict = field(default_factory=dict)

    @property
    def reserved(self) -> frozenset | None:
        """The entries the guild keeps: judged and not past its target. A
        member never sells one of them at a vendor (vendorsale.py). None when
        the forecast is unread, which keeps every material."""
        if not self.judged:
            return None
        return frozenset(self.judged) - frozenset(self.over_target)

    def decisions(self) -> tuple:
        return tuple(d for line in self.lines for d in line.decisions)

    def headline(self, guild: str = "") -> str:
        """`Cave's vault holds 98 stack(s): 41 surplus, ...; keep 56, give 1,
        list 19, vendor 22`, named `guild`, else the forecast's own guild."""
        guild = guild or self.guild or "the guild"
        decisions = self.decisions()
        kinds: dict = {}
        for d in decisions:
            kinds[d.kind] = kinds.get(d.kind, 0) + 1
        actions = [
            "%s %d" % (word, n)
            for action, word in ACTION_WORDS
            for n in [sum(1 for d in decisions if d.action == action)]
            if n
        ]
        return "%s's vault holds %d stack(s): %s; %s" % (
            guild,
            len(decisions),
            ", ".join("%d %s" % (n, k) for k, n in sorted(kinds.items())) or "none",
            ", ".join(actions) or "nothing to do",
        )


def _need_words(units: int) -> str:
    return "nothing" if units <= 0 else "%d" % units


def money(copper: int) -> str:
    """`5s 47c`, `1g 2s`, `13c`."""
    copper = max(0, int(copper))
    gold, rest = divmod(copper, 10_000)
    silver, cop = divmod(rest, 100)
    parts = []
    if gold:
        parts.append("%dg" % gold)
    if silver:
        parts.append("%ds" % silver)
    if cop or not parts:
        parts.append("%dc" % cop)
    return " ".join(parts)


# ---------------------------------------------------------------------------
# WHAT A MEMBER EATS


def skill_ceiling(skill_id, level) -> int:
    """The highest skill a member at `level` can buy the rank for."""
    try:
        level = int(level)
    except (TypeError, ValueError):
        return 0
    ranks = guildjobs.RANKS.get(int(skill_id))
    if ranks:
        caps = [r.cap for r in ranks if r.level <= level]
        return max(caps) if caps else 0
    return next(cap for floor, cap in LEVEL_CEILINGS if level >= floor)


def _casts(points: int) -> int:
    num, den = CASTS_PER_POINT
    return -(-max(0, points) * num // den)


def _eats(spell: int) -> tuple:
    """(entry, units per cast) for everything one cast of `spell` eats, the
    rung's own earlier output, what that output was made of and the vendor
    reagents included."""
    out = [
        (int(r.entry), int(r.per_cast)) for r in craft_rhythm.GATHERED.get(spell, ())
    ]
    fed = craft_rhythm.BOLT_FED.get(spell)
    if fed is not None:
        weave, bolt = fed
        out.append((int(bolt.entry), int(bolt.per_cast)))
        out += [
            (int(r.entry), int(r.per_cast) * int(bolt.per_cast))
            for r in craft_rhythm.GATHERED.get(weave, ())
        ]
    # The bought half too (a vial, a thread, a flux): a member that sold it
    # would walk to a vendor and buy it back for the next cast.
    out += guildjobs.bought_reagents(spell)
    return tuple(out)


def ladder_entries() -> frozenset:
    """Every material a rung of any trade eats."""
    out = set()
    for recipes in craft.RECIPES.values():
        for recipe in recipes:
            out.update(entry for entry, _n in _eats(recipe.spell_id))
    return frozenset(out)


LADDER_ENTRIES = ladder_entries()


def climb(skill_id, value, ceiling) -> tuple:
    """({entry: units the current rung eats}, {entry: units the whole climb
    eats}) for one member's trade at `value` up to `ceiling`."""
    rung: dict = {}
    ladder: dict = {}
    try:
        value, ceiling = int(value), int(ceiling)
    except (TypeError, ValueError):
        return rung, ladder
    if value <= 0:
        return rung, ladder
    for recipe in craft.RECIPES.get(int(skill_id), ()):
        low = max(value, recipe.min_skill)
        high = min(recipe.max_skill, ceiling - 1)
        if high < low:
            continue
        casts = _casts(high - low + 1)
        current = recipe.min_skill <= value <= recipe.max_skill
        for entry, per_cast in _eats(recipe.spell_id):
            ladder[entry] = ladder.get(entry, 0) + casts * per_cast
            if current:
                rung[entry] = rung.get(entry, 0) + casts * per_cast
    return rung, ladder


def needs(members, casts=(), days=PACE_DAYS) -> dict:
    """entry -> Need, over every member's trades and the measured casts.

    `casts` are (name, spell, count) for the applied `cast` rows in the last
    `days`: the crew's craft steps. The family's rungs count whole, because
    the family crafts through its craft errand, which writes no rows.
    """
    out: dict = {}
    for member in members:
        for skill_id in craft.RECIPES:
            value = member.skill(skill_id)
            rung, ladder = climb(skill_id, value, skill_ceiling(skill_id, member.level))
            for entry, units in ladder.items():
                out.setdefault(entry, Need(entry)).ladder += units
            for entry, units in rung.items():
                need = out.setdefault(entry, Need(entry))
                need.by_member[member.name] = need.by_member.get(member.name, 0) + units
                if member.family:
                    need.rungs += units
    for _name, spell, count in casts:
        try:
            spell, count = int(spell), int(count)
        except (TypeError, ValueError):
            continue
        for entry, per_cast in _eats(spell):
            need = out.setdefault(entry, Need(entry))
            need.pace += count * per_cast / float(max(1, days))
            need.casts += count
    return out


# ---------------------------------------------------------------------------
# A FAIR PRICE, FROM THE HOUSE'S OWN HISTORY


def _per_unit(row) -> int:
    try:
        count = max(1, int(row.get("item_count") or 1))
        if str(row.get("outcome")) == "sold":
            paid = int(row.get("price_paid") or 0)
        else:
            paid = int(row.get("buyout") or 0) or int(row.get("bid") or 0)
    except (TypeError, ValueError):
        return 0
    return paid // count


def fair_price(rows, entry, house=0) -> tuple:
    """(copper per unit, why) for `entry` from `overseer_auction_history` rows.

    The median of what sold, when anything sold; else EXPIRED_ASK of the
    median ask that expired, because an ask nobody took was too high; else 0,
    which means no price. The family's house first, every house when it has
    no row for the item.
    """
    mine = [r for r in rows or () if _int(r.get("item_entry")) == int(entry)]
    local = [r for r in mine if house and _int(r.get("house")) == int(house)]
    rows = local or mine
    sold = [p for p in (_per_unit(r) for r in rows if r.get("outcome") == "sold") if p]
    if sold:
        price = int(statistics.median(sold))
        return price, "the house sold %d at a median %s each" % (
            len(sold),
            money(price),
        )
    asks = [
        p for p in (_per_unit(r) for r in rows if r.get("outcome") == "expired") if p
    ]
    if asks:
        median = int(statistics.median(asks))
        num, den = EXPIRED_ASK
        price = max(1, median * num // den)
        return price, (
            "the house's %d ask(s) for it expired unsold at a median %s, so "
            "%d/%d of that" % (len(asks), money(median), num, den)
        )
    return 0, "the house has no history for it"


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# THE VAULT, ITEM BY ITEM


def _recipe_protected(item: Item) -> str:
    """Why a recipe is never marked surplus or vendored, or ''."""
    if item.quality >= 3:
        return "quality %d recipe, never sold" % item.quality
    if item.required_reputation > 0:
        return "reputation-bound recipe, never sold"
    if item.start_quest > 0 or item.bonding == QUEST_BONDING:
        return "quest-bound recipe, never sold"
    return ""


def _recipe_users(item: Item, members) -> tuple:
    """(unlearned members who can learn it now, unlearned members holding the
    trade at any lower skill)."""
    now, later = [], []
    for m in members:
        value = m.skill(item.required_skill)
        if value <= 0 or m.knows(item.spell_id):
            continue
        if value >= item.required_rank:
            now.append(m.name)
        else:
            later.append(m.name)
    return tuple(sorted(now)), tuple(sorted(later))


def _recipe_outside(item: Item, members, carried: dict) -> int:
    """Same-guild carried copies of `item` not reserved by their holder.

    A guildmate who holds the recipe's trade and has not learned it reserves
    one carried copy for itself; only copies held by same-guild members who do
    not reserve them count toward the guild's kept copy.
    """
    by_name = {m.name: m for m in members}
    unreserved = 0
    for name, bag in (carried or {}).items():
        member = by_name.get(name)
        if member is None:
            continue
        units = _int((bag or {}).get(item.entry))
        if units <= 0:
            continue
        reserves = (
            1
            if (
                member.skill(item.required_skill) > 0
                and not member.knows(item.spell_id)
            )
            else 0
        )
        unreserved += max(0, units - reserves)
    return unreserved


# THE TRADE GOODS guildshare.FEEDS DOES NOT MAP, by item_template.subclass:
# parts, explosives and devices are an engineer's (Copper Modulator, Heavy
# Blasting Powder, Bronze Tube), and the elementals go into every crafting
# trade's patterns. Kept while somebody works one of them.
MORE_FEEDS = {
    1: ("engineering",),
    2: ("engineering",),
    3: ("engineering",),
    10: (
        "alchemy",
        "blacksmithing",
        "enchanting",
        "engineering",
        "leatherworking",
        "tailoring",
    ),
}


def _feeders(item: Item, members) -> tuple:
    """Members who work a trade that uses this trade good (guildshare.FEEDS)."""
    subclass = int(item.subclass)
    trades = guildshare.FEEDS.get(subclass, ()) or MORE_FEEDS.get(subclass, ())
    lines = [guildshare.SKILL_LINES[t] for t in trades if t in guildshare.SKILL_LINES]
    return tuple(sorted(m.name for m in members if any(m.skill(s) > 0 for s in lines)))


def _judge_ladder(item: Item, held: int, need: Need) -> tuple:
    """(kind, target, why) for a material a rung still eats."""
    horizon = need.horizon
    if horizon <= 0:
        # NEEDED LATER: nobody eats it this fortnight, and a member will climb
        # the rungs that do. It is kept whole until then.
        return (
            LATER,
            held,
            "nobody eats it in the next %d days; members' ladders can still eat %d"
            % (HORIZON_DAYS, need.ladder),
        )
    target = horizon + SAFETY_STACKS * max(1, item.max_stack)
    if need.casts:
        pace = "%.1f a day from %d cast(s) in %d days" % (
            need.pace,
            need.casts,
            PACE_DAYS,
        )
    else:
        pace = "no casts measured"
    return (
        NOW,
        target,
        "the guild eats %d over %d days (%s, family rungs %d), its ladders can "
        "still eat %d; target %d with %d stack(s) of safety"
        % (horizon, HORIZON_DAYS, pace, need.rungs, need.ladder, target, SAFETY_STACKS),
    )


# Skill points a recipe may lie above the guild's best crafter of its trade and
# still wait in the vault.
RECIPE_REACH = 100


def _recipe_points_away(item: Item, members) -> int:
    """How far a priced recipe lies past RECIPE_REACH, in points; 0 when it waits.

    The best crafter counts whether or not it knows the recipe: a guild that
    already works at that rank can bring a second crafter there.
    """
    best = max((m.skill(item.required_skill) for m in members), default=0)
    short = item.required_rank - best
    return short if short > RECIPE_REACH and item.sell_price > 0 else 0


def _give_recipe(stacks, item: Item, members, carried: dict) -> dict:
    """guid -> (taker, why): one copy to the family's best who learns it now.

    Only the family's own bags are read by the pass that uses a recipe. One
    that needs a specialization is left alone, for nobody's is read here.
    """
    able = [
        m
        for m in members
        if m.family
        and m.skill(item.required_skill) >= item.required_rank
        and not m.knows(item.spell_id)
        and not _int((carried.get(m.name) or {}).get(item.entry))
    ]
    if not stacks or not able or item.required_spell > 0:
        return {}
    best = min(able, key=lambda m: (-m.skill(item.required_skill), m.name))
    return {
        stacks[0].guid: (
            best.name,
            "%s can learn it now, at %d of %d"
            % (best.name, best.skill(item.required_skill), item.required_rank),
        )
    }


def _judge_recipe(item: Item, held: int, members) -> tuple:
    """(kind, target, why) for a profession recipe.

    Protected recipes (rare/epic, reputation-bound, quest-bound) and recipes
    somebody can learn right now keep every copy. Otherwise one copy stays
    while any unlearned guild member holds the trade and the recipe lies within
    RECIPE_REACH of the guild's best crafter, and none when that is not so.
    """
    protected = _recipe_protected(item)
    if protected:
        return UNJUDGED, held, protected
    now, later = _recipe_users(item, members)
    if now:
        named = ", ".join(now[:4]) + (" and more" if len(now) > 4 else "")
        return (
            NOW,
            held,
            "%d member(s) can learn it now: %s" % (len(now), named),
        )
    away = _recipe_points_away(item, members)
    if later and away:
        return (
            SURPLUS,
            0,
            "it needs %d, %d points above the guild's best crafter"
            % (item.required_rank, away),
        )
    if later:
        named = ", ".join(later[:4]) + (" and more" if len(later) > 4 else "")
        return (
            LATER,
            1,
            "%d member(s) can learn it once their trade reaches %d: %s"
            % (len(later), item.required_rank, named),
        )
    return (
        SURPLUS,
        0,
        "no unlearned member in the guild works the trade it teaches",
    )


def _no_rung_target(item: Item, held: int) -> int:
    """What the guild keeps of a material no rung eats while somebody works a
    trade that uses it: SAFETY_STACKS full stacks, never more than it holds.

    WHY NOT ALL OF IT (#771). Read on the dev realm on 2026-10-10: the members
    off the roster carried 1,116 slots of white trade goods no rung eats,
    mostly meat, with the family's Cooking at 1. Kept whole while anybody
    held the trade, they filled the bags until mod-playerbots stopped looting
    what does not stack. No rung eats them, so the guild's need is the safety
    stock and nothing more.
    """
    return min(max(0, int(held)), SAFETY_STACKS * max(1, int(item.max_stack)))


def _judge_gem(item: Item, held: int, members) -> tuple:
    """(kind, target, why) for a gem: a stack is kept while somebody cuts gems."""
    cutters = tuple(m.name for m in members if m.skill(JEWELCRAFTING) > 0)
    if not cutters:
        return SURPLUS, 0, "nobody in the guild cuts gems and no rung eats it"
    return (
        LATER,
        _no_rung_target(item, held),
        "%s cut(s) gems; no rung eats it, so %d stack(s) are kept"
        % (", ".join(cutters[:3]), SAFETY_STACKS),
    )


def _judge_trade_good(item: Item, held: int, members) -> tuple:
    """(kind, target, why) for a trade good no rung eats."""
    feeders = _feeders(item, members)
    if not feeders:
        return SURPLUS, 0, "no rung eats it and nobody works a trade that uses it"
    return (
        LATER,
        _no_rung_target(item, held),
        "no rung eats it, and %d member(s) work a trade that uses it; %d stack(s) "
        "are kept" % (len(feeders), SAFETY_STACKS),
    )


def _is_lockbox(item: Item) -> bool:
    return item.item_class == lockbox.LOCKBOX_CLASS and item.lock_id > 0


def _lockbox_pickers(item: Item, members) -> list:
    """Guild rogues whose Lockpicking skill opens `item`, best first."""
    needed = lockbox.LOCK_SKILL.get(int(item.lock_id), lockbox.UNKNOWN_LOCK_SKILL)
    able = [
        m
        for m in members or ()
        if int(m.class_id) == lockbox.ROGUE and m.skill(lockbox.LOCKPICKING) >= needed
    ]
    return sorted(
        able,
        key=lambda m: (not m.family, -m.skill(lockbox.LOCKPICKING), m.name),
    )


def _judge_lockbox(item: Item, held: int, members) -> tuple:
    """A vault lockbox goes to an able guild rogue, or is surplus when none exists."""
    needed = lockbox.LOCK_SKILL.get(int(item.lock_id), lockbox.UNKNOWN_LOCK_SKILL)
    pickers = _lockbox_pickers(item, members)
    if pickers:
        return (
            NOW,
            held,
            "%s can pick lock skill %d" % (pickers[0].name, needed),
        )
    return (
        SURPLUS,
        0,
        "no guild rogue can pick lock skill %d" % needed,
    )


def _give_lockboxes(stacks, item: Item, members) -> dict:
    """guid -> (taker, why) for vault lockboxes an able guild rogue can open."""
    pickers = _lockbox_pickers(item, members)
    if not pickers:
        return {}
    needed = lockbox.LOCK_SKILL.get(int(item.lock_id), lockbox.UNKNOWN_LOCK_SKILL)
    taker = pickers[0]
    why = "%s has Lockpicking %d and %s needs %d" % (
        taker.name,
        taker.skill(lockbox.LOCKPICKING),
        item.name,
        needed,
    )
    return {stack.guid: (taker.name, why) for stack in stacks}


def _is_class_book(item: Item) -> bool:
    """Whether `item` is a class spell book (not a profession recipe or libram)."""
    return (
        item.item_class == ITEM_CLASS_RECIPE
        and item.required_skill == 0
        and item.subclass == 0
        and item.allowable_class > 0
        and item.spell_id > 0
        and item.entry not in dungeonquests.LIBRAM_ITEMS
        and item.entry not in raidsupply.DROP_RECIPES
        and item.start_quest == 0
        and item.bonding != QUEST_BONDING
        and item.required_reputation == 0
    )


def _matches_class(class_id: int, allowable_class: int) -> bool:
    """Whether `class_id` is enabled in `allowable_class` bitmask."""
    return (
        class_id > 0
        and allowable_class > 0
        and bool(allowable_class & (1 << (class_id - 1)))
    )


def class_book_learners(
    item: Item, members, raid_seats: frozenset = frozenset()
) -> tuple:
    """(unlearned members who can learn `item` now, unlearned below required_level).

    Approved raid seats (`raid_seats`) sort first so raid-buff books go to raid
    seats before other guildmates (#2261).
    """
    now, later = [], []
    for m in members or ():
        if not _matches_class(m.class_id, item.allowable_class):
            continue
        if m.knows(item.spell_id):
            continue
        if m.level >= item.required_level:
            now.append(m)
        else:
            later.append(m)
    now.sort(key=lambda m: (m.name not in raid_seats, not m.family, -m.level, m.name))
    later.sort(key=lambda m: (m.name not in raid_seats, -m.level, m.name))
    return tuple(now), tuple(later)


def _judge_class_book(
    item: Item, held: int, members, raid_seats: frozenset = frozenset()
) -> tuple:
    """(kind, target, why) for a class spell book (#2261).

    Keep every copy while any matching-class guildmate still misses the spell
    (including members too low in level). Once 0 guildmates miss it, keep 1
    copy per kind and mark excess copies SURPLUS for the vendor.
    """
    now, later = class_book_learners(item, members, raid_seats)
    if now:
        named = ", ".join(m.name for m in now[:4]) + (
            " and more" if len(now) > 4 else ""
        )
        return (
            NOW,
            held,
            "%d unlearned guild member(s) can learn %s now: %s"
            % (len(now), item.name, named),
        )
    if later:
        named = ", ".join(m.name for m in later[:4]) + (
            " and more" if len(later) > 4 else ""
        )
        return (
            LATER,
            held,
            "%d unlearned guild member(s) will learn %s at level %d: %s"
            % (len(later), item.name, item.required_level, named),
        )
    return (
        SURPLUS,
        1,
        "every matching guild member already knows %s; 1 copy kept" % item.name,
    )


def _give_class_books(
    stacks, item: Item, members, raid_seats: frozenset = frozenset()
) -> dict:
    """guid -> (taker, why) for vault class books: at most 1 per unlearned member."""
    now, _later = class_book_learners(item, members, raid_seats)
    out = {}
    for stack, taker in zip(stacks, now, strict=False):
        role = "approved raid seat " if taker.name in raid_seats else ""
        out[stack.guid] = (
            taker.name,
            "%s%s does not know %s yet" % (role, taker.name, item.name),
        )
    return out


def _is_surplus_consumable(item: Item) -> str:
    """Reason a vault consumable is surplus vendor goods, or '' to keep it.

    Covers common scrolls (class 0, subclass 4, also in
    vendorsale.CONSUMABLE_LET_GO) and the crafted Leatherworking skill-up
    armor kits (class 0, subclass 6, SURPLUS_ARMOR_KITS). Quest items,
    zero-price items, reputation-gated items, and non-common items stay
    unjudged.
    """
    if (
        item.item_class != ITEM_CLASS_CONSUMABLE
        or item.quality != COMMON
        or item.sell_price <= 0
        or item.start_quest != 0
        or item.bonding == QUEST_BONDING
        or item.required_reputation != 0
    ):
        return ""
    if item.subclass == CONSUMABLE_SCROLL:
        return "a common scroll; bots do not cast scrolls"
    if item.subclass == CONSUMABLE_ENHANCEMENT and item.entry in SURPLUS_ARMOR_KITS:
        return "a common leatherworking skill-up armor kit"
    return ""


def _item_fair_price(item: Item, history, house: int) -> tuple:
    """Fair price for `item`, skipping auction pricing for vendor consumables."""
    if _is_surplus_consumable(item):
        return 0, "vendor consumable"
    return fair_price(history, item.entry, house)


def judge(
    item: Item,
    held: int,
    members,
    need: Need | None,
    *,
    raid_seats: frozenset = frozenset(),
) -> tuple:
    """(kind, target units, why) for one item the guild holds `held` of.

    The target is what the guild keeps; past it a material is surplus. RAID,
    UNJUDGED and a ladder's LATER keep everything, which is a target of
    `held`; a trade good or gem no rung eats keeps its safety stock.
    """
    if item.entry in RAID_ENTRIES or item.entry in raidsupply.DROP_RECIPES:
        return RAID, held, "a Molten Core supply or its reagent, never sold"
    if item.quality <= POOR:
        return JUNK, 0, "grey, and nothing uses it"
    if need is not None and need.ladder > 0:
        return _judge_ladder(item, held, need)
    if item.entry in LADDER_ENTRIES:
        # A rung eats it, and every member has climbed past that rung, or no
        # member climbs a trade whose rungs eat it.
        return SURPLUS, 0, "no member still climbs a rung that eats it"
    if _is_class_book(item):
        return _judge_class_book(item, held, members, raid_seats)
    if item.item_class == ITEM_CLASS_RECIPE and item.required_skill > 0:
        return _judge_recipe(item, held, members)
    if _is_lockbox(item):
        return _judge_lockbox(item, held, members)
    consumable_why = _is_surplus_consumable(item)
    if consumable_why:
        return SURPLUS, 0, consumable_why
    if item.item_class == ITEM_CLASS_GEM:
        return _judge_gem(item, held, members)
    if item.item_class == ITEM_CLASS_TRADE_GOODS:
        return _judge_trade_good(item, held, members)
    return UNJUDGED, held, "not a material, recipe or gem this model judges"


def _give(stacks, need: Need, carried: dict, item: Item, given: dict) -> dict:
    """guid -> (taker, why) for kept vault stacks a short member's rung eats.

    The shortest member first: what its current rung eats, less what it
    carries and what this plan already gave it. `given` is updated in place.
    """
    out = {}
    for stack in stacks:
        short = []
        for name, units in (need.by_member or {}).items():
            have = _int((carried.get(name) or {}).get(item.entry))
            gap = units - have - given.get(name, 0)
            if gap > 0:
                short.append((-gap, name, units, have))
        if not short:
            break
        # The biggest gap first, then the name: a tie is broken on purpose.
        _gap, name, units, have = min(short, key=lambda s: (s[0], s[1]))
        out[stack.guid] = (
            name,
            "%s's current rung eats %d %s and it carries %d"
            % (name, units, item.name, have),
        )
        given[name] = given.get(name, 0) + stack.count
    return out


def _sell_or_vendor(
    stack, item, price, price_why, kind, why, *, house_closed: bool = False
) -> Decision:
    """SELL at the fair price when it beats the vendor, else VENDOR, else KEEP.

    When `house_closed` is True (#2605), never emit SELL: route priced
    common/uncommon non-protected items to VENDOR and keep rare+, unpriced,
    Darkmoon cards, librams, class books and protected recipes.
    """
    if house_closed:
        protected = (
            item.quality >= 3
            or bag_pressure.is_darkmoon(item.name)
            or item.name.startswith("Libram of ")
            or _is_class_book(item)
            or (item.item_class == ITEM_CLASS_RECIPE and bool(_recipe_protected(item)))
        )
        if not protected and item.sell_price > 0:
            return Decision(
                stack,
                item.name,
                VENDOR,
                kind,
                why,
                note="auction house is closed: routed to vendor",
                worth=item.sell_price * max(1, stack.count),
                item_class=item.item_class,
                quality=item.quality,
                class_book=_is_class_book(item),
            )
        return Decision(
            stack,
            item.name,
            KEEP,
            kind,
            why,
            note="auction house is closed: kept rather than vendored",
        )
    beats = disposition.AUCTION_BEATS_VENDOR_BY
    if price > 0 and price >= max(1, item.sell_price) * beats:
        return Decision(stack, item.name, SELL, kind, why, price=price, note=price_why)
    if item.sell_price > 0:
        return Decision(
            stack,
            item.name,
            VENDOR,
            kind,
            why,
            note="%s, which does not beat the vendor's %s by %dx"
            % (price_why, money(item.sell_price), beats),
            worth=item.sell_price * max(1, stack.count),
            item_class=item.item_class,
            quality=item.quality,
            class_book=_is_class_book(item),
        )
    return Decision(
        stack,
        item.name,
        KEEP,
        kind,
        why,
        note="%s and no vendor buys it, so it waits" % price_why,
    )


def _vault_decisions(
    mine, item, kind, target, why, outside, price, price_why, house_closed: bool = False
):
    """(decisions without the hand-offs, the stacks the vault keeps).

    THE MEMBERS' OWN STOCK IS EATEN FIRST: it is in the bags where the casts
    happen. The vault keeps only what the target still asks for, in whole
    stacks, largest first.
    """
    if kind in (RAID, UNJUDGED):
        keep_units = sum(s.count for s in mine)
    else:
        keep_units = max(0, target - outside)
    decisions, keep_stacks = [], []
    kept = 0
    for stack in mine:
        if kind == JUNK:
            decisions.append(_sell_or_vendor(stack, item, 0, "it is grey", kind, why))
        elif kept < keep_units:
            kept += stack.count
            keep_stacks.append(stack)
        else:
            decisions.append(
                _sell_or_vendor(
                    stack,
                    item,
                    price,
                    price_why,
                    SURPLUS,
                    why,
                    house_closed=house_closed,
                )
            )
    return decisions, keep_stacks


def _kept(keep_stacks, item, kind, why, gives) -> list:
    """KEEP for each kept stack, or GIVE when a short member takes it."""
    out = []
    for stack in keep_stacks:
        if stack.guid in gives:
            taker, because = gives[stack.guid]
            out.append(
                Decision(
                    stack,
                    item.name,
                    GIVE,
                    kind,
                    why,
                    taker=taker,
                    note=because,
                    item_class=item.item_class,
                    quality=item.quality,
                    lock_id=item.lock_id,
                    class_book=_is_class_book(item),
                )
            )
        else:
            out.append(
                Decision(
                    stack,
                    item.name,
                    KEEP,
                    kind,
                    why,
                    class_book=_is_class_book(item),
                )
            )
    return out


def _short(need_of: dict, carried: dict) -> dict:
    """entry -> the members whose current rung eats more than they carry."""
    out = {}
    for entry, need in need_of.items():
        names = frozenset(
            name
            for name, units in need.by_member.items()
            if units > _int((carried.get(name) or {}).get(entry))
        )
        if names:
            out[entry] = names
    return out


@dataclass
class _Plan:
    """What `plan` gathers as it walks the items."""

    lines: list = field(default_factory=list)
    over: dict = field(default_factory=dict)
    fair: dict = field(default_factory=dict)
    given: dict = field(default_factory=dict)
    release: dict = field(default_factory=dict)
    starved: dict = field(default_factory=dict)


def _release(entry, outside, target, need, carried) -> dict:
    """member -> units of `entry` it may give up past what its own rung eats.

    THE MEMBERS' STOCK HOLDS THE GUILD AT ITS TARGET. The vault keeps only
    `target - outside` (_vault_decisions), so it sells everything once the
    members alone hold the target. What the members may give up is therefore
    capped at what they hold past the target, `outside - target`, allotted to
    the largest piles past their own rung first. Without the cap one sweep
    sold the vault and cut every holder to its rung at once (#747 pre-ship
    review: target 598, members 650 and a vault of 200 would end near 150).
    """
    budget = max(0, int(outside) - int(target))
    eats = dict(need.by_member) if need is not None else {}
    piles = sorted(
        (
            max(0, _int((carried.get(name) or {}).get(entry)) - _int(eats.get(name))),
            str(name),
        )
        for name in carried
    )
    out = {}
    for units, name in sorted(piles, key=lambda p: (-p[0], p[1])):
        if budget <= 0 or units <= 0:
            break
        take = min(units, budget)
        out[name] = take
        budget -= take
    return out


def _effective_outside(item: Item, outside: int, members, carried) -> int:
    """Outside stock counted against vault target (0 for class books so vault keeps 1)."""
    if _is_class_book(item):
        return 0
    if item.item_class == ITEM_CLASS_RECIPE and item.required_skill > 0:
        return _recipe_outside(item, members, carried)
    return outside


def _plan_gives(keep_stacks, item, kind, members, need, carried, given, raid_seats):
    """guid -> (taker, why) for kept vault stacks handed to a guild member."""
    if kind != NOW:
        return {}
    if _is_lockbox(item):
        return _give_lockboxes(keep_stacks, item, members)
    if _is_class_book(item):
        return _give_class_books(keep_stacks, item, members, raid_seats)
    if item.item_class == ITEM_CLASS_RECIPE and item.required_skill > 0:
        return _give_recipe(keep_stacks, item, members, carried)
    if need is not None:
        return _give(keep_stacks, need, carried, item, given)
    return {}


def _is_uncommon_vault_gear(item: Item) -> bool:
    """Whether `item` is uncommon unbound non-raid/craft/quest/tool gear (#2261).

    Matches green (quality 2) weapons and armor with a vendor price and an
    equipment slot, including BoE (bonding 2) and unbound disguise pieces such
    as Twilight Cultist gear (bonding 0). Never matches rare/epic (quality >= 3),
    fire-resistance or raid gear, craft ladder entries, quest items, reputation
    items, profession tools, or fishing poles.
    """
    if (
        item.item_class not in (ITEM_CLASS_WEAPON, ITEM_CLASS_ARMOR)
        or item.quality != UNCOMMON
        or item.inventory_type <= 0
        or item.sell_price <= 0
        or item.bonding not in _UNBOUND_GEAR_BONDINGS
        or item.start_quest != 0
        or item.required_reputation != 0
        or item.fire_res != 0
    ):
        return False
    if (
        item.entry in RAID_ENTRIES
        or item.entry in RAID_GEAR_ENTRIES
        or item.entry in LADDER_ENTRIES
        or disposition.tool_trades(item.entry, 0)
    ):
        return False
    return not (
        item.item_class == ITEM_CLASS_WEAPON and item.subclass == FISHING_POLE_SUBCLASS
    )


def _opt_int(value):
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


_ITEM_BOOK_UNLOADED = object()
_DEFAULT_ITEM_BOOK = _ITEM_BOOK_UNLOADED


def _default_item_book():
    """Load armory.ItemBook once from the repo/image directory; None on error."""
    global _DEFAULT_ITEM_BOOK
    if _DEFAULT_ITEM_BOOK is _ITEM_BOOK_UNLOADED:
        here = os.path.dirname(os.path.abspath(__file__))
        try:
            _DEFAULT_ITEM_BOOK = armory.ItemBook.load(here)
        except (OSError, ValueError, KeyError):
            _DEFAULT_ITEM_BOOK = None
    return _DEFAULT_ITEM_BOOK


def _fire_resistance_random_property(
    random_property_id,
    book=_ITEM_BOOK_UNLOADED,
) -> bool:
    """True when `random_property_id` is held by `boundgear._suffix_hold`
    (names fire or cannot be named) or is unread (`None`) (#2261)."""
    pid = _opt_int(random_property_id)
    if pid is None:
        return True
    if pid == 0:
        return False
    if book is _ITEM_BOOK_UNLOADED:
        book = _default_item_book()
    return bool(boundgear._suffix_hold({"random_property_id": pid}, book))


def is_uncommon_surplus_gear_row(row: dict, book=_ITEM_BOOK_UNLOADED) -> bool:
    """Shared predicate for carried/withdrawn uncommon gear rows (#2261).

    Fails closed when any safety field (`fire_res`, `start_quest`,
    `required_reputation`, `bonding`, `instance_flags`, `random_property_id`)
    is missing or unread, or when a non-zero `random_property_id` names Fire
    Resistance/Protection or cannot be named.
    """
    if not isinstance(row, dict):
        return False
    flags = _opt_int(row.get("instance_flags"))
    bonding = _opt_int(row.get("bonding"))
    fire_res = _opt_int(row.get("fire_res"))
    start_quest = _opt_int(row.get("start_quest"))
    required_reputation = _opt_int(row.get("required_reputation"))
    if None in (flags, bonding, fire_res, start_quest, required_reputation):
        return False
    if flags & _SOULBOUND_FLAG or row.get("quest_needed"):
        return False
    if _fire_resistance_random_property(row.get("random_property_id"), book=book):
        return False
    item = Item(
        entry=_int(row.get("entry") or row.get("item_entry")),
        name=str(row.get("name") or ""),
        item_class=_int(row.get("item_class")),
        subclass=_int(row.get("subclass")),
        quality=_int(row.get("quality")),
        sell_price=_int(row.get("sell_price")),
        required_reputation=required_reputation,
        start_quest=start_quest,
        bonding=bonding,
        fire_res=fire_res,
        inventory_type=_int(row.get("inventory_type")),
    )
    return _is_uncommon_vault_gear(item)


def _plan_vault_green_gear(
    acc, item: Item, mine, outside: int, gear_upgrades, book=_ITEM_BOOK_UNLOADED
) -> None:
    """Plan uncommon vault gear stacks: guildmate upgrade or Fire Resistance
    random property kept, else vendor (#2261)."""
    vault = sum(s.count for s in mine)
    total = vault + outside
    upgrade_stacks = [s for s in mine if s.guid in gear_upgrades]
    fire_res_stacks = [
        s
        for s in mine
        if s.guid not in gear_upgrades
        and _fire_resistance_random_property(s.random_property_id, book=book)
    ]
    surplus_stacks = [
        s
        for s in mine
        if s.guid not in gear_upgrades
        and not _fire_resistance_random_property(s.random_property_id, book=book)
    ]
    target = sum(s.count for s in upgrade_stacks) + sum(
        s.count for s in fire_res_stacks
    )
    if surplus_stacks:
        acc.over[item.entry] = "the guild holds %d %s against a target of %d" % (
            total,
            item.name,
            target,
        )
    if not mine:
        return
    decisions = [
        Decision(
            s,
            item.name,
            KEEP,
            NOW,
            "a guildmate would wear it as an upgrade; gear routing withdraws it",
            item_class=item.item_class,
            quality=item.quality,
        )
        for s in upgrade_stacks
    ]
    decisions += [
        Decision(
            s,
            item.name,
            KEEP,
            RAID,
            "fire resistance random property (or unreadable suffix) kept for raid",
            item_class=item.item_class,
            quality=item.quality,
        )
        for s in fire_res_stacks
    ]
    decisions += [
        Decision(
            s,
            item.name,
            VENDOR,
            SURPLUS,
            "uncommon vault gear nobody in the guild wears as an upgrade",
            note="vendor uncommon gear",
            worth=item.sell_price * max(1, s.count),
            item_class=item.item_class,
            quality=item.quality,
            surplus_green_gear=True,
        )
        for s in surplus_stacks
    ]
    keep_only = (upgrade_stacks or fire_res_stacks) and not surplus_stacks
    kind = (
        RAID
        if keep_only and fire_res_stacks and not upgrade_stacks
        else (NOW if keep_only else SURPLUS)
    )
    why = (
        "fire resistance random property (or unreadable suffix) kept for raid"
        if kind == RAID
        else (
            "a guildmate would wear it as an upgrade; gear routing withdraws it"
            if kind == NOW
            else "uncommon vault gear nobody in the guild wears as an upgrade"
        )
    )
    acc.lines.append(
        Line(
            item.entry,
            item.name,
            vault,
            len(mine),
            total,
            target,
            kind,
            why,
            tuple(sorted(decisions, key=lambda d: d.stack.guid)),
        )
    )


def _plan_item(
    acc,
    item,
    mine,
    outside,
    members,
    need,
    history,
    house,
    carried,
    raid_seats,
    gear_upgrades=None,
    book=_ITEM_BOOK_UNLOADED,
    house_closed: bool = False,
):
    """Judge one item, record its target, and decide each of its vault stacks."""
    if gear_upgrades is not None and _is_uncommon_vault_gear(item):
        _plan_vault_green_gear(acc, item, mine, outside, gear_upgrades, book=book)
        return
    vault = sum(s.count for s in mine)
    effective_outside = _effective_outside(item, outside, members, carried)
    total = vault + effective_outside
    kind, target, why = judge(item, total, members, need, raid_seats=raid_seats)
    surplus = max(0, total - target)
    if kind == NOW and target > total:
        acc.starved[item.entry] = target - total
    price, price_why = _item_fair_price(item, history, house)
    if surplus and kind in (NOW, LATER, SURPLUS, JUNK):
        acc.over[item.entry] = "the guild holds %d %s against a target of %d" % (
            total,
            item.name,
            target,
        )
        if price:
            acc.fair[item.entry] = price
        release = _release(item.entry, effective_outside, target, need, carried)
        if release:
            acc.release[item.entry] = release
    if not mine:
        if surplus and kind != RAID:
            acc.lines.append(
                Line(item.entry, item.name, 0, 0, total, target, kind, why)
            )
        return
    decisions, keep_stacks = _vault_decisions(
        mine,
        item,
        kind,
        target,
        why,
        effective_outside,
        price,
        price_why,
        house_closed=house_closed,
    )
    gives = _plan_gives(
        keep_stacks, item, kind, members, need, carried, acc.given, raid_seats
    )
    decisions += _kept(keep_stacks, item, kind, why, gives)
    acc.lines.append(
        Line(
            item.entry,
            item.name,
            vault,
            len(mine),
            total,
            target,
            kind,
            why,
            tuple(sorted(decisions, key=lambda d: d.stack.guid)),
        )
    )


def plan(
    stacks,
    items: dict,
    members,
    held: dict,
    *,
    casts=(),
    history=(),
    house: int = 0,
    carried=None,
    entries=(),
    guild: str = "",
    gear_upgrades=None,
    book=_ITEM_BOOK_UNLOADED,
    house_closed: bool = False,
) -> Forecast:
    """The vault's forecast.

    `stacks` are the vault's Stack rows, `items` entry -> Item, `held` entry ->
    units the guild holds outside the vault (members' bags, banks and post),
    `carried` name -> {entry: units in that member's bags and bank}, for the
    hand-off. `entries` names more items to judge beside the vault's, so a
    material no vault holds (a guild with no tab) still gets its target.
    """
    carried = carried or {}
    raid_seats = (
        frozenset(s.name for s in raidteams.seats(guild)) if guild else frozenset()
    )
    need_of = needs(members, casts)
    by_entry: dict = {}
    for stack in stacks:
        by_entry.setdefault(int(stack.entry), []).append(stack)
    acc = _Plan()
    judged = set(by_entry) | {int(e) for e in entries}
    known = sorted((items[e].name, e) for e in judged if e in items)
    for _name, entry in known:
        mine = sorted(by_entry.get(entry, ()), key=lambda s: (-s.count, s.guid))
        _plan_item(
            acc,
            items[entry],
            mine,
            max(0, _int(held.get(entry))),
            members,
            need_of.get(entry),
            history,
            house,
            carried,
            raid_seats,
            gear_upgrades,
            book=book,
            house_closed=house_closed,
        )
    return Forecast(
        tuple(acc.lines),
        acc.over,
        acc.fair,
        _short(need_of, carried),
        release=acc.release,
        judged=frozenset(e for e in judged if e in items),
        starved=acc.starved,
    )


# ---------------------------------------------------------------------------
# THE FACTS, READ THE SAME WAY BY THE BRIDGE AND THE SITE.

_TEMPLATE_COLUMNS = (
    "it.entry AS entry, it.name AS name, it.class AS item_class, "
    "it.subclass AS subclass, it.Quality AS quality, it.stackable AS max_stack, "
    "it.SellPrice AS sell_price, it.RequiredSkill AS required_skill, "
    "it.RequiredSkillRank AS required_rank, it.spellid_2 AS spell_id, "
    "it.RequiredReputationFaction AS required_reputation, "
    "it.startquest AS start_quest, it.bonding AS bonding, "
    "it.lockid AS lock_id, it.AllowableClass AS allowable_class, "
    "it.RequiredLevel AS required_level, it.fire_res AS fire_res, "
    "it.InventoryType AS inventory_type, it.RequiredSpell AS required_spell"
)

# S608: every piece of these strings is a module constant or a run of `%s`
# placeholders (`_marks`); every value is bound as a parameter by `read`.
GUILD_SQL = (
    "SELECT gm.guildid AS guildid, g.name AS guild FROM guild_member gm "
    "JOIN characters c ON c.guid = gm.guid JOIN guild g ON g.guildid = gm.guildid "
    "WHERE c.name IN (%s) ORDER BY gm.guildid LIMIT 1"
)

VAULT_SQL = (
    "SELECT gbi.item_guid AS guid, gbi.TabId AS tab, ii.itemEntry AS item_entry, "  # noqa: S608
    "ii.count AS count, ii.randomPropertyId AS random_property_id, "
    + _TEMPLATE_COLUMNS
    + " FROM guild_bank_item gbi "
    "JOIN item_instance ii ON ii.guid = gbi.item_guid "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gbi.guildid = %s"
)

MEMBERS_SQL = (
    "SELECT c.name AS name, c.level AS level, c.class AS class_id, "
    "cs.skill AS skill, cs.value AS value "
    "FROM guild_member gm JOIN characters c ON c.guid = gm.guid "
    "LEFT JOIN character_skills cs ON cs.guid = c.guid AND cs.skill IN ("
    + ", ".join(
        str(s)
        for s in sorted(
            set(craft.RECIPES)
            | set(guildshare.SKILL_LINES.values())
            | {lockbox.LOCKPICKING}
        )
    )
    + ") WHERE gm.guildid = %s"
)

# Every member's stacks in its bags and bank (the worn slots are gear, never a
# material), by entry. The vault's own entries and the ladder's materials.
CARRIED_SQL = (
    "SELECT c.name AS name, ii.itemEntry AS entry, SUM(ii.count) AS units "
    "FROM guild_member gm JOIN characters c ON c.guid = gm.guid "
    "JOIN character_inventory ci ON ci.guid = c.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "WHERE gm.guildid = %%s AND NOT (ci.bag = 0 AND ci.slot < 19) "
    "AND ii.itemEntry IN (%s) GROUP BY c.name, ii.itemEntry"
)

# The trade goods, gems and recipes the guild's members carry in their bags,
# so the forecast judges each one a member might sell (vendorsale.py).
CARRIED_ENTRIES_SQL = (
    "SELECT DISTINCT ii.itemEntry AS entry "
    "FROM guild_member gm JOIN character_inventory ci ON ci.guid = gm.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gm.guildid = %s AND NOT (ci.bag = 0 AND ci.slot < 19) "
    "AND it.class IN (3, 7, 9) AND it.SellPrice > 0"
)

POSTED_SQL = (
    "SELECT ii.itemEntry AS entry, SUM(ii.count) AS units "
    "FROM guild_member gm JOIN mail m ON m.receiver = gm.guid "
    "JOIN mail_items mi ON mi.mail_id = m.id "
    "JOIN item_instance ii ON ii.guid = mi.item_guid "
    "WHERE gm.guildid = %%s AND ii.itemEntry IN (%s) GROUP BY ii.itemEntry"
)

# THE `updated_at` BOUND CHANGES NO ANSWER (#4473). It lets
# idx_kind_status_updated (kind, status, updated_at) find the window: on
# `created_at` alone every applied cast ever written is looked up. A row is
# never updated before it is created, so the bound drops none.
CASTS_SQL = (
    "SELECT oc.target_name AS name, oc.command AS spell, COUNT(*) AS n "
    "FROM overseer_command oc JOIN characters c ON c.name = oc.target_name "
    "JOIN guild_member gm ON gm.guid = c.guid "
    "WHERE gm.guildid = %s AND oc.kind = 'cast' AND oc.status = 'applied' "
    "AND oc.updated_at > NOW() - INTERVAL %s DAY "
    "AND oc.created_at > NOW() - INTERVAL %s DAY "
    "GROUP BY oc.target_name, oc.command"
)

HISTORY_SQL = (
    "SELECT house, item_entry, item_count, bid, buyout, price_paid, outcome "
    "FROM overseer_auction_history WHERE item_entry IN (%s) "
    "AND occurred_at > NOW() - INTERVAL 30 DAY"
)

TEMPLATES_SQL = (
    "SELECT "  # noqa: S608
    + _TEMPLATE_COLUMNS
    + " FROM acore_world.item_template it WHERE it.entry IN (%s)"
)

SPELLS_SQL = (
    "SELECT c.name AS name, cs.spell AS spell "
    "FROM guild_member gm JOIN characters c ON c.guid = gm.guid "
    "JOIN character_spell cs ON cs.guid = gm.guid "
    "WHERE gm.guildid = %%s AND cs.spell IN (%s)"
)


def item_from_row(row) -> Item:
    return Item(
        entry=_int(row.get("entry") or row.get("item_entry")),
        name=str(row.get("name") or ""),
        item_class=_int(row.get("item_class")),
        subclass=_int(row.get("subclass")),
        quality=_int(row.get("quality"), 1),
        max_stack=max(1, _int(row.get("max_stack"), 1)),
        sell_price=_int(row.get("sell_price")),
        required_skill=_int(row.get("required_skill")),
        required_rank=_int(row.get("required_rank")),
        spell_id=_int(row.get("spell_id")),
        required_reputation=_int(row.get("required_reputation")),
        start_quest=_int(row.get("start_quest")),
        bonding=_int(row.get("bonding")),
        lock_id=_int(row.get("lock_id")),
        allowable_class=_int(row.get("allowable_class"), -1),
        required_level=_int(row.get("required_level")),
        fire_res=_int(row.get("fire_res")),
        inventory_type=_int(row.get("inventory_type")),
        required_spell=_int(row.get("required_spell")),
    )


def members_from_rows(rows, family=(), spells_by_member=None) -> tuple:
    family = {str(n) for n in family}
    known = spells_by_member or {}
    levels: dict = {}
    skills: dict = {}
    classes: dict = {}
    for row in rows:
        name = str(row.get("name") or "")
        if not name:
            continue
        levels[name] = _int(row.get("level"))
        classes[name] = _int(row.get("class_id"))
        skills.setdefault(name, {})
        if row.get("skill") is not None:
            skills[name][_int(row.get("skill"))] = _int(row.get("value"))
    return tuple(
        Member(
            name,
            levels[name],
            skills[name],
            name in family,
            frozenset(known.get(name, ())),
            classes[name],
        )
        for name in sorted(levels)
    )


@dataclass(frozen=True)
class Facts:
    guild: str = ""
    stacks: tuple = ()
    items: dict = field(default_factory=dict)
    members: tuple = ()
    held: dict = field(default_factory=dict)
    carried: dict = field(default_factory=dict)
    casts: tuple = ()
    history: tuple = ()
    # Entries the guild's members carry that the forecast judges as well as
    # the ladders' (CARRIED_ENTRIES_SQL): what a member may sell is judged by
    # the same model as the vault (vendorsale.py, #771).
    extra: frozenset = frozenset()

    def plan(
        self,
        house: int = 0,
        *,
        gear_upgrades=None,
        book=_ITEM_BOOK_UNLOADED,
        house_closed: bool = False,
    ) -> Forecast:
        """The forecast over these facts, named for their guild."""
        forecast = plan(
            self.stacks,
            self.items,
            self.members,
            self.held,
            casts=self.casts,
            history=self.history,
            house=house,
            carried=self.carried,
            entries=LADDER_ENTRIES | frozenset(self.extra),
            guild=self.guild,
            gear_upgrades=gear_upgrades,
            book=book,
            house_closed=house_closed,
        )
        return replace(forecast, guild=self.guild)


def _marks(values) -> str:
    return ",".join(["%s"] * len(values))


def _read_vault(cur, guild_id) -> tuple:
    """(the vault's Stacks, entry -> Item for what they hold)."""
    cur.execute(VAULT_SQL, (guild_id,))
    rows = [dict(r) for r in cur.fetchall()]
    stacks = tuple(
        Stack(
            _int(r["guid"]),
            _int(r["item_entry"]),
            max(1, _int(r["count"], 1)),
            _int(r.get("tab")),
            _opt_int(r.get("random_property_id")),
        )
        for r in rows
    )
    return stacks, {i.entry: i for i in map(item_from_row, rows)}


def _read_templates(cur, entries) -> dict:
    """entry -> Item for `entries`."""
    if not entries:
        return {}
    cur.execute(TEMPLATES_SQL % _marks(entries), list(entries))
    return {i.entry: i for i in (item_from_row(dict(r)) for r in cur.fetchall())}


def _read_held(cur, guild_id, entries) -> tuple:
    """(entry -> units the members hold outside the vault, name -> {entry:
    units in that member's bags and bank})."""
    cur.execute(CARRIED_SQL % _marks(entries), (guild_id, *entries))
    carried: dict = {}
    held: dict = {}
    for r in cur.fetchall():
        name, entry, units = str(r["name"]), _int(r["entry"]), _int(r["units"])
        carried.setdefault(name, {})[entry] = units
        held[entry] = held.get(entry, 0) + units
    cur.execute(POSTED_SQL % _marks(entries), (guild_id, *entries))
    for r in cur.fetchall():
        held[_int(r["entry"])] = held.get(_int(r["entry"]), 0) + _int(r["units"])
    return held, carried


def _read_spells(cur, guild_id, items: dict) -> dict:
    """name -> set of known recipe spell ids for `guild_id`."""
    spells = sorted(
        {
            i.spell_id
            for i in items.values()
            if i.item_class == ITEM_CLASS_RECIPE and i.spell_id > 0
        }
    )
    if not spells:
        return {}
    cur.execute(SPELLS_SQL % _marks(spells), (guild_id, *spells))
    out: dict = {}
    for r in cur.fetchall():
        name = str(r.get("name") or "")
        if name:
            out.setdefault(name, set()).add(_int(r.get("spell")))
    return out


def read(cur, names) -> Facts:
    """Every fact `plan` needs for the guild of `names`, over `cur`."""
    names = [str(n) for n in names or () if n]
    if not names:
        return Facts()
    cur.execute(GUILD_SQL % _marks(names), names)
    row = cur.fetchone()
    if not row:
        return Facts()
    guild_id = _int(row["guildid"])
    stacks, items = _read_vault(cur, guild_id)
    cur.execute(MEMBERS_SQL, (guild_id,))
    member_rows = [dict(r) for r in cur.fetchall()]
    cur.execute(CARRIED_ENTRIES_SQL, (guild_id,))
    extra = frozenset(_int(r["entry"]) for r in cur.fetchall()) - LADDER_ENTRIES
    entries = sorted(set(items) | LADDER_ENTRIES | extra)
    items.update(_read_templates(cur, [e for e in entries if e not in items]))
    spells_by_member = _read_spells(cur, guild_id, items)
    members = members_from_rows(member_rows, names, spells_by_member)
    held, carried = _read_held(cur, guild_id, entries)
    cur.execute(CASTS_SQL, (guild_id, PACE_DAYS, PACE_DAYS))
    casts = tuple(
        (str(r["name"]), _int(r["spell"]), _int(r["n"])) for r in cur.fetchall()
    )
    cur.execute(HISTORY_SQL % _marks(entries), entries)
    history = tuple(dict(r) for r in cur.fetchall())
    return Facts(
        str(row.get("guild") or ""),
        stacks,
        items,
        members,
        held,
        carried,
        casts,
        history,
        extra,
    )


# ---------------------------------------------------------------------------
# THE STACKS TO LIST LEAVE THE VAULT BY A MEMBER'S OWN HAND
#
# A member whose rank may withdraw from a tab walks to a guild vault, opens it
# and drags the stack into its bags: mod-overseer's `bank withdraw-item`, the
# core's own Guild::SwapItemsWithInventory, which enforces the rank's right on
# the tab and its daily allowance. Clearance then lists the stack from the
# bags at the fair price. `plan_withdrawals` takes the SELL decisions;
# `plan_surplus_withdrawals` takes the vendor and give ones.

# Stacks one member takes in one visit to the vault, the keeper rule's visit.
WITHDRAW_VISIT_STACKS = 8
# Free bag slots a member keeps after a visit: the campaign's own resume floor
# (bag_pressure.CAMPAIGN_RESUME_FREE_SLOTS), so a withdrawal never holds a
# member's dungeon door shut.
WITHDRAW_KEEP_FREE = 8
# How long a withdrawn stack stays the house's: clearance lists it, and the
# keeper rule never puts it back down, while it is still carried.
WITHDRAWN_FOR_SALE_HOURS = 48
LOCKBOX_VISIT_STACKS = 2
# Raid Supplies tab (guildbank.TABS[2]) holds raid enchants (librams) as well as
# consumables and fire-resistance gear (#2261). Vault relocations from other tabs
# leave at least LIBRAM_RAID_TAB_RESERVE free slots for supplies and move a few
# stacks per visit.
LIBRAM_RAID_TAB = guildbank.TABS[2].tab_id
LIBRAM_RAID_TAB_RESERVE = 40
LIBRAM_RELOCATE_VISIT_STACKS = 4

# The core's rank 0 and the tab right a withdrawal needs (Guild.h).
GUILD_MASTER_RANK = 0
GUILD_BANK_RIGHT_VIEW_TAB = 0x01

# The `overseer_command.source` of a withdrawal for the house or a vendor, of
# one a member makes to keep for its own craft (the forecast's GIVE), and of
# one that relocates a vault stack between guild bank tabs. The last two are
# not for sale: `WITHDRAWN_SQL` leaves them out.
WITHDRAW_SOURCE = "guildbank-withdraw"
GIVE_SOURCE = "guildbank-give"
BOOK_GIVE_SOURCE = "guildbank-book"
RELOCATE_SOURCE = "guildbank-relocate"

_WITHDRAW_COMMAND = "bank withdraw-item "
# The LIKE pattern for those rows in `overseer_command`.
WITHDRAW_LIKE = _WITHDRAW_COMMAND + "%"


@dataclass(frozen=True)
class Withdrawer:
    """A guild member, its bag room, and what each tab still lets it take."""

    name: str
    rank: int
    free_slots: int
    # tab -> withdrawals left today, read from the member's rank.
    allowance: dict = field(default_factory=dict)
    class_id: int = 0
    lockpicking: int = 0

    def left(self, tab):
        """Withdrawals left today from `tab`; None means no limit."""
        if self.rank == GUILD_MASTER_RANK:
            return None
        return max(0, _int(self.allowance.get(int(tab))))

    def can_pick(self, lock_id: int) -> bool:
        """Whether this member is a rogue whose Lockpicking opens `lock_id`."""
        needed = lockbox.LOCK_SKILL.get(int(lock_id), lockbox.UNKNOWN_LOCK_SKILL)
        return int(self.class_id) == lockbox.ROGUE and int(self.lockpicking) >= needed


@dataclass(frozen=True)
class Withdrawal:
    """One vault stack a member takes out: for the house (`price`), to a
    vendor (`price` 0), or into the hands of the member the forecast gives it
    to (`source` `GIVE_SOURCE`)."""

    character: str
    stack: Stack
    item: str
    price: int
    source: str = WITHDRAW_SOURCE
    why: str = ""

    @property
    def command(self) -> str:
        return guildbank.format_item_withdraw(
            item_guid=int(self.stack.guid), tab=int(self.stack.tab)
        )

    @property
    def line(self) -> str:
        if self.source == GIVE_SOURCE:
            what = "to use, the forecast gives it to %s" % self.character
        elif self.source == BOOK_GIVE_SOURCE:
            what = "to give to %s" % (self.why or "a guildmate")
        elif self.source == RELOCATE_SOURCE:
            what = "to move to Raid Supplies tab %d" % LIBRAM_RAID_TAB
        elif self.price > 0:
            what = "to list at %s each" % money(self.price)
        else:
            what = "to sell to a vendor"
        return "%s takes %s x%d (guid %d) from tab %d %s" % (
            self.character,
            self.item,
            self.stack.count,
            self.stack.guid,
            self.stack.tab,
            what,
        )


def withdrawers(rows, free_slots) -> tuple:
    """Withdrawer per member from `read_withdrawers` rows, the core's rule.

    Guild::_GetMemberRemainingSlots: the guild master has no limit; any other
    rank has `SlotPerDay` less what the member took today, and only on a tab
    its rank may view.
    """
    ranks: dict = {}
    allowance: dict = {}
    classes: dict = {}
    lockpicking: dict = {}
    for row in rows or ():
        name = str(row.get("name") or "")
        if not name:
            continue
        ranks[name] = _int(row.get("rank_id"), -1)
        classes[name] = _int(row.get("class_id"))
        lockpicking[name] = _int(row.get("lockpicking"))
        allowance.setdefault(name, {})
        if row.get("tab") is None:
            continue
        rights = _int(row.get("rights"))
        left = _int(row.get("per_day")) - _int(row.get("used"))
        if rights & GUILD_BANK_RIGHT_VIEW_TAB and left > 0:
            allowance[name][_int(row.get("tab"))] = left
    return tuple(
        Withdrawer(
            name,
            ranks[name],
            max(0, _int((free_slots or {}).get(name))),
            allowance[name],
            classes[name],
            lockpicking[name],
        )
        for name in sorted(ranks)
    )


def plan_withdrawals(
    forecast: Forecast,
    takers,
    *,
    pending=frozenset(),
    visit: int = WITHDRAW_VISIT_STACKS,
    keep_free: int = WITHDRAW_KEEP_FREE,
    planned=(),
) -> tuple:
    """The vault stacks the house should have, and who takes each.

    Every SELL decision, the dearest stack first, except an entry in
    `pending` (a stack of it already withdrawn and not yet listed: taking more
    before it sells would read as the members holding more, and the vault
    would empty itself). The guild master takes first, then the rank below it;
    a member takes no more than one visit's worth, no more than its rank's
    allowance on the tab today, and never past `keep_free` free bag slots.
    """
    sells = sorted(
        (
            d
            for d in forecast.decisions()
            if d.action == SELL and int(d.stack.entry) not in pending
        ),
        key=lambda d: (-d.price * d.stack.count, d.stack.guid),
    )
    order = sorted(takers or (), key=lambda w: (w.rank, w.name))
    room, used = room_after(order, planned, visit, keep_free)
    out = []
    for decision in sells:
        tab = int(decision.stack.tab)
        for taker in order:
            left = taker.left(tab)
            spent = used.get((taker.name, tab), 0)
            if room[taker.name] <= 0 or (left is not None and spent >= left):
                continue
            room[taker.name] -= 1
            used[(taker.name, tab)] = spent + 1
            out.append(
                Withdrawal(taker.name, decision.stack, decision.item, decision.price)
            )
            break
    return tuple(out)


def room_after(order, planned, visit, keep_free):
    """(room, used) per member once `planned` withdrawals are counted."""
    room = {w.name: max(0, min(visit, w.free_slots - keep_free)) for w in order}
    used: dict = {}
    for w in planned:
        if w.character in room:
            room[w.character] = max(0, room[w.character] - 1)
        key = (w.character, int(w.stack.tab))
        used[key] = used.get(key, 0) + 1
    return room, used


def _may_vendor(decision) -> bool:
    """Is a VENDOR decision one the vault may fetch out to be sold (#2602, #2261)?

    Never a kept/raid/unjudged stack, never a raid drop recipe, never quality 3
    or better, and never a stack worth the item plan's confirm value (1 gold)
    or more: those wait for a person's release. Surplus uncommon recipes past
    the guild's kept copy are allowed here.
    """
    return (
        decision.action == VENDOR
        and decision.kind not in (RAID, UNJUDGED, NOW, LATER)
        and decision.item_class != -1
        and decision.stack.entry not in raidsupply.DROP_RECIPES
        and decision.stack.entry not in dungeonquests.LIBRAM_ITEMS
        and (
            (decision.class_book and decision.worth > 0)
            or (
                decision.surplus_green_gear
                and decision.quality == UNCOMMON
                and decision.worth > 0
            )
            or (decision.quality < 3 and 0 < decision.worth < itemplan.CONFIRM_VALUE)
        )
    )


def clearance_candidates(forecast: Forecast, planned=(), pending=frozenset()) -> list:
    """The forecast's give and vendor decisions still waiting to be taken.

    `planned` are the withdrawals already chosen this pass and `pending` the
    entries a stack is already out for, so what is left is what a taker with
    room would still have to take. The vault pass's room note (#3634) counts
    it to say when the pass was skipped for bag room, and
    `plan_surplus_withdrawals` takes from the same list, so the note and the
    plan can never disagree about what was waiting.
    """
    taken = {int(w.stack.guid) for w in planned}
    return [
        d
        for d in forecast.decisions()
        if (d.action == GIVE or _may_vendor(d))
        and int(d.stack.entry) not in pending
        and int(d.stack.guid) not in taken
    ]


def _take_give(decision, order, by_name, busy_set, lockbox_taken, lockbox_visit, take):
    """Assign one GIVE decision to an eligible taker."""
    if decision.item_class == lockbox.LOCKBOX_CLASS and decision.lock_id > 0:
        pickers = sorted(
            (
                w
                for w in order
                if w.name not in busy_set
                and w.can_pick(decision.lock_id)
                and lockbox_taken.get(w.name, 0) < lockbox_visit
            ),
            key=lambda w: (w.name != decision.taker, w.rank, -w.lockpicking, w.name),
        )
        for who in pickers:
            if take(decision, who, GIVE_SOURCE):
                lockbox_taken[who.name] = lockbox_taken.get(who.name, 0) + 1
                break
        return
    if decision.taker in by_name:
        take(decision, by_name[decision.taker], GIVE_SOURCE)
        return
    if decision.class_book:
        for who in order:
            if who.name in busy_set:
                continue
            if take(decision, who, BOOK_GIVE_SOURCE, why=decision.taker):
                break


def plan_surplus_withdrawals(
    forecast: Forecast,
    takers,
    *,
    planned=(),
    pending=frozenset(),
    visit: int = WITHDRAW_VISIT_STACKS,
    keep_free: int = WITHDRAW_KEEP_FREE,
    busy=frozenset(),
    lockbox_visit: int = LOCKBOX_VISIT_STACKS,
) -> tuple:
    """The vault stacks the forecast vendors or gives, and who takes each.

    The vault only filled: `plan_withdrawals` took what the house lists and a
    crafter's reagent, and the forecast's own vendor and give decisions stayed
    "the plan only". A VENDOR stack (`_may_vendor`) is taken by whichever
    member the rank order puts first with room, biggest pile first, and sold
    from the bags: `read_withdrawn` marks it surplus, so clearance hands it to
    a short guildmate, lists it or sells it. A GIVE stack is taken by the
    member the forecast names with `GIVE_SOURCE`, or for an outside-guildmate
    class book by a non-busy family taker with `BOOK_GIVE_SOURCE` to mail on;
    a lockbox GIVE goes to any non-busy able rogue in `takers`, capped at
    `lockbox_visit` boxes per bank pass. A KEEP stack is never taken.

    `planned` are withdrawals already chosen this pass (the house's and the
    crafters'): they count against each member's visit, room and daily
    allowance, and a stack already named is not named twice. The same visit
    limit, free-slot floor and `pending` entries apply as for the house.
    """
    order = sorted(takers or (), key=lambda w: (w.rank, w.name))
    by_name = {w.name: w for w in order}
    busy_set = frozenset(busy or ())
    room, used = room_after(order, planned, visit, keep_free)
    lockbox_taken: dict = {}
    out = []

    def take(decision, who, source, price=0, why=None):
        left = who.left(int(decision.stack.tab))
        key = (who.name, int(decision.stack.tab))
        spent = used.get(key, 0)
        if room[who.name] <= 0 or (left is not None and spent >= left):
            return False
        room[who.name] -= 1
        used[key] = spent + 1
        out.append(
            Withdrawal(
                who.name,
                decision.stack,
                decision.item,
                price,
                source,
                decision.why if why is None else why,
            )
        )
        return True

    candidates = clearance_candidates(forecast, planned=planned, pending=pending)
    gives = sorted(
        (d for d in candidates if d.action == GIVE),
        key=lambda d: (-d.stack.count, d.stack.guid),
    )
    for decision in gives:
        _take_give(
            decision, order, by_name, busy_set, lockbox_taken, lockbox_visit, take
        )
    vendors = sorted(
        (d for d in candidates if _may_vendor(d)),
        key=lambda d: (-d.stack.count, d.stack.guid),
    )
    for decision in vendors:
        for who in order:
            if take(decision, who, WITHDRAW_SOURCE):
                break
    return tuple(out)


@dataclass(frozen=True)
class BookGift:
    """One withdrawn class book ready to hand or mail to an unlearned guildmate."""

    holder: str
    taker: str
    item: str
    entry: int
    count: int
    guid: int
    reason: str


def plan_book_gifts(rows, members, *, guild: str = "") -> tuple:
    """Assign carried withdrawn class books to unlearned guildmates, raid seats first.

    At most one copy of a book per unlearned guildmate (#2261).
    """
    raid_seats = (
        frozenset(s.name for s in raidteams.seats(guild)) if guild else frozenset()
    )
    assigned: set = set()
    out = []
    for row in sorted(rows or (), key=lambda r: _int(r.get("item_guid"))):
        item = Item(
            entry=_int(row.get("entry")),
            name=str(row.get("name") or ""),
            item_class=ITEM_CLASS_RECIPE,
            subclass=0,
            quality=3,
            sell_price=0,
            required_skill=0,
            spell_id=_int(row.get("spell_id")),
            allowable_class=_int(row.get("allowable_class"), -1),
            required_level=_int(row.get("required_level")),
        )
        if not _is_class_book(item):
            continue
        now, _later = class_book_learners(item, members, raid_seats)
        for taker in now:
            key = (taker.name, item.entry)
            if key in assigned:
                continue
            assigned.add(key)
            role = "approved raid seat " if taker.name in raid_seats else ""
            out.append(
                BookGift(
                    holder=str(row.get("holder") or ""),
                    taker=taker.name,
                    item=item.name,
                    entry=item.entry,
                    count=max(1, _int(row.get("count"), 1)),
                    guid=_int(row.get("item_guid")),
                    reason="%s%s does not know %s yet" % (role, taker.name, item.name),
                )
            )
            break
    return tuple(out)


def _libram_relocation_headroom(
    tab_free, *, in_flight: int = 0, reserve: int = LIBRAM_RAID_TAB_RESERVE
) -> int:
    """How many libram stacks may enter tab 2 without crossing `reserve` free slots."""
    if not tab_free or LIBRAM_RAID_TAB not in tab_free:
        return 0
    free = _int(tab_free.get(LIBRAM_RAID_TAB))
    return max(0, free - max(0, int(reserve)) - max(0, int(in_flight)))


def _libram_relocation_candidates(forecast: Forecast, tab_free, taken) -> list:
    """Vault librams sitting outside tab 2, fullest source tab first."""
    return sorted(
        (
            d
            for d in forecast.decisions()
            if int(d.stack.entry) in dungeonquests.LIBRAM_ITEMS
            and int(d.stack.tab) != LIBRAM_RAID_TAB
            and int(d.stack.guid) not in taken
        ),
        key=lambda d: (
            _int((tab_free or {}).get(int(d.stack.tab)), guildbank.TAB_SLOTS),
            int(d.stack.tab),
            int(d.stack.guid),
        ),
    )


def has_libram_relocations(
    forecast: Forecast,
    tab_free,
    *,
    in_flight: int = 0,
    reserve: int = LIBRAM_RAID_TAB_RESERVE,
) -> bool:
    """Whether any vault libram outside tab 2 can move into tab 2."""
    if _libram_relocation_headroom(tab_free, in_flight=in_flight, reserve=reserve) <= 0:
        return False
    return bool(_libram_relocation_candidates(forecast, tab_free, frozenset()))


def plan_libram_relocations(
    forecast: Forecast,
    takers,
    *,
    tab_free,
    depositors,
    planned=(),
    busy=frozenset(),
    in_flight: int = 0,
    visit: int = WITHDRAW_VISIT_STACKS,
    keep_free: int = WITHDRAW_KEEP_FREE,
    relocate_visit: int = LIBRAM_RELOCATE_VISIT_STACKS,
    reserve: int = LIBRAM_RAID_TAB_RESERVE,
) -> tuple:
    """Withdraw vault librams from other tabs so the deposit pass files them in tab 2.

    Only runs when the guild owns Raid Supplies tab 2 (`LIBRAM_RAID_TAB` in
    `tab_free`) and tab 2 has room past `reserve` free slots after counting
    `in_flight` carried librams. Only non-busy members whose rank can deposit
    into every purchased tab (`depositors`) take stacks, keeping `keep_free`
    bag slots and respecting rank daily tab allowances and `relocate_visit`.
    """
    headroom = _libram_relocation_headroom(
        tab_free, in_flight=in_flight, reserve=reserve
    )
    cap = min(headroom, max(0, int(relocate_visit)))
    depositor_set = frozenset(depositors or ())
    if cap <= 0 or not depositor_set:
        return ()
    order = sorted(takers or (), key=lambda w: (w.rank, w.name))
    busy_set = frozenset(busy or ())
    room, used = room_after(order, planned, visit, keep_free)
    taken = {int(w.stack.guid) for w in planned}
    out = []
    for decision in _libram_relocation_candidates(forecast, tab_free, taken):
        if len(out) >= cap:
            break
        tab = int(decision.stack.tab)
        for who in order:
            if who.name not in depositor_set or who.name in busy_set:
                continue
            left = who.left(tab)
            spent = used.get((who.name, tab), 0)
            if room[who.name] <= 0 or (left is not None and spent >= left):
                continue
            room[who.name] -= 1
            used[(who.name, tab)] = spent + 1
            out.append(
                Withdrawal(
                    who.name,
                    decision.stack,
                    decision.item,
                    0,
                    RELOCATE_SOURCE,
                    "move libram from tab %d to Raid Supplies tab %d"
                    % (tab, LIBRAM_RAID_TAB),
                )
            )
            break
    return tuple(out)


def withdrawn_guids(commands) -> frozenset:
    """The stack guids named by `bank withdraw-item guid:<n> ...` texts."""
    out = set()
    for command in commands or ():
        if not isinstance(command, str) or not command.startswith(_WITHDRAW_COMMAND):
            continue
        for word in command[len(_WITHDRAW_COMMAND) :].split():
            if word.startswith("guid:") and word[5:].isdigit() and int(word[5:]) > 0:
                out.add(int(word[5:]))
    return frozenset(out)


WITHDRAWERS_SQL = (
    "SELECT c.name AS name, gm.rank AS rank_id, c.class AS class_id, "
    "COALESCE(lp.value, 0) AS lockpicking, gbr.TabId AS tab, "
    "gbr.gbright AS rights, gbr.SlotPerDay AS per_day, "
    "COALESCE(CASE gbr.TabId WHEN 0 THEN w.tab0 WHEN 1 THEN w.tab1 "
    "WHEN 2 THEN w.tab2 WHEN 3 THEN w.tab3 WHEN 4 THEN w.tab4 "
    "WHEN 5 THEN w.tab5 END, 0) AS used "
    "FROM guild_member gm JOIN characters c ON c.guid = gm.guid "
    "LEFT JOIN character_skills lp ON lp.guid = c.guid AND lp.skill = "
    + str(int(lockbox.LOCKPICKING))
    + " "
    "LEFT JOIN guild_bank_right gbr ON gbr.guildid = gm.guildid AND gbr.rid = gm.rank "
    "LEFT JOIN guild_member_withdraw w ON w.guid = gm.guid "
    "WHERE c.name IN (%s)"
)

WITHDRAWN_SQL = (
    "SELECT command FROM overseer_command "  # noqa: S608
    "WHERE kind = 'guild' AND status = 'applied' AND command LIKE %%s "
    # A stack a crafter took out for its own craft (reagentplan), a give, gear,
    # a class book for a guildmate, or a tab-to-tab libram relocation is not for sale.
    "AND source NOT IN ('guildbank-craft', 'guildbank-give', 'guildbank-gear', "
    "'guildbank-book', 'guildbank-relocate') "
    "AND target_name IN (%s) AND created_at > NOW() - INTERVAL %%s HOUR"
)


def read_withdrawers(cur, names, free_slots) -> tuple:
    """Withdrawer for each of `names` in a guild, over `cur`."""
    names = [str(n) for n in names or () if n]
    if not names:
        return ()
    cur.execute(WITHDRAWERS_SQL % _marks(names), names)
    return withdrawers([dict(r) for r in cur.fetchall()], free_slots)


def read_withdrawn(cur, names, hours: int = WITHDRAWN_FOR_SALE_HOURS) -> frozenset:
    """Guids `names` took out of a vault for the house in the last `hours`."""
    names = [str(n) for n in names or () if n]
    if not names:
        return frozenset()
    cur.execute(WITHDRAWN_SQL % _marks(names), [WITHDRAW_LIKE, *names, int(hours)])
    return withdrawn_guids(r["command"] for r in cur.fetchall())


WITHDRAWN_BOOKS_SQL = (
    "SELECT command FROM overseer_command "  # noqa: S608
    "WHERE kind = 'guild' AND status = 'applied' AND command LIKE %%s "
    "AND source = 'guildbank-book' "
    "AND target_name IN (%s) AND created_at > NOW() - INTERVAL %%s HOUR"
)


def read_withdrawn_books(
    cur, names, hours: int = WITHDRAWN_FOR_SALE_HOURS
) -> frozenset:
    """Guids `names` took out of a vault to give class books to guildmates."""
    names = [str(n) for n in names or () if n]
    if not names:
        return frozenset()
    cur.execute(
        WITHDRAWN_BOOKS_SQL % _marks(names), [WITHDRAW_LIKE, *names, int(hours)]
    )
    return withdrawn_guids(r["command"] for r in cur.fetchall())


def read_guild_book_members(cur, names, spell_ids) -> tuple:
    """(guild name, Members with `spell_ids` known) for `names`' guild."""
    names = [str(n) for n in names or () if n]
    spells = sorted({int(s) for s in spell_ids or () if int(s) > 0})
    if not names or not spells:
        return "", ()
    cur.execute(GUILD_SQL % _marks(names), names)
    row = cur.fetchone()
    if not row:
        return "", ()
    guild_id = _int(row["guildid"])
    cur.execute(MEMBERS_SQL, (guild_id,))
    member_rows = [dict(r) for r in cur.fetchall()]
    cur.execute(SPELLS_SQL % _marks(spells), (guild_id, *spells))
    known: dict = {}
    for r in cur.fetchall():
        name = str(r.get("name") or "")
        if name:
            known.setdefault(name, set()).add(_int(r.get("spell")))
    return str(row.get("guild") or ""), members_from_rows(member_rows, names, known)


def read_carried_librams(cur, names) -> int:
    """How many libram stacks `names` currently carry in their bags."""
    names = [str(n) for n in names or () if n]
    librams = sorted(dungeonquests.LIBRAM_ITEMS)
    if not names or not librams:
        return 0
    sql = dungeonquests.CARRIED_LIBRAMS_SQL.format(
        holes=_marks(names), librams=_marks(librams)
    )
    cur.execute(sql, [*names, *librams])
    return sum(_int(r.get("cnt")) for r in cur.fetchall())
