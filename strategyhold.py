"""When a strategy command would save a held member's list for good (#4490).

WHY THIS EXISTS. The bot module saves a member's whole live strategy list on every
`nc` and `co` command with a sign in it, also when the command changes nothing, and
login puts the saved list in place of the defaults. The overseer module takes `new rpg` off and puts `stay` on
for as long as it holds a member: on a walk, for a cast, after a death. A command
that lands inside such a hold saves the member without `new rpg`. The hold gives it
back to the live member, and the next login takes it away for good: the member no
longer travels, quests or flies by itself.

WHAT THE BRIDGE CAN SEE OF A HOLD. The module says nowhere who it holds. Two things
stand in for it. A command row of the member that places a hold (`HOLD_KINDS`,
`HOLD_WORDS`) and is not finished, or finished less than LINGER_SECONDS ago plus
any requested stay on an arrived spawn walk: it keeps its hold for two minutes
after its stay. And a death less than REVIVAL_SECONDS
ago: no row places the hold after a revival, which lasts as long as Resurrection
Sickness, and members lost their strategy inside that one.

WHAT IT DOES NOT SEE. A hold the module places by itself for another reason (a
helper of a summon, a member that settles on a deck of Acherus), and a hold that
begins in the seconds between the check and the delivery.

A PERSON'S ORDER IS NOT HELD BACK (`from_a_person`): nobody would send it again.

Pure: rows and numbers in, a sentence out. No database, no clock.
"""

from __future__ import annotations

# The engines whose commands save the list. `de` and `react` do not.
SAVING_ENGINES = ("nc", "co")
# The signs that change a list. `?` only shows it.
SAVING_SIGNS = ("+", "-", "~", "!")

# Rows whose work holds the member still, by kind and by the command's first word.
HOLD_KINDS = frozenset({"cast", "conjure", "hearth", "quest", "summon"})
HOLD_WORDS = ("walk-to-", "cross-to-map", "ride-to-stop", "hunt-spawn")
UNDER_WAY = ("", "pending", "claimed", "verifying")
# The usual arrived walk's linger, also allowed after a requested stay.
LINGER_SECONDS = 120
# Module ParseSpawnWalkRequest (overseer_decisions.cpp:21398-21407) accepts
# 1..SPAWN_WALK_STAY_MAX_SECONDS (overseer_decisions.h:24550) at revision 5d3fdb27.
STAY_MAX_SECONDS = 2400
# The longest a row may be under way and still count. The longest far walk of a day
# took 62 minutes.
ROW_SECONDS = 2 * 3600
# From the death, not the revival: the way back as a ghost, then ten minutes of
# sickness and the module's margin. The two holds measured ended 12 minutes after
# the death.
REVIVAL_SECONDS = 20 * 60

# Who a person's order comes from: Discord and the web page.
PERSON_SOURCES = ("discord:", "web:")


def saves(command) -> bool:
    """Whether the bot module saves the member's whole list on this command."""
    engine, _, items = " ".join(str(command or "").lower().split()).partition(" ")
    return engine in SAVING_ENGINES and any(
        item.strip().startswith(SAVING_SIGNS) for item in items.split(",")
    )


def from_a_person(source) -> bool:
    return str(source or "").startswith(PERSON_SOURCES)


def _places_a_hold(row) -> bool:
    return str(row.get("kind") or "") in HOLD_KINDS or str(
        row.get("command") or ""
    ).startswith(HOLD_WORDS)


def _stay_seconds(command) -> int:
    """A spawn walk's stay, or the module maximum if the stay is unreadable."""
    words = str(command or "").split()
    if not words or words[0] != "walk-to-spawn":
        return 0
    stays = [
        word.partition(":")[2] for word in words[1:] if word.partition(":")[0] == "stay"
    ]
    if not stays:
        return 0
    value = stays[0]
    if len(stays) != 1 or not (
        1 <= len(value) <= 5 and value.isascii() and value.isdigit()
    ):
        return STAY_MAX_SECONDS
    seconds = int(value)
    return seconds if 1 <= seconds <= STAY_MAX_SECONDS else STAY_MAX_SECONDS


def why_held(rows, died_seconds_ago) -> str:
    """Why the member may be under a hold now, "" when nothing says so.

    `rows` are its command rows of the last ROW_SECONDS, each with kind, command,
    status and `quiet` (the seconds since its last change). `died_seconds_ago` is
    None for a member with no death on record."""
    if died_seconds_ago is not None and int(died_seconds_ago) < REVIVAL_SECONDS:
        return "it died %d minute(s) ago" % (int(died_seconds_ago) // 60)
    for row in rows or ():
        if not _places_a_hold(row):
            continue
        status = str(row.get("status") or "")
        if status in UNDER_WAY:
            return "%r is under way" % row["command"]
        # A spawn walk sets applied and enters its stay only on arrival
        # (module mod_overseer.cpp:92706-92743 at 5d3fdb27). Other endings
        # release the hold (92785-92791); the bridge reads status only.
        stay = _stay_seconds(row.get("command")) if status == "applied" else 0
        if int(row.get("quiet") or 0) < LINGER_SECONDS + stay:
            if stay:
                return (
                    "%r may still be holding the member after arrival" % row["command"]
                )
            return "%r ended a moment ago" % row["command"]
    return ""
