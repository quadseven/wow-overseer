"""The fire resistance set a Molten Core seat wears for its raid (#4750).

equipscore.mc_fire_set picks the best set a tank or healer already carries.
This file decides who is told to wear it, and when: once per raid evening,
while the family's Molten Core order gathers or runs. mod-overseer answers
`wear-outfit`, holds the set through the raid and gives the former set back by
itself. What a hold names, worn or waiting in the bags, is not goods; the
bridge reads `keep_rows` into the list its disposal writers ask.

Pure: the bridge reads the rows and writes the orders.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import equipscore
import fireplan
import guildrun

VERB = "wear-outfit"
SOURCE = "fire-outfit"
KEYWORD = "moltencore"
CYCLE_SECONDS = 120.0
# The module ends a hold after this long, so an older answer is another evening.
EVENING_SECONDS = 6 * 3600
WAIT_SECONDS = 300
MAX_ASKS = 10
COMMAND_CHARS = 255  # overseer_command.command

BACK = 16  # item_template.InventoryType; its subclass is cloth for everybody
ARMOUR_TYPES = (fireplan.CLOTH, fireplan.LEATHER, fireplan.MAIL, fireplan.PLATE)

# The seats walk to the door from ASSEMBLE on; before it the order only waits.
PHASES = guildrun.RAID_SEAT_PROGRESS_PHASES | {"ASSEMBLE"}

# The module's refusals that pass by themselves (OverseerOutfit::WearRefusal),
# and the command drain's own answer for a character that is away.
PASSING = (
    "the character is in combat",
    "the character is dead",
    "the character is not in the world",
    "target not online",
    "the former set is still on its way back",
    "the server refused at least one piece",
)
OPEN = frozenset({"pending", "claimed", "verifying"})

ASK = "ask"
WEARS = "wears"
WAITS = "waits"
DONE = "done"
NONE = "none"
REFUSED = "refused"

_PIECE = re.compile(r"(?<!\S)\d+:(\d+)(?!\S)")


@dataclass(frozen=True)
class Seat:
    family: str
    name: str
    role: str  # a fireplan.FIRE_TARGET key
    order_seconds: int  # how long the raid order has stood


@dataclass(frozen=True)
class Verdict:
    family: str
    name: str
    state: str
    command: str = ""
    why: str = ""
    banked: int = 0


def role_of(row) -> str:
    if row.get("role") == "healer":
        return fireplan.HEALER
    if row.get("role") != "tank":
        return ""
    return fireplan.MAIN_TANK if row.get("duty") == "main tank" else fireplan.TANK


def _gathers(row) -> bool:
    age = row.get("phase_age_seconds")
    return (
        str(row.get("latest_phase") or "").upper() in PHASES
        and age is not None
        and int(age) < EVENING_SECONDS
    )


def seats(rows, orders: dict) -> list:
    """The seats with a fire target whose raid gathers or runs.

    `orders` is family -> seconds its Molten Core order has stood."""
    return [
        Seat(row["family"], row["name"], role_of(row), int(orders[row["family"]]))
        for row in rows
        if row["family"] in orders and role_of(row) and _gathers(row)
    ]


def _command(family: str, chosen) -> str:
    """The order for the (slot, row) pairs. Worn pieces are named so that they
    are held too, and are the ones left out of a text that is too long."""
    chosen = sorted(chosen, key=lambda pair: pair[0])
    kept = [pair for pair in chosen if not _moves(pair)]
    while True:
        words = " ".join("%d:%d" % (slot, row["item_guid"]) for slot, row in chosen)
        text = "%s %s for %s" % (VERB, words, family)
        if len(text) <= COMMAND_CHARS or not kept:
            return text
        chosen.remove(kept.pop())


def _moves(pair) -> bool:
    slot, row = pair
    return row.get("equipment_slot") != slot


def _again(seat, rows, held):
    """What this evening's earlier orders say: a Verdict, or None to plan."""
    if any(r["status"] in OPEN for r in rows):
        return Verdict(seat.family, seat.name, WAITS)
    last = min(rows, key=lambda r: int(r["age_seconds"]))
    if last["status"] == "delivered":
        return Verdict(seat.family, seat.name, DONE if held is None else WEARS)
    why = str(last["detail"] or "") or "no reason given"
    if (
        not why.startswith(PASSING)
        or len(rows) >= MAX_ASKS
        or int(last["age_seconds"]) < WAIT_SECONDS
    ):
        return Verdict(seat.family, seat.name, REFUSED, why=why)
    if held is not None:
        # Partly on: the module takes the same set again and no other.
        return Verdict(seat.family, seat.name, ASK, last["command"])
    return None


def fits(role, wearer, row) -> bool:
    """What the planner, which counts fire resistance alone, must not trade
    away: a seat's weapon, for its healing or threat, and a tank's armour type
    (fireplan.wears). Shield, held off hand and wand are free."""
    if row.get("equipment_slot") is not None:
        return True
    if row["item_class"] != fireplan.ARMOUR:
        return row["inventory_type"] not in equipscore.HAND_TYPES
    return (
        role == fireplan.HEALER
        or row["inventory_type"] == BACK
        or row["item_subclass"] not in ARMOUR_TYPES
        or row["item_subclass"] == fireplan.ARMOUR_OF_CLASS.get(wearer.class_id)
    )


def _judge(seat, wearer, owned, banked, held, asks, book=None) -> Verdict:
    limit = min(EVENING_SECONDS, seat.order_seconds)
    recent = [r for r in asks if int(r["age_seconds"]) < limit]
    if held:
        return Verdict(seat.family, seat.name, WAITS)
    if recent:
        said = _again(seat, recent, held)
        if said is not None:
            return said
    elif held is not None:
        return Verdict(seat.family, seat.name, WEARS)
    if wearer is None:
        return Verdict(seat.family, seat.name, REFUSED, why="its class is not readable")
    owned = [row for row in owned if fits(seat.role, wearer, row)]
    banked = [row for row in banked if fits(seat.role, wearer, row)]
    in_bank = {row["item_guid"] for row in banked}
    best = equipscore.mc_fire_set(seat.role, wearer, [*owned, *banked], book=book)
    better = sum(row["item_guid"] in in_bank for _slot, row in best)
    chosen = equipscore.mc_fire_set(seat.role, wearer, owned, book=book)
    if not chosen:
        return Verdict(seat.family, seat.name, NONE, banked=better)
    if not any(map(_moves, chosen)):
        return Verdict(seat.family, seat.name, WEARS, banked=better)
    return Verdict(
        seat.family, seat.name, ASK, _command(seat.family, chosen), banked=better
    )


def own_banked(seats: dict, wearers: dict, gear, banked, book=None) -> set:
    """(name, item_guid) pairs in each seat's personal bank that belong to its
    best Molten Core fire resistance set (#4750)."""
    owned_by = _of(gear, "holder")
    banked_by = _of(banked, "holder")
    out = set()
    for name, role in (seats or {}).items():
        wearer = wearers.get(name)
        if wearer is None or role not in fireplan.FIRE_TARGET:
            continue
        owned = [r for r in owned_by.get(name, []) if fits(role, wearer, r)]
        in_bank_rows = [r for r in banked_by.get(name, []) if fits(role, wearer, r)]
        if not in_bank_rows:
            continue
        in_bank = {int(r["item_guid"]) for r in in_bank_rows}
        best = equipscore.mc_fire_set(role, wearer, [*owned, *in_bank_rows], book=book)
        for _slot, row in best:
            guid = int(row["item_guid"])
            if guid in in_bank:
                out.add((name, guid))
    return out


def _of(rows, column: str) -> dict:
    out: dict = {}
    for row in rows:
        out.setdefault(str(row[column]), []).append(row)
    return out


def plan(seated, wearers: dict, gear, banked, holds: dict, asks, book=None) -> list:
    """One Verdict per seat.

    `gear` is what the seats wear and carry, `banked` what is in their own
    banks, `holds` name -> whether the former set is on its way back, `asks`
    their `wear-outfit` rows with an age."""
    gear, banked, asks = _of(gear, "holder"), _of(banked, "holder"), _of(asks, "name")
    return [
        _judge(
            seat,
            wearers.get(seat.name),
            gear.get(seat.name, []),
            banked.get(seat.name, []),
            holds.get(seat.name),
            asks.get(seat.name, []),
            book=book,
        )
        for seat in seated
    ]


def lines(verdicts) -> list:
    """One line per family."""
    out = []
    for family, group in sorted(_of([vars(v) for v in verdicts], "family").items()):
        count = {
            state: sum(v["state"] == state for v in group)
            for state in (WEARS, ASK, WAITS, DONE, NONE)
        }
        text = (
            "%s: %d seats have a fire target, %d wear their set, %d asked now, "
            "%d wait, %d are done, %d carry no fire piece"
            % (family, len(group), *count.values())
        )
        refused = ["%(name)s (%(why)s)" % v for v in group if v["state"] == REFUSED]
        if refused:
            text += "; refused: " + ", ".join(refused)
        better = ["%(name)s %(banked)d" % v for v in group if v["banked"]]
        if better:
            text += "; better pieces in the bank: " + ", ".join(better)
        out.append(text)
    return out


def keep_rows(holds, orders, worn) -> list:
    """keep.from_rows rows for what an outfit hold must find again.

    `holds` are overseer_outfit_hold rows, `orders` the open `wear-outfit` rows
    and `worn` what characters wear: until the hold is written, everything a
    character with an open order wears may become its former set."""
    out = []
    for hold in holds:
        for guid in _PIECE.findall("%s %s" % (hold["pieces"], hold["former"])):
            out.append((hold["name"], guid))
    for order in orders:
        out += [(order["name"], guid) for guid in _PIECE.findall(order["command"])]
    names = {order["name"] for order in orders}
    out += [(row["name"], row["item_guid"]) for row in worn if row["name"] in names]
    return [
        {"character_name": name, "item_entry": 0, "item_guid": int(guid)}
        for name, guid in out
        if int(guid)
    ]
