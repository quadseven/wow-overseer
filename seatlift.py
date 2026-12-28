"""Dungeon groups formed directly for the approved raid seats below 60.

A raid is short while its approved seats are still levelling, and the guild
chat asks (guildsocial) seldom seat them: an ask wants free members of about
its asker's level, there are few of those left once the rest of the guild is
60, and a door asked for is not asked for again for hours. This module forms
their groups itself, before the asks are planned, from the members who are
free now. The bridge hands each group to the dungeon finder as it does a
guild run, so the record, the refusals and the escapes are the guild runs' own.

The door is the one that gives the levelling seats the most experience a kill,
worked out as the core shares a kill (party_xp), weighed by how often this guild
finishes it. That stands for the most experience an hour: the record holds how
long a run took and not how many creatures it killed, so every door is taken to
give kills at one pace. A long run is no worse than two short ones for it.

Pure: no clock, no database. The bridge passes both in.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import council
import guildrun
import guildsocial

ENV_SWITCH = "GUILD_SEAT_LIFT"
# A member of any guild run rests guildrun.COOLDOWN_MINUTES afterwards. For a
# group formed here this is enough: time to leave the dungeon and be read again.
REST_MINUTES = 5
# A door that failed a seat this often within FAILED_HOURS, with no clear there
# since, is left out for that seat until the failures are older than that.
FAILED_RUNS = 2
FAILED_HOURS = 6
# How fast a party kills with a healer in one of its three damage seats, against
# one with three damage dealers. An estimate: the tank and two dealers go on.
SLOWER = 0.75

TANK, HEALER, DPS = guildrun.TANK, guildrun.HEALER, guildrun.DPS

# The guild runs that ended lately, newest first.
RUNS_SQL = (
    "SELECT keyword, members, outcome, why, bosses_done, "
    "TIMESTAMPDIFF(MINUTE, ended_at, NOW()) AS ended_minutes "
    "FROM overseer_guild_run WHERE state = 'ended' "
    "AND ended_at > NOW() - INTERVAL %s HOUR ORDER BY ended_at DESC, id DESC"
)
# The average level of the elites in each dungeon: what a run there kills.
MOB_LEVELS_SQL = (
    "SELECT cr.map AS map_id, AVG(ct.maxlevel) AS level "
    "FROM acore_world.creature cr "
    "JOIN acore_world.creature_template ct ON ct.entry = cr.id "
    "WHERE ct.`rank` IN (1, 2) AND cr.map IN ({holes}) GROUP BY cr.map"
)


def enabled(environ=None) -> bool:
    """On unless GUILD_SEAT_LIFT says off."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


@dataclass(frozen=True)
class Group:
    """Five members, the door they go through, and who of them is levelling."""

    guild: str
    door: guildrun.Door
    composition: guildrun.Composition
    seats: tuple  # names of the levelling seats

    @property
    def carrier(self) -> str:
        """The member the run's experience line leaves out: one who is not
        levelling, or the tank when all five are."""
        others = [n for n in self.composition.names if n not in self.seats]
        return others[0] if others else self.composition.tank.name

    def words(self) -> str:
        return "%s sends %s into %s for the levels of %s" % (
            self.guild,
            guildrun.members_text(self.composition),
            self.door.place,
            ", ".join(self.seats),
        )


@dataclass(frozen=True)
class Record:
    """What the runs of the last FAILED_HOURS say about each member."""

    ended: dict  # name -> minutes since its last run ended
    aside: frozenset  # (name, door keyword) left out for now


# --- experience ---------------------------------------------------------------

# The core's zero difference (Acore::XP::GetZeroDifference) from level 30 up:
# how far under a member a creature gives nothing at all.
_ZERO_DIFFERENCE = ((40, 12), (45, 13), (50, 14), (55, 15), (60, 16))


def kill_xp(level: int, mob: float) -> float:
    """Experience a member of `level` alone gets for a creature of `mob`
    (Acore::XP::BaseGain, below Outland)."""
    base = level * 5 + 45
    if mob >= level:
        return base * (20 + min(mob - level, 4)) / 20
    if mob <= guildrun.gray_cutoff(level):
        return 0.0
    zero = next((zd for under, zd in _ZERO_DIFFERENCE if level < under), 17)
    return max(0.0, base * (zero + mob - level) / zero)


def party_xp(level: int, party: list, mob: float) -> float:
    """What a member of `level` gets of one kill in a party of these levels, as
    the core shares it (KillRewarder): the kill is worth what it is to the
    highest member it is not gray to, it is split by level, a member above that
    one gets nothing, and everybody gets half when it is gray to anybody
    higher."""
    bright = [x for x in party if mob > guildrun.gray_cutoff(x)]
    if not bright or level > max(bright):
        return 0.0
    share = kill_xp(max(bright), mob) * level / sum(party)
    return share if max(bright) == max(party) else share / 2


# --- the record ---------------------------------------------------------------


def _failed(row: dict, name: str) -> bool:
    """Whether this ended run counts against its door for `name`. A run that
    killed guildrun.PROGRESS_BOSSES paid for itself. A refusal counts when it
    names this member or nobody: one over another member says nothing about
    this one, and a fight passes."""
    outcome = str(row.get("outcome") or "")
    if outcome == "refused":
        why = str(row.get("why") or "")
        if any(word in why for word in guildrun.PASSING_REFUSALS):
            return False
        return guildrun.refused_member(why) in ("", name)
    if outcome == "not entered":
        return True
    return (
        outcome in guildrun.WENT_IN
        and outcome != guildrun.CLEARED
        and int(row.get("bosses_done") or 0) < guildrun.PROGRESS_BOSSES
    )


def record(rows) -> Record:
    """`rows` are RUNS_SQL's, newest first."""
    ended: dict = {}
    failed: dict = {}
    cleared = set()
    for row in rows or ():
        keyword = str(row.get("keyword") or "")
        minutes = int(row.get("ended_minutes") or 0)
        for member in guildrun._member_list(row.get("members")):
            name = member["name"]
            if str(row.get("outcome") or "") in guildrun.WENT_IN:
                ended.setdefault(name, minutes)
            key = (name, keyword)
            if str(row.get("outcome") or "") == guildrun.CLEARED:
                cleared.add(key)
            elif key not in cleared and _failed(row, name):
                failed[key] = failed.get(key, 0) + 1
    return Record(ended, frozenset(k for k, n in failed.items() if n >= FAILED_RUNS))


# --- the groups ---------------------------------------------------------------


def free_members(members, held: dict, kept, history: Record) -> dict:
    """name -> Member of everybody a group may take now: held by nothing, or
    only by the long rest of a guild run once REST_MINUTES have passed. `kept`
    is the names this module never takes (the families, a raid order's seats,
    a party that is up)."""
    out = {}
    for member in members:
        why = held.get(member.name, "")
        rested = history.ended.get(member.name, 0) >= REST_MINUTES
        if member.name in kept or (why and not (why == guildrun.RESTING and rested)):
            continue
        out[member.name] = member
    return out


def _open_doors(doors, guild: str, faction: str, door_runs: dict, now) -> list:
    """The doors this guild may be sent to: its own side's, one the dungeon
    clear can finish, and not one the guild rests from its losses."""
    allowed = guildrun.GUILD_DOORS.get(faction, ())
    return [
        d
        for d in doors
        if d.keyword in allowed
        and d.keyword not in guildrun.NO_CLEAR_DATA
        and not council._other_capital(d.map_id, faction)
        and not _door_record(door_runs, guild, d).rests(now)
    ]


def _door_record(door_runs: dict, guild: str, door) -> guildrun.GuildDoor:
    return door_runs.get((guild, door.keyword), guildrun.NO_GUILD_DOOR)


def _first(picks, seat: str, door):
    return next((m for m in picks if guildsocial.can_take(m, seat, door)), None)


def _damage(low: list, spare: list, others: list, door):
    """Three damage dealers: the levelling ones, then the guild's. One more
    levelling healer takes a damage seat when the two beside it stand at the
    level of the door's bosses, because a guild has more healers left to level
    than tanks to lead them. None when three cannot be found."""
    damage = low[:3]
    if spare and len(damage) < 3:
        two = (damage + others)[:2]
        if len(two) == 2 and all(guildrun.carries(m, door) for m in two):
            return [*two, spare[0]]
    damage = (damage + others)[:3]
    return damage if len(damage) == 3 else None


def _group_at(door, mob: float, seats: list, others: list, history: Record):
    """The best five for `door`, as (Composition, names of its levelling seats),
    or None. `seats` are the free levelling seats, longest without a run first."""
    enters = max(int(door.floor), int(door.finder_floor))
    low = [
        m
        for m in seats
        if m.level >= enters
        and kill_xp(m.level, mob) > 0
        and (m.name, door.keyword) not in history.aside
    ]
    if not low:
        return None

    def cost(m):
        # Who of the others comes first: one the kills are not gray to, one at
        # the level of the bosses, one with a key the door needs, one who has
        # rested, then the lowest level, which takes the smallest share.
        return (
            bool(door.key) and door.key not in m.keys,
            mob <= guildrun.gray_cutoff(m.level),
            not guildrun.carries(m, door),
            m.name in history.ended,
            m.level,
            m.name,
        )

    rest = sorted((m for m in others if m.level >= enters), key=cost)
    tank = _first(low + rest, TANK, door)
    healer = _first(low + rest, HEALER, door)
    if tank is None or healer is None:
        return None
    left = [m for m in low if m not in (tank, healer)]
    damage = _damage(
        [m for m in left if m.deals_damage()],
        [m for m in left if m.plays(HEALER)],
        [m for m in rest if m not in (tank, healer) and m.deals_damage()],
        door,
    )
    if damage is None:
        return None
    party = guildrun.Composition(tank, healer, tuple(damage))
    if not guildrun.opens_for(party.members, door):
        return None
    return party, tuple(m.name for m in party.members if m in low)


def _worth(party, seats: tuple, mob: float, rate) -> float:
    """The experience this party's levelling seats get for the time of one kill,
    less with a healer in a damage seat (SLOWER), and less for a door the guild
    often fails: half of a run's worth is the kills before its end."""
    levels = party.levels
    gained = sum(
        party_xp(m.level, levels, mob) for m in party.members if m.name in seats
    )
    pace = 1.0 if all(m.deals_damage() for m in party.dps) else SLOWER
    return gained * pace * (1 + rate.smoothed) / 2


def plan(
    free: dict,
    levelling,
    doors: list,
    mobs: dict,
    history: Record,
    factions: dict,
    door_runs: dict,
    now,
    room: int,
) -> list:
    """Up to `room` groups, the best first, no member in two of them. `free` is
    free_members', `levelling` the names of the seats below 60, `mobs` map id ->
    MOB_LEVELS_SQL's level (a door's own floor when unread)."""
    left = dict(free)
    out: list = []
    while len(out) < room:
        best = None
        for guild in sorted({m.guild for n, m in left.items() if n in levelling}):
            mine = [m for m in left.values() if m.guild == guild]
            seats = sorted(
                (m for m in mine if m.name in levelling),
                key=lambda m: (-history.ended.get(m.name, 1 << 20), -m.level, m.name),
            )
            others = [m for m in mine if m.name not in levelling]
            for door in _open_doors(
                doors, guild, factions.get(guild, ""), door_runs, now
            ):
                mob = float(mobs.get(door.map_id) or door.floor)
                found = _group_at(door, mob, seats, others, history)
                if found is None:
                    continue
                rate = _door_record(door_runs, guild, door).rate
                worth = _worth(*found, mob, rate)
                if worth > 0 and (best is None or worth > best[0]):
                    best = (worth, Group(guild, door, *found))
        if best is None:
            break
        out.append(best[1])
        for name in best[1].composition.names:
            del left[name]
    return out


def waiting(members, levelling, held: dict, kept, free: dict, groups) -> dict:
    """guild -> one line on why each of its levelling seats is in no group."""
    seated = {name for group in groups for name in group.composition.names}
    said: dict = {}
    for m in sorted(members, key=lambda m: (-m.level, m.name)):
        if m.name not in levelling or m.name in seated:
            continue
        if m.name in free:
            why = "free, and no full group was left for it"
        elif m.name in kept:
            why = held.get(m.name) or "in another party or a raid order"
        else:
            why = held[m.name]
        said.setdefault(m.guild, []).append("%s (%d) %s" % (m.name, m.level, why))
    return {guild: "; ".join(parts) for guild, parts in said.items()}
