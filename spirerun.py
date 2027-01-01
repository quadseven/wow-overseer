"""The Upper Spire run: ten seats from one guild, ordered and ended by itself.

WHAT THIS IS FOR. Upper Blackrock Spire is a raid on a dungeon-type map: Map.dbc
says dungeon, MapDifficulty.dbc allows 15, and no five-man party is the intended
shape. It runs through mod-overseer's raid run (RaidDoorFor's `ubrs` row), like
Molten Core, with one difference: nobody is standing by to order it.

ONE GUILD, NOT TWO FAMILIES. The two families are opposite factions and the realm
has AllowTwoSide.Interaction.Group = 0, so the core refuses a group holding both.
The ten are the head's family and the best of his guild.

THE FLOOR IS THE REALM'S. LFGDungeons.dbc row 44, Upper Blackrock Spire, has
minimum level 56. The core's own door (dungeon_access_template, map 229) asks 45,
and the bosses are 60 to 62, so 56 is the lowest level the game itself calls this
content. The Dragonspine Door has no lock and starts open on this core, so no
seat needs the Seal of Ascension.

ONLY EARNED LEVELS SIT. A Death Knight starts at 55. Everybody else in a guild got
to the floor by playing, which is the natural rule the realm runs under.

PURE MODULE, same seam as campaignqueue.py: rows in, decisions out, nothing that
talks to MySQL. bridge.py runs the statements named here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import campaignplan
import campaignqueue
import jobs
import raidroles
import raidrun

KEYWORD = raidrun.UPPER_SPIRE
FLOOR = raidrun.MIN_LEVEL[KEYWORD]
SOURCE = "overseer:spire"
# An entry this module took back before it started. Apart from SOURCE so that
# LAST_SQL reads a person's cancel and never this module's own tidying.
SOURCE_WITHDRAWN = "overseer:spire-withdrawn"

SEATS = 10
GROUP_SIZE = 5
TANKS_NEEDED = 1
HEALERS_NEEDED = 2

DEATH_KNIGHT = 6

# ONE NIGHT'S LENGTH. A raid order has no rung that ends it; a person ends it, and
# no person is here. Four hours is a long night for a first clear and bounds a
# raid that keeps wiping.
CEILING_SECONDS = 4 * 3600
AFTER_CLEAR_SECONDS = 7 * 86400
AFTER_FAILURE_SECONDS = 86400
# A RAID THAT NEVER GOT IN HAS NOTHING TO REST FROM (#2571). The day's rest is
# for a night of wipes. A raid whose head missed the door only walked, and a
# day's wait per missed walk left a whole guild with one try a day. Three hours
# leave the family its trip to town between two tries.
AFTER_NO_ENTRY_SECONDS = 3 * 3600
# A missed quorum waits 90 minutes counted from when the module ended the order
# (quorum_ended_at), keeping AFTER_NO_ENTRY_SECONDS for other no-entry ends.
AFTER_NO_QUORUM_SECONDS = 90 * 60
# A PERSON'S STOP STICKS. The run starts itself while nobody is watching, so a
# cancelled entry holds the family's next order for a week from the cancel.
AFTER_CANCEL_SECONDS = 7 * 86400
# How long an entry may wait unstarted behind a family's campaign. A queued
# entry never reaches ending(), which reads only a running one.
QUEUED_CEILING_SECONDS = 3 * 86400
# The entries that have no person behind them, which this order may go ahead of.
PLANNED_SOURCES = frozenset(
    {campaignplan.SOURCE, campaignplan.SOURCE_JEV, campaignplan.SOURCE_STEPDOWN}
)

# The two tables differ in collation: the event table is utf8mb4_unicode_ci and
# the queue utf8mb4_0900_ai_ci, so the join names one or MySQL refuses it (1267).
_CLEARED = (
    "EXISTS(SELECT 1 FROM overseer_dungeon_run_event e WHERE "
    "e.family = q.family COLLATE utf8mb4_unicode_ci "
    "AND e.kind = 'cleared' AND e.created_at >= q.started_at"
)

# Whether the raid went in at all: the module writes its HOLD row when the head stands
# inside. ENTER says only that the raid goes to its door. One that never got through
# stood in ENTER until the night's ceiling, and read as gone in it rested a day.
_ENTERED = (
    "EXISTS(SELECT 1 FROM overseer_dungeon_run_event i WHERE "
    "i.family = q.family COLLATE utf8mb4_unicode_ci "
    "AND i.kind = 'phase' AND i.phase = 'HOLD' "
    "AND i.created_at >= q.started_at "
    "AND i.created_at <= q.finished_at) AS entered, "
)

# A CANCEL THAT CAME WITH A PERSON'S NEW QUEUE IS A REPLACE, NOT A STOP. A
# person's queue order replaces the family's whole pending queue
# (campaignqueue.CANCEL_SQL, then the new entries, in one bridge call), so the
# entries it writes land within seconds of the cancel. Every source the bridge
# writes itself starts "overseer:", so a planner or self-order entry that happens
# to follow a plain clear is never read as the person's.
# The window is written into the statement as a literal; the test holds the two
# equal.
REPLACE_WINDOW_SECONDS = 10
_REPLACED = (
    "EXISTS(SELECT 1 FROM overseer_dungeon_queue n WHERE n.family = q.family "
    "AND n.id > q.id AND LEFT(n.source, 9) <> 'overseer:' "
    "AND n.created_at BETWEEN q.finished_at - INTERVAL 10 SECOND "
    "AND q.finished_at + INTERVAL 10 SECOND) AS replaced"
)

# WHEN THE MODULE ENDS AN ORDER FOR NO QUORUM (#2571). mod-overseer writes a
# phase=IDLE event whose detail ends with this phrase (overseer_decisions.cpp)
# and holds IDLE permanently until a new order is given. A wipe also returns to
# IDLE, without this suffix, because the module re-forms after sickness. A raid
# that went in and spent its tries at the bosses ends with the same phrase; it
# entered, so it rests AFTER_FAILURE_SECONDS.
ORDER_ENDED = "the order ends"
_QUORUM_ENDED_AT = (
    "(SELECT UNIX_TIMESTAMP(e.created_at) FROM overseer_dungeon_run_event e WHERE "  # noqa: S608 - constant fragments only
    "e.family = q.family COLLATE utf8mb4_unicode_ci "
    "AND e.kind = 'phase' AND e.phase = 'IDLE' "
    "AND SUBSTR(e.detail, -%d) = '%s' "
    "AND e.created_at >= q.started_at "
    "AND e.created_at <= q.finished_at "
    "AND NOT EXISTS (SELECT 1 FROM overseer_dungeon_run_event a WHERE "
    "a.family = e.family AND a.id > e.id AND a.created_at <= q.finished_at "
    "AND a.kind = 'phase' AND a.phase IN ('FORM', 'ENTER')) "
    "ORDER BY e.id DESC LIMIT 1) AS quorum_ended_at" % (len(ORDER_ENDED), ORDER_ENDED)
)

# The last entry this module wrote and did not take back itself, newest first.
LAST_SQL = (
    "SELECT q.id, q.status, UNIX_TIMESTAMP(q.finished_at) AS finished_at, "  # noqa: S608 - constant fragments only
    + _CLEARED
    + " AND e.created_at <= q.finished_at) AS cleared, "
    + _ENTERED
    + _REPLACED
    + ", "
    + _QUORUM_ENDED_AT
    + " FROM overseer_dungeon_queue q WHERE q.family = %s AND q.keyword = %s "
    "AND q.source = %s AND q.status IN ('done', 'cancelled') "
    "ORDER BY q.id DESC LIMIT 1"
)
# The head's failed door walks since the entry started: the module's raid run
# writes one RESTAGE phase row each time the head misses staging. A door the
# head cannot reach held both families for a whole ceiling on 2026-12-06, with
# the run walking back and forth at Blackrock Mountain (#3805).
RESTAGES_TO_END = 2
# ONLY THE MISSES SINCE THE HEAD WAS LAST AT THE DOOR (#2571). A late head still
# arrives while the raid rests, and counting the walks it missed before ended
# the order with the raid's head at staging. The module says the arrival in this
# phase row, or goes straight in with an ENTER row.
HEAD_ARRIVED = "RESTAGE -> ASSEMBLE: the head reached staging"
_RESTAGES = (
    "(SELECT COUNT(*) FROM overseer_dungeon_run_event e WHERE "  # noqa: S608 - constant fragments only
    "e.family = q.family COLLATE utf8mb4_unicode_ci "
    "AND e.kind = 'phase' AND e.phase = 'RESTAGE' "
    "AND e.created_at >= q.started_at "
    "AND NOT EXISTS (SELECT 1 FROM overseer_dungeon_run_event a WHERE "
    "a.family = e.family AND a.id > e.id AND a.kind = 'phase' "
    "AND (a.phase = 'ENTER' OR SUBSTR(a.detail, 1, %d) = '%s')))"
    % (len(HEAD_ARRIVED), HEAD_ARRIVED)
)
_QUORUM_ENDED = (
    "EXISTS(SELECT 1 FROM overseer_dungeon_run_event e WHERE "  # noqa: S608 - constant fragments only
    "e.family = q.family COLLATE utf8mb4_unicode_ci "
    "AND e.kind = 'phase' AND e.phase = 'IDLE' "
    "AND SUBSTR(e.detail, -%d) = '%s' "
    "AND e.created_at >= q.started_at "
    "AND NOT EXISTS (SELECT 1 FROM overseer_dungeon_run_event a WHERE "
    "a.family = e.family AND a.id > e.id "
    "AND a.kind = 'phase' AND a.phase IN ('FORM', 'ENTER')))"
    % (len(ORDER_ENDED), ORDER_ENDED)
)
# The standing entry: how long it has run, how long since it was written,
# whether it has a clear, how often its head failed the door walk since it
# last stood at the door, and whether the module already ended the order for
# want of a quorum.
STANDING_SQL = (
    "SELECT TIMESTAMPDIFF(SECOND, q.started_at, NOW()) AS age, "  # noqa: S608 - constant fragments only
    "TIMESTAMPDIFF(SECOND, q.created_at, NOW()) AS queued_age, "
    + _CLEARED
    + ") AS cleared, "
    + _RESTAGES
    + " AS restages, "
    + _QUORUM_ENDED
    + " AS quorum_ended FROM overseer_dungeon_queue q WHERE q.id = %s"
)
SHIFT_SQL = (
    "UPDATE overseer_dungeon_queue SET position = position + 1 "
    "WHERE id = %s AND status = 'queued'"
)
# THE STATEMENT REFUSES A SECOND ENTRY ITSELF: the pass's rows can be stale,
# because a person's order runs the same pass, and the table has no unique key.
ORDER_SQL = (
    "INSERT INTO overseer_dungeon_queue (family, position, keyword, runs_wanted, source) "
    "SELECT %s, %s, %s, %s, %s FROM (SELECT 1) AS one WHERE NOT EXISTS (SELECT 1 FROM "
    "overseer_dungeon_queue p WHERE p.family = %s AND p.keyword = %s "
    "AND p.status IN ('queued', 'active'))"
)
# Guarded on 'queued': a started entry cannot be taken back here.
WITHDRAW_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'cancelled', finished_at = NOW(), "
    "source = %s WHERE id = %s AND status = 'queued'"
)


@dataclass(frozen=True)
class Lineup:
    """Two groups of seats, or why not. Never both."""

    groups: tuple
    short: str

    def as_dict(self) -> dict:
        """The shape raidrun.seat_rows reads."""
        return {"groups": list(self.groups)}


@dataclass(frozen=True)
class Slot:
    """Where the order goes: its position, and the queued ids moved down."""

    position: int
    shift: tuple


@dataclass(frozen=True)
class Last:
    finished_at: float
    cleared: bool
    cancelled: bool = False
    # Cancelled by a person's queue order that wrote new entries with it.
    replaced: bool = False
    # Whether the raid went through its door. True when nobody read it, so a
    # read without the answer keeps the longer wait.
    entered: bool = True
    # When the module ended the order for want of a quorum (epoch seconds), or None.
    quorum_ended_at: float | None = None

    @property
    def stopped(self) -> bool:
        """A person's stop: cancelled, and no new queue came with the cancel."""
        return self.cancelled and not self.replaced

    @property
    def _missed_quorum(self) -> bool:
        return (
            not self.stopped
            and not self.cleared
            and not self.entered
            and self.quorum_ended_at is not None
        )

    @property
    def wait_since(self) -> float:
        """Epoch seconds the cooldown counts from (module end on missed quorum)."""
        if self._missed_quorum and self.quorum_ended_at is not None:
            return self.quorum_ended_at
        return self.finished_at

    @property
    def wait(self) -> int:
        """Seconds from its end until the next order may be written.

        A replace waits out the run's own outcome: the person's new entries
        already stand in front of this order (_stands_ahead).
        """
        if self.stopped:
            return AFTER_CANCEL_SECONDS
        if self.cleared:
            return AFTER_CLEAR_SECONDS
        if self._missed_quorum:
            return AFTER_NO_QUORUM_SECONDS
        return AFTER_FAILURE_SECONDS if self.entered else AFTER_NO_ENTRY_SECONDS


def last_of(done: dict | None) -> Last | None:
    """The Last of a LAST_SQL row, or None when there is no such row."""
    if not done:
        return None
    q_at = done.get("quorum_ended_at")
    return Last(
        float(done["finished_at"] or 0),
        bool(done["cleared"]),
        done["status"] == "cancelled",
        bool(done.get("replaced")),
        bool(done.get("entered", True)),
        float(q_at) if q_at is not None else None,
    )


def _seat_of(member: dict) -> str:
    role = raidroles.role_of(member)
    if role == "tank":
        return raidroles.SEAT_TANK
    if role == "healer":
        return raidroles.SEAT_HEALER
    return raidroles.SEAT_DAMAGE


def _seated(member: dict, seat: str) -> dict:
    tree = member.get("spec") or ""
    return dict(
        member,
        role=seat,
        duty=raidroles.seat_duty(member.get("class_id"), tree) if tree else seat,
    )


def _names(members: list) -> str:
    return ", ".join(sorted(str(m.get("name")) for m in members))


def family_short(level_rows: list, family: list) -> str:
    """Why the family itself holds the run, or "". A row is read per name."""
    mine = [m for m in level_rows if m.get("name") in set(family)]
    missing = sorted(set(family) - {m.get("name") for m in mine})
    if missing:
        return "%s not found in the guild" % ", ".join(missing)
    under = [m for m in mine if int(m.get("level") or 0) < FLOOR]
    if under:
        return "the family needs level %d: %s" % (FLOOR, _names(under))
    return ""


def _level(member: dict) -> int:
    return int(member.get("level") or 0)


def _class(member: dict) -> int:
    return int(member.get("class_id") or 0)


def _pool(rows: list, family: list) -> list:
    """The guild's natural members at the floor: who can reach the door first
    (`with_reach`), then the highest level, then the nearest."""
    fits = [
        m
        for m in rows
        if m.get("name") not in set(family)
        and _level(m) >= FLOOR
        and _class(m) != DEATH_KNIGHT
    ]

    def key(member: dict) -> tuple:
        rank, yards = member.get("reach") or (0, 0.0)
        return rank, -_level(member), yards, str(member.get("name"))

    return sorted(fits, key=key)


# How well a member can get to the door, best first. The raid needs all ten, so
# a member inside another run is a seat that stays empty.
COMING, FREE_THERE, BUSY_THERE, OVERSEAS, IN_A_RUN, UNSEEN = range(6)
_CONTINENTS = frozenset({0, 1, 530, 571})


def _reach(place: dict | None, door, coming, busy) -> tuple:
    """(rank, yards to the door's stone) of one member's snapshot row."""
    if place is None or place.get("map_id") is None:
        return UNSEEN, math.inf
    name, map_id = str(place["name"]), int(place["map_id"])
    if map_id not in _CONTINENTS or int(place.get("group_leader") or 0):
        return IN_A_RUN, math.inf
    if map_id != int(door.map_id):
        return OVERSEAS, math.inf
    yards = math.hypot(
        float(place.get("x") or 0) - float(door.x),
        float(place.get("y") or 0) - float(door.y),
    )
    if name in coming:
        return COMING, yards
    return (BUSY_THERE if name in busy else FREE_THERE), yards


def with_reach(members: list, places: list, door, coming=(), busy=()) -> list:
    """The members, each with `reach`, which `_pool` picks by.

    `places` are the fresh snapshot rows, `door` the meeting stone beside the
    raid's door, `coming` who already walks to that stone for this order or
    stands there, `busy` who another errand holds.
    """
    at = {str(row["name"]): row for row in places}
    return [
        dict(m, reach=_reach(at.get(str(m.get("name"))), door, coming, busy))
        for m in members
    ]


def _fill_role(placed: list, pool: list, seat: str, wanted: int) -> str:
    """Seat `wanted` of `seat` out of `pool`, in place; what is still owed."""
    owed = wanted - sum(1 for m in placed if m["role"] == seat)
    fits = [m for m in pool if _seat_of(m) == seat][: max(owed, 0)]
    placed += [_seated(m, seat) for m in fits]
    pool[:] = [m for m in pool if m not in fits]
    if len(fits) < owed:
        return "%d more %s at level %d" % (owed - len(fits), seat, FLOOR)
    return ""


# WHO CANNOT LEAVE THE PLACE IT STANDS IN (#2571). The order needs all ten at the
# door, and one stuck member ended every try. The stranded rule fires a member's
# own stone about every ten minutes while it does not close on its leader; four
# refused in two hours with none that landed is a member nothing moves.
STUCK_REFUSALS = 4
STUCK_SQL = (
    "SELECT target_name AS name, SUM(status = 'unchanged') AS refused, "
    "SUM(status = 'applied') AS landed FROM overseer_command "
    "WHERE kind = 'hearth' AND created_at > NOW() - INTERVAL 2 HOUR "
    "AND target_name IN ({holes}) GROUP BY target_name"
)


def stuck(rows: list) -> frozenset:
    """The names of STUCK_SQL's rows that nothing moves."""
    return frozenset(
        str(r["name"])
        for r in rows
        if int(r.get("refused") or 0) >= STUCK_REFUSALS
        and not int(r.get("landed") or 0)
    )


def without_stuck(members: list, family: list, head: str, names) -> tuple:
    """(members, family) without `names`, for one order's ten. The head stays:
    the raid forms on its group."""
    out = set(names) - {head}
    return (
        [m for m in members if m.get("name") not in out],
        [n for n in family if n not in out],
    )


def lineup(members: list, family: list, extras: list | tuple = ()) -> Lineup:
    """Ten seats from `members` (a guild), the family (and any named `extras`)
    guaranteed, or why not."""
    short = family_short(members, family)
    if short:
        return Lineup((), short)
    rows = [raidroles.with_spec(m) for m in members]
    family_set = set(family)
    mine = [m for m in rows if m.get("name") in family_set]
    knights = [m for m in mine if _class(m) == DEATH_KNIGHT]
    if knights:
        return Lineup((), "a Death Knight never sits: %s" % _names(knights))
    extra_lower = {str(n).lower() for n in (extras or ())}
    named_extras = [
        m
        for m in rows
        if m.get("name") not in family_set
        and str(m.get("name") or "").lower() in extra_lower
        and _class(m) != DEATH_KNIGHT
    ]
    taken = family_set | {m.get("name") for m in named_extras}
    pool = _pool(rows, list(taken))
    placed = [_seated(m, _seat_of(m)) for m in mine]
    placed += [
        _seated(m, _seat_of(m)) for m in named_extras[: max(SEATS - len(placed), 0)]
    ]
    shortfalls = []
    if len(placed) < SEATS:
        shortfalls = [
            _fill_role(placed, pool, raidroles.SEAT_TANK, TANKS_NEEDED),
            _fill_role(placed, pool, raidroles.SEAT_HEALER, HEALERS_NEEDED),
        ]
        placed += [
            _seated(m, raidroles.SEAT_DAMAGE) for m in pool[: SEATS - len(placed)]
        ]
    if len(placed) < SEATS:
        shortfalls.append("%d of %d seats at level %d" % (len(placed), SEATS, FLOOR))
    said = "; ".join(line for line in shortfalls if line)
    if said:
        return Lineup((), said)
    groups = tuple(
        {"number": n + 1, "members": placed[n * GROUP_SIZE : (n + 1) * GROUP_SIZE]}
        for n in range(SEATS // GROUP_SIZE)
    )
    return Lineup(groups, "")


def _stands_ahead(rows: list) -> list:
    """The rows the order may not go in front of: anything running, a person's
    queued entry, and the door a running step-down hands back to, because the
    dungeon pace reads the row after a step-down as that door."""
    ordered = sorted(rows, key=lambda r: int(r["position"]))
    ahead = [
        r
        for r in ordered
        if r.get("status") == campaignqueue.ACTIVE
        or str(r.get("source")) not in PLANNED_SOURCES
    ]
    head = ordered[0] if ordered else {}
    if (
        len(ordered) > 1
        and head.get("status") == campaignqueue.ACTIVE
        and head.get("source") == campaignplan.SOURCE_STEPDOWN
        and ordered[1] not in ahead
    ):
        ahead.append(ordered[1])
    return ahead


def order_slot(
    rows: list, last: Last | None, now: float, keyword: str = KEYWORD
) -> Slot | None:
    """Where to write the order this pass, or None when none is owed.

    NEVER OVER A RUNNING CAMPAIGN OR A PERSON'S ORDER. Those keep their turn
    and this sits behind them, in front of what a planner queued, which only
    waits a turn. A running planner campaign without a goal item (and not a
    step-down) yields to the queued raid once its current run ends
    (campaignqueue.step); a person's order keeps its full turn.
    """
    if any(
        str(r.get("keyword")) == keyword
        and str(r.get("status")) in ("queued", "active")
        for r in rows
    ):
        return None
    if last is not None and now - last.wait_since < last.wait:
        return None
    ahead = _stands_ahead(rows)
    behind = [r for r in rows if r not in ahead]
    if ahead:
        position = max(int(r["position"]) for r in ahead) + 1
    elif behind:
        position = min(int(r["position"]) for r in behind)
    else:
        position = 0
    moved = [r for r in behind if int(r["position"]) >= position]
    # Highest first, so a position is never held twice mid-way through the walk.
    moved.sort(key=lambda r: -int(r["position"]))
    return Slot(position, tuple(int(r["id"]) for r in moved))


def _span(seconds: float) -> str:
    """A wait in plain words: days and hours, or minutes under an hour."""
    seconds = max(int(seconds), 0)
    days, rest = divmod(seconds, 86400)
    hours = rest // 3600
    if days:
        return "%d days %d hours" % (days, hours)
    if hours:
        return "%d hours" % hours
    return "%d minutes" % (rest // 60)


def held_line(reason: str, by: str = "the operator") -> str:
    """Why a family under a hold is never read by this pass."""
    return "held by %s, so no Upper Spire order is written (%s)" % (
        by,
        reason or "no reason given",
    )


def wait_line(last: Last, now: float) -> str:
    """Why the order waits out the family's last entry, and for how long."""
    if last.stopped:
        what = "its last order was cancelled by a person"
    elif last.replaced and not last.cleared:
        what = "its last order was replaced by a person's queue and did not clear"
    elif last.cleared:
        what = "its last run cleared"
    elif last.entered:
        what = "its last run did not clear"
    else:
        what = "its last raid never went in"
    return "waits: %s, %s left" % (what, _span(last.wait - (now - last.wait_since)))


def behind_line(rows: list, slot: Slot) -> str:
    """The entries the order sits behind, or "" when it goes first."""
    ahead = [r for r in _stands_ahead(rows) if int(r["position"]) < slot.position]
    return ", ".join(
        "%s (%s)" % (r.get("keyword"), r.get("status"))
        for r in sorted(ahead, key=lambda r: int(r["position"]))
    )


def withdrawal(rows: list, short: str, queued_age_seconds: float) -> int | None:
    """The id of this module's unstarted entry to take back, or None.

    A start is withheld while the lineup is short, so without this a short
    entry at the head would block the family's queue for good. Only ever this
    module's own entry that has not started: a campaign is not touched.
    """
    for row in rows:
        if str(row.get("keyword")) != KEYWORD:
            continue
        if row.get("status") != campaignqueue.QUEUED or row.get("source") != SOURCE:
            return None
        if short or queued_age_seconds >= QUEUED_CEILING_SECONDS:
            return int(row["id"])
        return None
    return None


def ending(
    rows: list,
    cleared: bool,
    age_seconds: float,
    restages: int = 0,
    keyword: str = KEYWORD,
    source: str = SOURCE,
    quorum_ended: bool = False,
):
    """The campaignqueue.Move that ends a raid's own standing entry, or None.

    `keyword` and `source` name the raid and the self-order's writer: this
    module's, or mcorder's for Molten Core.

    It ends on a clear, when the module ended the order for want of a quorum or
    with its tries at the bosses spent (IDLE with ORDER_ENDED), at the night's ceiling, or once the head has
    failed the door walk RESTAGES_TO_END times without arriving. An operator's
    own standing order is left to the operator. One typed as a sentence asks for
    one run now and leaves nobody to end it, so it ends as a self-order does
    (campaignqueue.TALK_SOURCE, #4623). The next pass starts the family's next
    entry, because the head row has moved on. Ended without a clear, the next
    order waits out AFTER_FAILURE_SECONDS, or AFTER_NO_ENTRY_SECONDS when the
    raid never went in.
    """
    if not rows or str(rows[0].get("keyword")) != keyword:
        return None
    head = rows[0]
    if head.get("status") != campaignqueue.ACTIVE:
        return None
    if head.get("source") not in (source, campaignqueue.TALK_SOURCE):
        return None
    if cleared:
        why = "cleared"
    elif quorum_ended:
        why = (
            "the module ended the order: no quorum at the door, or its tries at "
            "the bosses are spent"
        )
    elif int(restages) >= RESTAGES_TO_END:
        why = "the head failed the door walk %d times" % int(restages)
    elif age_seconds >= CEILING_SECONDS:
        why = "the night's ceiling passed"
    else:
        return None
    return campaignqueue.Move(
        finish=int(head["id"]),
        quest=True,
        released_raid_job=jobs.raid_job(keyword),
        why="the %s run is over: %s" % (raidrun.place(keyword), why),
    )
