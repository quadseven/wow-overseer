"""Which Molten Core seat an unbound fire resistance piece goes to (#4768).

gearrouting judges by the spec score, where fire resistance has no weight, so
such a piece stayed with whoever looted it. This plans it first: the tank or
healer seat of the same guild whose own fire set (equipscore.mc_fire_set, by
fireoutfit's armor and weapon rules) gains most, on a tie the one with less.
What a seat's own best set names stays with it, bound or not.

Pure: rows in, routes for gearroutingexec out.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import armory
import bag_pressure
import disposition
import equipscore
import fireoutfit
import fireplan
import gearrouting
import guildreach


@dataclass(frozen=True)
class Gifts:
    routes: tuple = ()
    held: frozenset = frozenset()  # item guids that stay with their seat
    from_bank: dict = field(default_factory=dict)  # item guid -> the seat


def _guid(row) -> int:
    return int(row["item_guid"])


def _fire(row, book=None) -> int:
    return armory.fire_resistance(row, book)


def _best(role, wearer, rows, book=None) -> tuple:
    """(guids, fire resistance) of the best set `rows` make for the seat."""
    usable = [row for row in rows if fireoutfit.fits(role, wearer, row)]
    chosen = [
        row for _slot, row in equipscore.mc_fire_set(role, wearer, usable, book=book)
    ]
    return {_guid(row) for row in chosen}, sum(_fire(r, book) for r in chosen)


def _free(row, held, handed, keep_names, book=None) -> bool:
    return (
        _fire(row, book) > 0
        and row.get("equipment_slot") is None
        and bag_pressure.item_binding(row) == disposition.BIND_ON_EQUIP
        and _guid(row) not in held
        and _guid(row) not in handed
        and not bag_pressure.owner_keeps(str(row.get("name") or ""), keep_names)
    )


def _route(row, name, role, had, gain) -> gearrouting.Route:
    target = fireplan.FIRE_TARGET[role]
    return gearrouting.Route(
        wearer=name,
        holder=str(row["holder"]),
        guid=_guid(row),
        entry=int(row["entry"]),
        item=str(row.get("name") or ""),
        slot="fire set",
        worn="",
        worn_entry=0,
        gain=gain / target,
        reason="+%d fire resistance for a Molten Core %s seat that can wear %d of %d"
        % (gain, role, had, target),
    )


def _seated(seats, wearer_rows, rows) -> tuple:
    """(name -> Wearer, name -> its rows) for the seats that can be judged."""
    found = map(equipscore.wearer_from_row, wearer_rows)
    wearers = {w.name: w for w in found if w is not None and w.name in seats}
    # Every row: a two-hander without fire resistance still fills the hands.
    owned = {name: [row for row in rows if row["holder"] == name] for name in wearers}
    return wearers, owned


def best_rows(seats, wearer_rows, rows, book=None) -> list:
    """keep.from_rows rows for what each seat's own best set names."""
    wearers, owned = _seated(seats, wearer_rows, rows)
    return [
        {"character_name": name, "item_entry": 0, "item_guid": guid}
        for name, wearer in wearers.items()
        for guid in _best(seats[name], wearer, owned[name], book=book)[0]
    ]


def plan(
    seats,
    wearer_rows,
    gear,
    banked,
    *,
    keep_names=(),
    handed=frozenset(),
    barred=(),
    book=None,
):
    """The Gifts for `seats`, name -> a fireplan.FIRE_TARGET key.

    `gear` is what the guilds' members wear and carry, `banked` what is in
    their personal banks, both as gearroutingread reads them. `handed` is the
    guids that came by a hand-over: they stay. `barred` is (seat, item guid)
    pairs not to plan, as in gearrouting.plan."""
    rows = [*gear, *banked]
    in_bank = {_guid(row) for row in banked}
    guild = {str(r["name"]): str(r.get("guild") or "") for r in wearer_rows}
    wearers, owned = _seated(seats, wearer_rows, rows)
    has, held = {}, set()
    for name, wearer in wearers.items():
        guids, has[name] = _best(seats[name], wearer, owned[name], book=book)
        held |= guids
    pool = [row for row in rows if _free(row, held, handed, keep_names, book=book)]
    pairs = [
        (row, name)
        for row in pool
        for name in wearers
        if row["holder"] != name
        and (name, _guid(row)) not in barred
        and guildreach.reaches(guild.get(str(row["holder"]), ""), guild[name])
    ]

    def gain(row, name) -> int:
        if has[name] >= fireplan.FIRE_TARGET[seats[name]]:
            return 0
        more = _best(seats[name], wearers[name], [*owned[name], row], book=book)[1]
        return more - has[name]

    gains = {(_guid(row), name): gain(row, name) for row, name in pairs}

    def rank(pair) -> tuple:
        row, name = pair
        role = seats[name]
        added = gains[_guid(row), name]
        tier = 0 if role in (fireplan.MAIN_TANK, fireplan.TANK) else 1
        share = has[name] / fireplan.FIRE_TARGET[role]
        return added <= 0, tier, -added, share, name, _guid(row)

    routes = []
    while pairs:
        row, name = min(pairs, key=rank)
        added = gains[_guid(row), name]
        if added <= 0:
            break
        routes.append(_route(row, name, seats[name], has[name], added))
        owned[name].append(row)
        has[name] += added
        pairs = [pair for pair in pairs if pair[0] is not row]
        for other, who in pairs:
            if who == name:
                gains[_guid(other), who] = gain(other, who)
    return Gifts(
        tuple(routes),
        frozenset(held),
        {r.guid: r.wearer for r in routes if r.guid in in_bank},
    )
