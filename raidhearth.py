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
from dataclasses import dataclass, field

import hearthcast
import places

SOURCE = "raid-hearth"
# What a stone must save on the door's own map: less is a walk or a flight.
SAVES_YARDS = 1500.0
# Where a stone is cast from. A seat inside an instance leaves it with its run.
OPEN_MAPS = frozenset({0, 1, 530, 571})

# Rule 3b (#2571): a raid family member stuck on its walk to the raid door
# hearths once per order to its inn on the door's continent.
STUCK_UNREACHABLE_RELEASES = 2
STUCK_PROGRESS_YARDS = 30.0
STUCK_SECONDS = 10 * 60.0
AT_DOOR_YARDS = 60.0
AT_STONE_YARDS = 40.0

NEARER_ALREADY = "stone_saves_too_little"
INSIDE = "inside_an_instance"
HEAD_FIRST = "waits_for_its_head"
BACKING_OFF = "its_last_row_was_refused"
IN_COMBAT = "in_combat"
STONE_CALLS = "the_meeting_stone_calls_it"
ALREADY_HEARTHED = "already_hearthed_this_order"

SAY_ONCE_REASONS = frozenset(
    {hearthcast.ON_COOLDOWN, hearthcast.BOUND_ELSEWHERE, hearthcast.NO_STONE}
)


@dataclass
class StuckOrderState:
    """Per-order memory for Rule 3b stuck-on-door-walk hearthing (#2571)."""

    progress: dict = field(default_factory=dict)
    last_aim: dict = field(default_factory=dict)
    releases: dict = field(default_factory=dict)
    hearthed: set = field(default_factory=set)
    said: dict = field(default_factory=dict)


def _aim_near_door(aim: str, door: dict) -> bool:
    """Whether `aim` is a ground aim pointing within AT_DOOR_YARDS of `door`."""
    parsed = places.parse_ground_aim(aim)
    if parsed is None:
        return False
    map_id, x, y = parsed[:3]
    return (
        int(map_id) == int(door["map"])
        and math.hypot(x - door["x"], y - door["y"]) <= AT_DOOR_YARDS
    )


def why_not_stuck(member: hearthcast.Member, door: dict) -> str:
    """Why a stuck raid family member cannot hearth for Rule 3b, or ""."""
    at = member.at or {}
    here = at.get("map_id")
    if None in (here, at.get("pos_x"), at.get("pos_y")):
        return hearthcast.NOT_IN_WORLD
    if int(here) not in OPEN_MAPS:
        return INSIDE
    if at.get("in_combat"):
        return IN_COMBAT
    bind = member.bind
    if bind is None or int(bind.map) != int(door["map"]):
        return hearthcast.BOUND_ELSEWHERE
    if hearthcast.lands_where_it_stands(
        (here, at["pos_x"], at["pos_y"], at.get("pos_z")),
        (bind.map, bind.x, bind.y, getattr(bind, "z", None)),
    ):
        return hearthcast.AT_ITS_BIND
    return (
        hearthcast._stone_reason(member)
        or hearthcast._cooldown_reason(member)
        or hearthcast._alive_reason(member)
    )


def _clear_stuck_member(
    state: StuckOrderState, name: str, *, clear_releases: bool
) -> None:
    state.progress.pop(name, None)
    state.last_aim.pop(name, None)
    if clear_releases:
        state.releases.pop(name, None)


def _near_stone(at: dict, stone) -> bool:
    """Whether `at` is within AT_STONE_YARDS of `stone` (Stone or dict)."""
    if stone is None:
        return False
    here = at.get("map_id")
    if None in (here, at.get("pos_x"), at.get("pos_y")):
        return False
    if isinstance(stone, dict):
        smap, sx, sy = (
            stone.get("map", stone.get("map_id")),
            stone.get("x"),
            stone.get("y"),
        )
    else:
        smap, sx, sy = (
            getattr(stone, "map_id", None),
            getattr(stone, "x", None),
            getattr(stone, "y", None),
        )
    if None in (smap, sx, sy) or int(here) != int(smap):
        return False
    return math.hypot(at["pos_x"] - sx, at["pos_y"] - sy) <= AT_STONE_YARDS


def _observe_stuck_member(
    state: StuckOrderState,
    member: hearthcast.Member,
    door: dict,
    aims: dict | None,
    now: float,
    *,
    stone=None,
    stone_held=(),
) -> bool:
    """Update per-member stuck progress/unreachable counters; return True when stuck."""
    name = member.name
    if name in stone_held:
        _clear_stuck_member(state, name, clear_releases=True)
        return False
    at = member.at or {}
    here = at.get("map_id")
    if None in (here, at.get("pos_x"), at.get("pos_y")) or int(here) != int(
        door["map"]
    ):
        _clear_stuck_member(state, name, clear_releases=False)
        return False
    dist = math.hypot(at["pos_x"] - door["x"], at["pos_y"] - door["y"])
    if dist <= AT_DOOR_YARDS or _near_stone(at, stone):
        _clear_stuck_member(state, name, clear_releases=True)
        return False
    prev = state.progress.get(name)
    if prev is None or dist <= prev[0] - STUCK_PROGRESS_YARDS:
        state.progress[name] = (dist, now)
    if aims is not None:
        cur_aim = str(aims.get(name) or "")
        prev_aim = state.last_aim.get(name, "")
        if prev_aim and _aim_near_door(prev_aim, door) and not cur_aim:
            state.releases[name] = state.releases.get(name, 0) + 1
        state.last_aim[name] = cur_aim
    stalled = (now - state.progress[name][1]) >= STUCK_SECONDS
    unreachable = state.releases.get(name, 0) >= STUCK_UNREACHABLE_RELEASES
    return stalled or unreachable


def plan_stuck(
    state: StuckOrderState,
    members,
    door: dict,
    head: str,
    family,
    *,
    aims: dict | None = None,
    backed_off=(),
    now: float = 0.0,
    stone=None,
    stone_held=(),
    walks: bool = True,
) -> tuple:
    """(names to hearth now, [(name, reason)] to log once) for stuck raid family
    members under Rule 3b (#2571). While the raid does not walk (`walks`) nobody
    is stuck on the way, and the ten minutes begin with the walk (#4874)."""
    if not walks:
        for book in (state.progress, state.last_aim, state.releases):
            book.clear()
        return [], []
    family_set = ({head} if head else set()) | set(family or ())
    go, notices = [], []
    for member in members or ():
        name = member.name
        if name not in family_set or name in state.hearthed:
            continue
        if not _observe_stuck_member(
            state, member, door, aims, now, stone=stone, stone_held=stone_held
        ):
            continue
        why = BACKING_OFF if name in backed_off else why_not_stuck(member, door)
        if not why:
            state.hearthed.add(name)
            go.append(name)
        elif why in SAY_ONCE_REASONS and state.said.get(name) != why:
            state.said[name] = why
            notices.append((name, why))
    return go, notices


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
