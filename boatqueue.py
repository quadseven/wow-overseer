"""The loop escapes and finished class quests that wait for one of the realm's crossings (#4400).

Every planner that crosses the sea gave the free crossings to its own members.
Between two guild job passes a crossing that ended was left empty or went to a
trainer trip, while members with a complete class quest over the water waited for
the next pass. A guild job pass now leaves those members here, in the order the
crossings go to them (guildjobs.cross_turns), and every pass that crosses offers a
free crossing to them first (bridge._boats_first).

Kept in memory only. After a restart it is empty until each guild's next job pass
fills it; its facts would be old by the time they were read back.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

# A member no guild pass has named for this long is let go: guild job passes come
# up to an hour apart on a slow realm.
KEEP_SECONDS = 60 * 60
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
        """Escapes before hand-ins. Within each reason, alternate guilds
        and break ties by the longest wait."""
        ranked = [
            (w.reason != "loop", rank, w.since, w.name, w)
            for rows in self._by_guild.values()
            for rank, w in enumerate(rows)
            if not w.given and now - w.seen < KEEP_SECONDS
        ]
        return [row[-1] for row in sorted(ranked, key=lambda r: r[:-1])]

    def give(self, name) -> Waiting | None:
        """Mark that `name` is asked now; its entry, None when it is not here."""
        return self._mark(name, True)

    def back(self, name) -> None:
        """A quest keeps its place. A loop spent its turn even on refusal."""
        entry = self._mark(name, False)
        if entry is not None and entry.given and entry.reason == "loop":
            self.drop(name)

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
    return waiting.quest in (fact.get("complete") or ())


def given_line(waiting, left, now) -> str:
    """Who got a crossing from the list, and how long it waited."""
    if waiting.reason == "loop":
        return (
            "%s gets a boat to escape a death loop after %d minute(s) on the waiting list; %d more wait"
            % (waiting.name, _minutes(waiting, now), left)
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
