"""Fetch a family member's banked upgrades for its actual tank or healing spec.

The normal bank visit owns room and travel; the normal equip drive puts the
withdrawn piece on. `after_run` restores the outfit a set swap disturbed:
re-equipping the piece the swap took off and returning the situational piece
to the member's bank route. The equip scorer owns item legality and
comparisons.
"""

from dataclasses import dataclass

import equipscore
import guildrun


@dataclass(frozen=True)
class Swap:
    """One set swap a run left behind, to undo.

    `off` is the item entry of the piece the swap took off (a copy sits in
    the bags): re-equip it. `on` is the item_instance guid of the situational
    piece the member wore for the run: deposit it back to the member's
    personal bank route.
    """

    member: str
    off: int
    on: int


def after_run(swaps):
    """The commands that undo a run's set swaps.

    For each swap: re-equip the taken-off piece (`e Hitem:<off>:0`) and
    deposit the worn situational piece to the member's personal bank route
    (`deposit guid:<on>`). Returns `(member, command)` moves in swap order,
    or `()` when nothing was swapped.
    """
    moves = []
    for swap in swaps:
        moves.append((swap.member, "e Hitem:%d:0" % swap.off))
        moves.append((swap.member, "deposit guid:%d" % swap.on))
    return tuple(moves)


def bank_routes(wearer_rows, gear_rows, banked_rows, names, keep_names=(), book=None):
    """Banked item guid -> its holder, for upgrades a real support spec can use.

    Include carried competitors so a bank trip never fetches a weaker copy
    than an upgrade already in the bags. Unspent target talents do not count.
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
    return {
        equip.guid: equip.holder
        for equip in plan.equips
        if (equip.guid, equip.holder) in banked
    }
