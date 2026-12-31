"""THE SHARED RETRY GATE: a refused step is not asked again at full rate.

Every planner had its own cooldown, and none of them read why the last ask
failed, so a refusal that would come back the same (a walk refused as outside
the classic world, a shop walk refused in combat, a vendor walk across the
other side's ground) was asked again every cycle, hundreds of times a day. The
repeats also spent the member's hourly far walk budget, so a walk that might
have worked was refused at the cap.

Both step runners in the bridge (the guild jobs', which also runs the
questers' steps, and the corps', which also runs the raid supply's) ask this
gate before they write a step's first row. It reads that member's newest rows
of the same `source` and answers:

- a run of refusals the next moment may change (a fight, a move, a hold, a
  full bag): wait BASE_MINUTES, doubled for each refusal in the run, and after
  GIVE_UP_AFTER of them in a row give up until GIVE_UP_MINUTES have passed
  since the newest refusal (every wait is counted from the newest row);
- a refusal the module says will not pass (`retryable` or `retry` false, or
  the classic gate's Outland refusal): stop for PERMANENT_MINUTES.

A row that was applied or delivered ends the run. A pending row is not a
failure.

THE TARGET IS PART OF THE JOB WHEN THE REFUSAL NAMES IT (#4431). A class
quest's walks share one source per member, so the gate read a hunt the
planner had moved to another pack as the same job as the pack the module had
just refused, and held it for that pack's whole wait. The caller now passes
the step's first command and the refusals that are about the target
(guildjobs.retry_targeted: the spawn refusals the planner itself moves on). A
refusal of that kind at another command is left out of the run; a refusal
about the member (a fight, the crossing cap) still holds every target. Each
target keeps its own run, so a planner that flips between packs asks neither
faster than one pack alone. The bridge logs one line when a member's hold starts or changes kind,
not once a cycle. Pure: the bridge reads the rows.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

BASE_MINUTES = 5
GIVE_UP_AFTER = 5
GIVE_UP_MINUTES = 3 * 60
PERMANENT_MINUTES = 6 * 60

# Rows read per (member, source): enough to see a full run to the give-up.
ROWS_READ = GIVE_UP_AFTER + 1

BACKOFF = "backoff"
GAVE_UP = "gave-up"
PERMANENT = "permanent"

FAILED = frozenset({"error", "unchanged"})

# Every walk row the guild jobs pass writes starts with this verb, so the
# caller's walk-only passing set (guildjobs.WALK_WALL_PASSING) applies to walk
# rows and to nothing else.
WALK_PREFIX = "walk-to-"

# Refusals the module calls retryable that do not pass while the member stays
# where it is. Matched on the module's literal text, so a reworded refusal
# upstream stops matching and must be updated here. The classic gate's sentence (mod-overseer's
# WalkRefusal::ExpansionContinent): the module marks it retryable and not
# transient, and a member standing there is refused the same way every ask.
LASTING_REASONS = frozenset(
    {"character stands in Outland or Northrend, outside the classic world"}
)


@dataclass(frozen=True)
class Tried:
    """One row of a step's history, as the gate reads it."""

    failed: bool
    age_minutes: int
    reason: str = ""
    retryable: object = None
    retry: object = None
    command: str = ""


# The module writes `reason` and its flags at the head of a result, so a read
# that keeps only the head (the guild jobs pass reads LEFT(result, 400)) still
# finds them when the whole no longer parses (#4431).
_HEAD_REASON = re.compile(r'"reason":"((?:[^"\\]|\\.)*)"')
_HEAD_FLAG = re.compile(r'"(retryable|retry)":(true|false|"(?:[^"\\]|\\.)*")')


def _head_of(text) -> dict:
    """`reason`, `retryable` and `retry` read from the head of a result that is
    not whole JSON, as json.loads would have given them."""
    out = {}
    found = _HEAD_REASON.search(text)
    if found:
        try:
            out["reason"] = json.loads('"%s"' % found.group(1))
        except ValueError:
            out["reason"] = found.group(1)
    for key, value in _HEAD_FLAG.findall(text):
        out.setdefault(key, json.loads(value))
    return out


def tried(row) -> Tried:
    """A command log row (status, age in minutes, result JSON) as a Tried."""
    status = str(row.get("status") or "")
    text = row.get("result") or "{}"
    try:
        result = json.loads(text)
    except (TypeError, ValueError):
        result = _head_of(str(text))
    if not isinstance(result, dict):
        result = {}
    try:
        age = int(row.get("age") or 0)
    except (TypeError, ValueError):
        age = 0
    return Tried(
        failed=status in FAILED,
        age_minutes=age,
        reason=str(result.get("reason") or ""),
        retryable=result.get("retryable"),
        retry=result.get("retry"),
        command=str(row.get("command") or ""),
    )


def permanent(t: Tried) -> bool:
    """Whether the module said this refusal will not pass by waiting."""
    return t.reason in LASTING_REASONS or t.retryable is False or t.retry is False


@dataclass(frozen=True)
class Hold:
    """Why a step is not asked now, and for how much longer."""

    kind: str
    reason: str
    failures: int
    minutes_left: int

    def key(self, holder, source) -> tuple:
        """The state the bridge logs once: a new line when it changes."""
        return (holder, source, self.kind, self.reason)

    def line(self, holder, source) -> str:
        why = self.reason or "no reason given"
        if self.kind == PERMANENT:
            return "%s stops asking %s for %d minutes: refused for good (%s)" % (
                holder,
                source,
                self.minutes_left,
                why,
            )
        if self.kind == GAVE_UP:
            return (
                "%s gives up on %s for %d minutes after %d refusal(s) in a row: %s"
                % (holder, source, self.minutes_left, self.failures, why)
            )
        return (
            "%s waits %d minutes to ask %s again after %d refusal(s) in a row: %s"
            % (holder, self.minutes_left, source, self.failures, why)
        )


# A refusal about the road is about the place it was asked from (#4314). A
# member further from there than this stands at another place.
PLACE_YARDS = 300.0
_NUMBER = r"(-?\d+(?:\.\d+)?(?:e[-+]?\d+)?)"
_HEAD_PLACE = re.compile(
    r'"map":(\d+),"from":\{"x":' + _NUMBER + r',"y":' + _NUMBER + r"[,}]"
)


def asked_from(result):
    """(map, x, y) of where the member stood when the module answered this walk
    row, None when the row does not say. The module writes both at the head of
    the result, before anything a read of the first 400 characters cuts off."""
    found = _HEAD_PLACE.search(str(result or ""))
    if not found:
        return None
    return int(found.group(1)), float(found.group(2)), float(found.group(3))


def left_place(result, place) -> bool:
    """Whether a member at `place` (map, x, y) has left the place this walk row
    was asked from. False when either is not known."""
    asked = asked_from(result)
    if asked is None or place is None:
        return False
    if asked[0] != place[0]:
        return True
    return math.dist(asked[1:], place[1:]) > PLACE_YARDS


_CAP_WORD = re.compile(r"\s+max:\d+\b")


def target_of(command) -> str:
    """A command without its distance cap, which the bridge widens or narrows
    with what the worldserver carries: the same target either way (#2611)."""
    return _CAP_WORD.sub("", str(command or ""))


def hold(
    rows,
    passing=frozenset(),
    command="",
    targeted=frozenset(),
    walk_passing=frozenset(),
) -> Hold | None:
    """The hold on a step whose newest rows (any order) are `rows`, or None
    when it may be asked now.

    A refusal whose reason is in `passing` (the caller's own list of answers
    the next moment changes for that step, guildjobs.retry_passing) is left
    out: it neither counts toward the run nor ends it, so a step its caller
    already asks again on a short clock is not given up by this gate (#2138:
    the death loop's hearth, refused in a fight, was held for three hours).

    A refusal whose reason is in `walk_passing` on a row that asked a walk
    (`WALK_PREFIX`) is left out the same way. This is for a wall that belongs
    to the realm and not to the member: a walk refused because the realm has
    as many far walks under way as it allows (guildjobs.WALK_WALL_PASSING)
    waits out the wall in its own step (Bridge._wait_far_turn) and on the
    planner's clock between passes, so five of them must not read as a step
    to give up on (#4431). The same reason on a row that is not a walk still
    counts.

    With a `command` (the step's first row's), a refusal whose reason is in
    `targeted` and whose row asked another command is left out the same way:
    it was about that other target, so it says nothing of this one (#4431).
    A success at another command then ends only the refusals about the
    member; this command's own targeted refusals before it still count.
    Without a command, or with nothing targeted, the gate keys on the source
    alone and any success ends the run."""
    history = sorted((tried(r) for r in rows or ()), key=lambda t: t.age_minutes)
    keyed = bool(command and targeted)
    run = []
    ended_elsewhere = False
    for t in history:
        own = not t.command or target_of(t.command) == target_of(command)
        if t.failed and t.reason in passing:
            continue
        if (
            t.failed
            and t.reason in walk_passing
            and (t.command.startswith(WALK_PREFIX))
        ):
            continue
        if t.failed and keyed and not own and t.reason in targeted:
            continue
        if not t.failed:
            if keyed and not own:
                # A success at another target ends the member's refusals, not
                # this target's own (a delivered walk to the next pack says
                # nothing of the pack refused before it).
                ended_elsewhere = True
                continue
            break
        if ended_elsewhere and not (own and t.reason in targeted):
            continue
        run.append(t)
    if not run:
        return None
    newest = run[0]
    if permanent(newest):
        kind, wait = PERMANENT, PERMANENT_MINUTES
    elif len(run) >= GIVE_UP_AFTER:
        kind, wait = GAVE_UP, GIVE_UP_MINUTES
    else:
        kind, wait = BACKOFF, BASE_MINUTES * 2 ** (len(run) - 1)
    left = wait - newest.age_minutes
    if left <= 0:
        return None
    return Hold(kind, newest.reason, min(len(run), GIVE_UP_AFTER), left)


def merged(*reads) -> list:
    """The rows of several reads of one source, each row once (by `id`): the
    source's newest rows and the step's own command's newest rows, so a
    planner moving between targets does not push a target's own run out of
    the source's ROWS_READ."""
    out, seen = [], set()
    for read in reads:
        for row in read or ():
            key = row.get("id")
            if key is not None:
                if key in seen:
                    continue
                seen.add(key)
            out.append(row)
    return out


def first_command(step) -> str:
    """The command of the first row a step writes (the row first_source
    names): its walk's, else its first row's; "" for a step that writes
    nothing."""
    walk = getattr(step, "walk", None)
    if walk is not None:
        return str(getattr(walk, "command", "") or "")
    rows = getattr(step, "rows", ()) or ()
    return str(getattr(rows[0], "command", "") or "") if rows else ""


def first_source(step) -> str:
    """The `source` of the first row a step writes: its walk's, else its first
    row's; "" for a step that writes nothing."""
    walk = getattr(step, "walk", None)
    if walk is not None:
        return str(getattr(walk, "source", "") or "")
    rows = getattr(step, "rows", ()) or ()
    return str(getattr(rows[0], "source", "") or "") if rows else ""
