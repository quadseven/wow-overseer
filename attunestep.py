"""The Molten Core attunement, carried out: to Lothos Riftwaker and back.

WHAT WAS THERE. The Raid tab (#269) reads each member's state on Attunement to
the Core - not taken, in the quest log, fragment held, attuned - and prints the
path: go to Lothos Riftwaker, take the quest, run Blackrock Depths for the Core
Fragment, hand it in. The planner (preraid.py, campaignplan.py) already ranks
Blackrock Depths first while a member holds the quest without a fragment. What
nobody did was the two walks to Lothos: taking the quest, and handing it in.
On the dev realm on 2026-09-24, 0 of Cave's 71 were attuned, and the family
was on Kalimdor.

WHAT THIS DECIDES, per family, on the campaign queue's own cycle:

  * Every member attuned: nothing to do.
  * Nobody able to take it (below quest_template.MinLevel, or a race no row
    admits): wait, naming each member and why. A member who cannot yet never
    holds back one who can; the others go, and the line says who is not yet.
  * Nobody needs Lothos (every member not yet attuned holds the quest without
    a fragment): nothing to do here; Blackrock Depths is the planner's.
  * Not every member on the Eastern Kingdoms, where Lothos stands: wait.
    Getting the family across is the campaign's crossing, not this module's:
    the planner offers such a family Eastern Kingdoms doors alone, Blackrock
    Mountain's first (campaignplan._toward_lothos, #4092).
  * The family's queue still has runs to make (campaignplan.due says nothing
    is due), or the family is on another job or mid-run: wait. An operator's
    order and a run under way always come first. An entry the overseer wrote
    itself has its turn and then gives way (campaignplan.yielding_entry,
    #4714): the step ends it between runs, and the planner chooses again after
    the walk.
  * The town slot rests the walk to Lothos: it was given up and is not asked
    for again yet. The planner has the family back and no entry is ended for
    it; the walk is tried again when the rest is over.
  * Otherwise the step is the family's: the planner is held so it does not
    queue the next dungeon over the walk; the leader is aimed at the ground
    Lothos stands on, through the town slot; and each member standing within REACH_YARDS
    of his spawn gets one kind='quest' row, `take quest:<id>` or
    `turnin quest:<id>` (quadseven/mod-overseer#678). A row is not written
    again for ROW_RETRY_SECONDS, whatever it answered.

THE OTHER RAID SEATS (#4091). The campaign families are 20 of the 80 raid
seats. The other seats are guild members, walked one by one by the guild job
pass: `seat_moves` names each one's quest row, and guildjobs.attune_step walks
it to Lothos with a spawn walk and writes that row.

WHICH QUEST ROW. The core carries two, 7848 and 7487, one per faction. The row
whose quest_template.AllowableRaces admits the member's race is that member's;
nothing here names a faction.

THE AIM IS HIS GROUND, NOT HIS ENTRY. mod-overseer resolves a bare creature
entry through an index of the creatures that hold a town service (vendor,
trainer, innkeeper). Lothos holds none, so an errand to `14387` ended in the
poll that read it, with "there is no such spawn". A point needs no index.

THE WALK IN IS THE MODULE'S MEASURED ONE. Lothos stands on a ledge over the
lava of Blackrock Mountain, and a walk that makes its own way there ends in
it. mod-overseer holds a surveyed corridor from the mountain's graveyard to
the Blackrock Depths door, and walks it for any aim that stands on one of its
points. WAY_AIM is the point beside him. From HOP_YARDS the leader is aimed
at Lothos himself, so that the members who follow stand within REACH_YARDS
too.

WHERE HE STANDS comes from acore_world.creature, and where the members stand
from overseer_snapshot, readings no older than SNAPSHOT_MAX_AGE_SECONDS. An
unreadable member is never "in reach" and never "on the Eastern Kingdoms".

HOW LONG THE PLANNER WAITS. HOLD_LIMIT_SECONDS at most per stretch, counted by
the bridge. A walk that cannot arrive, or a quest the core keeps refusing, must
not park the family for ever; past the limit the planner is released and the
step says so, and the next stretch starts once the planner's own runs end.

PURE MODULE: rows in, a Step out. The statements it needs are named here.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field, replace

import places
import raidrun
import raidready
import travel

LOTHOS = raidrun.LOTHOS
QUESTS = raidready.ATTUNEMENT_QUESTS
EASTERN_KINGDOMS = 0

# mod-overseer's TRAVEL_ARRIVED_YARDS: the radius the travel errand arrives at
# and the one DoQuest looks for the giver in.
REACH_YARDS = 12.0
# The corridor point beside Lothos, in the module's own digits (DungeonPortals,
# the `blackrock-depths` row), as (map, x, y, z).
WAY = (0, -7509.33, -1050.67, 182.68)
WAY_AIM = travel.ground_aim(*WAY)
# From here the last steps are one short hop on his own ledge.
HOP_YARDS = 30.0
# The leader stands beside him: the module ends a walk to a point 5 yards off.
BESIDE_YARDS = 7.0
SNAPSHOT_MAX_AGE_SECONDS = 60
ROW_RETRY_SECONDS = 600
HOLD_LIMIT_SECONDS = 7200

SOURCE = "overseer:attunement"
CLAIMANT = "attunement"

# The core's QuestStatus values a log row carries.
STATUS_NONE, STATUS_COMPLETE, STATUS_INCOMPLETE = 0, 1, 3

TAKE, TURN_IN = "take", "turnin"

# The step's verdicts.
DONE = "done"
WAIT = "wait"
BLACKROCK = "blackrock depths"
GO = "go"

# --- the statements -----------------------------------------------------------

SPAWN_SQL = (
    "SELECT map, position_x, position_y, position_z FROM acore_world.creature "
    "WHERE id = %s ORDER BY guid LIMIT 1"
)
QUEST_SQL = (
    "SELECT ID, MinLevel, AllowableRaces FROM acore_world.quest_template "
    "WHERE ID IN ({quests})"
)
MEMBERS_SQL = "SELECT name, level, race FROM characters WHERE name IN ({holes})"
# SNAPSHOT_MAX_AGE_SECONDS, written out (tests/test_attunestep.py holds the
# two equal), so the statement is one constant string.
SNAPSHOT_SQL = (
    "SELECT name, map_id, pos_x, pos_y, pos_z FROM overseer_snapshot "
    "WHERE updated_at > NOW() - INTERVAL 60 SECOND AND name IN ({holes})"
)
REWARDED_SQL = (
    "SELECT c.name, q.quest FROM characters c "
    "JOIN character_queststatus_rewarded q ON q.guid = c.guid "
    "WHERE c.name IN ({holes}) AND q.quest IN ({quests})"
)
LOG_SQL = (
    "SELECT c.name, q.quest, q.status FROM characters c "
    "JOIN character_queststatus q ON q.guid = c.guid "
    "WHERE c.name IN ({holes}) AND q.quest IN ({quests})"
)
# Status list and updated_at bound let idx_kind_status_updated (kind, status,
# updated_at) bound the read even when MySQL does not pick idx_source_created (#4473).
RECENT_SQL = (
    "SELECT target_name, command FROM overseer_command "
    "WHERE kind = 'quest' "
    "AND status IN ('pending', 'claimed', 'delivered', 'error', 'verifying', "
    "'applied', 'unchanged') "
    "AND source = %s "
    "AND updated_at > NOW() - INTERVAL %s SECOND "
    "AND created_at > NOW() - INTERVAL %s SECOND"
)
INSERT_SQL = (
    "INSERT INTO overseer_command (target_name, command, kind, source) "
    "VALUES (%s, %s, 'quest', %s)"
)


def quest_list() -> str:
    return ", ".join(str(int(q)) for q in QUESTS)


def command(verb: str, quest_id: int) -> str:
    return "%s quest:%d" % (verb, int(quest_id))


# --- the facts ----------------------------------------------------------------


@dataclass(frozen=True)
class Member:
    name: str
    level: int = 0
    race: int = 0
    # None when the snapshot has no fresh row for this member.
    map_id: int | None = None
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    rewarded: bool = False
    status: int = STATUS_NONE


@dataclass(frozen=True)
class QuestRow:
    quest_id: int
    min_level: int
    races: int  # AllowableRaces; 0 admits every race


@dataclass(frozen=True)
class Facts:
    family: str
    leader: str
    members: tuple
    quests: tuple = ()  # QuestRow per attunement row the world has
    spawn: tuple | None = None  # (map, x, y, z) of Lothos
    job: str = ""
    mid_run: bool = False
    due: bool = False  # campaignplan.due has a reason: the queue ran out
    yields: int = 0  # the overseer's own entry this walk may end (#4714)
    recent: frozenset = field(default_factory=frozenset)  # (name, command)
    resting: frozenset = frozenset()  # aims the town slot refuses the walk now


def race_admitted(races_mask: int, race: int) -> bool:
    if not races_mask:
        return True
    return bool(int(races_mask) & (1 << (int(race) - 1))) if race else False


def quest_for(members, quests) -> QuestRow | None:
    """The attunement row every member's race may take, or None."""
    for row in sorted(quests or (), key=lambda q: q.quest_id):
        if members and all(race_admitted(row.races, m.race) for m in members):
            return row
    return None


def need(member: Member) -> str:
    """take, turnin, or "" (attuned, or holding it without the fragment)."""
    if member.rewarded:
        return ""
    if member.status == STATUS_NONE:
        return TAKE
    if member.status == STATUS_COMPLETE:
        return TURN_IN
    return ""


def yards(member: Member, spawn) -> float | None:
    """Distance from a member to the spawn, or None when it cannot be said."""
    if spawn is None or member.map_id is None or int(member.map_id) != int(spawn[0]):
        return None
    return math.dist((member.x, member.y, member.z), spawn[1:4])


def in_reach(member: Member, spawn) -> bool:
    d = yards(member, spawn)
    return d is not None and d <= REACH_YARDS


def hop(aim) -> bool:
    """Whether a ground aim is the short last walk that starts at WAY."""
    ground = places.parse_ground_aim(aim)
    if ground is None or ground[0] != WAY[0]:
        return False
    return 0.5 < math.dist(ground[1:3], WAY[1:3]) <= HOP_YARDS


# --- the step -----------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    verdict: str
    line: str
    hold_planner: bool = False
    aim: bool = False  # aim the leader at Lothos through the town slot
    point: str = ""  # the aim to claim or hand back (WAY_AIM, then his ground)
    yards: float | None = None  # how far the leader stands from Lothos
    release: bool = False  # the leader stands at Lothos: hand the aim back
    rows: tuple = ()  # (name, command) to write
    finish: int = 0  # the overseer's own queue entry to end first (#4714)


def _names(members) -> str:
    names = [m.name for m in members]
    if len(names) <= 3:
        return ", ".join(names)
    return "%s and %d more" % (", ".join(names[:3]), len(names) - 3)


def _s(items) -> str:
    """The verb ending for a list of names: "s" for one, "" for more."""
    return "s" if len(items) == 1 else ""


def quest_for_member(member: Member, quests) -> QuestRow | None:
    """The lowest-numbered attunement row this member's own race may take."""
    for row in sorted(quests or (), key=lambda q: q.quest_id):
        if race_admitted(row.races, member.race):
            return row
    return None


def _blocked_reason(member: Member, row: QuestRow | None) -> str:
    """Why this member cannot take or hand in the quest yet, or empty."""
    if row is None:
        return "no row admits the race"
    if need(member) == TAKE and member.level < row.min_level:
        return "below level %d" % row.min_level
    return ""


def _partition(members: tuple, quests):
    """(ready, blocked): (member, row) pairs who can go to Lothos now, and
    (member, reason) pairs who need him but cannot yet. Members who are
    attuned or hold the quest need nothing and are in neither.

    Only level and race block a member here. Position is not a block: the
    family walks together, so a member off the Eastern Kingdoms is named by
    _not_now as the one the walk waits for (and a member out of reach of
    Lothos is simply walked there), never folded into this reason list."""
    ready, blocked = [], []
    for m in members:
        if not need(m):
            continue
        row = quest_for_member(m, quests)
        why = _blocked_reason(m, row)
        if why:
            blocked.append((m, why))
        else:
            ready.append((m, row))
    return ready, blocked


def _blocked_note(blocked) -> str:
    """The members who cannot go, grouped by reason."""
    reasons: dict = {}
    for m, why in blocked:
        reasons.setdefault(why, []).append(m)
    return "; ".join("%s %s" % (_names(ms), why) for why, ms in reasons.items())


def _entry_to_end(facts: Facts) -> int:
    """The queue entry the walk ends before it starts (#4714), or 0. Never
    while a run is under way."""
    return 0 if facts.due or facts.mid_run else int(facts.yields or 0)


def _not_now(facts: Facts, members: tuple, needing: list, idle_jobs) -> Step | None:
    """Why the family cannot walk to Lothos this pass, or None."""
    away = [m for m in members if m.map_id is None or int(m.map_id) != EASTERN_KINGDOMS]
    if away:
        unread = [m for m in away if m.map_id is None]
        return Step(
            WAIT,
            "%s need%s Lothos Riftwaker on the Eastern Kingdoms, and %s %s not "
            "there%s; getting across is the campaign's crossing"
            % (
                _names(needing),
                _s(needing),
                _names(away),
                "is" if len(away) == 1 else "are",
                " (%s unread)" % _names(unread) if unread else "",
            ),
        )
    if not facts.due and not _entry_to_end(facts):
        return Step(
            WAIT,
            "%s need%s Lothos Riftwaker, after the family's queued runs"
            % (_names(needing), _s(needing)),
        )
    job = str(facts.job or "").strip().lower()
    if facts.mid_run or job not in idle_jobs:
        return Step(
            WAIT,
            "%s need%s Lothos Riftwaker, once the family is off job %s"
            % (
                _names(needing),
                _s(needing),
                "mid-run" if facts.mid_run else job or "?",
            ),
            hold_planner=True,
        )
    return None


def _way(facts: Facts, members: tuple) -> tuple:
    """(yards from the leader to Lothos or None, the aim that walks him there)."""
    leader = next((m for m in members if m.name == facts.leader), None)
    far = yards(leader, facts.spawn) if leader else None
    near = far is not None and far <= HOP_YARDS
    return far, (travel.ground_aim(*facts.spawn) or "") if near else WAY_AIM


def _rests(facts: Facts, members: tuple, needing: list, found: Step) -> Step:
    """`found`, or the wait that holds nobody while its walk may not go.

    Holding the planner for a walk the town slot refuses left the family with
    neither the walk nor a dungeon until the hold ran out. A family that
    stands at Lothos, or has a row to write there, needs no walk.
    """
    if not found.hold_planner or found.rows or found.release:
        return found
    if _way(facts, members)[1] not in facts.resting:
        return found
    return Step(
        WAIT,
        "%s need%s Lothos Riftwaker, but the walk there could not land and "
        "rests; the planner goes on until it is tried again"
        % (_names(needing), _s(needing)),
    )


def _go(facts: Facts, members: tuple, ready: list) -> Step:
    """The walk, and the rows for the members standing at Lothos."""
    needing = [m for m, _ in ready]
    wanted = [(m, command(need(m), row.quest_id)) for m, row in ready]
    rows = tuple(
        (m.name, said)
        for m, said in wanted
        if in_reach(m, facts.spawn) and (m.name, said) not in facts.recent
    )
    far, point = _way(facts, members)
    at_lothos = far is not None and far <= BESIDE_YARDS
    if rows:
        line = "at Lothos Riftwaker: %s" % "; ".join("%s %s" % r for r in rows)
    elif at_lothos:
        line = "the family stands at Lothos Riftwaker; %s's rows are written" % (
            _names(needing)
        )
    else:
        line = "%s walks the family to Lothos Riftwaker%s for %s" % (
            facts.leader,
            " (%d yards)" % far if far is not None else "",
            _names(needing),
        )
    return Step(
        GO,
        line,
        hold_planner=True,
        aim=not at_lothos and bool(point),
        release=at_lothos and bool(point),
        point=point,
        yards=far,
        rows=rows,
    )


def _with_note(result: Step, blocked) -> Step:
    """The step, naming the members who cannot go yet and why."""
    if not blocked:
        return result
    note = _blocked_note(blocked)
    return replace(result, line="%s; not yet: %s" % (result.line, note))


def step(facts: Facts, idle_jobs=("", "quest")) -> Step:
    """What the family does about the attunement this pass (see the module
    docstring for the order the checks are made in)."""
    members = tuple(facts.members)
    if not members:
        return Step(WAIT, "no member of the family could be read")
    if all(m.rewarded for m in members):
        return Step(DONE, "every member is attuned to the Core")
    ready, blocked = _partition(members, facts.quests)
    if not ready and blocked:
        return Step(WAIT, "nobody can take it yet: %s" % _blocked_note(blocked))
    if not ready:
        holding = [m for m in members if not m.rewarded]
        return Step(
            BLACKROCK,
            "%s hold%s Attunement to the Core without a Core Fragment: "
            "Blackrock Depths is next, and the planner ranks it first"
            % (_names(holding), _s(holding)),
        )
    if facts.spawn is None:
        return Step(WAIT, "Lothos Riftwaker has no spawn in the world database")
    needing = [m for m, _ in ready]
    found = _not_now(facts, members, needing, idle_jobs) or _go(facts, members, ready)
    found = _rests(facts, members, needing, found)
    if found.hold_planner:
        found = replace(found, finish=_entry_to_end(facts))
    return _with_note(found, blocked)


# --- the raid seats outside the campaign families (#4091) ---------------------
#
# The step above runs per campaign family, the 20 roster members the campaign
# queue drives. The other raid seats of Cave and Bonkers are guild members the
# guild job pass drives one by one (guildjobs.py), with no family leader, no
# queue and no town slot of their own. For them this decides only which quest
# row each seat needs at Lothos, under the same per-member rules: a seat below
# MinLevel or of a race no row admits is named and never holds back another,
# an attuned seat and one holding the quest without its fragment need no walk.
# Where the seat stands, whether it is levelling, on another walk, in a run or
# under an operator's order is the guild job rung's to judge
# (guildjobs.attune_step), as every other walk of a guild member is.

# The spawn row with its guid: a guild walk names a spawn, not a creature entry.
SEAT_SPAWN_SQL = (
    "SELECT guid, map, position_x, position_y, position_z FROM acore_world.creature "
    "WHERE id = %s ORDER BY guid LIMIT 1"
)


# The guilds that have cleared the raid: their seats are not held on its
# continent any more (guildjobs.raid_walls).
CLEARED_SQL = (
    "SELECT guild_name FROM overseer_raid_first_clear_evidence WHERE raid_keyword = %s"
)


@dataclass(frozen=True)
class Seats:
    moves: dict  # name -> the quest row to write at Lothos
    line: str


def seat_moves(facts: Facts) -> Seats:
    """Each seat that can go to Lothos now, and the line naming the rest.

    A seat still levelling goes once the quest admits it (#4211): the quest
    takes a level 55 character and Blackrock Depths suits 55 to 60, so the
    guild job rung walks it as it walks a 60, and the line names it among
    the seats that go."""
    members = tuple(facts.members)
    if not members:
        return Seats({}, "")
    if facts.spawn is None:
        return Seats({}, "Lothos Riftwaker has no spawn in the world database")
    ready, blocked = _partition(members, facts.quests)
    moves = {m.name: command(need(m), row.quest_id) for m, row in ready}
    attuned = [m for m in members if m.rewarded]
    holding = [m for m in members if not m.rewarded and not need(m)]
    parts = ["%d of %d attuned" % (len(attuned), len(members))]
    going = [m for m, _ in ready]
    if going:
        parts.append(
            "%s go%s to Lothos Riftwaker"
            % (_names(going), "es" if len(going) == 1 else "")
        )
    if holding:
        parts.append(
            "%s hold%s it for Blackrock Depths" % (_names(holding), _s(holding))
        )
    if blocked:
        parts.append("not yet: %s" % _blocked_note(blocked))
    return Seats(moves, "; ".join(parts))


# --- reading the rows ---------------------------------------------------------


def _statuses(log_rows) -> dict:
    """name -> the furthest QuestStatus a log row carries for it."""
    status: dict = {}
    for row in log_rows or ():
        name = str(row.get("name"))
        status[name] = max(status.get(name, 0), int(row.get("status") or 0))
    return status


def _member(name, char_row, seen, rewarded, status) -> Member:
    c = char_row or {}
    s = seen or {}
    return Member(
        name=name,
        level=int(c.get("level") or 0),
        race=int(c.get("race") or 0),
        map_id=None if s.get("map_id") is None else int(s["map_id"]),
        x=float(s.get("pos_x") or 0.0),
        y=float(s.get("pos_y") or 0.0),
        z=float(s.get("pos_z") or 0.0),
        rewarded=rewarded,
        status=status,
    )


def _spawn(spawn_rows) -> tuple | None:
    if not spawn_rows:
        return None
    r = spawn_rows[0]
    return (
        int(r.get("map") or 0),
        float(r.get("position_x") or 0.0),
        float(r.get("position_y") or 0.0),
        float(r.get("position_z") or 0.0),
    )


def facts_from_rows(
    family: str,
    leader: str,
    names: list,
    member_rows: list,
    snapshot_rows: list,
    rewarded_rows: list,
    log_rows: list,
    quest_rows: list,
    spawn_rows: list,
    recent_rows: list,
    *,
    job: str = "",
    mid_run: bool = False,
    due: bool = False,
    yields: int = 0,
) -> Facts:
    """Facts out of the rows the bridge read with the statements above."""
    chars = {str(r.get("name")): r for r in member_rows or ()}
    seen = {str(r.get("name")): r for r in snapshot_rows or ()}
    rewarded = {str(r.get("name")) for r in rewarded_rows or ()}
    status = _statuses(log_rows)
    members = tuple(
        _member(n, chars.get(n), seen.get(n), n in rewarded, status.get(n, STATUS_NONE))
        for n in names
    )
    quests = tuple(
        QuestRow(
            int(r.get("ID") or 0),
            int(r.get("MinLevel") or 0),
            int(r.get("AllowableRaces") or 0),
        )
        for r in quest_rows or ()
    )
    recent = frozenset(
        (str(r.get("target_name")), str(r.get("command"))) for r in recent_rows or ()
    )
    return Facts(
        family=family,
        leader=leader,
        members=members,
        quests=quests,
        spawn=_spawn(spawn_rows),
        job=job,
        mid_run=mid_run,
        due=due,
        yields=yields,
        recent=recent,
    )


# --- the switch ---------------------------------------------------------------

ENV_SWITCH = "ATTUNEMENT_STEP"


def enabled(environ=None) -> bool:
    """On unless the operator sets ATTUNEMENT_STEP to off."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")
