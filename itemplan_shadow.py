"""Run the item plan beside the economy pass and log it; change nothing (#1972).

`itemplan.plan` is pure. This adapter turns the rows the economy pass already
holds (the carried-item query, the surplus gear query, the free slot counts,
the worn rows) into its Stack and Member inputs, runs it, and logs:

  itemplan: plan <member> ...      one line per member: free slots now and after
  itemplan: disagree <member> ...  one line per stack where a pass and the plan
                                   differ
  itemplan: tick ...               one summary line, naming what the plan lacked

Every line starts with `itemplan:` so a log search finds all of them.

QUIET LOG. A member's plan line and disagreement lines are written in full when
that member's plan changed since the last tick, or when 30 minutes have passed
since they were last written. Every other tick writes the one tick line, which
counts the members it left out.

THE SWITCH is ITEMPLAN_SHADOW, off unless it reads on/1/true/yes, read the way
guildrun reads GUILD_RUNS. Off, `run` returns None before touching a row. On,
it still acts on nothing: it returns a report and writes log lines, and a
failure inside it is logged and swallowed so the economy pass carries on.

WHAT THE ROWS LACK. The carried query holds no binding, item level, subclass
or required level; the surplus gear query holds them for uncommon or better
gear and they are joined by item guid. `Extras.templates` (item_template rows
by entry) gives every other row its binding, item level and required level;
without it those rows read as unbound with level 1, which only makes the plan
more willing to move them, and the log says so. The bank, the guild bank,
worn gear, auction prices and the guild roster come in through `Extras`, read
by `itemplan_reads` (#1973). A read that failed or was never made leaves its
field None, and the tick line names it under `ran without`.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Mapping

import bag_pressure
import itemplan
import itemplan_data
import itemplan_vendor

log = logging.getLogger("wow-overseer.itemplan")

ENV_SWITCH = "ITEMPLAN_SHADOW"
GIVE_ENV_SWITCH = "ITEMPLAN_GIVE"
AUCTION_ENV_SWITCH = "ITEMPLAN_AUCTION"
PREFIX = "itemplan:"
# Seconds between full detail for a member whose plan has not changed.
REFRESH_SECONDS = 30 * 60

# The inputs the plan can run without, by the name `ran without` uses.
QUEST_LOG = "quest log"
WORN_GEAR = "equipped gear verdicts"
AUCTION_PRICES = "auction prices"
GUILD_ROSTER = "guild roster"
GUILD_ROOM = "guild bank room"
BANK_CONTENTS = "bank contents"
BINDING = "binding of non-gear rows"
FIRE_RESISTANCE = "per-item fire resistance"
BAG_SLOTS = "bag slot capacity"
RECIPE_RANK = "recipe skill rank"
ITEM_STATS = "item template stats"
INSTANCE_SOULBOUND = "item-instance soulbound flags"
WORN_BAGS = "worn bag sizes"
INPUTS = (
    QUEST_LOG,
    WORN_GEAR,
    AUCTION_PRICES,
    GUILD_ROSTER,
    GUILD_ROOM,
    BANK_CONTENTS,
    BINDING,
    FIRE_RESISTANCE,
    BAG_SLOTS,
    RECIPE_RANK,
    ITEM_STATS,
    INSTANCE_SOULBOUND,
    WORN_BAGS,
)

# Pass names in the disagreement lines.
SALE, BANK_PASS, CLEARANCE_PASS = "sale pass", "bank pass", "clearance pass"

_CLEARANCE_ROUTE = {
    "keep": itemplan.KEEP_CARRY,
    "bank": itemplan.BANK_PERSONAL,
    "family": itemplan.GIVE,
    "guild": itemplan.GUILD_BANK,
    "auction": itemplan.AUCTION,
    "vendor": itemplan.SELL_VENDOR,
}


def enabled(environ=None) -> bool:
    """On only when ITEMPLAN_SHADOW says so."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw in ("on", "1", "true", "yes")


def give_enabled(environ=None) -> bool:
    """On only when ITEMPLAN_GIVE says so; independent of shadow logging."""
    env = os.environ if environ is None else environ
    raw = str(env.get(GIVE_ENV_SWITCH, "") or "").strip().lower()
    return raw in ("on", "1", "true", "yes")


def auction_enabled(environ=None) -> bool:
    """On only when ITEMPLAN_AUCTION says so; independent of shadow logging."""
    env = os.environ if environ is None else environ
    raw = str(env.get(AUCTION_ENV_SWITCH, "") or "").strip().lower()
    return raw in ("on", "1", "true", "yes")


def carried_out_routes(environ=None) -> frozenset:
    """The plan routes something in this process actually carries out.

    SELL_VENDOR when ITEMPLAN_SELL_VENDOR is on, GIVE when ITEMPLAN_GIVE is,
    AUCTION when ITEMPLAN_AUCTION is. A route with no executor is only a
    log line, and the bank pass must not give up a stack on its word.
    """
    out = set()
    if itemplan_vendor.enabled(environ):
        out.add(itemplan.SELL_VENDOR)
    if give_enabled(environ):
        out.add(itemplan.GIVE)
    if auction_enabled(environ):
        out.add(itemplan.AUCTION)
    return frozenset(out)


@dataclass(frozen=True)
class Extras:
    """Facts the plan can use that the economy pass's rows do not hold (#1973).

    A field left None was not read, or its read failed, and the plan fails
    closed without it; `unread` says why, keyed by the input's `ran without`
    name. An empty mapping is a real read that found nothing.

    `open_quest_items` is holder -> frozenset of entries an open quest names;
    left None, the adapter derives it from the carried query's own quest flag.
    `worn` is `itemplan_data.equipped`'s answer; with `templates` it yields the
    gear verdicts unless `gear_verdict` is given. `templates` is
    `itemplan_data.item_templates`' answer. `bank_free` is holder -> free
    slots in the personal bank and its bags. `guild_free` is (family, tab) ->
    free slots. `guild_roster` is ((name, trade, skill, online), ...), and
    `guild_crafters` contains only online members from that roster.
    `worn_bags` is `itemplan_data.worn_bags`' answer, holder -> the slot
    counts of the bags it wears; left None, the plan keeps every carried bag
    (#2274). `fishers` is the family members with the Fishing skill, which
    `family_skills` leaves out.
    """

    open_quest_items: Mapping[str, frozenset] | None = None
    gear_verdict: Mapping[tuple, str] | None = None
    # {member: {entry or guid: verdict}} by the equip judge (#2381, #3731).
    drive_verdict: Mapping[str, Mapping[int, str]] | None = None
    drive_by_guid: bool = False
    # True when the equip verdict read failed: fail closed and keep gear (#3731).
    drive_unread: bool = False
    worn: Mapping[str, dict] | None = None
    market: Mapping[int, tuple] | None = None
    # History failed, or the whole price read did. Live listings still stand
    # in `market`. The plan uses this only to refuse a destroy.
    history_unread: bool = False
    guild_free: Mapping[tuple, int] | None = None
    # family -> stacks its guild's bankers can take (guildledger); None is unread,
    # which offers no banker route.
    banker_free: Mapping[str, int] | None = None
    guild_crafters: tuple | None = None
    # holder -> slots to clear for reagents its craft fetches (#2502).
    inbound: Mapping[str, int] | None = None
    guild_roster: tuple | None = None
    family_skills: Mapping[str, tuple] | None = None
    guild_class_members: tuple | None = None
    templates: Mapping[int, dict] | None = None
    bank_free: Mapping[str, int] | None = None
    instance_soulbound: Mapping[int, bool] | None = None
    fire_gear: frozenset | None = None
    # (holder, entry) -> applied listings of a stack still carried (#2605);
    # None is unread, which vendors nothing.
    failed_listings: Mapping[tuple, int] | None = None
    known_spells: Mapping[str, frozenset] | None = None
    class_reagents: Mapping[str, Mapping[int, int]] | None = None
    worn_bags: Mapping[str, tuple] | None = None
    fishers: frozenset | None = None
    # (holder, item guid) -> the guild loot policy's route, or None; see
    # itemplan.Context.loot_route. None means no policy is wired in.
    loot_route: Callable | None = None
    house_closed: bool = False
    # True/False when a caller (e.g. seatbags) already evaluated whether the
    # guild bank was read as full before clearing guild_free; None derives it.
    guild_bank_full: bool | None = None
    # Slice D (#3731): member -> guild_id and (guild_id, entry) -> units across
    # bags + personal banks + guild bank; None fails closed.
    member_guilds: Mapping[str, int] | None = None
    guild_entry_totals: Mapping[tuple, int] | None = None
    # True when planning raid seats (`seatbags.plan_for`).
    seat_mode: bool = False
    # Standing reagent plans (reagentplan.Plan). Entries they still need are
    # not listed (#2611). Empty when the craft pass has not written any.
    craft_plans: tuple = ()
    # True while the running module takes `allow:starter` on a destroy row, so a
    # raid seat may let its grey quest starters go (seatbags.plan_for, #3731).
    destroy_starter: bool = False
    unread: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Report:
    plan: itemplan.Plan
    lines: tuple  # every plan line
    disagreements: tuple  # every disagree line
    missing: tuple  # what the plan ran without
    detail: tuple = ()  # ((member, plan line, disagree lines, signature), ...)
    no_room: int = 0  # stacks no destination had room for


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def characters_from_worn(worn_rows) -> dict:
    """name -> (class id, level) from the worn rows the gear pass reads."""
    out: dict = {}
    for row in worn_rows or ():
        name = str(row.get("name") or "")
        if name and "class_id" in row and "level" in row:
            out[name] = (_int(row["class_id"]), _int(row["level"]))
    return out


# Inventory types a member can wear two of: finger, trinket, one-hand weapon.
PAIRED_INVENTORY_TYPES = frozenset({11, 12, 13})
_GEAR_CLASSES = frozenset({2, 4})  # weapon, armor


def vet_gifts(gifts, *, carried, templates, recent, free_slots) -> tuple:
    """Split the plan's GIVE gifts into `(kept, held)`; `held` is `(gift, why)`.

    THE GIVE ROUTE CHURNED (wow-dev, 2026-11-15): 14 of 64 gives errored, and
    the same pieces moved between the same few members, because the plan is
    judged per holder on each pass and has no memory of what it just moved.
    Three rules, each pure and each saying why it held a gift:

    - a guid in `recent` (moved by a guild gift inside the window) stays put;
    - a member does not get a second copy of gear it already carries, or that
      an earlier kept gift in this pass already sends it, unless the piece is
      one a member wears two of (`PAIRED_INVENTORY_TYPES`); stackables never
      count as a copy;
    - a family receiver with no free slot left, counting the gifts kept so
      far, gets nothing. A taker the free-slot map does not name (a guildmate)
      is not judged on room: its gift travels by post.
    """
    holds = {}
    for row in carried or ():
        holds.setdefault(str(row.get("holder")), set()).add(_int(row.get("entry")))
    incoming: dict = {}
    kept, held = [], []
    for gift in gifts:
        taker = str(gift.taker)
        template = (templates or {}).get(int(gift.entry), {})
        is_gear = _int(template.get("item_class")) in _GEAR_CLASSES
        paired = _int(template.get("inventory_type")) in PAIRED_INVENTORY_TYPES
        if int(gift.guid) in recent:
            held.append((gift, "moved recently, left where it is"))
        elif is_gear and not paired and int(gift.entry) in holds.get(taker, set()):
            held.append((gift, "%s already carries one" % taker))
        elif taker in (free_slots or {}) and (
            _int(free_slots[taker]) - incoming.get(taker, 0) <= 0
        ):
            held.append((gift, "%s has no room" % taker))
        else:
            kept.append(gift)
            incoming[taker] = incoming.get(taker, 0) + 1
            if is_gear and not paired:
                holds.setdefault(taker, set()).add(int(gift.entry))
    return kept, held


def build_stacks(
    rows,
    gear_rows=(),
    templates=None,
    instance_soulbound=None,
    loc=itemplan.CARRIED_BAG,
) -> list:
    """One itemplan.Stack per carried row (`loc` BANK for banked ones), in row order within the holder.

    The surplus gear row (by item guid) wins; `templates` (by entry) fills in
    what it lacks, so a bind-on-pickup recipe reads as bound.
    """
    gear = {_int(r.get("item_guid")): r for r in gear_rows or ()}
    templates = templates or {}
    seen: dict = {}
    out = []
    for row in rows:
        holder = str(row["holder"])
        guid = _int(row.get("item_guid"))
        t = templates.get(_int(row.get("entry")), {})
        g = gear.get(guid) or {
            "item_subclass": t.get("subclass"),
            "bonding": t.get("bonding"),
            "required_level": t.get("req_level"),
            "item_level": t.get("item_level"),
        }
        soulbound = None if instance_soulbound is None else instance_soulbound.get(guid)
        raw_bonding = g.get("bonding")
        if raw_bonding is None:
            raw_bonding = t.get("bonding")
        binding_default = itemplan.BIND_NONE if raw_bonding is not None else None
        raw_required_level = g.get("required_level")
        if raw_required_level is None:
            raw_required_level = t.get("req_level")
        raw_item_level = g.get("item_level")
        if raw_item_level is None:
            raw_item_level = t.get("item_level")
        index = seen.get(holder, 0)
        seen[holder] = index + 1
        out.append(
            itemplan.Stack(
                holder=holder,
                loc=loc,
                entry=_int(row.get("entry")),
                name=str(row.get("name") or ""),
                item_class=_int(
                    row.get("item_class", g.get("item_class", t.get("item_class")))
                ),
                subclass=_int(g.get("item_subclass")),
                quality=_int(row.get("quality")),
                count=max(1, _int(row.get("count"), 1)),
                sell=max(0, _int(row.get("sell_price"))),
                bind=_int(raw_bonding, binding_default),
                req_level=_int(raw_required_level),
                item_level=_int(raw_item_level, 1),
                index=index,
                guid=guid,
                required_skill_rank=t.get("required_skill_rank"),
                container_slots=t.get("container_slots"),
                fire_res=t.get("fire_res"),
                disenchant_id=t.get("disenchant_id"),
                disenchant_skill=t.get("disenchant_skill"),
                soulbound=soulbound,
                required_skill=_int(t.get("required_skill"), 0),
                allowable_class=_int(t.get("allowable_class"), -1),
                spell_id=_int(t.get("spell_id"), 0),
                start_quest=t.get("start_quest"),
                lock_id=t.get("lock_id"),
                spell_category=t.get("spell_category"),
                quest_needed=(bool(row["quest_item"]) if "quest_item" in row else None),
                item_flags=_int(row.get("item_flags", t.get("item_flags", 0))),
                duration=_int(row.get("duration", t.get("duration", 0))),
            )
        )
    return out


def _guild_bank_is_full(guild_free, family: str) -> bool | None:
    """True when `guild_free` was read and every non-raid tab for `family` is full.

    Returns None when `guild_free` was unread (None) or holds no non-raid tab
    for `family` (fail closed).
    """
    if guild_free is None:
        return None
    tabs = [
        free
        for (fam, tab), free in guild_free.items()
        if fam == family and tab != itemplan.GUILD_TAB_RAID
    ]
    if not tabs:
        return None
    return all(_int(free, 0) <= 0 for free in tabs)


def _free_slots_read(free_slots) -> frozenset | None:
    if free_slots is None:
        return frozenset()
    out = set()
    for name, val in free_slots.items():
        if val is not None:
            try:
                int(val)
            except (TypeError, ValueError):
                continue
            out.add(str(name))
    return frozenset(out)


def _context(
    extras: Extras,
    verdicts,
    verdict_keys: frozenset | None = None,
    *,
    family: str = "",
    free_slots=None,
    members=(),
) -> itemplan.Context:
    guild_full = (
        extras.guild_bank_full
        if extras.guild_bank_full is not None
        else _guild_bank_is_full(extras.guild_free, family)
    )
    return itemplan.Context(
        open_quest_items=extras.open_quest_items,
        gear_verdict=verdicts or {},
        gear_verdict_keys=verdict_keys,
        market=extras.market or {},
        history_unread=bool(extras.history_unread),
        guild_free=extras.guild_free or {},
        guild_crafters=extras.guild_crafters or (),
        guild_class_members=extras.guild_class_members,
        fire_gear=extras.fire_gear,
        failed_listings=extras.failed_listings or {},
        known_spells=extras.known_spells,
        class_reagents=extras.class_reagents,
        banker_free=extras.banker_free or {},
        loot_route=extras.loot_route,
        house_closed=bool(extras.house_closed),
        worn_bags=extras.worn_bags,
        fishers=extras.fishers,
        inbound=extras.inbound or {},
        bank_read=extras.bank_free is not None,
        guild_bank_full=guild_full,
        worn_read=verdicts is not None and not extras.drive_unread,
        free_slots_read=_free_slots_read(free_slots),
        member_guilds=extras.member_guilds,
        guild_entry_totals=extras.guild_entry_totals,
        guild_craft_entries=itemplan.guild_open_craft_entries(
            members, extras.guild_roster, extras.family_skills
        ),
        seat_mode=bool(extras.seat_mode),
    )


def banked_plan(
    names,
    family,
    banked_rows,
    carried_rows,
    free_slots,
    extras,
    gear_rows=(),
    worn_rows=(),
):
    """(plan, (stack, row) pairs) for the stacks sitting in the banks (#2603).

    Planned on their own, beside the carried plan, so the carried decisions
    do not move: each member's bank capacity is its free room plus what it
    holds, so a stack that stays is never refused for lack of the slot it is
    already in. A banked stack that would be carried stays banked
    (`itemplan._banked_stays`); only a route out of the bank matters here.
    """
    stacks = build_stacks(
        banked_rows,
        gear_rows,
        extras.templates,
        extras.instance_soulbound,
        loc=itemplan.BANK,
    )
    carried = build_stacks(
        carried_rows, gear_rows, extras.templates, extras.instance_soulbound
    )
    characters = characters_from_worn(worn_rows)
    held = {}
    for stack in stacks:
        held[stack.holder] = held.get(stack.holder, 0) + 1
    room = {
        name: _int((extras.bank_free or {}).get(name)) + held.get(name, 0)
        for name in names
    }
    members = build_members(
        names,
        family,
        carried,
        free_slots,
        characters,
        room if extras.bank_free is not None else None,
        skills=extras.family_skills,
    )
    verdicts, verdict_keys = _verdicts_and_keys(extras, stacks, characters)
    ctx = _context(
        extras,
        verdicts,
        verdict_keys,
        family=family,
        free_slots=free_slots,
        members=members,
    )
    plan_ = itemplan.plan(stacks, members, ctx)
    return plan_, list(zip(stacks, banked_rows, strict=True))


# Classes whose banked stacks the sale fetch leaves to their own passes: gear
# (the bank policy's spare copies), recipes (their own route) and bags.
_FETCH_SKIPS = frozenset(
    {itemplan.C_WEAPON, itemplan.C_ARMOR, itemplan.C_RECIPE, itemplan.C_CONTAINER}
)


def sold_from_bank(plan_, stack_rows) -> dict:
    """item guid -> why, for banked stacks the plan sells to a vendor now.

    Only a first-choice SELL_VENDOR the vendor route would carry out without
    a release: placed, not a `confirm` row (1 gold or more, or quality 3 or
    better), not a bag or tool, not gear and not a recipe.
    """
    by_key = {stack.key: (stack, row) for stack, row in stack_rows}
    out: dict = {}
    for decision in plan_.decisions:
        if decision.route != itemplan.SELL_VENDOR or decision.confirm:
            continue
        if decision.stuck or decision.reason.startswith(itemplan.NO_ROOM):
            continue
        stack, row = by_key.get(decision.key, (None, None))
        if stack is None or stack.item_class in _FETCH_SKIPS:
            continue
        if itemplan_vendor.held_reason(decision, stack, row):
            continue
        if not itemplan_vendor.chosen_first(decision):
            continue
        guid = _int(row.get("item_guid"))
        if guid > 0:
            out[guid] = "the item plan sells %s to a vendor (%s)" % (
                decision.name,
                decision.reason,
            )
    return out


def _personal_clear_protected(stack, row: dict) -> bool:
    """Whether a banked stack must stay untouched by full-bank clearance (#3731)."""
    if stack is None or stack.item_class in (itemplan.C_CONTAINER, itemplan.C_QUEST):
        return True
    if bool(stack.quest_needed) or int(stack.quality or 0) >= 4:
        return True
    if int(stack.fire_res or 0) > 0 or bag_pressure.is_darkmoon(stack.name):
        return True
    return int((row or {}).get("lock_id") or (row or {}).get("lockid") or 0) > 0


def _personal_clear_priority(decision, stack) -> int:
    """Clearance order: vendor trash/outgrown bound gear (1), recipe give (2),
    recipe list/sell (3), other auction/give (4)."""
    if stack.item_class == itemplan.C_RECIPE:
        return 2 if decision.route == itemplan.GIVE else 3
    if decision.route == itemplan.SELL_VENDOR:
        return 1
    return 4


def personal_bank_clearance(plan_, stack_rows, routes) -> dict:
    """item guid -> (priority, why) for full personal bank clearance (#3731).

    Covers banked stacks the item plan already routes to SELL_VENDOR, AUCTION
    or GIVE while excluding quest-protected stacks, epics, fire-resistance
    pieces, Darkmoon cards, containers and lockboxes.
    """
    active = frozenset(routes or ()) & frozenset(
        {itemplan.SELL_VENDOR, itemplan.AUCTION, itemplan.GIVE}
    )
    if not active:
        return {}
    by_key = {stack.key: (stack, row) for stack, row in stack_rows}
    out: dict = {}
    for decision in plan_.decisions:
        if decision.route not in active:
            continue
        if decision.stuck or decision.reason.startswith(itemplan.NO_ROOM):
            continue
        if not itemplan_vendor.chosen_first(decision):
            continue
        stack, row = by_key.get(decision.key, (None, None))
        if _personal_clear_protected(stack, row):
            continue
        guid = _int((row or {}).get("item_guid"))
        if guid > 0:
            priority = _personal_clear_priority(decision, stack)
            out[guid] = (
                priority,
                "%s (%s: %s)" % (decision.name, decision.route, decision.reason),
            )
    return out


def stays_banked(plan_, stack_rows) -> frozenset:
    """Guids of banked stacks the plan leaves in their holder's own bank.

    A stack the plan would rather see carried is not one of them, although no
    route fetches it (`itemplan._banked_stays` marks it): the bank pass may
    still bring that one out.
    """
    by_key = {stack.key: row for stack, row in stack_rows}
    guids = {
        _int((by_key.get(decision.key) or {}).get("item_guid"))
        for decision in plan_.decisions
        if decision.route == itemplan.BANK_PERSONAL
        and "; stays banked" not in decision.reason
    }
    return frozenset(guid for guid in guids if guid > 0)


def _learnable_class9(decision, stack) -> bool:
    return (
        stack is not None
        and stack.item_class == itemplan.C_RECIPE
        and (
            decision.goal == itemplan.TRADE_NOW
            or decision.reason.startswith("class book for ")
        )
    )


def _banked_class9(plan_, stack_rows):
    """(decision, stack, row) for placed first-choice banked class-9 stacks."""
    by_key = {stack.key: (stack, row) for stack, row in stack_rows}
    for decision in plan_.decisions:
        if decision.stuck or decision.reason.startswith(itemplan.NO_ROOM):
            continue
        if not itemplan_vendor.chosen_first(decision):
            continue
        stack, row = by_key.get(decision.key, (None, None))
        if stack is not None and stack.item_class == itemplan.C_RECIPE:
            yield decision, stack, row


def class_book_gifts_from_bank(plan_, stack_rows, routes) -> dict:
    """item guid -> taker, for banked class books the plan gives away (#2418).

    The subset of `class9_from_bank` whose first choice is a GIVE to a
    named eligible member, and only while something carries GIVE out.
    A book the holder learns, a trade recipe and a sale never qualify,
    so the bank pass clears room for a confirmed gift and nothing else.
    """
    if itemplan.GIVE not in routes:
        return {}
    out: dict = {}
    for decision, _stack, row in _banked_class9(plan_, stack_rows):
        if (
            decision.route != itemplan.GIVE
            or not decision.target
            or not decision.reason.startswith("class book for ")
        ):
            continue
        guid = _int((row or {}).get("item_guid"))
        if guid > 0:
            out[guid] = decision.target
    return out


def class9_from_bank(plan_, stack_rows, routes) -> dict:
    """item guid -> why, for banked class-9 stacks the plan routes or learns now."""
    out: dict = {}
    for decision, stack, row in _banked_class9(plan_, stack_rows):
        learn_now = (
            decision.route == itemplan.BANK_PERSONAL
            and decision.reason.endswith("; stays banked")
            and _learnable_class9(decision, stack)
        )
        active_route = decision.route in routes and (
            decision.route != itemplan.GIVE or bool(decision.target)
        )
        if not learn_now and not active_route:
            continue
        if decision.route == itemplan.SELL_VENDOR and itemplan_vendor.held_reason(
            decision, stack, row
        ):
            continue
        guid = _int((row or {}).get("item_guid"))
        if guid > 0:
            out[guid] = "the item plan routes %s out of bank (%s)" % (
                decision.name,
                decision.reason,
            )
    return out


def leaving(plan_, stack_rows, routes, family_names=(), guild_names=()) -> dict:
    """item guid -> why, for every stack the plan sends somewhere or learns now.

    `stack_rows` is (stack, row) pairs in the shape `build_stacks` produces,
    `routes` the routes something carries out (`carried_out_routes`). A
    decision counts only when it is the plan's first choice, placed (no
    `NO_ROOM`, not stuck), and for GIVE when the taker is in `family_names`
    or `guild_names`. Learnable carried class-9 stacks also leave the bank
    queue so the bank pass does not store them before recipebook learns them.
    """
    rows_by_key = {stack.key: (stack, row) for stack, row in stack_rows}
    takers = set(family_names or ()) | set(guild_names or ())
    out: dict = {}
    for decision in plan_.decisions:
        if decision.stuck or decision.reason.startswith(itemplan.NO_ROOM):
            continue
        if not itemplan_vendor.chosen_first(decision):
            continue
        stack, row = rows_by_key.get(decision.key, (None, None))
        keep_to_learn = decision.route == itemplan.KEEP_CARRY and _learnable_class9(
            decision, stack
        )
        if decision.route not in routes and not keep_to_learn:
            continue
        if decision.route == itemplan.GIVE and decision.target not in takers:
            continue
        guid = _int((row or {}).get("item_guid"))
        if guid > 0:
            out[guid] = "the item plan routes %s to %s (%s)" % (
                decision.name,
                decision.route,
                decision.reason,
            )
    return out


def build_members(
    names, family, stacks, free_slots, characters, bank_free=None, skills=None
) -> list:
    """One itemplan.Member per name. Carried slots are free plus carried.

    `bank_free` (holder -> free personal bank slots, bank bags included) caps
    the bank route at the room that is really there. The plan keeps
    `BANK_RESERVE` slots free (the bank pass's own `BANK_FREE_RESERVE`), so a
    bank with 2 free takes nothing. The stacks the plan sees are the carried
    ones, so `bank_slots` is the free room itself. A holder missing from a
    mapping that was read has no room. None keeps the 28-slot default.
    """
    out = []
    for name in sorted(str(n) for n in names):
        carried = sum(1 for s in stacks if s.holder == name)
        free = _int((free_slots or {}).get(name), 0)
        class_id, level = (characters or {}).get(name, (0, 1))
        bank = {}
        if bank_free is not None:
            room = max(0, _int(bank_free.get(name), 0))
            bank = {"bank_slots": room}
        out.append(
            itemplan.Member(
                name=name,
                family=family,
                level=level,
                class_id=class_id,
                skills=tuple((skills or {}).get(name, ())),
                carried_slots=max(1, carried + max(0, free)),
                **bank,
            )
        )
    return out


def _opinions(rows, sales, keep_names, bank_keeps, clear) -> dict:
    """pass name -> {(holder, guid): route in the plan's words}."""
    sold = {}
    for c in tuple(bag_pressure.vendor_candidates(rows, keep_names=keep_names)) + tuple(
        sales or ()
    ):
        sold[(str(c.holder), _int(c.item_guid))] = itemplan.SELL_VENDOR
    out = {SALE: sold}
    banks = {}
    for guid, placement in (bank_keeps or {}).items():
        to_guild = str(getattr(placement, "to", "")).lower() == "guild"
        banks[(str(placement.holder), _int(guid))] = (
            itemplan.GUILD_BANK if to_guild else itemplan.BANK_PERSONAL
        )
    out[BANK_PASS] = banks
    clears = {}
    for r in clear or ():
        route = _CLEARANCE_ROUTE.get(str(r.route))
        if route:
            clears[(str(r.stack.holder), _int(r.stack.guid))] = route
    out[CLEARANCE_PASS] = clears
    return out


_ABSENT_NOTE = {
    QUEST_LOG: "quest log",
    WORN_GEAR: "equipped gear verdicts",
    AUCTION_PRICES: "auction prices",
    GUILD_ROSTER: "guild roster",
    GUILD_ROOM: "guild bank room",
    BANK_CONTENTS: "bank contents",
    BINDING: "binding of non-gear rows",
    FIRE_RESISTANCE: "per-item fire resistance",
    BAG_SLOTS: "bag slot capacity",
    RECIPE_RANK: "recipe skill rank",
    ITEM_STATS: "item template stats",
    INSTANCE_SOULBOUND: "item-instance soulbound flags",
    WORN_BAGS: "worn bag sizes",
}


def _verdicts_and_keys(extras: Extras, stacks, characters):
    """The gear verdicts and winning stack keys: given, or worked out from
    worn gear and templates. `(None, None)` when they cannot be known."""
    if extras.gear_verdict is not None:
        return extras.gear_verdict, None
    if extras.drive_unread:
        # A failed equip verdict read keeps every carried gear stack (#3731).
        kept = [s for s in stacks if s.carried and s.gear]
        return (
            {(s.holder, s.entry): "wear" for s in kept},
            frozenset(s.key for s in kept),
        )
    if extras.worn is None or extras.templates is None:
        return None, None
    bag = itemplan_data.verdict_rows(stacks, extras.templates, characters)
    return itemplan_data.upgrade_verdict_selection(
        extras.worn, bag, extras.drive_verdict, by_guid=extras.drive_by_guid
    )


def _verdicts(extras: Extras, stacks, characters):
    """The gear verdicts: given, or worked out from worn gear and templates.

    None when they cannot be known: worn gear or templates were not read.
    """
    return _verdicts_and_keys(extras, stacks, characters)[0]


def _missing(extras: Extras, verdicts=None) -> tuple:
    """What the plan ran without, in words, with the reason a read failed."""
    absent = {
        QUEST_LOG: extras.open_quest_items is None,
        WORN_GEAR: verdicts is None or extras.drive_unread,
        AUCTION_PRICES: not extras.market,
        GUILD_ROSTER: extras.guild_crafters is None,
        GUILD_ROOM: extras.guild_free is None,
        BANK_CONTENTS: extras.bank_free is None,
        BINDING: extras.templates is None or BINDING in extras.unread,
        FIRE_RESISTANCE: extras.templates is None or FIRE_RESISTANCE in extras.unread,
        BAG_SLOTS: extras.templates is None or BAG_SLOTS in extras.unread,
        RECIPE_RANK: extras.templates is None or RECIPE_RANK in extras.unread,
        ITEM_STATS: extras.templates is None
        or extras.worn is None
        or ITEM_STATS in extras.unread,
        INSTANCE_SOULBOUND: extras.instance_soulbound is None
        or INSTANCE_SOULBOUND in extras.unread,
        WORN_BAGS: extras.worn_bags is None,
    }
    out = []
    for name in INPUTS:
        if not absent[name]:
            continue
        why = (extras.unread or {}).get(name)
        text = _ABSENT_NOTE[name]
        out.append("%s [%s]" % (text, why) if why else text)
    return tuple(out)


def _no_room(decision) -> bool:
    """True for a stack the plan could not place anywhere (NO_ROOM)."""
    return decision.reason.startswith(itemplan.NO_ROOM)


def _plan_lines(plan_, members, stacks) -> list:
    """One line per member: free slots now and after the plan."""
    lines = []
    for m in members:
        mine = [s for s in stacks if s.holder == m.name]
        by_route: dict = {}
        for d in plan_.by_holder(m.name):
            by_route[d.route] = by_route.get(d.route, 0) + 1
        routes = ", ".join("%s %d" % kv for kv in sorted(by_route.items()))
        lines.append(
            "%s plan %s: carried stacks %d, carried slots %d, free now %d, "
            "free after %d (%d with no vendor), no room %d, routes %s"
            % (
                PREFIX,
                m.name,
                len(mine),
                m.carried_slots,
                itemplan.free_now(m, mine),
                itemplan.free_after(plan_, m, mine),
                itemplan.free_after(plan_, m, mine, sales=False),
                sum(1 for d in plan_.by_holder(m.name) if _no_room(d)),
                routes or "none",
            )
        )
    return lines


def _said(pass_name, theirs, decision, row, keep_names):
    """What a pass says about a stack when it differs from the plan, else None."""
    if pass_name == SALE:
        sells = theirs == itemplan.SELL_VENDOR
        if sells == (decision.route == itemplan.SELL_VENDOR):
            return None
        if sells:
            return "sells"
        why = bag_pressure.vendor_refusal(row, keep_names) or "not offered"
        return "keeps (%s)" % why
    if theirs is None or theirs == decision.route:
        return None
    return "routes it to %s" % theirs


def _disagreements(plan_, rows_by_key, opinions, keep_names) -> list:
    """(holder, line) per stack and pass where the pass and the plan differ."""
    out = []
    for d in plan_.decisions:
        row = rows_by_key.get(d.key)
        if row is None:
            continue
        guid = _int(row.get("item_guid"))
        for pass_name, opinion in opinions.items():
            said = _said(pass_name, opinion.get((d.holder, guid)), d, row, keep_names)
            if said:
                out.append(
                    (
                        d.holder,
                        "%s disagree %s: %s x%d (guid %s) %s %s, plan %s (%s, %s)"
                        % (
                            PREFIX,
                            d.holder,
                            d.name,
                            d.count,
                            guid,
                            pass_name,
                            said,
                            d.route,
                            d.reason,
                            d.rule,
                        ),
                    )
                )
    return out


def shadow(
    names,
    family,
    rows,
    free_slots,
    *,
    gear_rows=(),
    worn_rows=(),
    sales=(),
    keep_names=(),
    bank_keeps=None,
    clear=(),
    extras: Extras | None = None,
) -> Report:
    """Plan and compare. Pure: no log, no read, no write."""
    extras = extras or Extras()
    rows = list(rows)
    stacks = build_stacks(
        rows,
        gear_rows,
        extras.templates,
        extras.instance_soulbound,
    )
    characters = characters_from_worn(worn_rows)
    members = build_members(
        names,
        family,
        stacks,
        free_slots,
        characters,
        extras.bank_free,
        skills=extras.family_skills,
    )
    verdicts, verdict_keys = _verdicts_and_keys(extras, stacks, characters)
    ctx = _context(
        extras,
        verdicts,
        verdict_keys,
        family=family,
        free_slots=free_slots,
        members=members,
    )
    plan_ = itemplan.plan(stacks, members, ctx)
    rows_by_key = {s.key: r for s, r in zip(stacks, rows, strict=True)}
    opinions = _opinions(rows, sales, keep_names, bank_keeps, clear)
    lines = _plan_lines(plan_, members, stacks)
    pairs = _disagreements(plan_, rows_by_key, opinions, keep_names)
    detail = []
    for m, line in zip(members, lines, strict=True):
        mine = tuple(text for holder, text in pairs if holder == m.name)
        shape = tuple(
            (d.key, d.route, d.target, d.tab, d.reason) for d in plan_.by_holder(m.name)
        )
        detail.append((m.name, line, mine, (line, mine, shape)))
    return Report(
        plan_,
        tuple(lines),
        tuple(text for _holder, text in pairs),
        _missing(extras, verdicts),
        tuple(detail),
        sum(1 for d in plan_.decisions if _no_room(d)),
    )


# member -> (signature, clock when its detail was last written), per family.
_LAST: dict = {}


def reset() -> None:
    """Forget what was logged, so the next tick writes every member in full."""
    _LAST.clear()


def _unread_all(why: str) -> Extras:
    return Extras(unread={name: why for name in INPUTS})


def _log_detail(report, out, family, state, now) -> int:
    """Write each member's plan and disagreement lines when they are news.

    News is a changed plan, or detail not written for REFRESH_SECONDS. Returns
    how many members were written.
    """
    written = 0
    for name, line, disagree, signature in report.detail:
        key = (family, name)
        last = state.get(key)
        if (
            last is not None
            and last[0] == signature
            and now - last[1] < REFRESH_SECONDS
        ):
            continue
        state[key] = (signature, now)
        written += 1
        for text in (line,) + disagree:
            out.info("%s", text)
    return written


def run(
    names,
    family,
    rows,
    free_slots,
    *,
    environ=None,
    logger=None,
    reader=None,
    state=None,
    clock=time.monotonic,
    **facts,
):
    """The economy pass's one call. Off: None. A failure is logged, not raised.

    `reader` (names, family, rows, gear_rows, worn_rows -> Extras) is called
    unless the caller passed `extras`; a reader that raises is logged and the
    plan runs without every input it would have read.
    """
    if not enabled(environ):
        return None
    out = logger or log
    try:
        if "extras" not in facts and reader is not None:
            try:
                facts["extras"] = reader(
                    names,
                    family,
                    rows,
                    facts.get("gear_rows", ()),
                    facts.get("worn_rows", ()),
                )
            except Exception as exc:
                out.exception(
                    "%s input reads failed; the plan runs without them", PREFIX
                )
                facts["extras"] = _unread_all("read failed: %s" % type(exc).__name__)
        report = shadow(names, family, rows, free_slots, **facts)
        written = _log_detail(
            report, out, family, _LAST if state is None else state, clock()
        )
        bigger_bags, fishing_poles = itemplan.kept_for_use(report.plan)
        out.info(
            "%s tick: members %d, stacks %d, disagreements %d, no room %d, "
            "detail written for %d member(s), unchanged %d, "
            "kept for use: bigger bags %d, fishing poles %d, ran without: %s",
            PREFIX,
            len(report.plan.members),
            len(report.plan.decisions),
            len(report.disagreements),
            report.no_room,
            written,
            len(report.detail) - written,
            bigger_bags,
            fishing_poles,
            "; ".join(report.missing) or "nothing",
        )
        return report
    except Exception:
        out.exception(
            "%s shadow failed; the economy pass is unaffected and carries on", PREFIX
        )
        return None
