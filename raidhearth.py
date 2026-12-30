"""A seat a raid has called goes to the raid by its own hearthstone (#2571).

A raid that gathers walks its head to the door. A head on the other continent has
no walk to it, so the gathering waited its time out and ended, although the
head's own stone is bound in a town near that door. The same stone carries every
other seat bound there, in one cast.

THE HEAD GOES FIRST. A member of the head's own family that stands on the door's
map while its head does not is sent back over the sea to it, so it waits until
the head stands there. A seat of the guild has no head to go back to and does not
wait.

Pure. The bridge reads the seat rows, the doors, the positions and the stone
facts, and writes the kind='hearth' row this names. The stone is the member's own
item; nothing here grants or moves anything.
"""

from __future__ import annotations

import math

import hearthcast

SOURCE = "raid-hearth"
# What a stone must save on the door's own map: less is a walk or a flight.
SAVES_YARDS = 1500.0
# Where a stone is cast from. A seat inside an instance leaves it with its run.
OPEN_MAPS = frozenset({0, 1, 530, 571})

NEARER_ALREADY = "stone_saves_too_little"
INSIDE = "inside_an_instance"
HEAD_FIRST = "waits_for_its_head"
BACKING_OFF = "its_last_row_was_refused"


def why_not(member: hearthcast.Member, door: dict) -> str:
    """Why this seat's stone is no way to `door` ({map, x, y}), or ""."""
    at = member.at or {}
    here = at.get("map_id")
    if None in (here, at.get("pos_x"), at.get("pos_y")):
        return hearthcast.NOT_IN_WORLD
    if int(here) not in OPEN_MAPS:
        return INSIDE
    bind = member.bind
    if bind is None or int(bind.map) != int(door["map"]):
        return hearthcast.BOUND_ELSEWHERE
    if int(here) == int(door["map"]):
        walk = math.hypot(at["pos_x"] - door["x"], at["pos_y"] - door["y"])
        left = math.hypot(bind.x - door["x"], bind.y - door["y"])
        if walk - left < SAVES_YARDS:
            return NEARER_ALREADY
    return (
        hearthcast._stone_reason(member)
        or hearthcast._cooldown_reason(member)
        or hearthcast._alive_reason(member)
    )


def plan(members, door: dict, head: str, family, backed_off=()) -> tuple:
    """(names that use their stone now, [(name, why not)]) for one raid.

    `family` are the names that follow `head`. They wait while the head is not
    read on the door's map."""
    members = members or ()
    there = any(
        m.name == head and (m.at or {}).get("map_id") == door["map"] for m in members
    )
    go, held = [], []
    for member in members:
        why = BACKING_OFF if member.name in backed_off else why_not(member, door)
        if not why and not there and member.name != head and member.name in family:
            why = HEAD_FIRST
        if why:
            held.append((member.name, why))
        else:
            go.append(member.name)
    return go, held


def summary_line(family: str, keyword: str, sent, held) -> str:
    """One line for one raid and one cycle."""
    line = "raid hearth: %s to %s, hearthed %d" % (family, keyword, len(sent))
    if sent:
        line += " (%s)" % ", ".join(sent)
    if held:
        line += "; stays " + ", ".join("%s (%s)" % (n, why) for n, why in held)
    return line
