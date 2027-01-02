"""The family's bag loop for the approved raid seats (#2609).

WHY IT EXISTS. Read on the dev realm on 2026-11-15 over the approved seats
outside the two families' first groups: a median of 2 free carried slots, 45
seats at 2 or fewer, no stack in any bank. The cause was three gaps at once.

  * THE READ. The guild job read (`_JOB_ITEMS_SQL`) holds only the stacks a
    vendor can buy. About 1,200 of the roughly 3,000 stacks the seats carry
    are quest-class items with no vendor price, so the pass that decides what
    leaves the bags never saw them.
  * THE PLAN. The item plan (itemplan.py) decides, per stack, whether it is
    kept, banked, sold or broken down. It ran for the two families only; the
    guild job sold by `vendorsale`'s own, narrower rule.
  * THE RUNG. The sale step fired when a quarter of the slots were free or
    fewer, once every two hours, and no step banked anything for a seat.

WHAT THIS DOES. For a seat under the plan's trigger (`itemplan.TRIGGER_FREE`
free carried slots) it runs the same plan the family runs, over the seat's
whole bags, and hands the guild job two lists: the stacks the plan sells and
the stacks it banks. `guildjobs.seat_loop_first` turns them into a vendor step
and a banker step on a town stop. Nothing is granted or created: the loop only
moves what the seat already carries, through a vendor and its own bank.

THE SAME GATES. The plan's own gates stand (a quality 3 or better stack waits
for a release, never a bag or a tool, never an item a quest in the log names,
never an epic), `itemplan_vendor` still holds fallback sales until pressure
releases them, and the sell row is written through the bridge's keep and epic
gates like every other sell row. A seat has no guild-bank or gift route here:
the plan is run without guild bank room and without guild crafters, so its
answer for a seat is keep, bank, sell, disenchant or destroy, and only the
sale and the deposit are carried out by this module's caller.

PURE: rows and facts in, a plan and members out. No MySQL, no clock but the
`now` it is given. The bridge supplies the reads.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field, replace

import auction
import bag_pressure
import guildjobs
import itemplan
import itemplan_shadow
import itemplan_vendor
import raidteams
import reagentplan
import bankerloop
import situation

ENV_BANK = "GUILD_SEAT_BANK"
PREFIX = "seat bags:"
# Seconds a seat's plan is kept before it is read and planned again.
REFRESH_SECONDS = 10 * 60
TRIGGER_FREE = itemplan.TRIGGER_FREE


def bank_enabled(environ=None) -> bool:
    """On unless GUILD_SEAT_BANK says off: a deposit that finds no banker in
    reach is refused by the module and asked again later, so it is safe on."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_BANK, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def seats_now(guild: str) -> frozenset:
    """The approved seats of a guild outside its family's first group, by the
    approved name alone."""
    return frozenset(
        s.name for group in raidteams.GROUPS.get(guild, ())[1:] for s in group
    )


def seat_names(guild: str) -> frozenset:
    """The approved seats of a guild outside its family's first group: both the
    approved name and the name held until the rename."""
    out = set()
    for group in raidteams.GROUPS.get(guild, ())[1:]:
        for s in group:
            out.add(s.name)
            if s.was:
                out.add(s.was)
    return frozenset(out)


def is_seat(member) -> bool:
    """An approved raid seat of a guild, a family head excluded (the economy
    pass runs the family's own loop)."""
    return member.role == guildjobs.RAIDER and member.name in seat_names(member.guild)


def is_corps_member(member) -> bool:
    """A guild member outside the families and the approved seats: the
    maintenance, summoner and raider corps. The families' heads (role FAMILY)
    run the economy pass's own loop, and a seat is `is_seat`.

    THE GUILD LOOT POLICY (lootpolicy.py) stops the vendor sale of an uncommon
    or better item, but for a bound piece its holder will never use (#1592), so
    these members' bags would mostly fill. They take the seat loop's route: at the item plan's trigger, on a town stop,
    the plan's deposit at the nearest banker.
    """
    return member.role in (guildjobs.MAINTENANCE, guildjobs.SUMMONER, guildjobs.RAIDER)


def needs_plan(member) -> bool:
    """A seat or corps member in the world with fewer free slots than the
    plan's trigger."""
    return bool(
        (is_seat(member) or is_corps_member(member) or bankerloop.is_banker(member))
        and member.online
        and member.alive
        and member.free_slots is not None
        and int(member.free_slots) < TRIGGER_FREE
    )


@dataclass(frozen=True)
class SeatPlan:
    sales: dict = field(default_factory=dict)  # name -> Carried to sell
    banks: dict = field(default_factory=dict)  # name -> Carried to bank
    destroys: dict = field(default_factory=dict)  # name -> Carried to destroy
    lines: tuple = ()  # one log line per seat that got a plan
    auctions: dict = field(default_factory=dict)  # name -> auction.Sale to list
    lets_go: dict = field(default_factory=dict)  # name -> guids it does not keep


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# The routes that take a stack out of the holder's hands for good.
_LEAVES = frozenset({itemplan.SELL_VENDOR, itemplan.DISENCHANT})


def lets_go(decision) -> bool:
    """May the sale rules be asked about this stack, as far as the plan goes?

    False for one it wears, gives, lists or has a place for. Stock past a full
    share is let go. So is a stack whose only place was its holder's own bank
    with no room there: the plan banks a wearable piece unjudged, as a second
    set, and with a full bank it stayed in the bags for good (#1592)."""
    if decision.stuck:
        return tuple(decision.options) == (itemplan.BANK_PERSONAL,)
    if decision.route not in _LEAVES:
        return False
    return itemplan_vendor.chosen_first(decision) or decision.options[0] in _LEAVES


def carried_of(row) -> guildjobs.Carried:
    """The guild job's Carried for an economy-pass carried row."""
    return guildjobs.Carried(
        guid=_int(row.get("item_guid")),
        entry=_int(row.get("entry")),
        count=max(1, _int(row.get("count"), 1)),
        item_class=_int(row.get("item_class")),
        quality=_int(row.get("quality"), 1),
        sell_price=max(0, _int(row.get("sell_price"))),
        name=str(row.get("name") or ""),
    )


# The free places a raid seat's sale trip aims for (#3731): a dungeon fills
# itemplan_vendor.RELEASE_TARGET_FREE, and the seat was full again after one.
SEAT_TARGET_FREE = 24


def sale_pressure(names, free_slots) -> dict:
    """name -> places its held sales still free (itemplan_vendor.pressure_for):
    up to SEAT_TARGET_FREE for a raid seat."""
    seats = _all_seat_names()
    others = [n for n in names if n not in seats]
    return {
        **itemplan_vendor.pressure_for(others, free_slots, None),
        **itemplan_vendor.pressure_for(
            [n for n in names if n in seats], free_slots, None, SEAT_TARGET_FREE
        ),
    }


def plan_for(
    names,
    family,
    rows,
    free_slots,
    extras,
    gear_rows=(),
    worn_rows=(),
    keep_names=(),
) -> SeatPlan:
    """What the item plan sells and banks for these seats.

    `rows` and `extras` are what the economy pass reads for the family
    (`_fetch_vendor_items`, `itemplan_reads.read`), read for the seats. The
    guild bank and the guild's crafters are left out of the plan's world: a
    seat has no gift or guild deposit here, so those routes must not be
    chosen and then left undone.
    """
    names = sorted({str(n) for n in names})
    mine = [r for r in rows if str(r.get("holder")) in names]
    if not names or not mine:
        return SeatPlan()
    # A raid seat has no guild-bank deposit route, so the guild bank does not
    # count against its full-banks surplus gear exit (#3731): under BAG_FLOOR
    # with personal bank read and full is enough.
    extras = replace(
        extras,
        guild_free={},
        guild_crafters=(),
        guild_bank_full=True,
        seat_mode=True,
    )
    report = itemplan_shadow.shadow(
        names,
        family,
        mine,
        free_slots,
        gear_rows=gear_rows,
        worn_rows=worn_rows,
        keep_names=keep_names,
        extras=extras,
    )
    stacks = itemplan_shadow.build_stacks(
        mine, gear_rows, extras.templates, extras.instance_soulbound
    )
    pairs = list(zip(stacks, mine, strict=True))
    row_of = {stack.key: row for stack, row in pairs}
    sales = itemplan_vendor.sales_for(
        report.plan,
        pairs,
        keep_names=keep_names,
        held=[],
        pressure=sale_pressure(names, free_slots),
        only_kept=False,
    )
    sold: dict = {}
    for sale in sales:
        row = row_of.get(sale.key)
        if row is not None:
            sold.setdefault(sale.holder, []).append(carried_of(row))
    banked: dict = {}
    destroyed: dict = {}
    free_to_go: dict = {name: set() for name in names}
    for d in report.plan.decisions:
        if d.from_loc in itemplan.CARRIED and d.key in row_of and lets_go(d):
            guid = _int(row_of[d.key].get("item_guid"))
            free_to_go.setdefault(d.holder, set()).add(guid)
        if d.route not in (itemplan.BANK_PERSONAL, itemplan.DESTROY):
            continue
        if d.from_loc not in itemplan.CARRIED:
            continue
        if d.stuck or d.reason.startswith(itemplan.NO_ROOM):
            continue
        row = row_of.get(d.key)
        if row is None:
            continue
        into = banked if d.route == itemplan.BANK_PERSONAL else destroyed
        into.setdefault(d.holder, []).append(carried_of(row))
    if extras.destroy_starter:
        _release_starters(mine, free_slots, keep_names, sold, banked, destroyed)
    auctions = auction_sales(report.plan, row_of, stacks, extras, names)
    lines = tuple(
        "%s %s: %d free slot(s), the plan sells %d stack(s), banks %d and destroys %d"
        % (
            PREFIX,
            name,
            _int((free_slots or {}).get(name)),
            len(sold.get(name, ())),
            len(banked.get(name, ())),
            len(destroyed.get(name, ())),
        )
        for name in names
        if sold.get(name) or banked.get(name) or destroyed.get(name)
    )
    return SeatPlan(
        {k: tuple(v) for k, v in sold.items()},
        {k: tuple(v) for k, v in banked.items()},
        {k: tuple(v) for k, v in destroyed.items()},
        lines,
        auctions,
        {k: frozenset(v) for k, v in free_to_go.items()},
    )


def _release_starters(rows, free_slots, keep_names, sold, banked, destroyed) -> None:
    """Move each grey quest starter of a raid seat under the bag floor to its
    destroys (#3731).

    The families' heads let these go already (`bag_pressure.destroy_candidates`
    with `allow_starter`): an unpriced starter of a quest far below its holder's
    level, that no quest in its log names. No vendor buys one and the seats'
    banks are full of them, so in a seat's bags it held its place for good. The
    caller asks only while the running module takes `allow:starter`."""
    seats = _all_seat_names()
    short = [
        r
        for r in rows
        if r.get("grey_starter")
        and str(r.get("holder")) in seats
        and _int((free_slots or {}).get(str(r.get("holder"))), itemplan.BAG_FLOOR)
        < itemplan.BAG_FLOOR
    ]
    row_of = {_int(r.get("item_guid")): r for r in short}
    for go in bag_pressure.destroy_candidates(short, keep_names, allow_starter=True):
        if not go.allow_starter:
            continue
        for plan in (sold, banked, destroyed):
            plan[go.holder] = [
                c for c in plan.get(go.holder, ()) if c.guid != go.item_guid
            ]
        flags = "allow:bound allow:starter" if go.allow_bound else "allow:starter"
        destroyed[go.holder].append(
            replace(carried_of(row_of[go.item_guid]), destroy_flags=flags)
        )


def _all_seat_names() -> frozenset:
    return frozenset().union(*(seat_names(guild) for guild in raidteams.GROUPS))


def auction_sales(plan, row_of, stacks, extras, names, environ=None) -> dict:
    """name -> the `auction.Sale`s the item plan routes to the auction house.

    The same judgement the family's `_itemplan_auction` makes, at the plan's
    own price: the house's lowest live unit price when it has one, else four
    times the vendor price for a stack the plan lists at the vendor quote.
    Only while ITEMPLAN_AUCTION is on, the switch the family's listing rides.
    """
    if not itemplan_shadow.auction_enabled(environ):
        return {}
    by_key = {stack.key: stack for stack in stacks}
    needed = reagentplan.needed_entries(getattr(extras, "craft_plans", ()))
    candidates = []
    for d in plan.decisions:
        if d.route != itemplan.AUCTION or d.from_loc not in itemplan.CARRIED:
            continue
        stack, row = by_key.get(d.key), row_of.get(d.key)
        if stack is None or row is None or not stack.tradable or d.stuck:
            continue
        if d.entry in needed:
            continue
        quote = (extras.market or {}).get(d.entry)
        unit_vendor = auction.vendor_quote(stack.sell, 1)[1]
        price = (
            int(quote[0])
            if quote
            else unit_vendor
            if d.target == itemplan.LIST_AT_VENDOR_QUOTE
            else 0
        )
        if not price:
            continue
        candidates.append(
            {
                "holder": d.holder,
                "item_guid": _int(row.get("item_guid")),
                "entry": d.entry,
                "label": d.name,
                "quality": stack.quality,
                "binding": "none",
                "quest_item": False,
                "sell_price": stack.sell,
                "market_price": price,
                "count": d.count,
            }
        )
    out: dict = {}
    seats = set(names)
    for sale in auction.plan_sales(
        [c for c in candidates if c["holder"] in seats], max_items=10**6
    ):
        out.setdefault(sale.candidate.holder, []).append(sale)
    return {k: tuple(v) for k, v in out.items()}


def nearest_banker(member, spots, cap):
    """The banker spawn on the member's map nearest it, within `cap` yards, of
    its own side or neutral (#4506): the module refuses the walk to a banker of
    the other side, and the bags stay full."""
    return _nearest_spot(
        member,
        [s for s in spots or () if situation.deals_with(s.enemy_group, member.race)],
        cap,
    )


def _other_side_only(members, banks, spots, cap) -> tuple:
    """One line per member of `banks` (name -> its planned deposits) that is
    not sent because every banker in reach serves the other side."""
    return tuple(
        "%s %s is not sent to bank %d stack(s): every banker within %d yards "
        "serves the other side" % (PREFIX, m.name, len(banks[m.name]), int(cap))
        for m in members
        if banks.get(m.name)
        and nearest_banker(m, spots, cap) is None
        and _nearest_spot(m, spots, cap) is not None
    )


def _nearest_spot(member, spots, cap):
    """The spot on the member's map nearest it, within `cap` yards, or None."""
    if member.map_id is None or member.x is None or member.y is None:
        return None
    best, best_yards = None, None
    for spot in spots or ():
        if int(spot.map_id) != int(member.map_id):
            continue
        yards = math.hypot(float(member.x) - spot.x, float(member.y) - spot.y)
        if yards <= float(cap) and (best_yards is None or yards < best_yards):
            best, best_yards = spot, yards
    return best


def nearest_auctioneer(member, counters, cap):
    """The auctioneer spawn on the member's map nearest it within `cap` yards
    whose house the member's team can shop in (auction.counter_house). `counters` is (Spot, faction)."""
    if member.map_id is None or member.x is None or member.y is None:
        return None
    team = auction.team_of(member.race)
    best, best_yards = None, None
    for spot, faction in counters or ():
        if int(spot.map_id) != int(member.map_id):
            continue
        if not auction.counter_house(team, int(faction)):
            continue
        yards = math.hypot(float(member.x) - spot.x, float(member.y) - spot.y)
        if yards <= float(cap) and (best_yards is None or yards < best_yards):
            best, best_yards = spot, yards
    return best


def attach(members, seat_plan, bankers, cap, bank=True, auctioneers=()) -> list:
    """The members, each seat carrying its plan and its nearest banker."""
    out = []
    for m in members:
        sales = seat_plan.sales.get(m.name, ())
        banks = seat_plan.banks.get(m.name, ()) if bank else ()
        destroys = seat_plan.destroys.get(m.name, ())
        listings = seat_plan.auctions.get(m.name, ())
        free_to_go = seat_plan.lets_go.get(m.name, frozenset())
        if not (sales or banks or destroys or listings or free_to_go):
            out.append(m)
            continue
        out.append(
            replace(
                m,
                plan_sales=tuple(sales),
                plan_bank=tuple(banks),
                plan_destroy=tuple(destroys),
                plan_lets_go=frozenset(free_to_go),
                banker=nearest_banker(m, bankers, cap) if banks else None,
                plan_auctions=tuple(listings),
                auctioneer=nearest_auctioneer(m, auctioneers, cap)
                if listings
                else None,
            )
        )
    return out


def attach_gifts(members, banked, bankers_for, cap, gifts=()) -> list:
    """The members, each with what it is to take out of its own bank for a raid
    seat (#4768), and none banking a gift again. `banked` and `gifts` are
    (holder, item guid) pairs. The roster's own bank pass serves the family."""
    guids: dict = {}
    for name, guid in sorted(banked):
        guids.setdefault(name, []).append(guid)
    going = [m for m in members if m.name in guids and m.role != guildjobs.FAMILY]
    spots = _spots_for(going, guids, bankers_for)
    names = {m.name for m in going}
    out = []
    for m in members:
        if any((m.name, int(c.guid)) in gifts for c in m.plan_bank):
            kept = tuple(c for c in m.plan_bank if (m.name, int(c.guid)) not in gifts)
            m = replace(m, plan_bank=kept)
        if m.name in names:
            spot = m.banker or nearest_banker(m, spots, cap)
            m = replace(m, banked_gifts=tuple(guids[m.name]), banker=spot)
        out.append(m)
    return out


def attach_tools(members, banked, bankers_for, cap) -> list:
    """The members, each with its own class tools that lie in its bank, as
    (holder, item guid) pairs. The roster's own bank pass serves the family."""
    guids: dict = {}
    for name, guid in sorted(banked):
        guids.setdefault(name, []).append(guid)
    going = [m for m in members if m.name in guids and m.role != guildjobs.FAMILY]
    spots = _spots_for(going, guids, bankers_for)
    names = {m.name for m in going}
    return [
        replace(
            m,
            banked_tools=tuple(guids[m.name]),
            banker=m.banker or nearest_banker(m, spots, cap),
        )
        if m.name in names
        else m
        for m in members
    ]


def attach_muster_fire(members, own_banked, bankers_for, cap) -> list:
    """Attach a mustering Molten Core seat's own banked fire-resistance guids
    when a banker is reachable on its way (within `cap` on its current map),
    and keep those pieces out of `plan_bank` (#4750)."""
    guids: dict = {}
    for name, guid in sorted(own_banked or ()):
        guids.setdefault(name, []).append(int(guid))
    going = [m for m in members if m.name in guids]
    spots = _spots_for(going, guids, bankers_for) if going else []
    out = []
    for m in members:
        if m.name not in guids:
            out.append(m)
            continue
        mine = set(guids[m.name])
        if any(int(c.guid) in mine for c in m.plan_bank):
            kept = tuple(c for c in m.plan_bank if int(c.guid) not in mine)
            m = replace(m, plan_bank=kept)
        spot = nearest_banker(m, spots, cap)
        if spot is not None:
            m = replace(m, muster_fire_banked=tuple(guids[m.name]), banker=spot)
        out.append(m)
    return out


def _keep_carried_herbs_out_of_bank(m):
    """Keep carried starved herbs (>= STARVED_HERB_POST_MIN) out of plan_bank
    so a stack withdrawn on pass 1 is posted on pass 2 rather than re-banked."""
    if m.role == guildjobs.FAMILY or getattr(m, "raid_called", False):
        return m
    if not m.starved_herbs or not m.plan_bank:
        return m
    if (
        guildjobs._starved_herb_total(m, m.starved_herbs)
        < guildjobs.STARVED_HERB_POST_MIN
    ):
        return m
    kept = tuple(c for c in m.plan_bank if int(c.entry) not in m.starved_herbs)
    return replace(m, plan_bank=kept) if len(kept) != len(m.plan_bank) else m


def _can_fetch_herbs(m, by_name, counts) -> bool:
    return (
        m.role != guildjobs.FAMILY
        and m.name in by_name
        and counts.get(m.name, 0) >= guildjobs.STARVED_HERB_POST_MIN
        and guildjobs._in_capital(m)
        and not getattr(m, "raid_called", False)
    )


def attach_herbs(members, banked_herbs, bankers_for, cap) -> list:
    """Attach starved-herb personal-bank guids for off-roster members who are
    already in a capital with a bank and hold at least STARVED_HERB_POST_MIN
    starved herbs in bank (#2410 Slice 3b)."""
    by_name: dict = {}
    counts: dict = {}
    for name, guid, count in sorted(banked_herbs or ()):
        by_name.setdefault(str(name), []).append(int(guid))
        counts[str(name)] = counts.get(str(name), 0) + int(count or 0)
    going = [m for m in members if _can_fetch_herbs(m, by_name, counts)]
    spots = _spots_for(going, by_name, bankers_for) if going else []
    going_names = {m.name for m in going}
    out = []
    for m in members:
        m = _keep_carried_herbs_out_of_bank(m)
        if m.name not in going_names:
            out.append(m)
            continue
        mine = set(by_name[m.name])
        if any(int(c.guid) in mine for c in m.plan_bank):
            kept = tuple(c for c in m.plan_bank if int(c.guid) not in mine)
            m = replace(m, plan_bank=kept)
        spot = m.banker or nearest_banker(m, spots, cap)
        if spot is not None:
            m = replace(m, banked_herbs=tuple(by_name[m.name]), banker=spot)
        out.append(m)
    return out


class Memo:
    """Each seat's last plan, so the whole bags are read and planned at most
    once in REFRESH_SECONDS per seat, not on every guild job pass."""

    def __init__(self):
        self._at: dict = {}
        self._plan: dict = {}

    def fresh(self, name, now) -> bool:
        return name in self._at and now - self._at[name] < REFRESH_SECONDS

    def keep(self, names, seat_plan, now) -> None:
        for name in names:
            self._at[name] = now
            self._plan[name] = (
                seat_plan.sales.get(name, ()),
                seat_plan.banks.get(name, ()),
                seat_plan.destroys.get(name, ()),
                seat_plan.auctions.get(name, ()),
                seat_plan.lets_go.get(name, frozenset()),
            )

    def merged(self, names, seat_plan) -> SeatPlan:
        sales = dict(seat_plan.sales)
        banks = dict(seat_plan.banks)
        destroys = dict(seat_plan.destroys)
        listings = dict(seat_plan.auctions)
        free_to_go = dict(seat_plan.lets_go)
        for name in names:
            if name in sales or name in banks or name in destroys or name in listings:
                continue
            old = self._plan.get(name)
            if old is None:
                continue
            free_to_go.setdefault(name, old[4])
            if old[0]:
                sales[name] = old[0]
            if old[1]:
                banks[name] = old[1]
            if old[2]:
                destroys[name] = old[2]
            if old[3]:
                listings[name] = old[3]
        return SeatPlan(sales, banks, destroys, seat_plan.lines, listings, free_to_go)


def relieve(
    members, read, bankers_for, cap, now, memo, environ=None, auctioneers_for=None
):
    """(members with the seats' plans attached, log lines).

    `read(names)` returns (family, rows, free_slots, extras, gear_rows,
    worn_rows, keep_names) for those seats, or None when the reads failed;
    `bankers_for(map_ids)` returns the banker Spots on those maps. A seat
    planned inside REFRESH_SECONDS keeps its last plan and is not read again.
    The seats' plan is carried out only while the vendor route is on
    (`itemplan_vendor.enabled`), the same switch the family's sale rides.
    """
    if not itemplan_vendor.enabled(environ):
        return list(members), ()
    seats = [m for m in members if needs_plan(m)]
    plan, fresh = _planned(seats, read, now, memo)
    bank = bank_enabled(environ)
    spots = _spots_for(seats, plan.banks, bankers_for) if bank else ()
    lines = (*fresh.lines, *_other_side_only(seats, fresh.banks, spots, cap))
    counters = ()
    if auctioneers_for is not None and plan.auctions:
        counters = _spots_for(seats, plan.auctions, auctioneers_for)
    return attach(members, plan, spots, cap, bank, counters), lines


def _planned(members, read, now, memo):
    """(the plan for these members, the part of it planned on this call): a
    member planned inside REFRESH_SECONDS keeps its last plan and is not read
    again, and a failed read plans nothing new. Log lines are said off the
    second, so each is said once per plan and not on every pass."""
    due = [m for m in members if not memo.fresh(m.name, now)]
    fresh_plan = SeatPlan()
    if due:
        got = read([m.name for m in due])
        if got is not None:
            family, rows, free_slots, extras, gear_rows, worn_rows, keep = got
            fresh_plan = plan_for(
                [m.name for m in due],
                family,
                rows,
                free_slots,
                extras,
                gear_rows,
                worn_rows,
                keep,
            )
            memo.keep([m.name for m in due], fresh_plan, now)
    plan = memo.merged(
        [m.name for m in members if m.name not in {d.name for d in due}], fresh_plan
    )
    return plan, fresh_plan


def _spots_for(members, planned, spots_for):
    """The spots on the maps of the members `planned` names, none when it
    names nobody placed."""
    if not planned:
        return ()
    maps = sorted(
        {int(m.map_id) for m in members if m.name in planned and m.map_id is not None}
    )
    return spots_for(maps) if maps else ()


def sale_plans(members, read, now, memo, environ=None):
    """(name -> the stacks the plan sells, log lines) for the members
    `bank_plans` serves, from the same plan and memo; nothing is read while the
    vendor route is off (#1813)."""
    if not itemplan_vendor.enabled(environ):
        return {}, ()
    plan, fresh = _planned(list(members), read, now, memo)
    return dict(plan.sales), fresh.lines


def bank_plans(members, read, bankers_for, cap, now, memo, environ=None):
    """(name -> (the stacks the plan banks, the nearest banker or None), log
    lines) for members a caller has already judged short of room (#3995).

    The seat loop's plan for a member that holds no seat: a quester at its
    sale floor is planned over its whole bags exactly as a seat is
    (`plan_for`, the same memo and the same switches), and only the deposit
    half is handed back, because its sale and destroy steps are its own
    pass's. Nothing is read while the vendor route or the bank switch is
    off, and a member the plan banks nothing for is left out."""
    if not itemplan_vendor.enabled(environ) or not bank_enabled(environ):
        return {}, ()
    members = list(members)
    plan, fresh = _planned(members, read, now, memo)
    spots = _spots_for(members, plan.banks, bankers_for)
    lines = (*fresh.lines, *_other_side_only(members, fresh.banks, spots, cap))
    return (
        {
            m.name: (tuple(plan.banks[m.name]), nearest_banker(m, spots, cap))
            for m in members
            if plan.banks.get(m.name)
        },
        lines,
    )
