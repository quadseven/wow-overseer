"""A raid seat that cannot fly to Thorium Point walks there once and learns it.

WHY (#765). A raid at Blackrock Mountain is reached from Thorium Point. Read on
the dev realm on 2026-12-23, 32 of 52 seats that landed there arrived at the
staging point, and none of the seats that landed south of the mountain did.
19 of Bonkers' raid seats do not know that flight point, so their flight ends in
the south.

THE WAY. By boat to the Eastern Kingdoms, to the flight master at Kargath (by
air where the seat can), then about 1,080 yards on foot to the Horde's flight
master at Thorium Point. A guild walk that ends at a flight master learns its
node (mod-overseer), so nothing is granted here.

A TRIAL THAT ENDS ITSELF. In the command log from 2026-12-10 to 2026-12-23 no
walk on foot into Thorium Point from more than 700 yards arrived, and none was
sent to this flight master. So one walk goes at a time until the first has
arrived, then two; and when the first TRIAL_WALKS walks from Kargath have ended and none arrived, the whole job
stops for good. The count is read from the command log, which outlives the
bridge; when it cannot be read, nobody walks.

PURE: rows in, a decision out. guildjobs.flightpoint_step makes the step.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import flightlearn

NODE = 75  # Thorium Point, the Horde's
KARGATH_MASTER = 2861  # Gorrik, creature entry
THORIUM_MASTER = 3305  # Grisha, creature entry
LEVEL = 60
# Beside Kargath's flight master, from where the second walk starts.
KARGATH_YARDS = 300.0
# The first walk holds the seat there, so the next pass still finds it: a guild
# has about four passes an hour. The next walk ends the hold.
KARGATH_STAY_SECONDS = 1800

TRIAL_WALKS = 4
AT_ONCE_UNPROVEN, AT_ONCE = 1, 2
TRIES_PER_SEAT = 2
REST_MINUTES = 360
# A walk the module refused before it began is no try. It is asked again later.
REFUSED_REST_MINUTES = 30
# A walk without an answer for this long is over: the module ends one after an
# hour at most.
OPEN_MINUTES = 120

SOURCE = "guildjobs:flightpoint"
# Every walk this job ever wrote; the source prefix is the index's.
WALKS_SQL = (
    "SELECT target_name, source, status, LEFT(result, 80) AS result, "
    "TIMESTAMPDIFF(MINUTE, created_at, NOW()) AS age FROM overseer_command "
    "WHERE source LIKE 'guildjobs:flightpoint%-walk:%' ORDER BY id"
)
_OUTCOME = re.compile(r'"outcome":\s*"(\w+)"')
_UNANSWERED = ("pending", "claimed", "verifying")
OPEN, REFUSED, ARRIVED, FAILED = "open", "refused", "arrived", "failed"

ENV_SWITCH = "FLIGHTPOINT_STEP"


def enabled(environ=None) -> bool:
    """On unless the operator sets FLIGHTPOINT_STEP to off."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


@dataclass(frozen=True)
class Walk:
    name: str
    last: bool  # the walk from Kargath, not the one to it
    end: str
    age: int


def walks_from_rows(rows) -> tuple:
    return tuple(_walk(row) for row in rows)


def _walk(row) -> Walk:
    age = int(row["age"])
    found = _OUTCOME.search(str(row.get("result") or ""))
    outcome = found.group(1) if found else ""
    if outcome in (REFUSED, ARRIVED):
        end = outcome
    elif not outcome and row["status"] in _UNANSWERED and age < OPEN_MINUTES:
        end = OPEN
    else:
        end = FAILED
    last = str(row["source"]).startswith(SOURCE + "-walk:")
    return Walk(str(row["target_name"]), last, end, age)


@dataclass(frozen=True)
class Decision:
    names: frozenset  # the seats that may take a step now
    line: str


def needs(member) -> bool:
    """A Horde seat of the level whose flight points were read without it."""
    return (
        int(member.level) >= LEVEL
        and flightlearn.team_of(member.race) == flightlearn.TEAM_HORDE
        and member.taxi_nodes is not None
        and NODE not in member.taxi_nodes
    )


def _may_go(name, walks) -> bool:
    """Whether the seat has a try left and is not resting after one."""
    mine = [w for w in walks if w.name == name]
    if any(w.last and w.end == ARRIVED for w in mine):
        return False  # it stood there; the saved flight points follow later
    failed = [w for w in mine if w.end == FAILED]
    begun = [w for w in mine if w.end != REFUSED]
    # two tries of two walks each, also when a seat strays off from Kargath
    if len(failed) >= TRIES_PER_SEAT or len(begun) >= 2 * TRIES_PER_SEAT:
        return False
    if any(w.age < REST_MINUTES for w in failed):
        return False
    return not any(w.end == REFUSED and w.age < REFUSED_REST_MINUTES for w in mine)


def decide(members, walks) -> Decision:
    """Which of `members` may go now, off every walk the job ever wrote."""
    lacking = sorted(m.name for m in members if needs(m))
    if not lacking:
        return Decision(frozenset(), "")
    ended = [w for w in walks if w.last and w.end in (ARRIVED, FAILED)]
    arrived = sum(w.end == ARRIVED for w in ended)
    if not arrived and len(ended) >= TRIAL_WALKS:
        return Decision(
            frozenset(),
            "stopped for good: none of the first %d walks from Kargath arrived; "
            "still without the flight point: %s" % (len(ended), ", ".join(lacking)),
        )
    under_way = sum(w.end == OPEN for w in walks)
    room = (AT_ONCE if arrived else AT_ONCE_UNPROVEN) - under_way
    going = [n for n in lacking if room > 0 and _may_go(n, walks)]
    return Decision(
        frozenset(going),
        "%d of %d walks from Kargath arrived, %d under way; without the flight "
        "point: %s; may go now: %s"
        % (
            arrived,
            len(ended),
            under_way,
            ", ".join(lacking),
            ", ".join(going) or "nobody",
        ),
    )
