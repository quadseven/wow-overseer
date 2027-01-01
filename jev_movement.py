"""How a family gets itself moving again, asked of Jev the way players decide.

WHY THIS EXISTS. The operator: "Please use Jev for movement decisions like a
human." mod-overseer already walks, routes, flies, holds a leader for a
straggler and gives up a walk that stops closing, each by a fixed rule. What
no rule does is the thing a group of players does when the rules have run
out: a member stuck at the bottom of a crater hearths home, a family that
keeps dying on the way to an errand drops it, a family scattered across a
zone meets at the inn. Each of those has a road the world already carries
out, which makes the choice between them a closed Choice, and that is Jev's
shape.

WHAT JEV IS OFFERED. Only what can be carried out now (`options`):

  carry_on          change nothing. The module's own catch-up walk, regroup
                    hold, route planning and stall give-up go on. Always
                    offered, and the ordinary answer (`heuristic`).
  hearth_straggler  one member who is far from the leader and not moving
                    uses the hearthstone (kind='hearth'). Offered only when
                    that member stands still, is alive, is out of combat, has
                    a stone that is not cooling, and is bound somewhere on
                    the leader's map that is nearer the leader than it is now.
  hearth_family     every member hearths, and the family meets at the inn.
                    Offered only when every member is bound within
                    INN_YARDS of one another, all are alive, out of combat,
                    standing still, and no stone is cooling.
  hearth_to_leader  every member far from the leader whose hearthstone point
                    is within INN_YARDS of where the leader stands hearths,
                    walking or not (#297). Offered for those alive, out of
                    combat, not in flight, with a stone that is not cooling.
                    A player bound at the inn the family waits at does not
                    walk 5,000 yards back to it.
  hearth_leader     the leader uses the hearthstone. Offered when it stands
                    under the ground its members stand on (`beneath`), or
                    when its walks end and no ground is covered (`rooted`,
                    #4106, #4558).
  drop_errand       the leader's walk is given up: the travel column is
                    released (compare-and-swap on the aim) and the pass that
                    wrote it is not given that aim again for townslot's
                    SPENT_SECONDS. Offered only while the column holds an aim
                    this process wrote.

WHEN IT IS ASKED. Only when something is wrong (`trouble`): a member far from
the leader and not moving, a member far from a leader who stands at its
hearthstone point, a leader stuck or circling with a goal it has not reached,
or the family dying. Never during a dungeon run or a dungeon job:
those belong to run recovery and the campaign's own staging. A dungeon
family spread across zones hearths to its shared inn through run recovery's
`hearth_regroup` (jev_recovery), not through this kind.

SHADOW BY DEFAULT (#584): Jev's confidence carries no signal for this kind
(#583), so its answer is recorded and the heuristic acts. JEV_MODE_MOVEMENT=act
lets Jev act above DEFAULT_THRESHOLD (JEV_THRESHOLD_MOVEMENT). Below it, or
with no answer, the heuristic stands. It is normally carry_on, but after
repeated deaths it hearths a ready family at its shared inn or drops its active
non-dungeon errand, in shadow and in act mode alike; that safety choice also
overrides a confident Jev answer in act mode.

PURE: facts in, questions and judgments out; the only I/O is the client the
caller hands in.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from typing import NamedTuple

import jev
import jev_family_intent
import jev_items
import situation

KIND = "movement"
DEFAULT_THRESHOLD = 0.75
SOURCE = "overseer:movement"

CARRY_ON = "carry_on"
HEARTH_STRAGGLER = "hearth_straggler"
HEARTH_FAMILY = "hearth_family"
HEARTH_TO_LEADER = "hearth_to_leader"
DROP_ERRAND = "drop_errand"
HEARTH_LEADER = "hearth_leader"
OPTIONS = (
    CARRY_ON,
    HEARTH_STRAGGLER,
    HEARTH_FAMILY,
    HEARTH_TO_LEADER,
    DROP_ERRAND,
    HEARTH_LEADER,
)

# A member this far from the leader, and not moving, is stranded.
STRANDED_YARDS = 300.0
# Every member bound within this of the first is bound at one inn.
INN_YARDS = 100.0
# A leader this far below every member standing beside it is under the ground
# they stand on (a floor of a tower is about 15 to 20 yards; 2026-11-09 the
# leader was 63 below), and "beside" is this far across the ground.
BENEATH_YARDS = 40.0
BESIDE_YARDS = 40.0
# Deaths in the situation's window that make a family "dying".
DYING_DEATHS = 2
# The hearthstone's own cooldown in 3.3.5a is 30 minutes, and one minute for
# the cast and the row that ordered it. It stood at an hour, twice the stone's
# own time, so a ready stone was called used (#2117).
HEARTH_COOLDOWN_SECONDS = 31 * 60
# At most one question per family this often, and after an act, nothing
# again for this long, so a choice has time to play out.
ASK_SECONDS = 300.0
ACT_COOLDOWN_SECONDS = 1200.0

# A LEADER WHOSE WALKS FAIL (#4106, #4558). It stood off the walkable ground:
# each walk ended where it began, lost_errand_action dropped the errand, the
# next pass wrote another, and nothing counted them. A count of readings on one
# spot was then lost to any shuffle or new order, so the place is not the sign.
# The walks are: they end, and no ground is covered. Both must hold over the
# last WALKS_SPAN_SECONDS. Three hours and not two, because a healthy leader
# can cover little ground for two.
WALKS_SPAN_SECONDS = 3 * 3600.0
# Errand walks of the leader that ended (nowstatus.errand_walks).
WALKS_ENDED = 5
# Net yards an hour: the mean over the readings of the leader's trail.
WALKS_PACE_YARDS = 600.0
# One reading is taken each PROGRESS_SECONDS, the span one reading of the trail
# covers, from a trail longer than the minimum: three hours give up to 36. No
# answer until 24 are there, two hours really seen, and the oldest is nearly the
# span old (three hours less room for the sampler). Half an hour of readings
# after a landing would judge healthy leaders.
WALKS_SAMPLES = 24
WALKS_OLDEST_SECONDS = 165 * 60.0
WALKS_SAMPLE_MIN_MINUTES = 2.0
# One cast, then no other for this long.
ROOTED_RECAST_SECONDS = 6 * 3600.0
# A leader still this near the place it was asked to hearth from, ASK_SECONDS
# later, was not moved by the cast.
CAST_STAYED_YARDS = 100.0

NOT_MOVING = frozenset({situation.STILL, situation.STUCK})
# A hearthstone cannot be used on a flight or mid-teleport.
IN_TRANSIT = frozenset({situation.FLYING, situation.TELEPORTED})
LOST = frozenset({situation.STUCK, situation.CIRCLING})


def policy(environ=None) -> jev.Policy:
    """Shadow by default (#584): over 907 judgments Jev agreed with the
    heuristic 37% to 46% of the time in every confidence bucket (#583), so its
    confidence carries no signal for this kind and a confident disagreement is
    no better than a low one. It is still asked and recorded beside the
    heuristic; JEV_MODE_MOVEMENT=act restores acting."""
    return jev.policy(
        KIND,
        environ=environ,
        default_mode=jev.SHADOW,
        default_threshold=DEFAULT_THRESHOLD,
        # #356: an agreement below the floor is recorded as Jev's (18 of 68
        # calls in 24 hours). It changes no action.
        on_agreement=True,
    )


@dataclass(frozen=True)
class Facts:
    """Everything the question carries about one family, read this cycle.

    `where` is the family's situation.Situation. `binds` maps a member to its
    hearthstone point (character_homebind) as a situation.Point. `hearthed`
    is the members whose hearthstone is still cooling. `errand` is the
    travel column holder's aim when this process wrote it, else "".
    `bind_zones` maps a member to its hearthstone point's zone id, so the
    question can name where the stone lands (#3303).
    """

    family: str
    where: situation.Situation
    binds: dict = field(default_factory=dict)
    hearthed: frozenset = frozenset()
    errand: str = ""
    claimant: str = ""
    bind_zones: dict = field(default_factory=dict)
    # The leader's errand walks that ended in WALKS_SPAN_SECONDS, its net
    # yards an hour, the readings that mean is taken from and the age of the
    # oldest of them (with_walks).
    walks_ended: int = 0
    walk_pace: float | None = None
    walk_samples: int = 0
    walk_oldest: float = 0.0


class Walks(NamedTuple):
    """What is held about one leader's walks (monotonic seconds).

    Nothing before `since` is counted: a flight or a cast moves it up.
    `samples` are (time, yards an hour) readings of the trail, `ends` (time,
    walks that ended), and `rows` (step id, occurrences) as last read, so a
    row seen again adds only what it gained. `cast` is when the stone was
    asked for, `at` the (map, x, y) it was asked from, `told` whether the
    bridge has said the cast did not move the leader, and `hearthed` whether
    the leader's stone read as used last time."""

    began: float
    since: float
    samples: tuple = ()
    ends: tuple = ()
    rows: tuple = ()
    cast: float | None = None
    at: tuple | None = None
    told: bool = False
    hearthed: bool = False


def walks_memo(walks: Walks, offset: float) -> dict:
    """The memo store's value for a Walks; `offset` is wall minus monotonic."""
    out = walks._asdict()
    out["began"] += offset
    out["since"] += offset
    out["samples"] = [[t + offset, pace] for t, pace in walks.samples]
    out["ends"] = [[t + offset, n] for t, n in walks.ends]
    if walks.cast is not None:
        out["cast"] += offset
    return out


def walks_from_memo(value, offset: float) -> Walks | None:
    """walks_memo undone. None for a row of the count by place, which was a
    list: it says nothing about walks, so it is dropped. Raises KeyError,
    TypeError or ValueError on any other shape."""
    if isinstance(value, list):
        return None
    return Walks(
        began=float(value["began"]) - offset,
        since=float(value["since"]) - offset,
        samples=tuple((float(t) - offset, float(p)) for t, p in value["samples"]),
        ends=tuple((float(t) - offset, int(n)) for t, n in value["ends"]),
        rows=tuple((int(i), int(n)) for i, n in value["rows"]),
        cast=None if value["cast"] is None else float(value["cast"]) - offset,
        at=None if value["at"] is None else tuple(value["at"]),
        told=bool(value["told"]),
        hearthed=bool(value["hearthed"]),
    )


def _new_walks(now: float) -> Walks:
    return Walks(began=now, since=now - WALKS_SPAN_SECONDS)


def _trimmed(walks: Walks, now: float) -> Walks:
    """`walks` with nothing older than the span or than `since`."""
    floor = max(walks.since, now - WALKS_SPAN_SECONDS)
    return walks._replace(
        samples=tuple(s for s in walks.samples if s[0] >= floor),
        ends=tuple(e for e in walks.ends if e[0] >= floor),
    )


def _anew(walks: Walks, now: float) -> Walks:
    """The three hours start again at `now`."""
    return walks._replace(since=now, samples=(), ends=())


def start_anew(clocks: dict, leader: str, now: float) -> None:
    """Forget what was counted for `leader`, when anything is held."""
    if leader in clocks:
        clocks[leader] = _anew(clocks[leader], now)


def _counted(walks: Walks, rows, now: float) -> Walks:
    """`walks` with the ends read in `rows`: (id, occurrences, seconds since
    the first, seconds since the last).

    A row is bumped while the same walk keeps ending, so it may have begun
    before the span. Such a row, met for the first time, counts once: only its
    last end is known to lie inside. After that it counts what it gains.
    """
    floor = max(walks.since, now - WALKS_SPAN_SECONDS)
    seen = dict(walks.rows)
    ends = list(walks.ends)
    for row_id, total, first_ago, last_ago in rows:
        first, last = now - first_ago, now - last_ago
        if row_id in seen:
            ends.append((last, total - seen[row_id]))
        elif first >= floor:
            ends += [(first, 1), (last, total - 1)]
        else:
            ends.append((last, 1))
    return walks._replace(
        ends=tuple((t, n) for t, n in ends if n > 0 and t >= floor),
        rows=tuple((row[0], row[1]) for row in rows),
    )


def sample_ground(clocks: dict, trail: situation.Tracker, now: float) -> None:
    """Take a reading of each held leader's trail, one per PROGRESS_SECONDS.

    Run on the sampler's clock, not the movement pass's, which waits twenty
    minutes after an act. A flight starts the three hours anew."""
    for leader, walks in list(clocks.items()):
        samples = [s for s in trail.trail(leader, now) if s.t >= walks.since]
        read = situation.progress(samples)
        if read.verdict == situation.FLYING:
            clocks[leader] = _anew(walks, now)
            continue
        if (
            read.verdict == situation.UNKNOWN
            or read.minutes <= WALKS_SAMPLE_MIN_MINUTES
        ):
            continue
        if walks.samples and now - walks.samples[-1][0] < situation.PROGRESS_SECONDS:
            continue
        # Ground won, not the distance walked: an out-and-back loop is stuck.
        pace = read.net_yards * 60.0 / read.minutes
        walks = walks._replace(samples=(*walks.samples, (now, pace)))
        clocks[leader] = _trimmed(walks, now)


def with_walks(clocks: dict, f: Facts, rows, now: float) -> Facts:
    """`f` with its leader's ended walks and the ground it covered (#4558).

    `clocks` maps a leader to its Walks and is updated here. `rows` is the
    ended errand walks read from the stored steps, or None when they could not
    be read, which gives no answer. Six hours after a cast nothing is said.
    """
    leader, lead = f.where.leader, f.where.lead_body
    if lead is None or lead.at is None:
        return f
    walks = clocks.get(leader) or _new_walks(now)
    stone_used = leader in f.hearthed
    flying = f.where.progress.get(leader) == situation.FLYING
    if flying or (stone_used and not walks.hearthed):
        walks = _anew(walks, now)
    walks = walks._replace(hearthed=stone_used)
    if walks.cast is not None and now - walks.cast >= ROOTED_RECAST_SECONDS:
        walks = walks._replace(cast=None, at=None, told=False)
    if rows is not None:
        walks = _counted(walks, rows, now)
    walks = _trimmed(walks, now)
    clocks[leader] = walks
    if rows is None or walks.cast is not None:
        return f
    paces = [pace for _, pace in walks.samples]
    return replace(
        f,
        walks_ended=sum(n for _, n in walks.ends),
        walk_pace=sum(paces) / len(paces) if paces else None,
        walk_samples=len(paces),
        walk_oldest=now - walks.samples[0][0] if paces else 0.0,
    )


def note_cast(clocks: dict, f: Facts, judgment: Judgment, now: float) -> None:
    """Mark the cast when `judgment` had a `rooted` leader use its stone."""
    leader, lead = f.where.leader, f.where.lead_body
    walks = clocks.get(leader)
    if judgment.carried_out == HEARTH_LEADER and walks is not None and rooted(f):
        clocks[leader] = _anew(walks, now)._replace(
            cast=now,
            at=(lead.at.map, lead.at.x, lead.at.y),
            told=False,
            hearthed=True,
        )


def cast_failed(clocks: dict, f: Facts, now: float) -> bool:
    """True once per cast: the leader still stands where its stone was asked
    for, on the first reading ASK_SECONDS or more later."""
    leader, lead = f.where.leader, f.where.lead_body
    walks = clocks.get(leader)
    if (
        walks is None
        or walks.cast is None
        or walks.told
        or lead is None
        or lead.at is None
        or now - walks.cast < ASK_SECONDS
    ):
        return False
    at_map, x, y = walks.at
    stayed = (
        lead.at.map == at_map
        and math.hypot(x - lead.at.x, y - lead.at.y) <= CAST_STAYED_YARDS
    )
    # Judged once: a leader that left and later walks back did not stay.
    clocks[leader] = walks._replace(told=True)
    return stayed


def _body(f: Facts, name: str):
    return next((b for b in f.where.bodies if b.name == name), None)


def _free_to_hearth(f: Facts, name: str) -> bool:
    """Alive, seen, out of combat, not in transit, and its hearthstone ready."""
    b = _body(f, name)
    return (
        b is not None
        and b.at is not None
        and not b.dead
        and not b.in_combat
        and f.where.progress.get(name) not in IN_TRANSIT
        and name not in f.hearthed
        and name in f.binds
    )


def _ready(f: Facts, name: str) -> bool:
    """Free to hearth, and standing still."""
    return _free_to_hearth(f, name) and f.where.progress.get(name) in NOT_MOVING


def stranded(f: Facts) -> str:
    """The farthest member who is stranded and whose inn is nearer the leader,
    or ""."""
    lead = f.where.lead_body
    if lead is None or lead.at is None:
        return ""
    best, best_yards = "", 0.0
    for b in f.where.bodies:
        if b.name == f.where.leader or not _ready(f, b.name):
            continue
        d = situation.yards(lead.at, b.at)
        far = 1e9 if d is None else d
        if far < STRANDED_YARDS:
            continue
        home = situation.yards(lead.at, f.binds[b.name])
        if home is None or home >= far:
            continue
        if far > best_yards:
            best, best_yards = b.name, far
    return best


def homeward(f: Facts) -> tuple:
    """Far members whose hearthstone lands them at the leader, sorted (#297).

    Walking or not. Measured on wow-dev 2026-09-24: the Horde leader stood 68
    yards from the hearth point three of its four members share, and they
    walked 3,900 to 6,600 yards back to it, one through a hostile town where it
    died twice. Neither hearth option was offered, because `stranded` wants a
    member standing still and `one_inn` wants every member bound at one inn.

    THE LEADER MUST BE STANDING THERE, not passing by: a member hearthed to an
    inn the leader walks on from is a member left behind somewhere new. The
    live leader was held still for the regroup.
    """
    lead = f.where.lead_body
    if lead is None or lead.at is None:
        return ()
    if f.where.progress.get(f.where.leader) not in NOT_MOVING:
        return ()
    out = []
    for b in f.where.bodies:
        if b.name == f.where.leader or not _free_to_hearth(f, b.name):
            continue
        d = situation.yards(lead.at, b.at)
        if d is not None and d < STRANDED_YARDS:
            continue
        home = situation.yards(lead.at, f.binds[b.name])
        if home is not None and home <= INN_YARDS:
            out.append(b.name)
    return tuple(sorted(out))


def beneath(f: Facts) -> str:
    """The leader's name when it stands under the ground its family stands on.

    The module's own ground check will not lift a leader it cannot measure
    (layered geometry is real: a tower, a city), so a leader that fell through
    the ground sits there with no route anywhere, every errand refused after
    two seconds, and the family waits on it for hours (the Zug family,
    2026-11-09, 63 yards under four followers). What tells the two apart is
    the family: every other member standing beside the leader stands far
    above it, and the leader is not moving. A leader with anyone level with it,
    or with nobody beside it, or on the move, is not called beneath.
    """
    lead = f.where.lead_body
    if lead is None or lead.at is None or lead.at.z is None:
        return ""
    if not _ready(f, f.where.leader):
        return ""
    beside = []
    for b in f.where.bodies:
        if b.name == f.where.leader or b.at is None or b.at.map != lead.at.map:
            continue
        across = situation.yards(
            situation.Point(lead.at.map, lead.at.x, lead.at.y),
            situation.Point(b.at.map, b.at.x, b.at.y),
        )
        if across is not None and across <= BESIDE_YARDS:
            beside.append(b)
    if not beside:
        return ""
    for b in beside:
        up = situation.height(lead.at, b.at)
        if up is None or up < BENEATH_YARDS:
            return ""
    return f.where.leader


def rooted(f: Facts) -> str:
    """The leader's name when its walks fail and its stone would take it off,
    or "".

    At least WALKS_ENDED errand walks ended and fewer than WALKS_PACE_YARDS
    net yards an hour, over at least WALKS_SAMPLES readings of which the oldest
    is WALKS_OLDEST_SECONDS old (with_walks). The
    stone must be ready and the leader free to use it, and it must land on the
    leader's own map, so its members are not left on another one, and more than
    INN_YARDS from where it stands.
    """
    if (
        f.walks_ended < WALKS_ENDED
        or f.walk_samples < WALKS_SAMPLES
        or f.walk_oldest < WALKS_OLDEST_SECONDS
        or f.walk_pace >= WALKS_PACE_YARDS
    ):
        return ""
    leader = f.where.leader
    if not _free_to_hearth(f, leader):
        return ""
    goal, lead = f.where.goal, f.where.lead_body
    if goal is not None and goal.at is not None and goal.at.map != lead.at.map:
        return ""
    away = situation.yards(f.where.lead_body.at, f.binds[leader])
    return leader if away is not None and away > INN_YARDS else ""


def walks_words(f: Facts) -> str:
    """What `rooted` counted, for the log and the record."""
    return "%d ended in %d h, %d yards an hour" % (
        f.walks_ended,
        WALKS_SPAN_SECONDS // 3600,
        round(f.walk_pace),
    )


def leader_lost(f: Facts) -> str:
    """Why only its hearthstone gets the leader out of where it stands, or ""."""
    if beneath(f):
        return "it stands under the ground its family stands on and cannot walk up"
    if rooted(f):
        return "its walks fail: %s" % walks_words(f)
    return ""


def stone_distances(f: Facts) -> str:
    """How far the leader's stone lands from it, and each member's distance
    from the leader now and from where the stone lands, for the log.

    A stone may land farther from the members than the leader stands. That is
    worth it only for a leader that cannot walk at all, so the line shows it."""
    lead, bind = f.where.lead_body, f.binds.get(f.where.leader)
    members = "; ".join(
        "%s %s now, %s after"
        % (b.name, _yards_word(lead.at, b.at), _yards_word(bind, b.at))
        for b in f.where.bodies
        if b.name != f.where.leader
    )
    return "its stone lands %s yards away; members, in yards from it: %s" % (
        _yards_word(lead.at, bind),
        members or "none",
    )


def one_inn(f: Facts) -> bool:
    """Every member ready to hearth, and all bound at one inn."""
    names = [b.name for b in f.where.bodies]
    if not names or not all(_ready(f, n) for n in names):
        return False
    first = f.binds[names[0]]
    gaps = [situation.yards(first, f.binds[n]) for n in names]
    return all(g is not None and g <= INN_YARDS for g in gaps)


def held_by_order(f: Facts) -> bool:
    """Whether the module holds the leader still while a member walks back.

    The hold lasts up to twenty minutes, longer than the trail a verdict is
    read from, so a leader that waits as told read "stuck" and its walk was
    given up (#4714). The module lifts the hold itself, and the leader is
    judged again from then on. A book gone quiet proves no hold.
    """
    book = f.where.intent or {}
    age = book.get("module_age")
    return (
        book.get("current_kind") == "regroup"
        and age is not None
        and age <= jev_family_intent.FRESH_SECONDS
    )


def lost(f: Facts, verdict) -> bool:
    """Whether `verdict` says the leader is lost on a walk it should be making."""
    return verdict in LOST and not held_by_order(f)


def trouble(f: Facts) -> str:
    """Why the family's movement needs a decision now, or ""."""
    why = []
    far = f.where.cohesion.get("far_from_leader") or []
    if far and any(f.where.progress.get(n) in NOT_MOVING for n in _far_names(f)):
        why.append("a member is far from the leader and not moving")
    home = homeward(f)
    if home:
        why.append(
            "%s far from the leader, who stands at %s hearthstone point"
            % (", ".join(home), "its" if len(home) == 1 else "their")
        )
    if lost(f, f.where.progress.get(f.where.leader)) and f.where.goal is not None:
        why.append("the leader is %s" % f.where.progress[f.where.leader])
    deaths = (f.where.deaths or {}).get("count", 0)
    if deaths >= DYING_DEATHS:
        why.append("%d deaths in the last 30 minutes" % deaths)
    if beneath(f):
        why.append("the leader stands below the ground the members beside it stand on")
    elif rooted(f):
        why.append("the leader is stuck: %s" % leader_lost(f))
    return "; ".join(why)


def _far_names(f: Facts) -> list:
    lead = f.where.lead_body
    if lead is None or lead.at is None:
        return []
    out = []
    for b in f.where.bodies:
        if b.name == f.where.leader or b.at is None:
            continue
        d = situation.yards(lead.at, b.at)
        if d is None or d > situation.FAR_YARDS:
            out.append(b.name)
    return out


def options(f: Facts) -> dict:
    """option -> what it means, for this family now. carry_on always."""
    out = {
        CARRY_ON: "Change nothing: keep walking, following and holding for "
        "stragglers the way the family already is."
    }
    who = stranded(f)
    if who:
        out[HEARTH_STRAGGLER] = (
            "%s, far from the leader and not moving, uses the hearthstone to "
            "get back to its inn, which is nearer the family, and walks on "
            "from there." % who
        )
    home = homeward(f)
    if home:
        out[HEARTH_TO_LEADER] = (
            "%s, far from the leader, %s the hearthstone and %s back beside "
            "the leader, who stands at %s hearthstone point, instead of "
            "walking the whole way."
            % (
                ", ".join(home),
                "uses" if len(home) == 1 else "use",
                "is" if len(home) == 1 else "are",
                "its" if len(home) == 1 else "their",
            )
        )
    if beneath(f):
        out[HEARTH_LEADER] = (
            "The leader stands under the ground the rest of the family "
            "stands on and cannot walk up, so the leader uses the "
            "hearthstone and the family walks to it."
        )
    elif rooted(f):
        out[HEARTH_LEADER] = (
            "The leader's walks end and no ground is covered (%s), so the "
            "leader uses the hearthstone and the family gathers again from "
            "there." % walks_words(f)
        )
    if one_inn(f):
        out[HEARTH_FAMILY] = (
            "Everybody uses the hearthstone and the family meets again at "
            "the inn they are all bound to."
        )
    if f.errand:
        out[DROP_ERRAND] = (
            "The leader gives up the walk to %s for now, and the family goes "
            "back to what it was doing." % f.errand
        )
    return out


def heuristic(f: Facts) -> tuple:
    """Use a safe option when a lost walk or repeat deaths make carrying on reckless."""
    safety = safety_action(f)
    if safety is not None:
        return safety
    return CARRY_ON, "the module's catch-up walk, regroup hold and stall give-up"


def safety_action(f: Facts) -> tuple | None:
    """The action no answer may overrule: a leader only its stone can move,
    repeat deaths, or a lost walk."""
    if beneath(f):
        return HEARTH_LEADER, (
            "the leader stands under the ground the family stands on; it "
            "cannot walk up, so it uses the hearthstone"
        )
    if rooted(f):
        return HEARTH_LEADER, "%s; it uses the hearthstone" % leader_lost(f)
    repeated_deaths = repeated_death_action(f)
    if repeated_deaths is not None:
        return repeated_deaths
    return lost_errand_action(f)


def repeated_death_action(f: Facts) -> tuple | None:
    """Regroup at a shared inn or abandon an errand after repeat deaths.

    Called only outside dungeon jobs by the bridge's movement loop. The
    existing run recovery owns dungeon movement and remains untouched.
    """
    deaths = int((f.where.deaths or {}).get("count", 0))
    if deaths < DYING_DEATHS:
        return None
    if one_inn(f):
        return HEARTH_FAMILY, (
            "%d recent deaths; regroup the ready family at its shared inn" % deaths
        )
    if f.errand:
        return DROP_ERRAND, "%d recent deaths; stop the walk to %s" % (deaths, f.errand)
    return None


def lost_errand_action(f: Facts) -> tuple | None:
    """Drop only this process's active walk when the leader is lost from its goal."""
    progress = f.where.lead_progress
    if (
        not f.errand
        or f.where.goal is None
        or progress is None
        or not lost(f, progress.verdict)
    ):
        return None
    status = "stuck" if progress.verdict == situation.STUCK else "circling"
    return DROP_ERRAND, (
        "the leader is %s with an unreached goal; stop the walk to %s"
        % (status, f.errand)
    )


def _yards_word(a, b):
    d = situation.yards(a, b)
    return "another map" if d is None else int(round(d))


def hearth_rows(f: Facts) -> dict:
    """member -> where its hearthstone lands and whether it is ready (#3303).

    The judge could not tell whether a hearth helped without each member's
    bind: a stone that lands beside the leader or the goal ends a long walk,
    and one that lands a continent away undoes it. Distances are straight
    lines on one map; "another map" when the bind is not on the leader's.
    """
    lead = f.where.lead_body
    goal = f.where.goal.at if f.where.goal is not None else None
    out = {}
    for b in f.where.bodies:
        bind = f.binds.get(b.name)
        if bind is None:
            out[b.name] = {"hearthstone": "no bind read"}
            continue
        zone = f.bind_zones.get(b.name)
        row = {
            "bind": (situation.zone_name(zone, bind.map) if zone else "")
            or situation.UNKNOWN,
            "bind_yards_from_leader": situation.UNKNOWN
            if lead is None or lead.at is None
            else _yards_word(lead.at, bind),
        }
        if goal is not None:
            row["bind_yards_from_goal"] = _yards_word(goal, bind)
        row["hearthstone"] = "still cooling" if b.name in f.hearthed else "ready"
        out[b.name] = row
    return out


def question(f: Facts, offered: dict):
    """(state, questions) for "what does the family do about how it moves"."""
    where = f.where.state()
    hearths = hearth_rows(f)
    for m in where.get("members", ()):
        if m.get("name") in hearths:
            m["hearth"] = hearths[m["name"]]
    state = {
        "family": f.family,
        "situation": where,
        "why_now": trouble(f),
    }
    if f.errand:
        state["errand_in_the_travel_column"] = {
            "aim": f.errand,
            "written_by": f.claimant or "unknown",
        }
    instructions = (
        "`family` is a group of World of Warcraft (3.3.5a) adventurers who "
        "play together the way a group of real human players does, and "
        "something is wrong with how they are moving (`why_now`). Choose what "
        "they do about it, as sensible players would: a member stuck far "
        "away with no way back uses the hearthstone; members far away whose "
        "hearthstone would put them beside the leader use it rather than "
        "walk the whole way; a family scattered "
        "across a zone or dying over and over meets again at its inn; a walk "
        "the family keeps failing to finish, or keeps dying on, is given up "
        "for now; and when the trouble is already being handled (the leader "
        "is waiting for a straggler who is walking back, or the family is "
        "moving and closing on its goal) they carry on. Each member's `hearth` "
        "says where its hearthstone lands, how far that is from the leader "
        "and from his goal, and whether the stone is ready; a hearth that "
        "lands farther from the family than the member already stands is no "
        "help." + situation.INSTRUCTION
    )
    return state, {"movement": jev.choice(instructions, dict(offered))}


# Read before the class: its `jev` field shadows the module in the class body.
_HEURISTIC = jev.HEURISTIC


@dataclass(frozen=True)
class Judgment:
    """One movement choice, shaped for overseer_jev_judgment."""

    subject: str
    heuristic: str
    heuristic_why: str
    mode: str
    status: str
    item_name: str = ""
    facts: str = ""
    jev: str = ""
    confidence: float | None = None
    probabilities: dict | None = None
    latency_ms: int = 0
    model: str = ""
    acted: str = _HEURISTIC
    kind: str = KIND
    item_guid: int = 0
    item_entry: int = 0
    straggler: str = ""
    homeward: tuple = ()

    @property
    def holder(self) -> str:
        return self.subject

    @property
    def agree(self) -> bool | None:
        return None if not self.jev else self.jev == self.heuristic

    def probabilities_json(self, limit: int = 1000) -> str:
        if not self.probabilities:
            return ""
        ranked = sorted(self.probabilities.items(), key=lambda kv: (-kv[1], kv[0]))
        text = json.dumps({k: round(v, 4) for k, v in ranked}, separators=(",", ":"))
        return text if len(text) <= limit else ""

    @property
    def carried_out(self) -> str:
        """The option to carry out, or "" when nothing changes.

        In shadow the heuristic still acts (jev.SHADOW's contract) and Jev's
        answer never does. Shadow is the default since #584, and the
        heuristic's repeat-death safety (#441) must not go quiet with it."""
        if self.mode == jev.OFF:
            return ""
        if self.mode != jev.ACT or self.acted == jev.HEURISTIC:
            return self.heuristic if self.heuristic != CARRY_ON else ""
        if self.acted in (jev.JEV, jev.BOTH) and self.jev != CARRY_ON:
            return self.jev
        return ""

    def line(self) -> str:
        answer = (
            "jev=%s conf=%.2f" % (self.jev, self.confidence or 0.0)
            if self.jev
            else "jev=-"
        )
        chose = (
            "Jev chose %s" % self.jev
            if self.acted == jev.JEV
            else "today's rules stand (%s)" % self.heuristic
        )
        return (
            "movement: family=%s %s; kind=%s heuristic=%s %s status=%s "
            "latency_ms=%d mode=%s acted=%s why_now=%r facts=%r"
            % (
                self.subject,
                chose,
                self.kind,
                self.heuristic,
                answer,
                self.status,
                self.latency_ms,
                self.mode,
                self.acted,
                self.item_name,
                self.facts,
            )
        )


async def ask(client, f: Facts, rule: jev.Policy) -> Judgment | None:
    """Ask Jev how the family moves on; None when there is nothing to ask:
    the kind is off, nothing is wrong, or carry_on is the only option."""
    if rule.mode == jev.OFF:
        return None
    why = trouble(f)
    offered = options(f)
    if not why or len(offered) < 2:
        return None
    current, heuristic_why = heuristic(f)
    safety = safety_action(f)
    base = Judgment(
        subject=f.family,
        heuristic=current,
        heuristic_why=heuristic_why,
        mode=rule.mode,
        status="",
        item_name=why[:120],
        straggler=stranded(f),
        homeward=homeward(f),
    )
    state, questions = question(f, offered)
    # The record holds what Jev was asked with, options first (#3303).
    base = replace(base, facts=jev_items.facts_line(state, offered))
    outcome = await client.ask(KIND, state, questions)
    if outcome.answers is None:
        return replace(base, status=outcome.status, latency_ms=outcome.latency_ms)
    answer = outcome.answers["movement"]
    return replace(
        base,
        status=outcome.status,
        latency_ms=outcome.latency_ms,
        model=outcome.model,
        jev=answer.choice,
        confidence=answer.confidence,
        probabilities=answer.probabilities,
        acted=(
            _HEURISTIC
            if safety is not None and rule.mode == jev.ACT
            else rule.acted(
                current,
                answer.choice,
                answer.confidence,
                can_act=answer.choice in offered,
            )
        ),
    )
