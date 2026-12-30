"""A family's own mage takes its bag-room errand to a capital's bank.

WHY THIS EXISTS. A family bound in a camp with a mailbox and vendors goes home
for bag room and finds no banker there: what it carries is what a vendor does
not buy, and the nearest bank of its side is a journey the errand's walk never
lands. Its mage may know the portal of a capital on the same continent.

THE MODULE OPENS THE PORTAL. When a leader is sent to a place a spell of the
mage beside it lands at, the module lets the mage cast it, sends the leader
through first, then the others and the mage last (its mage travel). So this
asks for no cast and no click: it says when the errand's aim may become the
capital's banker, and the family has to stand together with a rune in the bag,
or the leader would set off on foot.

PURE. Facts in, one answer out. No MySQL and no clock.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import classreagents
import raidferry
import townerrand

ENV_SWITCH = "TOWN_BANK_PORTAL"

# side -> (portal, teleport) of each capital. Both land at one spot, and only
# the teleport has it in the world's spell_target_position under its own id.
CAPITALS = {
    raidferry.HORDE: ((11417, 3567), (11418, 3563), (11420, 3566)),
    raidferry.ALLIANCE: ((10059, 3561), (11416, 3562), (11419, 3565)),
}

# The module looks for the mage and the party within 40 yards of each other, so
# everybody within half of that of the mailbox is in its sight.
BESIDE_YARDS = 20.0
# How far from the landing a banker may stand: the module's own reach.
LANDING_REACH_YARDS = townerrand.LANDED_YARDS
# The walk a portal has to save is the module's bound, 1000 yards, and some.
MIN_SAVED_YARDS = 1500.0
# A rune and the family's time are not spent on fewer stacks than this, counted
# over the members at the bag floor.
MIN_STACKS = 3


def enabled(environ=None) -> bool:
    """On unless TOWN_BANK_PORTAL is 0, off, false or no."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


@dataclass(frozen=True)
class Facts:
    """One family gathered at its hub, as the bridge read it.

    `mages` are classreagents.Buyer rows of the family's mages. `landings` is
    teleport spell -> {map_id, x, y}, `bankers` portal spell -> the banker spots
    of the family's side near that landing (`townerrand.vendor_stops`), and
    `home_bankers` are those nearest the hub.
    `free_slots` and `deposits` are {member: count}; a member not read is absent.
    """

    side: str
    hub: dict
    names: tuple = ()
    positions: dict = field(default_factory=dict)
    mages: tuple = ()
    landings: dict = field(default_factory=dict)
    bankers: dict = field(default_factory=dict)
    home_bankers: tuple = ()
    free_slots: dict = field(default_factory=dict)
    deposits: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Answer:
    """The banker to aim at and the mage that opens the way, or why not."""

    spot: dict = field(default_factory=dict)
    mage: str = ""
    why: str = ""


def stacks_at_the_floor(free_slots: dict, deposits: dict) -> int:
    """The bank moves planned for the members at the bag floor."""
    return sum(
        int((deposits or {}).get(name) or 0)
        for name, free in (free_slots or {}).items()
        if isinstance(free, int) and 0 <= free <= townerrand.FLOOR_FREE_SLOTS
    )


def all_beside(names, hub: dict, positions: dict) -> bool:
    """Whether the whole family stands where the module sees it as one party."""
    return bool(names) and all(
        townerrand.in_range(hub, (positions or {}).get(name), BESIDE_YARDS)
        for name in names
    )


def _yards(a: dict, b: dict) -> float:
    return math.hypot(
        float(a["x"]) - float(b["x"]),
        float(a["y"]) - float(b["y"]),
    )


def routes(side: str, hub: dict, mages, landings: dict) -> tuple:
    """(mage name, portal, landing) for each capital on the hub's own map that a
    mage of the family can open, the ones without a rune included."""
    out = []
    for portal, teleport in CAPITALS.get(str(side or ""), ()):
        landing = (landings or {}).get(teleport)
        if not landing or int(landing["map_id"]) != int(hub.get("map_id", -1)):
            continue
        for mage in sorted(mages or (), key=lambda m: m.name):
            if portal in mage.known:
                out.append((mage.name, portal, landing))
    return tuple(out)


def decide(facts: Facts) -> Answer:
    """Where the family's portal takes this errand, or the reason it does not."""
    if not all_beside(facts.names, facts.hub, facts.positions):
        return Answer(why="the family does not stand together")
    stacks = stacks_at_the_floor(facts.free_slots, facts.deposits)
    if stacks < MIN_STACKS:
        return Answer(
            why="the bank would take %d stack(s) from the members at the bag "
            "floor, fewer than %d" % (stacks, MIN_STACKS)
        )
    ways = routes(facts.side, facts.hub, facts.mages, facts.landings)
    if not ways:
        return Answer(why="no mage of the family knows a capital's portal here")
    if any(_yards(spot, facts.hub) < MIN_SAVED_YARDS for spot in facts.home_bankers):
        return Answer(why="a banker stands within a walk of the hub")
    runes = {m.name: m.count(classreagents.RUNE_OF_PORTALS) for m in facts.mages}
    best = None
    for mage, portal, landing in ways:
        if runes.get(mage, 0) <= 0:
            continue
        for spot in facts.bankers.get(portal, ()):
            yards = _yards(spot, landing)
            if (
                yards <= LANDING_REACH_YARDS
                and _yards(spot, facts.hub) - yards >= MIN_SAVED_YARDS
                and (best is None or yards < best[0])
            ):
                best = (yards, mage, spot)
    if best is not None:
        return Answer(spot=dict(best[2]), mage=best[1])
    if not any(runes.get(mage, 0) > 0 for mage, _portal, _landing in ways):
        return Answer(why="%s carries no Rune of Portals" % ways[0][0])
    return Answer(why="no banker of the family's side is near a portal's landing")
