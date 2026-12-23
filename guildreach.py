"""Who a piece can be handed to from its holder: one rule for both loot judges.

THE FAULT THIS ENDS (#2215). `lootpolicy` kept a piece "for" any member of any
family guild, on both sides, while `gearrouting`, whose routes carry it, works
inside one guild on purpose. A piece wanted only in another guild stayed in its
holder's bags for good. So the reach is decided here, once: a piece reaches the
holder's own guild. `reaches` answers the routing, `within_reach` the policy.

AN UNREAD GUILD NEVER MOVES A PIECE. For the routing it is no reach, so nothing
is sent on a guess. For the policy it keeps the name, so nothing is let go on a
guess.

PURE: facts in, an answer out.
"""

from __future__ import annotations


def guild_of(row) -> str:
    """The guild a member row names, as text; "" when it names none."""
    return str((row or {}).get("guild") or "")


def reaches(holder_guild: str, taker_guild: str) -> bool:
    """May a piece go from a member of one guild to a member of the other?"""
    return bool(holder_guild) and holder_guild == taker_guild


def within_reach(names, holder: str, rows) -> tuple:
    """`names` without the members known to be outside `holder`'s guild."""
    guilds = {str(row.get("name") or ""): guild_of(row) for row in rows or ()}
    own = guilds.get(str(holder), "")
    return tuple(
        name
        for name in names
        if not own or not guilds.get(name) or reaches(own, guilds[name])
    )
