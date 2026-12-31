"""A family head's class quest trip, while its family is between runs (#4431).

WHY THIS EXISTS. familyclass.py gives a roster family member only a take or a
hand-in near by, because a hunt or a crossing would stretch the gap between two
runs, and leaves the rest to the level route. A head at level 60 has no level route
left, so nothing did the rest: its chain stood open for good, and a raid tank went
without the stance that breaks a boss's fear.

THE TRIP. One head of a family makes the class step of any raid seat, hunts, far
walks and a crossing included, and the family's queue waits for it.

  who     WHO alone, until the first trip is read. Level LEVEL, a seat in the raid,
          FREE_SLOTS free: a quest that hands an item to a full bag is a trip for
          nothing.
  when    the family IDLE_MINUTES without a run, no raid mustering or inside, no
          order of a person waiting, one trip a family.
  out     mod-overseer refuses cross-to-map to a member of a family with a dungeon
          job or `town run` (InAFamilyCampaign), so the family goes on `quest`
          first and the head steps when that is read back. Its followers come after
          it by themselves, by stone or by boat (mod-overseer#274).
  home    a head on another continent than it started from uses its hearthstone,
          and its followers theirs.
  bound   work_minutes() from the head's landing, WALL_MINUTES from the start: a slow
          ship ends no trip a step before its hand-in, and a road that fails cannot
          eat the family's day. HOME_MINUTES of the wall are kept for the way home.
          One trip that landed a head in KEPT_SECONDS, TRIPS_PER_DAY starts a day.
  switch  HEAD_CLASS_TRIPS=off starts none and turns the ones under way home; a
          number is the minutes from the landing.

A trip is one overseer_bridge_memo row of KIND, subject "name:start", kept
KEPT_SECONDS: the hold and the count outlive a bridge restart.

PURE: facts in, a decision or a line out. No MySQL, no clock.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace

ENV_SWITCH = "HEAD_CLASS_TRIPS"
KIND = "head_class_trip"
WHO = ("Zug",)
LEVEL = 60
FREE_SLOTS = 3
IDLE_MINUTES = 30
WORK_MINUTES = 90
WALL_MINUTES = 150
HOME_MINUTES = 20
HEARTH_AGAIN_SECONDS = 240.0
TRIPS_PER_DAY = 2
DAY_SECONDS = 86400.0
KEPT_SECONDS = 7 * DAY_SECONDS

# What a head's next class quest move asks for (guildjobs.class_move_need).
NONE, STEP, SAIL, UNREAD = "", "step", "sail", "unread"

# family leader -> minutes since its last run ended, by the realm's clock.
LAST_RUN_SQL = (
    "SELECT leader_name, TIMESTAMPDIFF(MINUTE, MAX(ended_at), NOW()) AS idle "
    "FROM overseer_dungeon_run WHERE state = 'ended' GROUP BY leader_name"
)


@dataclass(frozen=True)
class Trip:
    """One trip. Times are wall seconds, 0.0 for what has not happened: `landed` the
    head's first pass with a step on the ground it stands on, `back` the turn for
    home, `stone` the last hearthstone order. `home` is the map it started from,
    `away` the members last seen on another one."""

    name: str
    family: str
    began: float
    done: frozenset = frozenset()
    ended: float = 0.0
    why: str = ""
    home: int | None = None
    landed: float = 0.0
    back: float = 0.0
    stone: float = 0.0
    away: frozenset = frozenset()

    @property
    def subject(self) -> str:
        return "%s:%d" % (self.name, int(self.began))

    @property
    def expires(self) -> float:
        return self.began + KEPT_SECONDS

    @property
    def sailed(self) -> bool:
        return bool(self.landed) or self.name in self.away

    def value(self) -> dict:
        return {
            "family": self.family,
            "done": sorted(self.done),
            "ended": self.ended,
            "why": self.why,
            "home": self.home,
            "landed": self.landed,
            "back": self.back,
            "stone": self.stone,
            "away": sorted(self.away),
        }


@dataclass(frozen=True)
class Head:
    """What a start is judged by. `idle_minutes` None: the last run is not read."""

    name: str
    family: str
    level: int
    free_slots: int | None
    seated: bool
    tank: bool
    need: str
    idle_minutes: float | None
    follows: bool = False
    map_id: int | None = None


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def work_minutes(environ=None) -> int:
    """The minutes from the landing: the switch's number, else WORK_MINUTES."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip()
    minutes = int(raw) if raw.isascii() and raw.isdigit() else 0
    return min(minutes, WALL_MINUTES) if minutes > 1 else WORK_MINUTES


def from_memos(memos) -> list:
    """The trips of `memos`, subject -> (value, since), as _memo_read returns."""
    out = []
    for subject, (value, since) in sorted((memos or {}).items()):
        home = value.get("home")
        out.append(
            Trip(
                subject.rsplit(":", 1)[0],
                str(value.get("family") or ""),
                float(since),
                frozenset(int(q) for q in value.get("done") or ()),
                float(value.get("ended") or 0.0),
                str(value.get("why") or ""),
                None if home is None else int(home),
                float(value.get("landed") or 0.0),
                float(value.get("back") or 0.0),
                float(value.get("stone") or 0.0),
                frozenset(str(n) for n in value.get("away") or ()),
            )
        )
    return out


def live(trips, now: float) -> dict:
    """family -> its trip under way. The wall is judged here too, so a pass that
    never ends its trip cannot hold the family past WALL_MINUTES."""
    return {
        t.family: t
        for t in trips or ()
        if not t.ended and 0 <= now - t.began < WALL_MINUTES * 60
    }


def _head_refusal(head: Head) -> str:
    """Why this head is not one that makes a trip, "" when it is."""
    slots = "unread" if head.free_slots is None else head.free_slots
    for held, why in (
        (head.name not in WHO, "waits until the first trip is read"),
        (
            head.level < LEVEL,
            "is level %d, a trip starts at %d" % (head.level, LEVEL),
        ),
        (not head.seated, "has no seat in the raid"),
        (
            head.need not in (STEP, SAIL) or head.map_id is None,
            "owes no class quest step that is read",
        ),
        (head.follows, "follows its leader and cannot walk alone"),
        (
            (head.free_slots or 0) < FREE_SLOTS,
            "has %s free bag slots, %d are asked: it sells first" % (slots, FREE_SLOTS),
        ),
    ):
        if held:
            return why
    return ""


def _count_refusal(head: Head, trips, now: float) -> str:
    """Why the trips made so far leave no room for one of `head`, "" when they do."""
    under_way = live(trips, now).get(head.family)
    if under_way is not None:
        return "%s of its family is on a trip" % under_way.name
    own = [t for t in trips or () if t.name == head.name]
    if any(t.landed and now - t.began < KEPT_SECONDS for t in own):
        return "made its trip, which is read before the next"
    made = sum(1 for t in own if now - t.began < DAY_SECONDS)
    if made >= TRIPS_PER_DAY:
        return "started %d trips in 24 hours, the most a day" % made
    return ""


def _idle_refusal(minutes) -> str:
    """Why the family's last run is too near, "" when it is not."""
    if minutes is None:
        return "its family's last run is not read"
    if minutes < IDLE_MINUTES:
        return "its family ran %d minutes ago, %d are asked" % (
            int(minutes),
            IDLE_MINUTES,
        )
    return ""


def refusal(head: Head, trips, now: float, raid: bool, person: bool) -> str:
    """Why `head` starts no trip now, "" when it may."""
    why = _head_refusal(head)
    if why:
        return why
    if raid:
        return "a raid musters or is inside"
    if person:
        return "a person's order waits for its family"
    return _count_refusal(head, trips, now) or _idle_refusal(head.idle_minutes)


def start(heads, trips, now: float, done=None, raids=(), persons=()) -> tuple:
    """(the trips that start, name -> why not). At most one a family, tanks first,
    then by name. `done` name -> rewarded quests; `raids` and `persons` the families
    with a raid at work and with an order of a person."""
    refused, begun = {}, []
    for head in sorted(heads, key=lambda h: (not h.tank, h.name)):
        why = refusal(
            head,
            [*(trips or ()), *begun],
            now,
            head.family in raids,
            head.family in persons,
        )
        if why:
            refused[head.name] = why
            continue
        quests = frozenset((done or {}).get(head.name, ()))
        begun.append(Trip(head.name, head.family, now, quests, home=head.map_id))
    return begun, refused


def seen(trip: Trip, now: float, where, need: str) -> tuple:
    """(`trip` with what `where`, member -> map or None, shows; the lines to log)."""
    out, lines = trip, []
    minutes = int((now - trip.began) // 60)
    if trip.home is not None:
        for name, place in sorted(where.items()):
            if place is None or (place != trip.home) == (name in out.away):
                continue
            there = place != trip.home
            out = replace(out, away=out.away | {name} if there else out.away - {name})
            lines.append(
                "head class trip: %s's trip, %s %s map %d after %d minutes"
                % (trip.name, name, "is on" if there else "is back on", place, minutes)
            )
    if not out.landed and not out.back and need == STEP:
        out = replace(out, landed=now)
        lines.append(
            "head class trip: %s is on the ground of its quest after %d minutes"
            % (trip.name, minutes)
        )
    return out, lines


def over(
    trip: Trip,
    now: float,
    *,
    on=True,
    raid=False,
    person=False,
    need=STEP,
    minutes=None,
) -> str:
    """Why the work of `trip` is over now, "" while it goes on."""
    if not on:
        return "the switch is off"
    if raid:
        return "a raid musters or is inside"
    if person and not trip.sailed:
        return "a person's order waits for its family"
    if need == NONE:
        return "no class quest step is left"
    minutes = WORK_MINUTES if minutes is None else minutes
    if trip.landed and now - trip.landed >= minutes * 60:
        return "its %d minutes on the ground are over" % minutes
    if now - trip.began >= (WALL_MINUTES - HOME_MINUTES) * 60:
        return "%d of its %d minutes are over" % (
            WALL_MINUTES - HOME_MINUTES,
            WALL_MINUTES,
        )
    return ""


def judge(trip: Trip, now: float, *, in_run=False, **facts) -> tuple:
    """(`trip` as it stands after this pass, whether the head uses its hearthstone).

    A trip whose work is over ends where it began. One with a member on another map
    turns for home first, and ends when all are back or at the wall."""
    if in_run:
        return replace(trip, ended=now, why="its family is in a run"), False
    if now - trip.began >= WALL_MINUTES * 60:
        why = "%s; the wall of %d minutes" % (trip.why or "not done", WALL_MINUTES)
        return replace(trip, ended=now, why=why), False
    if not trip.back:
        why = over(trip, now, **facts)
        if not why:
            return trip, False
        trip = replace(trip, back=now, why=why)
    if not trip.away:
        return replace(trip, ended=now), False
    if trip.name in trip.away and now - trip.stone >= HEARTH_AGAIN_SECONDS:
        return replace(trip, stone=now), True
    return trip, False


def start_line(trip: Trip) -> str:
    return (
        "head class trip: %s starts from map %s; %s's family starts no run for at most "
        "%d minutes" % (trip.name, trip.home, trip.family, WALL_MINUTES)
    )


def back_line(trip: Trip) -> str:
    return "head class trip: %s turns for home, %s" % (trip.name, trip.why)


def end_line(trip: Trip, done_now) -> str:
    """What came of the trip: the class quests rewarded since its start."""
    new = sorted(frozenset(done_now or ()) - trip.done)
    return (
        "head class trip: %s ends after %d minutes, %s; handed in: %s; not back: %s"
        % (
            trip.name,
            int((trip.ended - trip.began) // 60),
            trip.why,
            ", ".join(map(str, new)) or "none",
            ", ".join(sorted(trip.away)) or "none",
        )
    )
