"""Give a member back the strategies a hold took from its saved list (#4490).

WHY THIS EXISTS. The bot module loads a member's saved strategy list at login, and
strategyhold.py says how a hold got into some of them: no `new rpg`, often a `stay`
too, and after a cast no `mount`. Such a member does not travel, quest or fly by itself, and no login
brings the strategy back. One `nc` command does: the module changes the live
strategies and saves the list as it then is.

WHO IS MENDED. A bot outside the families whose saved list lacks `new rpg` or
`mount`, both of them defaults, or has a `stay`. One command a member, and none once its saved list is right, so a list that
breaks again is mended again.

WHO IS LEFT ALONE.
  - A member of a family (the roster). Its leader's strategies are the overseer
    module's, and the life pass gives and takes the others'.
  - A member a person ordered to stand still: the strategy book (strategybook.py)
    keeps every order from Discord, and one for `stay` or against `new rpg` wins (one
    against `mount` keeps the mount off and no more). No
    pass of the bridge sends `stay`, so a `stay` nobody ordered came from a hold.
  - For now, a member that is dead, fighting, in a group or inside an instance: a
    member of a party follows it, and `new rpg` would take it away.
  - For now, a member that may be under a hold, Resurrection Sickness above all. That
    is asked where the command is written (bridge._insert_command, strategyhold), for
    this command as for every other.

A member with no saved list gets the defaults at login, `new rpg` among them.

Pure: rows in, commands out. No database, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass

import strategybook

SOURCE = "overseer:mend"
NEW_RPG, MOUNT, STAY = "new rpg", "mount", "stay"
# A member whose command changed nothing is told again after this long.
RETRY_SECONDS = 30 * 60


@dataclass(frozen=True)
class Member:
    name: str
    saved: str  # its saved non-combat strategies: "+chat,+default,..."
    alive: bool = True
    in_combat: bool = False
    grouped: bool = False
    in_instance: bool = False


def command_for(member: Member, page=None) -> str:
    """The one command that puts the member's list right, "" when it is right.
    `page` is what a person ordered it (strategybook.book)."""
    saved = {item.strip() for item in member.saved.split(",")}
    items = []
    if "+" + NEW_RPG not in saved:
        items.append("+" + NEW_RPG)
    if "+" + MOUNT not in saved and _ordered(page, MOUNT) != "-":
        items.append("+" + MOUNT)
    if "+" + STAY in saved:
        items.append("-" + STAY)
    return "nc " + ",".join(items) if items else ""


def _ordered(page, strategy) -> str:
    """The sign a person last gave the strategy, "" when nobody ordered it."""
    return ((page or {}).get("nc") or {}).get(strategy, "")


def told_to_stand(page) -> bool:
    """Whether a person's orders (a page of strategybook.book) hold the member."""
    return _ordered(page, STAY) == "+" or _ordered(page, NEW_RPG) == "-"


def not_now(member: Member) -> bool:
    """Whether the member is somewhere the command would do harm or be lost."""
    return not member.alive or member.in_combat or member.grouped or member.in_instance


def plan(members, roster, book, told, now: float) -> list:
    """(name, command) for each member to mend now. `roster` are the families'
    names, `book` the strategy book, `told` name -> when it was last told."""
    out = []
    for member in sorted(members, key=lambda m: m.name):
        page = (book or {}).get(strategybook.canonical(member.name))
        command = command_for(member, page)
        if (
            not command
            or member.name in roster
            or told_to_stand(page)
            or not_now(member)
            or now - told.get(member.name, -RETRY_SECONDS) < RETRY_SECONDS
        ):
            continue
        out.append((member.name, command))
    return out
