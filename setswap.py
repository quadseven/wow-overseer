"""Fetch a family member's banked upgrades for its actual tank or healing spec.

The normal bank visit owns room and travel; the normal equip drive puts the
withdrawn piece on. `swap_plan` also records the piece each fetched upgrade
takes off, and `after_run` restores the outfit after the run: the original
piece goes back on and the situational piece goes back to the member's bank.
The equip scorer owns item legality and comparisons.
"""

from dataclasses import dataclass

import equipscore
import guildrun


@dataclass(frozen=True)
class Swap:
    """One piece a set swap took off, and the situational piece that replaced it.

    `off_entry` and `off_guid` name the original worn piece the run's swap
    removed, kept in the bags meanwhile. `on_guid` names the fetched
    situational piece the member wore for the run.
    """

    member: str
    off_entry: int
    off_guid: int
    on_guid: int


@dataclass(frozen=True)
class SwapPlan:
    """The banked routes a set swap fetches, and the swap facts to remember.

    `routes` is the same banked item guid -> holder map `bank_routes` returned
    before. `swaps` names each worn piece a fetched route displaces, so a run
    end has a fact to restore from rather than a slot guess.
    """

    routes: dict
    swaps: tuple = ()


def swap_plan(wearer_rows, gear_rows, banked_rows, names, keep_names=(), book=None):
    """The banked set-swap routes and the swap facts they create.

    The routes are the banked item guids, mapped to the member that should
    fetch and wear them. A route with no worn piece in the way creates no swap
    fact: nothing was taken off, so nothing needs restoring.
    """
    names = set(names)
    rows = []
    for row in wearer_rows:
        member = guildrun.member_from_row(row)
        if (
            member
            and member.name in names
            and (member.plays(guildrun.TANK) or member.plays(guildrun.HEALER))
        ):
            rows.append(row)
    banked = {(int(row["item_guid"]), str(row["holder"])) for row in banked_rows}
    plan = equipscore.plan(
        (),
        rows,
        list(gear_rows) + list(banked_rows),
        names,
        keep_names=keep_names,
        book=book,
    )
    routes = {}
    swaps = []
    for equip in plan.equips:
        if (equip.guid, equip.holder) not in banked:
            continue
        routes[equip.guid] = equip.holder
        for entry, guid in equip.replaced:
            if int(guid) > 0 and int(guid) != int(equip.guid):
                swaps.append(
                    Swap(
                        member=equip.holder,
                        off_entry=int(entry),
                        off_guid=int(guid),
                        on_guid=int(equip.guid),
                    )
                )
    return SwapPlan(routes=routes, swaps=tuple(swaps))


def bank_routes(wearer_rows, gear_rows, banked_rows, names, keep_names=(), book=None):
    """Banked item guid -> its holder, for upgrades a real support spec can use.

    Include carried competitors so a bank trip never fetches a weaker copy
    than an upgrade already in the bags. Unspent target talents do not count.
    """
    return swap_plan(
        wearer_rows,
        gear_rows,
        banked_rows,
        names,
        keep_names=keep_names,
        book=book,
    ).routes


def after_run(swaps):
    """The commands that undo a run's set swaps, in swap order.

    For each swap: put the taken-off piece back on (`e Hitem:<entry>:0`) and
    deposit the situational piece the run wore to the member's personal bank
    (`deposit guid:<guid>`). A situational piece named by more than one swap is
    deposited once. No swaps means no commands.
    """
    moves = []
    banked = set()
    for swap in swaps:
        member = str(swap.member)
        if int(swap.off_entry) > 0:
            moves.append((member, "e Hitem:%d:0" % int(swap.off_entry)))
        key = (member, int(swap.on_guid))
        if int(swap.on_guid) > 0 and key not in banked:
            banked.add(key)
            moves.append((member, "deposit guid:%d" % int(swap.on_guid)))
    return tuple(moves)
