"""A follower that cannot close on its held leader goes home by its own stone (#1261).

The module holds a leader still while a member walks back to it, for up to
1200s, and that hold outranks the leader's errand. A member stuck in a lava
pocket, or refused every bearing thousands of yards away, never arrives, so the
errand never starts. The same rule as the travel column's: an errand that
cannot finish must not hold the family for ever.

Pure. The bridge reads the family intent row, the positions and the stone
facts, and writes the kind='hearth' row this names. The stone is the member's
own item; nothing here grants or moves anything.
"""

from __future__ import annotations

import math
from collections import Counter

import hearthcast

SOURCE = "strand-hearth"
WALKING_BACK = "walking back to the leader"
# The module's word for a member it has stopped trying to walk back: too far to
# walk and with no flight that carries it. The most stranded state there is.
HELD_TOO_FAR = "held where it stands, too far to walk back"
WATCHED_STATES = (WALKING_BACK, HELD_TOO_FAR)
# The module's fall-through word for a member it is neither walking back, nor
# holding, nor on an errand: it reads "following" at any distance. Read live, a
# member thousands of yards from its leader reads "following", not "walking
# back": the module's far hold ends after its minutes and the member reads
# "following" with nothing driving it, then the hold starts again. The watch
# forgot the member each time the word changed, so no clock ever ran out and the
# stone was never used. A "following" member this far out is watched too.
#
# FROM MIN_YARDS, NOT FROM THE FOOT LIMIT (#3731). The floor was the module's
# CATCH_UP_FOOT_LIMIT_YARDS (1500), on the reading that its catch-up walks a
# nearer member back. Read live on 2026-12-12, it did not: Ot, Utta and Trog
# read "following" at 341, 772 and 1050 yards and stood still, the watch
# dropped them every pass ("watching 1"), and the family sat at the bag floor
# with no vendor in their reach. The not-closing clock is what tells a member
# that is catching up from one that is stuck, at any distance.
FOLLOWING = "following"
FOLLOWING_FAR_YARDS = 300.0  # equal to MIN_YARDS
# No 5-yard improvement for this long is "not closing".
STRAND_SECONDS = 600.0
IMPROVE_YARDS = 5.0
# Closer than this the module's own follow hands it back.
MIN_YARDS = 300.0
# A member that has not closed in STRAND_SECONDS is stuck where it stands (a
# pocket it cannot leave), so a stone is an exit even when it lands about as
# far from the leader; it must not land the member much FARTHER than it is.
SLACK_YARDS = 300.0
NO_NEARER = "bind_farther"
# HOW LONG ONE SPLIT MAY LAST BEFORE THE TOWN ERRAND STOPS YIELDING TO THE
# FETCH (FETCH_FIRST_SECONDS below). Read live on 2026-12-12 09:48: a member
# 1,073 yards from its held leader and not closing for 2,797 seconds had its
# stone fired because the bind_farther refusal used to lift past this line —
# "so it uses its stone although its bind is farther from the leader than it
# stands". The stone landed it 7,000+ yards from the leader and the module's
# own catch-up refused the walk back ("past the 1500 yard line a catch-up may
# walk ... and no flight carries it"), so the rescue made the split worse and
# reset the clocks that were bringing the member home. A stone that lands the
# member farther from its leader is refused at every age now; what moves a
# member nothing can walk back is the module's own fetch and the widened foot
# limit, which are what the fetch-first door serves.
LONG_STRAND_SECONDS = 3 * STRAND_SECONDS
# THE LONG STRAND IS READ ON THE SPLIT, NOT ON THE BEST GAP (#3183). The
# not-closing clock restarts each time the gap shrinks by IMPROVE_YARDS, and
# the module's fetch shrinks it on every trip: it carries the leader back to
# the foot limit and ends there, the member's walk stalls again, and the clock
# starts from zero. Read live on 2026-12-11, the Tug family stayed split for
# more than 30 hours while no member's not-closing clock ever reached
# LONG_STRAND_SECONDS. The split clock starts when the watch first sees the
# member, and stops only when it is read inside MIN_YARDS of its leader, leaves
# the leader's row or uses its stone.
SPLIT = "split"
# A LEADER WHOSE MEMBER IS STRANDED GOES BACK FOR IT BEFORE ANY TOWN ERRAND
# (#3183). The town passes aimed the Tug leader at about twenty errands in two
# hours while members stood 700 to 2,400 yards back; each one held off the
# module's fetch ("does not go back yet - its travel column holds ...") or took
# the leader from it, and none could land while the family was apart. The door
# yields while a member has not closed for STRAND_SECONDS, and for at most this
# long into one split, so a member nothing can bring back cannot stop the
# family's errands for good.
FETCH_FIRST_SECONDS = 2 * LONG_STRAND_SECONDS
# A STONE BOUND ON THE OTHER CONTINENT, FOR A SPLIT OF HOURS (#3581). It was
# refused at every age, so a member that stands where no walk starts, with its
# inn across the ocean, had no way out at all and kept its family split. The
# module's catch-up does sail a member back to a leader on the other continent,
# so the far landing is a detour and not a loss. It is read on the split clock,
# and only after the leader's own fetch has had its turn (FETCH_FIRST_SECONDS).
ACROSS_SECONDS = 2 * FETCH_FIRST_SECONDS
# A MEMBER THAT WALKS BACK AND NEVER MOVES CANNOT WALK (#4431). Set down where the
# server has no walking mesh, every walk it starts ends on the spot it began, and
# the game's own way out there takes a stone only to the member's own continent.
# Nothing is gained by the hours above: no fetch frees its feet. So a member read
# "walking back to the leader" that still stands within STILL_YARDS of the same
# spot this long after may use a stone bound across the sea. Only WALKING_BACK
# starts the clock: a member told to stand still is not one that cannot walk.
# Longer than the module's longest hold for a walk back (1200 seconds), so one
# walk that ended early is not enough.
STILL = "still"
STILL_SECONDS = 1800.0
STILL_YARDS = 5.0
# The two maps that boats and zeppelins join for every member.
SAILED_MAPS = frozenset({0, 1})


# A module row older than this is a leader that no longer leads.
ROW_FRESH_SECONDS = 600


def fresh_leader_row(leader: str, row: dict, leads) -> bool:
    """Is this intent row a live leader's? The table keeps rows of members that
    led once; they list the real leader as a straggler and must never act."""
    if leader not in (leads or ()):
        return False
    age = row.get("module_age")
    return age is not None and int(age) <= ROW_FRESH_SECONDS


def parse_members_state(text) -> dict:
    """`Name|state|yards` lines -> {name: (state, yards or None)}."""
    out = {}
    for line in str(text or "").splitlines():
        parts = line.split("|")
        if len(parts) != 3 or not parts[0].strip():
            continue
        try:
            yards = float(parts[2])
        except ValueError:
            yards = None
        out[parts[0].strip()] = (parts[1].strip(), yards)
    return out


def observe(watch: dict, leader: str, states: dict, now: float) -> list:
    """Update `watch` and return the members not closing for STRAND_SECONDS.

    `watch` maps (leader, name) -> (best yards, since). A member improving by
    IMPROVE_YARDS restarts its clock; one no longer walking back is forgotten.
    """
    stranded = []
    for name, (state, yards) in sorted(states.items()):
        key = (leader, name)
        if yards is not None and yards < MIN_YARDS:
            watch.pop((SPLIT, leader, name), None)
        if state == FOLLOWING:
            floor = FOLLOWING_FAR_YARDS
        elif state in WATCHED_STATES:
            floor = MIN_YARDS
        else:
            watch.pop(key, None)
            continue
        if yards is None or yards < floor:
            watch.pop(key, None)
            continue
        best, since = watch.get(key, (None, now))
        if best is None or yards <= best - IMPROVE_YARDS:
            best, since = yards, now
        watch[key] = (best, since)
        watch.setdefault((SPLIT, leader, name), since)
        if now - since >= STRAND_SECONDS:
            stranded.append(name)
    for key in [k for k in watch if k[0] == leader and k[1] not in states]:
        watch.pop(key, None)
    for key in [
        k for k in watch if k[0] == SPLIT and k[1] == leader and k[2] not in states
    ]:
        watch.pop(key, None)
    return stranded


def apart_seconds(watch: dict, leader: str, name: str, now: float) -> float:
    """How long `name` has been read apart from `leader` (the split clock).

    Never less than the not-closing clock, which a split always contains."""
    since = watch.get((SPLIT, leader, name))
    split = 0.0 if since is None else max(0.0, now - since)
    return max(split, stranded_seconds(watch, leader, name, now))


def observe_still(
    watch: dict, leader: str, states: dict, places: dict, now: float
) -> None:
    """Update how long each member has stood on one spot while told to walk back.

    `places` is name -> its position row; a member not read this pass keeps its
    clock. `watch` maps (STILL, leader, name) -> (map, x, y, since)."""
    for name, (state, _yards) in states.items():
        key = (STILL, leader, name)
        at = places.get(name) or {}
        if None in (at.get("map_id"), at.get("pos_x"), at.get("pos_y")):
            continue
        spot = (int(at["map_id"]), float(at["pos_x"]), float(at["pos_y"]))
        seen = watch.get(key)
        if seen and (
            seen[0] != spot[0]
            or math.hypot(seen[1] - spot[1], seen[2] - spot[2]) > STILL_YARDS
        ):
            watch.pop(key, None)
            seen = None
        if seen is None and state == WALKING_BACK:
            watch[key] = (*spot, now)
    for key in [
        k for k in watch if k[0] == STILL and k[1] == leader and k[2] not in states
    ]:
        watch.pop(key, None)


def still_seconds(watch: dict, leader: str, name: str, now: float) -> float:
    """How long observe_still() has seen this member not move from one spot."""
    seen = watch.get((STILL, leader, name))
    return max(0.0, now - seen[3]) if seen else 0.0


def forget(watch: dict, leader: str, name: str) -> None:
    """A member that used its stone starts a new watch and a new split."""
    watch.pop((STILL, leader, name), None)
    watch.pop((leader, name), None)
    watch.pop((SPLIT, leader, name), None)


def fetch_first(
    watch: dict, leader: str, now: float, to_go: float | None = None
) -> str:
    """The member this leader should go back for before any town errand, or "".

    One that has not closed for STRAND_SECONDS, inside the first
    FETCH_FIRST_SECONDS of its split. The first by name, so two passes in one
    cycle name the same member. With `to_go`, the yards left of a walk that
    nobody cuts short (townslot.KEEPS_WHILE_CLOSING), a member farther back than
    that waits: the leader finishes the walk first and then goes back."""
    for key in sorted(k for k in watch if len(k) == 2 and k[0] == leader):
        name = key[1]
        if to_go is not None and watch[key][0] > to_go:
            continue
        if stranded_seconds(watch, leader, name, now) < STRAND_SECONDS:
            continue
        if apart_seconds(watch, leader, name, now) < FETCH_FIRST_SECONDS:
            return name
    return ""


# THE WALKS THAT WAIT WHILE EVERY FULL MEMBER IS FAR OFF (#2117), by claimant:
# the sale, the letters, the clearance pass's mailbox, the auction house and the
# craft supplies. Each serves whoever comes with the leader, so none makes the
# room the family's run waits for.
FULL_AWAY_WALKS = frozenset({"auction", "clearance", "craft_supply", "economy", "mail"})


def full_away_hold(holds: dict, leader: str, full, away, now: float) -> bool:
    """Whether `leader` leaves such a walk and goes back for a full member.

    `full` are the members at the bag floor and `away` those of them out of the
    leader's reach. The leader holds only while every one is away: one in reach
    is reason enough to walk to a counter. `holds` is leader -> when the hold
    began. It is one clock for the hold and not one for each member, because a
    member's split starts again each time it is read near its leader, and a hold
    on those clocks need not end. Past FETCH_FIRST_SECONDS the walks go on
    until a pass finds a full member in reach, or nobody full."""
    if not full or set(full) != set(away):
        holds.pop(leader, None)
        return False
    return now - holds.setdefault(leader, now) < FETCH_FIRST_SECONDS


def stranded_seconds(watch: dict, leader: str, name: str, now: float) -> float:
    """How long the watch has seen `name` not closing on `leader`; 0 when unwatched."""
    seen = watch.get((leader, name))
    if not seen:
        return 0.0
    return max(0.0, now - seen[1])


def _across(bind, leader_map, apart: float, still: float) -> bool:
    """Whether a stone bound on the other continent may be used for this split."""
    return (
        (apart >= ACROSS_SECONDS or still >= STILL_SECONDS)
        and bind.map != leader_map
        and {bind.map, leader_map} <= SAILED_MAPS
    )


def why_not(
    member: hearthcast.Member,
    leader_at: dict,
    yards: float,
    stranded: float = 0.0,
    still: float = 0.0,
) -> str:
    """Why this member's stone is no way back to the leader, or "".

    `stranded` is how long the split has lasted (apart_seconds). A bind on the
    other continent is refused until ACROSS_SECONDS of it, or until the member has
    not moved for STILL_SECONDS (`still`, still_seconds()), and has no distance to
    the leader to compare. A bind on the leader's map that
    lands farther from the leader than the member stands refuses at every age:
    the stone would make the split worse, and read live on 2026-12-12 the
    catch-up it was trusted to hand the member to refused the walk back ("past
    the 1500 yard line ... no flight carries it"). Every other refusal holds
    the same at any age.
    """
    bind = member.bind
    leader_map = (leader_at or {}).get("map_id")
    if bind is None:
        return hearthcast.BOUND_ELSEWHERE
    across = _across(bind, leader_map, stranded, still)
    if bind.map != leader_map and not across:
        return hearthcast.BOUND_ELSEWHERE
    if member.alive is False:
        return hearthcast.DEAD
    at = member.at or {}
    if hearthcast.lands_where_it_stands(
        (at.get("map_id"), at.get("pos_x"), at.get("pos_y"), at.get("pos_z")),
        (bind.map, bind.x, bind.y, getattr(bind, "z", None)),
    ):
        return hearthcast.AT_ITS_BIND
    reason = (
        hearthcast._stone_reason(member)
        or hearthcast._cooldown_reason(member)
        or hearthcast._alive_reason(member)
    )
    if reason or across:
        return reason
    away = math.hypot(
        float(bind.x) - float(leader_at["pos_x"]),
        float(bind.y) - float(leader_at["pos_y"]),
    )
    if away > yards + SLACK_YARDS:
        return NO_NEARER
    return ""


# A MEMBER LEFT ALONE INSIDE AN INSTANCE. The walk-back rule above sees only a
# member that is walking back with a distance; one on another map has neither
# (the family intent row reads `following|another map`), so a member stranded
# inside a dungeon after the family hearthed out was never seen. Here it is read
# by where it is: on a dungeon map while the leader is on a different, ordinary
# map, for as long as a stranded follower is given.
INSIDE_SECONDS = 600.0
# HOW LONG A STONE BOUND ON ANOTHER CONTINENT IS KEPT BACK FROM A MEMBER INSIDE
# (#4642).
# The module withholds it so that a failed walk out does not split the family
# across the ocean, and lets it through once that walk has failed for its
# SEALED_WALK_HEARTH_AFTER_SECONDS. It counts that only over repeated EXITs. A run
# whose one EXIT failed and whose job then changed never reaches the count, and
# this pass refused the stone every minute, for as long as the member stood there
# and the family waited for it.
SEALED_INSIDE_SECONDS = 1800.0


def left_after_run(leader, states, maps: dict, dungeon_maps, done_map):
    """The ordinary map most of the family stands on while its leader is still
    inside a run that is over, or None when that is not so (#4500).

    A leader inside means a run is on, so observe_inside() strands nobody then.
    Read live on 2026-12-23: every boss was dead, three of five came out, and
    the leader and one more stood inside for more than half an hour, because no
    rule looked at them. `done_map` is the map of the family's own active run
    once all its encounters are credited (the bridge's _finished_run_map), else
    None: a party that walks out in the middle of a run never comes here. More
    than half of the family must stand on the one map, and a member that was
    not read counts as not there.
    """
    if done_map is None or maps.get(leader) != done_map or done_map not in dungeon_maps:
        return None
    family = {leader, *states}
    out = Counter(
        maps[n]
        for n in family
        if maps.get(n) is not None and maps[n] not in dungeon_maps
    )
    if not out:
        return None
    ((home, count),) = out.most_common(1)
    return home if 2 * count > len(family) else None


def observe_inside(
    watch: dict,
    leader: str,
    states: dict,
    maps: dict,
    leader_map,
    dungeon_maps,
    now: float,
    lent=(),
    run_over: bool = False,
) -> list:
    """The members that have stood inside a dungeon, apart from their leader,
    for INSIDE_SECONDS.

    `maps` is name -> the map each was last read on; a name not in it is not a
    reading. A leader that is itself on a dungeon map means a run is on, or
    about to be, and nobody is stranded, unless `run_over` (left_after_run()
    found the family's place): then whoever still stands on the leader's map is.
    `lent` names members out in a guild run, which are inside a dungeon on
    purpose. `watch` maps ("inside", leader, name) -> since.
    """
    stranded = []
    leader_inside = leader_map is None or leader_map in dungeon_maps
    # After a finished run only its own map counts, not another dungeon.
    inside_maps = {leader_map} if run_over else dungeon_maps
    for name in sorted(states):
        key = ("inside", leader, name)
        mapped = maps.get(name)
        if (
            (leader_inside and not run_over)
            or name in lent
            or mapped is None
            or mapped not in inside_maps
        ):
            watch.pop(key, None)
            continue
        since = watch.setdefault(key, now)
        if now - since >= INSIDE_SECONDS:
            stranded.append(name)
    for key in [
        k for k in watch if k[0] == "inside" and k[1] == leader and k[2] not in states
    ]:
        watch.pop(key, None)
    return stranded


def inside_seconds(watch: dict, leader: str, name: str, now: float) -> float:
    """How long observe_inside() has seen this member left inside."""
    return now - watch.get(("inside", leader, name), now)


def why_not_inside(
    member: hearthcast.Member, leader_at: dict, inside: float = 0.0
) -> str:
    """Why this member's stone is no way out of the instance, or "".

    The stone must land on the leader's own map, so the member comes out where
    the family is; after a finished run `leader_at` is where most of the family
    stands (left_after_run()), because the leader is inside too. A member left
    `inside` for SEALED_INSIDE_SECONDS takes a stone that lands anywhere: out of
    the instance it can travel, and inside it holds the family. There is no
    distance rule: the member stands on another map, so there is no distance to
    compare, and a stone is the way out of an
    instance whatever it lands near.
    """
    bind = member.bind
    if bind is None or (
        bind.map != (leader_at or {}).get("map_id") and inside < SEALED_INSIDE_SECONDS
    ):
        return hearthcast.BOUND_ELSEWHERE
    if member.alive is False:
        return hearthcast.DEAD
    return (
        hearthcast._stone_reason(member)
        or hearthcast._cooldown_reason(member)
        or hearthcast._alive_reason(member)
        or ""
    )


def head_first(
    leader, states, stranded, maps: dict, binds: dict, dungeon_maps, done_map
):
    """Where the head's own stone takes it before the others can leave a run that
    is over, as {"map_id": map}, or None when the head stays.

    The way out of some wings is the hearthstone, and mod-overseer withholds it
    from a member whose stone would land far from its leader. A leader that died
    and stood up outside then keeps the others in. When most of the family is
    `stranded` (observe_inside()) on `done_map`, the head stands outside on
    another map than their stones lead to, and its own stone lands within
    MIN_YARDS of every one of theirs, the head goes there first and the others
    follow by the rules that stand. A bind that was not read moves nobody.
    """
    here = maps.get(leader)
    family = {leader, *states}
    if (
        done_map is None
        or here is None
        or here in dungeon_maps
        or 2 * len(stranded) <= len(family)
        or any(maps.get(n) != done_map for n in stranded)
    ):
        return None
    home = binds.get(leader)
    if home is None or home.map == here or home.map in dungeon_maps:
        return None
    for name in stranded:
        bind = binds.get(name)
        if (
            bind is None
            or bind.map != home.map
            or math.hypot(bind.x - home.x, bind.y - home.y) > MIN_YARDS
        ):
            return None
    return {"map_id": home.map}


# HOW OFTEN THE PASS RUNS, on its own loop. It used to sit at the end of the
# economy loop, behind a vendor, bag hand-over and purchase pass for every family.
CYCLE_SECONDS = 60.0


def summary_line(families: int, watching: int, sent: list, skipped: list) -> str:
    """One line for one cycle: what the pass read, watched, did and skipped.

    A pass with nothing to say and a pass that never ran read the same from
    outside, so every cycle says this.
    """
    done = "hearthed %d" % len(sent)
    if sent:
        done += " (%s)" % ", ".join(sent)
    line = "strand hearth: read %d famil%s, watching %d, %s" % (
        families,
        "y" if families == 1 else "ies",
        watching,
        done,
    )
    if skipped:
        line += "; skipped " + ", ".join("%s (%s)" % (n, why) for n, why in skipped)
    return line
