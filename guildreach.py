"""Who a piece can reach from its holder: one rule, asked by both loot judges.

THE FAULT THIS ENDS (#2215). `lootpolicy` kept a piece "for" any member of any
family guild, on both sides, while `gearrouting`, whose routes carry it, works
inside one guild. A piece wanted only where nothing carries it stayed in its
holder's bags for good. So the reach is decided here, once: `reaches` for the
routing, `mailable` for the policy.

A PIECE REACHES ITS HOLDER'S OWN GUILD. `ACROSS_GUILDS` widens that to the
other family guilds on the holder's side. It is off by default, which is the
routing as it was. The other side is never reached: the realm refuses a letter
to it, and no trade crosses it.

AN UNREAD FACT CLOSES THE DOOR THAT LOSES A PIECE. For the routing an unread
side is no reach, so nothing is sent on a guess. For the policy an unread side
keeps the name, so nothing is let go on a guess.

PURE: facts in, an answer out.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import auction

ACROSS_GUILDS = os.environ.get("GEAR_ROUTING_ACROSS_GUILDS", "0") == "1"


@dataclass(frozen=True)
class Member:
    """What the rule reads of one member."""

    guild: str = ""
    side: str = ""  # "alliance", "horde", or "" when the race was not read


def member(row: dict) -> Member:
    """The facts of one member row (`guild`, `race`)."""
    return Member(guild=str(row.get("guild") or ""), side=side(row))


def side(row: dict) -> str:
    try:
        return auction.team_of(int(row.get("race") or 0))
    except (TypeError, ValueError):
        return ""


def reaches(holder: Member, taker: Member, across: bool) -> bool:
    """May a piece be routed from `holder` to `taker`?"""
    if holder.guild == taker.guild:
        return True
    return bool(across and holder.side and holder.side == taker.side)


def mailable(names, holder: str, rows) -> tuple:
    """`names` without the members known to be on the other side of `holder`."""
    sides = {str(row.get("name") or ""): side(row) for row in rows or ()}
    own = sides.get(str(holder), "")
    return tuple(name for name in names if not own or sides.get(name, "") in ("", own))
