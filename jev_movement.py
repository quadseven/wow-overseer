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
                    when it has failed to leave one spot for an hour
                    (`rooted`, #4106).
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

# A LEADER THAT CANNOT LEAVE ONE SPOT (#4106). It stood off the walkable ground:
# each walk ended where it began, lost_errand_action dropped the errand, the
# next pass wrote another, and nothing counted them, so a family whose far
# member only the leader could fetch stood for as long as the leader did.
# Both bounds must be met before the stone is used:
#   an hour since the first reading that found it stuck on this spot, and
#   four such readings, each at least fifteen minutes after the last, so one old
#   failed walk and a long rest do not add up to an hour of failed walks. The
#   last three span at least thirty minutes, longer than the 1200s the module
#   holds a leader for a member that is walking back.
ROOTED_SECONDS = 3600.0
ROOTED_READINGS = 4
ROOTED_APART_SECONDS = 900.0
# With no such reading for this long, the next one starts the count again.
ROOTED_FORGET_SECONDS = 7200.0
# One cast per spot. If the leader is read on the same spot afterwards, the
# bridge says so once and asks nothing more there for this long; then the count
# starts again from nothing.
ROOTED_RECAST_SECONDS = 6 * 3600.0
# A goal on the leader's own map counts as a walk to run only when it lies
# farther than this. A hunter's next target is 50 to 150 yards off, and
# shuffling between such targets is work where he stands, not a root, so
# 200 sits above that range. A town errand walk runs 482 to 662 yards, and
# the goals of the leader this wide spot was missed on ran 1,298 to 1,658;
# both lie above 200, so both take the wide spot.
ROOTED_FAR_GOAL_YARDS = 200.0
# A leader told to a goal on his own map, farther than ROOTED_FAR_GOAL_YARDS,
# who has not closed on it by more than this since the aim was stored, is
# shuffling on the walk he cannot finish. That shuffle is the same spot. The
# one read on 2026-12-23 stood 13.7, then 35.5, then 46.7 yards from the
# place the first stuck reading found him, so eight yards began a new count
# at every reading and the fourth, two hours on, still had a count of one.
# Fifty yards holds those four. The radius stays this whether the goal is
# near or far; ROOTED_FAR_GOAL_YARDS only decides whether it applies. A goal
# no farther than ROOTED_FAR_GOAL_YARDS keeps STILL_YARDS.
ROOTED_TRAVEL_YARDS = 50.0
# A wide spot keeps its count while the leader stays inside ROOTED_TRAVEL_YARDS
# of the place of the last counted reading and never more than this from where
# the count began.
ROOTED_TRAVEL_SPAN_YARDS = 150.0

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
    # How long the leader has failed to leave the spot it stands on, and how
    # many separate readings found it stuck there (with_stand).
    rooted_seconds: float = 0.0
    rooted_readings: int = 0


class Stand(NamedTuple):
    """The spot a leader was first found stuck on, when that was, when it was
    last counted there, and how many times (monotonic seconds). `cast` is when
    its stone was asked for there, and `told` whether the bridge has said that
    the cast did not move it. `last_x` and `last_y` are the place of the last
    counted stuck reading."""

    map: int
    x: float
    y: float
    since: float
    last: float
    readings: int
    cast: float | None = None
    told: bool = False
    # How far he may shuffle and still be here, decided from the goal when he
    # was last read. The sampler between passes has no goal, so it uses this.
    spot: float = situation.STILL_YARDS
    # The aim and the yards to it when this aim was stored: when the count
    # began, or at the counted reading that took up a new aim on his map. A
    # later reading of the same aim that is nearer by more than
    # ROOTED_TRAVEL_YARDS has left.
    goal_aim: str = ""
    goal_yards: float | None = None
    last_x: float | None = None
    last_y: float | None = None


def _last_place(stand: Stand) -> tuple:
    """The place of the last counted stuck reading, or the first place."""
    if stand.last_x is None or stand.last_y is None:
        return stand.x, stand.y
    return stand.last_x, stand.last_y


def stand_memo(stand: Stand, offset: float) -> list:
    """The memo store's value for a Stand; `offset` is wall minus monotonic."""
    last_x, last_y = _last_place(stand)
    return list(
        stand._replace(
            since=stand.since + offset,
            last=stand.last + offset,
            cast=None if stand.cast is None else stand.cast + offset,
            last_x=last_x,
            last_y=last_y,
        )
    )


def stand_from_memo(value, offset: float) -> Stand:
    """stand_memo undone. Raises TypeError or ValueError on another shape.

    A row written before the travel spot carried eight fields. It comes back
    as a narrow spot, which is what that row was counted with. A row written
    before the last counted place carried eleven fields, and either old row is
    read with its last place where its first was.
    """
    value = list(value)
    if len(value) == 8:
        value.extend([situation.STILL_YARDS, "", None])
    if len(value) == 11:
        value.extend([value[1], value[2]])
    if len(value) != 13:
        raise ValueError("a stand row has 8, 11 or 13 fields, not %d" % len(value))
    (
        at_map,
        x,
        y,
        since,
        last,
        readings,
        cast,
        told,
        spot,
        goal_aim,
        goal_yards,
        last_x,
        last_y,
    ) = value
    return Stand(
        int(at_map),
        float(x),
        float(y),
        float(since) - offset,
        float(last) - offset,
        int(readings),
        None if cast is None else float(cast) - offset,
        bool(told),
        float(spot),
        str(goal_aim or ""),
        None if goal_yards is None else float(goal_yards),
        float(last_x),
        float(last_y),
    )


def _walk_failing(f: Facts) -> bool:
    """The leader is stuck short of a goal on its own map, alive and in no fight.

    A goal on another map is left out: a leader waiting for a boat stands still
    on purpose."""
    lead, goal = f.where.lead_body, f.where.goal
    return (
        f.where.progress.get(f.where.leader) == situation.STUCK
        and not lead.dead
        and not lead.in_combat
        and goal is not None
        and goal.at is not None
        and goal.at.map == lead.at.map
    )


def _goal_yards(f: Facts) -> float | None:
    """Yards from the leader to the goal's place, or None when it has none."""
    lead, goal = f.where.lead_body, f.where.goal
    if lead is None or lead.at is None or goal is None or goal.at is None:
        return None
    return situation.yards(lead.at, goal.at)


def _placed_on_his_map(f: Facts) -> bool:
    """The goal has a place on the leader's own map."""
    lead, goal = f.where.lead_body, f.where.goal
    away = _goal_yards(f)
    return not (
        away is None
        or lead is None
        or lead.at is None
        or goal is None
        or goal.at is None
        or goal.at.map != lead.at.map
    )


def _spot_yards(f: Facts, stand: Stand | None = None) -> float:
    """The radius that is still the spot this count began on.

    A goal on the leader's own map and farther than ROOTED_FAR_GOAL_YARDS
    uses the wide radius. A nearer placed goal, work where he stands, keeps
    the narrow one. A reading whose aim has no place keeps the radius already
    stored: the goal may change from a mailbox to a vendor between readings,
    and the place he stands is what decides.
    """
    if _placed_on_his_map(f):
        away = _goal_yards(f)
        if away > ROOTED_FAR_GOAL_YARDS:
            return ROOTED_TRAVEL_YARDS
        return situation.STILL_YARDS
    if stand is not None:
        return stand.spot
    return situation.STILL_YARDS


def _got_nearer(stand: Stand, f: Facts) -> bool:
    """The same aim is closer by more than the wide spot since it was stored."""
    if not stand.goal_aim or stand.goal_yards is None:
        return False
    goal = f.where.goal
    if goal is None or goal.aim != stand.goal_aim:
        return False
    now = _goal_yards(f)
    if now is None:
        return False
    return stand.goal_yards - now > ROOTED_TRAVEL_YARDS


def _left_spot(stand: Stand, at: situation.Point, f: Facts | None = None) -> bool:
    """Whether `at` has left the spot `stand` is counting.

    With the facts, the goal decides the radius and a real closing of the
    same aim counts as leaving. Without them, the sampler uses the radius the
    last pass stored on the stand. A wide spot is left at ROOTED_TRAVEL_YARDS
    from the last counted reading or more than ROOTED_TRAVEL_SPAN_YARDS from
    the first; a narrow one at its radius from the first.
    """
    if stand.map != at.map:
        return True
    if f is not None and _got_nearer(stand, f):
        return True
    radius = _spot_yards(f, stand) if f is not None else stand.spot
    if radius == ROOTED_TRAVEL_YARDS:
        last_x, last_y = _last_place(stand)
        if math.hypot(last_x - at.x, last_y - at.y) >= ROOTED_TRAVEL_YARDS:
            return True
        return math.hypot(stand.x - at.x, stand.y - at.y) > ROOTED_TRAVEL_SPAN_YARDS
    return math.hypot(stand.x - at.x, stand.y - at.y) >= radius


def drop_left(stands: dict, bodies) -> None:
    """Forget the Stand of every leader sampled away from its spot, so one that
    goes out and comes back between two passes has left it."""
    for body in bodies:
        stand = stands.get(body.name)
        if stand is not None and body.at is not None and _left_spot(stand, body.at):
            stands.pop(body.name, None)


def _stale(stand: Stand, now: float) -> bool:
    """The count is over: long unread, or its one cast is long past."""
    if stand.cast is not None:
        return now - stand.cast >= ROOTED_RECAST_SECONDS
    return now - stand.last > ROOTED_FORGET_SECONDS


def with_stand(stands: dict, f: Facts, now: float) -> Facts:
    """`f` with how long its leader has failed to leave one spot (#4106).

    `stands` maps a leader to its Stand and is updated here. A leader read
    outside the spot is dropped from it, as is one long stale. The narrow
    radius is STILL_YARDS from the first reading. The wide radius is
    ROOTED_TRAVEL_YARDS, when he was told to a goal on his own map farther
    than ROOTED_FAR_GOAL_YARDS and is not getting nearer; it is measured from
    the last counted stuck reading and the count is lost more than
    ROOTED_TRAVEL_SPAN_YARDS from the first. A counted reading whose goal is
    placed on his map and has a new aim stores that aim and its yards for the
    closing test. A leader with no reading keeps its Stand and is judged on
    nothing, and so is one whose stone was already asked for on this spot.
    """
    leader, lead = f.where.leader, f.where.lead_body
    if lead is None or lead.at is None:
        return f
    stand = stands.get(leader)
    if stand is not None and (_left_spot(stand, lead.at, f) or _stale(stand, now)):
        stands.pop(leader, None)
        stand = None
    if stand is not None and stand.cast is not None:
        return f
    spot = _spot_yards(f, stand)
    if _walk_failing(f):
        if stand is None:
            goal = f.where.goal
            stand = Stand(
                lead.at.map,
                lead.at.x,
                lead.at.y,
                now,
                now,
                1,
                spot=spot,
                goal_aim=goal.aim if goal is not None else "",
                goal_yards=_goal_yards(f),
                last_x=lead.at.x,
                last_y=lead.at.y,
            )
            stands[leader] = stand
        elif now - stand.last >= ROOTED_APART_SECONDS:
            goal = f.where.goal
            if _placed_on_his_map(f) and goal.aim != stand.goal_aim:
                # Closing is measured from this reading, where this aim began.
                stand = stand._replace(goal_aim=goal.aim, goal_yards=_goal_yards(f))
            stand = stand._replace(
                last=now,
                readings=stand.readings + 1,
                spot=spot,
                last_x=lead.at.x,
                last_y=lead.at.y,
            )
            stands[leader] = stand
        else:
            stand = stand._replace(spot=spot)
            stands[leader] = stand
    elif stand is not None:
        stand = stand._replace(spot=spot)
        stands[leader] = stand
    if stand is None:
        return f
    return replace(f, rooted_seconds=now - stand.since, rooted_readings=stand.readings)


def note_cast(stands: dict, f: Facts, judgment: Judgment, now: float) -> None:
    """Mark the spot when `judgment` had a `rooted` leader use its stone."""
    stand = stands.get(f.where.leader)
    if judgment.carried_out == HEARTH_LEADER and stand is not None and rooted(f):
        stands[f.where.leader] = stand._replace(cast=now)


def cast_failed(stands: dict, f: Facts, now: float) -> bool:
    """True once per cast: the leader still stands on the spot its stone was
    asked for on, ASK_SECONDS later. Call it after with_stand, which drops a
    Stand its leader has left."""
    leader, lead = f.where.leader, f.where.lead_body
    stand = stands.get(leader)
    if (
        stand is None
        or stand.cast is None
        or stand.told
        or lead is None
        or lead.at is None
        or now - stand.cast < ASK_SECONDS
    ):
        return False
    stands[leader] = stand._replace(told=True)
    return True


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
    """The leader's name when it has failed to leave one spot for ROOTED_SECONDS
    over ROOTED_READINGS readings, and its stone would take it off, or "".

    The stone must land on the leader's own map, so its members are not left on
    another one, and more than INN_YARDS from where it stands. The count holds
    through readings that are not a failed walk, so the walk must be failing
    on the reading that asks: a leader whose goal this reading lies on another
    map, or who is not stuck short of a placed goal, waits and is not offered
    the stone.
    """
    if f.rooted_seconds < ROOTED_SECONDS or f.rooted_readings < ROOTED_READINGS:
        return ""
    leader = f.where.leader
    if not _ready(f, leader):
        return ""
    if not _walk_failing(f):
        return ""
    away = situation.yards(f.where.lead_body.at, f.binds[leader])
    return leader if away is not None and away > INN_YARDS else ""


def leader_lost(f: Facts) -> str:
    """Why only its hearthstone gets the leader out of where it stands, or ""."""
    if beneath(f):
        return "it stands under the ground its family stands on and cannot walk up"
    if rooted(f):
        return (
            "it has not left one spot for %d minutes, and was found stuck there "
            "%d times" % (f.rooted_seconds // 60, f.rooted_readings)
        )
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
    if f.where.progress.get(f.where.leader) in LOST and f.where.goal is not None:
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
            "The leader has failed to walk off the spot it stands on for %d "
            "minutes, so the leader uses the hearthstone and the family "
            "gathers again from there." % (f.rooted_seconds // 60)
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
        or progress.verdict not in LOST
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
