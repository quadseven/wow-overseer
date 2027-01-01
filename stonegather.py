"""A raid gathers at its door by the meeting stone (#3734, #4739).

The worldserver seats every online lineup member in one raid as soon as the
order starts, whatever continent it stands on, and a meeting stone summons any
member of the clicker's raid from anywhere. So two seats at the stone beside
the door bring the raid leader and everybody else, one after the other, and
nobody needs a boat, a portal or the walk up the mountain.

Two decisions, no I/O:

    pair(facts)      which two seats stand at the stone, or who walks there.
                     The order starts when two stand there, or when the wait
                     is over.
    summon(facts)    the next seat to summon, and by whom.

A summon is the players' own: two members of the raid click the stone. It is no
cheat and no command.
"""

from __future__ import annotations

import itertools
import json
import math
import os
from dataclasses import dataclass

import guildroute
import raidrun

SOURCE = "raid-stone"
KIND = "summon"
# How often an order is looked at while nobody is summoned.
CYCLE_SECONDS = 10.0

# The module walks both clickers the last yards to the stone from this far.
AT_STONE_YARDS = 35.0
# The portal opens at the summoner, and the second click is measured from it by
# the usual reach of an object, about this far.
SIDE_BY_SIDE_YARDS = 5.0
# A seat nearer than this to the stone walks to the door by itself, and a second
# summon would only pull it back from the door to the stone.
NEAR_YARDS = 400.0
# A seat within NEAR_YARDS of the stone that stays farther than STALLED_DOOR_YARDS
# from the raid door without moving for STALLED_SECONDS and has no open walk
# counts as far for summon() and gathered() too (#2571).
STALLED_DOOR_YARDS = 60.0
STALLED_SECONDS = 180.0
STALLED_MOVE_YARDS = 5.0
# How long one arrival is held at the stone: the module's own limit.
STAY_SECONDS = 2400
# A walk row younger than this may still be under way.
WALK_SECONDS = guildroute.FAR_WALK_FOLLOW_SECONDS
# A seat whose walk to the stone ended without it standing there is not asked
# again at once: the next nearest goes.
WALK_REST_SECONDS = 1800.0
# A refused walk that never began (outcome=refused, retryable=true) rests only
# briefly (>60s so no seat is asked twice in one minute) instead of burning
# nearby seats for 30 minutes on a transient flight path or far-walk cap (#2571).
WALK_REFUSAL_REST_SECONDS = 120.0
# A walk that ended on the road but brought the seat this much nearer the stone
# takes no turn away (#2571): the seat goes on, and nobody farther off is sent.
WALK_NEARER_YARDS = 100.0
# Such a seat keeps its turn this long after the walk while it cannot go on at
# once, as in a fight.
TURN_KEPT_SECONDS = 300.0
# While a raid order is under way, a seat rests less between two walks to the
# stone and is asked at most MAX_REGATHER_WALKS times per order (#2571).
REGATHER_REST_SECONDS = 300.0
MAX_REGATHER_WALKS = 3
# Refusal when the module is already walking the seat to the door: loses no try.
WALK_BUSY = "a walk is already under way for this character"
# Build-report fact emitted by mod-overseer once it keeps non-head family seats
# standing at the meeting stone. Without it, family seats stay excluded so an
# un-upgraded module does not pull them back off the stone.
STONE_STANDER_FACT = "stone_stander"
STONE_STANDER_CAPABILITY = "stone"
# Matches mod-overseer's FAMILY_MEETING_STONE_MAX_YARDS: only nearby non-head
# family seats (e.g. already at the raid door) are asked to walk to the stone.
FAMILY_STONE_MAX_YARDS = 200.0
# The order does not wait for the pair for ever. An Upper Spire order waits less:
# only five of its ten seats can click. They are picked by who can reach the stone
# (spirerun.with_reach), and one of them needs up to 20 minutes for its walk.
PAIR_WAIT_SECONDS = 3600.0
PAIR_WAITS = {raidrun.UPPER_SPIRE: 2400.0}
# A pass comes about once a minute, and a refusal before the first step was a
# minute lost (#2571): after one, so many more are asked than are missing.
SPARE_WALKERS = 2
# One seat is asked for again after this long.
ASK_AGAIN_SECONDS = 60.0
# So many stand at the stone before the leader is summoned, while others can still
# come. A summon that ends lets both clickers go, and a raid whose leader is there
# walks on, so with only two at the stone the first summon could be the last.
STANDING_FOR_HEAD = 6
# A seat that did not come this often no longer keeps the pair at the stone.
MAX_TRIES = 4
# A clicker the module found no step for, or reads as moving while it stands
# (off_ground), counts as not at the stone until it stands this far from that
# spot. It is sent there once more by a fresh walk; refused again it makes room
# for the next seat, and after this many refusals it clicks no more in the order
# (#2571).
OFF_SPOT_YARDS = 5.0
GROUND_WALKS = 1
MAX_GROUND_FAULTS = 4
# These refusals end by themselves, so they are asked again more often: the raid
# has not taken the seat in yet, the seat is on its way somewhere, or a clicker
# was not where it had to be.
PASSING = (
    "not in the same party",
    "in combat",
    "in flight",
    "being teleported",
    "already casting",
    "summon pending",
    "meeting stone within reach of",
    "the second clicker did not reach the summoner",
)
MAX_WAITS = 10
# A summon ends within the module's own ceiling for one row.
ROW_SECONDS = 150.0
# A hearth refused for moving is still cast by the hold the module placed for it:
# within 45 seconds the cast begins, and 15 later the seat is at its inn (#2571).
HEARTH_OWED_SECONDS = 60.0
# An open hearth row older than this was left behind: most end within 41 seconds.
HEARTH_OPEN_SECONDS = 90.0
HEARTH_MOVING = "character is moving"

_ROLE_ORDER = {"tank": 1, "healer": 2}


def enabled(environ=None) -> bool:
    """RAID_STONE_GATHER, on unless it is turned off."""
    env = os.environ if environ is None else environ
    return str(env.get("RAID_STONE_GATHER", "1")).strip() not in ("0", "false", "off")


def family_clickers_supported(build_value) -> bool:
    """Whether the module build fact says non-head family seats stay at the stone."""
    return str(build_value or "").strip().lower() == STONE_STANDER_CAPABILITY


def pair_wait(keyword: str) -> float:
    """How long an order into this raid waits for two seats at the stone."""
    return PAIR_WAITS.get(keyword, PAIR_WAIT_SECONDS)


@dataclass(frozen=True)
class Door:
    """The raid door's outside coordinates."""

    map_id: int
    x: float
    y: float


@dataclass(frozen=True)
class Seat:
    """One lineup member as the snapshot has it. `busy` is another errand's."""

    name: str
    role: str = ""
    map_id: int | None = None
    x: float = 0.0
    y: float = 0.0
    alive: bool = True
    in_combat: bool = False
    busy: bool = False
    head: bool = False
    family: bool = False
    group: int = 0  # the guid that leads its group, 0 for none
    flying: bool = False  # on a flight path: the module refuses it every walk


@dataclass(frozen=True)
class Walk:
    """The last walk to the stone that was asked of a seat."""

    age: float
    open: bool
    busy: bool = False
    retryable_refusal: bool = False
    nearer: float = 0.0  # the yards it brought the seat nearer the stone
    ended: float = 0.0  # seconds since its row last changed
    stays: bool = False  # it holds the seat at the stone on arrival

    @property
    def came_nearer(self) -> bool:
        """It ended on the road and still brought the seat a good way on."""
        return not self.open and self.nearer >= WALK_NEARER_YARDS

    @property
    def no_try(self) -> bool:
        """A refusal before the walk began spends no regather try."""
        return self.busy or self.retryable_refusal


@dataclass(frozen=True)
class Ask:
    """How often a seat was summoned in this order, and how long ago."""

    tries: int
    age: float
    waits: int = 0

    @property
    def spent(self) -> bool:
        return self.tries >= MAX_TRIES or self.waits >= MAX_WAITS


@dataclass(frozen=True)
class Fault:
    """The spot where the module last found no step for a clicker."""

    count: int
    map_id: int
    x: float
    y: float


@dataclass(frozen=True)
class Pair:
    ready: bool
    clickers: tuple = ()
    walkers: tuple = ()
    why: str = ""
    names: tuple = ()  # all who stand there, are on their way or go now


@dataclass(frozen=True)
class Summon:
    who: str
    clicker: str
    helper: str

    @property
    def command(self) -> str:
        return "use %s" % self.who


def yards(seat: Seat, stone) -> float:
    if seat.map_id is None or int(seat.map_id) != int(stone.map_id):
        return math.inf
    return math.hypot(float(seat.x) - float(stone.x), float(seat.y) - float(stone.y))


def walk_command(stone) -> str:
    """The walk to the stone, held there on arrival until the raid is over."""
    cap = guildroute.errand_cap_word(guildroute.FAR_WALK_YARDS)
    return "%s%s stay:%d" % (stone.command, cap, STAY_SECONDS)


def release_command(stone) -> str:
    """The same walk without a stay: arriving at once lets the seat go."""
    return stone.command


def stays(command, status, since: float) -> bool:
    """Whether a walk row holds its seat at the stone, or will on arrival. The
    row that lets it go (release_command) carries no stay."""
    if " stay:" not in str(command or ""):
        return False
    return status in ("pending", "claimed", "verifying") or (
        status == "applied" and since < STAY_SECONDS
    )


def held(seats, stone, walks) -> frozenset:
    """The seats a walk holds at the stone, or is still bringing there to be
    held, by the rows alone: a new process of the bridge remembers nobody."""
    found = set()
    for seat in seats:
        walk = walks.get(seat.name)
        if walk is None or not walk.stays:
            continue
        if walk.open or yards(seat, stone) <= AT_STONE_YARDS:
            found.add(seat.name)
    return frozenset(found)


def is_stone_walk(command) -> bool:
    """Whether `command` is a walk or release targeting a meeting-stone gameobject."""
    return str(command or "").startswith("walk-to-spawn gameobject:")


def off_ground(step: Summon, detail) -> str:
    """The clicker a refused summon names: the module found no safe step for it,
    or still reads it as moving after it was told to stand (#4874). "" when the
    refusal is about anything else."""
    said = str(detail or "")
    if "summoner is moving" in said:
        return step.clicker
    if "the second clicker is moving" in said:
        return step.helper
    if "does not hold" not in said:
        return ""
    if "the ground between the second clicker and" in said:
        return step.helper
    return step.clicker if "the ground between the summoner and" in said else ""


def note_fault(faults: dict, name: str, seats) -> None:
    """Remember in `faults` (name -> Fault) where `name` stands now."""
    for seat in seats:
        if seat.name == name and seat.map_id is not None:
            count = faults[name].count + 1 if name in faults else 1
            faults[name] = Fault(count, int(seat.map_id), seat.x, seat.y)


def off_stone(seats, faults: dict | None) -> frozenset:
    """Who may stand in reach of the stone and still not click: it has not left
    the spot of its last fault, or it had MAX_GROUND_FAULTS of them."""
    out = set()
    for seat in seats:
        fault = (faults or {}).get(seat.name)
        if fault is None:
            continue
        stays = yards(seat, fault) < OFF_SPOT_YARDS
        if stays or fault.count >= MAX_GROUND_FAULTS:
            out.add(seat.name)
    return frozenset(out)


def clickers(
    seats, stone, *, allow_family: bool = False, off: frozenset | set = ()
) -> tuple:
    """The seats that can click the stone now, the nearest first. When the first
    two stand further apart than SIDE_BY_SIDE_YARDS, as on two sides of a large
    stone, the two nearest to each other come before the rest. The leader is
    summoned and never clicks; non-head family seats may click only when
    `allow_family` is true (the module carries STONE_STANDER_FACT). Nor does a
    seat in `off` (off_stone)."""
    there = [
        s
        for s in seats
        if s.alive
        and not s.head
        and s.name not in off
        and (allow_family or not s.family)
        and yards(s, stone) <= AT_STONE_YARDS
    ]
    there.sort(key=lambda s: (yards(s, stone), s.name))
    if len(there) > 2 and yards(there[0], there[1]) > SIDE_BY_SIDE_YARDS:
        # Of equal pairs the first one stands nearest to the stone.
        two = min(itertools.combinations(there, 2), key=lambda pair: yards(*pair))
        there = [*two, *(s for s in there if s not in two)]
    return tuple(s.name for s in there)


def walk_busy(detail) -> bool:
    """Whether a walk refusal means the module is already walking the seat."""
    return WALK_BUSY in str(detail or "")


def walk_refused_retryable(status, result) -> bool:
    """Whether the row's result says the walk was refused before starting and is retryable.

    A walk that began and ended short of the stone carries another outcome
    (entered_combat, timed_out, stalled, ...) and keeps the full rest.
    """
    if str(status or "").strip().lower() not in ("error", "refused", "unchanged"):
        return False
    body = _result_body(result)
    return body.get("outcome") == "refused" and body.get("retryable") is True


def walk_nearer(status, result) -> float:
    """The yards a walk that ended on the road brought its seat nearer the stone."""
    if str(status or "").strip().lower() not in ("error", "unchanged"):
        return 0.0
    body = _result_body(result)
    if body.get("outcome") == "refused":
        return 0.0
    try:
        won = float(body["start_yards"]) - float(body["yards_now"])
    except (KeyError, TypeError, ValueError):
        return 0.0
    return max(0.0, won)


def _result_body(result) -> dict:
    """A row's result as a dict, {} when it cannot be read."""
    if isinstance(result, (str, bytes, bytearray)) and result:
        try:
            result = json.loads(result)
        except ValueError:
            return {}
    return result if isinstance(result, dict) else {}


def hearthing(rows) -> frozenset:
    """Who is about to leave by its own hearthstone: its newest row is still
    open, or was refused for moving and the module's hold owes the cast (#2571).
    A summon beside that cast brings the seat to the stone, and the cast then
    takes it away again. `rows` are hearth rows, the oldest first."""
    newest = {row["name"]: row for row in rows}
    return frozenset(name for name, row in newest.items() if _hearth_to_come(row))


def _hearth_to_come(row: dict) -> bool:
    if row["status"] in ("pending", "claimed", "verifying"):
        return float(row["age"]) < HEARTH_OPEN_SECONDS
    return (
        row["status"] == "error"
        and HEARTH_MOVING in (row.get("detail") or "")
        and _result_body(row.get("result")).get("hold_applied") is True
        and float(row["since"]) < HEARTH_OWED_SECONDS
    )


def raid_group(seats) -> int:
    """The active raid's group id, or 0 before the raid has formed."""
    for seat in seats:
        if seat.head and seat.group:
            return seat.group
    for seat in seats:
        if seat.family and seat.group:
            return seat.group
    return 0


def _may_walk(seat: Seat, stone, walks: dict) -> bool:
    walk = walks.get(seat.name)
    rest = (
        WALK_REFUSAL_REST_SECONDS
        if walk is not None and walk.retryable_refusal
        else WALK_REST_SECONDS
    )
    rested = walk is None or walk.came_nearer or (not walk.open and walk.age >= rest)
    return _can_click(seat, stone) and not seat.flying and not seat.in_combat and rested


def _can_click(seat: Seat, stone) -> bool:
    """A free, living seat on the stone's continent."""
    free = not (seat.head or seat.family or seat.busy or seat.group)
    return free and seat.alive and yards(seat, stone) < math.inf


def _keeps_turn(seat: Seat, stone, walks: dict) -> bool:
    """Whether a seat that came nearer only waits to walk on, as in a fight."""
    walk = walks.get(seat.name)
    return (
        walk is not None
        and walk.came_nearer
        and walk.ended < TURN_KEPT_SECONDS
        and _can_click(seat, stone)
        and not _may_walk(seat, stone, walks)
    )


def gave_up(walk: Walk) -> bool:
    """Whether a seat's last walk to the stone ended on the road, not in a
    refusal before its first step, and the seat still rests from it. A walk that
    brought it a good way nearer takes no rest."""
    short = not (walk.open or walk.no_try or walk.came_nearer)
    return short and walk.age < WALK_REST_SECONDS


def _refused_lately(seats, walks: dict) -> bool:
    """Whether one of `seats` was refused its walk within the refusal's rest."""
    asked = [walks[s.name] for s in seats if s.name in walks]
    return any(w.retryable_refusal and w.age < WALK_REFUSAL_REST_SECONDS for w in asked)


def pair(
    seats, stone, walks: dict, waited: float, limit: float = PAIR_WAIT_SECONDS
) -> Pair:
    """Whether two seats stand at the stone, or who walks there next.

    `walks` is name -> Walk, the last walk to the stone asked of each seat;
    `waited` is how long the order has waited for the pair, `limit` the longest
    it does (pair_wait). After a refusal before the first step SPARE_WALKERS
    more are asked than are missing. A seat whose last walk brought it
    WALK_NEARER_YARDS nearer goes on without a rest, and its turn is kept for
    TURN_KEPT_SECONDS while a fight holds it up.
    """
    there = clickers(seats, stone)
    if len(there) >= 2:
        why = "%s and %s stand at the stone" % there[:2]
        return Pair(True, there[:2], why=why, names=there[:2])
    if waited >= limit:
        why = "no two seats reached the stone in %d minutes" % (limit // 60)
        return Pair(True, why=why)
    coming = [
        s.name
        for s in seats
        if s.name not in there
        and s.name in walks
        and (
            (walks[s.name].open and walks[s.name].age < WALK_SECONDS)
            or _keeps_turn(s, stone, walks)
        )
    ]
    want = 2 - len(there) - len(coming)
    if want > 0 and _refused_lately(seats, walks):
        want += SPARE_WALKERS
    near = sorted(
        (s for s in seats if s.name not in there and _may_walk(s, stone, walks)),
        key=lambda s: (yards(s, stone), s.name),
    )
    walkers = tuple(s.name for s in near[: max(0, want)])
    names = (*there, *coming, *walkers)
    if not names:
        return Pair(False, why="no free seat is on the stone's continent")
    why = "waits for two at the stone: %s" % ", ".join(names)
    return Pair(False, there, walkers, why, names)


def _may_regather(
    seat: Seat,
    stone,
    walks: dict,
    tries: dict,
    raid: int,
    *,
    allow_family: bool = False,
) -> bool:
    if not raid or seat.group != raid:
        return False
    if seat.head or seat.busy or not seat.alive or seat.in_combat:
        return False
    if seat.family and (
        not allow_family or yards(seat, stone) > FAMILY_STONE_MAX_YARDS
    ):
        return False
    if tries.get(seat.name, 0) >= MAX_REGATHER_WALKS:
        return False
    walk = walks.get(seat.name)
    rest = (
        WALK_REFUSAL_REST_SECONDS
        if walk is not None and walk.retryable_refusal
        else REGATHER_REST_SECONDS
    )
    rested = walk is None or (not walk.open and walk.age >= rest)
    return rested and yards(seat, stone) < math.inf


def regather(
    seats,
    stone,
    walks: dict,
    tries: dict | None = None,
    *,
    allow_family: bool = False,
    faults: dict | None = None,
) -> Pair:
    """Send seats of the active raid's own group to the stone while under way.

    Picks the nearest eligible seats on the stone's continent (within NEAR_YARDS
    or not), at most two standing or walking there at a time, at most
    MAX_REGATHER_WALKS per seat per order, with REGATHER_REST_SECONDS between
    two walks of one seat. A clicker that is off the stone (`faults`) gets
    GROUND_WALKS fresh walks itself before the next seat is asked.
    """
    raid = raid_group(seats)
    if not raid:
        return Pair(False, why="the raid has not formed yet")
    raid_seats = [s for s in seats if s.group == raid]
    off = off_stone(raid_seats, faults)
    there = clickers(raid_seats, stone, allow_family=allow_family, off=off)
    if len(there) >= 2:
        why = "%s and %s stand at the stone" % there[:2]
        return Pair(True, there[:2], why=why, names=there[:2])
    coming = [
        s.name
        for s in raid_seats
        if s.name not in there
        and s.name in walks
        and walks[s.name].open
        and walks[s.name].age < WALK_SECONDS
    ]
    want = 2 - len(there) - len(coming)
    counts = tries or {}
    near = sorted(
        (
            s
            for s in raid_seats
            if s.name not in there
            and (s.name not in off or faults[s.name].count <= GROUND_WALKS)
            and _may_regather(s, stone, walks, counts, raid, allow_family=allow_family)
        ),
        key=lambda s: (yards(s, stone), s.name),
    )
    walkers = tuple(s.name for s in near[: max(0, want)])
    names = (*there, *coming, *walkers)
    if not names:
        return Pair(False, why="no free raid seat is on the stone's continent")
    why = "regathers two at the stone: %s" % ", ".join(names)
    return Pair(False, there, walkers, why, names)


def stalled_seats(
    seats,
    seen: dict,
    now: float,
    walks: dict | None = None,
) -> frozenset:
    """Seats whose read position stayed within STALLED_MOVE_YARDS for at least
    STALLED_SECONDS and that have no walk open (`walks`).

    Updates `seen` in place (`name -> (map_id, x, y, since)`). A seat's first
    read records its position without counting as stalled.
    """
    present = set()
    stalled = set()
    walk_map = walks or {}
    for seat in seats:
        if seat.map_id is None:
            seen.pop(seat.name, None)
            continue
        present.add(seat.name)
        x, y = float(seat.x), float(seat.y)
        prev = seen.get(seat.name)
        if (
            prev is not None
            and prev[0] == seat.map_id
            and math.hypot(x - prev[1], y - prev[2]) <= STALLED_MOVE_YARDS
        ):
            since = prev[3]
        else:
            since = now
            seen[seat.name] = (seat.map_id, x, y, since)
        walk = walk_map.get(seat.name)
        walk_open = walk is not None and walk.open and walk.age < WALK_SECONDS
        if not walk_open and not seat.busy and (now - since) >= STALLED_SECONDS:
            stalled.add(seat.name)
    for gone in list(seen):
        if gone not in present:
            del seen[gone]
    return frozenset(stalled)


def _far(
    seat: Seat,
    stone,
    inside_map: int,
    *,
    door=None,
    stalled: frozenset | set = (),
) -> bool:
    if seat.map_id == inside_map:
        return False
    if yards(seat, stone) > NEAR_YARDS:
        return True
    if seat.name not in stalled or door is None:
        return False
    if yards(seat, stone) <= AT_STONE_YARDS:
        return False
    return yards(seat, door) > STALLED_DOOR_YARDS


def called(
    seats,
    stone,
    inside_map: int,
    asked: dict,
    *,
    allow_family: bool = False,
    door=None,
    stalled: frozenset | set = (),
    faults: dict | None = None,
) -> frozenset:
    """Whom the pair at the stone may still bring: empty without a pair, and
    without who has spent its tries. Such a seat uses no hearthstone of its own
    (#2571): cast beside a summon, it takes the seat away from the stone again."""
    there = clickers(
        seats, stone, allow_family=allow_family, off=off_stone(seats, faults)
    )
    if len(there) < 2:
        return frozenset()
    raid = {seat.name: seat.group for seat in seats}[there[0]]
    return frozenset(
        seat.name
        for seat in seats
        # The stone brings members of the clicker's raid and nobody else.
        if raid
        and seat.group == raid
        and seat.alive
        and not (seat.name in asked and asked[seat.name].spent)
        and _far(seat, stone, inside_map, door=door, stalled=stalled)
    )


def summon(
    seats,
    stone,
    inside_map: int,
    asked: dict,
    *,
    allow_family: bool = False,
    door=None,
    stalled: frozenset | set = (),
    faults: dict | None = None,
    leaving: frozenset | set = (),
) -> Summon | None:
    """The next seat to summon, or None when there is nobody or no pair.

    The leader comes as soon as STANDING_FOR_HEAD stand at the stone, since the
    raid ends its approach when the leader stays away; else tanks, healers and
    the rest come before. A seat that could not come is asked again after every
    other seat had its turn. `asked` is name -> Ask, `faults` name -> Fault, `leaving`
    who is about to use its own hearthstone (hearthing): it is asked afterwards.
    """
    off = off_stone(seats, faults)
    pair_now = clickers(seats, stone, allow_family=allow_family, off=off)
    if len(pair_now) < 2:
        return None
    raid = {seat.name: seat.group for seat in seats}[pair_now[0]]
    head_rank = 0 if len(pair_now) >= STANDING_FOR_HEAD else 4
    waiting = []
    for seat in seats:
        # The stone brings members of the clicker's raid and nobody else.
        if not raid or seat.group != raid:
            continue
        ask = asked.get(seat.name)
        if ask is not None and (ask.age < ASK_AGAIN_SECONDS or ask.spent):
            continue
        if (
            not seat.alive
            or seat.in_combat
            or seat.name in leaving
            or not _far(seat, stone, inside_map, door=door, stalled=stalled)
        ):
            continue
        rank = head_rank if seat.head else _ROLE_ORDER.get(seat.role, 3)
        turns = ask.tries + ask.waits if ask else 0
        waiting.append((turns, rank, seat.name))
    if not waiting:
        return None
    return Summon(min(waiting)[2], pair_now[0], pair_now[1])


def passes(detail) -> bool:
    """Whether a refused summon can go through by itself in a while."""
    return any(words in str(detail or "") for words in PASSING)


def gathered(
    seats,
    stone,
    inside_map: int,
    asked: dict,
    *,
    door=None,
    stalled: frozenset | set = (),
) -> bool:
    """Nobody is left whom a summon may still bring, or the leader is inside:
    the pair is let go."""
    if any(seat.head and seat.map_id == inside_map for seat in seats):
        return True
    return not any(
        _far(seat, stone, inside_map, door=door, stalled=stalled)
        and (seat.name not in asked or not asked[seat.name].spent)
        for seat in seats
    )
