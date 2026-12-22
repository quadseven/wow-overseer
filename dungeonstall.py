"""Leave a door the family stalls at twice running (#1041).

WHY THIS EXISTS. On 2026-10-15 a family ran Shadowfang Keep eleven times in a
row with no clear. Every run credited the same first four or six encounters,
then stopped: mod-overseer's clearing watchdog spent its three `dc skip`s, the
dungeon module switched itself off with nothing left it could reach, and the
run ended "stalled". The campaign's job still read `dungeon:shadowfang`, so
mod-overseer opened the next run of the same door half a minute later. The
pace ladder (dungeonpace.py) steps a family down after two WIPES; a stall is
not a wipe, nobody died, and nothing else in the bridge read it.

WHAT COUNTS (`stall_of`, `stuck_doors`). Per Run keyword (campaignplan.RUNS,
an alternate door counting toward its wing), the two latest runs that met the
dungeon (dungeonpace.FOUGHT; a staging or reset failure never reached an
encounter and is skipped, and so is a run that ended within
dungeonpace.NON_ENTRY_SECONDS of opening, #2092). The door is STUCK when both stalled and the later
got no further than the earlier: every encounter it credited the earlier had
credited too. "The same boss" is the common case; a later stall at an EARLIER
boss is the same wall reached on a worse day (the family alternated between
encounter 4 and encounter 6 all afternoon), and a later stall FURTHER in is
progress, which earns the door another run.

  A run stalled when its row says `stalled` or the timeline holds a
  `stalled` row for it (the hearth fallback can close the row under another
  word). How far it got is the mask on its last `boss` row, 0 for none.

WHAT HAPPENS (`leave`, carried out by the bridge). When the family's queue head
is a stuck door, every pending entry for that door is cancelled (except an
operator's order, which is held for ORDER_BACKOFF and then runs again, #2216), the family is
put on the default job at once (mod-overseer stands its run coordinator down
on a job that leaves `dungeon`, and walks the party out if it is inside), and
a closed overseer_dungeon_pace row (decision DECISION) records why. The next
queue pass starts the next entry, or the planner chooses a door, refusing a
stuck one (`barred`, campaignplan.REFUSED_STALLED); with neither the family
quests.

HOW LONG. As long as the two stalls are the door's latest fought runs inside
WINDOW_HOURS, the same window the pace ladder reads. A door that has aged out
of it is offered again, on the chance the module that stalled it has changed.

WHY IT IS THE HEAD'S CLOCK (`silent_run`, #1374). The realm's stuck read gave
one family 4 hours 3 minutes with no quest, level or gear change on "the
gnomeregan dungeon job (run 7 of 27)", the longest stuck line for four ticks
running on 2026-10-22/23, and no reason recorded. The first breaker for it
timed the ACTIVE RUN from its own start, so it saw neither shape that reading
can be: each new run began the clock again, so a campaign of short runs never
reached two hours, and a family with no open run (between runs, or the phases
before a run row exists) had no clock at all. It also read `portal_keyword`,
which a realm before the worldserver roll cannot answer, and that read as no
silence. The head of the queue is what puts a family on the job, so the clock
is the head's and the family's, like the stuck read's own.

THE WEDGE AT THE DOOR (#2151) is the third shape, judged below (`door_unreachable`,
`party_held`, `member_dead`): a run that never ends at all, because the leader
cannot get through the door to finish or fail it. It is judged from the watch's
restart fold and the module's member states, never from presence inside, and
its leave is the same leave: stand the family down and the coordinator lets
the party go.

WHAT CAUSED THAT READING is not fully measured: no run or event rows from those
hours were read for it. Two parts are known from code and later measurements.
The stuck read then counted no boss credit (Members page fixed in #1473), so
runs clearing bosses read as still, and a repeat campaign writes no quest,
level or equip. The same family measured the next night (#1400) spent most of
its hours held at the bag floor with one run completed, and then repeated a
door that taught nothing, which the dry-door rule (#1400) now ends.

PURE MODULE: rows in, decisions and sentences out. The bridge reads and writes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

import campaignplan
import council
import dungeonpace
import jobs

# The pace table's decision for a door left after two stalls. Recorded closed:
# it opens no stretch for the ladder to close later.
DECISION = "stall_out"
# The pace row for an operator's order the breaker held instead of leaving
# (#2216). It bars no door for the planner: only the order's own backoff reads it.
ORDER_DECISION = "order_held"
# How long a held operator order waits before it runs again. One named
# constant, far shorter than WINDOW_HOURS: the order is the operator's, so the
# door is not barred for two days, only given a short rest.
ORDER_BACKOFF = timedelta(minutes=15)
STALLED = "stalled"
WINDOW_HOURS = dungeonpace.WINDOW_HOURS
NO_PROGRESS_AFTER = timedelta(hours=2)

RUNS_SQL = (
    "SELECT id, map_id, portal_keyword, outcome, started_at, ended_at "
    "FROM overseer_dungeon_run "
    "WHERE state = 'ended' AND leader_name IN ({holes}) "
    "AND started_at >= NOW() - INTERVAL %s HOUR ORDER BY id"
)
# THE DOOR FROM THE RUN'S OWN TIMELINE, on a realm whose ledger has no
# `portal_keyword` yet (the column comes with a worldserver roll). Every
# timeline row names the portal the run went through, so the first one is the
# run's door. The two tables sit in different collation groups (tracked privately);
# they meet only on the integer run id, and the one string test is written in
# the timeline's own collation. Without this, RUNS_SQL failed on such a realm,
# the stall reads came back empty, and nothing was ever stuck: on the dev
# realm 2026-10-23 the Alliance family stalled at the Cathedral and Uldaman
# for days, stepping down and back up between them, while every pass read "the
# run ledger by door cannot be read on this realm".
RUNS_SQL_TIMELINE = (
    "SELECT r.id, r.map_id, (SELECT e.portal FROM overseer_dungeon_run_event e "
    "WHERE e.run_id = r.id AND e.portal <> _utf8mb4'' COLLATE utf8mb4_unicode_ci "
    "ORDER BY e.id LIMIT 1) "
    "AS portal_keyword, r.outcome, r.started_at, r.ended_at FROM overseer_dungeon_run r "
    "WHERE r.state = 'ended' AND r.leader_name IN ({holes}) "
    "AND r.started_at >= NOW() - INTERVAL %s HOUR ORDER BY r.id"
)
EVENTS_SQL = (
    "SELECT run_id, kind, detail FROM overseer_dungeon_run_event "
    "WHERE run_id IN ({holes}) AND kind IN ('boss', 'stalled') ORDER BY id"
)
CANCEL_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'cancelled', finished_at = NOW() "
    "WHERE id = %s AND status IN ('queued', 'active')"
)

# The module's boss row ends "(mask <before> -> <after>)" (RunTimelineEvents).
_MASK = re.compile(r"\(mask \d+ -> (\d+)\)")
# The module's stalled row when `dc skip` was refused because the dungeon
# module had disabled itself (mod-overseer's clearing watchdog).
_SWITCHED_OFF = "switched itself off"
# The module's stalled row when `dc skip` was refused because nothing the
# party could still reach was left.
_NOTHING_LEFT = "nothing left it could reach"

# THE ENCOUNTER BITS A MAP CREDITS, AND THE ONES A PARTY MAY NEVER START
# (#2740). Map 109 credits eight encounters: bits 0, 1, 2, 3, 5, 6, 7, 8
# (there is no bit 4 on that map). Bit 7 (128) is an optional encounter
# gated behind a quest chain a party may not hold: when it cannot be
# started, the module switches its clearing off and refuses the skip, and
# a run that credited every other bit ends 'stalled' although nothing it
# could reach is left. Data, not a special case in the flow: a map joins
# the table only when its encounter bits and its optional bits have both
# been read off the encounter data.
FULL_MASKS = {109: 495}
OPTIONAL_BITS = {109: 128}


def reachable_mask(map_id) -> int | None:
    """The mask of every encounter on `map_id` a party can reach, or None
    when the map's encounter bits are not in the table."""
    full = FULL_MASKS.get(int(map_id or 0))
    if full is None:
        return None
    return full & ~OPTIONAL_BITS.get(int(map_id or 0), 0)


def holes(count: int) -> str:
    return dungeonpace.holes(count)


def mask_of(detail: str) -> int | None:
    """The encounter mask a `boss` row ends on, or None for any other text."""
    found = _MASK.search(str(detail or ""))
    return int(found.group(1)) if found else None


def door_of(row: dict) -> str:
    """The Run keyword a ledger row counts toward, the way the planner counts."""
    return campaignplan.wing_of(str(row.get("portal_keyword") or "")) or next(
        (
            r.keyword
            for r in campaignplan.RUNS
            if r.map_id == int(row.get("map_id") or 0)
        ),
        "",
    )


@dataclass(frozen=True)
class Stall:
    """Where one run stopped: the last mask credited, and the module's reason."""

    run_id: int
    mask: int
    reason: str

    @property
    def encounters(self) -> int:
        return bin(self.mask).count("1")

    @property
    def switched_off(self) -> bool:
        """The dungeon module disabled itself: every boss left was skipped."""
        return _SWITCHED_OFF in self.reason

    def said(self) -> str:
        where = (
            "after encounter %d" % self.encounters
            if self.encounters
            else "before its first encounter"
        )
        if self.switched_off:
            return "run %d: the dungeon module switched itself off %s" % (
                self.run_id,
                where,
            )
        return "run %d stalled %s" % (self.run_id, where)


def _last_stop(row: dict, events: list) -> Stall | None:
    """Read the last boss mask and refusal from this run alone."""
    rid = int(row.get("id") or 0)
    mask, reason = 0, None
    for event in events or ():
        if int(event.get("run_id") or 0) != rid:
            continue
        if event.get("kind") == "boss":
            credited = mask_of(event.get("detail"))
            if credited is not None:
                mask = credited
        elif event.get("kind") == STALLED:
            reason = str(event.get("detail") or "")
    outcome = row.get("outcome")
    if outcome == dungeonpace.COMPLETE or (outcome != STALLED and reason is None):
        return None
    return Stall(rid, mask, reason or "")


def stall_of(row: dict, events: list) -> Stall | None:
    """Where `row`'s run stalled, from its own timeline rows; None if it did not."""
    stop = _last_stop(row, events)
    if stop is None:
        return None
    # A known encounter mask outranks the module's shorter boss list.
    required = reachable_mask(row.get("map_id"))
    if required is not None and _NOTHING_LEFT in stop.reason:
        return None if stop.mask & required == required else stop
    if stop.mask and campaignplan.CLEARED_REASON in stop.reason:
        return None
    return stop


def _fought_by_door(runs: list) -> dict:
    """Run keyword -> its fought ledger rows, oldest first."""
    out: dict = {}
    for row in sorted(runs or (), key=lambda r: int(r.get("id") or 0)):
        door = door_of(row)
        if (
            door
            and str(row.get("outcome") or "") in dungeonpace.FOUGHT
            and not dungeonpace.never_fought(row)
        ):
            out.setdefault(door, []).append(row)
    return out


def event_ids(runs: list) -> list:
    """The run ids whose timeline the judgment needs: each door's last two."""
    ids = []
    for rows in _fought_by_door(runs).values():
        ids.extend(int(r["id"]) for r in rows[-2:])
    return sorted(ids)


@dataclass(frozen=True)
class Stuck:
    """A door whose two latest fought runs stalled, the later no further in."""

    door: str
    earlier: Stall
    later: Stall
    # The run was stood down because the party was not assembled (#2280): an
    # operator's order held for it waits for the party, not only for a clock.
    regroup: bool = False

    @property
    def why(self) -> str:
        if self.earlier.run_id == self.later.run_id:
            return "%s: %s" % (council.keyword_place(self.door), self.later.reason)
        cause = self.later.reason or self.earlier.reason
        return "%s stalled twice running, the second no further in (%s; %s)%s" % (
            council.keyword_place(self.door),
            self.earlier.said(),
            self.later.said(),
            ": " + cause if cause else "",
        )


def silent_run(keyword: str, seconds, doing: str = "") -> Stuck | None:
    """Name a dungeon job with no progress evidence for two hours.

    `seconds` is measured from the queue head's start or the family's newest
    quest, level, equip, or boss progress event. The run table's presence
    heartbeat is deliberately not accepted as progress. `doing` is what the
    family's job was and who last wrote it (bridge._job_story): the reason
    then says what the family was doing, not only that nothing was recorded.
    """
    if seconds is None or float(seconds) < NO_PROGRESS_AFTER.total_seconds():
        return None
    door = campaignplan.wing_of(keyword)
    if not door:
        return None
    reason = (
        "no quest, level, gear, or boss progress event and no stall reason "
        "recorded for at least 2 hours"
    )
    if doing:
        reason += " (%s)" % doing
    stall = Stall(0, 0, reason)
    return Stuck(door, stall, stall)


# --- the wedge at the door (#2151) ---------------------------------------------
#
# The two verdicts above judge a family from runs that ENDED, or from nothing
# happening at all. Neither sees a run that stays open with the party split
# across its door: the leader outside, his walk to the door ending and
# restarting; members inside, held on errands that cannot finish while he
# never arrives; one member dead at the door with the party stalled around
# it. Such a run stays open indefinitely and reads as under way the whole
# time, because somebody is standing inside. The three verdicts below judge
# that shape from the evidence the bridge already keeps, and presence inside
# is never one of the inputs: a member standing in the instance is not the
# run progressing.

# The leader's walk to the same door, ended and restarted this many times
# inside the watch's quarter-hour fold (nowstatus.restart_count), is not
# staging any more. Staging re-arms a handful of times on a bad approach;
# past this the world is refusing the walk, and reissuing it identically
# is not a plan.
RESTART_BOUND = 10
# A walk restarted every few minutes never holds ten inside a quarter hour:
# the quest drive and a town errand take the leader between tries, so the
# rows split and the fold above ages out (#2151, a run of eleven restarts over
# forty minutes was never stood down). Over this wider window the bound is
# lower, because a walk to a door that has failed this many times in an hour
# is not staging either.
DOOR_RESTART_BOUND = 4
DOOR_RESTART_WINDOW = 60 * 60
# A member held on an errand of its own, or held still, this long while its
# family waits at a door. The errand's own backstops release an aim that
# cannot land in the open world; inside a split run the aim is renewed by
# the run that cannot start, so the bound here is what ends it, by ending
# the run it waits on.
HOLD_SECONDS = 30 * 60
# A member dead this long at the family's door with no recovery under way.
# Shorter than the hold bound: a fresh death is the module's to recover
# (a resurrection, a corpse run), and this speaks only once the run has
# plainly failed to recover the member itself.
DEAD_SECONDS = 15 * 60


def _wedged(keyword: str, reason: str, regroup: bool = False) -> Stuck | None:
    """The Stuck for `reason` at the queue keyword's door, or None when the
    keyword names no door the campaign runs."""
    door = campaignplan.wing_of(keyword)
    if not door:
        return None
    stall = Stall(0, 0, reason)
    return Stuck(door, stall, stall, regroup)


def door_unreachable(keyword: str, restarts) -> Stuck | None:
    """The leader's walk to this door keeps ending without arriving.

    `restarts` is the watch's fold over the leader's steps (nowstatus): how
    many times his present walk ended and restarted inside its window, or a
    pair (quarter-hour count, DOOR_RESTART_WINDOW count). The verdict is the
    count, nothing else: not the family's progress events, which a member
    questing on another map can keep warm forever, and not anybody's presence
    inside, which is how a wedged run reads as under way while it goes
    nowhere.
    """
    if restarts is None:
        return None
    if isinstance(restarts, (tuple, list)):
        quick, spread = int(restarts[0] or 0), int(restarts[1] or 0)
    else:
        quick, spread = int(restarts), 0
    if quick >= RESTART_BOUND:
        return _wedged(
            keyword,
            "the leader's walk to the door ended and restarted %d times without "
            "arriving; the run is stood down and the door left" % quick,
        )
    if spread >= DOOR_RESTART_BOUND:
        return _wedged(
            keyword,
            "the leader's walk to the door ended and restarted %d times in "
            "%d minutes without arriving; the run is stood down and the door "
            "left" % (spread, DOOR_RESTART_WINDOW // 60),
        )
    return None


# The restart slope, before the wedge (#2636). The breaker's bounds above
# judge a walk that has already failed ten times in a quarter hour (or
# four times in an hour): by then the run has sat split across its door
# for as long as the wedge takes to form. The climb is visible far
# earlier: a walk restarted this many times inside the same quarter-hour
# fold, on the same walk, is not staging either, and reissuing it
# identically until the bound trips is not a plan. The slope verdict
# leaves the door with the breaker's own stand-down, only sooner; the
# breaker's bounds and verdict are untouched, and at its bound the
# breaker speaks, not the slope.
SLOPE_RESTART_BOUND = 3
# Retained in the pace row whether a door is left or an order is held.
RESTART_SLOPE_REASON = "on the climb to the wedge"


def door_restart_slope(keyword: str, restarts) -> Stuck | None:
    """The leader's walk to this door is restarting on the slope.

    `restarts` is the same fold `door_unreachable` reads: a bare count is
    the quarter-hour count, and a pair is (quarter-hour count, hour
    count). Only the quarter-hour count speaks here: restarts spread over
    the hour, or over different walks (which the fold keeps apart), are
    the breaker's wider window or no slope at all. Below SLOPE_RESTART_BOUND
    the walk is staging; at RESTART_BOUND the breaker owns the verdict,
    so this returns None there and the run is left once, by the breaker.
    """
    if restarts is None:
        return None
    if isinstance(restarts, (tuple, list)):
        quick = int(restarts[0] or 0)
    else:
        quick = int(restarts)
    if quick < SLOPE_RESTART_BOUND or quick >= RESTART_BOUND:
        return None
    return _wedged(
        keyword,
        "the leader's walk to the door ended and restarted %d times without "
        "arriving, %s; the run is stood down and "
        "the door left before the wedge forms" % (quick, RESTART_SLOPE_REASON),
    )


ERRAND_STATE = "on an errand of its own"
CATCH_UP_UNREACHABLE_STATE = "held where it stands, too far to walk back"

# A member on an errand of its own this long while its family waits at a door
# is handed the errand back (#2280): well inside HOLD_SECONDS, so the party
# gets its member back and the run goes on, and the stand-down above stays the
# backstop for a recall that did not take.
RECALL_SECONDS = 10 * 60
# After a recall the bridge does not send that member off on a self-contained
# errand again for this long, or the recall would be undone on the next pass.
# Every economy aim writer reads it through errandgate.decide (#2323).
RECALL_COOLDOWN_SECONDS = 30 * 60

_ERRAND_WORDS = {
    "vendor": "a walk to a vendor",
    "banker": "a trip to the bank",
    "guild banker": "a trip to the guild bank",
    "repair": "a trip to the repair vendor",
    "auctioneer": "a trip to the auction house",
}


def errand_words(aim) -> str:
    """The aim a member carries, in the words a stall line prints, or "" when
    the aim is unknown (a line that cannot name the errand says nothing)."""
    aim = str(aim or "").strip()
    if not aim:
        return ""
    if aim in _ERRAND_WORDS:
        return _ERRAND_WORDS[aim]
    if aim.startswith("at:"):
        return "a walk to a spot on the ground"
    if aim.isdigit():
        return "a walk to one named vendor"
    return "an errand called '%s'" % aim


def errand_recalls(ages) -> tuple:
    """Members whose errand of their own has outlasted RECALL_SECONDS.

    `ages` maps name -> (state, seconds in it). Only the errand state is
    recalled: a dead member or a held one has no errand to hand back."""
    return tuple(
        sorted(
            name
            for name, (state, seconds) in (ages or {}).items()
            if state == ERRAND_STATE
            and seconds is not None
            and float(seconds) >= RECALL_SECONDS
        )
    )


def recall_cooling(recalled_at, now) -> bool:
    """Was this member recalled from an errand recently enough that it is not
    sent off on another of its own yet?"""
    if recalled_at is None:
        return False
    return 0 <= float(now) - float(recalled_at) < RECALL_COOLDOWN_SECONDS


def party_held(
    keyword: str, member: str, state: str, seconds, errand: str = ""
) -> Stuck | None:
    """A member held on an errand (or held still) past its bound while the
    family waits at this door: the hold releases by standing the run down,
    which walks the party out to the leader instead of waiting for a leader
    who is not coming. `errand` is the aim the member carries (#2280); the
    line names it, because "an errand of its own" says nothing about what
    held the run."""
    if seconds is None or float(seconds) < HOLD_SECONDS:
        return None
    what = errand_words(errand) if state == ERRAND_STATE else ""
    return _wedged(
        keyword,
        "%s has been %s%s for over %d minutes while the family waits at this "
        "door; the run is stood down so the party regroups"
        % (member, state, " (%s)" % what if what else "", HOLD_SECONDS // 60),
        regroup=True,
    )


def member_dead(keyword: str, member: str, seconds) -> Stuck | None:
    """A member dead at this door past the bound, unrecovered: the run
    stands down so the recovery the run was outranking (a resurrection, a
    guided corpse run, a regroup) can happen without it."""
    if seconds is None or float(seconds) < DEAD_SECONDS:
        return None
    return _wedged(
        keyword,
        "%s has been dead for over %d minutes at this door and the run has "
        "not recovered them; the run is stood down so the party can"
        % (member, DEAD_SECONDS // 60),
    )


def _optional_stop(door: str, row: dict, events: list) -> Stuck | None:
    """Leave the current job without granting a clear or counting a stall."""
    map_id = int(row.get("map_id") or 0)
    if map_id not in OPTIONAL_BITS or row.get("outcome") != STALLED:
        return None
    stop = _last_stop(row, events)
    if (
        not stop
        or _NOTHING_LEFT not in stop.reason
        or stop.mask != reachable_mask(map_id)
    ):
        return None
    bit = OPTIONAL_BITS[map_id].bit_length() - 1
    reason = f"skip refused after all reachable bosses, optional bit {bit} unreachable"
    end = Stall(stop.run_id, stop.mask, reason)
    return Stuck(door, end, end)


def stuck_doors(runs: list, events: list, head: dict | None = None) -> dict:
    """Doors to leave. Only the queue acts on a single optional refusal."""
    out = {}
    current = campaignplan.wing_of((head or {}).get("keyword"))
    for door, rows in _fought_by_door(runs).items():
        if door == current and (stop := _optional_stop(door, rows[-1], events)):
            out[door] = stop
            continue
        if len(rows) < 2:
            continue
        earlier, later = (stall_of(r, events) for r in rows[-2:])
        if earlier and later and not later.mask & ~earlier.mask:
            out[door] = Stuck(door, earlier, later)
    return out


def since_order(runs: list, head: dict | None, parked_at=None) -> list:
    """The runs the stall breaker may judge for queue entry `head`.

    AN ORDER IS NOT CANCELLED BY STALLS THAT PREDATE IT (#2058). On wow-dev
    2026-11-08 an operator re-queued Grug's family on Blackrock Depths x20 at
    07:47:12Z and the bridge cancelled it 45 seconds later for two stalls (runs
    1643433 and 1649476) that both began before the order, and before the
    fix for the healer running dry at High Interrogator Gerstahn went live.
    Any new order would have been cancelled again until that history aged out
    of the window. An operator's order is judged on the runs that began at or
    after it was queued; the overseer's own entries keep the whole window. A
    run with no start time is kept: it is not known to predate the order.

    A HELD ORDER IS JUDGED ON RUNS AFTER ITS HOLD (#2216). `parked_at` is when
    the breaker last held this order (`order_hold`): the stalls that earned
    the hold are not read again when the order runs after its backoff, or it
    would be held again at once and never run.
    """
    since = (head or {}).get("created_at")
    if not dungeonpace.operator_ordered(head):
        return list(runs or [])
    if parked_at is not None and (since is None or parked_at > since):
        since = parked_at
    if since is None:
        return list(runs or [])
    return [
        r for r in runs or () if r.get("started_at") is None or r["started_at"] >= since
    ]


def barred(stuck: dict) -> dict:
    """Run keyword -> why the planner refuses it (campaignplan.Facts.stalled),
    led by its kind the way the planner's own refusals are."""
    return {door: "stalled: " + s.why for door, s in stuck.items()}


# EVERY DOOR THE BREAKER LEFT, not only the two-stall kind (#1078). A leave
# for a silent head (`silent_run`) has no two stalled runs behind it, so
# `stuck_doors` cannot see it, and on 2026-11-07 the planner chose the same
# Sunken Temple 61 seconds after the breaker left it, and the family ran it
# 26 more times. The pace row is the leave's own record, so the planner reads
# that. Newest leave per door first; the seconds left are the database's.
HELD_SQL = (
    "SELECT door, TIMESTAMPDIFF(SECOND, NOW(), created_at + INTERVAL %s HOUR) "
    "AS left_s FROM overseer_dungeon_pace WHERE family = %s AND decision = %s "
    "AND created_at >= NOW() - INTERVAL %s HOUR ORDER BY created_at DESC, id DESC"
)


def held_args(key: str) -> tuple:
    """HELD_SQL's arguments for the family `key`."""
    return (WINDOW_HOURS, key, DECISION, WINDOW_HOURS)


# THE DOORS LEFT WITH NO RUN FORMED (campaignplan.unformed_rest, #1261): the
# breaker's leaves inside the window written after the family's newest run
# ended (an open run reads as now, so nothing counts while one is under way),
# less RUN_LEAVE_GRACE_MINUTES, because the leave after two stalls is written
# as the second stalled run closes. Then the seconds since the newest leave.
RUN_LEAVE_GRACE_MINUTES = 10
UNFORMED_SQL = (
    "SELECT COUNT(*) AS n, TIMESTAMPDIFF(SECOND, MAX(created_at), NOW()) AS age_s "
    "FROM overseer_dungeon_pace WHERE family = %s AND decision = %s "
    "AND created_at >= NOW() - INTERVAL %s HOUR AND created_at > COALESCE(("
    "SELECT MAX(COALESCE(ended_at, NOW())) FROM overseer_dungeon_run "
    "WHERE leader_name IN ({holes})) + INTERVAL %s MINUTE, '1970-01-01')"
)


def unformed_args(key: str, names) -> tuple:
    """UNFORMED_SQL's arguments (the `{holes}` count is len(names))."""
    return (
        key,
        DECISION,
        WINDOW_HOURS,
        *[str(n) for n in names],
        RUN_LEAVE_GRACE_MINUTES,
    )


def unformed(rows) -> tuple | None:
    """campaignplan.Facts.unformed off UNFORMED_SQL's row: (leaves, seconds
    since the newest), or None when unread."""
    if not rows:
        return None
    row = rows[0]
    count = int(row.get("n") or 0)
    age = row.get("age_s")
    return count, None if age is None else int(age)


def held_barred(rows: list) -> dict:
    """Run keyword -> why the planner refuses a door the breaker left inside
    the window (campaignplan.Facts.stalled), from HELD_SQL's rows."""
    out = {}
    for row in rows or []:
        door = campaignplan.wing_of(str(row.get("door") or ""))
        if not door or door in out:
            continue
        hours = max(0, int(row.get("left_s") or 0)) / 3600.0
        out[door] = (
            "stalled: the stall breaker left it; held for %.1f more hour(s)" % hours
        )
    return out


def order_outlives(head: dict, held: dict | None) -> bool:
    """Whether the queue head runs although its door was left in the window.

    AN ORDER GIVEN AFTER THE LEAVE IS NOT HELD BY IT (#2033). A leave holds the
    door against the overseer's own choices and against the orders it judged.
    On wow-dev 2026-11-07/08 Zug's family's Blackrock Depths order (row 132)
    was left at 22:05Z after two silent hours, all of them spent waiting on
    one member frozen in combat far away, with no run ever reaching the door.
    The operator ordered the door again at 00:10Z (row 136), and when that
    order went silent at 03:23Z the old hold stepped past it until 22:05Z the
    next day. An operator's order given after the leave is judged on its own
    record: its own silence, its own stalls, and a leave of its own if it
    earns one. Older orders and the overseer's entries stay held.
    """
    return dungeonpace.operator_ordered(head) and bool(
        (held or {}).get("ordered_after")
    )


@dataclass(frozen=True)
class Leave:
    """The queue entries to cancel for a stuck door, the operator's orders to
    hold instead (`park`, #2216), and the sentence for it."""

    door: str
    drop: tuple
    why: str
    park: tuple = ()
    regroup: bool = False

    @property
    def decision(self) -> str:
        """The pace row's decision: a door left, or an order held."""
        return ORDER_DECISION if self.park else DECISION

    @property
    def target(self) -> str:
        """The pace row's target: REGROUP on an order held for an unassembled
        party (#2280), which `restart_after_hold` reads back; "" otherwise. A
        door that was left has no order waiting, so it carries no mark."""
        return REGROUP if self.park and self.regroup else ""


# THE BREAKER NEVER CANCELS AN OPERATOR'S ORDER (#2216). Once, an operator's
# dungeon order was cancelled seconds after a run that never really got in: it
# opened right after a long run ended split_failed, had one member inside and
# the rest outside, and stalled just over the non-entry bound (#2092). It read
# as the second stall running, because the real run between the two stalls
# ended split_failed, which the stall read does not see. The door was then
# barred for 48 hours and the operator had to order it again. An order the
# operator gave is held, never cancelled: the overseer's own entries for the
# door are still dropped, the operator's rows stay pending, the family steps
# past them for ORDER_BACKOFF, and then the order runs again, judged on the
# runs after the hold.


# HOW MANY TIMES AN ORDER MAY BE HELD WITH NO RUN FORMED BETWEEN (#1261).
# Each hold runs the order again after its backoff and the same stand-down
# (a member held far away, a walk that never arrives) holds it again, so a
# family could cycle between "held" and "runs again" for days with no run
# ever opening, the order never judged on a fought run and never given up.
# Past this many holds with no run since the first, the order is left like
# any other stuck door, and the family is released to other work.
ORDER_HOLD_LIMIT = 4

# The holds of the family's orders on one door since its newest run began.
HOLDS_SQL = (
    "SELECT COUNT(*) AS n FROM overseer_dungeon_pace WHERE family = %s "
    "AND decision = %s AND door = %s AND created_at > (SELECT created_at "
    "FROM overseer_dungeon_queue WHERE id = %s) AND created_at > COALESCE(("
    "SELECT MAX(started_at) FROM overseer_dungeon_run WHERE leader_name IN "
    "({holes})), '1970-01-01')"
)


def holds_args(key: str, door: str, head_id: int, names) -> tuple:
    """HOLDS_SQL's arguments (the `{holes}` count is len(names)). Only holds
    written after the head order was queued count: an older order's do not."""
    return (key, ORDER_DECISION, door, int(head_id or 0), *[str(n) for n in names])


def leave(rows: list, stuck: dict, holds: int = 0) -> Leave | None:
    """The leave for this family's queue `rows` (pending, in order), or None
    when its head is not a stuck door. `holds` is how many times the door's
    order has been held with no run formed since (HOLDS_SQL): at
    ORDER_HOLD_LIMIT the order is left instead of held again."""
    if not rows:
        return None
    door = campaignplan.wing_of(str(rows[0].get("keyword") or ""))
    if door not in stuck:
        return None
    ours = [
        r for r in rows if campaignplan.wing_of(str(r.get("keyword") or "")) == door
    ]
    park = tuple(int(r["id"]) for r in ours if dungeonpace.operator_ordered(r))
    if park and int(holds or 0) >= ORDER_HOLD_LIMIT:
        return _given_up(rows, ours, stuck[door], holds)
    drop = tuple(int(r["id"]) for r in ours if int(r["id"]) not in park)
    rest = [r for r in rows if int(r["id"]) not in drop and int(r["id"]) not in park]
    after = (
        "%s runs next" % council.keyword_place(str(rest[0]["keyword"]))
        if rest
        else "back to %s until the planner finds another door" % jobs.DEFAULT
    )
    if park:
        minutes = int(ORDER_BACKOFF.total_seconds() // 60)
        regroup = bool(stuck[door].regroup)
        return Leave(
            door,
            drop,
            "%s; the order is held, not left, and runs again in %d minutes%s; "
            "meanwhile %s"
            % (
                stuck[door].why,
                minutes,
                " once every member stands together" if regroup else "",
                after,
            ),
            park,
            regroup,
        )
    return Leave(door, drop, "%s; left, %s" % (stuck[door].why, after))


def _given_up(rows: list, ours: list, why, holds) -> Leave:
    """The order held ORDER_HOLD_LIMIT times with no run formed: cancelled."""
    door = campaignplan.wing_of(str(rows[0].get("keyword") or ""))
    drop = tuple(int(r["id"]) for r in ours)
    rest = [r for r in rows if int(r["id"]) not in drop]
    after = (
        "%s runs next" % council.keyword_place(str(rest[0]["keyword"]))
        if rest
        else "back to %s until the planner finds another door" % jobs.DEFAULT
    )
    return Leave(
        door,
        drop,
        "%s; the order was held %d times and no run formed between, so it is "
        "given up; %s" % (why.why, int(holds), after),
    )


# The newest hold of an operator's order for this door: the seconds its
# backoff has left (negative once over) and when it was written.
PARKED_SQL = (
    "SELECT id, created_at, TIMESTAMPDIFF(SECOND, NOW(), created_at + INTERVAL %s "
    "SECOND) AS left_s, COALESCE((SELECT q.created_at FROM overseer_dungeon_queue q "
    "WHERE q.id = %s) > created_at, 0) AS ordered_after, target "
    "FROM overseer_dungeon_pace WHERE family = %s "
    "AND decision = %s AND door = %s ORDER BY created_at DESC, id DESC LIMIT 1"
)


def parked_args(key: str, door: str, head_id: int) -> tuple:
    """PARKED_SQL's arguments for the family `key`, run keyword `door` and
    queue row `head_id`."""
    return (
        int(ORDER_BACKOFF.total_seconds()),
        int(head_id or 0),
        key,
        ORDER_DECISION,
        door,
    )


def order_hold(head: dict, row: dict | None) -> dict | None:
    """The hold on operator order `head` from PARKED_SQL's `row`, or None.

    Returns the row (id, created_at, left_s) when the order is held: the head
    is an operator's order and the hold was written after the order was
    queued (`ordered_after` is false), so an older order's hold never rests a
    newer one. `left_s` may be zero or negative: the backoff is over and the
    order runs, judged on the runs after `created_at` (since_order).
    """
    if not row or not dungeonpace.operator_ordered(head):
        return None
    if row.get("ordered_after"):
        return None
    return dict(row)


def held_until_said(left_s) -> str:
    """The sentence for the order's hold: how long until it runs again."""
    minutes = max(1, int(-(-max(0, int(left_s or 0)) // 60)))
    return "runs again in about %d minute(s)" % minutes


# --- no restart until the party stands together (#2280) -------------------------
#
# The backoff above is a clock. An order held because the party was not
# assembled (a member away on an errand of its own, or held still, past
# HOLD_SECONDS) ran again fifteen minutes later whether or not the member had
# come back, and the same family was stood down for the same straggler twice
# in one night. For such a hold the clock is necessary and not enough: the
# order runs again only once every member stands with the leader.

# The pace row's `target` on an order held for an unassembled party. Written
# by the stand-down (Leave.target), read back with the hold (PARKED_SQL).
REGROUP = "regroup"
# How far from the leader still counts as standing with him, planar. The same
# reach as "beside" in the family's movement read (jev_movement.BESIDE_YARDS):
# well inside the range a follower holds, far outside a member in another
# town.
REGROUP_YARDS = 40.0
# HOW LONG PAST ITS BACKOFF A REGROUP HOLD MAY WAIT FOR THE PARTY. Nothing
# closes a gap between a leader and a follower on a job that does not walk the
# party together, so a family spread wider than REGROUP_YARDS stayed apart for
# ever and the order waited with it, the hold line saying only that it waited.
# A wait with no one working to end it is bounded: past this the order runs.
REGROUP_CEILING_SECONDS = 3600

# Why `restart_after_hold` allowed or held the restart.
BACKOFF = "backoff"
NOT_REGROUP = "not_regroup"
RUNNING = "running"
UNREAD = "unread"
APART = "apart"
TOGETHER = "together"
CEILING = "ceiling"

_UNSEEN = "not seen in the world"


@dataclass(frozen=True)
class Restart:
    """Whether a held operator order may run again, and why, as data.

    `reason` is one of the words above. `apart` names every member that does
    not stand with the leader, each with what the read saw of it."""

    allowed: bool
    reason: str
    apart: tuple = ()

    def said(self) -> str:
        """The clause for the hold line: what the order waits for."""
        who = "; ".join("%s is %s" % pair for pair in self.apart)
        return "runs again once every member stands together (%s)" % who


def _spot(row) -> tuple | None:
    """(map, instance, x, y) from a snapshot row, or None when it holds no
    readable position."""
    try:
        return (
            int(row["map_id"]),
            int(row.get("instance_id") or 0),
            float(row["pos_x"]),
            float(row["pos_y"]),
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _apart_from(leader: str, lead: tuple, spot: tuple | None) -> str:
    """What keeps a member at `spot` from standing with the leader at `lead`,
    or "" when it stands with him."""
    if spot is None:
        return _UNSEEN
    if spot[:2] != lead[:2]:
        return "on another map"
    yards = ((spot[2] - lead[2]) ** 2 + (spot[3] - lead[3]) ** 2) ** 0.5
    if yards > REGROUP_YARDS:
        return "%d yards from %s" % (round(yards), leader)
    return ""


def restart_after_hold(
    hold: dict | None, running: bool, leader: str, names, positions
) -> Restart:
    """May the operator order under `hold` run again? (#2280)

    `hold` is `order_hold`'s row (or None), `running` whether the family is
    already back on this order's dungeon job, `positions` name -> its fresh
    snapshot row (map_id, instance_id, pos_x, pos_y) for `names`.

    The backoff holds every order. A hold with no REGROUP mark then runs on
    the clock alone, as before. A regroup hold runs only when every member is
    on the leader's map, in his copy of it, within REGROUP_YARDS of him; a
    member the read cannot see is not standing with him. Two reads let the
    order run without that proof. An order already running again is past its
    restart: a member who dies or is held mid-run is the wedge's to judge, on
    its own clocks, not a reason to step the queue past an open run. And a
    read that shows nobody at all (a realm with no snapshot table, a world
    that is down) is no evidence about the party, so it holds nothing: the
    order is the operator's, and it is not parked for ever on a missing table.
    """
    if not hold:
        return Restart(True, NOT_REGROUP)
    if int(hold.get("left_s") or 0) > 0:
        return Restart(False, BACKOFF)
    if str(hold.get("target") or "") != REGROUP:
        return Restart(True, NOT_REGROUP)
    if running:
        return Restart(True, RUNNING)
    if -int(hold.get("left_s") or 0) >= REGROUP_CEILING_SECONDS:
        return Restart(True, CEILING)
    spots = {n: _spot((positions or {}).get(n)) for n in names}
    if not any(spots.values()):
        return Restart(True, UNREAD)
    lead = spots.get(leader)
    if lead is None:
        return Restart(False, APART, ((leader, _UNSEEN),))
    apart = tuple(
        (name, why)
        for name in sorted(n for n in spots if n != leader)
        for why in (_apart_from(leader, lead, spots[name]),)
        if why
    )
    if apart:
        return Restart(False, APART, apart)
    return Restart(True, TOGETHER)
