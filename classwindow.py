"""The window a family has for a class quest step that lies too far away (#4431).

WHY THIS EXISTS. familyclass.py lets a family member walk 2,500 yards to a
quest giver between two runs. The tanks and healers of the two families that
lead the raids owed class quests for weeks with a giver 4,000 to 6,600 yards
away, and one of them carried a finished quest around: every pass said "too far
for the gap between runs", because nobody knew how long the gap was.

TWO GAPS ARE LONG ENOUGH.

  no quorum     A raid order that ended because too few came is written again
                90 minutes after the module ended it
                (spirerun.AFTER_NO_QUORUM_SECONDS). The window lasts until then,
                and the member must be able to go there AND come back in it.
  after a run   Between two dungeon runs the family may take a step on the land
                where it stands: AFTER_RUN_SECONDS in all, once in
                AFTER_RUN_EVERY_MINUTES for a family, and only while its last
                run ended no longer ago than that. The gap itself has no known
                length, so the step's own time is its length. Nobody comes back from it;
                the family goes on from there.

A STEP IS ADMITTED ONLY WHEN ITS LONGEST TIME FITS what is left of the window
(`trip_seconds`), so the raid or the run after it is never kept waiting by a
walk that was too long from the start.

WHAT CLOSES IT: a family on a dungeon or raid job, a raid order that is next or
runs, and anything a person ordered. Those have priority over a class quest.

WHILE A TRIP IS UNDER WAY the campaign planner's next run waits for it (`Trip`),
never longer than the trip's own time. A town errand goes on without the member,
and no new one starts, because it would hearth the leader away.

A SEA IS CROSSED for one thing only: a follower's finished quest whose ender
stands on the other continent, after a missed quorum, with its own hearthstone
ready and bound on its leader's land. The module brings a member back to its
leader's land as soon as it is ashore, unless the crossing's row names a leave
in minutes; so none is planned until the running module says it takes one.

PURE: facts in, an answer out. The bridge reads the rows and keeps the trips.
"""

from __future__ import annotations

from dataclasses import dataclass

import campaignqueue
import raidrun
import spirerun

NO_QUORUM, AFTER_RUN = "no quorum", "after a run"

AFTER_RUN_SECONDS = 30 * 60
AFTER_RUN_EVERY_MINUTES = 4 * 60

# A run is 7 yards a second, but a long walk stops on its way, so a trip is
# counted at 5. A third of the way is lost to bends, as familyclass.WALK_YARDS
# counts it.
RUN_YARDS_PER_SECOND = 5.0
DETOUR = 4.0 / 3.0
# Setting off, the talk with the giver, and the bridge's own passes between them.
TALK_SECONDS = 5 * 60

# A crossing that lands took 12 minutes on average and 30 at most (two days of
# class quest crossings on the dev realm). The way home is the hearthstone.
CROSSING_SECONDS = 30 * 60
# The longest leave the module takes on a crossing row, and the build fact that
# says it takes one (overseer_build `crossing_leave`).
LEAVE_MAX_MINUTES = 90
LEAVE_FACT, LEAVE_VALUE = "crossing_leave", "leave"
# A druid's own teleport to Moonglade and back by hearthstone: the two casts and
# the asks around them. Its leave has this much to spare over the errand.
CASTS_SECONDS = 2 * 60
LEAVE_SPARE_SECONDS = 5 * 60
# A cast that did not start holds the next teleport this long, not for ever:
# nothing else may make the member cast.
FAILED_CAST_SECONDS = 2 * 60 * 60

# A standing town errand lets a follower go when its bags have this much room:
# the errand is there for bag room, and the member needs none.
ERRAND_FREE_SLOTS = 8


@dataclass(frozen=True)
class Window:
    """An open window: which gap it is, and how many seconds of it are left."""

    kind: str
    left: float

    @property
    def comes_back(self) -> bool:
        return self.kind == NO_QUORUM


@dataclass(frozen=True)
class Trip:
    """A member on its way in a window, until `until` on the bridge's clock.
    `began` is the epoch second it set off, to tell its rows from older ones."""

    name: str
    family: str
    kind: str
    until: float
    began: float
    # On leave on another land than its leader: only its way home ends the trip,
    # not a giver's answer.
    away: bool = False


def _from_a_person(source) -> bool:
    """The overseer's own writers are "overseer:..."; an unnamed one counts as
    a person, so nobody's order is made to wait by a missing word."""
    return not str(source or "").startswith("overseer:")


def ordered_first(rows) -> str:
    """What in a family's pending queue rows goes before a class quest, or "".
    `rows` are campaignqueue.pending_by_family's, in queue order. A raid closes
    the window when it is next or under way, not while it waits hours behind a
    dungeon order; a person's order closes it anywhere."""
    rows = list(rows or ())
    if rows and raidrun.is_raid(str(rows[0].get("keyword") or "")):
        return "a raid order is next"
    for row in rows:
        if _from_a_person(row.get("source")):
            return "a person ordered a run"
    return ""


def no_quorum(last, now: float) -> Window | None:
    """The rest of the wait after a raid order that ended without a quorum.
    `last` is spirerun.last_of's answer for the family."""
    if last is None or last.wait != spirerun.AFTER_NO_QUORUM_SECONDS:
        return None
    left = last.wait_since + last.wait - now
    if not 0 < left <= last.wait:
        return None
    return Window(NO_QUORUM, left)


def after_run(ended_age, walk_ages) -> Window | None:
    """The window after a finished dungeon run. `ended_age` is how many seconds
    ago the family's newest run ended, None when it has none; `walk_ages` the
    minutes since each class quest walk of the family's members."""
    if ended_age is None or not 0 <= int(ended_age) <= AFTER_RUN_EVERY_MINUTES * 60:
        return None
    if any(int(age) < AFTER_RUN_EVERY_MINUTES for age in walk_ages or ()):
        return None
    return Window(AFTER_RUN, float(AFTER_RUN_SECONDS))


def trip_seconds(yards: float, window: Window) -> float:
    """The longest a step `yards` away takes in this window, the way back
    included when the member has to be back."""
    way = float(yards) * DETOUR / RUN_YARDS_PER_SECOND
    return TALK_SECONDS + way * (2 if window.comes_back else 1)


def refusal(yards: float, window: Window) -> str:
    """Why a step this far away does not fit the window, or ""."""
    needs = trip_seconds(yards, window)
    if needs <= window.left:
        return ""
    return "giver is %d yards away: %d minutes%s, and the window (%s) has %d left" % (
        int(yards),
        int(needs // 60),
        " there and back" if window.comes_back else "",
        window.kind,
        int(window.left // 60),
    )


def crossing_seconds(yards_ashore: float) -> float:
    """The longest a hand-in across the sea takes: the crossing, the way from
    the landing, the talk, and home by hearthstone."""
    way = float(yards_ashore) * DETOUR / RUN_YARDS_PER_SECOND
    return CROSSING_SECONDS + way + TALK_SECONDS


def crossing_refusal(yards_ashore: float, window) -> str:
    """Why a hand-in across the sea is held, or "". Only the wait after a missed
    quorum is long enough, and its end is known."""
    if window is None or window.kind != NO_QUORUM:
        return "giver is across the sea: only the wait after a missed quorum is long enough"
    needs = crossing_seconds(yards_ashore)
    if needs <= window.left:
        return ""
    return (
        "giver is across the sea: %d minutes there and home, and the window has %d left"
        % (
            int(needs // 60),
            int(window.left // 60),
        )
    )


def errand_seconds(yards: float) -> float:
    """The longest an errand on foot takes: the way, the talk and the casts."""
    way = float(yards) * DETOUR / RUN_YARDS_PER_SECOND
    return way + TALK_SECONDS + CASTS_SECONDS


def by_boat_seconds(yards_to_pier: float) -> float:
    """The longest the module takes to bring a member back by boat."""
    return CROSSING_SECONDS + float(yards_to_pier) * DETOUR / RUN_YARDS_PER_SECOND


def teleport_refusal(errand: float, back: float, window) -> str:
    """Why a druid's teleport errand is held, or "": it is there and back again
    inside the window, whichever way it comes home."""
    if window is None:
        return "teleport waits for a long gap between runs"
    if errand + back <= window.left:
        return ""
    return "teleport errand takes %d minutes there and back, and the window has %d" % (
        int((errand + back) // 60),
        int(window.left // 60),
    )


def errand_leave_minutes(errand: float) -> int:
    """The leave a teleport errand asks for: its time and some to spare."""
    minutes = int((errand + LEAVE_SPARE_SECONDS + 59) // 60)
    return max(1, min(LEAVE_MAX_MINUTES, minutes))


def leave_minutes(window) -> int:
    """The leave a crossing in this window asks for: never past its end."""
    return max(1, min(LEAVE_MAX_MINUTES, int(window.left // 60)))


def cast_failed(row) -> bool:
    """Whether a member's newest finished cast (status and age in seconds) left
    it standing, lately enough to hold its teleport."""
    if not row or row.get("status") != "unchanged":
        return False
    return int(row.get("age") or 0) < FAILED_CAST_SECONDS


def leave_supported(build_value) -> bool:
    """Whether the running module takes a leave on a crossing row."""
    return str(build_value or "").strip().lower() == LEAVE_VALUE


def free_of_errand(member, leader: str) -> bool:
    """Whether a town errand lets this member go for its class quest: a follower
    with room in its bags and a window. The leader carries the errand."""
    return (
        getattr(member, "class_window", None) is not None
        and member.name != leader
        and member.free_slots is not None
        and int(member.free_slots) >= ERRAND_FREE_SLOTS
    )


def under_way(trips, names, now: float) -> list:
    """The trips of these members that are still inside their time."""
    wanted = set(names or ())
    return [t for t in trips or () if t.name in wanted and now < t.until]


def hold_line(trips, move, now: float) -> str:
    """Why the planner's next run waits for these trips, or "". Never for a raid
    and never for a run that a person ordered."""
    if not trips or raidrun.is_raid(move.keyword):
        return ""
    if _from_a_person(move.order_source):
        return ""
    last = max(trips, key=lambda t: t.until)
    return (
        "class window: %s on a class quest step; %s waits at most %d more minute(s)"
        % (
            ", ".join(sorted(t.name for t in trips)),
            campaignqueue._place(move.keyword),
            max(1, int((last.until - now + 59) // 60)),
        )
    )


# A member's newest class quest row since it set off: a walk that failed ends
# its trip, and so does the giver's answer when nobody has to come back.
TRIP_ROW_SQL = (
    "SELECT source, status FROM overseer_command WHERE target_name = %s "
    "AND source IN (%s, %s, %s, %s, %s) AND created_at >= FROM_UNIXTIME(%s) "
    "ORDER BY id DESC LIMIT 1"
)
FAILED = frozenset({"error", "unchanged"})


def over(trip: Trip, row) -> bool:
    """Whether the newest row of a trip ends it before its time."""
    if not row:
        return False
    status, action = row.get("status"), str(row.get("source") or "").split(":")[1:2]
    if action == ["hearth"]:
        # It is home, or the module brings it home when its leave ends.
        return status == "applied"
    if str(status or "") in FAILED:
        return True
    if trip.away or trip.kind != AFTER_RUN:
        return False
    return action == ["classquest"] and status == "delivered"
