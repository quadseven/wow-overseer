"""Guild members recover capacity with owned bags or paid vendor bags.

Any member, whatever its role, wears a better bag it already carries: the
guild corps posts its ladder bags to the whole guild (#1591), and wearing
one is not a purchase, so the equip half is not gated on being short of
space.

BUYING IS FOR EVERY ROLE TOO (#2430). Measured on the dev realm 2026-11-13:
of the 162 members of the two guilds outside the families, 36 wore no bag at
all and 52 had an empty bag position, 45 of them carrying a gold or more,
while only the 10 maintenance members of each guild were ever sent to buy.
A raider or summoner short of space buys with its own gold, under the same
reserve.

AND THE BEST BAG THE PURSE ALLOWS, not the cheapest: a member that can spare
a quarter of what it holds above the reserve buys the largest bag in reach at
that price (`choose_offers`).

AND WHAT ONE SEAT CARRIES UNUSED, ANOTHER WEARS (`handovers`): a raid seat's
spare bag is posted to the seat of its guild that wears the least."""

from __future__ import annotations

from dataclasses import dataclass

import bag_market
import bag_pressure
import bag_upgrade
import bankbags
import classic
import guildcorps
import guildjobs
import guildroute


@dataclass(frozen=True)
class Recovery:
    step: guildcorps.Step
    yards: float = 0.0

    @property
    def far(self) -> bool:
        return self.yards > guildroute.TRAINER_WALK_YARDS


def eligible(member: guildjobs.Member, recent=()) -> bool:
    """Whether a member may be sent to buy a bag: any role, short of space."""
    return (
        member.eligible
        and member.online
        and member.alive
        and not member.in_combat
        and member.map_id is not None
        and not classic.stands_outside(member)
        and member.x is not None
        and member.y is not None
        and member.free_slots is not None
        and 0 <= member.free_slots <= bag_pressure.TOWN_RUN_FREE_SLOTS
        and not guildjobs._cooling(member, guildjobs.BAG_ACTION, recent)
    )


def equip_eligible(member: guildjobs.Member, recent=()) -> bool:
    """Whether a member may be told to wear a bag it already carries.

    Wearing is not buying: the bag is already the member's own, no purse
    opens and no vendor walk is asked, so neither the maintenance role
    nor the short-of-space bar on `eligible` applies. The corps posts
    its ladder bags to the whole guild (#1591), and a raider, a summoner
    or a member with room to spare who collected one still needs this
    step to put it on; without it the bag rides as cargo for good.
    Everything else `eligible` asks (a natural member, standing in the
    world, off the bag cooldown) still holds."""
    return (
        member.eligible
        and member.online
        and member.alive
        and not member.in_combat
        and member.map_id is not None
        and not classic.stands_outside(member)
        and member.x is not None
        and member.y is not None
        and not guildjobs._cooling(member, guildjobs.BAG_ACTION, recent)
    )


def without_a_bag(member: guildjobs.Member) -> bool:
    """A raid seat short of space that wears no bag at all: only its backpack."""
    return bool(
        member.role == guildjobs.RAIDER
        and member.bag_slots is not None
        and int(member.bag_slots) <= guildjobs.BACKPACK_SLOTS
        and eligible(member)
    )


def reads(members, offset, limit):
    """(the names to read this pass, the offset for the next pass): the raid
    seats without_a_bag first, then guildjobs.rotate_reads over the rest
    (#3731). Such a seat is full after sixteen stacks, and in turn with every
    member of both guilds it waited for hours. They take at most half the reads,
    so the rotation never stops."""
    first = [m.name for m in members if without_a_bag(m)][: limit // 2]
    rest, offset = guildjobs.rotate_reads(
        [m.name for m in members if m.name not in first], offset, limit - len(first)
    )
    return first + rest, offset


def choose_offers(member: guildjobs.Member, offers) -> tuple:
    """The offers the purchase picks from: the best bag a quarter allows.

    `bag_pressure.bag_purchases` buys the cheapest offer it is handed. Handed
    only the largest bag costing at most `bankbags.PURSE_SHARE`-th of what
    the member holds above its reserve (the cheapest such on a tie), it buys
    that one; when no bag is that cheap, every offer is handed on and the
    cheapest is bought, as before.
    """
    spare = int(member.money) - bag_pressure.bag_reserve(member.level)
    within = [
        o
        for o in offers
        if 0 < o.price and o.slots > 0 and o.price * bankbags.PURSE_SHARE <= spare
    ]
    if not within:
        return tuple(offers)
    return (min(within, key=lambda o: (-o.slots, o.price, o.entry)),)


def upgrade_offer(member: guildjobs.Member, bags, offers):
    """The bag a member with every position full buys to replace its smallest.

    The largest offer the purse pays for above its reserve that beats the
    smallest worn bag by `bag_market.MIN_UPGRADE_GAIN` slots (the cheapest on a
    tie), or None. It needs one free slot for the new bag to land in, as the
    core swaps the smallest bag out when it is put on (wow-overseer#2435)."""
    smallest = bag_market.smallest_worn(bags)
    if smallest is None or int(member.free_slots or 0) < 1:
        return None
    reserve = bag_pressure.bag_reserve(member.level)
    fits = [
        o
        for o in offers
        if o.slots >= smallest + bag_market.MIN_UPGRADE_GAIN
        and bag_pressure.bag_purchase_allowed(member.money, o.price, True, reserve)
    ]
    return min(fits, key=lambda o: (-o.slots, o.price, o.entry)) if fits else None


def wear(member, bags, recent=()):
    """The step on which `member` puts on a bag it carries, or None."""
    moves = bag_upgrade.self_equips([bags]) if equip_eligible(member, recent) else ()
    if not moves:
        return None
    source = guildjobs.source_for(guildjobs.BAG_ACTION, member.name)
    row = guildcorps.Row("bot", moves[0].command, "", source)
    return Recovery(
        guildcorps.Step(
            member.name,
            guildjobs.BAG_ACTION,
            moves[0].entry,
            moves[0].said,
            rows=(row,),
        )
    )


def wears(seats, containers, busy, recent=()) -> dict:
    """name -> the step on which a raid seat puts on a bag it carries, for each
    of `seats` that is not `busy`. All seats are read in every pass, so none
    waits for its turn among the reads of the whole guild (#3731)."""
    have = {b.name: b for b in containers}
    found = {
        m.name: wear(m, have[m.name], recent)
        for m in seats
        if m.name in have and m.name not in busy
    }
    return {name: step for name, step in found.items() if step is not None}


def plan(members, containers, vendors, cap=guildroute.MAIL_RUN_YARDS):
    """One bounded bag step per member; all prices and stock come from the world."""
    inventory = {m.name: m for m in containers}
    steps, notes = {}, []
    for member in sorted(members, key=lambda m: m.name):
        bags = inventory.get(member.name)
        if bags is None:
            continue
        source = guildjobs.source_for(guildjobs.BAG_ACTION, member.name)
        own = wear(member, bags)
        if own is not None:
            steps[member.name] = own
            continue
        if not eligible(member):
            continue
        positions = bag_pressure.open_bag_positions([bags]).get(member.name, 0)
        if positions <= 0:
            upgrade = upgrade_offer(
                member,
                bags,
                [o for v in vendors.get(member.name, ()) for o in v.offers],
            )
            if upgrade is not None:
                step = _upgrade_step(member, upgrade, vendors, cap, source)
                if step is not None:
                    steps[member.name] = step
            continue
        buyer = bag_pressure.BagBuyer(
            member.name, member.level, member.money, positions, member.free_slots
        )
        here = bag_pressure.Standing(member.name, member.map_id, member.x, member.y)
        trip = bag_pressure.bag_vendor_trip(
            [buyer],
            vendors.get(member.name, ()),
            leader=member.name,
            standing={member.name: here},
            max_yards=cap,
        )
        if trip.vendor is None:
            notes.append("%s: %s" % (member.name, trip.why_not))
            continue
        buyer = bag_pressure.BagBuyer(
            member.name,
            member.level,
            member.money,
            positions,
            member.free_slots,
            frozenset(o.entry for o in trip.vendor.offers),
        )
        purchases, refused = bag_pressure.bag_purchases(
            [buyer], choose_offers(member, trip.vendor.offers)
        )
        notes.extend(refused)
        for purchase in purchases:
            steps[member.name] = Recovery(
                guildcorps.Step(
                    member.name,
                    guildjobs.BAG_ACTION,
                    purchase.entry,
                    "%s buys %s for up to %d copper to recover bag space"
                    % (member.name, purchase.name, purchase.price),
                    rows=(
                        guildcorps.Row("buy", purchase.command, "", source),
                        guildcorps.Row("bot", purchase.equip_command, "", source),
                    ),
                    walk=guildcorps.Row(
                        "buy",
                        "walk-to-vendor item:%d%s"
                        % (purchase.entry, guildroute.errand_cap_word(cap)),
                        "",
                        guildjobs.source_for(
                            guildjobs.BAG_ACTION + "-walk", member.name
                        ),
                    ),
                ),
                yards=trip.vendor.yards,
            )
    return steps, tuple(notes)


def _worn_soon(bags) -> tuple:
    """(the sizes `bags`' owner wears once it put on what it carries, the bags
    left over, largest first). An empty position counts as 0."""
    sizes = [b.slots for b in bags.worn]
    sizes += [0] * max(0, bags.positions - len(sizes))
    left = []
    empty = [b for b in bags.carried if b.used == 0 and b.general and b.guid > 0]
    for bag in sorted(empty, key=lambda b: (-b.slots, b.guid)):
        if sizes and bag.slots > min(sizes) and not bags.quiver_next:
            sizes[sizes.index(min(sizes))] = bag.slots
        elif not bag.bound:
            left.append(bag)
    return sizes, left


def unwanted(names, containers) -> set:
    """The guids of the spare bags that none of `names`, the raid seats of one
    guild, would wear: too small to be handed on, so they may be sold (#3731).
    Empty while one of them was not read."""
    read = {b.name: _worn_soon(b) for b in containers if b.name in set(names)}
    if not read or set(names) - set(read):
        return set()
    smallest = min(min(sizes, default=0) for sizes, _ in read.values())
    wanted_from = smallest + (bag_market.MIN_UPGRADE_GAIN if smallest else 1)
    return {b.guid for _, left in read.values() for b in left if b.slots < wanted_from}


def handovers(members, containers, in_post, busy, recent, cap) -> dict:
    """giver -> the walk on which it posts its spare bags to raid seats (#3731).

    A spare is an empty general bag, not bound, that its owner would not wear
    in place of any it wears. The seat with the smallest worn bag comes first
    (none at all before any), then the one with the least room, and it gets the
    largest spare of its guild; a swap has to gain bag_market.MIN_UPGRADE_GAIN
    slots. One bag for a seat at a time: `in_post` names the seats a bag waits
    for in the mail. A letter asks nothing of the seat it goes to, so a `busy`
    seat may get one; the giver has to be free, in the open world and able to
    pay. The seat takes a bag out of its mail before its other letters
    (bridge._post_needed) and puts it on by itself (bag_upgrade.self_equips)."""
    seats = {m.name: m for m in members if m.role == guildjobs.RAIDER}
    read = {b.name: _worn_soon(b) for b in containers if b.name in seats}
    never = {b.name for b in containers if b.quiver_next}
    spares: dict = {}
    for name, (_, left) in read.items():
        giver = seats[name]
        if (
            name not in busy
            and giver.map_id in guildjobs._OPEN_WORLD_MAPS
            and equip_eligible(giver, recent)
        ):
            letters = min(
                guildjobs.MAX_LETTERS, giver.money // guildjobs.POSTAGE_COPPER
            )
            spares.setdefault(giver.guild, []).extend(
                (bag, name) for bag in left[:letters]
            )
    given: dict = {}
    for name in sorted(read, key=lambda n: (min(read[n][0]), sum(read[n][0]), n)):
        smallest = min(read[name][0])
        gain = bag_market.MIN_UPGRADE_GAIN if smallest else 1
        fits = [
            (bag, giver)
            for bag, giver in spares.get(seats[name].guild, ())
            if giver != name and bag.slots >= smallest + gain
        ]
        if name in in_post or name in never or not fits:
            continue
        best = min(fits, key=lambda f: (-f[0].slots, f[1], f[0].guid))
        spares[seats[name].guild].remove(best)
        given.setdefault(best[1], []).append((best[0], name, smallest))
    return {giver: _handover_step(giver, gifts, cap) for giver, gifts in given.items()}


def _handover_step(giver, gifts, cap):
    """The walk to a mailbox and one letter for each (bag, seat, its smallest)."""
    return Recovery(
        guildcorps.Step(
            giver,
            guildjobs.BAG_ACTION,
            gifts[0][0].entry,
            "%s posts %s"
            % (
                giver,
                ", ".join(
                    "its spare %s (%d slots) to %s, whose smallest bag has %d"
                    % (bag.name, bag.slots, seat, smallest)
                    for bag, seat, smallest in gifts
                ),
            ),
            rows=tuple(
                guildcorps.Row(
                    "mail",
                    "send item:%d subject:%s" % (bag.guid, bag.name),
                    seat,
                    guildjobs.source_for(guildjobs.BAG_ACTION, giver),
                )
                for bag, seat, _ in gifts
            ),
            walk=guildcorps.Row(
                "mail",
                guildroute.mailbox_walk_command(cap),
                "",
                guildjobs.source_for(guildjobs.BAG_ACTION + "-walk", giver),
            ),
        )
    )


def _upgrade_step(member, offer, vendors, cap, source):
    """The walk, the buy and the equip rows for a full member's bigger bag."""
    stocking = [v for v in vendors.get(member.name, ()) if offer in v.offers]
    if not stocking:
        return None
    vendor = min(stocking, key=lambda v: (v.yards, v.entry))
    purchase = bag_pressure.BagPurchase(
        buyer=member.name,
        entry=offer.entry,
        name=offer.name,
        slots=offer.slots,
        price=offer.price,
        why="every bag position is full and the smallest worn bag is smaller",
    )
    return Recovery(
        guildcorps.Step(
            member.name,
            guildjobs.BAG_ACTION,
            purchase.entry,
            "%s buys %s for up to %d copper to replace its smallest bag"
            % (member.name, purchase.name, purchase.price),
            rows=(
                guildcorps.Row("buy", purchase.command, "", source),
                guildcorps.Row("bot", purchase.equip_command, "", source),
            ),
            walk=guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s"
                % (purchase.entry, guildroute.errand_cap_word(cap)),
                "",
                guildjobs.source_for(guildjobs.BAG_ACTION + "-walk", member.name),
            ),
        ),
        yards=vendor.yards,
    )
