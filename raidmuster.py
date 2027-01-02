"""Pre-start muster gate for a queued Molten Core raid order (#4874).

WHY THIS EXISTS. A queued Molten Core order previously wrote overseer_raid_seat
and started FORM/ASSEMBLE immediately, while approved seats were mid-dungeon in
Dire Maul or Scholomance or standing on Kalimdor/map 530. Module ASSEMBLE times
out after 105 minutes, so a raid that starts with 26-29 seats on Eastern
Kingdoms fails quorum before its seats finish their dungeons and cross the sea.

THE MUSTER. While a Molten Core order stands first in the queue, `_drive_raid`
holds the start before `overseer_raid_seat` and `raid:moltencore` are written:

  1. All 40 planned seats are held as called from minute 0 (no new guild run,
     ask, battleground queue, ferry away, class trip, or far walk).
  2. Active dungeon runs finish undisturbed for LEAVE_RUN_SECONDS (45 min);
     after that, a seat its run still holds outside the instance leaves the
     group (`leave-group`; the next pass hearths or ferries it), never in
     combat. A seat inside is not asked: the module refuses `leave-group` in an
     instance, and the run ends by itself. The family's own dungeon job ends
     with the muster (off_dungeon).
  3. Off-continent seats outside an instance travel at once: `raidhearth` when
     bound on the door's continent, and `raidferry` from Kalimdor and map 530.
     A guest left inside an instance that no run holds uses its own stone too.
  4. The order starts as soon as EARLY_QUORUM (34 seats, 3 tanks, 9 healers)
     stand on the door's continent outside an instance, or after
     QUORUM_FALLBACK_SECONDS (90 min) with LATE_QUORUM (30 seats, 3 tanks, 8
     healers); otherwise it logs plainly who is missing and waits on.
  5. An order a person gave waits for no dungeon (`hurry`): LATE_QUORUM counts
     from its first minute, the 45 minutes fall away, and a guild seat inside an
     instance uses its own stone although its run goes on. The bridge ends no
     run: without its tank or healer the module ends it within minutes and takes
     the others out. Until then the seat's finder group still holds it, the raid
     would not take it, and it does not count as here.
  6. One log line per pass names here, on the way, waits for a portal, in a
     run, and blocked.

The muster's start timestamp lives in `overseer_bridge_memo` (`MEMO_KIND`) keyed
by `(family, queue_id)` so bridge deploys do not reset the 45m/90m clock, and is
cleared only after `overseer_raid_seat` is written.

PURE: seats, door, and elapsed seconds in; Decision out. No MySQL, no clock.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import jobs
import raidhearth
import raidrun

SOURCE = "raid-muster"
MEMO_KIND = "raid_muster_start"
MEMO_TTL_SECONDS = 24 * 3600
KEYWORDS = frozenset({raidrun.MOLTEN_CORE})

# Seats in an active dungeon run finish undisturbed for 45 minutes; after that,
# non-combat seats held by a run outside its instance leave the party, and a
# family inside loses its dungeon job, so the module walks it out by the door.
LEAVE_RUN_SECONDS = 45 * 60
# After 90 minutes, the muster drops from EARLY_QUORUM (34/3/9) to
# raidrun.FIRST_KILL_QUORUM (30/3/8).
QUORUM_FALLBACK_SECONDS = 90 * 60
EARLY_QUORUM = (34, 3, 9)
LATE_QUORUM = raidrun.FIRST_KILL_QUORUM

# Open-world maps outside an instance; 609 is the death-knight starting map.
OPEN_MAPS = raidhearth.OPEN_MAPS
FERRY_MAPS = frozenset({1, 530})
DK_START_MAP = 609
# Drop the held set of a cancelled/gone order after 5 minutes (passes run every
# minute).
STALE_SECONDS = 5 * 60
# Why a seat that no fresh row places is blocked (_classify_seat).
UNSEEN = ("offline", "position unread")
# A SHAMAN WITHOUT ITS TOTEMS HEALS NOBODY (#4874). The bot engine lays all its
# totems again while two or more of the slots stand empty whose spell here it
# knows, ahead of every heal; a totem item in the bank fills none. Each spell
# with the totem category of the item it needs in the bags.
SHAMAN = 7
TOTEM_SPELLS = {8071: 2, 3599: 4, 5394: 5, 10595: 3}  # earth, fire, water, air
# A relic of this category stands for all four.
EVERY_TOTEM = 21


@dataclass(frozen=True)
class Seat:
    """One planned raid seat's live state for a muster pass."""

    name: str
    role: str = "dps"
    online: bool = False
    alive: bool = False
    in_combat: bool = False
    map_id: int | None = None
    x: float | None = None
    y: float | None = None
    home_map: int | None = None
    home_x: float | None = None
    home_y: float | None = None
    in_run: bool = False
    # A family's run that is not over holds this seat, or that is not known.
    # Not part of in_run: such a row can outlast its people's way out, and they
    # count as here.
    in_family_run: bool = False
    grouped: bool = False
    has_stone: bool = True
    hearth_ready: bool = True
    # Neither is a healer to count on: a shaman whose totems are not in its bags
    # (totemless), and one of whom that could not be read.
    no_totems: bool = False
    totems_unread: bool = False

    @property
    def heals(self) -> bool:
        return self.role == "healer" and not (self.no_totems or self.totems_unread)


@dataclass(frozen=True)
class Decision:
    """One pass's muster judgement."""

    ready: bool
    why: str
    held: tuple = ()
    hearths: tuple = ()
    leave_runs: tuple = ()
    here: tuple = ()
    by_stone: tuple = ()
    on_the_way: tuple = ()
    waits_portal: tuple = ()
    in_a_run: tuple = ()
    blocked: tuple = ()
    log_line: str = ""


def memo_subject(family: str, queue_id: int = 0) -> str:
    """Stable memo key for one queued Molten Core order."""
    return f"{family}:{int(queue_id)}" if int(queue_id or 0) > 0 else str(family)


def elapsed_since(memo_value, now: float) -> tuple[float, float, bool]:
    """Return (started_at, elapsed_seconds, should_write) from a stored memo
    dict (or None on first pass) and current wall clock `now`. Pure."""
    if isinstance(memo_value, dict) and memo_value.get("started_at") is not None:
        started = float(memo_value["started_at"])
        return started, max(0.0, float(now) - started), False
    started = float(now)
    return started, 0.0, True


def read_failure_why(keyword: str, elapsed: float) -> str:
    """Hold a pass on a transient DB read failure before QUORUM_FALLBACK_SECONDS
    (90 min); only past 90 minutes does a failed read let the order start."""
    if elapsed >= QUORUM_FALLBACK_SECONDS:
        return ""
    return (
        f"muster holds {keyword}: seat state could not be read this pass; "
        f"retrying ({int(elapsed // 60)}m/{QUORUM_FALLBACK_SECONDS // 60}m)"
    )


def _door_map(door: dict) -> int:
    return int(door["map"])


def _classify_seat(s: Seat, door_map: int) -> tuple[str, str]:
    """Return (bucket, reason) for one seat: 'here', 'on_the_way',
    'waits_portal', 'in_a_run', or 'blocked'."""
    if not s.online:
        return "blocked", UNSEEN[0]
    if s.map_id is None:
        return "blocked", UNSEEN[1]
    here_map = int(s.map_id)
    if here_map == DK_START_MAP:
        return "blocked", "death-knight start map"
    if s.in_run or here_map not in OPEN_MAPS:
        return "in_a_run", "in dungeon run" if s.in_run else f"inside map {here_map}"
    if not s.alive:
        return "blocked", "dead"
    if here_map == door_map:
        return "here", ""
    if here_map in FERRY_MAPS:
        if s.home_map is not None and int(s.home_map) == door_map:
            return "on_the_way", f"map {here_map}"
        return "waits_portal", f"map {here_map}"
    return "blocked", f"map {here_map}"


def _should_hearth(
    s: Seat,
    door: dict,
    backed_off: set,
    head_on_map: bool,
    head: str,
    family_set: set,
) -> bool:
    """Whether a mustering seat should cast its hearthstone now using
    raidhearth's own distance and head-first rules. In an instance only a
    guest that no run holds does; the module walks the family out itself."""
    if not (s.online and s.alive and not s.in_combat):
        return False
    if s.name in backed_off or not s.has_stone or not s.hearth_ready:
        return False
    if s.map_id is None or s.in_run:
        return False
    if int(s.map_id) not in OPEN_MAPS and (
        s.in_family_run or s.name == head or s.name in family_set
    ):
        return False
    if s.home_map is None or int(s.home_map) != _door_map(door):
        return False
    if not head_on_map and s.name != head and s.name in family_set:
        return False
    if int(s.map_id) == _door_map(door):
        if None in (s.x, s.y, s.home_x, s.home_y):
            return False
        walk = math.hypot(float(s.x) - door["x"], float(s.y) - door["y"])
        left = math.hypot(float(s.home_x) - door["x"], float(s.home_y) - door["y"])
        if walk - left < raidhearth.SAVES_YARDS:
            return False
    return True


def _called_out(s: Seat, backed_off: set, family_set: set) -> bool:
    """Whether a guild seat leaves its dungeon by its own stone because a person
    ordered the raid, be its run over or not. An inn on another continent will
    do: the portal and the meeting stone bring it from there, and nothing brings
    it out of an instance. The module walks the family out itself."""
    return (
        s.map_id is not None
        and int(s.map_id) not in OPEN_MAPS
        and s.name not in family_set
        and not s.in_family_run
        and s.online
        and s.alive
        and not s.in_combat
        and s.has_stone
        and s.hearth_ready
        and s.home_map is not None
        and s.name not in backed_off
    )


def left_inside(seats, family, lineup, raid_map, backed_off=()) -> tuple:
    """Who takes its own stone out of an instance so that a raid can form.

    The module forms no raid while its head is in a dungeon finder group, and
    that group lasts as long as a guest of it stays inside. `seats` are the
    raid's lineup and the head's group. The family is the module's to walk out,
    and a seat that an open run holds leaves with that run. A lineup seat inside
    the raid's own instance stays: a raid writes no open run, and it may be
    forming again around the people it already has there."""
    return tuple(
        s.name
        for s in seats
        if s.map_id is not None
        and int(s.map_id) not in OPEN_MAPS
        and s.name not in family
        and not (s.name in lineup and int(s.map_id) == raid_map)
        and not (s.in_run or s.in_family_run)
        and s.online
        and s.alive
        and not s.in_combat
        and s.has_stone
        and s.hearth_ready
        and s.name not in backed_off
    )


def _counts(here_seats) -> tuple[int, int, int]:
    """(total, tanks, healers) among seats standing on the door's continent."""
    tanks = sum(1 for s in here_seats if s.role == "tank")
    healers = sum(1 for s in here_seats if s.heals)
    return len(here_seats), tanks, healers


def totemless(known: dict, carried: dict) -> frozenset:
    """The shamans of `known` that neither heal nor fight for want of totems: name ->
    the spells of TOTEM_SPELLS it knows, name -> the categories it carries."""
    out = set()
    for name, spells in known.items():
        has = carried.get(name, ())
        missing = [
            s for s in spells if s in TOTEM_SPELLS and TOTEM_SPELLS[s] not in has
        ]
        if EVERY_TOTEM not in has and len(missing) >= 2:
            out.add(name)
    return frozenset(out)


def _meets(have: tuple[int, int, int], want: tuple[int, int, int]) -> bool:
    return have[0] >= want[0] and have[1] >= want[1] and have[2] >= want[2]


def may_sell(decision: Decision, head: str = "", family_members=()) -> frozenset:
    """The seats a waiting muster lets make their one sale trip
    (guildjobs.muster_sale_steps): on the door's continent, outside an instance
    and not told to hearth. Never the head or its family, and nobody once the
    order may start."""
    if decision.ready:
        return frozenset()
    away = {head, *(family_members or ()), *decision.hearths}
    return frozenset(decision.here) - away


def _format_log(
    family: str,
    keyword: str,
    elapsed: float,
    ready: bool,
    have: tuple[int, int, int],
    want: tuple[int, int, int],
    here: tuple,
    by_stone: tuple,
    on_the_way: tuple,
    waits_portal: tuple,
    in_a_run: tuple,
    blocked: tuple,
    no_totems: tuple = (),
    totems_unread: tuple = (),
) -> str:
    """One log line per pass naming here, by stone, on the way, waits for a
    portal, in a run, and blocked."""
    state = "ready" if ready else "waiting"
    mins = max(0, int(elapsed // 60))
    blk = ", ".join(f"{n} ({r})" for n, r in blocked) or "none"
    return (
        f"raid muster: {family} {keyword} ({mins}m): {state} "
        f"({have[0]}/{want[0]} seats, T {have[1]}/{want[1]}, H {have[2]}/{want[2]}); "
        f"here ({len(here)}): {', '.join(here) or 'none'}; "
        f"by stone ({len(by_stone)}): {', '.join(by_stone) or 'none'}; "
        f"on the way ({len(on_the_way)}): {', '.join(on_the_way) or 'none'}; "
        f"waits for a portal ({len(waits_portal)}): {', '.join(waits_portal) or 'none'}; "
        f"in a run ({len(in_a_run)}): {', '.join(in_a_run) or 'none'}; "
        f"blocked ({len(blocked)}): {blk}"
        + (f"; no healer without totems: {', '.join(no_totems)}" if no_totems else "")
        + (f"; totems not read: {', '.join(totems_unread)}" if totems_unread else "")
    )


def _stone_reachable(seats, here_seats, door_map: int, stone_stander: bool) -> list:
    """Alive open-world seats on other continents reachable by meeting stone
    once the module carries stone_stander='stone' and >=2 alive seats stand on
    door_map to click the stone (#4874)."""
    if not stone_stander or len(here_seats) < 2:
        return []
    return [
        s
        for s in seats
        if s.online
        and s.alive
        and not s.in_run
        and s.map_id is not None
        and int(s.map_id) in OPEN_MAPS
        and int(s.map_id) != door_map
    ]


def _partition_seats(seats, door_map: int) -> tuple:
    """Split `seats` into (here_seats, on_the_way, waits_portal, in_a_run, blocked)."""
    here_seats, on_the_way, waits_portal, in_a_run, blocked = [], [], [], [], []
    for s in seats:
        bucket, reason = _classify_seat(s, door_map)
        if bucket == "here":
            here_seats.append(s)
        elif bucket == "on_the_way":
            on_the_way.append(s.name)
        elif bucket == "waits_portal":
            waits_portal.append(s.name)
        elif bucket == "in_a_run":
            in_a_run.append(s)
        else:
            blocked.append((s.name, reason))
    return here_seats, tuple(on_the_way), tuple(waits_portal), in_a_run, tuple(blocked)


def _pending_actions(
    seats,
    in_a_run,
    door: dict,
    elapsed: float,
    backed_off_hearth,
    backed_off_leave,
    head: str,
    family_members,
    hurry: bool,
) -> tuple[tuple, tuple]:
    """Return (hearths, leave_runs) for a muster that is still waiting."""
    door_map = _door_map(door)
    backed_h = set(backed_off_hearth or ())
    backed_l = set(backed_off_leave or ())
    family_set = set(family_members or ())
    head_on_map = not head or any(
        s.name == head and s.map_id is not None and int(s.map_id) == door_map
        for s in seats
    )
    hearths = tuple(
        s.name
        for s in seats
        if _should_hearth(s, door, backed_h, head_on_map, head, family_set)
        or (hurry and _called_out(s, backed_h, family_set | {head}))
    )
    if elapsed < LEAVE_RUN_SECONDS and not hurry:
        return hearths, ()
    leave_runs = tuple(
        s.name
        for s in in_a_run
        if s.online
        and s.alive
        and not s.in_combat
        and s.name not in backed_l
        and s.map_id is not None
        and int(s.map_id) in OPEN_MAPS
    )
    return hearths, leave_runs


def off_dungeon(
    jobs_now: dict, in_a_run, elapsed: float, blocked=(), hurry: bool = False
) -> tuple:
    """The family members whose dungeon job ends because the muster waits.

    A person's order cancels the family's dungeon row, but the job stayed on
    the roster, and the module opened the next run of it during the muster.
    Outside, the job ends at once. While one of the family is inside, the run
    has LEAVE_RUN_SECONDS to finish; after that the job ends too, and the
    module walks the party out through the door. A raid a person ordered
    (`hurry`) does not wait for that run. A member that is not seen counts as
    inside: after a server restart it may be loading there.

    Another raid's job, such as the Upper Spire's, ends only outside: left on,
    its phase and its clock went over into this raid, and ended inside, the
    module lets that raid go without walking anybody out."""
    unseen = {name for name, why in blocked or () if why in UNSEEN}
    inside = bool(set(jobs_now) & (set(in_a_run or ()) | unseen))
    if inside and elapsed < LEAVE_RUN_SECONDS and not hurry:
        return ()
    return tuple(
        name
        for name, job in jobs_now.items()
        if jobs.is_dungeon_job(job) or (not inside and _another_raids(job))
    )


def _another_raids(job) -> bool:
    """Whether `job` is a raid's that no muster gathers for (KEYWORDS)."""
    own = {jobs.raid_job(keyword) for keyword in KEYWORDS}
    return jobs.is_raid_job(job) and str(job).strip().lower() not in own


def evaluate(
    family: str,
    keyword: str,
    seats,
    door: dict,
    elapsed: float,
    *,
    backed_off_hearth=(),
    backed_off_leave=(),
    head: str = "",
    family_members=(),
    stone_stander: bool = False,
    hurry: bool = False,
) -> Decision:
    """Judge whether a queued Molten Core order may start FORM now (#4874).
    `hurry`: a person ordered it, and it waits for nobody in a dungeon."""
    if keyword not in KEYWORDS or not door:
        return Decision(ready=True, why="")
    seats = tuple(seats or ())
    held = tuple(s.name for s in seats)
    door_map = _door_map(door)
    here_seats, on_the_way_t, waits_portal_t, in_a_run, blocked_t = _partition_seats(
        seats, door_map
    )
    by_stone_seats = _stone_reachable(seats, here_seats, door_map, stone_stander)
    here_names = tuple(s.name for s in here_seats)
    by_stone_names = tuple(s.name for s in by_stone_seats)
    in_run_names = tuple(s.name for s in in_a_run)
    have = _counts((*here_seats, *by_stone_seats))
    late_ok = hurry or elapsed >= QUORUM_FALLBACK_SECONDS or not in_a_run
    want = LATE_QUORUM if late_ok else EARLY_QUORUM
    ready = _meets(have, EARLY_QUORUM) or (late_ok and _meets(have, LATE_QUORUM))
    log_line = _format_log(
        family,
        keyword,
        elapsed,
        ready,
        have,
        want,
        here_names,
        by_stone_names,
        on_the_way_t,
        waits_portal_t,
        in_run_names,
        blocked_t,
        tuple(s.name for s in seats if s.no_totems),
        tuple(s.name for s in seats if s.totems_unread),
    )
    if ready:
        return Decision(
            ready=True,
            why="",
            held=held,
            here=here_names,
            by_stone=by_stone_names,
            on_the_way=on_the_way_t,
            waits_portal=waits_portal_t,
            in_a_run=in_run_names,
            blocked=blocked_t,
            log_line=log_line,
        )
    hearths, leave_runs = _pending_actions(
        seats,
        in_a_run,
        door,
        elapsed,
        backed_off_hearth,
        backed_off_leave,
        head,
        family_members,
        hurry,
    )
    why = (
        f"muster holds {keyword}: {have[0]}/{want[0]} ready "
        f"({len(here_names)} on continent, {len(by_stone_names)} by stone; "
        f"T {have[1]}/{want[1]}, H {have[2]}/{want[2]}), "
        f"{len(on_the_way_t)} on the way, {len(waits_portal_t)} waits for a portal, "
        f"{len(in_run_names)} in a run, {len(blocked_t)} blocked"
    )
    return Decision(
        ready=False,
        why=why,
        held=held,
        hearths=hearths,
        leave_runs=leave_runs,
        here=here_names,
        by_stone=by_stone_names,
        on_the_way=on_the_way_t,
        waits_portal=waits_portal_t,
        in_a_run=in_run_names,
        blocked=blocked_t,
        log_line=log_line,
    )
