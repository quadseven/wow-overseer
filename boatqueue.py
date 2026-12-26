"""The loop escapes and finished class quests that wait for one of the realm's crossings (#4400).

Every planner that crosses the sea gave the free crossings to its own members.
Between two guild job passes a crossing that ended was left empty or went to a
trainer trip, while members with a complete class quest over the water waited for
the next pass. A guild job pass now leaves those members here, in the order the
crossings go to them (guildjobs.cross_turns), and every pass that crosses offers a
free crossing to them first (bridge._boats_first).

The places alternate: one loop, then one finished quest. A loop begins after a
restart. A refusal at once is not a turn for a loop until the third one inside
three hours. An ending that took the place (classquest.cross_turn_taken) is a
turn the first time. That count is kept here as the times of those refusals. It dies
with the process. The command rows are the same count after a restart
(guildjobs.crossed_recently): they are still there, and a loop with three of
them is not put back on the list.

THE OTHERS (#4431). A crossing for anything else (a class quest still to do, the
attunement, a level step) waits here too, as OTHER, and never in front of those two
kinds: `waiting` does not name it. `leftover` does, for a crossing still free once
the questers' pass has taken its own (bridge._boats_left_over).

Kept in memory only. After a restart it is empty until each guild's next job pass
fills it; its facts would be old by the time they were read back.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Any

import classquest

# A member no guild pass has named for this long is let go: guild job passes come
# up to an hour apart on a slow realm.
KEEP_SECONDS = 60 * 60
# A crossing that is neither a hand-in nor a loop's way out. Nothing in the member's
# row says that it is still due, so it is let go a little after the longest wait
# between two passes of one guild (32 minutes in the day to 2026-12-26).
OTHER = "other"
OTHER_KEEP_SECONDS = 35 * 60
# The third refusal at once inside this window spends a loop's turn. The same
# window as guildjobs.CROSS_TURN_MINUTES. The rows use the minutes; this clock
# uses the seconds, so the two agree.
TURN_SECONDS = 3 * 60 * 60
EMPTY_TURNS = 3
# character_queststatus.status of a quest whose objectives are done.
COMPLETE = 1


@dataclass(frozen=True)
class Waiting:
    """One crossing, for a quest hand-in or an escape from the recorded zone."""

    name: str
    quest: int | None
    map_id: int  # where it stood when the crossing was planned
    step: Any
    since: float = 0.0  # when it was first left here
    seen: float = 0.0  # when a guild pass last named it
    given: bool = False  # its crossing is being asked now
    reason: str = "quest"
    zone_id: int | None = None  # the loop's zone at planning time


class BoatQueue:
    """The waiting members of each guild, in the order they are asked."""

    def __init__(self):
        self._by_guild: dict = {}
        # The kind last given a place: "loop", "quest", or None after a restart
        # (a loop begins). _spent_before is that kind before the latest give.
        self._last = None
        self._spent_before = None
        # Names whose crossing just asked was refused at once, read by back.
        self._empty: set = set()
        # name -> times of those refusals still inside TURN_SECONDS.
        self._empties: dict = {}

    def replace(self, guild, waiting, now) -> None:
        """What `guild`'s newest pass left waiting, in place of what it left
        before. A member still waiting keeps the time its wait began."""
        old = {w.name: w for w in self._by_guild.get(guild, ())}
        self._by_guild[guild] = [
            replace(
                w,
                since=old[w.name].since if w.name in old else now,
                seen=now,
                given=w.name in old and old[w.name].given,
            )
            for w in waiting
        ]

    def refresh_loops(self, guild, loops, turned) -> None:
        """Discard stale escapes before the guild offers its previous list a slot."""
        rows = self._by_guild.get(guild)
        if rows:
            self._by_guild[guild] = [
                w
                for w in rows
                if w.reason != "loop"
                or (
                    w.name not in turned
                    and getattr(loops.get(w.name), "zone", None) == w.zone_id
                )
            ]

    def waiting(self, now) -> list:
        """One loop, then one finished quest. A kind that is alone takes
        every place. Within a kind, alternate guilds and break ties by the
        longest wait. A loop begins after a restart; a quest begins after
        a loop was given the last place."""
        loops = []
        quests = []
        for rows in self._by_guild.values():
            for rank, w in enumerate(rows):
                if w.given or w.reason == OTHER or now - w.seen >= KEEP_SECONDS:
                    continue
                kind = loops if w.reason == "loop" else quests
                kind.append((rank, w.since, w.name, w))
        loops = [row[-1] for row in sorted(loops)]
        quests = [row[-1] for row in sorted(quests)]
        if not loops or not quests:
            return loops or quests
        first, second = (quests, loops) if self._last == "loop" else (loops, quests)
        out = []
        i = j = 0
        while i < len(first) or j < len(second):
            if i < len(first):
                out.append(first[i])
                i += 1
            if j < len(second):
                out.append(second[j])
                j += 1
        return out

    def leftover(self, now) -> list:
        """The others, for a crossing nobody above them took: the first of each
        guild before the second of any, the longest wait first between guilds."""
        return [
            row[-1]
            for row in sorted(
                (rank, w.since, w.name, w)
                for rows in self._by_guild.values()
                for rank, w in enumerate(w for w in rows if w.reason == OTHER)
                if not w.given and now - w.seen < OTHER_KEEP_SECONDS
            )
        ]

    def give(self, name) -> Waiting | None:
        """Mark that `name` is asked now; its entry, None when it is not here.

        The kind asked becomes the last place given. back puts that back
        when a loop is refused at once and the turn is not yet spent."""
        entry = self._mark(name, True)
        if entry is not None and not entry.given and entry.reason != OTHER:
            self._spent_before = self._last
            self._last = "loop" if entry.reason == "loop" else "quest"
        return entry

    def note_empty(self, name, detail="") -> None:
        """`name` was refused at once, so the crossing it was given is free.

        An ending that took the place is a turn. back spends it, as it does
        when the member set out."""
        if classquest.cross_turn_taken(detail):
            return
        self._empty.add(name)

    def back(self, name) -> None:
        """A quest keeps its place. A loop spends its turn when it set out,
        or on the third refusal at once inside TURN_SECONDS. Fewer than that
        leave the loop in line and put the last place back, so it is first
        again at the next pass."""
        empty = name in self._empty
        self._empty.discard(name)
        entry = self._mark(name, False)
        if entry is None or not entry.given or entry.reason != "loop":
            return
        if empty and self._note_empty_turn(name) < EMPTY_TURNS:
            self._last = self._spent_before
            return
        self.drop(name)

    def _note_empty_turn(self, name) -> int:
        """Record one refusal at once and return how many still sit in the window."""
        now = time.time()
        kept = [t for t in self._empties.get(name, ()) if now - t < TURN_SECONDS]
        kept.append(now)
        self._empties[name] = kept
        return len(kept)

    def drop(self, name) -> None:
        """`name` is under way."""
        for guild, rows in self._by_guild.items():
            self._by_guild[guild] = [w for w in rows if w.name != name]

    def _mark(self, name, given):
        for rows in self._by_guild.values():
            for i, w in enumerate(rows):
                if w.name == name:
                    rows[i] = replace(w, given=given)
                    return w
        return None


def ready(waiting, fact) -> bool:
    """Check the live position and the reason the member needed a crossing."""
    if not fact or not fact.get("online") or int(fact.get("health") or 0) <= 0:
        return False
    if fact.get("map_id") is None or int(fact["map_id"]) != int(waiting.map_id):
        return False
    if waiting.reason == "loop":
        return (
            fact.get("zone_id") is not None and int(fact["zone_id"]) == waiting.zone_id
        )
    if waiting.reason == OTHER:
        return True
    return waiting.quest in (fact.get("complete") or ())


def given_line(waiting, left, now) -> str:
    """Who got a crossing from the list, and how long it waited."""
    if waiting.reason == "loop":
        return (
            "%s gets a boat to escape a death loop after %d minute(s) on the waiting list; %d more wait"
            % (waiting.name, _minutes(waiting, now), left)
        )
    if waiting.reason == OTHER:
        return (
            "%s gets a boat that was left over after %d minute(s) on the waiting list"
            % (waiting.name, _minutes(waiting, now))
        )
    return (
        "%s gets a boat for finished quest %d after %d minute(s) on the waiting "
        "list; %d more wait"
        % (waiting.name, waiting.quest, _minutes(waiting, now), left)
    )


def wait_line(waiting, now) -> str:
    """The list in one line, "" when nobody waits."""
    if not waiting:
        return ""
    if any(w.reason == "loop" for w in waiting):
        return "%d wait for a boat: %s" % (
            len(waiting),
            ", ".join(
                "%s (%s, %d min)" % (w.name, w.reason, _minutes(w, now))
                for w in waiting
            ),
        )
    return "%d finished quest(s) wait for a boat: %s" % (
        len(waiting),
        ", ".join("%s (%d min)" % (w.name, _minutes(w, now)) for w in waiting),
    )


def _minutes(waiting, now) -> int:
    return max(0, int(now - waiting.since) // 60)
