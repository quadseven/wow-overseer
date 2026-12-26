"""The guild job walks a restart may not cut in half (#4458).

A guild job step walks a member somewhere and then writes the rows the walk was
for. The step lives in the memory of the process that started it, so a deploy
while the member walks dropped those rows: the member arrived and nobody asked
it for anything.

While a walk is under way the bridge keeps the rows after it in its memo store,
beside the walk row's id. A bridge that starts reads them back and carries each
walk on. The memo is deleted before the first of those rows is written, so a
stop between the two loses the rows and never writes them twice.

This module is pure: what the memo holds, and what to do with a walk found at a
start. bridge.py reads and writes.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass

import classquest
import guildcorps
import guildroute
import vendorsale

# The memo's kind in overseer_bridge_memo; its subject is the member.
KIND = "job_walk"

# How far past the spot its walk ended on a member may stand and still be there.
# The module takes a quest row within 20 yards of the giver; half of that leaves
# the walk's own arrival distance inside it.
STAND_YARDS = 10.0

# How often a position newer than the arrival is waited for. The snapshot is
# rewritten every few seconds, so one that stays old is a member out of the world.
STAND_READS = 6

# What to do with a walk found at a start.
CARRY = "carry on"
WAIT = "wait"
LET_GO = "let go"

# Where each walk verb's result names the spot it walked to.
_PLACES = ("spawn", "vendor", "mailbox", "trainer")


@dataclass(frozen=True)
class Held:
    """A walk under way and the step that is left once it arrives."""

    step: guildcorps.Step
    walk_id: int
    cap: float


def rows_after(step, row) -> tuple:
    """The rows of `step` after its row `row`, for a walk that is one of them."""
    for i, one in enumerate(step.rows):
        if one is row:
            return tuple(step.rows[i + 1 :])
    return ()


def value(step, walk, rows, walk_id, cap) -> dict:
    """The memo of a step whose walk row `walk_id` is written and whose `rows`
    wait on it."""
    return {
        "walk_id": int(walk_id),
        "cap": float(cap),
        "action": step.action,
        "key": step.key,
        "said": step.said,
        "goal": step.goal,
        "repeat": step.repeat,
        "walk": asdict(walk),
        "rows": [asdict(r) for r in rows],
        "sales": [asdict(s) for s in step.sales],
    }


def held(name, memo) -> Held | None:
    """The Held a memo describes, or None for a memo of another shape."""
    try:
        step = guildcorps.Step(
            str(name),
            memo["action"],
            memo["key"],
            memo["said"],
            rows=tuple(guildcorps.Row(**r) for r in memo["rows"]),
            walk=guildcorps.Row(**memo["walk"]),
            repeat=int(memo["repeat"]),
            goal=memo["goal"],
            sales=tuple(vendorsale.Sale(**s) for s in memo["sales"]),
        )
        return Held(step, int(memo["walk_id"]), float(memo["cap"]))
    except (KeyError, TypeError, ValueError):
        return None


def judge(walk, row, later, stands) -> tuple:
    """(CARRY, WAIT or LET_GO, why) for a walk found at a start.

    `row` is the walk's command row, `later` the member's first guild job row
    after it, `stands` its snapshot row; each may be None. A walk still under
    way is carried on. One that arrived is carried on only while the member
    stands where it ended, read from a position no older than the arrival.
    """
    if row is None:
        return LET_GO, "its row cannot be read"
    if later is not None:
        return LET_GO, "another guild job row (%d, %s) came after it" % (
            int(later["id"]),
            later["source"],
        )
    answer = guildroute.judge_walk(
        walk.step.holder,
        row.get("status"),
        row.get("detail"),
        row.get("result"),
        far=walk.cap > guildroute.TRAINER_WALK_YARDS,
        goal=walk.step.goal or "its goal",
    )
    if answer.state == guildroute.WALKING:
        return CARRY, "the walk is still under way"
    if classquest.is_cross_row(walk.step.walk.command):
        return _judge_landing(row, stands)
    if answer.state != guildroute.ARRIVED:
        return LET_GO, answer.said
    if stands is None or float(stands["at"]) < float(row["ended"]):
        return WAIT, "no position of it is newer than the arrival"
    if int(stands["health"] or 0) <= 0:
        return LET_GO, "the member is dead"
    if not _is_there(json.loads(row["result"]), stands):
        return LET_GO, "the member has moved on from where the walk ended"
    return CARRY, "the walk arrived and the member still stands there"


def orb_pending(row) -> bool:
    """A click still under way gets the usual command follow time."""
    return row is not None and row["status"] in ("", "pending", "claimed", "verifying")


def orb_landing(row, later, stands, now) -> tuple:
    """The map proves an orb click, even when only the pet changed or nothing did."""
    if row is None or later is not None:
        return LET_GO, "the orb row is missing or another job followed it"
    if orb_pending(row):
        return WAIT, "the orb has not answered"
    # The same two-minute freshness window as the guild member read.
    if not stands or float(stands["at"]) < max(float(row["ended"]), now - 120):
        return WAIT, "no fresh position since the orb answered"
    if int(stands["health"] or 0) <= 0:
        return LET_GO, "the member is dead"
    if stands["map_id"] is None or int(stands["map_id"]) != classquest.ISLE_MAP:
        return WAIT, "the member has not reached map %d" % classquest.ISLE_MAP
    if int(stands["in_combat"] or 0):
        return WAIT, "the member is fighting"
    return CARRY, "the member reached the isles"


def _judge_landing(row, stands) -> tuple:
    """judge for a crossing that has ended. Its result names the map it landed
    on and no spot, so a member that landed is carried on while it is alive on
    that map, wherever its own play took it since (#4400)."""
    body = json.loads(row.get("result") or "{}")
    if row.get("status") != "applied" or body.get("outcome") != "arrived":
        return LET_GO, "the crossing ended without landing"
    if stands is None or float(stands["at"]) < float(row["ended"]):
        return WAIT, "no position of it is newer than the landing"
    if int(stands["health"] or 0) <= 0:
        return LET_GO, "the member is dead"
    if int(stands["map_id"]) != int(body.get("map", -1)):
        return LET_GO, "the member has left the map it landed on"
    return CARRY, "the member landed and is still on that map"


def _is_there(body, stands) -> bool:
    """Whether a snapshot row stands where an arrived walk's result ended."""
    place = next((body[k] for k in _PLACES if isinstance(body.get(k), dict)), None)
    if place is None or "x" not in place or "y" not in place:
        return False
    if int(stands["map_id"]) != int(body.get("map", -1)):
        return False
    yards = math.hypot(
        float(stands["pos_x"]) - float(place["x"]),
        float(stands["pos_y"]) - float(place["y"]),
    )
    return yards <= float(body.get("yards_now") or 0) + STAND_YARDS
